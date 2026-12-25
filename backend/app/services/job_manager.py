"""Bounded in-memory background worker queue (SRS F172, ADR-03, API-25/26).

Architecture notes:
- Uses an in-memory bounded asyncio queue inside the modular monolith.
- Queued and running jobs are NOT durable across process restarts; restarting
  the process discards in-memory job state and queued work.
- Cooperative cancellation sets a CancellationToken flag and cancels asyncio
  tasks. Instantaneous interruption of blocking native CV, CUDA, or OCR calls
  cannot be guaranteed; external binaries use killable subprocess isolation.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from app.core.config import Settings
from app.core.errors import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    UnprocessableEntityError,
)
from app.models.schemas import (
    TERMINAL_JOB_STATUSES,
    JobScope,
    JobStatus,
)

logger = logging.getLogger("app.jobs")


class CancellationToken:
    """Cooperative cancellation signal passed to background job callables."""

    def __init__(self) -> None:
        self._event = asyncio.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    async def wait(self) -> None:
        await self._event.wait()


class JobCancelledError(Exception):
    """Raised internally by jobs observing cooperative cancellation."""


def _validate_artifact_in_workspace(path: Path, workspace: Path | None) -> Path:
    """Validate artifact path is a non-symlink file strictly inside workspace."""
    if workspace is None:
        raise BadRequestError(
            message="Job has no authorized workspace for temporary artifacts.",
            code="artifact_workspace_missing",
        )
    raw = str(path)
    if "\x00" in raw:
        raise BadRequestError(
            message="Invalid artifact path.",
            code="invalid_artifact_path",
        )

    resolved_workspace = workspace.resolve(strict=False)
    # Reject symlinks anywhere along the target path relative to workspace.
    if path.is_symlink():
        raise BadRequestError(
            message="Symlink artifacts are not permitted.",
            code="artifact_symlink_blocked",
        )
    # Check parent chain up to (not past) workspace for symlinks.
    if path.is_absolute():
        curr = path.parent
        while curr != curr.parent:
            if curr.is_symlink():
                raise BadRequestError(
                    message="Artifact path traverses a symlink.",
                    code="artifact_symlink_blocked",
                )
            if curr.resolve(strict=False) == resolved_workspace:
                break
            curr = curr.parent
        candidate = path.resolve(strict=False)
    else:
        if ".." in path.parts:
            raise BadRequestError(
                message="Artifact path escapes authorized workspace.",
                code="artifact_outside_workspace",
            )
        joined = resolved_workspace.joinpath(path)
        curr = joined
        while curr != resolved_workspace and curr != curr.parent:
            if curr.is_symlink():
                raise BadRequestError(
                    message="Artifact path traverses a symlink.",
                    code="artifact_symlink_blocked",
                )
            curr = curr.parent
        candidate = joined.resolve(strict=False)

    try:
        rel = candidate.relative_to(resolved_workspace)
    except ValueError as exc:
        raise BadRequestError(
            message="Artifact path escapes authorized workspace.",
            code="artifact_outside_workspace",
        ) from exc

    if str(rel) == ".":
        raise BadRequestError(
            message="Workspace root cannot be registered as a job artifact.",
            code="invalid_artifact_path",
        )
    if candidate.exists() and candidate.is_dir():
        raise BadRequestError(
            message="Directory cannot be registered as a job artifact.",
            code="invalid_artifact_path",
        )
    return candidate


@dataclass
class JobContext:
    """Runtime execution context handed to background job callables."""

    job_id: UUID
    cancellation_token: CancellationToken
    _progress_cb: Callable[[float], None]
    allowed_workspace: Path | None = None
    _artifacts: list[Path] = field(default_factory=list)

    def set_progress(self, pct: float) -> None:
        clamped = max(0.0, min(100.0, float(pct)))
        self._progress_cb(clamped)

    def register_temp_artifact(self, path: Path) -> Path:
        """Validate and register a temporary file strictly within job workspace."""
        validated = _validate_artifact_in_workspace(path, self.allowed_workspace)
        self._artifacts.append(validated)
        return validated

    @property
    def artifacts(self) -> list[Path]:
        return list(self._artifacts)


JobCallable = Callable[[JobContext], Awaitable[str | None]]


@dataclass
class JobRecord:
    """In-memory state tracking a single asynchronous job."""

    job_id: UUID
    scope: JobScope
    session_id: UUID | None
    owner_subject: str
    owner_authenticated: bool
    kind: str
    status: JobStatus
    progress_pct: float
    created_at: datetime
    updated_at: datetime
    updated_mono: float
    timeout_seconds: float
    allowed_workspace: Path | None = None
    result_ref: str | None = None
    error: str | None = None
    cancellation_token: CancellationToken = field(default_factory=CancellationToken)
    task: asyncio.Task[None] | None = None
    finished_event: asyncio.Event = field(default_factory=asyncio.Event)
    temp_artifacts: list[Path] = field(default_factory=list)


def _cleanup_artifacts(paths: list[Path], workspace: Path | None) -> None:
    """Safely remove validated temporary files strictly inside workspace (F4-03)."""
    if workspace is None or not paths:
        return
    for raw_path in paths:
        try:
            safe_path = _validate_artifact_in_workspace(raw_path, workspace)
        except BadRequestError:
            logger.warning(
                "Skipped unsafe artifact cleanup target",
                extra={"error_code": "unsafe_artifact_skipped"},
            )
            continue
        try:
            if not safe_path.exists():
                continue
            if safe_path.is_symlink() or not safe_path.is_file():
                continue
            safe_path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "Failed to clean job artifact",
                extra={"error_type": type(exc).__name__},
            )


class JobManager:
    """Bounded async worker pool with explicit ownership, timeouts & cancellation."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._queue: asyncio.Queue[tuple[UUID, JobCallable]] = asyncio.Queue(
            maxsize=settings.worker_queue_max_size
        )
        self._jobs: dict[UUID, JobRecord] = {}
        self._lock = asyncio.Lock()
        self._workers: list[asyncio.Task[None]] = []
        self._reaper_task: asyncio.Task[None] | None = None
        self._operator_workspace = settings.temp_storage_root / "operator_work"
        self._accepting = False
        self._started = False

    @property
    def operator_workspace(self) -> Path:
        return self._operator_workspace

    async def start(self) -> None:
        """Start bounded background worker coroutines and retention reaper."""
        if self._started:
            return
        self._accepting = True
        self._started = True
        for idx in range(self._settings.worker_concurrency):
            worker = asyncio.create_task(
                self._worker_loop(idx), name=f"job-worker-{idx}"
            )
            self._workers.append(worker)
        self._reaper_task = asyncio.create_task(
            self._reaper_loop(), name="job-retention-reaper"
        )

    async def stop(self) -> None:
        """Gracefully stop accepting jobs, drain/cancel active jobs, and clean up."""
        self._accepting = False
        if self._reaper_task is not None:
            self._reaper_task.cancel()
            try:
                await self._reaper_task
            except asyncio.CancelledError:
                pass
            self._reaper_task = None

        while not self._queue.empty():
            try:
                job_id, _ = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            await self._mark_queued_cancelled(job_id)
            self._queue.task_done()

        async with self._lock:
            running_tasks = [
                rec.task
                for rec in self._jobs.values()
                if rec.status == JobStatus.RUNNING and rec.task is not None
            ]
            for rec in self._jobs.values():
                if rec.status == JobStatus.RUNNING:
                    rec.status = JobStatus.CANCELLING
                    rec.cancellation_token.cancel()
                    rec.updated_at = datetime.now(UTC)
                    rec.updated_mono = time.monotonic()

        if running_tasks:
            _, pending = await asyncio.wait(
                running_tasks,
                timeout=self._settings.worker_shutdown_grace_seconds,
            )
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

        for worker in self._workers:
            worker.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        self._started = False

    async def _reaper_loop(self) -> None:
        """Periodically expire terminal jobs even without new submissions (F4-13)."""
        while True:
            await asyncio.sleep(self._settings.job_reaper_interval_seconds)
            try:
                removed = await self.prune_expired_jobs()
                if removed:
                    logger.info(
                        "Pruned expired terminal jobs",
                        extra={"pruned_count": removed},
                    )
            except Exception as exc:
                logger.error(
                    "Job reaper iteration failed",
                    extra={"error_type": type(exc).__name__},
                )

    async def _mark_queued_cancelled(self, job_id: UUID) -> None:
        artifacts: list[Path] = []
        workspace: Path | None = None
        async with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None or rec.status in TERMINAL_JOB_STATUSES:
                return
            rec.status = JobStatus.CANCELLED
            rec.result_ref = None
            rec.error = "Job cancelled before execution started."
            rec.updated_at = datetime.now(UTC)
            rec.updated_mono = time.monotonic()
            artifacts = list(rec.temp_artifacts)
            workspace = rec.allowed_workspace
            rec.temp_artifacts.clear()
            rec.finished_event.set()
        _cleanup_artifacts(artifacts, workspace)

    async def submit_job(
        self,
        *,
        kind: str,
        work: JobCallable,
        scope: JobScope,
        session_id: UUID | None,
        owner_subject: str,
        owner_authenticated: bool,
        workspace: Path | None = None,
        timeout_seconds: float | None = None,
    ) -> JobRecord:
        """Enqueue a background job, returning HTTP 429 when queue is full.

        Contract (F4-04 / E1): Callers submitting session-scoped jobs from HTTP
        endpoints MUST invoke submit_job() while holding a SessionManager
        operation lease via SessionManager.use_session() so concurrent session
        deletion cannot race with job registration or workspace access.
        """
        if not self._accepting:
            raise ServiceUnavailableError(
                message="Job queue is not accepting new work.",
                code="job_queue_unavailable",
            )
        if scope == JobScope.SESSION:
            if session_id is None or session_id.version != 4:
                raise UnprocessableEntityError(
                    message="Session-scoped jobs require a valid UUIDv4 session_id.",
                    code="invalid_session_id",
                )
            resolved_ws = (
                workspace.resolve(strict=False)
                if workspace is not None
                else (
                    self._settings.temp_storage_root
                    / "sessions"
                    / str(session_id)
                    / "work"
                ).resolve(strict=False)
            )
        else:
            if session_id is not None:
                raise UnprocessableEntityError(
                    message="Operator-scoped jobs must not specify a session_id.",
                    code="invalid_job_scope",
                )
            resolved_ws = (
                workspace.resolve(strict=False)
                if workspace is not None
                else self._operator_workspace.resolve(strict=False)
            )

        await self.prune_expired_jobs()

        now_dt = datetime.now(UTC)
        now_mono = time.monotonic()
        job_id = uuid.uuid4()
        record = JobRecord(
            job_id=job_id,
            scope=scope,
            session_id=session_id,
            owner_subject=owner_subject,
            owner_authenticated=owner_authenticated,
            kind=kind,
            status=JobStatus.QUEUED,
            progress_pct=0.0,
            created_at=now_dt,
            updated_at=now_dt,
            updated_mono=now_mono,
            timeout_seconds=timeout_seconds
            or self._settings.worker_job_timeout_seconds,
            allowed_workspace=resolved_ws,
        )

        async with self._lock:
            if self._queue.full():
                raise RateLimitError(
                    message="Background job queue is at maximum capacity.",
                    code="job_queue_full",
                    headers={"Retry-After": "2"},
                )
            self._jobs[job_id] = record
            try:
                self._queue.put_nowait((job_id, work))
            except asyncio.QueueFull as exc:
                self._jobs.pop(job_id, None)
                raise RateLimitError(
                    message="Background job queue is at maximum capacity.",
                    code="job_queue_full",
                    headers={"Retry-After": "2"},
                ) from exc

        logger.info(
            "Enqueued background job",
            extra={
                "job_id": str(job_id),
                "scope": scope.value,
                "kind": kind,
            },
        )
        return record

    async def _worker_loop(self, worker_index: int) -> None:
        while True:
            try:
                job_id, work = await self._queue.get()
            except asyncio.CancelledError:
                break
            try:
                await self._execute_job(job_id, work)
            except Exception as exc:
                logger.error(
                    "Worker encountered unexpected error",
                    extra={"worker": worker_index, "error_type": type(exc).__name__},
                )
            finally:
                self._queue.task_done()

    async def _execute_job(self, job_id: UUID, work: JobCallable) -> None:
        async with self._lock:
            record = self._jobs.get(job_id)
            if record is None or record.status == JobStatus.CANCELLED:
                if record is not None:
                    record.finished_event.set()
                return
            if record.cancellation_token.is_cancelled:
                record.status = JobStatus.CANCELLED
                record.result_ref = None
                record.error = "Job cancelled before execution started."
                record.updated_at = datetime.now(UTC)
                record.updated_mono = time.monotonic()
                record.finished_event.set()
                return
            record.status = JobStatus.RUNNING
            record.updated_at = datetime.now(UTC)
            record.updated_mono = time.monotonic()
            token = record.cancellation_token
            timeout_s = record.timeout_seconds
            workspace = record.allowed_workspace

        def _update_progress(pct: float) -> None:
            record.progress_pct = pct
            record.updated_at = datetime.now(UTC)
            record.updated_mono = time.monotonic()

        context = JobContext(
            job_id=job_id,
            cancellation_token=token,
            _progress_cb=_update_progress,
            allowed_workspace=workspace,
        )

        async def _runner() -> str | None:
            return await work(context)

        task = asyncio.create_task(_runner(), name=f"job-{job_id}")
        async with self._lock:
            record.task = task

        try:
            result_ref = await asyncio.wait_for(task, timeout=timeout_s)
            artifacts_to_clean: list[Path] = []
            async with self._lock:
                record.task = None
                record.temp_artifacts.extend(context.artifacts)
                if record.cancellation_token.is_cancelled or (
                    record.status == JobStatus.CANCELLING
                ):
                    record.status = JobStatus.CANCELLED
                    record.result_ref = None
                    record.error = "Job cancelled."
                    artifacts_to_clean = list(record.temp_artifacts)
                    record.temp_artifacts.clear()
                else:
                    record.status = JobStatus.COMPLETED
                    record.progress_pct = 100.0
                    record.result_ref = result_ref
                    record.error = None
                record.updated_at = datetime.now(UTC)
                record.updated_mono = time.monotonic()
                record.finished_event.set()
            if artifacts_to_clean:
                _cleanup_artifacts(artifacts_to_clean, workspace)

        except TimeoutError:
            record.cancellation_token.cancel()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            artifacts_to_clean = []
            async with self._lock:
                record.task = None
                record.temp_artifacts.extend(context.artifacts)
                record.status = JobStatus.TIMED_OUT
                record.result_ref = None
                record.error = "Job exceeded its configured execution timeout."
                record.updated_at = datetime.now(UTC)
                record.updated_mono = time.monotonic()
                artifacts_to_clean = list(record.temp_artifacts)
                record.temp_artifacts.clear()
                record.finished_event.set()
            _cleanup_artifacts(artifacts_to_clean, workspace)

        except (asyncio.CancelledError, JobCancelledError):
            artifacts_to_clean = []
            async with self._lock:
                record.task = None
                record.temp_artifacts.extend(context.artifacts)
                record.status = JobStatus.CANCELLED
                record.result_ref = None
                record.error = "Job cancelled."
                record.updated_at = datetime.now(UTC)
                record.updated_mono = time.monotonic()
                artifacts_to_clean = list(record.temp_artifacts)
                record.temp_artifacts.clear()
                record.finished_event.set()
            _cleanup_artifacts(artifacts_to_clean, workspace)

        except Exception as exc:
            logger.warning(
                "Background job failed",
                extra={"job_id": str(job_id), "error_type": type(exc).__name__},
            )
            artifacts_to_clean = []
            async with self._lock:
                record.task = None
                record.temp_artifacts.extend(context.artifacts)
                record.status = JobStatus.FAILED
                record.result_ref = None
                record.error = "Job execution failed."
                record.updated_at = datetime.now(UTC)
                record.updated_mono = time.monotonic()
                artifacts_to_clean = list(record.temp_artifacts)
                record.temp_artifacts.clear()
                record.finished_event.set()
            _cleanup_artifacts(artifacts_to_clean, workspace)

    def _validate_access(
        self,
        record: JobRecord,
        *,
        expected_scope: JobScope,
        session_id: UUID | None,
        owner_subject: str,
        is_operator: bool,
    ) -> None:
        if expected_scope == JobScope.SESSION:
            if record.scope != JobScope.SESSION or record.session_id != session_id:
                raise NotFoundError(
                    message="Job not found in session.",
                    code="job_not_found",
                )
            if not is_operator and (
                record.owner_authenticated or self._settings.deployment_mode == "remote"
            ):
                if record.owner_subject != owner_subject:
                    raise ForbiddenError(
                        message="Caller does not own this job.",
                        code="job_ownership_violation",
                    )
        else:
            if not is_operator:
                raise ForbiddenError(
                    message="Operator authorization required.",
                    code="operator_role_required",
                )

    async def get_job(
        self,
        job_id: UUID,
        *,
        expected_scope: JobScope,
        session_id: UUID | None = None,
        owner_subject: str = "local",
        is_operator: bool = False,
    ) -> JobRecord:
        if job_id.version != 4:
            raise UnprocessableEntityError(
                message="Job identifier must be a valid UUIDv4.",
                code="invalid_job_id",
            )
        async with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise NotFoundError(
                    message="Job not found.",
                    code="job_not_found",
                )
            self._validate_access(
                record,
                expected_scope=expected_scope,
                session_id=session_id,
                owner_subject=owner_subject,
                is_operator=is_operator,
            )
            return record

    async def cancel_job(
        self,
        job_id: UUID,
        *,
        expected_scope: JobScope,
        session_id: UUID | None = None,
        owner_subject: str = "local",
        is_operator: bool = False,
    ) -> JobRecord:
        if job_id.version != 4:
            raise UnprocessableEntityError(
                message="Job identifier must be a valid UUIDv4.",
                code="invalid_job_id",
            )
        artifacts_to_clean: list[Path] = []
        workspace: Path | None = None
        async with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise NotFoundError(
                    message="Job not found.",
                    code="job_not_found",
                )
            self._validate_access(
                record,
                expected_scope=expected_scope,
                session_id=session_id,
                owner_subject=owner_subject,
                is_operator=is_operator,
            )
            if record.status in TERMINAL_JOB_STATUSES:
                raise ConflictError(
                    message=(
                        f"Job is already in terminal state '{record.status.value}'."
                    ),
                    code="job_already_terminal",
                )

            record.cancellation_token.cancel()
            record.updated_at = datetime.now(UTC)
            record.updated_mono = time.monotonic()

            if record.status == JobStatus.QUEUED:
                record.status = JobStatus.CANCELLED
                record.result_ref = None
                record.error = "Job cancelled before execution started."
                artifacts_to_clean = list(record.temp_artifacts)
                workspace = record.allowed_workspace
                record.temp_artifacts.clear()
                record.finished_event.set()
            elif record.status == JobStatus.RUNNING:
                record.status = JobStatus.CANCELLING
                record.result_ref = None

        if artifacts_to_clean:
            _cleanup_artifacts(artifacts_to_clean, workspace)
        return record

    async def cancel_session_jobs(self, session_id: UUID) -> int:
        """Cancel all non-terminal jobs belonging to a closing/expired session."""
        cancelled_count = 0
        cleanup_batches: list[tuple[list[Path], Path | None]] = []
        async with self._lock:
            for record in self._jobs.values():
                if (
                    record.session_id == session_id
                    and record.status not in TERMINAL_JOB_STATUSES
                ):
                    record.cancellation_token.cancel()
                    record.updated_at = datetime.now(UTC)
                    record.updated_mono = time.monotonic()
                    if record.status == JobStatus.QUEUED:
                        record.status = JobStatus.CANCELLED
                        record.result_ref = None
                        record.error = "Session deleted."
                        if record.temp_artifacts:
                            cleanup_batches.append(
                                (list(record.temp_artifacts), record.allowed_workspace)
                            )
                            record.temp_artifacts.clear()
                        record.finished_event.set()
                    elif record.status == JobStatus.RUNNING:
                        record.status = JobStatus.CANCELLING
                        record.result_ref = None
                    cancelled_count += 1
        for paths, ws in cleanup_batches:
            _cleanup_artifacts(paths, ws)
        return cancelled_count

    async def wait_for_session_jobs(
        self,
        session_id: UUID,
        *,
        timeout_seconds: float,
    ) -> bool:
        """Wait up to timeout_seconds for all non-terminal session jobs to finish."""
        async with self._lock:
            pending_events = [
                rec.finished_event
                for rec in self._jobs.values()
                if (
                    rec.session_id == session_id
                    and rec.status not in TERMINAL_JOB_STATUSES
                )
            ]
        if not pending_events:
            return True
        try:
            await asyncio.wait_for(
                asyncio.gather(*(ev.wait() for ev in pending_events)),
                timeout=timeout_seconds,
            )
            return True
        except TimeoutError:
            return False

    async def prune_expired_jobs(self) -> int:
        """Remove expired terminal jobs without touching active jobs (F4-13)."""
        cutoff = time.monotonic() - self._settings.job_retention_seconds
        async with self._lock:
            expired_ids = [
                jid
                for jid, rec in self._jobs.items()
                if rec.status in TERMINAL_JOB_STATUSES and rec.updated_mono <= cutoff
            ]
            for jid in expired_ids:
                self._jobs.pop(jid, None)
        return len(expired_ids)

    async def _prune_expired_jobs(self) -> None:
        await self.prune_expired_jobs()

    def pending_count(self) -> int:
        return self._queue.qsize()
