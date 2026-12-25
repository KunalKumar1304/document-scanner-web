"""Health (liveness) and readiness endpoints (SRS API-01, API-02, F173)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.security import run_with_deadline
from app.models.schemas import HealthResponse, ReadinessResponse
from app.services.readiness import ReadinessProbes, evaluate_readiness

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse:
    """Lightweight liveness probe with no blocking I/O or model initialization."""
    settings: Settings = request.app.state.settings
    return HealthResponse(
        status="healthy",
        service=settings.service_name,
        version=settings.app_version,
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse}},
)
async def readiness_check(request: Request) -> JSONResponse:
    """Readiness probe reporting mandatory core and optional capabilities."""
    settings: Settings = request.app.state.settings
    probes: ReadinessProbes | None = getattr(
        request.app.state, "readiness_probes", None
    )
    report = await run_with_deadline(
        asyncio.to_thread(
            evaluate_readiness,
            settings,
            storage_root=settings.temp_storage_root,
            probes=probes,
        ),
        timeout_seconds=settings.request_timeout_seconds,
        code="readiness_timeout",
        message="Readiness probe exceeded the configured deadline.",
    )
    http_status = (
        status.HTTP_200_OK if report.ready else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(status_code=http_status, content=report.model_dump())
