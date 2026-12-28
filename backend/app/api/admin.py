import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import Principal, audit, current_principal, require_admin
from app.core import security
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError, conflict, not_found
from app.models.tables import ACTIVE_JOB_STATUSES, AuthSession, Image, Job, UsageRecord, User, Video
from app.providers.image_generation import get_image_provider
from app.providers.storage import get_storage
from app.schemas.api import JobOut, UserCreate, UserOut, UserPatch
from app.services import runtime_settings, usage
from app.services.runtime_settings import RuntimeSettingsPatch

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])
users_router = APIRouter(tags=["users"])


@users_router.get("/users", response_model=list[UserOut])
def directory(_: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Minimal directory of active users (needed to share a video with a specific editor)."""
    return db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.login_id)).all()


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db)):
    return db.scalars(select(User).order_by(User.created_at)).all()


@router.post("/users", status_code=201, response_model=UserOut)
def create_user(body: UserCreate, p: Principal = Depends(require_admin), db: Session = Depends(get_db)):
    user = User(login_id=body.login_id.lower(), password_hash=security.hash_password(body.password), role=body.role)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("LOGIN_ID_TAKEN", "login id is already in use") from None
    audit(db, p.user.id, "USER_CREATE", "user", user.id)
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def patch_user(user_id: uuid.UUID, body: UserPatch, p: Principal = Depends(require_admin),
               db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise not_found("user")
    data = body.model_dump(exclude_unset=True)
    demoting = data.get("role") == "EDITOR" or data.get("is_active") is False
    if demoting and user.role == "ADMIN" and user.is_active:
        others = db.scalar(select(func.count()).select_from(User).where(
            User.role == "ADMIN", User.is_active.is_(True), User.id != user.id))
        if not others:
            raise conflict("LAST_ADMIN", "at least one active administrator is required")
    if data.get("password"):
        user.password_hash = security.hash_password(data["password"])
    if data.get("role"):
        user.role = data["role"]
    if data.get("is_active") is not None:
        user.is_active = data["is_active"]
    if data.get("password") or data.get("is_active") is False or data.get("role"):
        for s in db.scalars(select(AuthSession).where(AuthSession.user_id == user.id)).all():
            if s.id != p.session.id:
                db.delete(s)  # credentials/privileges changed: end the user's other sessions
    audit(db, p.user.id, "USER_UPDATE", "user", user.id)
    db.commit()
    return user


@router.get("/storage")
def storage_usage(db: Session = Depends(get_db)):
    s, storage = get_settings(), get_storage()
    videos = db.execute(select(func.count(), func.coalesce(func.sum(Video.size_bytes), 0))).one()
    images = db.execute(select(func.count(), func.coalesce(func.sum(Image.size_bytes), 0))).one()
    return {
        "video_count": videos[0], "video_bytes": int(videos[1]), "image_count": images[0],
        "image_bytes": int(images[1]), "projects_bytes_on_disk": storage.used_bytes("projects"),
        "tmp_bytes_on_disk": storage.used_bytes("tmp"), "free_disk_bytes": storage.free_bytes(),
        "max_storage_bytes": s.max_storage_bytes or None, "min_free_disk_bytes": s.min_free_disk_bytes,
        "max_upload_bytes": s.max_upload_bytes, "max_duration_seconds": s.max_duration_seconds,
    }


@router.get("/usage")
def ai_usage(db: Session = Depends(get_db)):
    rs = runtime_settings.load(db)
    recent = db.scalars(select(UsageRecord).order_by(UsageRecord.created_at.desc()).limit(100)).all()
    return {
        **usage.image_usage(db), "daily_limit": rs.ai_image_daily_limit, "monthly_budget": rs.ai_monthly_budget_limit,
        "currency": rs.ai_currency,
        "records": [{"id": str(r.id), "job_id": str(r.job_id) if r.job_id else None, "provider": r.provider,
                     "operation": r.operation, "amount": r.amount, "unit": r.unit, "estimated_cost": r.estimated_cost,
                     "actual_cost": r.actual_cost, "currency": r.currency, "status": r.status,
                     "created_at": r.created_at.isoformat()} for r in recent],
    }


def _settings_view(db: Session) -> dict:
    env = get_settings()
    provider = get_image_provider()
    return {
        "effective": runtime_settings.load(db).model_dump(),
        # Read-only: owned by the environment. Secrets are reported only as configured / not configured.
        "environment": {
            "ai_image_enabled": env.ai_image_enabled, "image_generation_provider": env.image_generation_provider or None,
            "image_provider_available": provider is not None,
            "image_generation_api_key_configured": env.image_generation_api_key is not None,
            "ai_image_daily_limit": env.ai_image_daily_limit, "ai_monthly_budget_limit": env.ai_monthly_budget_limit,
            "transcription_provider": env.transcription_provider, "whisper_model": env.whisper_model,
            "whisper_device": env.whisper_device, "worker_concurrency": env.worker_concurrency,
            "max_upload_bytes": env.max_upload_bytes, "max_duration_seconds": env.max_duration_seconds,
            "tmp_retention_hours": env.tmp_retention_hours,
        },
    }


@router.get("/settings")
def get_admin_settings(db: Session = Depends(get_db)):
    return _settings_view(db)


@router.patch("/settings")
def patch_admin_settings(body: RuntimeSettingsPatch, p: Principal = Depends(require_admin),
                         db: Session = Depends(get_db)):
    if body.ai_image_enabled and not get_settings().ai_image_enabled:
        raise ApiError(409, "AI_IMAGE_DISABLED", "AI image generation is disabled by the environment "
                                                 "(AI_IMAGE_ENABLED=false); enable it there after approval")
    runtime_settings.save(db, body)
    audit(db, p.user.id, "SETTINGS_UPDATE", "settings", None)
    db.commit()
    return _settings_view(db)


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(status: str | None = Query(None, pattern="^(WAITING|RUNNING|COMPLETED|FAILED|CANCEL_REQUESTED|CANCELLED)$"),
              limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    stmt = select(Job)
    if status:
        stmt = stmt.where(Job.status == status)
    return db.scalars(stmt.order_by(Job.created_at.desc()).limit(limit)).all()


@router.get("/health")
def detailed_health(db: Session = Depends(get_db)):
    """Operational signals: queue backlog, stale workers, failure counts, disk."""
    from datetime import timedelta

    from app.models.tables import utcnow
    now = utcnow()
    by_status = dict(db.execute(select(Job.status, func.count()).where(
        Job.created_at >= now - timedelta(days=1)).group_by(Job.status)).all())
    oldest = db.scalar(select(func.min(Job.created_at)).where(Job.status == "WAITING"))
    stale = db.scalar(select(func.count()).select_from(Job).where(
        Job.status.in_(ACTIVE_JOB_STATUSES), Job.status != "WAITING", Job.lease_until < now)) or 0
    last_beat = db.scalar(select(func.max(Job.heartbeat_at)))
    return {"jobs_last_24h": by_status, "oldest_waiting_seconds": (now - oldest).total_seconds() if oldest else 0,
            "stale_running_jobs": stale, "last_worker_heartbeat": last_beat.isoformat() if last_beat else None,
            "free_disk_bytes": get_storage().free_bytes(),
            "disk_low": get_storage().free_bytes() < get_settings().min_free_disk_bytes}
