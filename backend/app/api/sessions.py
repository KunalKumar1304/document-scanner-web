"""Session lifecycle and secure image upload/retrieval endpoints (API-03 to API-07)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.types import Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    GatewayTimeoutError,
    NotFoundError,
    PayloadTooLargeError,
)
from app.core.security import AuthPrincipal, get_current_principal
from app.core.storage import atomic_write_bytes, resolve_confined_path
from app.models.schemas import (
    ImageDeleteResponse,
    ImageUploadResponse,
    ImageVariant,
    SessionCreateRequest,
    SessionCreateResponse,
    SessionDeleteResponse,
)
from app.services.job_manager import JobManager
from app.services.session_manager import SessionManager, StoredImageRecord
from app.services.upload_validator import (
    read_upload_bounded,
    validate_and_normalize_image,
)

router = APIRouter(prefix="/sessions", tags=["Sessions"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
UploadFileDep = Annotated[UploadFile, File(...)]


class _LeaseReleasingFileResponse(FileResponse):
    """FileResponse guaranteeing session lease release on every termination path."""

    def __init__(
        self,
        path: Path,
        *,
        media_type: str,
        headers: dict[str, str],
        release_cb: Callable[[], Awaitable[None]],
        detached_tasks: set[asyncio.Task[None]],
        background: BackgroundTask | None = None,
    ) -> None:
        super().__init__(
            path=path,
            media_type=media_type,
            headers=headers,
            background=None,
        )
        self._release_cb = release_cb
        self._detached_tasks = detached_tasks
        self._inner_background = background
        self._released = False

    async def _release_once(self) -> None:
        if self._released:
            return
        self._released = True
        try:
            await self._release_cb()
        except asyncio.CancelledError:
            task = asyncio.create_task(self._release_cb())
            self._detached_tasks.add(task)
            task.add_done_callback(self._detached_tasks.discard)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
            if self._inner_background is not None:
                await self._inner_background()
        finally:
            await self._release_once()


async def _run_thread_holding_lease[T](
    fn: Callable[[], T],
    *,
    manager: SessionManager,
    session_id: UUID,
    detached_tasks: set[asyncio.Task[None]],
    on_lease_transferred: Callable[[], None],
    timeout_seconds: float | None = None,
    timeout_message: str = "Operation exceeded the request deadline.",
) -> T:
    """Run a blocking callable in a worker thread while keeping session lease alive.

    On TimeoutError or asyncio.CancelledError, ownership of the active session
    operation lease transfers to a detached task that releases only after the
    underlying worker thread actually exits (F4-04 / F4-09).
    """
    thread_task = asyncio.create_task(asyncio.to_thread(fn))

    def _detach_lease() -> None:
        on_lease_transferred()

        async def _release_after_thread() -> None:
            try:
                await thread_task
            except BaseException:
                pass
            finally:
                await manager.release_operation(session_id)

        holder = asyncio.create_task(_release_after_thread())
        detached_tasks.add(holder)
        holder.add_done_callback(detached_tasks.discard)

    try:
        if timeout_seconds is not None:
            return await asyncio.wait_for(
                asyncio.shield(thread_task),
                timeout=timeout_seconds,
            )
        return await asyncio.shield(thread_task)
    except TimeoutError as exc:
        _detach_lease()
        raise GatewayTimeoutError(
            message=timeout_message,
            code="request_timeout",
        ) from exc
    except asyncio.CancelledError:
        _detach_lease()
        raise


@router.post(
    "",
    response_model=SessionCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_session(
    request: Request,
    principal: PrincipalDep,
    body: SessionCreateRequest | None = None,
) -> SessionCreateResponse:
    """Create a new isolated ephemeral UUIDv4 session (API-03)."""
    manager: SessionManager = request.app.state.session_manager
    ttl = body.ttl_seconds if body is not None else None
    record = await manager.create_session(
        owner_subject=principal.subject,
        owner_authenticated=principal.authenticated,
        ttl_seconds=ttl,
    )
    return SessionCreateResponse(
        session_id=record.session_id,
        created_at=record.created_at,
        expires_at=record.expires_at,
    )


@router.delete(
    "/{session_id}",
    response_model=SessionDeleteResponse,
)
async def delete_session(
    session_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> SessionDeleteResponse:
    """Coordinated idempotent session close, drain, and workspace purge (F4-04)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager
    job_manager: JobManager = request.app.state.job_manager
    is_operator = principal.role == "operator"

    # 1. Atomically mark session 'closing' to reject all new operations.
    await manager.begin_session_close(
        session_id,
        owner_subject=principal.subject,
        is_operator=is_operator,
    )

    # 2. Request cancellation of queued and running session jobs.
    await job_manager.cancel_session_jobs(session_id)

    # 3. Wait concurrently for active ops (uploads/reads/threads) and jobs to exit.
    grace = settings.session_cleanup_grace_seconds
    ops_drained, jobs_drained = await asyncio.gather(
        manager.wait_for_ops_drained(session_id, timeout_seconds=grace),
        job_manager.wait_for_session_jobs(session_id, timeout_seconds=grace),
    )

    # 4. Never delete workspace merely because grace period expired.
    if not (ops_drained and jobs_drained):
        raise ConflictError(
            message=(
                "Session still has active operations or jobs; retry deletion shortly."
            ),
            code="session_cleanup_pending",
        )

    # 5. Finalize deletion only once all active ops and jobs have exited.
    files_removed = await manager.finalize_session_delete(
        session_id,
        owner_subject=principal.subject,
        is_operator=is_operator,
    )
    return SessionDeleteResponse(
        session_id=session_id,
        deleted=True,
        files_removed=files_removed,
    )


@router.post(
    "/{session_id}/images",
    response_model=ImageUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_image(
    session_id: UUID,
    request: Request,
    file: UploadFileDep,
    principal: PrincipalDep,
) -> ImageUploadResponse:
    """Upload, validate, EXIF-normalize, and store a single image (API-05)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    # Acquire atomic session operation lease before touching session resources.
    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    lease_transferred = False
    try:
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit():
            if int(content_length) > (
                settings.max_upload_bytes + settings.multipart_overhead_bytes
            ):
                raise PayloadTooLargeError(
                    message="Request payload exceeds maximum allowed upload size.",
                    code="upload_too_large",
                )

        try:
            raw_bytes = await read_upload_bounded(
                file,
                max_bytes=settings.max_upload_bytes,
                chunk_bytes=settings.upload_chunk_bytes,
                read_timeout_seconds=settings.upload_read_timeout_seconds,
            )
        finally:
            await file.close()

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        # Run thread-based validation with HTTP deadline WITHOUT prematurely releasing
        # the session operation lease if the worker thread is still running (F4-09).
        validated = await _run_thread_holding_lease(
            lambda: validate_and_normalize_image(
                raw_bytes,
                settings=settings,
                original_filename=file.filename,
            ),
            manager=manager,
            session_id=session_id,
            detached_tasks=request.app.state.detached_thread_tasks,
            on_lease_transferred=_mark_transferred,
            timeout_seconds=settings.request_timeout_seconds,
            timeout_message="Image validation exceeded the request deadline.",
        )

        image_id = uuid.uuid4()
        target_path = resolve_confined_path(
            session.uploads_dir, validated.safe_filename
        )
        # Shield atomic disk write so cancellation cannot release the lease mid-write.
        await _run_thread_holding_lease(
            lambda: atomic_write_bytes(
                target_path,
                validated.data,
                enforce_windows_acl=settings.enforce_windows_acl,
            ),
            manager=manager,
            session_id=session_id,
            detached_tasks=request.app.state.detached_thread_tasks,
            on_lease_transferred=_mark_transferred,
        )

        image_record = StoredImageRecord(
            image_id=image_id,
            filename=validated.safe_filename,
            width=validated.width,
            height=validated.height,
            format=validated.format,
            media_type=validated.media_type,
            size_bytes=len(validated.data),
            created_at=datetime.now(UTC),
        )
        # Lease guarantees session cannot be finalized while this upload runs.
        await manager.register_image(
            session.session_id,
            image_record,
            allow_closing=True,
        )

        return ImageUploadResponse(
            image_id=image_id,
            width=validated.width,
            height=validated.height,
            format=validated.format,
            preview_url=(
                f"{settings.api_v1_prefix}/sessions/{session_id}/images/{image_id}"
            ),
        )
    finally:
        if not lease_transferred:
            await manager.release_operation(session_id)


_VARIANT_FILES: dict[str, tuple[str, str]] = {
    "warped": ("warped.png", "image/png"),
    "warped_preview": ("warped_preview.jpg", "image/jpeg"),
    "warped_preview_live": ("warped_preview_live.jpg", "image/jpeg"),
    "enhanced": ("enhanced.png", "image/png"),
    "enhanced_preview": ("enhanced_preview.jpg", "image/jpeg"),
}


@router.get("/{session_id}/images/{image_id}")
async def get_image(
    session_id: UUID,
    image_id: UUID,
    request: Request,
    principal: PrincipalDep,
    variant: Annotated[ImageVariant, Query()] = "original",
) -> FileResponse:
    """Retrieve an image or cached scan variant while holding session op lease."""
    manager: SessionManager = request.app.state.session_manager
    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    released = False
    try:
        image = await manager.get_image_record_locked(session, image_id)
        if variant == "original":
            file_path = resolve_confined_path(session.uploads_dir, image.filename)
            media_type = image.media_type
        else:
            stored_name, media_type = _VARIANT_FILES[variant]
            cache_dir = resolve_confined_path(session.work_dir, str(image_id))
            file_path = resolve_confined_path(cache_dir, stored_name)

        if not file_path.is_file():
            raise NotFoundError(
                message=(
                    "Stored image file is missing."
                    if variant == "original"
                    else f"Requested image variant '{variant}' is not available."
                ),
                code="image_not_found"
                if variant == "original"
                else "variant_not_found",
            )
        # Transfer lease to _LeaseReleasingFileResponse so disconnect, send failure,
        # cancellation, or background-task failure cannot leak active_ops (F4-04).
        released = True
        return _LeaseReleasingFileResponse(
            path=file_path,
            media_type=media_type,
            headers={"Cache-Control": "no-store"},
            release_cb=lambda: manager.release_operation(session_id),
            detached_tasks=request.app.state.detached_thread_tasks,
        )
    finally:
        if not released:
            await manager.release_operation(session_id)


@router.delete(
    "/{session_id}/images/{image_id}",
    response_model=ImageDeleteResponse,
)
async def delete_image(
    session_id: UUID,
    image_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> ImageDeleteResponse:
    """Delete an uploaded image from its owning session (API-07)."""
    manager: SessionManager = request.app.state.session_manager
    await manager.delete_image(
        session_id,
        image_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    return ImageDeleteResponse(image_id=image_id, deleted=True)
