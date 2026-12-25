"""Background job status and cancellation endpoints (SRS API-25, API-26, F172).

Session-scoped routes:
  GET  /api/v1/sessions/{session_id}/jobs/{job_id}
  POST /api/v1/sessions/{session_id}/jobs/{job_id}/cancel

Operator-scoped routes (fail-closed, require operator authorization):
  GET  /api/v1/jobs/{job_id}
  POST /api/v1/jobs/{job_id}/cancel
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.core.security import (
    AuthPrincipal,
    get_current_principal,
    require_operator,
)
from app.models.schemas import (
    JobCancelResponse,
    JobScope,
    JobStatus,
    JobStatusResponse,
)
from app.services.job_manager import JobManager, JobRecord
from app.services.session_manager import SessionManager

router = APIRouter(tags=["Jobs"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
OperatorDep = Annotated[AuthPrincipal, Depends(require_operator)]


def _to_status_response(record: JobRecord) -> JobStatusResponse:
    # Withhold result_ref strictly until successful completion.
    safe_result_ref = (
        record.result_ref if record.status == JobStatus.COMPLETED else None
    )
    return JobStatusResponse(
        job_id=record.job_id,
        scope=record.scope,
        session_id=record.session_id,
        kind=record.kind,
        status=record.status,
        progress_pct=round(record.progress_pct, 2),
        result_ref=safe_result_ref,
        error=record.error,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.get(
    "/sessions/{session_id}/jobs/{job_id}",
    response_model=JobStatusResponse,
)
async def get_session_job_status(
    session_id: UUID,
    job_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> JobStatusResponse:
    """Return status for a session-scoped background job (API-25)."""
    session_manager: SessionManager = request.app.state.session_manager
    job_manager: JobManager = request.app.state.job_manager
    is_operator = principal.role == "operator"

    await session_manager.get_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=is_operator,
        touch=False,
    )
    record = await job_manager.get_job(
        job_id,
        expected_scope=JobScope.SESSION,
        session_id=session_id,
        owner_subject=principal.subject,
        is_operator=is_operator,
    )
    return _to_status_response(record)


@router.post(
    "/sessions/{session_id}/jobs/{job_id}/cancel",
    response_model=JobCancelResponse,
)
async def cancel_session_job(
    session_id: UUID,
    job_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> JobCancelResponse:
    """Cancel a queued or running session-scoped background job (API-26)."""
    session_manager: SessionManager = request.app.state.session_manager
    job_manager: JobManager = request.app.state.job_manager
    is_operator = principal.role == "operator"

    await session_manager.get_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=is_operator,
        touch=False,
    )
    record = await job_manager.cancel_job(
        job_id,
        expected_scope=JobScope.SESSION,
        session_id=session_id,
        owner_subject=principal.subject,
        is_operator=is_operator,
    )
    return JobCancelResponse(
        job_id=record.job_id,
        scope=record.scope,
        status=record.status,
    )


@router.get(
    "/jobs/{job_id}",
    response_model=JobStatusResponse,
)
async def get_operator_job_status(
    job_id: UUID,
    request: Request,
    principal: OperatorDep,
) -> JobStatusResponse:
    """Privileged operator job status route (API-25 operator scope)."""
    job_manager: JobManager = request.app.state.job_manager
    record = await job_manager.get_job(
        job_id,
        expected_scope=JobScope.OPERATOR,
        owner_subject=principal.subject,
        is_operator=True,
    )
    return _to_status_response(record)


@router.post(
    "/jobs/{job_id}/cancel",
    response_model=JobCancelResponse,
)
async def cancel_operator_job(
    job_id: UUID,
    request: Request,
    principal: OperatorDep,
) -> JobCancelResponse:
    """Privileged operator job cancellation route (API-26 operator scope)."""
    job_manager: JobManager = request.app.state.job_manager
    record = await job_manager.cancel_job(
        job_id,
        expected_scope=JobScope.OPERATOR,
        owner_subject=principal.subject,
        is_operator=True,
    )
    return JobCancelResponse(
        job_id=record.job_id,
        scope=record.scope,
        status=record.status,
    )
