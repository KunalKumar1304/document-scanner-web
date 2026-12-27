"""Ephemeral UUIDv4 session management with operation-lease lifecycle (F4-04).

Covers SRS ARCH-13, SEC-03, SEC-09, SEC-10, SEC-12, F4-04, F4-05.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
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


@dataclass
class StoredExportRecord:
    """Metadata for a generated downloadable export artifact inside a session."""

    export_id: UUID
    image_id: UUID
    stored_filename: str
    download_filename: str
    media_type: str
    format: str
    size_bytes: int
    created_at: datetime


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
    images: dict[UUID, StoredImageRecord] = field(default_factory=dict)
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
            record.images[image_record.image_id] = image_record
            record.touch()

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
        async with self._lock:
            image = session.images.get(image_id)
        if image is None:
            raise NotFoundError(
                message="Image not found in session.",
                code="image_not_found",
            )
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
        manual_corners: list[list[float]] | None = None,
        clear_manual_corners: bool = False,
        clear_scan_state: bool = False,
        has_warped: bool | None = None,
        has_enhanced: bool | None = None,
    ) -> None:
        if clear_scan_state:
            image.scan_id = None
            image.warped_width = None
            image.warped_height = None
            image.auto_detected = None
            image.has_warped = False
            image.has_enhanced = False
        if scan_id is not None:
            image.scan_id = scan_id
        if warped_width is not None:
            image.warped_width = warped_width
        if warped_height is not None:
            image.warped_height = warped_height
        if auto_detected is not None:
            image.auto_detected = auto_detected
        if clear_manual_corners:
            image.manual_corners = None
        elif manual_corners is not None:
            image.manual_corners = [list(pt) for pt in manual_corners]
        if has_warped is not None:
            image.has_warped = has_warped
        if has_enhanced is not None:
            image.has_enhanced = has_enhanced

    async def update_image_scan_state(
        self,
        session: SessionRecord,
        image_id: UUID,
        *,
        scan_id: UUID | None = None,
        warped_width: int | None = None,
        warped_height: int | None = None,
        auto_detected: bool | None = None,
        manual_corners: list[list[float]] | None = None,
        clear_manual_corners: bool = False,
        clear_scan_state: bool = False,
        has_warped: bool | None = None,
        has_enhanced: bool | None = None,
    ) -> StoredImageRecord:
        """Atomically update cached scan/enhancement metadata for an image."""
        async with self._lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
            self._apply_image_state_fields(
                image,
                scan_id=scan_id,
                warped_width=warped_width,
                warped_height=warped_height,
                auto_detected=auto_detected,
                manual_corners=manual_corners,
                clear_manual_corners=clear_manual_corners,
                clear_scan_state=clear_scan_state,
                has_warped=has_warped,
                has_enhanced=has_enhanced,
            )
            session.touch()
            return image

    async def capture_scan_context(
        self,
        session: SessionRecord,
        image_id: UUID,
        *,
        preview_only: bool,
    ) -> tuple[str, list[list[float]] | None, UUID | None, int, int]:
        """Atomically snapshot scan inputs, state_revision, and seq under _lock."""
        async with self._lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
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
        scan_id: UUID | None = None,
        warped_width: int | None = None,
        warped_height: int | None = None,
        auto_detected: bool | None = None,
        manual_corners: list[list[float]] | None = None,
        clear_manual_corners: bool = False,
        clear_scan_state: bool = False,
        has_warped: bool | None = None,
        has_enhanced: bool | None = None,
    ) -> tuple[StoredImageRecord, int]:
        """Atomically verify state_revision, commit/cleanup artifacts, invalidate
        live previews, and update image metadata in a single ``self._lock`` hold.
        """
        async with self._lock:
            image = session.images.get(image_id)
            if image is None:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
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
            if artifact_fn is not None:
                await asyncio.to_thread(artifact_fn)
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
                manual_corners=manual_corners,
                clear_manual_corners=clear_manual_corners,
                clear_scan_state=clear_scan_state,
                has_warped=has_warped,
                has_enhanced=has_enhanced,
            )
            session.touch()
            return image, next_floor

    async def next_preview_seq(self, session: SessionRecord, image_id: UUID) -> int:
        """Reserve a monotonically increasing sequence ID for live previews."""
        async with self._lock:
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
    ) -> bool:
        """Atomically check preview seq and commit the live artifact under _lock.

        Holding ``self._lock`` across both sequence validation and artifact
        write prevents an older preview from overwriting a newer preview or
        resurrecting after a committed scan / corner update invalidation.
        """
        async with self._lock:
            image = session.images.get(image_id)
            if image is None or seq < image.committed_preview_seq:
                return False
            await asyncio.to_thread(write_fn)
            image.committed_preview_seq = seq
            session.touch()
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
        async with self._lock:
            image = session.images.get(image_id)
            if image is None or seq < image.committed_preview_seq:
                return False
            image.committed_preview_seq = seq
            session.touch()
            return True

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
        async with self._lock:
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
            image = await self.get_image_record_locked(record, image_id)
            file_path = resolve_confined_path(record.uploads_dir, image.filename)
            cache_dir = resolve_confined_path(record.work_dir, str(image_id))
            bound_exports: list[Path] = []
            async with self._lock:
                record.images.pop(image_id, None)
                to_remove = [
                    eid
                    for eid, exp in record.exports.items()
                    if exp.image_id == image_id
                ]
                for eid in to_remove:
                    exp = record.exports.pop(eid)
                    bound_exports.append(
                        resolve_confined_path(record.exports_dir, exp.stored_filename)
                    )
                record.touch()
            file_path.unlink(missing_ok=True)
            for exp_path in bound_exports:
                exp_path.unlink(missing_ok=True)
            if cache_dir.exists():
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
