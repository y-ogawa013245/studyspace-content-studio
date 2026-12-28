"""SQLAlchemy models. IDs are UUIDs, timestamps are stored in UTC (timezone-aware)."""
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB, list[str]: JSONB}


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def ts(**kw) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow, **kw)


# ---- enumerations (stored as strings, guarded by CHECK constraints) ----
ROLES = ("ADMIN", "EDITOR")
DELETION_STATES = ("ACTIVE", "DELETING", "DELETE_FAILED")
JOB_STATUSES = ("WAITING", "RUNNING", "COMPLETED", "FAILED", "CANCEL_REQUESTED", "CANCELLED")
ACTIVE_JOB_STATUSES = ("WAITING", "RUNNING", "CANCEL_REQUESTED")
JOB_TYPES = ("TRANSCRIBE", "PROXY_VIDEO", "EXTRACT_FRAMES", "EXTRACT_FRAME", "GENERATE_IMAGE",
             "FORMAT_TRANSCRIPT", "EXPORT_ZIP", "DELETE_VIDEO", "DELETE_ASSET")
IMAGE_KINDS = ("FRAME", "AI_GENERATED", "DERIVED")
SELECTIONS = ("CANDIDATE", "SELECTED", "REJECTED")
CONSENT_VALUES = ("UNKNOWN", "GRANTED", "DENIED")
MEMBER_PERMISSIONS = ("VIEW", "EDIT")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    login_id: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = ts()
    __table_args__ = (CheckConstraint(_in("role", ROLES), name="ck_users_role"),)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = ts()


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[uuid.UUID] = pk()
    login_id: Mapped[str] = mapped_column(String(100))
    success: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = ts()
    __table_args__ = (Index("ix_login_attempts_login_created", "login_id", "created_at"),)


class Video(Base):
    __tablename__ = "videos"
    id: Mapped[uuid.UUID] = pk()
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    original_filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(500))
    proxy_storage_key: Mapped[str | None] = mapped_column(String(500))
    thumbnail_key: Mapped[str | None] = mapped_column(String(500))
    needs_proxy: Mapped[bool] = mapped_column(Boolean, default=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    duration_ms: Mapped[int] = mapped_column(BigInteger)
    has_audio: Mapped[bool] = mapped_column(Boolean)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    rotation: Mapped[int] = mapped_column(Integer, default=0)
    container: Mapped[str | None] = mapped_column(String(100))
    video_codec: Mapped[str | None] = mapped_column(String(50))
    audio_codec: Mapped[str | None] = mapped_column(String(50))
    theme: Mapped[str] = mapped_column(String(200), default="")
    categories: Mapped[list[str]] = mapped_column(JSONB, default=list)
    performer_labels: Mapped[list[str]] = mapped_column(JSONB, default=list)
    memo: Mapped[str] = mapped_column(Text, default="")
    consent_flags: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    deletion_state: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)
    created_at: Mapped[datetime] = ts(index=True)
    updated_at: Mapped[datetime] = ts(onupdate=utcnow)
    __table_args__ = (
        CheckConstraint(_in("deletion_state", DELETION_STATES), name="ck_videos_deletion_state"),
        CheckConstraint("duration_ms >= 0 AND size_bytes >= 0", name="ck_videos_nonneg"),
    )


class VideoMember(Base):
    __tablename__ = "video_members"
    video_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    permission: Mapped[str] = mapped_column(String(10))
    __table_args__ = (CheckConstraint(_in("permission", MEMBER_PERMISSIONS), name="ck_video_members_perm"),)


class Transcript(Base):
    __tablename__ = "transcripts"
    id: Mapped[uuid.UUID] = pk()
    video_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(100))
    language: Mapped[str] = mapped_column(String(10), default="ja")
    source_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    deletion_state: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    created_at: Mapped[datetime] = ts()
    updated_at: Mapped[datetime] = ts(onupdate=utcnow)
    segments: Mapped[list["TranscriptSegment"]] = relationship(
        order_by="TranscriptSegment.order_index", cascade="all, delete-orphan", passive_deletes=True)
    sections: Mapped[list["InterviewSection"]] = relationship(
        order_by="InterviewSection.order_index", cascade="all, delete-orphan", passive_deletes=True)


class TranscriptSegment(Base):
    __tablename__ = "transcript_segments"
    id: Mapped[uuid.UUID] = pk()
    transcript_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transcripts.id", ondelete="CASCADE"))
    start_ms: Mapped[int] = mapped_column(BigInteger)
    end_ms: Mapped[int] = mapped_column(BigInteger)
    speaker_label: Mapped[str | None] = mapped_column(String(50))
    raw_text: Mapped[str] = mapped_column(Text)  # immutable recognition output
    edited_text: Mapped[str | None] = mapped_column(Text)  # null = not edited
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    order_index: Mapped[int] = mapped_column(Integer)
    __table_args__ = (
        CheckConstraint("start_ms >= 0 AND end_ms > start_ms", name="ck_segments_time"),
        UniqueConstraint("transcript_id", "order_index", name="uq_segments_order"),
    )


class InterviewSection(Base):
    __tablename__ = "interview_sections"
    id: Mapped[uuid.UUID] = pk()
    transcript_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transcripts.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    question: Mapped[str] = mapped_column(Text, default="")
    answer: Mapped[str] = mapped_column(Text, default="")
    source_segment_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    revision: Mapped[int] = mapped_column(Integer, default=1)


class Image(Base):
    __tablename__ = "images"
    id: Mapped[uuid.UUID] = pk()
    video_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    parent_image_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("images.id", ondelete="SET NULL"))
    source_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(20))
    origin_kind: Mapped[str] = mapped_column(String(20))  # FRAME / AI_GENERATED; provenance survives parent deletion
    timestamp_ms: Mapped[int | None] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(String(500))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    format: Mapped[str] = mapped_column(String(10))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    selection: Mapped[str] = mapped_column(String(12), default="CANDIDATE")
    auto_extracted: Mapped[bool] = mapped_column(Boolean, default=False)
    alt_text: Mapped[str] = mapped_column(Text, default="")
    memo: Mapped[str] = mapped_column(Text, default="")
    prompt: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(100))
    phash: Mapped[str | None] = mapped_column(String(16))
    deletion_state: Mapped[str] = mapped_column(String(20), default="ACTIVE")
    created_at: Mapped[datetime] = ts()
    __table_args__ = (
        CheckConstraint(_in("kind", IMAGE_KINDS), name="ck_images_kind"),
        CheckConstraint(_in("selection", SELECTIONS), name="ck_images_selection"),
        CheckConstraint("kind <> 'FRAME' OR timestamp_ms IS NOT NULL", name="ck_images_frame_ts"),
        CheckConstraint("origin_kind <> 'AI_GENERATED' OR timestamp_ms IS NULL", name="ck_images_ai_no_ts"),
    )


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[uuid.UUID] = pk()
    video_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("videos.id", ondelete="SET NULL"), index=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    type: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="WAITING")
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # kept after the target row is gone
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    input_hash: Mapped[str] = mapped_column(String(64))
    progress: Mapped[float | None] = mapped_column(Float)  # null = indeterminate (never fabricated)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    run_after: Mapped[datetime] = ts()
    error_code: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = ts()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(_in("status", JOB_STATUSES), name="ck_jobs_status"),
        CheckConstraint(_in("type", JOB_TYPES), name="ck_jobs_type"),
        Index("ix_jobs_queue", "status", "run_after", "created_at"),
        # Duplicate-submission guard: one active job per identical input.
        Index("uq_jobs_active_input", "input_hash", unique=True,
              postgresql_where=text(_in("status", ACTIVE_JOB_STATUSES))),
    )


class Export(Base):
    __tablename__ = "exports"
    id: Mapped[uuid.UUID] = pk()
    video_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    source_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    storage_key: Mapped[str] = mapped_column(String(500))
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = ts()


class UsageRecord(Base):
    __tablename__ = "usage_records"
    id: Mapped[uuid.UUID] = pk()
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    provider: Mapped[str] = mapped_column(String(50))
    operation: Mapped[str] = mapped_column(String(50))
    amount: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(20))
    estimated_cost: Mapped[float | None] = mapped_column(Float)
    actual_cost: Mapped[float | None] = mapped_column(Float)
    currency: Mapped[str | None] = mapped_column(String(10))
    # RESERVED (counted against limits) -> CONFIRMED / RELEASED / UNKNOWN (outcome not verifiable; still counted)
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = ts(index=True)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = ts(onupdate=utcnow)


class AuditLog(Base):
    """Minimal audit trail. Never contains transcript text, prompts or performer information."""
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = pk()
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(50))
    target_type: Mapped[str | None] = mapped_column(String(30))
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    result: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = ts(index=True)
