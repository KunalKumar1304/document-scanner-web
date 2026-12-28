"""Ephemeral UUIDv4 session management with operation-lease lifecycle (F4-04).

Covers SRS ARCH-13, SEC-03, SEC-09, SEC-10, SEC-12, F4-04, F4-05.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RateLimitError,
    UnprocessableEntityError,
)
from app.core.storage import (
    atomic_write_json,
    ensure_secure_directory,
    remove_tree_safe,
    resolve_confined_path,
)

logger = logging.getLogger("app.sessions")

SessionState = Literal["active", "closing"]
PageRotationDeg = Literal[0, 90, 180, 270]
BatchItemStatus = Literal[
    "queued", "processing", "completed", "needs_review", "failed", "cancelled"
]
BatchStatus = Literal[
    "queued",
    "processing",
    "cancelling",
    "completed",
    "completed_with_errors",
    "failed",
    "cancelled",
]
ExportKind = Literal["single", "merged_pdf", "zip_archive"]

VALID_ROTATION_DEGS: frozenset[int] = frozenset({0, 90, 180, 270})
VALID_DELTA_DEGS: frozenset[int] = frozenset({-270, -180, -90, 90, 180, 270})
VALID_BATCH_ITEM_STATUSES: frozenset[str] = frozenset(
    {"queued", "processing", "completed", "needs_review", "failed", "cancelled"}
)
VALID_BATCH_STATUSES: frozenset[str] = frozenset(
    {
        "queued",
        "processing",
        "cancelling",
        "completed",
        "completed_with_errors",
        "failed",
        "cancelled",
    }
)
_STATE_SCHEMA_VERSION = 1


@dataclass
class PageRecord:
    """Authoritative multi-page stack entry referencing an uploaded session image."""

    page_id: UUID
    image_id: UUID
    order_index: int
    created_at: datetime
    updated_at: datetime
    rotation_deg: PageRotationDeg = 0


@dataclass
class BatchItemRecord:
    """Authoritative per-image processing state within a BatchRecord."""

    image_id: UUID
    order_index: int
    status: BatchItemStatus = "queued"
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


@dataclass
class BatchRecord:
    """Authoritative batch-processing record (counts/percent derived on read)."""

    batch_id: UUID
    session_id: UUID
    job_id: UUID
    status: BatchStatus
    scan_config: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    enhance_config: dict[str, Any] | None = None
    add_to_pages: bool = True
    preset_name: str | None = None
    items: list[BatchItemRecord] = field(default_factory=list)
    retried_from_batch_id: UUID | None = None


@dataclass
class StoredExportRecord:
    """Metadata for a generated downloadable export artifact inside a session."""

    export_id: UUID
    stored_filename: str
    download_filename: str
    media_type: str
    format: str
    size_bytes: int
    created_at: datetime
    image_id: UUID | None = None
    source_image_ids: tuple[UUID, ...] = ()
    source_page_ids: tuple[UUID, ...] = ()
    kind: ExportKind = "single"
    page_count: int = 1
    skipped_items: tuple[dict[str, str], ...] = ()


@dataclass
class StoredImageRecord:
    """Metadata for a validated uploaded image stored inside a session."""

    image_id: UUID
    filename: str
    width: int
    height: int
    format: str
    media_type: str
    size_bytes: int
    created_at: datetime
    scan_id: UUID | None = None
    warped_width: int | None = None
    warped_height: int | None = None
    auto_detected: bool | None = None
    manual_corners: list[list[float]] | None = None
    has_warped: bool = False
    has_enhanced: bool = False
    preview_seq: int = 0
    committed_preview_seq: int = 0
    state_revision: int = 0
    auto_detected_corners: list[list[float]] | None = None
    detection_confidence: float | None = None
    is_clipped: bool = False
    needs_manual_review: bool = False
    last_scan_params: dict[str, Any] | None = None
    last_enhance_params: dict[str, Any] | None = None
    has_thumbnail: bool = False
    active_batch_id: UUID | None = None
    active_export_refs: int = 0


def _assert_image_unlocked_locked(image: StoredImageRecord) -> None:
    """Reject mutations/deletions while an image is owned by a batch or export."""
    if image.active_batch_id is not None:
        raise ConflictError(
            message="Image is currently being processed by an active batch.",
            code="image_processing",
        )
    if image.active_export_refs > 0:
        raise ConflictError(
            message="Image is currently locked by an active export.",
            code="export_in_progress",
        )


def _read_bytes_if_exists(path: Path) -> bytes | None:
    """Read file bytes if present, returning None if missing."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


async def _run_to_thread_holding_lock[T](
    fn: Callable[[], T],
    *,
    on_success: Callable[[T], None] | None = None,
) -> T:
    """Run ``fn`` in the default executor without releasing caller's lock early.

    Even if the awaiting coroutine is cancelled once or repeatedly, this helper
    keeps awaiting genuine callable exit (signaled via ``threading.Event`` in
    ``finally``) so ``session.state_lock`` is never released while ``fn`` is
    still running on disk. If ``fn`` succeeded before unwinding, ``on_success``
    commits matching in-memory state synchronously before propagating
    cancellation.
    """
    loop = asyncio.get_running_loop()
    exited = threading.Event()
    done_async = asyncio.Event()
    outcome: list[tuple[bool, Any]] = []

    def _notify_done() -> None:
        done_async.set()

    def _wrapped() -> T:
        try:
            result = fn()
        except BaseException as exc:
            outcome.append((False, exc))
            raise
        else:
            outcome.append((True, result))
            return result
        finally:
            exited.set()
            try:
                loop.call_soon_threadsafe(_notify_done)
            except RuntimeError:
                # Event loop already closed during hard shutdown.
                pass

    thread_future = asyncio.ensure_future(asyncio.to_thread(_wrapped))

    def _on_future_done(fut: asyncio.Future[T]) -> None:
        if fut.cancelled():
            if not exited.is_set():
                exited.set()
                done_async.set()
            return
        exc = fut.exception()
        if exc is not None and not exited.is_set():
            outcome.append((False, exc))
            exited.set()
            done_async.set()

    thread_future.add_done_callback(_on_future_done)

    cancelled_exc: asyncio.CancelledError | None = None
    while not exited.is_set():
        try:
            await done_async.wait()
        except asyncio.CancelledError as exc:
            if cancelled_exc is None:
                cancelled_exc = exc

    if outcome:
        ok, payload = outcome[0]
        if ok:
            if on_success is not None:
                on_success(payload)
            if cancelled_exc is not None:
                raise cancelled_exc
            return payload  # type: ignore[no-any-return]
        if cancelled_exc is not None:
            raise cancelled_exc
        raise payload

    if cancelled_exc is not None:
        raise cancelled_exc
    raise RuntimeError("Executor callable terminated without recording outcome.")


def _require_uuid4_value(value: UUID, label: str) -> None:
    if not isinstance(value, UUID) or value.version != 4:
        raise ValueError(f"{label} must be a valid UUIDv4.")


def _serialize_state_snapshot(
    session_id: UUID,
    pages: list[PageRecord],
    batches: dict[UUID, BatchRecord],
    updated_at: datetime,
) -> dict[str, Any]:
    """Validate and serialize authoritative page/batch state for state.json."""
    _require_uuid4_value(session_id, "session_id")
    serialized_pages: list[dict[str, Any]] = []
    for idx, page in enumerate(pages):
        _require_uuid4_value(page.page_id, "page.page_id")
        _require_uuid4_value(page.image_id, "page.image_id")
        if page.order_index != idx:
            raise ValueError(
                f"Page order_index must be contiguous (expected {idx}, "
                f"got {page.order_index})."
            )
        if (
            isinstance(page.rotation_deg, bool)
            or not isinstance(page.rotation_deg, int)
            or page.rotation_deg not in VALID_ROTATION_DEGS
        ):
            raise ValueError(f"Invalid page rotation_deg: {page.rotation_deg!r}.")
        serialized_pages.append(
            {
                "page_id": str(page.page_id),
                "image_id": str(page.image_id),
                "order_index": page.order_index,
                "rotation_deg": page.rotation_deg,
                "created_at": page.created_at.isoformat(),
                "updated_at": page.updated_at.isoformat(),
            }
        )

    serialized_batches: list[dict[str, Any]] = []
    for batch_key, batch in batches.items():
        _require_uuid4_value(batch_key, "batch key")
        _require_uuid4_value(batch.batch_id, "batch.batch_id")
        _require_uuid4_value(batch.session_id, "batch.session_id")
        _require_uuid4_value(batch.job_id, "batch.job_id")
        if batch.retried_from_batch_id is not None:
            _require_uuid4_value(
                batch.retried_from_batch_id, "batch.retried_from_batch_id"
            )
        if batch.status not in VALID_BATCH_STATUSES:
            raise ValueError(f"Invalid batch status: {batch.status!r}.")
        serialized_items: list[dict[str, Any]] = []
        for idx, item in enumerate(batch.items):
            _require_uuid4_value(item.image_id, "item.image_id")
            if item.order_index != idx:
                raise ValueError(
                    f"Batch item order_index must be contiguous (expected {idx}, "
                    f"got {item.order_index})."
                )
            if item.status not in VALID_BATCH_ITEM_STATUSES:
                raise ValueError(f"Invalid batch item status: {item.status!r}.")
            serialized_items.append(
                {
                    "image_id": str(item.image_id),
                    "order_index": item.order_index,
                    "status": item.status,
                    "auto_detected": item.auto_detected,
                    "confidence": item.confidence,
                    "is_clipped": item.is_clipped,
                    "needs_manual_review": item.needs_manual_review,
                    "is_provisional": item.is_provisional,
                    "error_code": item.error_code,
                    "error_message": item.error_message,
                    "timings_ms": dict(item.timings_ms)
                    if item.timings_ms is not None
                    else None,
                    "started_at": item.started_at.isoformat()
                    if item.started_at is not None
                    else None,
                    "finished_at": item.finished_at.isoformat()
                    if item.finished_at is not None
                    else None,
                }
            )
        serialized_batches.append(
            {
                "batch_id": str(batch.batch_id),
                "session_id": str(batch.session_id),
                "job_id": str(batch.job_id),
                "status": batch.status,
                "scan_config": dict(batch.scan_config),
                "enhance_config": dict(batch.enhance_config)
                if batch.enhance_config is not None
                else None,
                "add_to_pages": batch.add_to_pages,
                "preset_name": batch.preset_name,
                "items": serialized_items,
                "retried_from_batch_id": str(batch.retried_from_batch_id)
                if batch.retried_from_batch_id is not None
                else None,
                "created_at": batch.created_at.isoformat(),
                "updated_at": batch.updated_at.isoformat(),
            }
        )

    return {
        "schema_version": _STATE_SCHEMA_VERSION,
        "session_id": str(session_id),
        "updated_at": updated_at.isoformat(),
        "pages": serialized_pages,
        "batches": serialized_batches,
    }


@dataclass
class SessionRecord:
    """In-memory ephemeral session state bound to an isolated temp directory."""

    session_id: UUID
    owner_subject: str
    owner_authenticated: bool
    created_at: datetime
    created_mono: float
    last_access_mono: float
    idle_ttl_seconds: int
    max_lifetime_seconds: int
    session_dir: Path
    uploads_dir: Path
    work_dir: Path
    exports_dir: Path
    permission_mode: str
    state: SessionState = "active"
    active_ops: int = 0
    ops_drained: asyncio.Event = field(default_factory=asyncio.Event)
    state_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    images: dict[UUID, StoredImageRecord] = field(default_factory=dict)
    pages: list[PageRecord] = field(default_factory=list)
    batches: dict[UUID, BatchRecord] = field(default_factory=dict)
    exports: dict[UUID, StoredExportRecord] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.active_ops == 0:
            self.ops_drained.set()

    @property
    def expires_at(self) -> datetime:
        """Compute current effective expiry timestamp (min of idle and max TTL)."""
        now_mono = time.monotonic()
        idle_remaining = (self.last_access_mono + self.idle_ttl_seconds) - now_mono
        hard_remaining = (self.created_mono + self.max_lifetime_seconds) - now_mono
        remaining = max(0.0, min(idle_remaining, hard_remaining))
        return datetime.now(UTC) + timedelta(seconds=remaining)

    def is_expired(self, now_mono: float | None = None) -> bool:
        current = time.monotonic() if now_mono is None else now_mono
        idle_expired = (current - self.last_access_mono) >= self.idle_ttl_seconds
        hard_expired = (current - self.created_mono) >= self.max_lifetime_seconds
        return idle_expired or hard_expired

    def touch(self, now_mono: float | None = None) -> None:
        self.last_access_mono = time.monotonic() if now_mono is None else now_mono


class SessionManager:
    """Async-safe ephemeral session store with atomic active-op lease tracking."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._sessions_root = settings.temp_storage_root / "sessions"
        self._sessions: dict[UUID, SessionRecord] = {}
        self._lock = asyncio.Lock()
        self._reaper_task: asyncio.Task[None] | None = None
        self._permission_mode = ensure_secure_directory(
            self._sessions_root,
            enforce_windows_acl=settings.enforce_windows_acl,
        )

    @property
    def root_dir(self) -> Path:
        return self._sessions_root

    @property
    def permission_mode(self) -> str:
        return self._permission_mode

    async def start(self) -> None:
        """Start periodic expired-session cleanup reaper."""
        ensure_secure_directory(
            self._sessions_root,
            enforce_windows_acl=self._settings.enforce_windows_acl,
        )
        if self._reaper_task is None or self._reaper_task.done():
            self._reaper_task = asyncio.create_task(self._reaper_loop())

    async def stop(self) -> None:
        """Stop reaper and deterministically clean up all active ephemeral sessions."""
        if self._reaper_task is not None:
            self._reaper_task.cancel()
            try:
                await self._reaper_task
            except asyncio.CancelledError:
                pass
            self._reaper_task = None
        await self.cleanup_all()

    async def _reaper_loop(self) -> None:
        while True:
            await asyncio.sleep(self._settings.session_reaper_interval_seconds)
            try:
                removed = await self.reap_expired()
                if removed:
                    logger.info(
                        "Reaped expired sessions",
                        extra={"reaped_count": removed},
                    )
            except Exception as exc:
                logger.error(
                    "Session reaper iteration failed",
                    extra={"error_type": type(exc).__name__},
                )

    def _validate_uuid4(self, session_id: UUID) -> UUID:
        if session_id.version != 4:
            raise UnprocessableEntityError(
                message="Session identifier must be a valid UUIDv4.",
                code="invalid_session_id",
            )
        return session_id

    def _enforce_ownership(
        self,
        record: SessionRecord,
        owner_subject: str,
        *,
        is_operator: bool = False,
    ) -> None:
        if is_operator:
            return
        if record.owner_authenticated or self._settings.deployment_mode == "remote":
            if record.owner_subject != owner_subject:
                raise ForbiddenError(
                    message="Caller does not own this session.",
                    code="session_ownership_violation",
                )

    async def create_session(
        self,
        *,
        owner_subject: str,
        owner_authenticated: bool,
        ttl_seconds: int | None = None,
    ) -> SessionRecord:
        """Create a new isolated UUIDv4 session directory and record."""
        await self.reap_expired()

        idle_ttl = self._settings.session_idle_ttl_seconds
        max_life = self._settings.session_max_lifetime_seconds
        if ttl_seconds is not None:
            if ttl_seconds > max_life:
                raise UnprocessableEntityError(
                    message="Requested ttl_seconds exceeds configured max lifetime.",
                    code="invalid_ttl",
                )
            idle_ttl = ttl_seconds

        async with self._lock:
            if len(self._sessions) >= self._settings.max_active_sessions:
                raise RateLimitError(
                    message="Maximum active session limit reached.",
                    code="session_capacity_exceeded",
                    headers={"Retry-After": "10"},
                )
            session_id = uuid.uuid4()
            session_dir = resolve_confined_path(self._sessions_root, str(session_id))
            uploads_dir = resolve_confined_path(session_dir, "uploads")
            work_dir = resolve_confined_path(session_dir, "work")
            exports_dir = resolve_confined_path(session_dir, "exports")

        now_dt = datetime.now(UTC)
        now_mono = time.monotonic()

        def _provision_workspace() -> str:
            # Harden session_dir; child dirs inherit owner-only DACL on Windows.
            mode = ensure_secure_directory(
                session_dir,
                enforce_windows_acl=self._settings.enforce_windows_acl,
            )
            uploads_dir.mkdir(parents=True, exist_ok=True)
            work_dir.mkdir(parents=True, exist_ok=True)
            exports_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(
                resolve_confined_path(session_dir, "meta.json"),
                {
                    "session_id": str(session_id),
                    "created_at": now_dt.isoformat(),
                    "idle_ttl_seconds": idle_ttl,
                    "max_lifetime_seconds": max_life,
                },
                enforce_windows_acl=self._settings.enforce_windows_acl,
            )
            return mode

        # Perform sync ACL subprocess calls and disk I/O outside self._lock (E1).
        try:
            perm_mode = await asyncio.to_thread(_provision_workspace)
        except BaseException:
            if session_dir.exists():
                try:
                    await asyncio.to_thread(
                        remove_tree_safe, self._sessions_root, session_dir
                    )
                except OSError:
                    pass
            raise

        record = SessionRecord(
            session_id=session_id,
            owner_subject=owner_subject,
            owner_authenticated=owner_authenticated,
            created_at=now_dt,
            created_mono=now_mono,
            last_access_mono=now_mono,
            idle_ttl_seconds=idle_ttl,
            max_lifetime_seconds=max_life,
            session_dir=session_dir,
            uploads_dir=uploads_dir,
            work_dir=work_dir,
            exports_dir=exports_dir,
            permission_mode=perm_mode,
        )

        capacity_filled = False
        async with self._lock:
            if len(self._sessions) >= self._settings.max_active_sessions:
                capacity_filled = True
            else:
                self._sessions[session_id] = record

        if capacity_filled:
            try:
                await asyncio.to_thread(
                    remove_tree_safe, self._sessions_root, session_dir
                )
            except OSError:
                pass
            raise RateLimitError(
                message="Maximum active session limit reached.",
                code="session_capacity_exceeded",
                headers={"Retry-After": "10"},
            )

        logger.info("Created ephemeral session", extra={"session_id": str(session_id)})
        return record

    async def acquire_operation(
        self,
        session_id: UUID,
        *,
        owner_subject: str,
        is_operator: bool = False,
        touch: bool = True,
    ) -> SessionRecord:
        """Atomically verify active session and increment its active_ops counter."""
        self._validate_uuid4(session_id)
        expired_dir: Path | None = None
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                raise NotFoundError(
                    message="Session not found.",
                    code="session_not_found",
                )
            if record.state == "closing":
                raise ConflictError(
                    message="Session is closing and cannot accept new operations.",
                    code="session_closing",
                )
            if record.is_expired():
                if record.active_ops == 0:
                    self._sessions.pop(session_id, None)
                    expired_dir = record.session_dir
                else:
                    record.state = "closing"
                    raise ConflictError(
                        message="Session has expired and is draining.",
                        code="session_closing",
                    )
            else:
                self._enforce_ownership(record, owner_subject, is_operator=is_operator)
                if touch:
                    record.touch()
                record.active_ops += 1
                record.ops_drained.clear()
                return record

        if expired_dir is not None:
            await asyncio.to_thread(remove_tree_safe, self._sessions_root, expired_dir)
        raise NotFoundError(
            message="Session has expired.",
            code="session_expired",
        )

    async def release_operation(self, session_id: UUID) -> None:
        """Safely decrement active_ops (never negative) and signal when drained."""
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                return
            if record.active_ops > 0:
                record.active_ops -= 1
            if record.active_ops == 0:
                record.ops_drained.set()

    @asynccontextmanager
    async def use_session(
        self,
        session_id: UUID,
        *,
        owner_subject: str,
        is_operator: bool = False,
        touch: bool = True,
    ) -> AsyncIterator[SessionRecord]:
        """Acquire a session operation lease and guarantee release in finally."""
        record = await self.acquire_operation(
            session_id,
            owner_subject=owner_subject,
            is_operator=is_operator,
            touch=touch,
        )
        try:
            yield record
        finally:
            await self.release_operation(session_id)

    async def get_session(
        self,
        session_id: UUID,
        *,
        owner_subject: str,
        is_operator: bool = False,
        touch: bool = True,
        allow_closing: bool = False,
    ) -> SessionRecord:
        """Retrieve a session, checking expiration, state, and ownership."""
        self._validate_uuid4(session_id)
        expired_dir: Path | None = None
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                raise NotFoundError(
                    message="Session not found.",
                    code="session_not_found",
                )
            if record.state == "closing" and not allow_closing:
                raise ConflictError(
                    message="Session is closing and cannot accept new operations.",
                    code="session_closing",
                )
            if record.is_expired() and record.state != "closing":
                if record.active_ops == 0:
                    self._sessions.pop(session_id, None)
                    expired_dir = record.session_dir
                else:
                    record.state = "closing"
                    raise ConflictError(
                        message="Session has expired and is draining.",
                        code="session_closing",
                    )
            else:
                self._enforce_ownership(record, owner_subject, is_operator=is_operator)
                if touch and record.state == "active":
                    record.touch()
                return record

        if expired_dir is not None:
            await asyncio.to_thread(remove_tree_safe, self._sessions_root, expired_dir)
        raise NotFoundError(
            message="Session has expired.",
            code="session_expired",
        )

    async def begin_session_close(
        self,
        session_id: UUID,
        *,
        owner_subject: str,
        is_operator: bool = False,
    ) -> SessionRecord:
        """Atomically transition session to 'closing' (idempotent under concurrency)."""
        self._validate_uuid4(session_id)
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                raise NotFoundError(
                    message="Session not found.",
                    code="session_not_found",
                )
            self._enforce_ownership(record, owner_subject, is_operator=is_operator)
            record.state = "closing"
            return record

    async def wait_for_ops_drained(
        self,
        session_id: UUID,
        *,
        timeout_seconds: float,
    ) -> bool:
        """Wait up to timeout_seconds for all registered session operations to exit."""
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is None or record.active_ops == 0:
                return True
            event = record.ops_drained
        try:
            await asyncio.wait_for(event.wait(), timeout=timeout_seconds)
            return True
        except TimeoutError:
            return False

    async def finalize_session_delete(
        self,
        session_id: UUID,
        *,
        owner_subject: str,
        is_operator: bool = False,
    ) -> int:
        """Delete workspace and record ONLY when active_ops == 0 (never premature)."""
        self._validate_uuid4(session_id)
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                raise NotFoundError(
                    message="Session not found.",
                    code="session_not_found",
                )
            self._enforce_ownership(record, owner_subject, is_operator=is_operator)
            if record.active_ops > 0:
                raise ConflictError(
                    message=(
                        "Session still has active operations; retry deletion shortly."
                    ),
                    code="session_cleanup_pending",
                )
            self._sessions.pop(session_id, None)
            target_dir = record.session_dir

        files_removed = await asyncio.to_thread(
            remove_tree_safe, self._sessions_root, target_dir
        )
        logger.info(
            "Deleted ephemeral session",
            extra={"session_id": str(session_id), "files_removed": files_removed},
        )
        return files_removed

    async def delete_session(
        self,
        session_id: UUID,
        *,
        owner_subject: str,
        is_operator: bool = False,
    ) -> int:
        """Convenience single-step close + finalize when no external jobs exist."""
        await self.begin_session_close(
            session_id,
            owner_subject=owner_subject,
            is_operator=is_operator,
        )
        drained = await self.wait_for_ops_drained(
            session_id,
            timeout_seconds=self._settings.session_cleanup_grace_seconds,
        )
        if not drained:
            raise ConflictError(
                message="Session still has active operations; retry deletion shortly.",
                code="session_cleanup_pending",
            )
        return await self.finalize_session_delete(
            session_id,
            owner_subject=owner_subject,
            is_operator=is_operator,
        )

    async def register_image(
        self,
        session_id: UUID,
        image_record: StoredImageRecord,
        *,
        allow_closing: bool = False,
        max_images: int | None = None,
    ) -> None:
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                raise NotFoundError(
                    message="Session not found.",
                    code="session_not_found",
                )
            if record.state == "closing" and not allow_closing:
                raise ConflictError(
                    message="Session is closing and cannot accept new images.",
                    code="session_closing",
                )
        async with record.state_lock:
            if max_images is not None and len(record.images) >= max_images:
                raise RateLimitError(
                    message="Maximum number of images per session reached.",
                    code="session_image_limit_exceeded",
                )
            record.images[image_record.image_id] = image_record
            record.touch()

    async def get_image_count(self, session: SessionRecord) -> int:
        """Return current image count inside the session under state_lock."""
        async with session.state_lock:
            return len(session.images)

    async def get_image_record_locked(
        self,
        session: SessionRecord,
        image_id: UUID,
    ) -> StoredImageRecord:
        if image_id.version != 4:
            raise UnprocessableEntityError(
                message="Image identifier must be a valid UUIDv4.",
                code="invalid_image_id",
            )
        async with session.state_lock:
            image = session.images.get(image_id)
        if image is None:
            raise NotFoundError(
                message="Image not found in session.",
                code="image_not_found",
            )
        return image

    async def assert_image_unlocked(
        self,
        session: SessionRecord,
        image_id: UUID,
    ) -> StoredImageRecord:
        """Verify image exists and is unlocked under session.state_lock."""
        if image_id.version != 4:
            raise UnprocessableEntityError(
                message="Image identifier must be a valid UUIDv4.",
                code="invalid_image_id",
            )
        async with session.state_lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
            _assert_image_unlocked_locked(image)
            return image

    async def get_image_record(
        self,
        session_id: UUID,
        image_id: UUID,
        *,
        owner_subject: str,
        is_operator: bool = False,
    ) -> tuple[SessionRecord, StoredImageRecord]:
        record = await self.get_session(
            session_id, owner_subject=owner_subject, is_operator=is_operator
        )
        image = await self.get_image_record_locked(record, image_id)
        return record, image

    def _apply_image_state_fields(
        self,
        image: StoredImageRecord,
        *,
        scan_id: UUID | None = None,
        warped_width: int | None = None,
        warped_height: int | None = None,
        auto_detected: bool | None = None,
        auto_detected_corners: list[list[float]] | None = None,
        detection_confidence: float | None = None,
        is_clipped: bool | None = None,
        needs_manual_review: bool | None = None,
        last_scan_params: dict[str, Any] | None = None,
        last_enhance_params: dict[str, Any] | None = None,
        manual_corners: list[list[float]] | None = None,
        clear_manual_corners: bool = False,
        clear_scan_state: bool = False,
        has_warped: bool | None = None,
        has_enhanced: bool | None = None,
        has_thumbnail: bool | None = None,
    ) -> None:
        if clear_scan_state:
            image.scan_id = None
            image.warped_width = None
            image.warped_height = None
            image.auto_detected = None
            image.has_warped = False
            image.has_enhanced = False
            image.has_thumbnail = False
            image.last_scan_params = None
            image.last_enhance_params = None
        if scan_id is not None:
            image.scan_id = scan_id
        if warped_width is not None:
            image.warped_width = warped_width
        if warped_height is not None:
            image.warped_height = warped_height
        if auto_detected is not None:
            image.auto_detected = auto_detected
        if auto_detected_corners is not None:
            image.auto_detected_corners = [list(pt) for pt in auto_detected_corners]
        if detection_confidence is not None:
            image.detection_confidence = detection_confidence
        if is_clipped is not None:
            image.is_clipped = is_clipped
        if needs_manual_review is not None:
            image.needs_manual_review = needs_manual_review
        if last_scan_params is not None:
            image.last_scan_params = dict(last_scan_params)
        if last_enhance_params is not None:
            image.last_enhance_params = dict(last_enhance_params)
        if clear_manual_corners:
            image.manual_corners = None
        elif manual_corners is not None:
            image.manual_corners = [list(pt) for pt in manual_corners]
        if has_warped is not None:
            image.has_warped = has_warped
        if has_enhanced is not None:
            image.has_enhanced = has_enhanced
        if has_thumbnail is not None:
            image.has_thumbnail = has_thumbnail

    async def update_image_scan_state(
        self,
        session: SessionRecord,
        image_id: UUID,
        *,
        require_unlocked: bool = False,
        scan_id: UUID | None = None,
        warped_width: int | None = None,
        warped_height: int | None = None,
        auto_detected: bool | None = None,
        auto_detected_corners: list[list[float]] | None = None,
        detection_confidence: float | None = None,
        is_clipped: bool | None = None,
        needs_manual_review: bool | None = None,
        last_scan_params: dict[str, Any] | None = None,
        last_enhance_params: dict[str, Any] | None = None,
        manual_corners: list[list[float]] | None = None,
        clear_manual_corners: bool = False,
        clear_scan_state: bool = False,
        has_warped: bool | None = None,
        has_enhanced: bool | None = None,
        has_thumbnail: bool | None = None,
    ) -> StoredImageRecord:
        """Atomically update cached scan/enhancement metadata under state_lock."""
        async with session.state_lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
            if require_unlocked:
                _assert_image_unlocked_locked(image)
            self._apply_image_state_fields(
                image,
                scan_id=scan_id,
                warped_width=warped_width,
                warped_height=warped_height,
                auto_detected=auto_detected,
                auto_detected_corners=auto_detected_corners,
                detection_confidence=detection_confidence,
                is_clipped=is_clipped,
                needs_manual_review=needs_manual_review,
                last_scan_params=last_scan_params,
                last_enhance_params=last_enhance_params,
                manual_corners=manual_corners,
                clear_manual_corners=clear_manual_corners,
                clear_scan_state=clear_scan_state,
                has_warped=has_warped,
                has_enhanced=has_enhanced,
                has_thumbnail=has_thumbnail,
            )
            session.touch()
            return image

    async def capture_scan_context(
        self,
        session: SessionRecord,
        image_id: UUID,
        *,
        preview_only: bool,
        require_unlocked: bool = False,
    ) -> tuple[str, list[list[float]] | None, UUID | None, int, int]:
        """Atomically snapshot scan inputs, state_revision, and seq under state_lock."""
        async with session.state_lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
            if require_unlocked:
                _assert_image_unlocked_locked(image)
            live_seq = 0
            if preview_only:
                image.preview_seq += 1
                live_seq = image.preview_seq
            corners_snapshot = (
                [list(pt) for pt in image.manual_corners]
                if image.manual_corners is not None
                else None
            )
            return (
                image.filename,
                corners_snapshot,
                image.scan_id,
                image.state_revision,
                live_seq,
            )

    async def reserve_live_preview_context(
        self,
        session: SessionRecord,
        image_id: UUID,
    ) -> tuple[str, list[list[float]] | None, UUID | None, int]:
        """Atomically snapshot image scan inputs and reserve next preview_seq."""
        filename, corners, scan_id, _, live_seq = await self.capture_scan_context(
            session, image_id, preview_only=True
        )
        return filename, corners, scan_id, live_seq

    async def invalidate_and_update_image_state(
        self,
        session: SessionRecord,
        image_id: UUID,
        *,
        artifact_fn: Callable[[], None] | None = None,
        expected_state_revision: int | None = None,
        bump_state_revision: bool = False,
        require_unlocked: bool = False,
        scan_id: UUID | None = None,
        warped_width: int | None = None,
        warped_height: int | None = None,
        auto_detected: bool | None = None,
        auto_detected_corners: list[list[float]] | None = None,
        detection_confidence: float | None = None,
        is_clipped: bool | None = None,
        needs_manual_review: bool | None = None,
        last_scan_params: dict[str, Any] | None = None,
        last_enhance_params: dict[str, Any] | None = None,
        manual_corners: list[list[float]] | None = None,
        clear_manual_corners: bool = False,
        clear_scan_state: bool = False,
        has_warped: bool | None = None,
        has_enhanced: bool | None = None,
        has_thumbnail: bool | None = None,
    ) -> tuple[StoredImageRecord, int]:
        """Atomically verify state_revision, commit/cleanup artifacts, invalidate
        live previews, and update image metadata under per-session ``state_lock``.

        Never holds global ``self._lock`` during filesystem I/O (G1 / §5.1).
        """
        async with session.state_lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
            if require_unlocked:
                _assert_image_unlocked_locked(image)
            if (
                expected_state_revision is not None
                and image.state_revision != expected_state_revision
            ):
                raise ConflictError(
                    message=(
                        "Image state was updated by a newer operation; "
                        "stale scan result rejected."
                    ),
                    code="stale_scan_revision",
                )
            next_floor = 0

            def _commit_state(_: Any = None) -> None:
                nonlocal next_floor
                next_floor = max(image.preview_seq, image.committed_preview_seq) + 1
                image.preview_seq = next_floor
                image.committed_preview_seq = next_floor
                if bump_state_revision:
                    image.state_revision += 1
                self._apply_image_state_fields(
                    image,
                    scan_id=scan_id,
                    warped_width=warped_width,
                    warped_height=warped_height,
                    auto_detected=auto_detected,
                    auto_detected_corners=auto_detected_corners,
                    detection_confidence=detection_confidence,
                    is_clipped=is_clipped,
                    needs_manual_review=needs_manual_review,
                    last_scan_params=last_scan_params,
                    last_enhance_params=last_enhance_params,
                    manual_corners=manual_corners,
                    clear_manual_corners=clear_manual_corners,
                    clear_scan_state=clear_scan_state,
                    has_warped=has_warped,
                    has_enhanced=has_enhanced,
                    has_thumbnail=has_thumbnail,
                )
                session.touch()

            if artifact_fn is not None:
                await _run_to_thread_holding_lock(
                    artifact_fn,
                    on_success=_commit_state,
                )
            else:
                _commit_state()
            return image, next_floor

    async def next_preview_seq(self, session: SessionRecord, image_id: UUID) -> int:
        """Reserve a monotonically increasing sequence ID for live previews."""
        async with session.state_lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
            image.preview_seq += 1
            return image.preview_seq

    async def commit_live_preview_artifact(
        self,
        session: SessionRecord,
        image_id: UUID,
        seq: int,
        write_fn: Callable[[], None],
        *,
        require_unlocked: bool = False,
    ) -> bool:
        """Atomically check preview seq and commit live artifact under state_lock.

        Holding per-session ``state_lock`` (NOT global ``self._lock``) prevents
        an older preview from overwriting a newer preview while keeping unrelated
        sessions completely unblocked (§5.1).
        """
        async with session.state_lock:
            image = session.images.get(image_id)
            if image is None:
                return False
            if require_unlocked:
                _assert_image_unlocked_locked(image)
            if seq < image.committed_preview_seq:
                return False

            def _commit_seq(_: Any = None) -> None:
                image.committed_preview_seq = seq
                session.touch()

            await _run_to_thread_holding_lock(write_fn, on_success=_commit_seq)
            return True

    async def read_cached_thumbnail_or_snapshot(
        self,
        session: SessionRecord,
        image_id: UUID,
        thumb_path: Path,
    ) -> tuple[bytes | None, dict[str, Any]]:
        """Atomically read cached thumbnail bytes or snapshot source metadata.

        Reads under ``session.state_lock`` (cancellation-safe) so a concurrent
        enhancement cannot unlink ``thumbnail.jpg`` between check and read.
        """
        async with session.state_lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
            cached: bytes | None = None
            if image.has_thumbnail:
                cached = await _run_to_thread_holding_lock(
                    lambda: _read_bytes_if_exists(thumb_path)
                )
                if cached is None:
                    image.has_thumbnail = False
            meta = {
                "filename": image.filename,
                "has_enhanced": image.has_enhanced,
                "has_warped": image.has_warped,
                "state_revision": image.state_revision,
                "active_batch_id": image.active_batch_id,
            }
            return cached, meta

    async def commit_thumbnail_artifact(
        self,
        session: SessionRecord,
        image_id: UUID,
        expected_state_revision: int,
        write_fn: Callable[[], None],
    ) -> bool:
        """Persist a lazy thumbnail atomically under state_lock if revision matches."""
        async with session.state_lock:
            image = session.images.get(image_id)
            if (
                image is None
                or image.state_revision != expected_state_revision
                or image.active_batch_id is not None
            ):
                return False

            def _commit_thumb(_: Any = None) -> None:
                image.has_thumbnail = True
                session.touch()

            await _run_to_thread_holding_lock(write_fn, on_success=_commit_thumb)
            return True

    async def invalidate_live_preview_seq(
        self,
        session: SessionRecord,
        image_id: UUID,
        cleanup_fn: Callable[[], None] | None = None,
    ) -> int:
        """Invalidate all in-flight live preview sequences and remove stale artifact."""
        _, next_floor = await self.invalidate_and_update_image_state(
            session, image_id, artifact_fn=cleanup_fn
        )
        return next_floor

    async def try_commit_preview_seq(
        self, session: SessionRecord, image_id: UUID, seq: int
    ) -> bool:
        """Return True and record seq only if it is newer than committed preview."""
        async with session.state_lock:
            image = session.images.get(image_id)
            if image is None or seq < image.committed_preview_seq:
                return False
            image.committed_preview_seq = seq
            session.touch()
            return True

    async def _persist_state_snapshot_locked(
        self,
        session: SessionRecord,
        *,
        pages: list[PageRecord] | None = None,
        batches: dict[UUID, BatchRecord] | None = None,
        updated_at: datetime | None = None,
        on_success: Callable[[None], None] | None = None,
    ) -> None:
        """Atomically persist state.json strictly under session.state_lock (§5.3)."""
        target_pages = session.pages if pages is None else pages
        target_batches = session.batches if batches is None else batches
        ts = datetime.now(UTC) if updated_at is None else updated_at
        payload = _serialize_state_snapshot(
            session.session_id,
            target_pages,
            target_batches,
            ts,
        )
        state_path = resolve_confined_path(session.session_dir, "state.json")
        await _run_to_thread_holding_lock(
            lambda: atomic_write_json(
                state_path,
                payload,
                enforce_windows_acl=self._settings.enforce_windows_acl,
            ),
            on_success=on_success,
        )

    def _build_pages_snapshot_locked(
        self,
        session: SessionRecord,
    ) -> list[dict[str, Any]]:
        """Build immutable dict snapshots joining PageRecord and StoredImageRecord."""
        snapshots: list[dict[str, Any]] = []
        for page in session.pages:
            image = session.images.get(page.image_id)
            if image is None:
                continue
            snapshots.append(
                {
                    "page_id": page.page_id,
                    "image_id": page.image_id,
                    "order_index": page.order_index,
                    "rotation_deg": page.rotation_deg,
                    "width": image.width,
                    "height": image.height,
                    "warped_width": image.warped_width,
                    "warped_height": image.warped_height,
                    "has_warped": image.has_warped,
                    "has_enhanced": image.has_enhanced,
                    "auto_detected": image.auto_detected,
                    "auto_detected_corners": (
                        [list(pt) for pt in image.auto_detected_corners]
                        if image.auto_detected_corners is not None
                        else None
                    ),
                    "manual_corners": (
                        [list(pt) for pt in image.manual_corners]
                        if image.manual_corners is not None
                        else None
                    ),
                    "detection_confidence": image.detection_confidence,
                    "is_clipped": image.is_clipped,
                    "needs_manual_review": image.needs_manual_review,
                    "state_revision": image.state_revision,
                    "active_batch_id": image.active_batch_id,
                    "created_at": page.created_at,
                    "updated_at": page.updated_at,
                }
            )
        return snapshots

    async def get_pages_snapshot(self, session: SessionRecord) -> list[dict[str, Any]]:
        """Return an atomic point-in-time snapshot of the session page stack."""
        async with session.state_lock:
            return self._build_pages_snapshot_locked(session)

    async def apply_page_action(
        self,
        session: SessionRecord,
        *,
        action: Literal["add", "remove", "reorder", "replace", "rotate"],
        image_ids: list[UUID] | None = None,
        insert_index: int | None = None,
        page_ids: list[UUID] | None = None,
        page_order: list[UUID] | None = None,
        page_id: UUID | None = None,
        image_id: UUID | None = None,
        preserve_rotation: bool = False,
        delta_deg: int | None = None,
    ) -> list[dict[str, Any]]:
        """Validate, atomically persist state.json, and commit one API-18 action."""
        now_dt = datetime.now(UTC)
        async with session.state_lock:
            current = list(session.pages)
            candidate: list[PageRecord]

            if action == "add":
                req_ids = list(image_ids or [])
                if not req_ids:
                    raise UnprocessableEntityError(
                        message="image_ids must not be empty.",
                        code="invalid_page_request",
                    )
                if len(set(req_ids)) != len(req_ids):
                    raise UnprocessableEntityError(
                        message="Duplicate image_id values in add request.",
                        code="duplicate_image_id",
                    )
                existing_img_ids = {p.image_id for p in current}
                for iid in req_ids:
                    if iid not in session.images:
                        raise NotFoundError(
                            message="Image not found in session.",
                            code="image_not_found",
                        )
                    if iid in existing_img_ids:
                        raise UnprocessableEntityError(
                            message="Image is already present in the page stack.",
                            code="duplicate_page_image",
                        )
                max_pages = self._settings.max_pages_per_document
                if len(current) + len(req_ids) > max_pages:
                    raise UnprocessableEntityError(
                        message=f"Document exceeds maximum of {max_pages} pages.",
                        code="page_limit_exceeded",
                    )
                if insert_index is None:
                    pos = len(current)
                elif 0 <= insert_index <= len(current):
                    pos = insert_index
                else:
                    raise UnprocessableEntityError(
                        message="insert_index is out of bounds for current page stack.",
                        code="invalid_insert_index",
                    )
                new_entries = [
                    PageRecord(
                        page_id=uuid.uuid4(),
                        image_id=iid,
                        order_index=0,
                        rotation_deg=0,
                        created_at=now_dt,
                        updated_at=now_dt,
                    )
                    for iid in req_ids
                ]
                merged = current[:pos] + new_entries + current[pos:]
                candidate = [
                    replace(p, order_index=idx) for idx, p in enumerate(merged)
                ]

            elif action == "remove":
                req_pids = list(page_ids or [])
                if not req_pids:
                    raise UnprocessableEntityError(
                        message="page_ids must not be empty.",
                        code="invalid_page_request",
                    )
                if len(set(req_pids)) != len(req_pids):
                    raise UnprocessableEntityError(
                        message="Duplicate page_id values in remove request.",
                        code="duplicate_page_id",
                    )
                existing_pids = {p.page_id for p in current}
                missing = [pid for pid in req_pids if pid not in existing_pids]
                if missing:
                    raise NotFoundError(
                        message="Page not found in session.",
                        code="page_not_found",
                    )
                remove_set = set(req_pids)
                kept = [p for p in current if p.page_id not in remove_set]
                candidate = [replace(p, order_index=idx) for idx, p in enumerate(kept)]

            elif action == "reorder":
                req_order = list(page_order or [])
                existing_map = {p.page_id: p for p in current}
                if len(set(req_order)) != len(req_order) or set(req_order) != set(
                    existing_map.keys()
                ):
                    raise UnprocessableEntityError(
                        message=(
                            "page_order must be an exact permutation "
                            "of current page_ids."
                        ),
                        code="invalid_page_order",
                    )
                candidate = [
                    replace(
                        existing_map[pid],
                        order_index=idx,
                        updated_at=(
                            now_dt
                            if existing_map[pid].order_index != idx
                            else existing_map[pid].updated_at
                        ),
                    )
                    for idx, pid in enumerate(req_order)
                ]

            elif action == "replace":
                if page_id is None or image_id is None:
                    raise UnprocessableEntityError(
                        message="page_id and image_id are required for replace.",
                        code="invalid_page_request",
                    )
                target_idx = next(
                    (i for i, p in enumerate(current) if p.page_id == page_id),
                    None,
                )
                if target_idx is None:
                    raise NotFoundError(
                        message="Page not found in session.",
                        code="page_not_found",
                    )
                new_image = session.images.get(image_id)
                if new_image is None:
                    raise NotFoundError(
                        message="Image not found in session.",
                        code="image_not_found",
                    )
                old_page = current[target_idx]
                old_image = session.images.get(old_page.image_id)
                if old_image is not None:
                    _assert_image_unlocked_locked(old_image)
                _assert_image_unlocked_locked(new_image)
                if image_id != old_page.image_id and any(
                    p.image_id == image_id for p in current
                ):
                    raise UnprocessableEntityError(
                        message=(
                            "Replacement image is already assigned to another page."
                        ),
                        code="duplicate_page_image",
                    )
                next_rot: PageRotationDeg = (
                    old_page.rotation_deg if preserve_rotation else 0
                )
                candidate = list(current)
                candidate[target_idx] = replace(
                    old_page,
                    image_id=image_id,
                    rotation_deg=next_rot,
                    updated_at=now_dt,
                )

            elif action == "rotate":
                req_pids = list(page_ids or [])
                if not req_pids:
                    raise UnprocessableEntityError(
                        message="page_ids must not be empty.",
                        code="invalid_page_request",
                    )
                if len(set(req_pids)) != len(req_pids):
                    raise UnprocessableEntityError(
                        message="Duplicate page_id values in rotate request.",
                        code="duplicate_page_id",
                    )
                if (
                    delta_deg is None
                    or isinstance(delta_deg, bool)
                    or not isinstance(delta_deg, int)
                    or delta_deg not in VALID_DELTA_DEGS
                ):
                    raise UnprocessableEntityError(
                        message=(
                            "delta_deg must be one of -270, -180, -90, 90, 180, or 270."
                        ),
                        code="invalid_rotation",
                    )
                existing_pids = {p.page_id for p in current}
                if any(pid not in existing_pids for pid in req_pids):
                    raise NotFoundError(
                        message="Page not found in session.",
                        code="page_not_found",
                    )
                target_set = set(req_pids)
                candidate = []
                for p in current:
                    if p.page_id in target_set:
                        next_deg = cast(
                            PageRotationDeg,
                            ((p.rotation_deg + delta_deg) % 360 + 360) % 360,
                        )
                        candidate.append(
                            replace(p, rotation_deg=next_deg, updated_at=now_dt)
                        )
                    else:
                        candidate.append(p)
            else:
                raise UnprocessableEntityError(
                    message=f"Unsupported page action: {action!r}.",
                    code="invalid_page_request",
                )

            # Write-before-commit: state.json failure leaves in-memory state unchanged;
            # on_success keeps in-memory state aligned if cancelled post-os.replace.
            def _commit_pages(_: None = None) -> None:
                session.pages = candidate
                session.touch()

            await self._persist_state_snapshot_locked(
                session,
                pages=candidate,
                updated_at=now_dt,
                on_success=_commit_pages,
            )
            return self._build_pages_snapshot_locked(session)

    async def register_export(
        self,
        session: SessionRecord,
        export_record: StoredExportRecord,
    ) -> None:
        """Track a newly created export artifact inside the active session."""
        async with self._lock:
            if session.session_id not in self._sessions:
                raise NotFoundError(
                    message="Session not found.",
                    code="session_not_found",
                )
        async with session.state_lock:
            session.exports[export_record.export_id] = export_record
            session.touch()

    async def get_export_record_locked(
        self,
        session: SessionRecord,
        export_id: UUID,
    ) -> StoredExportRecord:
        if export_id.version != 4:
            raise UnprocessableEntityError(
                message="Export identifier must be a valid UUIDv4.",
                code="invalid_export_id",
            )
        async with session.state_lock:
            export_rec = session.exports.get(export_id)
        if export_rec is None:
            raise NotFoundError(
                message="Export not found in session.",
                code="export_not_found",
            )
        return export_rec

    async def delete_image(
        self,
        session_id: UUID,
        image_id: UUID,
        *,
        owner_subject: str,
        is_operator: bool = False,
    ) -> None:
        async with self.use_session(
            session_id,
            owner_subject=owner_subject,
            is_operator=is_operator,
        ) as record:
            if image_id.version != 4:
                raise UnprocessableEntityError(
                    message="Image identifier must be a valid UUIDv4.",
                    code="invalid_image_id",
                )
            bound_exports: list[Path] = []
            file_path: Path | None = None
            cache_dir: Path | None = None
            deleted_in_memory = False
            try:
                async with record.state_lock:
                    image = record.images.get(image_id)
                    if image is None:
                        raise NotFoundError(
                            message="Image not found in session.",
                            code="image_not_found",
                        )
                    _assert_image_unlocked_locked(image)
                    file_path = resolve_confined_path(
                        record.uploads_dir, image.filename
                    )
                    cache_dir = resolve_confined_path(record.work_dir, str(image_id))
                    remaining_pages = [
                        replace(p, order_index=idx)
                        for idx, p in enumerate(
                            p for p in record.pages if p.image_id != image_id
                        )
                    ]
                    pages_changed = len(remaining_pages) != len(record.pages)

                    def _commit_delete(_: None = None) -> None:
                        nonlocal deleted_in_memory
                        if pages_changed:
                            record.pages = remaining_pages
                        record.images.pop(image_id, None)
                        # Preserve finalized multi-page/ZIP exports (D4 immutability);
                        # cascade single-image exports only.
                        to_remove = [
                            eid
                            for eid, exp in record.exports.items()
                            if exp.kind == "single" and exp.image_id == image_id
                        ]
                        for eid in to_remove:
                            exp = record.exports.pop(eid)
                            bound_exports.append(
                                resolve_confined_path(
                                    record.exports_dir, exp.stored_filename
                                )
                            )
                        record.touch()
                        deleted_in_memory = True

                    if pages_changed:
                        # Persist state.json before mutating in-memory state or files;
                        # on_success keeps memory aligned if cancelled post-os.replace.
                        await self._persist_state_snapshot_locked(
                            record,
                            pages=remaining_pages,
                            on_success=_commit_delete,
                        )
                    else:
                        _commit_delete()
            finally:
                if deleted_in_memory:
                    if file_path is not None:
                        file_path.unlink(missing_ok=True)
                    for exp_path in bound_exports:
                        exp_path.unlink(missing_ok=True)
            if deleted_in_memory and cache_dir is not None and cache_dir.exists():
                await asyncio.to_thread(remove_tree_safe, record.work_dir, cache_dir)

    async def reap_expired(self) -> int:
        """Purge expired sessions with zero active operations."""
        now_mono = time.monotonic()
        to_remove: list[Path] = []
        async with self._lock:
            expired_ids = [
                sid
                for sid, rec in self._sessions.items()
                if rec.is_expired(now_mono) and rec.active_ops == 0
            ]
            for sid in expired_ids:
                rec = self._sessions.pop(sid)
                to_remove.append(rec.session_dir)

        for target_dir in to_remove:
            try:
                await asyncio.to_thread(
                    remove_tree_safe, self._sessions_root, target_dir
                )
            except OSError as exc:
                logger.warning(
                    "Failed to remove expired session directory",
                    extra={"error_type": type(exc).__name__},
                )
        return len(to_remove)

    async def cleanup_all(self) -> int:
        """Deterministically purge sessions during shutdown (skipping active ops)."""
        async with self._lock:
            removable = [
                sid for sid, rec in self._sessions.items() if rec.active_ops == 0
            ]
            dirs = [self._sessions.pop(sid).session_dir for sid in removable]
        removed = 0
        for target_dir in dirs:
            try:
                removed += await asyncio.to_thread(
                    remove_tree_safe, self._sessions_root, target_dir
                )
            except OSError as exc:
                logger.warning(
                    "Failed to remove session directory during shutdown",
                    extra={"error_type": type(exc).__name__},
                )
        return removed

    async def get_active_ops(self, session_id: UUID) -> int:
        """Return current active operation lease count (for diagnostics/tests)."""
        async with self._lock:
            record = self._sessions.get(session_id)
            return record.active_ops if record is not None else 0

    async def expire_session_for_testing(self, session_id: UUID) -> None:
        """Helper unavailable via HTTP for deterministic TTL tests."""
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is not None:
                record.last_access_mono -= record.idle_ttl_seconds + 1.0
