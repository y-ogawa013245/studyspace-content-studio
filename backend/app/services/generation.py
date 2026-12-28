"""AI image generation gatekeeping: feature switch, consent, confirmations, limits, usage reservation."""
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ApiError, conflict
from app.models.tables import Job, Video
from app.providers.image_generation import get_image_provider
from app.repositories import jobs as jobrepo
from app.schemas.api import GeneratePreview
from app.services import imaging, runtime_settings, usage


def _state(db: Session):
    rs = runtime_settings.load(db)
    provider = get_image_provider()
    reason = None
    if not get_settings().ai_image_enabled:
        reason = "DISABLED_BY_ENVIRONMENT"
    elif not rs.ai_image_enabled:
        reason = "DISABLED_BY_ADMIN"
    elif provider is None:
        reason = "PROVIDER_NOT_SELECTED"
    return rs, provider, reason


def preview(db: Session, video: Video, count: int) -> GeneratePreview:
    rs, provider, reason = _state(db)
    used = usage.image_usage(db)
    return GeneratePreview(
        enabled=reason is None, disabled_reason=reason, provider=provider.name if provider else None,
        model=provider.model if provider else None, sends_data_externally=bool(provider and provider.is_external),
        external_ai_consent=(video.consent_flags or {}).get("external_ai", "UNKNOWN"), count=count,
        estimated_cost=usage.estimate_cost(rs, count), currency=rs.ai_currency, images_today=used["images_today"],
        daily_limit=rs.ai_image_daily_limit, cost_this_month=used["cost_this_month"],
        monthly_budget=rs.ai_monthly_budget_limit, max_per_request=get_settings().ai_image_max_per_request,
        presets=imaging.PRESETS)


def submit(db: Session, p, video: Video, params: dict, idempotency_key: str | None) -> Job:
    """Validate and enqueue a GENERATE_IMAGE job. params: prompt, preset, count (confirmations already checked)."""
    rs, provider, reason = _state(db)
    if reason:
        raise conflict("AI_IMAGE_DISABLED", "AI image generation is disabled", {"reason": reason})
    if provider.is_external and (video.consent_flags or {}).get("external_ai") != "GRANTED":
        raise conflict("EXTERNAL_AI_NOT_PERMITTED", "external AI processing is not permitted for this video")
    count = int(params["count"])
    if count > get_settings().ai_image_max_per_request:
        raise ApiError(429, "COUNT_LIMIT_EXCEEDED", "too many images requested at once")
    clean = {"prompt": params["prompt"], "preset": params["preset"], "count": count}
    h = jobrepo.compute_input_hash("GENERATE_IMAGE", video.id, None, clean, idempotency_key)
    from sqlalchemy import select

    from app.models.tables import ACTIVE_JOB_STATUSES
    dup = db.scalar(select(Job).where(Job.input_hash == h, Job.status.in_(ACTIVE_JOB_STATUSES)))
    if dup:  # double-click / repeated submit: no second reservation, no second charge
        return dup
    rec = usage.reserve_image_generation(db, rs, count=count, provider=provider.name, user_id=p.user.id)
    job, created = jobrepo.enqueue(db, job_type="GENERATE_IMAGE", video_id=video.id, owner_id=p.user.id,
                                   parameters=clean, idempotency_key=idempotency_key)
    if created:
        rec.job_id = job.id
    else:
        db.delete(rec)
    return job
