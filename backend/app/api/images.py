import uuid

from fastapi import APIRouter, Depends, Query
from PIL import Image as PILImage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, audit, current_principal, get_image, get_video
from app.api.videos import _file, accepted, ensure_capacity
from app.core.db import get_db
from app.core.errors import ApiError, not_found
from app.models.tables import Export, Image, Transcript
from app.providers.storage import get_storage, project_key
from app.repositories import jobs as jobrepo
from app.schemas.api import (
    DeriveIn,
    ExportIn,
    ExportOut,
    ExtractIn,
    GenerateIn,
    GeneratePreview,
    ImageOut,
    ImagePatch,
    JobAccepted,
)
from app.services import assets, generation, imaging

router = APIRouter(tags=["images"])
MIME = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def image_out(img: Image) -> ImageOut:
    o = ImageOut.model_validate(img)
    o.is_ai_generated = img.origin_kind == "AI_GENERATED"
    return o


@router.get("/videos/{video_id}/images", response_model=list[ImageOut])
def list_images(video_id: uuid.UUID, kind: str | None = Query(None, pattern="^(FRAME|AI_GENERATED|DERIVED)$"),
                selection: str | None = Query(None, pattern="^(CANDIDATE|SELECTED|REJECTED)$"),
                p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    video = get_video(db, p, video_id)
    stmt = select(Image).where(Image.video_id == video.id, Image.deletion_state != "DELETING")
    if kind:
        stmt = stmt.where(Image.kind == kind)
    if selection:
        stmt = stmt.where(Image.selection == selection)
    return [image_out(i) for i in db.scalars(stmt.order_by(Image.timestamp_ms.nulls_last(), Image.created_at)).all()]


@router.post("/videos/{video_id}/images/extract", status_code=202, response_model=JobAccepted)
def extract_frame(video_id: uuid.UUID, body: ExtractIn, p: Principal = Depends(current_principal),
                  db: Session = Depends(get_db)):
    video = get_video(db, p, video_id, edit=True, lock=True)
    if body.timestamp_ms >= video.duration_ms:
        raise ApiError(422, "TIMESTAMP_OUT_OF_RANGE", "timestamp is beyond the end of the video")
    ensure_capacity(db)
    job, _ = jobrepo.enqueue(db, job_type="EXTRACT_FRAME", video_id=video.id, owner_id=p.user.id,
                             parameters={"timestamp_ms": body.timestamp_ms})
    db.commit()
    return accepted(job)


@router.get("/videos/{video_id}/images/generate/preview", response_model=GeneratePreview)
def generate_preview(video_id: uuid.UUID, count: int = Query(1, ge=1, le=10),
                     p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """What will happen if generation is requested: count, external transmission, estimated cost, limits."""
    return generation.preview(db, get_video(db, p, video_id), count)


@router.post("/videos/{video_id}/images/generate", status_code=202, response_model=JobAccepted)
def generate(video_id: uuid.UUID, body: GenerateIn, p: Principal = Depends(current_principal),
             db: Session = Depends(get_db)):
    video = get_video(db, p, video_id, edit=True, lock=True)
    if not (body.confirm_external_send and body.confirm_cost and body.confirm_no_personal_info):
        raise ApiError(422, "CONFIRMATION_REQUIRED", "all confirmations are required before generating images")
    ensure_capacity(db)
    job = generation.submit(db, p, video, body.model_dump(include={"prompt", "preset", "count"}),
                            body.idempotency_key)
    audit(db, p.user.id, "JOB_GENERATE_IMAGE", "video", video.id)
    db.commit()
    return accepted(job)


@router.patch("/images/{image_id}", response_model=ImageOut)
def patch_image(image_id: uuid.UUID, body: ImagePatch, p: Principal = Depends(current_principal),
                db: Session = Depends(get_db)):
    img, _ = get_image(db, p, image_id, edit=True, lock=True)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(img, k, v)
    db.commit()
    return image_out(img)


@router.delete("/images/{image_id}", status_code=202, response_model=JobAccepted)
def delete_image(image_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    img, _ = get_image(db, p, image_id, edit=True, lock=True)
    job = assets.request_delete(db, p, "image", img)
    audit(db, p.user.id, "IMAGE_DELETE_REQUEST", "image", img.id)
    db.commit()
    return accepted(job)


@router.get("/images/{image_id}/download")
def download_image(image_id: uuid.UUID, inline: bool = False, p: Principal = Depends(current_principal),
                   db: Session = Depends(get_db)):
    img, _ = get_image(db, p, image_id)
    name = f"{img.kind.lower()}-{img.id.hex[:8]}.{imaging.FORMATS[img.format]}"
    return _file(img.storage_key, MIME[img.format], name, inline=inline)


@router.post("/images/{image_id}/derive", status_code=201, response_model=ImageOut)
def derive_image(image_id: uuid.UUID, body: DeriveIn, p: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)):
    """Create a cropped/resized copy as a new DERIVED image. The source image is never modified."""
    src, video = get_image(db, p, image_id, edit=True)
    ensure_capacity(db)
    storage = get_storage()
    new_id = uuid.uuid4()
    tmp = storage.tmp_dir("uploads") / f"{new_id.hex}.derive"
    try:
        with PILImage.open(storage.path(src.storage_key)) as im:
            im.load()
            if body.crop:
                c = body.crop
                if c.x + c.width > im.width or c.y + c.height > im.height:
                    raise ApiError(422, "CROP_OUT_OF_RANGE", "crop rectangle exceeds the image")
                im = im.crop((c.x, c.y, c.x + c.width, c.y + c.height))
            if body.preset:
                im = imaging.crop_to_aspect(im, *imaging.PRESETS[body.preset])
            if body.max_width and im.width > body.max_width:
                im = im.resize((body.max_width, round(im.height * body.max_width / im.width)),
                               PILImage.Resampling.LANCZOS)
            imaging.save_image(im, tmp, body.format)
            width, height, phash = im.width, im.height, imaging.dhash(im)
        key = project_key(video.id, "derived", f"{new_id}.{imaging.FORMATS[body.format]}")
        size = storage.commit_file(tmp, key)
        try:
            img = Image(id=new_id, video_id=video.id, parent_image_id=src.id, kind="DERIVED",
                        origin_kind=src.origin_kind, timestamp_ms=src.timestamp_ms, storage_key=key, width=width,
                        height=height, format=body.format, size_bytes=size, phash=phash, alt_text=src.alt_text,
                        prompt=src.prompt, provider=src.provider, model=src.model)
            db.add(img)
            db.commit()
        except Exception:
            db.rollback()
            storage.delete(key)
            raise
    finally:
        tmp.unlink(missing_ok=True)
    return image_out(img)


@router.post("/videos/{video_id}/exports", status_code=202, response_model=JobAccepted)
def create_export(video_id: uuid.UUID, body: ExportIn, p: Principal = Depends(current_principal),
                  db: Session = Depends(get_db)):
    """ZIP of transcript files, chosen images and manifest.json. The original video is not included."""
    video = get_video(db, p, video_id, lock=True)
    ensure_capacity(db)
    params: dict = {"formats": sorted(set(body.formats))}
    if body.transcript_id:
        t = db.get(Transcript, body.transcript_id)
        if t is None or t.video_id != video.id or t.deletion_state != "ACTIVE":
            raise ApiError(422, "INVALID_TRANSCRIPT", "transcript does not belong to this video")
        params |= {"transcript_id": str(t.id), "transcript_revision": t.revision}
    stmt = select(Image.id).where(Image.video_id == video.id, Image.deletion_state == "ACTIVE")
    stmt = stmt.where(Image.id.in_(body.image_ids)) if body.image_ids is not None else stmt.where(
        Image.selection == "SELECTED")
    ids = sorted(str(i) for i in db.scalars(stmt).all())
    if body.image_ids is not None and len(ids) != len(set(body.image_ids)):
        raise ApiError(422, "INVALID_IMAGE", "one or more images do not belong to this video")
    if not ids and "transcript_id" not in params:
        raise ApiError(422, "NOTHING_TO_EXPORT", "select a transcript or at least one image")
    params["image_ids"] = ids
    job, _ = jobrepo.enqueue(db, job_type="EXPORT_ZIP", video_id=video.id, owner_id=p.user.id, parameters=params)
    audit(db, p.user.id, "JOB_EXPORT_ZIP", "video", video.id)
    db.commit()
    return accepted(job)


@router.get("/videos/{video_id}/exports", response_model=list[ExportOut])
def list_exports(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    video = get_video(db, p, video_id)
    return db.scalars(select(Export).where(Export.video_id == video.id).order_by(Export.created_at.desc())).all()


@router.get("/exports/{export_id}/download")
def download_export(export_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    from app.models.tables import utcnow
    exp = db.get(Export, export_id)
    if exp is None or exp.expires_at < utcnow():
        raise not_found("export")
    try:
        get_video(db, p, exp.video_id)
    except ApiError as e:
        raise not_found("export") if e.status == 404 else e from None
    audit(db, p.user.id, "EXPORT_DOWNLOAD", "export", exp.id)
    db.commit()
    return _file(exp.storage_key, "application/zip", f"studyspace-export-{exp.id.hex[:8]}.zip", inline=False)
