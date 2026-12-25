"""Pydantic v2 request and response schemas for Phase 4 foundation APIs."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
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
