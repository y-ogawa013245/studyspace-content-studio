"""JobRepository: durable PostgreSQL job queue (row locks + SKIP LOCKED, lease, heartbeat, attempt id)."""
import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.core.config import get_settings
from app.models.tables import ACTIVE_JOB_STATUSES, Image, Job, Transcript, UsageRecord, Video, utcnow

# Jobs that call (or may call) a billable external service are never re-run automatically.
NO_AUTO_RETRY = {"GENERATE_IMAGE"}


def compute_input_hash(job_type: str, video_id, target_id, parameters: dict[str, Any], key: str | None) -> str:
    payload = json.dumps([job_type, str(video_id), str(target_id), parameters, key], sort_keys=True,
                         ensure_ascii=False, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def enqueue(db: Session, *, job_type: str, video_id, owner_id, parameters: dict[str, Any] | None = None,
            target_id=None, idempotency_key: str | None = None) -> tuple[Job, bool]:
    """Insert a WAITING job. If an identical job is already active, return it instead: (job, created)."""
    parameters = parameters or {}
    h = compute_input_hash(job_type, video_id, target_id, parameters, idempotency_key)
    existing = db.scalar(select(Job).where(Job.input_hash == h, Job.status.in_(ACTIVE_JOB_STATUSES)))
    if existing:
        return existing, False
    job = Job(type=job_type, video_id=video_id, owner_id=owner_id, parameters=parameters, target_id=target_id,
              input_hash=h, max_attempts=1 if job_type in NO_AUTO_RETRY else get_settings().job_max_attempts)
    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:  # lost the race against a concurrent identical submission
        existing = db.scalar(select(Job).where(Job.input_hash == h, Job.status.in_(ACTIVE_JOB_STATUSES)))
        if existing is None:
            raise
        return existing, False
    return job, True


def claim(db: Session) -> Job | None:
    """Claim one runnable job. Also resolves expired leases. Caller commits."""
    while True:
        job = _claim_once(db)
        if job is not _SWEPT:
            return job


_SWEPT = object()


def _claim_once(db: Session):
    now = utcnow()
    job = db.scalar(
        select(Job)
        .where(or_(
            (Job.status == "WAITING") & (Job.run_after <= now),
            Job.status.in_(("RUNNING", "CANCEL_REQUESTED")) & (Job.lease_until < now),
        ))
        .order_by(Job.created_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    if job.status == "CANCEL_REQUESTED":  # worker died while cancelling
        finish(job, "CANCELLED", None)
        return _SWEPT
    if job.status == "RUNNING":  # lease expired: previous worker is presumed dead
        if job.type in NO_AUTO_RETRY:
            finish(job, "FAILED", "EXTERNAL_OUTCOME_UNKNOWN")
            return _SWEPT
        if job.attempts >= job.max_attempts:
            finish(job, "FAILED", "WORKER_LOST")
            return _SWEPT
    job.status = "RUNNING"
    job.attempts += 1
    job.attempt_id = uuid.uuid4()
    job.started_at = job.started_at or now
    job.heartbeat_at = now
    job.lease_until = now + timedelta(seconds=get_settings().job_lease_seconds)
    job.progress = None
    job.error_code = None
    return job


def finish(job: Job, status: str, error_code: str | None) -> None:
    job.status = status
    job.error_code = error_code
    job.lease_until = None
    job.finished_at = utcnow()
    _on_terminal(job)


def _on_terminal(job: Job) -> None:
    """Keep dependent state consistent when a job ends without success (also for swept/cancelled jobs)."""
    db = object_session(job)
    if db is None or job.status == "COMPLETED":
        return
    if job.type == "GENERATE_IMAGE":
        # Outcome unknown => may have been billed: keep counting it against limits until a human reviews it.
        new = "UNKNOWN" if job.error_code == "EXTERNAL_OUTCOME_UNKNOWN" else "RELEASED"
        db.execute(update(UsageRecord).where(UsageRecord.job_id == job.id, UsageRecord.status == "RESERVED")
                   .values(status=new))
    elif job.type == "DELETE_VIDEO":
        db.execute(update(Video).where(Video.id == job.target_id, Video.deletion_state == "DELETING")
                   .values(deletion_state="DELETE_FAILED"))
    elif job.type == "DELETE_ASSET":
        for model in (Image, Transcript):
            db.execute(update(model).where(model.id == job.target_id, model.deletion_state == "DELETING")
                       .values(deletion_state="DELETE_FAILED"))


def heartbeat(db: Session, job_id, attempt_id, progress: float | None) -> str | None:
    """Extend the lease for this attempt. Returns current status, or None if the attempt lost the job."""
    now = utcnow()
    row = db.execute(
        update(Job)
        .where(Job.id == job_id, Job.attempt_id == attempt_id, Job.status.in_(("RUNNING", "CANCEL_REQUESTED")))
        .values(heartbeat_at=now, lease_until=now + timedelta(seconds=get_settings().job_lease_seconds),
                progress=progress)
        .returning(Job.status)
    ).first()
    return row[0] if row else None


def lock_attempt(db: Session, job_id, attempt_id) -> Job | None:
    """Lock the job row and return it only if this attempt still owns it."""
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None or job.attempt_id != attempt_id or job.status not in ("RUNNING", "CANCEL_REQUESTED"):
        return None
    return job


def complete(job: Job, result: dict[str, Any] | None = None) -> None:
    job.result = result or {}
    job.progress = 1.0
    finish(job, "COMPLETED", None)


def fail(job: Job, error_code: str, *, retryable: bool) -> None:
    if retryable and job.attempts < job.max_attempts and job.type not in NO_AUTO_RETRY:
        job.status = "WAITING"
        job.error_code = error_code
        job.lease_until = None
        job.run_after = utcnow() + timedelta(seconds=min(300, 10 * 2 ** job.attempts))  # capped exponential backoff
    else:
        finish(job, "FAILED", error_code)


def defer(job: Job, seconds: int) -> None:
    """Put a job back without consuming an attempt (e.g. waiting for other jobs to stop)."""
    job.status = "WAITING"
    job.attempts = max(0, job.attempts - 1)
    job.lease_until = None
    job.run_after = utcnow() + timedelta(seconds=seconds)


def request_cancel(db: Session, job: Job) -> Job:
    job = db.scalar(select(Job).where(Job.id == job.id).with_for_update())
    if job.status == "WAITING":
        # No worker holds it: WAITING -> CANCEL_REQUESTED -> CANCELLED collapses into one transaction.
        finish(job, "CANCELLED", None)
    elif job.status == "RUNNING":
        job.status = "CANCEL_REQUESTED"
    return job


def cancel_all_for_video(db: Session, video_id, except_job_id=None) -> None:
    jobs = db.scalars(select(Job).where(Job.video_id == video_id, Job.status.in_(("WAITING", "RUNNING")))
                      .with_for_update()).all()
    for j in jobs:
        if j.id == except_job_id:
            continue
        if j.status == "WAITING":
            finish(j, "CANCELLED", None)
        else:
            j.status = "CANCEL_REQUESTED"


def count_running_for_video(db: Session, video_id, except_job_id) -> int:
    return db.scalar(select(func.count()).select_from(Job).where(
        Job.video_id == video_id, Job.id != except_job_id, Job.status.in_(("RUNNING", "CANCEL_REQUESTED")))) or 0
