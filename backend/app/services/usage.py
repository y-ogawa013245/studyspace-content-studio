"""External-AI usage accounting and limits. Estimates and actuals are recorded separately."""
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.models.tables import ACTIVE_JOB_STATUSES, Job, UsageRecord
from app.services.runtime_settings import RuntimeSettings

JST = timezone(timedelta(hours=9))
COUNTED = ("RESERVED", "CONFIRMED", "UNKNOWN")  # UNKNOWN may have been billed, so it still counts
OP_IMAGE = "image_generation"


def _period_starts() -> tuple[datetime, datetime]:
    now = datetime.now(JST)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return day.astimezone(UTC), day.replace(day=1).astimezone(UTC)


def image_usage(db: Session) -> dict:
    day, month = _period_starts()
    used_today = db.scalar(select(func.coalesce(func.sum(UsageRecord.amount), 0)).where(
        UsageRecord.operation == OP_IMAGE, UsageRecord.status.in_(COUNTED), UsageRecord.created_at >= day)) or 0
    cost = func.coalesce(UsageRecord.actual_cost, UsageRecord.estimated_cost, 0)
    spent = db.scalar(select(func.coalesce(func.sum(cost), 0)).where(
        UsageRecord.operation == OP_IMAGE, UsageRecord.status.in_(COUNTED), UsageRecord.created_at >= month)) or 0
    return {"images_today": int(used_today), "cost_this_month": float(spent)}


def estimate_cost(rs: RuntimeSettings, count: int) -> float | None:
    return None if rs.ai_image_unit_cost is None else round(rs.ai_image_unit_cost * count, 4)


def reserve_image_generation(db: Session, rs: RuntimeSettings, *, count: int, provider: str, user_id) -> UsageRecord:
    """Check limits and reserve usage atomically (advisory lock serialises concurrent requests)."""
    db.execute(text("SELECT pg_advisory_xact_lock(727001)"))
    used = image_usage(db)
    if used["images_today"] + count > rs.ai_image_daily_limit:
        raise ApiError(429, "DAILY_LIMIT_EXCEEDED", "daily image generation limit exceeded")
    est = estimate_cost(rs, count)
    if (est or 0) > 0 and used["cost_this_month"] + est > rs.ai_monthly_budget_limit:
        raise ApiError(429, "BUDGET_EXCEEDED", "monthly budget exceeded")
    active = db.scalar(select(func.count()).select_from(Job).where(
        Job.type == "GENERATE_IMAGE", Job.status.in_(ACTIVE_JOB_STATUSES))) or 0
    if active >= rs.ai_max_concurrent_jobs:
        raise ApiError(429, "CONCURRENCY_LIMIT", "too many image generation jobs in progress")
    rec = UsageRecord(user_id=user_id, provider=provider, operation=OP_IMAGE, amount=count, unit="image",
                      estimated_cost=est, currency=rs.ai_currency, status="RESERVED")
    db.add(rec)
    return rec
