"""Pydantic v2 request and response schemas for Phase 4 foundation APIs."""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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
    "thumbnail",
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
ExportRequestFormatSchema = Literal["jpeg", "png", "pdf", "zip", "searchable_pdf"]
ExportResponseFormatSchema = Literal["jpeg", "png", "pdf", "zip"]
PdfPageSizeSchema = Literal["auto", "a4", "letter"]
ExtendedPdfPageSizeSchema = Literal["original", "auto", "a4", "letter", "id_card"]
FitModeSchema = Literal["contain", "cover", "stretch"]
QualityTierSchema = Literal["compact", "balanced", "archival"]
PdfCompressionSchema = Literal["jpeg", "flate"]
ZipItemFormatSchema = Literal["jpeg", "png", "pdf"]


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


class ExportSkippedItemSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: str
    reason_code: str


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: UUID | None = None
    page_ids: list[UUID] | None = None
    batch_id: UUID | None = None
    format: ExportRequestFormatSchema
    item_format: ZipItemFormatSchema = "jpeg"
    quality: int | None = Field(default=None, ge=10, le=100)
    quality_tier: QualityTierSchema | None = None
    dpi: int = 150
    pdf_page_size: ExtendedPdfPageSizeSchema = "auto"
    fit_mode: FitModeSchema = "contain"
    compression: PdfCompressionSchema = "jpeg"
    png_compress_level: int = Field(default=6, ge=0, le=9)
    filename: str | None = Field(default=None, max_length=120)
    naming_pattern: str | None = Field(default=None, max_length=80)

    @field_validator("image_id", "batch_id")
    @classmethod
    def _check_optional_export_uuid_v4(cls, value: UUID | None) -> UUID | None:
        return _require_uuid4(value) if value is not None else None

    @field_validator("page_ids")
    @classmethod
    def _check_export_page_ids_v4(cls, value: list[UUID] | None) -> list[UUID] | None:
        return _require_uuid4_list(value) if value is not None else None

    @field_validator("quality", mode="before")
    @classmethod
    def _reject_bool_quality(cls, value: Any) -> Any:
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int)
        ):
            raise ValueError("quality must be an integer, not a boolean.")
        return value

    @field_validator("dpi", mode="before")
    @classmethod
    def _check_dpi(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("dpi must be an integer (150, 200, or 300).")
        if value not in (150, 200, 300):
            raise ValueError("dpi must be one of 150, 200, or 300.")
        return value

    @field_validator("png_compress_level", mode="before")
    @classmethod
    def _check_png_compress_level(cls, value: Any) -> Any:
        return _check_strict_int(value, "png_compress_level")

    @model_validator(mode="after")
    def _validate_export_mode(self) -> ExportRequest:
        selected = sum(
            x is not None for x in (self.image_id, self.page_ids, self.batch_id)
        )
        if selected != 1:
            raise ValueError(
                "Exactly one of image_id, page_ids, or batch_id must be specified."
            )
        if self.format == "searchable_pdf":
            return self
        if self.image_id is not None:
            if self.format not in ("jpeg", "png", "pdf"):
                raise ValueError("Single-image export supports jpeg, png, or pdf.")
            if self.pdf_page_size not in ("auto", "a4", "letter"):
                raise ValueError(
                    "Single-image PDF page_size must be auto, a4, or letter."
                )
        else:
            if self.page_ids is not None:
                if not self.page_ids:
                    raise ValueError("page_ids must not be empty.")
                if len(set(self.page_ids)) != len(self.page_ids):
                    raise ValueError("page_ids must not contain duplicates.")
            if self.format not in ("pdf", "zip"):
                raise ValueError("Multi-page/batch export supports pdf or zip.")
        return self


class ExportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_id: UUID
    download_url: str
    filename: str
    format: ExportResponseFormatSchema
    size_bytes: int = Field(ge=1)
    page_count: int = Field(default=1, ge=1)
    skipped_items: list[ExportSkippedItemSchema] = Field(default_factory=list)

    @field_validator("export_id")
    @classmethod
    def _check_export_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


# ---------------------------------------------------------------------------
# Phase 8 Stage 1 Batch Upload & Multi-Page Management DTOs
# (SRS v1.3 API-04b, API-18, D1/D3)
# ---------------------------------------------------------------------------

PageRotationSchema = Literal[0, 90, 180, 270]


def _require_uuid4_list(values: list[UUID]) -> list[UUID]:
    for item in values:
        _require_uuid4(item)
    return values


def _check_strict_bool(value: Any, field_name: str) -> Any:
    if not isinstance(value, bool):
        raise ValueError(f"{field_name} must be a strict boolean.")
    return value


def _check_strict_int(value: Any, field_name: str, *, allow_none: bool = False) -> Any:
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer, not a boolean.")
    return value


class BatchUploadItemResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    status: Literal["succeeded", "failed"]
    image: ImageUploadResponse | None = None
    error: ErrorDetail | None = None


class BatchUploadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int = Field(ge=1)
    succeeded_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    results: list[BatchUploadItemResult]


class PageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_id: UUID
    image_id: UUID
    order_index: int = Field(ge=0)
    rotation_deg: PageRotationSchema
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    warped_width: int | None = None
    warped_height: int | None = None
    has_warped: bool
    has_enhanced: bool
    auto_detected: bool | None = None
    auto_detected_corners: list[list[float]] | None = None
    manual_corners: list[list[float]] | None = None
    detection_confidence: float | None = None
    is_clipped: bool = False
    needs_manual_review: bool = False
    is_provisional: bool = True
    state_revision: int = Field(ge=0)
    active_batch_id: UUID | None = None
    thumbnail_url: str
    created_at: datetime
    updated_at: datetime

    @field_validator("page_id", "image_id")
    @classmethod
    def _check_page_uuids(cls, value: UUID) -> UUID:
        return _require_uuid4(value)

    @field_validator("active_batch_id")
    @classmethod
    def _check_optional_batch_uuid(cls, value: UUID | None) -> UUID | None:
        return _require_uuid4(value) if value is not None else None


class PagesListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pages: list[PageResponse]
    total_pages: int = Field(ge=0)
    max_pages: int = Field(ge=1)


class PagesUpdateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pages: list[PageResponse]
    total_pages: int = Field(ge=0)


class PagesAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["add"]
    image_ids: list[UUID] = Field(min_length=1)
    insert_index: int | None = Field(default=None, ge=0)

    @field_validator("image_ids")
    @classmethod
    def _check_image_ids_v4(cls, value: list[UUID]) -> list[UUID]:
        return _require_uuid4_list(value)

    @field_validator("insert_index", mode="before")
    @classmethod
    def _check_insert_index(cls, value: Any) -> Any:
        return _check_strict_int(value, "insert_index", allow_none=True)


class PagesRemoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["remove"]
    page_ids: list[UUID] = Field(min_length=1)

    @field_validator("page_ids")
    @classmethod
    def _check_page_ids_v4(cls, value: list[UUID]) -> list[UUID]:
        return _require_uuid4_list(value)


class PagesReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["reorder"]
    page_order: list[UUID]

    @field_validator("page_order")
    @classmethod
    def _check_page_order_v4(cls, value: list[UUID]) -> list[UUID]:
        return _require_uuid4_list(value)


class PagesReplaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["replace"]
    page_id: UUID
    image_id: UUID
    preserve_rotation: bool = False

    @field_validator("page_id", "image_id")
    @classmethod
    def _check_replace_ids_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)

    @field_validator("preserve_rotation", mode="before")
    @classmethod
    def _check_preserve_rotation_bool(cls, value: Any) -> Any:
        return _check_strict_bool(value, "preserve_rotation")


class PagesRotateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["rotate"]
    page_ids: list[UUID] = Field(min_length=1)
    delta_deg: int

    @field_validator("page_ids")
    @classmethod
    def _check_rotate_ids_v4(cls, value: list[UUID]) -> list[UUID]:
        return _require_uuid4_list(value)

    @field_validator("delta_deg", mode="before")
    @classmethod
    def _check_delta_deg_int(cls, value: Any) -> Any:
        return _check_strict_int(value, "delta_deg")


PagesUpdateRequest = Annotated[
    PagesAddRequest
    | PagesRemoveRequest
    | PagesReorderRequest
    | PagesReplaceRequest
    | PagesRotateRequest,
    Field(discriminator="action"),
]


# ---------------------------------------------------------------------------
# Phase 8 Stage 2 Batch Processing DTOs (SRS v1.3 API-15, 16, 17, 15b)
# ---------------------------------------------------------------------------

BatchItemStatusSchema = Literal[
    "queued", "processing", "completed", "needs_review", "failed", "cancelled"
]
BatchStatusSchema = Literal[
    "queued",
    "processing",
    "cancelling",
    "completed",
    "completed_with_errors",
    "failed",
    "cancelled",
]


class BatchScanConfigSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trim_margin_px: int = Field(default=0, ge=0, le=5)
    rotation_deg: float = Field(default=0.0, ge=-180.0, lt=180.0)
    auto_align: bool = False
    aspect_mode: AspectModeSchema = "auto"

    @field_validator("trim_margin_px", mode="before")
    @classmethod
    def _check_trim_margin(cls, value: Any) -> Any:
        return _check_strict_int(value, "trim_margin_px")

    @field_validator("auto_align", mode="before")
    @classmethod
    def _check_auto_align(cls, value: Any) -> Any:
        return _check_strict_bool(value, "auto_align")

    @field_validator("rotation_deg", mode="before")
    @classmethod
    def _check_batch_rotation_deg(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("rotation_deg must be a finite number, not a boolean.")
        if not math.isfinite(float(value)):
            raise ValueError("rotation_deg must be a finite number.")
        return value


class BatchCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_ids: list[UUID] = Field(min_length=1)
    scan_config: BatchScanConfigSchema = Field(default_factory=BatchScanConfigSchema)
    enhance_config: EnhanceRequest | None = None
    add_to_pages: bool = True
    preset_name: str | None = Field(default=None, max_length=64)

    @field_validator("image_ids")
    @classmethod
    def _check_batch_image_ids_v4(cls, value: list[UUID]) -> list[UUID]:
        return _require_uuid4_list(value)

    @field_validator("add_to_pages", mode="before")
    @classmethod
    def _check_add_to_pages_bool(cls, value: Any) -> Any:
        return _check_strict_bool(value, "add_to_pages")


class BatchCreateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: UUID
    job_id: UUID
    status: BatchStatusSchema
    total_items: int = Field(ge=1)
    retried_from_batch_id: UUID | None = None
    created_at: datetime

    @field_validator("batch_id", "job_id")
    @classmethod
    def _check_ids_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)

    @field_validator("retried_from_batch_id")
    @classmethod
    def _check_retry_id_v4(cls, value: UUID | None) -> UUID | None:
        return _require_uuid4(value) if value is not None else None


class BatchRetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_ids: list[UUID] | None = None

    @field_validator("image_ids")
    @classmethod
    def _check_retry_image_ids_v4(cls, value: list[UUID] | None) -> list[UUID] | None:
        return _require_uuid4_list(value) if value is not None else None


class BatchCancelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: UUID
    status: Literal["cancelling", "cancelled"]

    @field_validator("batch_id")
    @classmethod
    def _check_cancel_batch_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class BatchProgressSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_items: int = Field(ge=0)
    queued_count: int = Field(ge=0)
    processing_count: int = Field(ge=0)
    completed_count: int = Field(ge=0)
    needs_review_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    cancelled_count: int = Field(ge=0)
    percent: float = Field(ge=0.0, le=100.0)
    retry_eligible_count: int = Field(ge=0)


class BatchItemResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: UUID
    order_index: int = Field(ge=0)
    status: BatchItemStatusSchema
    auto_detected: bool | None = None
    confidence: float | None = None
    is_clipped: bool = False
    needs_manual_review: bool = False
    is_provisional: bool = True
    error_code: str | None = None
    error_message: str | None = None
    timings_ms: dict[str, float] | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @field_validator("image_id")
    @classmethod
    def _check_item_image_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)


class BatchStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: UUID
    job_id: UUID
    status: BatchStatusSchema
    is_provisional: bool = True
    preset_name: str | None = None
    retried_from_batch_id: UUID | None = None
    add_to_pages: bool = True
    progress: BatchProgressSchema
    items: list[BatchItemResponse]
    created_at: datetime
    updated_at: datetime

    @field_validator("batch_id", "job_id")
    @classmethod
    def _check_status_ids_v4(cls, value: UUID) -> UUID:
        return _require_uuid4(value)

    @field_validator("retried_from_batch_id")
    @classmethod
    def _check_status_retry_v4(cls, value: UUID | None) -> UUID | None:
        return _require_uuid4(value) if value is not None else None


class BatchListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batches: list[BatchStatusResponse]
    total_batches: int = Field(ge=0)
