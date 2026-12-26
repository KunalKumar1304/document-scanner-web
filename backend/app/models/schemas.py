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
# Phase 6 V1 Scanning, Enhancement & Export DTOs (SRS v1.3 API-05/07/08/09/19/20)
# ---------------------------------------------------------------------------

ImageVariant = Literal[
    "original",
    "warped",
    "warped_preview",
    "enhanced",
    "enhanced_preview",
]
EnhanceModeSchema = Literal["original", "colour", "grayscale", "otsu"]
ExportFormatSchema = Literal["jpeg", "png", "pdf"]
PdfPageSizeSchema = Literal["auto", "a4", "letter"]


class DetectResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corners: list[list[float]] = Field(min_length=4, max_length=4)
    confidence: float = Field(ge=0.0, le=1.0)
    auto_detected: bool
    is_clipped: bool = False
    pipeline_id: str
    pipeline_version: str
    is_provisional: bool = True
    failure_reason: str | None = None


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    corners: list[list[float]] | None = Field(default=None, min_length=4, max_length=4)
    trim_margin_px: int = Field(default=0, ge=0, le=5)

    @field_validator("corners", mode="before")
    @classmethod
    def _check_corner_pairs(cls, value: Any) -> Any:
        if value is None:
            return None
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


class ScanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scan_id: UUID
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    preview_url: str
    ordered_corners: list[list[float]] = Field(min_length=4, max_length=4)
    auto_detected: bool

    @field_validator("scan_id")
    @classmethod
    def _check_scan_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class EnhanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: EnhanceModeSchema = "original"
    brightness: float = Field(default=0.0, ge=-100.0, le=100.0)
    contrast: float = Field(default=1.0, ge=0.5, le=2.5)
    sharpen: float = Field(default=0.0, ge=0.0, le=2.0)

    @field_validator("brightness", "contrast", "sharpen", mode="before")
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Numeric enhancement parameters must not be booleans.")
        return value


class EnhanceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scan_id: UUID
    preview_url: str
    applied_params: dict[str, Any]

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
