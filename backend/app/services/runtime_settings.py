"""Admin-editable settings stored in app_settings. Precedence: environment supplies defaults, secrets and hard
limits (always win); the admin screen may only tighten or tune within them."""
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.tables import AppSetting


class RuntimeSettings(BaseModel):
    frame_interval_seconds: int = Field(30, ge=1, le=3600)
    max_frame_candidates: int = Field(100, ge=1, le=1000)
    ai_image_enabled: bool = False
    ai_image_daily_limit: int = Field(0, ge=0)
    ai_monthly_budget_limit: float = Field(0, ge=0)
    ai_image_unit_cost: float | None = Field(None, ge=0)  # estimate per image; prices are never hard-coded
    ai_currency: str = Field("JPY", max_length=10)
    ai_max_concurrent_jobs: int = Field(1, ge=1, le=10)
    glossary: list[str] = Field(default_factory=list, max_length=500)
    retention_days: int | None = Field(None, ge=1)  # informational: automatic deletion is disabled by default


class RuntimeSettingsPatch(BaseModel):
    frame_interval_seconds: int | None = Field(None, ge=1, le=3600)
    max_frame_candidates: int | None = Field(None, ge=1, le=1000)
    ai_image_enabled: bool | None = None
    ai_image_daily_limit: int | None = Field(None, ge=0)
    ai_monthly_budget_limit: float | None = Field(None, ge=0)
    ai_image_unit_cost: float | None = Field(None, ge=0)
    ai_currency: str | None = Field(None, max_length=10)
    ai_max_concurrent_jobs: int | None = Field(None, ge=1, le=10)
    glossary: list[str] | None = Field(None, max_length=500)
    retention_days: int | None = Field(None, ge=1)


def load(db: Session) -> RuntimeSettings:
    """Effective settings after applying environment hard limits."""
    env = get_settings()
    stored = {r.key: r.value for r in db.scalars(select(AppSetting)).all()}
    base = {"frame_interval_seconds": env.frame_interval_seconds, "max_frame_candidates": env.max_frame_candidates,
            "ai_image_daily_limit": env.ai_image_daily_limit, "ai_monthly_budget_limit": env.ai_monthly_budget_limit}
    rs = RuntimeSettings(**{**base, **{k: v for k, v in stored.items() if k in RuntimeSettings.model_fields}})
    rs.ai_image_enabled = bool(env.ai_image_enabled and rs.ai_image_enabled)  # env is the master switch
    if env.ai_image_daily_limit > 0:
        rs.ai_image_daily_limit = min(rs.ai_image_daily_limit, env.ai_image_daily_limit)
    if env.ai_monthly_budget_limit > 0:
        rs.ai_monthly_budget_limit = min(rs.ai_monthly_budget_limit, env.ai_monthly_budget_limit)
    return rs


def save(db: Session, patch: RuntimeSettingsPatch) -> None:
    for key, value in patch.model_dump(exclude_unset=True).items():
        row = db.get(AppSetting, key)
        if row is None:
            db.add(AppSetting(key=key, value=value))
        else:
            row.value = value
