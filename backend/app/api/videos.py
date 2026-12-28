import hashlib
import re
import uuid
from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import String, cast, exists, func, or_, select
from sqlalchemy.orm import Session, aliased
from starlette.requests import ClientDisconnect

from app.api.deps import Principal, audit, current_principal, get_video
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError, conflict, not_found
from app.models.tables import ACTIVE_JOB_STATUSES, Image, Job, Transcript, User, Video, VideoMember
from app.providers.storage import get_storage, project_key
from app.repositories import jobs as jobrepo
from app.schemas.api import JobAccepted, MemberIn, MemberOut, Page, VideoOut, VideoPatch
from app.services import media

router = APIRouter(prefix="/videos", tags=["videos"])
MEDIA_TYPES = {"mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm"}
PRIVATE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


def accepted(job: Job) -> JobAccepted:
    return JobAccepted(job_id=job.id, status=job.status, status_url=f"/api/v1/jobs/{job.id}")


def ensure_capacity(db: Session, incoming: int = 0) -> None:
    """Refuse work when the disk floor or the configured quota would be crossed."""
    s = get_settings()
    if get_storage().free_bytes() - incoming < s.min_free_disk_bytes:
        raise ApiError(507, "INSUFFICIENT_STORAGE", "not enough free disk space")
    if s.max_storage_bytes:
        used = db.scalar(select(func.coalesce(func.sum(Video.size_bytes), 0))) or 0
        if used + incoming > s.max_storage_bytes:
            raise ApiError(507, "STORAGE_QUOTA_EXCEEDED", "storage quota exceeded")


def _active_jobs(col):
    return exists().where(Job.video_id == col, Job.status.in_(ACTIVE_JOB_STATUSES))


def _failed_latest(col):
    later = aliased(Job)
    return exists().where(Job.video_id == col, Job.status == "FAILED", ~exists().where(
        later.video_id == col, later.type == Job.type, later.created_at > Job.created_at))


def videos_out(db: Session, p: Principal, videos: list[Video]) -> list[VideoOut]:
    ids = [v.id for v in videos]
    if not ids:
        return []
    img = dict(db.execute(select(Image.video_id, func.count()).where(
        Image.video_id.in_(ids), Image.deletion_state == "ACTIVE").group_by(Image.video_id)).all())
    trs = dict(db.execute(select(Transcript.video_id, func.count()).where(
        Transcript.video_id.in_(ids), Transcript.deletion_state == "ACTIVE").group_by(Transcript.video_id)).all())
    states = {r[0]: (r[1], r[2]) for r in db.execute(
        select(Video.id, _active_jobs(Video.id), _failed_latest(Video.id)).where(Video.id.in_(ids))).all()}
    editable = {m.video_id for m in db.scalars(select(VideoMember).where(
        VideoMember.video_id.in_(ids), VideoMember.user_id == p.user.id, VideoMember.permission == "EDIT")).all()}
    out = []
    for v in videos:
        o = VideoOut.model_validate(v)
        o.has_thumbnail = v.thumbnail_key is not None
        o.playable = (not v.needs_proxy) or v.proxy_storage_key is not None
        o.image_count, o.transcript_count = img.get(v.id, 0), trs.get(v.id, 0)
        active, failed = states.get(v.id, (False, False))
        o.processing_state = "PROCESSING" if active else "FAILED" if failed else "IDLE"
        o.can_edit = p.is_admin or v.owner_id == p.user.id or v.id in editable
        out.append(o)
    return out


def _clean_filename(raw: str) -> str:
    name = re.split(r"[\\/]", unquote(raw))[-1]
    name = "".join(c for c in name if c.isprintable()).strip()[:255]
    return name or "video"


@router.post("", status_code=201, response_model=VideoOut, openapi_extra={"requestBody": {
    "required": True, "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
async def upload_video(request: Request, filename: str = Query(max_length=1000),
                       title: str | None = Query(None, max_length=200),
                       p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Upload one video as the raw request body (streamed to disk; never buffered in memory)."""
    s, storage = get_settings(), get_storage()
    declared = int(request.headers.get("content-length") or 0)
    if declared > s.max_upload_bytes:
        raise ApiError(413, "FILE_TOO_LARGE", "file exceeds the upload size limit")
    await run_in_threadpool(ensure_capacity, db, declared)
    part = storage.tmp_dir("uploads") / f"{uuid.uuid4().hex}.part"
    digest, size = hashlib.sha256(), 0
    try:
        with part.open("wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > s.max_upload_bytes:
                    raise ApiError(413, "FILE_TOO_LARGE", "file exceeds the upload size limit")
                digest.update(chunk)
                await run_in_threadpool(f.write, chunk)
        if size == 0:
            raise ApiError(400, "EMPTY_BODY", "no file content received")
        return await run_in_threadpool(_register_upload, db, p, part, size, digest.hexdigest(),
                                       _clean_filename(filename), title)
    except ClientDisconnect:
        raise ApiError(400, "UPLOAD_ABORTED", "upload was interrupted") from None
    finally:
        part.unlink(missing_ok=True)  # no-op after a successful commit (file was moved)


def _register_upload(db: Session, p: Principal, part: Path, size: int, sha256: str, filename: str,
                     title: str | None) -> VideoOut:
    s, storage = get_settings(), get_storage()
    try:
        info = media.probe(part)
    except media.MediaError as e:
        raise ApiError(422, e.code, str(e)) from None
    if info.duration_ms > s.max_duration_seconds * 1000:
        raise ApiError(422, "DURATION_LIMIT_EXCEEDED", "video is longer than the allowed duration")
    video_id = uuid.uuid4()
    ext = info.container if info.container in MEDIA_TYPES else "mp4"
    key = project_key(video_id, "original", f"source.{ext}")
    storage.commit_file(part, key)
    try:
        video = Video(
            id=video_id, owner_id=p.user.id, title=(title or Path(filename).stem)[:200] or "untitled",
            original_filename=filename, storage_key=key, sha256=sha256, size_bytes=size,
            duration_ms=info.duration_ms, has_audio=info.has_audio, width=info.width, height=info.height,
            rotation=info.rotation, container=info.container, video_codec=info.video_codec,
            audio_codec=info.audio_codec, needs_proxy=info.needs_proxy,
            consent_flags={"filming": "UNKNOWN", "article_use": "UNKNOWN", "external_ai": "UNKNOWN"})
        db.add(video)
        db.flush()
        jobrepo.enqueue(db, job_type="PROXY_VIDEO", video_id=video.id, owner_id=p.user.id)
        audit(db, p.user.id, "VIDEO_UPLOAD", "video", video.id)
        db.commit()
    except Exception:
        db.rollback()
        storage.delete_prefix(f"projects/{video_id}")
        raise
    return videos_out(db, p, [video])[0]


@router.get("", response_model=Page)
def list_videos(q: str | None = Query(None, max_length=200), theme: str | None = Query(None, max_length=200),
                performer: str | None = Query(None, max_length=50),
                state: str | None = Query(None, pattern="^(IDLE|PROCESSING|FAILED)$"),
                page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    stmt = select(Video)
    if not p.is_admin:
        shared = select(VideoMember.video_id).where(VideoMember.user_id == p.user.id)
        stmt = stmt.where(or_(Video.owner_id == p.user.id, Video.id.in_(shared)))
    if q:
        like = f"%{q.replace('%', r'\%').replace('_', r'\_')}%"
        stmt = stmt.where(or_(Video.title.ilike(like), Video.theme.ilike(like), Video.original_filename.ilike(like),
                              cast(Video.performer_labels, String).ilike(like)))
    if theme:
        stmt = stmt.where(Video.theme.ilike(f"%{theme.replace('%', r'\%').replace('_', r'\_')}%"))
    if performer:
        stmt = stmt.where(Video.performer_labels.contains([performer]))
    if state == "PROCESSING":
        stmt = stmt.where(_active_jobs(Video.id))
    elif state == "FAILED":
        stmt = stmt.where(~_active_jobs(Video.id), _failed_latest(Video.id))
    elif state == "IDLE":
        stmt = stmt.where(~_active_jobs(Video.id), ~_failed_latest(Video.id))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Video.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page(items=videos_out(db, p, list(rows)), total=total, page=page, page_size=page_size)


@router.get("/{video_id}", response_model=VideoOut)
def get_video_detail(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return videos_out(db, p, [get_video(db, p, video_id, allow_deleting=True)])[0]


@router.patch("/{video_id}", response_model=VideoOut)
def patch_video(video_id: uuid.UUID, body: VideoPatch, p: Principal = Depends(current_principal),
                db: Session = Depends(get_db)):
    video = get_video(db, p, video_id, edit=True, lock=True)
    data = body.model_dump(exclude_unset=True)
    if "consent_flags" in data:
        if not (p.is_admin or video.owner_id == p.user.id):
            raise ApiError(403, "FORBIDDEN", "only the owner or an admin may change consent records")
        audit(db, p.user.id, "VIDEO_CONSENT_UPDATE", "video", video.id)
    for k, v in data.items():
        if v is not None:
            setattr(video, k, v)
    db.commit()
    return videos_out(db, p, [video])[0]


def _file(key: str | None, media_type: str, filename: str | None = None, inline: bool = True) -> FileResponse:
    storage = get_storage()
    if not key or not storage.exists(key):
        raise not_found("file")
    return FileResponse(storage.path(key), media_type=media_type, filename=filename, headers=PRIVATE_HEADERS,
                        content_disposition_type="inline" if inline else "attachment")


@router.get("/{video_id}/stream")
def stream_video(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Authorised playback. FileResponse honours Range requests (206 / 416)."""
    video = get_video(db, p, video_id)
    if video.needs_proxy:
        if not video.proxy_storage_key:
            raise conflict("PROXY_NOT_READY", "playback version is still being prepared")
        return _file(video.proxy_storage_key, "video/mp4")
    return _file(video.storage_key, MEDIA_TYPES.get(video.container or "", "application/octet-stream"))


@router.get("/{video_id}/thumbnail")
def thumbnail(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return _file(get_video(db, p, video_id).thumbnail_key, "image/jpeg")


@router.get("/{video_id}/download")
def download_video(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    video = get_video(db, p, video_id)
    audit(db, p.user.id, "VIDEO_DOWNLOAD", "video", video.id)
    db.commit()
    return _file(video.storage_key, "application/octet-stream", video.original_filename, inline=False)


@router.delete("/{video_id}", status_code=202, response_model=JobAccepted)
def delete_video(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Accepting the request immediately hides the video and stops new jobs; a worker job then stops running
    jobs and removes files, working data and DB rows. Also used to retry a failed deletion."""
    video = get_video(db, p, video_id, owner=True, allow_deleting=True, lock=True)
    video.deletion_state = "DELETING"
    jobrepo.cancel_all_for_video(db, video.id)
    job, _ = jobrepo.enqueue(db, job_type="DELETE_VIDEO", video_id=video.id, owner_id=p.user.id, target_id=video.id)
    audit(db, p.user.id, "VIDEO_DELETE_REQUEST", "video", video.id)
    db.commit()
    return accepted(job)


@router.get("/{video_id}/members", response_model=list[MemberOut])
def list_members(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    video = get_video(db, p, video_id, owner=True)
    return db.scalars(select(VideoMember).where(VideoMember.video_id == video.id)).all()


@router.put("/{video_id}/members", response_model=list[MemberOut])
def set_members(video_id: uuid.UUID, body: list[MemberIn], p: Principal = Depends(current_principal),
                db: Session = Depends(get_db)):
    """Replace the explicit share list (owner or admin only)."""
    video = get_video(db, p, video_id, owner=True, lock=True)
    wanted = {m.user_id: m.permission for m in body if m.user_id != video.owner_id}
    known = set(db.scalars(select(User.id).where(User.id.in_(wanted), User.is_active.is_(True))).all())
    if known != set(wanted):
        raise ApiError(422, "UNKNOWN_USER", "one or more users do not exist")
    for m in db.scalars(select(VideoMember).where(VideoMember.video_id == video.id)).all():
        db.delete(m)
    db.flush()
    db.add_all(VideoMember(video_id=video.id, user_id=u, permission=perm) for u, perm in wanted.items())
    audit(db, p.user.id, "VIDEO_SHARE_UPDATE", "video", video.id)
    db.commit()
    return db.scalars(select(VideoMember).where(VideoMember.video_id == video.id)).all()
