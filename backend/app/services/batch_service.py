"""Fault-isolated, cancellable, retryable batch scanning service (API-15–17).

Reuses the single existing ``JobManager`` worker pool, Stage 1 per-session
``state_lock`` & atomic ``state.json`` persistence, the shared
``process_single_image_pipeline`` helper, and ``CallableCompletionToken`` so
ownership claims never release before underlying native callables exit.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from app.api.scanning import (
    _ENHANCED_FILE,
    _ENHANCED_PREVIEW_FILE,
    _THUMBNAIL_FILE,
    _WARPED_FILE,
    _WARPED_PREVIEW_FILE,
    _WARPED_PREVIEW_LIVE_FILE,
    SingleImagePipelineResult,
    process_single_image_pipeline,
)
from app.api.sessions import CallableCompletionToken, _run_thread_holding_lease
from app.core.config import Settings
from app.core.errors import (
    AppError,
    ConflictError,
    GatewayTimeoutError,
    NotFoundError,
    RateLimitError,
    UnprocessableEntityError,
)
from app.core.logging import sanitize_string
from app.core.storage import (
    atomic_write_bytes,
    ensure_secure_directory,
    resolve_confined_path,
)
from app.detection import get_active_detector
from app.enhancement import EnhancementParams
from app.models.schemas import JobScope
from app.scanner.homography import HomographyError
from app.services.job_manager import JobContext, JobManager
from app.services.session_manager import (
    BatchItemRecord,
    BatchRecord,
    BatchStatus,
    PageRecord,
    SessionManager,
    SessionRecord,
)

logger = logging.getLogger("app.batches")

TERMINAL_BATCH_STATUSES: frozenset[str] = frozenset(
    {"completed", "completed_with_errors", "failed", "cancelled"}
)
_ITEM_DONE_STATUSES: frozenset[str] = frozenset(
    {"completed", "needs_review", "failed", "cancelled"}
)


def _active_detector_provisional(settings: Settings) -> bool:
    detector = get_active_detector(working_max_dim=settings.detection_working_max_dim)
    return bool(getattr(detector, "is_provisional", True))


def _cleanup_tmp_files(cache_dir: Path) -> None:
    if not cache_dir.is_dir():
        return
    for entry in cache_dir.glob(".tmp_*"):
        try:
            entry.unlink(missing_ok=True)
        except OSError:
            pass


def _compute_batch_progress(batch: BatchRecord) -> dict[str, Any]:
    total = len(batch.items)
    counts = {
        "queued": 0,
        "processing": 0,
        "completed": 0,
        "needs_review": 0,
        "failed": 0,
        "cancelled": 0,
    }
    for item in batch.items:
        counts[item.status] += 1
    done = (
        counts["completed"]
        + counts["needs_review"]
        + counts["failed"]
        + counts["cancelled"]
    )
    pct = round((done / total) * 100.0, 1) if total > 0 else 100.0
    return {
        "total_items": total,
        "queued_count": counts["queued"],
        "processing_count": counts["processing"],
        "completed_count": counts["completed"],
        "needs_review_count": counts["needs_review"],
        "failed_count": counts["failed"],
        "cancelled_count": counts["cancelled"],
        "percent": pct,
        "retry_eligible_count": counts["failed"] + counts["cancelled"],
    }


def _compute_terminal_status(batch: BatchRecord, *, cancelled: bool) -> BatchStatus:
    if cancelled or any(item.status == "cancelled" for item in batch.items):
        return "cancelled"
    succeeded = sum(
        1 for item in batch.items if item.status in {"completed", "needs_review"}
    )
    failed = sum(1 for item in batch.items if item.status == "failed")
    if failed == 0:
        return "completed"
    if succeeded == 0:
        return "failed"
    return "completed_with_errors"


def _build_batch_snapshot(
    batch: BatchRecord, *, is_provisional: bool
) -> dict[str, Any]:
    return {
        "batch_id": batch.batch_id,
        "job_id": batch.job_id,
        "status": batch.status,
        "is_provisional": is_provisional,
        "preset_name": batch.preset_name,
        "retried_from_batch_id": batch.retried_from_batch_id,
        "add_to_pages": batch.add_to_pages,
        "progress": _compute_batch_progress(batch),
        "items": [
            {
                "image_id": item.image_id,
                "order_index": item.order_index,
                "status": item.status,
                "auto_detected": item.auto_detected,
                "confidence": item.confidence,
                "is_clipped": item.is_clipped,
                "needs_manual_review": item.needs_manual_review,
                "is_provisional": item.is_provisional,
                "error_code": item.error_code,
                "error_message": item.error_message,
                "timings_ms": (
                    dict(item.timings_ms) if item.timings_ms is not None else None
                ),
                "started_at": item.started_at,
                "finished_at": item.finished_at,
            }
            for item in batch.items
        ],
        "created_at": batch.created_at,
        "updated_at": batch.updated_at,
    }


def _to_enhance_params(cfg: dict[str, Any] | None) -> EnhancementParams | None:
    if cfg is None:
        return None
    return EnhancementParams(
        mode=cfg["mode"],
        brightness=cfg["brightness"],
        contrast=cfg["contrast"],
        sharpen=cfg["sharpen"],
        clahe=cfg["clahe"],
        clahe_clip_limit=cfg["clahe_clip_limit"],
        shadow=cfg["shadow"],
        denoise=cfg["denoise"],
        adaptive_block_size=cfg.get("adaptive_block_size"),
        adaptive_c=cfg["adaptive_c"],
    )


def _safe_item_error(exc: BaseException) -> tuple[str, str]:
    if isinstance(exc, HomographyError):
        return exc.code, sanitize_string(str(exc), scrub_paths=True)
    if isinstance(exc, AppError):
        return exc.code, sanitize_string(exc.message, scrub_paths=True)
    if isinstance(exc, ValueError):
        return "decode_error", "Image could not be decoded for batch processing."
    if isinstance(exc, OSError):
        return "storage_error", "Failed to read or persist image artifacts."
    return "processing_error", "An unexpected error occurred while processing image."


def _append_succeeded_pages_candidate(
    session: SessionRecord,
    batch: BatchRecord,
    *,
    max_pages: int,
    now_dt: datetime,
) -> list[PageRecord] | None:
    if not batch.add_to_pages:
        return None
    existing_ids = {p.image_id for p in session.pages}
    to_add: list[UUID] = []
    for item in batch.items:
        if (
            item.status in {"completed", "needs_review"}
            and item.image_id not in existing_ids
            and item.image_id in session.images
        ):
            to_add.append(item.image_id)
            existing_ids.add(item.image_id)
    if not to_add:
        return None
    available = max(0, max_pages - len(session.pages))
    if available <= 0:
        return None
    trimmed = to_add[:available]
    new_pages = [
        PageRecord(
            page_id=uuid.uuid4(),
            image_id=iid,
            order_index=0,
            rotation_deg=0,
            created_at=now_dt,
            updated_at=now_dt,
        )
        for iid in trimmed
    ]
    merged = list(session.pages) + new_pages
    return [replace(p, order_index=idx) for idx, p in enumerate(merged)]


async def _persist_batch_safely(
    manager: SessionManager,
    session: SessionRecord,
    *,
    pages: list[PageRecord] | None = None,
    on_success: Any = None,
) -> None:
    """Persist state.json under held session.state_lock, swallowing I/O errors
    only if no commit hook was required (caller logs on failure)."""
    await manager._persist_state_snapshot_locked(
        session,
        pages=pages,
        on_success=on_success,
    )


async def list_batches_snapshot(
    session: SessionRecord, *, settings: Settings
) -> list[dict[str, Any]]:
    is_prov = _active_detector_provisional(settings)
    async with session.state_lock:
        ordered = sorted(
            session.batches.values(), key=lambda b: b.created_at, reverse=True
        )
        return [_build_batch_snapshot(b, is_provisional=is_prov) for b in ordered]


async def get_batch_snapshot(
    session: SessionRecord, batch_id: UUID, *, settings: Settings
) -> dict[str, Any]:
    if batch_id.version != 4:
        raise UnprocessableEntityError(
            message="Batch identifier must be a valid UUIDv4.",
            code="invalid_batch_id",
        )
    is_prov = _active_detector_provisional(settings)
    async with session.state_lock:
        batch = session.batches.get(batch_id)
        if batch is None:
            raise NotFoundError(
                message="Batch not found in session.",
                code="batch_not_found",
            )
        return _build_batch_snapshot(batch, is_provisional=is_prov)


async def _release_unstarted_claims(
    manager: SessionManager,
    session: SessionRecord,
    batch_id: UUID,
    *,
    cancelled: bool,
    finalize_if_idle: bool,
    max_pages: int,
) -> None:
    now_dt = datetime.now(UTC)
    async with session.state_lock:
        batch = session.batches.get(batch_id)
        if batch is None:
            return
        changed = False
        for item in batch.items:
            if item.status == "queued":
                item.status = "cancelled"
                item.error_code = "job_cancelled"
                item.error_message = "Batch cancelled before processing this item."
                item.finished_at = now_dt
                img = session.images.get(item.image_id)
                if img is not None and img.active_batch_id == batch_id:
                    img.active_batch_id = None
                changed = True
        still_running = any(it.status == "processing" for it in batch.items)
        new_pages: list[PageRecord] | None = None
        if (
            finalize_if_idle
            and not still_running
            and batch.status not in TERMINAL_BATCH_STATUSES
        ):
            batch.status = _compute_terminal_status(batch, cancelled=cancelled)
            batch.updated_at = now_dt
            changed = True
            if batch.status != "cancelled":
                new_pages = _append_succeeded_pages_candidate(
                    session, batch, max_pages=max_pages, now_dt=now_dt
                )
        elif changed:
            batch.updated_at = now_dt
        if changed:
            try:
                await _persist_batch_safely(
                    manager,
                    session,
                    pages=new_pages,
                    on_success=(
                        (lambda _=None: setattr(session, "pages", new_pages))
                        if new_pages is not None
                        else None
                    ),
                )
            except Exception as exc:
                logger.warning(
                    "Failed to persist batch state during cleanup",
                    extra={"error_type": type(exc).__name__},
                )


async def _execute_batch(
    job_ctx: JobContext,
    *,
    manager: SessionManager,
    session: SessionRecord,
    batch_id: UUID,
    settings: Settings,
    detached_tasks: set[asyncio.Task[None]],
    owner_subject: str,
    ready_event: asyncio.Event,
    abort_event: asyncio.Event,
) -> str | None:
    await ready_event.wait()
    if abort_event.is_set():
        return None

    is_prov = _active_detector_provisional(settings)
    session_id = session.session_id

    if job_ctx.cancellation_token.is_cancelled:
        await _release_unstarted_claims(
            manager,
            session,
            batch_id,
            cancelled=True,
            finalize_if_idle=True,
            max_pages=settings.max_pages_per_document,
        )
        return None

    now_dt = datetime.now(UTC)
    async with session.state_lock:
        batch = session.batches.get(batch_id)
        if batch is None or batch.status in TERMINAL_BATCH_STATUSES:
            return None
        batch.status = "processing"
        batch.updated_at = now_dt
        items_snapshot = list(batch.items)
        scan_cfg = dict(batch.scan_config)
        enhance_cfg = (
            dict(batch.enhance_config) if batch.enhance_config is not None else None
        )
        try:
            await _persist_batch_safely(manager, session)
        except Exception as exc:
            logger.warning(
                "Failed to persist batch processing transition",
                extra={"error_type": type(exc).__name__},
            )

    enhance_params = _to_enhance_params(enhance_cfg)
    total_items = len(items_snapshot)
    cancelled_mid_run = False

    try:
        for idx, item_ref in enumerate(items_snapshot):
            if job_ctx.cancellation_token.is_cancelled:
                cancelled_mid_run = True
                break

            try:
                await manager.acquire_operation(
                    session_id,
                    owner_subject=owner_subject,
                    is_operator=True,
                    touch=False,
                )
            except (ConflictError, NotFoundError):
                cancelled_mid_run = True
                break

            image_id = item_ref.image_id
            cache_dir = resolve_confined_path(session.work_dir, str(image_id))
            lease_transferred = False
            skip_item = False
            filename = ""
            manual_corners: list[list[float]] | None = None
            captured_rev = 0

            try:
                async with session.state_lock:
                    batch_cur = session.batches.get(batch_id)
                    img = session.images.get(image_id)
                    if batch_cur is None or img is None:
                        if batch_cur is not None:
                            item_obj = batch_cur.items[idx]
                            item_obj.status = "failed"
                            item_obj.error_code = "image_not_found"
                            item_obj.error_message = (
                                "Image no longer exists in session."
                            )
                            item_obj.finished_at = datetime.now(UTC)
                        if img is not None and img.active_batch_id == batch_id:
                            img.active_batch_id = None
                        skip_item = True
                    else:
                        item_obj = batch_cur.items[idx]
                        item_obj.status = "processing"
                        item_obj.started_at = datetime.now(UTC)
                        item_obj.is_provisional = is_prov
                        batch_cur.updated_at = datetime.now(UTC)
                        filename = img.filename
                        manual_corners = (
                            [list(pt) for pt in img.manual_corners]
                            if img.manual_corners is not None
                            else None
                        )
                        captured_rev = img.state_revision

                if skip_item:
                    continue

                src_path = resolve_confined_path(session.uploads_dir, filename)
                if not src_path.is_file():
                    raise NotFoundError(
                        message="Stored image file is missing.",
                        code="image_not_found",
                    )

                def _mark_transferred() -> None:
                    nonlocal lease_transferred
                    lease_transferred = True

                async def _on_item_callable_exit(
                    _token: CallableCompletionToken,
                    *,
                    item_idx: int = idx,
                    iid: UUID = image_id,
                    cdir: Path = cache_dir,
                ) -> None:
                    await asyncio.to_thread(_cleanup_tmp_files, cdir)
                    fin_dt = datetime.now(UTC)
                    async with session.state_lock:
                        b_rec = session.batches.get(batch_id)
                        img_rec = session.images.get(iid)
                        if img_rec is not None and img_rec.active_batch_id == batch_id:
                            img_rec.active_batch_id = None
                        if b_rec is not None:
                            it = b_rec.items[item_idx]
                            if it.status not in _ITEM_DONE_STATUSES:
                                if job_ctx.cancellation_token.is_cancelled:
                                    it.status = "cancelled"
                                    it.error_code = "job_cancelled"
                                    it.error_message = (
                                        "Batch item stopped after cancellation."
                                    )
                                else:
                                    it.status = "failed"
                                    it.error_code = "request_timeout"
                                    it.error_message = (
                                        "Batch item processing exceeded timeout."
                                    )
                                it.finished_at = fin_dt
                            still_active = any(
                                x.status in {"queued", "processing"}
                                for x in b_rec.items
                            )
                            new_pages: list[PageRecord] | None = None
                            if (
                                not still_active
                                and b_rec.status not in TERMINAL_BATCH_STATUSES
                            ):
                                b_rec.status = _compute_terminal_status(
                                    b_rec,
                                    cancelled=job_ctx.cancellation_token.is_cancelled,
                                )
                                if b_rec.status != "cancelled":
                                    new_pages = _append_succeeded_pages_candidate(
                                        session,
                                        b_rec,
                                        max_pages=settings.max_pages_per_document,
                                        now_dt=fin_dt,
                                    )
                            b_rec.updated_at = fin_dt
                            try:
                                await _persist_batch_safely(
                                    manager,
                                    session,
                                    pages=new_pages,
                                    on_success=(
                                        (
                                            lambda _=None: setattr(
                                                session, "pages", new_pages
                                            )
                                        )
                                        if new_pages is not None
                                        else None
                                    ),
                                )
                            except Exception as exc:
                                logger.warning(
                                    "Failed to persist state after detached exit",
                                    extra={"error_type": type(exc).__name__},
                                )

                pipe_res: SingleImagePipelineResult = await _run_thread_holding_lease(
                    lambda sp=src_path, mc=manual_corners: (
                        process_single_image_pipeline(
                            sp,
                            settings=settings,
                            manual_corners=mc,
                            trim_margin_px=int(scan_cfg["trim_margin_px"]),
                            rotation_deg=float(scan_cfg["rotation_deg"]),
                            auto_align=bool(scan_cfg["auto_align"]),
                            aspect_mode=scan_cfg["aspect_mode"],
                            preview_only=False,
                            enhance_params=enhance_params,
                            include_thumbnail=True,
                        )
                    ),
                    manager=manager,
                    session_id=session_id,
                    detached_tasks=detached_tasks,
                    on_lease_transferred=_mark_transferred,
                    on_callable_exit=_on_item_callable_exit,
                    timeout_seconds=settings.request_timeout_seconds,
                    timeout_message=(
                        "Batch item processing exceeded the per-item timeout."
                    ),
                )

                assert pipe_res.warped_png is not None
                scan_id = uuid.uuid4()
                warped_png = pipe_res.warped_png
                preview_jpg = pipe_res.preview_jpg
                enhanced_png = pipe_res.enhanced_png
                enhanced_preview_jpg = pipe_res.enhanced_preview_jpg
                thumbnail_jpg = pipe_res.thumbnail_jpg

                def _commit_artifacts(
                    cdir: Path = cache_dir,
                    w_png: bytes = warped_png,
                    p_jpg: bytes = preview_jpg,
                    e_png: bytes | None = enhanced_png,
                    ep_jpg: bytes | None = enhanced_preview_jpg,
                    t_jpg: bytes | None = thumbnail_jpg,
                ) -> None:
                    ensure_secure_directory(
                        cdir, enforce_windows_acl=settings.enforce_windows_acl
                    )
                    for stale_name in (
                        _WARPED_PREVIEW_LIVE_FILE,
                        _ENHANCED_FILE,
                        _ENHANCED_PREVIEW_FILE,
                        _THUMBNAIL_FILE,
                    ):
                        resolve_confined_path(cdir, stale_name).unlink(missing_ok=True)
                    atomic_write_bytes(
                        resolve_confined_path(cdir, _WARPED_FILE),
                        w_png,
                        enforce_windows_acl=settings.enforce_windows_acl,
                    )
                    atomic_write_bytes(
                        resolve_confined_path(cdir, _WARPED_PREVIEW_FILE),
                        p_jpg,
                        enforce_windows_acl=settings.enforce_windows_acl,
                    )
                    if e_png is not None and ep_jpg is not None:
                        atomic_write_bytes(
                            resolve_confined_path(cdir, _ENHANCED_FILE),
                            e_png,
                            enforce_windows_acl=settings.enforce_windows_acl,
                        )
                        atomic_write_bytes(
                            resolve_confined_path(cdir, _ENHANCED_PREVIEW_FILE),
                            ep_jpg,
                            enforce_windows_acl=settings.enforce_windows_acl,
                        )
                    if t_jpg is not None:
                        atomic_write_bytes(
                            resolve_confined_path(cdir, _THUMBNAIL_FILE),
                            t_jpg,
                            enforce_windows_acl=settings.enforce_windows_acl,
                        )

                await manager.invalidate_and_update_image_state(
                    session,
                    image_id,
                    artifact_fn=_commit_artifacts,
                    expected_state_revision=captured_rev,
                    bump_state_revision=True,
                    scan_id=scan_id,
                    warped_width=pipe_res.width,
                    warped_height=pipe_res.height,
                    auto_detected=pipe_res.auto_detected,
                    auto_detected_corners=pipe_res.auto_detected_corners,
                    detection_confidence=pipe_res.detection_confidence,
                    is_clipped=pipe_res.is_clipped,
                    needs_manual_review=pipe_res.needs_manual_review,
                    last_scan_params=scan_cfg,
                    last_enhance_params=enhance_cfg,
                    has_warped=True,
                    has_enhanced=(enhanced_png is not None),
                    has_thumbnail=(thumbnail_jpg is not None),
                )

                needs_review = (
                    (not pipe_res.auto_detected)
                    or pipe_res.is_clipped
                    or pipe_res.needs_manual_review
                )
                fin_dt = datetime.now(UTC)
                async with session.state_lock:
                    img_rec = session.images.get(image_id)
                    if img_rec is not None and img_rec.active_batch_id == batch_id:
                        img_rec.active_batch_id = None
                    b_rec = session.batches.get(batch_id)
                    if b_rec is not None:
                        it = b_rec.items[idx]
                        it.status = "needs_review" if needs_review else "completed"
                        it.auto_detected = pipe_res.auto_detected
                        it.confidence = pipe_res.detection_confidence
                        it.is_clipped = pipe_res.is_clipped
                        it.needs_manual_review = pipe_res.needs_manual_review
                        it.is_provisional = pipe_res.is_provisional
                        it.error_code = None
                        it.error_message = None
                        it.timings_ms = dict(pipe_res.timings_ms)
                        it.finished_at = fin_dt
                        b_rec.updated_at = fin_dt
                        try:
                            await _persist_batch_safely(manager, session)
                        except Exception as exc:
                            logger.warning(
                                "Failed to persist item completion",
                                extra={"error_type": type(exc).__name__},
                            )

                del (
                    thumbnail_jpg,
                    enhanced_preview_jpg,
                    enhanced_png,
                    preview_jpg,
                    warped_png,
                    pipe_res,
                )

            except GatewayTimeoutError:
                # Lease and active_batch_id are owned by the detached holder
                # until token.exited.is_set() confirms native callable exit.
                pass

            except asyncio.CancelledError:
                cancelled_mid_run = True
                if not lease_transferred:
                    await asyncio.to_thread(_cleanup_tmp_files, cache_dir)
                    async with session.state_lock:
                        img_rec = session.images.get(image_id)
                        if img_rec is not None and img_rec.active_batch_id == batch_id:
                            img_rec.active_batch_id = None
                        b_rec = session.batches.get(batch_id)
                        if b_rec is not None:
                            it = b_rec.items[idx]
                            if it.status not in _ITEM_DONE_STATUSES:
                                it.status = "cancelled"
                                it.error_code = "job_cancelled"
                                it.error_message = "Batch cancelled."
                                it.finished_at = datetime.now(UTC)
                raise

            except Exception as exc:
                err_code, err_msg = _safe_item_error(exc)
                await asyncio.to_thread(_cleanup_tmp_files, cache_dir)
                fin_dt = datetime.now(UTC)
                async with session.state_lock:
                    img_rec = session.images.get(image_id)
                    if img_rec is not None and img_rec.active_batch_id == batch_id:
                        img_rec.active_batch_id = None
                    b_rec = session.batches.get(batch_id)
                    if b_rec is not None:
                        it = b_rec.items[idx]
                        it.status = "failed"
                        it.is_provisional = is_prov
                        it.error_code = err_code
                        it.error_message = err_msg
                        it.finished_at = fin_dt
                        b_rec.updated_at = fin_dt
                        try:
                            await _persist_batch_safely(manager, session)
                        except Exception as persist_exc:
                            logger.warning(
                                "Failed to persist item failure",
                                extra={"error_type": type(persist_exc).__name__},
                            )

            finally:
                if not lease_transferred:
                    await manager.release_operation(session_id)

            done_pct = round(((idx + 1) / total_items) * 100.0, 1)
            job_ctx.set_progress(done_pct)

    except asyncio.CancelledError:
        cancelled_mid_run = True
        raise
    finally:
        await _release_unstarted_claims(
            manager,
            session,
            batch_id,
            cancelled=(cancelled_mid_run or job_ctx.cancellation_token.is_cancelled),
            finalize_if_idle=True,
            max_pages=settings.max_pages_per_document,
        )

    return None if cancelled_mid_run else str(batch_id)


async def create_batch(
    *,
    manager: SessionManager,
    job_manager: JobManager,
    session: SessionRecord,
    settings: Settings,
    detached_tasks: set[asyncio.Task[None]],
    image_ids: list[UUID],
    scan_config: dict[str, Any],
    enhance_config: dict[str, Any] | None,
    add_to_pages: bool,
    preset_name: str | None,
    owner_subject: str,
    owner_authenticated: bool,
    retried_from_batch_id: UUID | None = None,
) -> BatchRecord:
    """Atomically claim images, enqueue batch job, and persist BatchRecord.

    Caller MUST hold a ``SessionManager.use_session()`` lease (per
    ``JobManager.submit_job()`` contract).
    """
    if len(image_ids) > settings.max_batch_items:
        raise UnprocessableEntityError(
            message=f"Batch exceeds maximum of {settings.max_batch_items} items.",
            code="batch_limit_exceeded",
        )
    if len(set(image_ids)) != len(image_ids):
        raise UnprocessableEntityError(
            message="Duplicate image_id values in batch submission.",
            code="duplicate_batch_image",
        )

    batch_id = uuid.uuid4()
    now_dt = datetime.now(UTC)
    is_prov = _active_detector_provisional(settings)

    async with session.state_lock:
        for iid in image_ids:
            if iid not in session.images:
                raise NotFoundError(
                    message="Image not found in session.",
                    code="image_not_found",
                )
        active_batches = sum(
            1
            for b in session.batches.values()
            if b.status not in TERMINAL_BATCH_STATUSES
        )
        if active_batches >= settings.max_active_batches_per_session:
            raise RateLimitError(
                message=(
                    f"Session already has {settings.max_active_batches_per_session} "
                    "active batches."
                ),
                code="batch_capacity_exceeded",
                headers={"Retry-After": "5"},
            )
        batch_locked: list[str] = []
        export_locked: list[str] = []
        for iid in image_ids:
            img = session.images[iid]
            if img.active_batch_id is not None:
                batch_locked.append(str(iid))
            elif img.active_export_refs > 0:
                export_locked.append(str(iid))
        if batch_locked or export_locked:
            code = "image_processing" if batch_locked else "export_in_progress"
            raise AppError(
                status_code=409,
                code=code,
                message="One or more images are locked by an active operation.",
                details={
                    "locked_image_ids": batch_locked + export_locked,
                },
            )
        for iid in image_ids:
            session.images[iid].active_batch_id = batch_id

    ready_event = asyncio.Event()
    abort_event = asyncio.Event()

    async def _job_work(ctx: JobContext) -> str | None:
        return await _execute_batch(
            ctx,
            manager=manager,
            session=session,
            batch_id=batch_id,
            settings=settings,
            detached_tasks=detached_tasks,
            owner_subject=owner_subject,
            ready_event=ready_event,
            abort_event=abort_event,
        )

    try:
        job = await job_manager.submit_job(
            kind="batch_scan",
            work=_job_work,
            scope=JobScope.SESSION,
            session_id=session.session_id,
            owner_subject=owner_subject,
            owner_authenticated=owner_authenticated,
            workspace=session.work_dir,
            timeout_seconds=settings.batch_job_timeout_seconds,
        )
    except BaseException:
        async with session.state_lock:
            for iid in image_ids:
                img = session.images.get(iid)
                if img is not None and img.active_batch_id == batch_id:
                    img.active_batch_id = None
        raise

    batch = BatchRecord(
        batch_id=batch_id,
        session_id=session.session_id,
        job_id=job.job_id,
        status="queued",
        scan_config=dict(scan_config),
        enhance_config=dict(enhance_config) if enhance_config is not None else None,
        add_to_pages=add_to_pages,
        preset_name=preset_name,
        items=[
            BatchItemRecord(
                image_id=iid,
                order_index=idx,
                status="queued",
                is_provisional=is_prov,
            )
            for idx, iid in enumerate(image_ids)
        ],
        retried_from_batch_id=retried_from_batch_id,
        created_at=now_dt,
        updated_at=now_dt,
    )

    try:
        async with session.state_lock:
            candidate_batches = dict(session.batches)
            candidate_batches[batch_id] = batch

            def _commit_batch(_: None = None) -> None:
                session.batches[batch_id] = batch
                session.touch()

            await manager._persist_state_snapshot_locked(
                session,
                batches=candidate_batches,
                updated_at=now_dt,
                on_success=_commit_batch,
            )
    except BaseException:
        abort_event.set()
        ready_event.set()
        try:
            await job_manager.cancel_job(
                job.job_id,
                expected_scope=JobScope.SESSION,
                session_id=session.session_id,
                owner_subject=owner_subject,
                is_operator=True,
            )
        except Exception:
            pass
        async with session.state_lock:
            for iid in image_ids:
                img = session.images.get(iid)
                if img is not None and img.active_batch_id == batch_id:
                    img.active_batch_id = None
        raise

    ready_event.set()
    return batch


async def cancel_batch(
    *,
    manager: SessionManager,
    job_manager: JobManager,
    session: SessionRecord,
    batch_id: UUID,
    owner_subject: str,
    is_operator: bool,
) -> tuple[UUID, str]:
    if batch_id.version != 4:
        raise UnprocessableEntityError(
            message="Batch identifier must be a valid UUIDv4.",
            code="invalid_batch_id",
        )
    async with session.state_lock:
        batch = session.batches.get(batch_id)
        if batch is None:
            raise NotFoundError(
                message="Batch not found in session.",
                code="batch_not_found",
            )
        if batch.status in TERMINAL_BATCH_STATUSES:
            raise ConflictError(
                message=f"Batch is already in terminal state '{batch.status}'.",
                code="batch_already_terminal",
            )
        job_id = batch.job_id

    try:
        job_rec = await job_manager.cancel_job(
            job_id,
            expected_scope=JobScope.SESSION,
            session_id=session.session_id,
            owner_subject=owner_subject,
            is_operator=is_operator,
        )
    except ConflictError as exc:
        if exc.code == "job_already_terminal":
            raise ConflictError(
                message="Batch is already in a terminal state.",
                code="batch_already_terminal",
            ) from exc
        raise

    now_dt = datetime.now(UTC)
    async with session.state_lock:
        batch = session.batches.get(batch_id)
        if batch is None:
            raise NotFoundError(
                message="Batch not found in session.",
                code="batch_not_found",
            )
        if batch.status in TERMINAL_BATCH_STATUSES:
            return batch_id, batch.status
        if job_rec.status.value == "cancelled" and batch.status == "queued":
            batch.status = "cancelled"
            for item in batch.items:
                if item.status == "queued":
                    item.status = "cancelled"
                    item.error_code = "job_cancelled"
                    item.error_message = "Batch cancelled before execution started."
                    item.finished_at = now_dt
                    img = session.images.get(item.image_id)
                    if img is not None and img.active_batch_id == batch_id:
                        img.active_batch_id = None
            batch.updated_at = now_dt
            await _persist_batch_safely(manager, session)
            return batch_id, "cancelled"

        # Active/running batch: keep active_batch_id on in-flight item until
        # CallableCompletionToken.exited confirms native exit (§5.7).
        batch.status = "cancelling"
        batch.updated_at = now_dt
        await _persist_batch_safely(manager, session)
        return batch_id, "cancelling"


async def retry_batch(
    *,
    manager: SessionManager,
    job_manager: JobManager,
    session: SessionRecord,
    settings: Settings,
    detached_tasks: set[asyncio.Task[None]],
    batch_id: UUID,
    requested_image_ids: list[UUID] | None,
    owner_subject: str,
    owner_authenticated: bool,
) -> BatchRecord:
    if batch_id.version != 4:
        raise UnprocessableEntityError(
            message="Batch identifier must be a valid UUIDv4.",
            code="invalid_batch_id",
        )
    async with session.state_lock:
        source = session.batches.get(batch_id)
        if source is None:
            raise NotFoundError(
                message="Batch not found in session.",
                code="batch_not_found",
            )
        if source.status not in TERMINAL_BATCH_STATUSES:
            raise ConflictError(
                message="Source batch must be terminal before retrying.",
                code="batch_not_terminal",
            )
        by_id = {item.image_id: item for item in source.items}
        eligible = [
            item.image_id
            for item in source.items
            if item.status in {"failed", "cancelled"}
        ]
        scan_cfg = dict(source.scan_config)
        enhance_cfg = (
            dict(source.enhance_config) if source.enhance_config is not None else None
        )
        add_to_pages = source.add_to_pages
        preset_name = source.preset_name

    if requested_image_ids is None:
        if not eligible:
            raise UnprocessableEntityError(
                message="No failed or cancelled items are eligible for retry.",
                code="no_retryable_items",
            )
        retry_ids = eligible
    else:
        if not requested_image_ids:
            raise UnprocessableEntityError(
                message="No failed or cancelled items are eligible for retry.",
                code="no_retryable_items",
            )
        if len(set(requested_image_ids)) != len(requested_image_ids):
            raise UnprocessableEntityError(
                message="Duplicate image_id values in retry request.",
                code="duplicate_batch_image",
            )
        invalid = [
            str(iid)
            for iid in requested_image_ids
            if iid not in by_id or by_id[iid].status not in {"failed", "cancelled"}
        ]
        if invalid:
            raise UnprocessableEntityError(
                message=(
                    "Only failed or cancelled items from the source batch may be "
                    "retried."
                ),
                code="invalid_retry_items",
                details={"invalid_image_ids": invalid},
            )
        retry_ids = list(requested_image_ids)

    return await create_batch(
        manager=manager,
        job_manager=job_manager,
        session=session,
        settings=settings,
        detached_tasks=detached_tasks,
        image_ids=retry_ids,
        scan_config=scan_cfg,
        enhance_config=enhance_cfg,
        add_to_pages=add_to_pages,
        preset_name=preset_name,
        owner_subject=owner_subject,
        owner_authenticated=owner_authenticated,
        retried_from_batch_id=batch_id,
    )
