import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Principal, audit, current_principal, get_video
from app.api.videos import accepted, ensure_capacity
from app.core.db import get_db
from app.core.errors import ApiError, conflict, not_found
from app.models.tables import Job, Transcript
from app.repositories import jobs as jobrepo
from app.schemas.api import JobAccepted, JobCreate, JobOut, RetryIn
from app.services import assets, generation

router = APIRouter(tags=["jobs"])


def _get_job(db: Session, p: Principal, job_id: uuid.UUID, *, edit: bool = False) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise not_found("job")
    if job.video_id is None:  # target already deleted: only the requester/admin may still see the record
        if not (p.is_admin or job.owner_id == p.user.id):
            raise not_found("job")
        return job
    try:
        get_video(db, p, job.video_id, edit=edit, allow_deleting=True)
    except ApiError as e:
        raise not_found("job") if e.status == 404 else e from None
    return job


@router.post("/videos/{video_id}/jobs", status_code=202, response_model=JobAccepted)
def create_job(video_id: uuid.UUID, body: JobCreate,
               p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    video = get_video(db, p, video_id, edit=True, lock=True)
    ensure_capacity(db)
    params: dict = {}
    if body.type == "TRANSCRIBE":
        if not video.has_audio:
            raise conflict("NO_AUDIO_TRACK", "this video has no audio track; only image extraction is available")
        params = {"language": body.language}
    elif body.type == "EXTRACT_FRAMES":
        params = {"interval_seconds": body.interval_seconds, "max_candidates": body.max_candidates,
                  "use_scene_detection": body.use_scene_detection}
        if body.transcript_id:
            t = db.get(Transcript, body.transcript_id)
            if t is None or t.video_id != video.id or t.deletion_state != "ACTIVE":
                raise ApiError(422, "INVALID_TRANSCRIPT", "transcript does not belong to this video")
            # Pin the dependency to an exact, already-successful artefact version.
            params |= {"transcript_id": str(t.id), "transcript_revision": t.revision}
    job, created = jobrepo.enqueue(db, job_type=body.type, video_id=video.id, owner_id=p.user.id,
                                   parameters=params, idempotency_key=body.idempotency_key)
    if created:
        audit(db, p.user.id, f"JOB_{body.type}", "video", video.id)
    db.commit()
    return accepted(job)


@router.get("/videos/{video_id}/jobs", response_model=list[JobOut])
def list_video_jobs(video_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    video = get_video(db, p, video_id, allow_deleting=True)
    return db.scalars(select(Job).where(Job.video_id == video.id).order_by(Job.created_at.desc()).limit(200)).all()


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return _get_job(db, p, job_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Request a stop. For external AI jobs, cancelling does not guarantee that charges are reversed."""
    job = _get_job(db, p, job_id, edit=True)
    if job.type in ("DELETE_VIDEO", "DELETE_ASSET"):
        raise conflict("NOT_CANCELLABLE", "deletion jobs cannot be cancelled")
    job = db.scalar(select(Job).where(Job.id == job.id).with_for_update())
    if job.status not in ("WAITING", "RUNNING", "CANCEL_REQUESTED"):
        raise conflict("INVALID_JOB_STATE", "job has already finished")
    job = jobrepo.request_cancel(db, job)
    audit(db, p.user.id, "JOB_CANCEL", "job", job.id)
    db.commit()
    return job


@router.post("/jobs/{job_id}/retry", status_code=202, response_model=JobAccepted)
def retry_job(job_id: uuid.UUID, body: RetryIn | None = None, p: Principal = Depends(current_principal),
              db: Session = Depends(get_db)):
    """Re-run a FAILED/CANCELLED job as a new job; existing artefacts are kept."""
    old = _get_job(db, p, job_id, edit=True)
    if old.status not in ("FAILED", "CANCELLED"):
        raise conflict("INVALID_JOB_STATE", "only failed or cancelled jobs can be retried")
    if old.video_id is None:
        raise conflict("TARGET_DELETED", "the target no longer exists")
    if old.type == "DELETE_VIDEO":
        video = get_video(db, p, old.video_id, owner=True, allow_deleting=True, lock=True)
        video.deletion_state = "DELETING"
        job, _ = jobrepo.enqueue(db, job_type="DELETE_VIDEO", video_id=video.id, owner_id=p.user.id,
                                 target_id=video.id)
    else:
        video = get_video(db, p, old.video_id, edit=True, lock=True)
        ensure_capacity(db)
        if old.type == "GENERATE_IMAGE":
            if old.error_code == "EXTERNAL_OUTCOME_UNKNOWN" and not (body and body.acknowledge_possible_duplicate_charge):
                raise conflict("DUPLICATE_CHARGE_RISK",
                               "the previous request may already have been billed; check the provider, then "
                               "retry with acknowledge_possible_duplicate_charge=true")
            job = generation.submit(db, p, video, dict(old.parameters), idempotency_key=f"retry:{old.id}")
        elif old.type == "DELETE_ASSET":
            job = assets.resubmit_delete(db, p, old)
        else:
            job, _ = jobrepo.enqueue(db, job_type=old.type, video_id=video.id, owner_id=p.user.id,
                                     parameters=dict(old.parameters), target_id=old.target_id)
    audit(db, p.user.id, "JOB_RETRY", "job", old.id)
    db.commit()
    return accepted(job)
