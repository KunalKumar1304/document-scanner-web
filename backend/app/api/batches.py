"""Batch scanning lifecycle endpoints (SRS v1.3 API-15, API-16, API-17, API-15b)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from app.core.config import Settings
from app.core.security import AuthPrincipal, get_current_principal
from app.models.schemas import (
    BatchCancelResponse,
    BatchCreateRequest,
    BatchCreateResponse,
    BatchListResponse,
    BatchRetryRequest,
    BatchStatusResponse,
)
from app.services import batch_service
from app.services.job_manager import JobManager
from app.services.session_manager import SessionManager

router = APIRouter(prefix="/sessions", tags=["Batches"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]


@router.post(
    "/{session_id}/batches",
    response_model=BatchCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_batch_endpoint(
    session_id: UUID,
    body: BatchCreateRequest,
    request: Request,
    principal: PrincipalDep,
) -> BatchCreateResponse:
    """Validate, atomically claim images, and enqueue a batch scan (API-15)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager
    job_manager: JobManager = request.app.state.job_manager

    async with manager.use_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    ) as session:
        batch = await batch_service.create_batch(
            manager=manager,
            job_manager=job_manager,
            session=session,
            settings=settings,
            detached_tasks=request.app.state.detached_thread_tasks,
            image_ids=body.image_ids,
            scan_config=body.scan_config.model_dump(),
            enhance_config=(
                body.enhance_config.model_dump()
                if body.enhance_config is not None
                else None
            ),
            add_to_pages=body.add_to_pages,
            preset_name=body.preset_name,
            owner_subject=principal.subject,
            owner_authenticated=principal.authenticated,
        )

    return BatchCreateResponse(
        batch_id=batch.batch_id,
        job_id=batch.job_id,
        status=batch.status,
        total_items=len(batch.items),
        retried_from_batch_id=batch.retried_from_batch_id,
        created_at=batch.created_at,
    )


@router.get(
    "/{session_id}/batches",
    response_model=BatchListResponse,
)
async def list_batches_endpoint(
    session_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> BatchListResponse:
    """List session batches without extending idle TTL (API-16, touch=False)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    async with manager.use_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
        touch=False,
    ) as session:
        snapshots = await batch_service.list_batches_snapshot(
            session, settings=settings
        )

    batches = [BatchStatusResponse(**snap) for snap in snapshots]
    return BatchListResponse(batches=batches, total_batches=len(batches))


@router.get(
    "/{session_id}/batches/{batch_id}",
    response_model=BatchStatusResponse,
)
async def get_batch_endpoint(
    session_id: UUID,
    batch_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> BatchStatusResponse:
    """Retrieve single batch status snapshot with touch=False (API-16)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    async with manager.use_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
        touch=False,
    ) as session:
        snapshot = await batch_service.get_batch_snapshot(
            session, batch_id, settings=settings
        )

    return BatchStatusResponse(**snapshot)


@router.post(
    "/{session_id}/batches/{batch_id}/cancel",
    response_model=BatchCancelResponse,
)
async def cancel_batch_endpoint(
    session_id: UUID,
    batch_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> BatchCancelResponse:
    """Cooperatively cancel a queued or active batch (API-17)."""
    manager: SessionManager = request.app.state.session_manager
    job_manager: JobManager = request.app.state.job_manager

    async with manager.use_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    ) as session:
        out_batch_id, out_status = await batch_service.cancel_batch(
            manager=manager,
            job_manager=job_manager,
            session=session,
            batch_id=batch_id,
            owner_subject=principal.subject,
            is_operator=(principal.role == "operator"),
        )

    return BatchCancelResponse(
        batch_id=out_batch_id,
        status=out_status,  # type: ignore[arg-type]
    )


@router.post(
    "/{session_id}/batches/{batch_id}/retry",
    response_model=BatchCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_batch_endpoint(
    session_id: UUID,
    batch_id: UUID,
    request: Request,
    principal: PrincipalDep,
    body: BatchRetryRequest | None = None,
) -> BatchCreateResponse:
    """Create a new batch retrying failed/cancelled items only (API-15b)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager
    job_manager: JobManager = request.app.state.job_manager
    req_body = body or BatchRetryRequest()

    async with manager.use_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    ) as session:
        batch = await batch_service.retry_batch(
            manager=manager,
            job_manager=job_manager,
            session=session,
            settings=settings,
            detached_tasks=request.app.state.detached_thread_tasks,
            batch_id=batch_id,
            requested_image_ids=req_body.image_ids,
            owner_subject=principal.subject,
            owner_authenticated=principal.authenticated,
        )

    return BatchCreateResponse(
        batch_id=batch.batch_id,
        job_id=batch.job_id,
        status=batch.status,
        total_items=len(batch.items),
        retried_from_batch_id=batch.retried_from_batch_id,
        created_at=batch.created_at,
    )
