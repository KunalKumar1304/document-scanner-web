"""Session lifecycle and secure image upload/retrieval endpoints (API-03 to API-07)."""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask
from starlette.types import Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import (
    AppError,
    ConflictError,
    GatewayTimeoutError,
    NotFoundError,
    PayloadTooLargeError,
    UnprocessableEntityError,
)
from app.core.logging import correlation_id_ctx, sanitize_string
from app.core.security import AuthPrincipal, get_current_principal
from app.core.storage import atomic_write_bytes, resolve_confined_path
from app.models.schemas import (
    BatchUploadItemResult,
    BatchUploadResponse,
    ErrorDetail,
    ImageDeleteResponse,
    ImageUploadResponse,
    ImageVariant,
    SessionCreateRequest,
    SessionCreateResponse,
    SessionDeleteResponse,
)
from app.scanner.homography import rotate_orthogonal
from app.scanner.service import encode_preview_jpeg
from app.services.job_manager import JobManager
from app.services.session_manager import (
    VALID_ROTATION_DEGS,
    SessionManager,
    StoredImageRecord,
)
from app.services.upload_validator import (
    read_upload_bounded,
    validate_and_normalize_image,
)

router = APIRouter(prefix="/sessions", tags=["Sessions"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
UploadFileDep = Annotated[UploadFile, File(...)]
BatchUploadFilesDep = Annotated[list[UploadFile] | None, File(alias="files")]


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


class CallableCompletionToken:
    """Tracks genuine executor-callable exit independently of asyncio wrappers.

    ``exited`` is a ``threading.Event`` set strictly inside the executor
    callable's ``finally`` block after native work finishes or cleans up.
    Wrapper cancellation, ``thread_task.done()``, or ``asyncio.shield()`` do
    NOT set ``exited`` and MUST NOT release ownership (§5.7 / P8-RV-08).
    """

    def __init__(self) -> None:
        self.started = threading.Event()
        self.exited = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._async_exited: asyncio.Event | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._async_exited = asyncio.Event()
        if self.exited.is_set():
            self._async_exited.set()

    def mark_exited(self) -> None:
        self.exited.set()
        loop = self._loop
        async_ev = self._async_exited
        if loop is not None and async_ev is not None:
            try:
                loop.call_soon_threadsafe(async_ev.set)
            except RuntimeError:
                # Event loop already closed during hard process shutdown.
                pass

    async def wait_exited(self) -> None:
        if self.exited.is_set():
            return
        if self._async_exited is None:
            self.bind_loop(asyncio.get_running_loop())
        assert self._async_exited is not None
        while not self.exited.is_set():
            await self._async_exited.wait()


async def _run_thread_holding_lease[T](
    fn: Callable[[], T],
    *,
    manager: SessionManager,
    session_id: UUID,
    detached_tasks: set[asyncio.Task[None]],
    on_lease_transferred: Callable[[], None],
    on_callable_exit: Callable[[CallableCompletionToken], Awaitable[None]]
    | None = None,
    completion_token: CallableCompletionToken | None = None,
    timeout_seconds: float | None = None,
    timeout_message: str = "Operation exceeded the request deadline.",
) -> T:
    """Run a blocking callable in a worker thread while keeping ownership alive.

    On TimeoutError or asyncio.CancelledError, ownership transfers to a detached
    holder registered in ``detached_tasks`` that releases ``active_ops`` (and
    runs ``on_callable_exit``) strictly after ``token.exited.is_set()`` (§5.7).
    """
    loop = asyncio.get_running_loop()
    token = completion_token or CallableCompletionToken()
    token.bind_loop(loop)

    def _wrapped() -> T:
        token.started.set()
        try:
            return fn()
        finally:
            token.mark_exited()

    thread_task = asyncio.create_task(asyncio.to_thread(_wrapped))

    def _on_future_done(fut: asyncio.Future[T]) -> None:
        if fut.cancelled():
            # Only unblock if the executor callable never started; cancelling
            # an asyncio wrapper while native code runs must NOT mark exit.
            if not token.started.is_set() and not token.exited.is_set():
                token.mark_exited()
            return
        exc = fut.exception()
        if exc is not None and not token.started.is_set() and not token.exited.is_set():
            token.mark_exited()

    thread_task.add_done_callback(_on_future_done)

    def _detach_lease() -> None:
        on_lease_transferred()

        async def _release_after_thread() -> None:
            # Never release active_ops or batch claims merely because this
            # holder or thread_task was cancelled while native work runs (§5.7).
            try:
                await token.wait_exited()
            except asyncio.CancelledError:
                if not token.exited.is_set():
                    raise
            if not token.exited.is_set():
                return
            try:
                if on_callable_exit is not None:
                    await on_callable_exit(token)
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
_THUMBNAIL_FILE = "thumbnail.jpg"


def _make_item_error(code: str, message: str) -> ErrorDetail:
    return ErrorDetail(
        code=code,
        message=sanitize_string(message, scrub_paths=True),
        correlation_id=correlation_id_ctx.get(),
    )


def _decode_image_array(path: Path) -> np.ndarray:
    raw = path.read_bytes()
    arr = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if arr is None or arr.size == 0:
        raise ValueError("Stored image could not be decoded.")
    return arr


def _encode_rotated_jpeg(
    image_or_path: Path | np.ndarray,
    *,
    rot: int,
    quality: int,
) -> bytes:
    arr = (
        _decode_image_array(image_or_path)
        if isinstance(image_or_path, Path)
        else image_or_path
    )
    rotated = rotate_orthogonal(arr, rot)
    ok, encoded = cv2.imencode(
        ".jpg",
        rotated,
        [int(cv2.IMWRITE_JPEG_QUALITY), int(max(10, min(100, quality)))],
    )
    if not ok:
        raise RuntimeError("Failed to encode rotated thumbnail.")
    return encoded.tobytes()


@router.post(
    "/{session_id}/images/batch",
    response_model=BatchUploadResponse,
)
async def upload_images_batch(
    session_id: UUID,
    request: Request,
    principal: PrincipalDep,
    files: BatchUploadFilesDep = None,
) -> BatchUploadResponse:
    """Upload and validate multiple images sequentially (API-04b, D1, D6)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager
    uploads = list(files) if files is not None else []

    async def _close_from(start_idx: int) -> None:
        for upload in uploads[start_idx:]:
            try:
                await upload.close()
            except Exception:
                pass

    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    lease_transferred = False
    try:
        if not uploads:
            raise UnprocessableEntityError(
                message="At least one image file must be uploaded.",
                code="empty_batch_upload",
            )
        if len(uploads) > settings.max_batch_upload_files:
            await _close_from(0)
            raise UnprocessableEntityError(
                message=(
                    f"Batch upload exceeds maximum of "
                    f"{settings.max_batch_upload_files} files."
                ),
                code="batch_upload_limit_exceeded",
            )

        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit():
            if int(content_length) > (
                settings.max_batch_upload_total_bytes
                + settings.batch_multipart_overhead_bytes
            ):
                await _close_from(0)
                raise PayloadTooLargeError(
                    message="Request payload exceeds maximum batch upload size.",
                    code="payload_too_large",
                )

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        deadline = time.monotonic() + settings.batch_upload_timeout_seconds
        total_bytes_read = 0
        succeeded_count = 0
        failed_count = 0
        size_cap_hit = False
        deadline_hit = False
        results: list[BatchUploadItemResult] = []
        next_unclosed = 0

        async def _close_rest(start_idx: int) -> None:
            nonlocal next_unclosed
            if start_idx < len(uploads):
                await _close_from(start_idx)
                next_unclosed = max(next_unclosed, len(uploads))

        try:
            for index, upload in enumerate(uploads):
                try:
                    if size_cap_hit:
                        results.append(
                            BatchUploadItemResult(
                                index=index,
                                status="failed",
                                error=_make_item_error(
                                    "upload_batch_size_exceeded",
                                    "Cumulative batch upload size limit exceeded.",
                                ),
                            )
                        )
                        failed_count += 1
                        continue

                    remaining_time = deadline - time.monotonic()
                    if deadline_hit or remaining_time <= 0.0:
                        deadline_hit = True
                        if succeeded_count == 0:
                            await _close_rest(index)
                            raise GatewayTimeoutError(
                                message="Batch upload exceeded the request deadline.",
                                code="upload_timeout",
                            )
                        results.append(
                            BatchUploadItemResult(
                                index=index,
                                status="failed",
                                error=_make_item_error(
                                    "upload_timeout",
                                    "Batch upload exceeded the request deadline.",
                                ),
                            )
                        )
                        failed_count += 1
                        continue

                    if await manager.get_image_count(session) >= (
                        settings.max_session_images
                    ):
                        results.append(
                            BatchUploadItemResult(
                                index=index,
                                status="failed",
                                error=_make_item_error(
                                    "session_image_limit_exceeded",
                                    "Maximum number of images per session reached.",
                                ),
                            )
                        )
                        failed_count += 1
                        continue

                    remaining_batch_bytes = (
                        settings.max_batch_upload_total_bytes - total_bytes_read
                    )
                    if remaining_batch_bytes <= 0:
                        size_cap_hit = True
                        results.append(
                            BatchUploadItemResult(
                                index=index,
                                status="failed",
                                error=_make_item_error(
                                    "upload_batch_size_exceeded",
                                    "Cumulative batch upload size limit exceeded.",
                                ),
                            )
                        )
                        failed_count += 1
                        continue

                    per_file_cap = min(settings.max_upload_bytes, remaining_batch_bytes)
                    raw_bytes: bytes | None = None
                    validated = None
                    try:
                        raw_bytes = await read_upload_bounded(
                            upload,
                            max_bytes=per_file_cap,
                            chunk_bytes=settings.upload_chunk_bytes,
                            read_timeout_seconds=min(
                                settings.upload_read_timeout_seconds,
                                max(0.05, remaining_time),
                            ),
                        )
                        total_bytes_read += len(raw_bytes)

                        thread_timeout = min(
                            settings.request_timeout_seconds,
                            max(0.05, deadline - time.monotonic()),
                        )
                        validated = await _run_thread_holding_lease(
                            lambda data=raw_bytes, name=upload.filename: (
                                validate_and_normalize_image(
                                    data,
                                    settings=settings,
                                    original_filename=name,
                                )
                            ),
                            manager=manager,
                            session_id=session_id,
                            detached_tasks=request.app.state.detached_thread_tasks,
                            on_lease_transferred=_mark_transferred,
                            timeout_seconds=thread_timeout,
                            timeout_message=(
                                "Image validation exceeded the request deadline."
                            ),
                        )

                        image_id = uuid.uuid4()
                        target_path = resolve_confined_path(
                            session.uploads_dir, validated.safe_filename
                        )
                        write_timeout = max(0.05, deadline - time.monotonic())
                        await _run_thread_holding_lease(
                            lambda path=target_path, data=validated.data: (
                                atomic_write_bytes(
                                    path,
                                    data,
                                    enforce_windows_acl=settings.enforce_windows_acl,
                                )
                            ),
                            manager=manager,
                            session_id=session_id,
                            detached_tasks=request.app.state.detached_thread_tasks,
                            on_lease_transferred=_mark_transferred,
                            timeout_seconds=write_timeout,
                            timeout_message=(
                                "Image storage write exceeded the request deadline."
                            ),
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
                        await manager.register_image(
                            session.session_id,
                            image_record,
                            allow_closing=True,
                            max_images=settings.max_session_images,
                        )
                        results.append(
                            BatchUploadItemResult(
                                index=index,
                                status="succeeded",
                                image=ImageUploadResponse(
                                    image_id=image_id,
                                    width=validated.width,
                                    height=validated.height,
                                    format=validated.format,
                                    preview_url=(
                                        f"{settings.api_v1_prefix}/sessions/"
                                        f"{session_id}/images/{image_id}"
                                    ),
                                ),
                            )
                        )
                        succeeded_count += 1
                    except GatewayTimeoutError as exc:
                        deadline_hit = True
                        if lease_transferred:
                            if succeeded_count == 0:
                                await _close_rest(index + 1)
                                raise GatewayTimeoutError(
                                    message=(
                                        "Batch upload exceeded the request deadline."
                                    ),
                                    code="upload_timeout",
                                ) from exc
                            for rem_idx in range(index, len(uploads)):
                                results.append(
                                    BatchUploadItemResult(
                                        index=rem_idx,
                                        status="failed",
                                        error=_make_item_error(
                                            "upload_timeout",
                                            "Batch upload exceeded the "
                                            "request deadline.",
                                        ),
                                    )
                                )
                                failed_count += 1
                            await _close_rest(index + 1)
                            break
                        if succeeded_count == 0 and time.monotonic() >= deadline:
                            await _close_rest(index + 1)
                            raise GatewayTimeoutError(
                                message="Batch upload exceeded the request deadline.",
                                code="upload_timeout",
                            ) from exc
                        results.append(
                            BatchUploadItemResult(
                                index=index,
                                status="failed",
                                error=_make_item_error(
                                    "upload_timeout",
                                    "Image upload exceeded the request deadline.",
                                ),
                            )
                        )
                        failed_count += 1
                    except AppError as exc:
                        err_code = exc.code
                        err_msg = exc.message
                        if (
                            exc.code == "upload_too_large"
                            and remaining_batch_bytes < settings.max_upload_bytes
                        ):
                            size_cap_hit = True
                            err_code = "upload_batch_size_exceeded"
                            err_msg = "Cumulative batch upload size limit exceeded."
                        results.append(
                            BatchUploadItemResult(
                                index=index,
                                status="failed",
                                error=_make_item_error(err_code, err_msg),
                            )
                        )
                        failed_count += 1
                    finally:
                        del raw_bytes, validated
                finally:
                    if index >= next_unclosed:
                        next_unclosed = index + 1
                        try:
                            await upload.close()
                        except Exception:
                            pass
        finally:
            if next_unclosed < len(uploads):
                await _close_from(next_unclosed)

        return BatchUploadResponse(
            total=len(uploads),
            succeeded_count=succeeded_count,
            failed_count=failed_count,
            results=results,
        )
    finally:
        if not lease_transferred:
            await manager.release_operation(session_id)


@router.get("/{session_id}/images/{image_id}")
async def get_image(
    session_id: UUID,
    image_id: UUID,
    request: Request,
    principal: PrincipalDep,
    variant: Annotated[ImageVariant, Query()] = "original",
    rot: Annotated[int, Query()] = 0,
) -> Response:
    """Retrieve an image, cached variant, or lazy rotated thumbnail (API-05)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    if rot not in VALID_ROTATION_DEGS:
        raise UnprocessableEntityError(
            message="rot must be one of 0, 90, 180, or 270.",
            code="invalid_rotation",
        )

    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    lease_transferred = False
    try:
        if variant == "thumbnail":
            if image_id.version != 4:
                raise UnprocessableEntityError(
                    message="Image identifier must be a valid UUIDv4.",
                    code="invalid_image_id",
                )

            def _mark_transferred() -> None:
                nonlocal lease_transferred
                lease_transferred = True

            cache_dir = resolve_confined_path(session.work_dir, str(image_id))
            thumb_path = resolve_confined_path(cache_dir, _THUMBNAIL_FILE)
            max_attempts = 3

            for _attempt in range(max_attempts):
                cached_bytes, meta = await manager.read_cached_thumbnail_or_snapshot(
                    session,
                    image_id,
                    thumb_path,
                )
                if cached_bytes is not None:
                    if rot == 0:
                        return Response(
                            content=cached_bytes,
                            media_type="image/jpeg",
                            headers={"Cache-Control": "no-store"},
                        )
                    thumb_arr = cv2.imdecode(
                        np.frombuffer(cached_bytes, dtype=np.uint8),
                        cv2.IMREAD_COLOR,
                    )
                    if thumb_arr is None or thumb_arr.size == 0:
                        raise RuntimeError("Cached thumbnail could not be decoded.")
                    rotated_bytes = await _run_thread_holding_lease(
                        lambda arr=thumb_arr: _encode_rotated_jpeg(
                            arr,
                            rot=rot,
                            quality=settings.thumbnail_jpeg_quality,
                        ),
                        manager=manager,
                        session_id=session_id,
                        detached_tasks=request.app.state.detached_thread_tasks,
                        on_lease_transferred=_mark_transferred,
                        timeout_seconds=settings.request_timeout_seconds,
                        timeout_message=(
                            "Thumbnail rotation exceeded the request deadline."
                        ),
                    )
                    return Response(
                        content=rotated_bytes,
                        media_type="image/jpeg",
                        headers={"Cache-Control": "no-store"},
                    )

                if meta["active_batch_id"] is not None:
                    raise ConflictError(
                        message=(
                            "Image is currently being processed by an active batch."
                        ),
                        code="image_processing",
                    )

                captured_rev = int(meta["state_revision"])
                enhanced_preview = resolve_confined_path(
                    cache_dir, "enhanced_preview.jpg"
                )
                warped_preview = resolve_confined_path(cache_dir, "warped_preview.jpg")
                original_path = resolve_confined_path(
                    session.uploads_dir, str(meta["filename"])
                )
                if meta["has_enhanced"] and enhanced_preview.is_file():
                    source_path = enhanced_preview
                elif meta["has_warped"] and warped_preview.is_file():
                    source_path = warped_preview
                elif original_path.is_file():
                    source_path = original_path
                else:
                    raise NotFoundError(
                        message="Stored image file is missing.",
                        code="image_not_found",
                    )

                def _build_thumbnail(src: Path = source_path) -> tuple[bytes, bytes]:
                    arr = _decode_image_array(src)
                    base_jpg = encode_preview_jpeg(
                        arr,
                        max_dim=settings.thumbnail_max_dim,
                        quality=settings.thumbnail_jpeg_quality,
                    )
                    if rot == 0:
                        return base_jpg, base_jpg
                    thumb_arr = cv2.imdecode(
                        np.frombuffer(base_jpg, dtype=np.uint8),
                        cv2.IMREAD_COLOR,
                    )
                    if thumb_arr is None or thumb_arr.size == 0:
                        raise RuntimeError("Failed to decode generated thumbnail.")
                    out_jpg = _encode_rotated_jpeg(
                        thumb_arr,
                        rot=rot,
                        quality=settings.thumbnail_jpeg_quality,
                    )
                    return base_jpg, out_jpg

                try:
                    base_bytes, out_bytes = await _run_thread_holding_lease(
                        _build_thumbnail,
                        manager=manager,
                        session_id=session_id,
                        detached_tasks=request.app.state.detached_thread_tasks,
                        on_lease_transferred=_mark_transferred,
                        timeout_seconds=settings.request_timeout_seconds,
                        timeout_message=(
                            "Thumbnail generation exceeded the request deadline."
                        ),
                    )
                except FileNotFoundError:
                    # Source preview vanished due to concurrent invalidation; re-read.
                    continue

                committed = await manager.commit_thumbnail_artifact(
                    session,
                    image_id,
                    captured_rev,
                    lambda data=base_bytes: atomic_write_bytes(
                        thumb_path,
                        data,
                        enforce_windows_acl=settings.enforce_windows_acl,
                    ),
                )
                if committed:
                    return Response(
                        content=out_bytes,
                        media_type="image/jpeg",
                        headers={"Cache-Control": "no-store"},
                    )
                # Commit rejected because state changed or a batch claimed the image;
                # never return stale generated bytes — retry against current state.

            # Re-check final state to distinguish deletion / batch lock / churn.
            _, final_meta = await manager.read_cached_thumbnail_or_snapshot(
                session,
                image_id,
                thumb_path,
            )
            if final_meta["active_batch_id"] is not None:
                raise ConflictError(
                    message="Image is currently being processed by an active batch.",
                    code="image_processing",
                )
            raise ConflictError(
                message=(
                    "Image state changed repeatedly while generating thumbnail; "
                    "please retry."
                ),
                code="stale_scan_revision",
            )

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
        lease_transferred = True
        return _LeaseReleasingFileResponse(
            path=file_path,
            media_type=media_type,
            headers={"Cache-Control": "no-store"},
            release_cb=lambda: manager.release_operation(session_id),
            detached_tasks=request.app.state.detached_thread_tasks,
        )
    finally:
        if not lease_transferred:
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
