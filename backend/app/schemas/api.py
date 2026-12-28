"""Pydantic request/response schemas (also validate the JSON columns)."""
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Consent = Literal["UNKNOWN", "GRANTED", "DENIED"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str | None = None
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class LoginIn(BaseModel):
    login_id: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class UserOut(ORM):
    id: uuid.UUID
    login_id: str
    role: str
    is_active: bool


class MeOut(BaseModel):
    user: UserOut
    csrf_token: str


class UserCreate(BaseModel):
    login_id: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9_.@-]+$")
    password: str = Field(min_length=12, max_length=200)
    role: Literal["ADMIN", "EDITOR"] = "EDITOR"


class UserPatch(BaseModel):
    password: str | None = Field(None, min_length=12, max_length=200)
    role: Literal["ADMIN", "EDITOR"] | None = None
    is_active: bool | None = None


class ConsentFlags(BaseModel):
    filming: Consent = "UNKNOWN"
    article_use: Consent = "UNKNOWN"
    external_ai: Consent = "UNKNOWN"


class VideoOut(ORM):
    id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    original_filename: str
    sha256: str
    size_bytes: int
    duration_ms: int
    has_audio: bool
    width: int | None
    height: int | None
    rotation: int
    container: str | None
    video_codec: str | None
    audio_codec: str | None
    theme: str
    categories: list[str]
    performer_labels: list[str]
    memo: str
    consent_flags: ConsentFlags
    deletion_state: str
    created_at: datetime
    updated_at: datetime
    has_thumbnail: bool = False
    playable: bool = False
    image_count: int = 0
    transcript_count: int = 0
    processing_state: str = "IDLE"  # IDLE / PROCESSING / FAILED (derived from jobs)
    can_edit: bool = False


class VideoPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    theme: str | None = Field(None, max_length=200)
    categories: list[str] | None = Field(None, max_length=30)
    performer_labels: list[str] | None = Field(None, max_length=30)
    memo: str | None = Field(None, max_length=10000)
    consent_flags: ConsentFlags | None = None

    @field_validator("categories", "performer_labels")
    @classmethod
    def _labels(cls, v):
        if v is not None and any(not (0 < len(x.strip()) <= 50) for x in v):
            raise ValueError("labels must be 1-50 characters")
        return v


class Page(BaseModel):
    items: list[Any]
    total: int
    page: int
    page_size: int


class MemberIn(BaseModel):
    user_id: uuid.UUID
    permission: Literal["VIEW", "EDIT"]


class MemberOut(ORM):
    user_id: uuid.UUID
    permission: str


class JobOut(ORM):
    id: uuid.UUID
    video_id: uuid.UUID | None
    type: str
    status: str
    target_id: uuid.UUID | None
    progress: float | None
    attempts: int
    error_code: str | None
    result: dict[str, Any]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobAccepted(BaseModel):
    job_id: uuid.UUID
    status: str
    status_url: str


class JobCreate(BaseModel):
    type: Literal["TRANSCRIBE", "EXTRACT_FRAMES", "PROXY_VIDEO"]
    language: Literal["ja"] = "ja"
    interval_seconds: int | None = Field(None, ge=1, le=3600)
    max_candidates: int | None = Field(None, ge=1, le=1000)
    use_scene_detection: bool = True
    transcript_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(None, max_length=100)


class RetryIn(BaseModel):
    # Required when the previous outcome at an external provider is unknown (may bill twice).
    acknowledge_possible_duplicate_charge: bool = False


class SegmentOut(ORM):
    segment_id: uuid.UUID = Field(validation_alias="id")
    start_ms: int
    end_ms: int
    speaker_label: str | None
    raw_text: str
    edited_text: str | None
    needs_review: bool


class SectionOut(ORM):
    section_id: uuid.UUID = Field(validation_alias="id")
    title: str
    question: str
    answer: str
    source_segment_ids: list[uuid.UUID]


class TranscriptSummary(ORM):
    transcript_id: uuid.UUID = Field(validation_alias="id")
    video_id: uuid.UUID
    language: str
    revision: int
    provider: str
    model: str | None
    deletion_state: str
    created_at: datetime
    updated_at: datetime


class TranscriptOut(TranscriptSummary):
    segments: list[SegmentOut]
    sections: list[SectionOut]


class SegmentPatch(BaseModel):
    segment_id: uuid.UUID
    edited_text: str | None = Field(None, max_length=20000)
    speaker_label: str | None = Field(None, max_length=50)
    needs_review: bool | None = None


class SectionIn(BaseModel):
    title: str = Field("", max_length=200)
    question: str = Field("", max_length=20000)
    answer: str = Field("", max_length=50000)
    source_segment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=2000)


class TranscriptPatch(BaseModel):
    revision: int  # optimistic concurrency token (If-Match with the ETag is also accepted)
    segments: list[SegmentPatch] = Field(default_factory=list, max_length=20000)
    sections: list[SectionIn] | None = Field(None, max_length=500)  # when given, replaces all sections


class ImageOut(ORM):
    id: uuid.UUID
    video_id: uuid.UUID
    parent_image_id: uuid.UUID | None
    source_job_id: uuid.UUID | None
    kind: str
    origin_kind: str
    is_ai_generated: bool = False
    timestamp_ms: int | None
    width: int
    height: int
    format: str
    size_bytes: int
    selection: str
    auto_extracted: bool
    alt_text: str
    memo: str
    prompt: str | None
    provider: str | None
    model: str | None
    deletion_state: str
    created_at: datetime


class ImagePatch(BaseModel):
    selection: Literal["CANDIDATE", "SELECTED", "REJECTED"] | None = None
    alt_text: str | None = Field(None, max_length=500)
    memo: str | None = Field(None, max_length=2000)


class ExtractIn(BaseModel):
    timestamp_ms: int = Field(ge=0)


Preset = Literal["wide_16_9", "ogp_1200x630", "square_1_1"]


class GenerateIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    preset: Preset = "wide_16_9"
    count: int = Field(1, ge=1, le=10)
    # Explicit confirmations shown in the UI before any generation request is accepted.
    confirm_external_send: bool
    confirm_cost: bool
    confirm_no_personal_info: bool
    idempotency_key: str | None = Field(None, max_length=100)


class GeneratePreview(BaseModel):
    enabled: bool
    disabled_reason: str | None
    provider: str | None
    model: str | None
    sends_data_externally: bool
    external_ai_consent: Consent
    count: int
    estimated_cost: float | None
    currency: str
    images_today: int
    daily_limit: int
    cost_this_month: float
    monthly_budget: float
    max_per_request: int
    presets: dict[str, tuple[int, int]]
    cancel_note: str = "キャンセルしても外部APIの料金が取り消されるとは限りません。"


class Crop(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class DeriveIn(BaseModel):
    crop: Crop | None = None
    preset: Preset | None = None
    max_width: int | None = Field(None, ge=16, le=8000)
    format: Literal["JPEG", "PNG", "WEBP"] = "JPEG"


class ExportIn(BaseModel):
    transcript_id: uuid.UUID | None = None
    formats: list[Literal["md", "txt", "json", "srt"]] = Field(default_factory=lambda: ["md", "txt"], min_length=1)
    image_ids: list[uuid.UUID] | None = Field(None, max_length=1000)  # default: all SELECTED images


class ExportOut(ORM):
    id: uuid.UUID
    video_id: uuid.UUID
    source_job_id: uuid.UUID | None
    size_bytes: int
    expires_at: datetime
    created_at: datetime
