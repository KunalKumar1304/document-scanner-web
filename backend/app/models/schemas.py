"""Pydantic v2 request and response schemas for Phase 4 foundation APIs."""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _require_uuid4(value: UUID) -> UUID:
    if value.version != 4:
        raise ValueError("Identifier must be a valid UUIDv4.")
    return value


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    correlation_id: str
    details: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorDetail


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    service: str
    version: str


class CapabilityState(StrEnum):
    """Exact readiness capability lifecycle states (F4-11 / F4-12)."""

    INSTALLED = "installed"
    IMPORTABLE = "importable"
    OPERATIONAL = "operational"
    UNINITIALIZED = "uninitialized"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"


class CapabilityStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    available: bool
    mandatory: bool
    state: CapabilityState = CapabilityState.UNAVAILABLE
    reason: str | None = None


class DeviceStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cpu: CapabilityStatus
    cuda: CapabilityStatus


class ReadinessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ready: bool
    status: str
    storage_ok: bool
    engines: dict[str, CapabilityStatus]
    devices: DeviceStatus
    ocr_available: bool
    external_ai_enabled: bool
    checks: dict[str, bool]


class SessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ttl_seconds: int | None = Field(default=None, ge=60, le=172800)


class SessionCreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    created_at: datetime
    expires_at: datetime

    @field_validator("session_id")
    @classmethod
    def _check_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class SessionDeleteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID
    deleted: bool = True
    files_removed: int = Field(ge=0)

    @field_validator("session_id")
    @classmethod
    def _check_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class ImageUploadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: UUID
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    format: str
    preview_url: str

    @field_validator("image_id")
    @classmethod
    def _check_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class ImageDeleteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: UUID
    deleted: bool = True

    @field_validator("image_id")
    @classmethod
    def _check_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


TERMINAL_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {
        JobStatus.COMPLETED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
        JobStatus.TIMED_OUT,
    }
)


class JobScope(StrEnum):
    SESSION = "session"
    OPERATOR = "operator"


class JobSubmitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    status: JobStatus = JobStatus.QUEUED

    @field_validator("job_id")
    @classmethod
    def _check_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class JobStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    scope: JobScope
    session_id: UUID | None = None
    kind: str
    status: JobStatus
    progress_pct: float = Field(ge=0.0, le=100.0)
    result_ref: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("job_id")
    @classmethod
    def _check_job_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)

    @field_validator("session_id")
    @classmethod
    def _check_session_v4(cls, value: UUID | None) -> UUID | None:
        return _require_uuid4(value) if value is not None else None


class JobCancelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: UUID
    scope: JobScope
    status: JobStatus

    @field_validator("job_id")
    @classmethod
    def _check_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


# ---------------------------------------------------------------------------
# Phase 6 & Phase 7 Stage 1 Scanning, Enhancement & Export DTOs
# (SRS v1.3 API-05/07/08/09/10/19/20)
# ---------------------------------------------------------------------------

ImageVariant = Literal[
    "original",
    "warped",
    "warped_preview",
    "warped_preview_live",
    "enhanced",
    "enhanced_preview",
]
EnhanceModeSchema = Literal[
    "original",
    "colour",
    "grayscale",
    "otsu",
    "adaptive_threshold",
]
AspectModeSchema = Literal["auto", "a4", "letter"]
ExportFormatSchema = Literal["jpeg", "png", "pdf"]
PdfPageSizeSchema = Literal["auto", "a4", "letter"]


def _validate_corner_pairs(value: Any, *, allow_none: bool = True) -> Any:
    if value is None:
        if allow_none:
            return None
        raise ValueError("corners must contain exactly 4 [x, y] pairs.")
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("corners must contain exactly 4 [x, y] pairs.")
    for pt in value:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            raise ValueError("Each corner must be an [x, y] pair.")
        for coord in pt:
            if isinstance(coord, bool) or not isinstance(coord, (int, float)):
                raise ValueError(
                    "Corner coordinates must be finite numbers, not booleans."
                )
            if not math.isfinite(float(coord)):
                raise ValueError("Corner coordinates must be finite numbers.")
    return value


class CandidateQuadSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corners: list[list[float]] = Field(min_length=4, max_length=4)
    confidence: float = Field(ge=0.0, le=1.0)
    is_clipped: bool = False


class DetectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diagnostic: bool = False
    max_candidates: int = Field(default=5, ge=1, le=10)

    @field_validator("diagnostic", mode="before")
    @classmethod
    def _check_diagnostic_bool(cls, value: Any) -> Any:
        if not isinstance(value, bool):
            raise ValueError("diagnostic must be a strict boolean.")
        return value

    @field_validator("max_candidates", mode="before")
    @classmethod
    def _check_max_candidates_int(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("max_candidates must be an integer, not a boolean.")
        return value


class DetectResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corners: list[list[float]] = Field(min_length=4, max_length=4)
    confidence: float = Field(ge=0.0, le=1.0)
    auto_detected: bool
    is_clipped: bool = False
    needs_manual_review: bool = False
    pipeline_id: str
    pipeline_version: str
    is_provisional: bool = True
    failure_reason: str | None = None
    candidates: list[CandidateQuadSchema] | None = None
    stage_path: list[str] | None = None
    timings_ms: dict[str, float] | None = None


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corners: list[list[float]] | None = Field(default=None, min_length=4, max_length=4)
    trim_margin_px: int = Field(default=0, ge=0, le=5)
    # Single rotation_deg field in [-180.0, 180.0), clockwise positive.
    rotation_deg: float = Field(default=0.0, ge=-180.0, lt=180.0)
    auto_align: bool = False
    aspect_mode: AspectModeSchema = "auto"
    preview_only: bool = False

    @field_validator("corners", mode="before")
    @classmethod
    def _check_corner_pairs(cls, value: Any) -> Any:
        return _validate_corner_pairs(value, allow_none=True)

    @field_validator("rotation_deg", mode="before")
    @classmethod
    def _check_rotation_deg(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("rotation_deg must be a finite number, not a boolean.")
        if not math.isfinite(float(value)):
            raise ValueError("rotation_deg must be a finite number.")
        return value


class ScanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scan_id: UUID
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    preview_url: str
    ordered_corners: list[list[float]] = Field(min_length=4, max_length=4)
    auto_detected: bool
    applied_rotation_deg: float = 0.0
    deskew_angle_deg: float = 0.0
    aspect_mode: AspectModeSchema = "auto"
    preview_only: bool = False
    timings_ms: dict[str, float] | None = None

    @field_validator("scan_id")
    @classmethod
    def _check_scan_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class CornersUpdateRequest(BaseModel):
    """PUT /api/v1/sessions/{session_id}/images/{image_id}/corners (API-10)."""

    model_config = ConfigDict(extra="forbid")

    corners: list[list[float]] = Field(min_length=4, max_length=4)

    @field_validator("corners", mode="before")
    @classmethod
    def _check_corner_pairs(cls, value: Any) -> Any:
        return _validate_corner_pairs(value, allow_none=False)


class CornersUpdateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corners: list[list[float]] = Field(min_length=4, max_length=4)
    is_valid: bool = True
    preview_url: str


class EnhanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: EnhanceModeSchema = "original"
    brightness: float = Field(default=0.0, ge=-100.0, le=100.0)
    contrast: float = Field(default=1.0, ge=0.5, le=2.5)
    sharpen: float = Field(default=0.0, ge=0.0, le=2.0)
    clahe: bool = False
    clahe_clip_limit: float = Field(default=2.0, ge=1.0, le=4.0)
    shadow: bool = False
    denoise: float = Field(default=0.0, ge=0.0, le=1.0)
    adaptive_block_size: int | None = Field(default=None, ge=3, le=255)
    adaptive_c: float = Field(default=10.0, ge=-50.0, le=50.0)

    @field_validator(
        "brightness",
        "contrast",
        "sharpen",
        "clahe_clip_limit",
        "denoise",
        "adaptive_c",
        mode="before",
    )
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Numeric enhancement parameters must be finite numbers.")
        if not math.isfinite(float(value)):
            raise ValueError("Numeric enhancement parameters must be finite numbers.")
        return value

    @field_validator("adaptive_block_size", mode="before")
    @classmethod
    def _check_adaptive_block_size(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("adaptive_block_size must be an odd integer >= 3.")
        if value % 2 == 0:
            raise ValueError("adaptive_block_size must be an odd integer.")
        return value


class EnhanceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scan_id: UUID
    preview_url: str
    applied_params: dict[str, Any]
    timings_ms: dict[str, float] | None = None

    @field_validator("scan_id")
    @classmethod
    def _check_enhance_scan_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: UUID
    format: ExportFormatSchema
    quality: int = Field(default=90, ge=10, le=100)
    pdf_page_size: PdfPageSizeSchema = "auto"
    filename: str | None = Field(default=None, max_length=120)

    @field_validator("image_id")
    @classmethod
    def _check_export_image_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)

    @field_validator("quality", mode="before")
    @classmethod
    def _reject_bool_quality(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("quality must be an integer, not a boolean.")
        return value


class ExportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_id: UUID
    download_url: str
    filename: str
    format: ExportFormatSchema
    size_bytes: int = Field(ge=1)

    @field_validator("export_id")
    @classmethod
    def _check_export_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)
