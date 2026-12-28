"""Environment-driven settings. Secrets and hard limits always come from the environment."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "production", "test"] = "development"
    app_base_url: str = "http://localhost:5173"
    database_url: str = "postgresql+psycopg://studio@127.0.0.1:54329/studio"
    session_secret: SecretStr = SecretStr("dev-only-insecure-secret")
    session_ttl_hours: int = 12
    login_max_failures: int = 5
    login_lockout_minutes: int = 15

    storage_root: Path = Path("./data")
    max_upload_bytes: int = 2 * 1024**3
    max_duration_seconds: int = 7200
    max_storage_bytes: int = 0  # 0 = not yet decided (no quota beyond free-disk check)
    min_free_disk_bytes: int = 1024**3
    tmp_retention_hours: int = 24
    export_ttl_hours: int = 24

    worker_concurrency: int = 1
    job_lease_seconds: int = 60
    job_max_attempts: int = 3
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    ffmpeg_threads: int = 2
    ffmpeg_timeout_seconds: int = 4 * 3600
    subprocess_memory_limit_bytes: int = 0  # POSIX only; 0 = unlimited

    transcription_provider: str = "local_whisper"
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"

    frame_interval_seconds: int = 30
    max_frame_candidates: int = 100

    ai_image_enabled: bool = False
    image_generation_provider: str = ""
    image_generation_api_key: SecretStr | None = None
    ai_image_daily_limit: int = 0
    ai_monthly_budget_limit: float = 0.0
    ai_image_max_per_request: int = 4

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    def validate_for_production(self) -> None:
        if self.is_production and self.session_secret.get_secret_value() == "dev-only-insecure-secret":
            raise RuntimeError("SESSION_SECRET must be set in production")


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.validate_for_production()
    return s
