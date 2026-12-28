import uuid

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, audit, current_principal, get_transcript, get_video
from app.api.videos import PRIVATE_HEADERS, accepted
from app.core.db import get_db
from app.core.errors import ApiError, conflict
from app.models.tables import InterviewSection, Transcript
from app.schemas.api import JobAccepted, TranscriptOut, TranscriptPatch, TranscriptSummary
from app.services import assets, transcript_export

router = APIRouter(tags=["transcripts"])


def _etag(t: Transcript) -> str:
    return f'"{t.id}:{t.revision}"'


@router.get("/videos/{video_id}/transcripts", response_model=list[TranscriptSummary])
def list_transcripts(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    video = get_video(db, p, video_id)
    return db.scalars(select(Transcript).where(Transcript.video_id == video.id, Transcript.deletion_state != "DELETING")
                      .order_by(Transcript.created_at.desc())).all()


@router.get("/transcripts/{transcript_id}", response_model=TranscriptOut)
def get_one(transcript_id: uuid.UUID, response: Response, p: Principal = Depends(current_principal),
            db: Session = Depends(get_db)):
    t, _ = get_transcript(db, p, transcript_id)
    response.headers["ETag"] = _etag(t)
    return t


@router.patch("/transcripts/{transcript_id}", response_model=TranscriptOut)
def patch_one(transcript_id: uuid.UUID, body: TranscriptPatch, response: Response,
              if_match: str | None = Header(None), p: Principal = Depends(current_principal),
              db: Session = Depends(get_db)):
    """Save edits. `raw_text` is immutable; edits go to `edited_text` (null = unedited). The row is locked and
    the caller's revision compared, so a concurrent edit yields 409 instead of a silent overwrite."""
    t, _ = get_transcript(db, p, transcript_id, edit=True, lock=True)
    if body.revision != t.revision or (if_match is not None and if_match.strip() != _etag(t)):
        raise conflict("REVISION_CONFLICT", "the transcript was changed by someone else",
                       {"current_revision": t.revision})
    by_id = {s.id: s for s in t.segments}
    for patch in body.segments:
        seg = by_id.get(patch.segment_id)
        if seg is None:
            raise ApiError(422, "UNKNOWN_SEGMENT", "segment does not belong to this transcript")
        data = patch.model_dump(exclude_unset=True)
        if "edited_text" in data:
            seg.edited_text = data["edited_text"]
        if "speaker_label" in data:
            seg.speaker_label = (data["speaker_label"] or "").strip() or None
        if data.get("needs_review") is not None:
            seg.needs_review = data["needs_review"]
    if body.sections is not None:
        for sec in body.sections:
            if any(i not in by_id for i in sec.source_segment_ids):
                raise ApiError(422, "UNKNOWN_SEGMENT", "section references a segment of another transcript")
        t.sections.clear()
        db.flush()
        t.sections.extend(InterviewSection(
            transcript_id=t.id, title=s.title, question=s.question, answer=s.answer, order_index=i,
            source_segment_ids=[str(x) for x in s.source_segment_ids], revision=t.revision + 1,
        ) for i, s in enumerate(body.sections))
    t.revision += 1
    audit(db, p.user.id, "TRANSCRIPT_EDIT", "transcript", t.id)
    db.commit()
    response.headers["ETag"] = _etag(t)
    return t


@router.delete("/transcripts/{transcript_id}", status_code=202, response_model=JobAccepted)
def delete_one(transcript_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    t, _ = get_transcript(db, p, transcript_id, edit=True, lock=True)
    job = assets.request_delete(db, p, "transcript", t)
    audit(db, p.user.id, "TRANSCRIPT_DELETE_REQUEST", "transcript", t.id)
    db.commit()
    return accepted(job)


@router.get("/transcripts/{transcript_id}/export")
def export(transcript_id: uuid.UUID, format: str = Query("md", pattern="^(txt|md|json|srt)$"),
           p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    t, video = get_transcript(db, p, transcript_id)
    content, media_type, ext = transcript_export.render(t, video, format)
    audit(db, p.user.id, "TRANSCRIPT_EXPORT", "transcript", t.id)
    db.commit()
    headers = {**PRIVATE_HEADERS, "Content-Disposition": f'attachment; filename="transcript-{t.id.hex[:8]}-r{t.revision}.{ext}"'}
    return Response(content=content.encode("utf-8"), media_type=media_type, headers=headers)
