"""Document detection, scanning, enhancement, corners, and export endpoints.

Covers SRS v1.3 API-07, API-08, API-09, API-10, API-19, and API-20.
Reuses Phase 4 session operation leases, atomic storage, path confinement,
and _LeaseReleasingFileResponse.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import cv2
import numpy as np
from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import FileResponse

from app.api.sessions import (
    CallableCompletionToken,
    _LeaseReleasingFileResponse,
    _run_thread_holding_lease,
)
from app.core.config import Settings
from app.core.errors import (
    AppError,
    ConflictError,
    GatewayTimeoutError,
    NotFoundError,
    PayloadTooLargeError,
    UnprocessableEntityError,
)
from app.core.security import AuthPrincipal, get_current_principal
from app.core.storage import (
    atomic_write_bytes,
    ensure_secure_directory,
    resolve_confined_path,
)
from app.detection import ProvisionalClassicalV1Detector, get_active_detector
from app.detection.geometry import validate_quad_points
from app.enhancement import EnhancementParams, enhance_document
from app.export import (
    ExportCancelledError,
    ExportPageInput,
    ExportTooLargeError,
    export_document,
    resolve_quality_tier,
    sanitize_export_filename,
    sanitize_export_stem,
    validate_naming_pattern,
    write_bulk_zip,
    write_multipage_pdf,
)
from app.models.schemas import (
    CandidateQuadSchema,
    CornersUpdateRequest,
    CornersUpdateResponse,
    DetectRequest,
    DetectResponse,
    EnhanceRequest,
    EnhanceResponse,
    ExportRequest,
    ExportResponse,
    ExportSkippedItemSchema,
    ScanRequest,
    ScanResponse,
)
from app.scanner import (
    AspectMode,
    HomographyError,
    encode_lossless_png,
    encode_preview_jpeg,
    scan_from_original,
)
from app.services.session_manager import SessionManager, StoredExportRecord

logger = logging.getLogger("app.scanning")
router = APIRouter(prefix="/sessions", tags=["Scanning"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]

_WARPED_FILE = "warped.png"
_WARPED_PREVIEW_FILE = "warped_preview.jpg"
_WARPED_PREVIEW_LIVE_FILE = "warped_preview_live.jpg"
_ENHANCED_FILE = "enhanced.png"
_ENHANCED_PREVIEW_FILE = "enhanced_preview.jpg"
_THUMBNAIL_FILE = "thumbnail.jpg"


def _load_bgr_image(path: Path) -> np.ndarray:
    """Decode an image from disk safely into a NumPy array (supports Unicode paths)."""
    raw = path.read_bytes()
    buf = np.frombuffer(raw, dtype=np.uint8)
    decoded = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
    if decoded is None or decoded.size == 0:
        raise ValueError("Stored image could not be decoded.")
    return decoded


def _image_cache_dir(work_dir: Path, image_id: UUID) -> Path:
    return resolve_confined_path(work_dir, str(image_id))


@dataclass(frozen=True)
class SingleImagePipelineResult:
    """In-memory output of the shared detect -> warp -> [enhance] pipeline."""

    width: int
    height: int
    ordered_corners: list[list[float]]
    auto_detected: bool
    auto_detected_corners: list[list[float]] | None
    detection_confidence: float | None
    is_clipped: bool
    needs_manual_review: bool
    is_provisional: bool
    applied_rotation_deg: float
    deskew_angle_deg: float
    preview_jpg: bytes
    warped_png: bytes | None
    enhanced_png: bytes | None
    enhanced_preview_jpg: bytes | None
    thumbnail_jpg: bytes | None
    timings_ms: dict[str, float]


def process_single_image_pipeline(
    src_path: Path,
    *,
    settings: Settings,
    explicit_corners: list[list[float]] | None = None,
    manual_corners: list[list[float]] | None = None,
    trim_margin_px: int = 0,
    rotation_deg: float = 0.0,
    auto_align: bool = False,
    aspect_mode: AspectMode = "auto",
    preview_only: bool = False,
    enhance_params: EnhancementParams | None = None,
    include_thumbnail: bool = False,
) -> SingleImagePipelineResult:
    """Run reusable detect -> full-res warp -> [enhance] -> encode pipeline.

    Reuses the existing frozen detection and enhancement implementations without
    modifying them. Releases intermediate NumPy buffers promptly before returning.
    """
    t0 = time.perf_counter()
    original = _load_bgr_image(src_path)
    t_load = time.perf_counter()

    detect_ms = 0.0
    auto_detected_corners: list[list[float]] | None = None
    detection_confidence: float | None = None
    is_clipped = False
    needs_manual_review = False
    is_provisional = True

    if explicit_corners is not None:
        corners = explicit_corners
        assume_ordered = True
        auto_detected = False
    elif manual_corners is not None:
        corners = manual_corners
        assume_ordered = True
        auto_detected = False
    else:
        detector = get_active_detector(
            working_max_dim=settings.detection_working_max_dim
        )
        det = detector.detect(original)
        corners = det.to_corner_list()
        assume_ordered = False
        auto_detected = det.auto_detected
        auto_detected_corners = [[round(p[0], 2), round(p[1], 2)] for p in corners]
        detection_confidence = float(det.confidence)
        is_clipped = bool(det.is_clipped)
        needs_manual_review = bool(det.needs_manual_review)
        is_provisional = bool(det.is_provisional)
        detect_ms = (time.perf_counter() - t_load) * 1000.0

    t_warp_start = time.perf_counter()
    warp = scan_from_original(
        original,
        corners,
        assume_ordered=assume_ordered,
        aspect_mode=aspect_mode,
        rotation_deg=rotation_deg,
        auto_align=auto_align,
        preview_only=preview_only,
        preview_max_dim=settings.preview_max_dim,
        trim_margin_px=trim_margin_px,
        max_pixels=settings.max_warp_pixels,
        max_dimension=settings.max_warp_dimension,
    )
    del original
    t_warp_end = time.perf_counter()

    warped_img = warp.image
    preview_jpg = encode_preview_jpeg(
        warped_img,
        max_dim=settings.preview_max_dim,
        quality=settings.preview_jpeg_quality,
    )
    warped_png: bytes | None = None
    if not preview_only:
        warped_png = encode_lossless_png(warped_img)

    enhanced_png: bytes | None = None
    enhanced_preview_jpg: bytes | None = None
    enhance_ms: float | None = None
    thumb_source = warped_img
    enhanced_img: np.ndarray | None = None
    if enhance_params is not None and not preview_only:
        t_enh_start = time.perf_counter()
        enhanced_img = enhance_document(warped_img, enhance_params)
        enhance_ms = (time.perf_counter() - t_enh_start) * 1000.0
        enhanced_png = encode_lossless_png(enhanced_img)
        enhanced_preview_jpg = encode_preview_jpeg(
            enhanced_img,
            max_dim=settings.preview_max_dim,
            quality=settings.preview_jpeg_quality,
        )
        thumb_source = enhanced_img

    thumbnail_jpg: bytes | None = None
    if include_thumbnail:
        thumbnail_jpg = encode_preview_jpeg(
            thumb_source,
            max_dim=settings.thumbnail_max_dim,
            quality=settings.thumbnail_jpeg_quality,
        )

    ordered_list = [[round(x, 2), round(y, 2)] for x, y in warp.ordered_corners]
    out_w = warp.width
    out_h = warp.height
    applied_rot = warp.applied_rotation_deg
    deskew_deg = warp.deskew_angle_deg
    del enhanced_img, thumb_source, warped_img, warp

    t_end = time.perf_counter()
    timings_ms: dict[str, float] = {
        "load_ms": round((t_load - t0) * 1000.0, 2),
        "detect_ms": round(detect_ms, 2),
        "warp_ms": round((t_warp_end - t_warp_start) * 1000.0, 2),
        "encode_ms": round((t_end - t_warp_end) * 1000.0, 2),
        "total_ms": round((t_end - t0) * 1000.0, 2),
    }
    if enhance_ms is not None:
        timings_ms["enhance_ms"] = round(enhance_ms, 2)

    return SingleImagePipelineResult(
        width=out_w,
        height=out_h,
        ordered_corners=ordered_list,
        auto_detected=auto_detected,
        auto_detected_corners=auto_detected_corners,
        detection_confidence=detection_confidence,
        is_clipped=is_clipped,
        needs_manual_review=needs_manual_review,
        is_provisional=is_provisional,
        applied_rotation_deg=applied_rot,
        deskew_angle_deg=deskew_deg,
        preview_jpg=preview_jpg,
        warped_png=warped_png,
        enhanced_png=enhanced_png,
        enhanced_preview_jpg=enhanced_preview_jpg,
        thumbnail_jpg=thumbnail_jpg,
        timings_ms=timings_ms,
    )


@router.post(
    "/{session_id}/images/{image_id}/detect",
    response_model=DetectResponse,
)
async def detect_document(
    session_id: UUID,
    image_id: UUID,
    request: Request,
    principal: PrincipalDep,
    body: DetectRequest | None = None,
) -> DetectResponse:
    """Run provisional classical V1 boundary detection (SRS v1.3 API-07, F10–F22)."""
    req_body = body or DetectRequest()
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    lease_transferred = False
    try:
        image = await manager.get_image_record_locked(session, image_id)
        src_path = resolve_confined_path(session.uploads_dir, image.filename)
        if not src_path.is_file():
            raise NotFoundError(
                message="Stored image file is missing.",
                code="image_not_found",
            )

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        def _run_detect() -> DetectResponse:
            t0 = time.perf_counter()
            bgr = _load_bgr_image(src_path)
            t_load = time.perf_counter()
            detector = get_active_detector(
                working_max_dim=settings.detection_working_max_dim
            )
            if isinstance(detector, ProvisionalClassicalV1Detector):
                result = detector.detect(bgr, max_candidates=req_body.max_candidates)
            else:
                result = detector.detect(bgr)
            t_done = time.perf_counter()
            logger.debug(
                "Detection complete",
                extra={
                    "load_ms": round((t_load - t0) * 1000.0, 2),
                    "detect_ms": round((t_done - t_load) * 1000.0, 2),
                },
            )
            candidates = [
                CandidateQuadSchema(
                    corners=cand.to_corner_list(),
                    confidence=cand.confidence,
                    is_clipped=cand.is_clipped,
                )
                for cand in result.candidates[: req_body.max_candidates]
            ]
            stage_path = (
                list(result.stage_path)
                if req_body.diagnostic and result.stage_path
                else None
            )
            timings_ms = (
                dict(result.timings_ms)
                if req_body.diagnostic and result.timings_ms is not None
                else None
            )
            return DetectResponse(
                corners=result.to_corner_list(),
                confidence=result.confidence,
                auto_detected=result.auto_detected,
                is_clipped=result.is_clipped,
                needs_manual_review=result.needs_manual_review,
                pipeline_id=result.pipeline_id,
                pipeline_version=result.pipeline_version,
                is_provisional=result.is_provisional,
                failure_reason=result.failure_reason,
                candidates=candidates,
                stage_path=stage_path,
                timings_ms=timings_ms,
            )

        return await _run_thread_holding_lease(
            _run_detect,
            manager=manager,
            session_id=session_id,
            detached_tasks=request.app.state.detached_thread_tasks,
            on_lease_transferred=_mark_transferred,
            timeout_seconds=settings.request_timeout_seconds,
            timeout_message="Document detection exceeded the request timeout.",
        )
    finally:
        if not lease_transferred:
            await manager.release_operation(session_id)


@router.put(
    "/{session_id}/images/{image_id}/corners",
    response_model=CornersUpdateResponse,
)
async def update_corners(
    session_id: UUID,
    image_id: UUID,
    body: CornersUpdateRequest,
    request: Request,
    principal: PrincipalDep,
) -> CornersUpdateResponse:
    """Validate and persist manual document corners (API-10, F45–F47, F54, F102)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    try:
        image = await manager.assert_image_unlocked(session, image_id)
        pts: list[tuple[float, float]] = [
            (float(p[0]), float(p[1])) for p in body.corners
        ]
        for x, y in pts:
            if (
                x < 0.0
                or y < 0.0
                or x > float(image.width - 1)
                or y > float(image.height - 1)
            ):
                raise UnprocessableEntityError(
                    message=(
                        f"Corner ({x:.2f}, {y:.2f}) lies outside image bounds "
                        f"[0..{image.width - 1}, 0..{image.height - 1}]."
                    ),
                    code="invalid_quad",
                )

        ok, reason = validate_quad_points(pts, min_area=100.0)
        if not ok:
            raise UnprocessableEntityError(
                message=f"Invalid quadrilateral: {reason}.",
                code="invalid_quad",
            )

        rounded_corners = [[round(x, 2), round(y, 2)] for x, y in pts]

        # A changed quadrilateral makes every previously committed scan, live
        # preview, and downstream enhancement stale. Invalidate artifacts, bump
        # preview_seq floor, and persist corners atomically under _lock (R-S3-01B).
        cache_dir = _image_cache_dir(session.work_dir, image_id)

        def _cleanup_on_corners_change() -> None:
            if cache_dir.is_dir():
                for stale_name in (
                    _WARPED_FILE,
                    _WARPED_PREVIEW_FILE,
                    _WARPED_PREVIEW_LIVE_FILE,
                    _ENHANCED_FILE,
                    _ENHANCED_PREVIEW_FILE,
                    _THUMBNAIL_FILE,
                ):
                    resolve_confined_path(cache_dir, stale_name).unlink(missing_ok=True)

        await manager.invalidate_and_update_image_state(
            session,
            image_id,
            artifact_fn=_cleanup_on_corners_change,
            bump_state_revision=True,
            require_unlocked=True,
            manual_corners=rounded_corners,
            clear_scan_state=True,
        )

        return CornersUpdateResponse(
            corners=rounded_corners,
            is_valid=True,
            preview_url=(
                f"{settings.api_v1_prefix}/sessions/{session_id}/images/{image_id}"
                "?variant=original"
            ),
        )
    finally:
        await manager.release_operation(session_id)


@router.post(
    "/{session_id}/images/{image_id}/scan",
    response_model=ScanResponse,
)
async def scan_document(
    session_id: UUID,
    image_id: UUID,
    request: Request,
    principal: PrincipalDep,
    body: ScanRequest | None = None,
) -> ScanResponse:
    """Warp source via homography, rotation, align & aspect (API-08, F23–F31, F52)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager
    req_body = body or ScanRequest()

    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    lease_transferred = False
    try:
        cache_dir = _image_cache_dir(session.work_dir, image_id)
        (
            filename,
            stored_manual_corners,
            existing_scan_id,
            captured_state_revision,
            live_seq,
        ) = await manager.capture_scan_context(
            session,
            image_id,
            preview_only=req_body.preview_only,
            require_unlocked=True,
        )

        src_path = resolve_confined_path(session.uploads_dir, filename)
        if not src_path.is_file():
            raise NotFoundError(
                message="Stored image file is missing.",
                code="image_not_found",
            )

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        def _run_scan() -> SingleImagePipelineResult:
            return process_single_image_pipeline(
                src_path,
                settings=settings,
                explicit_corners=req_body.corners,
                manual_corners=stored_manual_corners,
                trim_margin_px=req_body.trim_margin_px,
                rotation_deg=req_body.rotation_deg,
                auto_align=req_body.auto_align,
                aspect_mode=req_body.aspect_mode,
                preview_only=req_body.preview_only,
            )

        try:
            pipe_res = await _run_thread_holding_lease(
                _run_scan,
                manager=manager,
                session_id=session_id,
                detached_tasks=request.app.state.detached_thread_tasks,
                on_lease_transferred=_mark_transferred,
                timeout_seconds=settings.request_timeout_seconds,
                timeout_message="Document scan exceeded the request timeout.",
            )
        except HomographyError as exc:
            raise UnprocessableEntityError(
                message=str(exc),
                code=exc.code,
            ) from exc

        out_w = pipe_res.width
        out_h = pipe_res.height
        ordered_corners = pipe_res.ordered_corners
        auto_detected = pipe_res.auto_detected
        applied_rotation_deg = pipe_res.applied_rotation_deg
        deskew_angle_deg = pipe_res.deskew_angle_deg
        timings_ms = pipe_res.timings_ms
        preview_jpg = pipe_res.preview_jpg
        warped_png = pipe_res.warped_png

        ensure_secure_directory(
            cache_dir, enforce_windows_acl=settings.enforce_windows_acl
        )

        if req_body.preview_only:
            # Atomically check sequence AND write isolated live-preview artifact
            # under session_manager._lock so older previews cannot overwrite newer
            # commits or resurrect after invalidation (R-S3-01).
            live_path = resolve_confined_path(cache_dir, _WARPED_PREVIEW_LIVE_FILE)

            def _write_live() -> None:
                atomic_write_bytes(
                    live_path,
                    preview_jpg,
                    enforce_windows_acl=settings.enforce_windows_acl,
                )

            await manager.commit_live_preview_artifact(
                session,
                image_id,
                live_seq,
                _write_live,
                require_unlocked=True,
            )
            scan_id = existing_scan_id or uuid.uuid4()
            preview_url = (
                f"{settings.api_v1_prefix}/sessions/{session_id}/images/{image_id}"
                f"?variant=warped_preview_live&seq={live_seq}"
            )
        else:
            assert warped_png is not None
            scan_id = uuid.uuid4()

            def _commit_full_scan() -> None:
                # Invalidate stale enhanced cache & live preview BEFORE overwriting
                # warped artifacts so a mid-write failure cannot expose stale outputs.
                for stale_name in (
                    _ENHANCED_FILE,
                    _ENHANCED_PREVIEW_FILE,
                    _WARPED_PREVIEW_LIVE_FILE,
                    _THUMBNAIL_FILE,
                ):
                    resolve_confined_path(cache_dir, stale_name).unlink(missing_ok=True)

                atomic_write_bytes(
                    resolve_confined_path(cache_dir, _WARPED_FILE),
                    warped_png,
                    enforce_windows_acl=settings.enforce_windows_acl,
                )
                atomic_write_bytes(
                    resolve_confined_path(cache_dir, _WARPED_PREVIEW_FILE),
                    preview_jpg,
                    enforce_windows_acl=settings.enforce_windows_acl,
                )

            await manager.invalidate_and_update_image_state(
                session,
                image_id,
                artifact_fn=_commit_full_scan,
                expected_state_revision=captured_state_revision,
                bump_state_revision=True,
                require_unlocked=True,
                scan_id=scan_id,
                warped_width=out_w,
                warped_height=out_h,
                auto_detected=auto_detected,
                has_warped=True,
                has_enhanced=False,
                has_thumbnail=False,
            )
            preview_url = (
                f"{settings.api_v1_prefix}/sessions/{session_id}/images/{image_id}"
                "?variant=warped_preview"
            )

        return ScanResponse(
            scan_id=scan_id,
            width=out_w,
            height=out_h,
            preview_url=preview_url,
            ordered_corners=ordered_corners,
            auto_detected=auto_detected,
            applied_rotation_deg=applied_rotation_deg,
            deskew_angle_deg=deskew_angle_deg,
            aspect_mode=req_body.aspect_mode,
            preview_only=req_body.preview_only,
            timings_ms=timings_ms,
        )
    finally:
        if not lease_transferred:
            await manager.release_operation(session_id)


@router.post(
    "/{session_id}/images/{image_id}/enhance",
    response_model=EnhanceResponse,
)
async def enhance_scan(
    session_id: UUID,
    image_id: UUID,
    body: EnhanceRequest,
    request: Request,
    principal: PrincipalDep,
) -> EnhanceResponse:
    """Apply canonical enhancement to cached warped scan (API-09, F32–F44, F95, F97)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    lease_transferred = False
    try:
        image = await manager.assert_image_unlocked(session, image_id)
        captured_scan_id = image.scan_id
        captured_state_revision = image.state_revision
        has_warped = image.has_warped
        if not has_warped or captured_scan_id is None:
            raise ConflictError(
                message="Image must be scanned before enhancement can be applied.",
                code="scan_required",
            )
        cache_dir = _image_cache_dir(session.work_dir, image_id)
        warped_path = resolve_confined_path(cache_dir, _WARPED_FILE)
        if not warped_path.is_file():
            raise ConflictError(
                message="Cached warped scan is missing; please rescan the image.",
                code="scan_required",
            )

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        params = EnhancementParams(
            mode=body.mode,
            brightness=body.brightness,
            contrast=body.contrast,
            sharpen=body.sharpen,
            clahe=body.clahe,
            clahe_clip_limit=body.clahe_clip_limit,
            shadow=body.shadow,
            denoise=body.denoise,
            adaptive_block_size=body.adaptive_block_size,
            adaptive_c=body.adaptive_c,
        )

        def _run_enhance() -> tuple[bytes, bytes, dict[str, float]]:
            t0 = time.perf_counter()
            warped = _load_bgr_image(warped_path)
            t_load = time.perf_counter()
            enhanced = enhance_document(warped, params)
            t_enh = time.perf_counter()
            enhanced_png = encode_lossless_png(enhanced)
            preview_jpg = encode_preview_jpeg(
                enhanced,
                max_dim=settings.preview_max_dim,
                quality=settings.preview_jpeg_quality,
            )
            t_end = time.perf_counter()
            return (
                enhanced_png,
                preview_jpg,
                {
                    "load_ms": round((t_load - t0) * 1000.0, 2),
                    "enhance_ms": round((t_enh - t_load) * 1000.0, 2),
                    "encode_ms": round((t_end - t_enh) * 1000.0, 2),
                    "total_ms": round((t_end - t0) * 1000.0, 2),
                },
            )

        enhanced_png, preview_jpg, timings_ms = await _run_thread_holding_lease(
            _run_enhance,
            manager=manager,
            session_id=session_id,
            detached_tasks=request.app.state.detached_thread_tasks,
            on_lease_transferred=_mark_transferred,
            timeout_seconds=settings.request_timeout_seconds,
            timeout_message="Image enhancement exceeded the request timeout.",
        )

        def _commit_enhance_artifacts() -> None:
            # Invalidate thumbnail cache atomically with enhanced writes under
            # session.state_lock so concurrent thumbnail reads cannot serve or
            # publish obsolete content (Stage 1 Review Finding 2).
            resolve_confined_path(cache_dir, _THUMBNAIL_FILE).unlink(missing_ok=True)
            atomic_write_bytes(
                resolve_confined_path(cache_dir, _ENHANCED_FILE),
                enhanced_png,
                enforce_windows_acl=settings.enforce_windows_acl,
            )
            atomic_write_bytes(
                resolve_confined_path(cache_dir, _ENHANCED_PREVIEW_FILE),
                preview_jpg,
                enforce_windows_acl=settings.enforce_windows_acl,
            )

        await manager.invalidate_and_update_image_state(
            session,
            image_id,
            artifact_fn=_commit_enhance_artifacts,
            expected_state_revision=captured_state_revision,
            bump_state_revision=True,
            require_unlocked=True,
            has_enhanced=True,
            has_thumbnail=False,
        )

        return EnhanceResponse(
            scan_id=captured_scan_id,
            preview_url=(
                f"{settings.api_v1_prefix}/sessions/{session_id}/images/{image_id}"
                "?variant=enhanced_preview"
            ),
            applied_params={
                "mode": params.mode,
                "brightness": params.brightness,
                "contrast": params.contrast,
                "sharpen": params.sharpen,
                "clahe": params.clahe,
                "clahe_clip_limit": params.clahe_clip_limit,
                "shadow": params.shadow,
                "denoise": params.denoise,
                "adaptive_block_size": params.adaptive_block_size,
                "adaptive_c": params.adaptive_c,
            },
            timings_ms=timings_ms,
        )
    finally:
        if not lease_transferred:
            await manager.release_operation(session_id)


ExportCoordState = Literal[
    "RUNNING",
    "CANCELLING",
    "CANCELLED",
    "PUBLISHING",
    "FS_PUBLISHED",
    "COMMITTED",
    "ROLLING_BACK",
    "ROLLED_BACK",
    "FAILED",
]
_TERMINAL_EXPORT_STATES: frozenset[str] = frozenset(
    {"CANCELLED", "COMMITTED", "ROLLED_BACK", "FAILED"}
)


class ExportOutcomeCoordinator:
    """Synchronized cancel/publish/register state machine for V3 exports (§4.5).

    Uses a single ``threading.Lock`` solely for brief in-memory transitions;
    never held across filesystem I/O or ``await``.
    """

    def __init__(self, export_id: UUID) -> None:
        self.export_id = export_id
        self._lock = threading.Lock()
        self._state: ExportCoordState = "RUNNING"
        self._left_publishing = threading.Event()
        self._resolved = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._async_left_publishing: asyncio.Event | None = None
        self._async_resolved: asyncio.Event | None = None
        self._registration_claimed = False
        self._handler_awaiting_outcome = False
        self._handed_off = False
        self.candidate_record: StoredExportRecord | None = None
        self.target_path: Path | None = None
        self.error_code: str | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._loop = loop
            self._async_left_publishing = asyncio.Event()
            self._async_resolved = asyncio.Event()
            if self._left_publishing.is_set():
                self._async_left_publishing.set()
            if self._resolved.is_set():
                self._async_resolved.set()

    def _signal(self, event: threading.Event, async_ev: asyncio.Event | None) -> None:
        event.set()
        loop = self._loop
        if loop is not None and async_ev is not None:
            try:
                loop.call_soon_threadsafe(async_ev.set)
            except RuntimeError:
                pass

    @property
    def state(self) -> ExportCoordState:
        with self._lock:
            return self._state

    @property
    def registration_claimed(self) -> bool:
        with self._lock:
            return self._registration_claimed

    @property
    def handler_awaiting_outcome(self) -> bool:
        with self._lock:
            return self._handler_awaiting_outcome

    def request_cancel(self) -> str:
        with self._lock:
            if self._state == "RUNNING":
                self._state = "CANCELLING"
                return "cancel_accepted"
            if self._state in ("PUBLISHING", "FS_PUBLISHED"):
                if not self._handed_off:
                    self._handler_awaiting_outcome = True
                return "publication_in_progress"
            return self._state

    def begin_publish(self) -> bool:
        with self._lock:
            if self._state != "RUNNING":
                return False
            self._state = "PUBLISHING"
            return True

    def mark_fs_published(self, record: StoredExportRecord, target_path: Path) -> None:
        with self._lock:
            if self._state != "PUBLISHING":
                return
            self.candidate_record = record
            self.target_path = target_path
            self._state = "FS_PUBLISHED"
            self._signal(self._left_publishing, self._async_left_publishing)

    def claim_registration(self) -> bool:
        with self._lock:
            if self._state != "FS_PUBLISHED" or self._registration_claimed:
                return False
            self._registration_claimed = True
            return True

    def mark_committed(self) -> bool:
        with self._lock:
            if self._state != "FS_PUBLISHED":
                return False
            self._state = "COMMITTED"
            self._signal(self._left_publishing, self._async_left_publishing)
            self._signal(self._resolved, self._async_resolved)
            return True

    def begin_rollback(self) -> bool:
        with self._lock:
            if self._state != "FS_PUBLISHED":
                return False
            self._state = "ROLLING_BACK"
            return True

    def try_claim_rollback(self) -> bool:
        """Atomically claim exclusive rollback of an abandoned FS_PUBLISHED export."""
        with self._lock:
            if (
                self._state != "FS_PUBLISHED"
                or self._registration_claimed
                or self._handler_awaiting_outcome
            ):
                return False
            self._state = "ROLLING_BACK"
            return True

    def hand_off_if_still_publishing(self) -> ExportCoordState:
        """Transfer unresolved PUBLISHING ownership to the detached holder (M-S3-01).

        If the callable already transitioned to ``FS_PUBLISHED`` before this
        lock hold, ``_handler_awaiting_outcome`` stays ``True`` so the handler
        completes registration/rollback directly. Otherwise the flag is cleared
        and ``_handed_off`` latches so a later shutdown ``request_cancel()``
        cannot re-arm it before the detached holder claims rollback.
        """
        with self._lock:
            if self._state != "PUBLISHING":
                return self._state
            self._handler_awaiting_outcome = False
            self._handed_off = True
            return self._state

    def release_outcome_wait(self) -> ExportCoordState:
        """Clear handler ownership on unexpected abort before registration claim."""
        with self._lock:
            if not self._registration_claimed:
                self._handler_awaiting_outcome = False
                self._handed_off = True
            return self._state

    def mark_rolled_back(self) -> None:
        with self._lock:
            if self._state == "ROLLING_BACK":
                self._state = "ROLLED_BACK"
                self._signal(self._left_publishing, self._async_left_publishing)
                self._signal(self._resolved, self._async_resolved)

    def mark_cancelled(self) -> bool:
        with self._lock:
            if self._state in _TERMINAL_EXPORT_STATES:
                return False
            if self._state not in ("RUNNING", "CANCELLING"):
                return False
            self._state = "CANCELLED"
            self._signal(self._left_publishing, self._async_left_publishing)
            self._signal(self._resolved, self._async_resolved)
            return True

    def mark_failed(self, error_code: str = "internal_error") -> None:
        with self._lock:
            if self._state in _TERMINAL_EXPORT_STATES:
                return
            self._state = "FAILED"
            self.error_code = error_code
            self._signal(self._left_publishing, self._async_left_publishing)
            self._signal(self._resolved, self._async_resolved)

    async def wait_left_publishing_async(
        self, *, timeout_seconds: float = 5.0
    ) -> ExportCoordState:
        with self._lock:
            if self._left_publishing.is_set() or self._state != "PUBLISHING":
                return self._state
            async_ev = self._async_left_publishing
        if async_ev is None:
            self.bind_loop(asyncio.get_running_loop())
            with self._lock:
                async_ev = self._async_left_publishing
        assert async_ev is not None
        try:
            await asyncio.wait_for(async_ev.wait(), timeout=timeout_seconds)
        except TimeoutError:
            pass
        return self.state


@dataclass(frozen=True)
class _ExportSnapshot:
    pages: tuple[ExportPageInput, ...]
    source_image_ids: tuple[UUID, ...]
    source_page_ids: tuple[UUID, ...]
    claimed_ref_counts: tuple[tuple[UUID, int], ...]
    skipped_items: tuple[dict[str, str], ...]


async def _capture_export_snapshot(
    session,
    body: ExportRequest,
    *,
    filename_prefix: str,
) -> _ExportSnapshot:
    """Capture immutable page/batch snapshot and claim active_export_refs."""
    pages: list[ExportPageInput] = []
    source_image_ids: list[UUID] = []
    source_page_ids: list[UUID] = []
    skipped: list[dict[str, str]] = []
    claimed: dict[UUID, int] = {}

    async with session.state_lock:
        if body.page_ids is not None:
            pages_by_id = {p.page_id: p for p in session.pages}
            for pid in body.page_ids:
                page = pages_by_id.get(pid)
                if page is None:
                    raise NotFoundError(
                        message="Page not found in session.",
                        code="page_not_found",
                    )
                img = session.images.get(page.image_id)
                if img is None:
                    skipped.append(
                        {"image_id": str(page.image_id), "reason_code": "image_missing"}
                    )
                    continue
                if img.active_batch_id is not None:
                    raise ConflictError(
                        message=(
                            "Image is currently being processed by an active batch."
                        ),
                        code="image_processing",
                    )
                cache_dir = _image_cache_dir(session.work_dir, img.image_id)
                enhanced_path = resolve_confined_path(cache_dir, _ENHANCED_FILE)
                warped_path = resolve_confined_path(cache_dir, _WARPED_FILE)
                if img.has_enhanced and enhanced_path.is_file():
                    src_path = enhanced_path
                elif img.has_warped and warped_path.is_file():
                    src_path = warped_path
                else:
                    skipped.append(
                        {"image_id": str(img.image_id), "reason_code": "scan_required"}
                    )
                    continue
                pages.append(
                    ExportPageInput(
                        source_path=src_path,
                        rotation_deg=page.rotation_deg,
                        stem=filename_prefix,
                    )
                )
                source_image_ids.append(img.image_id)
                source_page_ids.append(page.page_id)
                claimed[img.image_id] = claimed.get(img.image_id, 0) + 1
        else:
            assert body.batch_id is not None
            batch = session.batches.get(body.batch_id)
            if batch is None:
                raise NotFoundError(
                    message="Batch not found in session.",
                    code="batch_not_found",
                )
            page_rot_by_image = {p.image_id: p.rotation_deg for p in session.pages}
            page_id_by_image = {p.image_id: p.page_id for p in session.pages}
            for item in batch.items:
                if item.status not in {"completed", "needs_review"}:
                    skipped.append(
                        {"image_id": str(item.image_id), "reason_code": item.status}
                    )
                    continue
                img = session.images.get(item.image_id)
                if img is None:
                    skipped.append(
                        {"image_id": str(item.image_id), "reason_code": "image_missing"}
                    )
                    continue
                if img.active_batch_id is not None:
                    raise ConflictError(
                        message=(
                            "Image is currently being processed by an active batch."
                        ),
                        code="image_processing",
                    )
                cache_dir = _image_cache_dir(session.work_dir, img.image_id)
                enhanced_path = resolve_confined_path(cache_dir, _ENHANCED_FILE)
                warped_path = resolve_confined_path(cache_dir, _WARPED_FILE)
                if img.has_enhanced and enhanced_path.is_file():
                    src_path = enhanced_path
                elif img.has_warped and warped_path.is_file():
                    src_path = warped_path
                else:
                    skipped.append(
                        {"image_id": str(img.image_id), "reason_code": "scan_required"}
                    )
                    continue
                pages.append(
                    ExportPageInput(
                        source_path=src_path,
                        rotation_deg=page_rot_by_image.get(img.image_id, 0),
                        stem=filename_prefix,
                    )
                )
                source_image_ids.append(img.image_id)
                pid = page_id_by_image.get(img.image_id)
                if pid is not None:
                    source_page_ids.append(pid)
                claimed[img.image_id] = claimed.get(img.image_id, 0) + 1

        if not pages:
            raise UnprocessableEntityError(
                message="No completed pages are available to export.",
                code="no_completed_pages",
            )

        for iid, inc in claimed.items():
            session.images[iid].active_export_refs += inc

    return _ExportSnapshot(
        pages=tuple(pages),
        source_image_ids=tuple(source_image_ids),
        source_page_ids=tuple(source_page_ids),
        claimed_ref_counts=tuple(claimed.items()),
        skipped_items=tuple(skipped),
    )


def _export_response_from_record(
    *,
    settings: Settings,
    session_id: UUID,
    record: StoredExportRecord,
) -> ExportResponse:
    return ExportResponse(
        export_id=record.export_id,
        download_url=(
            f"{settings.api_v1_prefix}/sessions/{session_id}/exports/{record.export_id}"
        ),
        filename=record.download_filename,
        format=record.format,  # type: ignore[arg-type]
        size_bytes=record.size_bytes,
        page_count=record.page_count,
        skipped_items=[
            ExportSkippedItemSchema(**item) for item in record.skipped_items
        ],
    )


@router.post(
    "/{session_id}/export",
    response_model=ExportResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_export(
    session_id: UUID,
    body: ExportRequest,
    request: Request,
    principal: PrincipalDep,
) -> ExportResponse:
    """Generate single-page (Mode A) or multi-page PDF/ZIP export (Mode B, API-19)."""
    if body.format == "searchable_pdf":
        raise UnprocessableEntityError(
            message=(
                "Searchable PDF export requires OCR (Phase 10), which is not available."
            ),
            code="ocr_not_available",
        )

    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    # Mode A — V1 single-image export (unchanged behavior per D5)
    if body.image_id is not None:
        assert body.format in ("jpeg", "png", "pdf")
        assert body.pdf_page_size in ("auto", "a4", "letter")
        v1_quality = 90 if body.quality is None else body.quality
        session = await manager.acquire_operation(
            session_id,
            owner_subject=principal.subject,
            is_operator=(principal.role == "operator"),
        )
        lease_transferred = False
        try:
            image = await manager.get_image_record_locked(session, body.image_id)
            cache_dir = _image_cache_dir(session.work_dir, body.image_id)
            enhanced_path = resolve_confined_path(cache_dir, _ENHANCED_FILE)
            warped_path = resolve_confined_path(cache_dir, _WARPED_FILE)
            if image.has_enhanced and enhanced_path.is_file():
                source_path = enhanced_path
            elif image.has_warped and warped_path.is_file():
                source_path = warped_path
            else:
                raise ConflictError(
                    message="Image must be scanned before exporting.",
                    code="scan_required",
                )

            export_id = uuid.uuid4()

            def _mark_transferred() -> None:
                nonlocal lease_transferred
                lease_transferred = True

            def _run_export() -> StoredExportRecord:
                buffer = _load_bgr_image(source_path)
                artifact = export_document(
                    buffer,
                    fmt=body.format,  # type: ignore[arg-type]
                    filename=body.filename,
                    quality=v1_quality,
                    pdf_page_size=body.pdf_page_size,  # type: ignore[arg-type]
                )
                stored_name = f"{export_id}{artifact.extension}"
                target_path = resolve_confined_path(session.exports_dir, stored_name)
                atomic_write_bytes(
                    target_path,
                    artifact.data,
                    enforce_windows_acl=settings.enforce_windows_acl,
                )
                return StoredExportRecord(
                    export_id=export_id,
                    image_id=body.image_id,
                    stored_filename=stored_name,
                    download_filename=artifact.filename,
                    media_type=artifact.media_type,
                    format=artifact.format,
                    size_bytes=artifact.size_bytes,
                    created_at=datetime.now(UTC),
                )

            export_rec = await _run_thread_holding_lease(
                _run_export,
                manager=manager,
                session_id=session_id,
                detached_tasks=request.app.state.detached_thread_tasks,
                on_lease_transferred=_mark_transferred,
                timeout_seconds=settings.request_timeout_seconds,
                timeout_message="Document export exceeded the request timeout.",
            )
            await manager.register_export(session, export_rec)
            return _export_response_from_record(
                settings=settings,
                session_id=session_id,
                record=export_rec,
            )
        finally:
            if not lease_transferred:
                await manager.release_operation(session_id)

    # Mode B — V3 multi-page PDF / bulk ZIP export (D4, D8)
    try:
        validated_pattern = validate_naming_pattern(body.naming_pattern)
    except ValueError as exc:
        raise UnprocessableEntityError(
            message=str(exc),
            code="invalid_naming_pattern",
        ) from exc

    resolved_quality = resolve_quality_tier(body.quality, body.quality_tier, default=82)
    prefix_stem = sanitize_export_stem(body.filename)
    export_id = uuid.uuid4()
    if body.format == "pdf":
        ext, media_type, kind = ".pdf", "application/pdf", "merged_pdf"
        download_filename = sanitize_export_filename(body.filename, "pdf")
    else:
        ext, media_type, kind = ".zip", "application/zip", "zip_archive"
        download_filename = f"{prefix_stem}.zip"
    stored_name = f"{export_id}{ext}"

    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    lease_transferred = False
    refs_released = False
    snapshot: _ExportSnapshot | None = None
    coordinator: ExportOutcomeCoordinator | None = None
    coordinators: set[ExportOutcomeCoordinator] = (
        request.app.state.active_export_coordinators
    )
    target_path: Path | None = None
    tmp_path: Path | None = None

    async def _release_refs_and_coord(
        _tok: CallableCompletionToken | None = None,
    ) -> None:
        nonlocal refs_released
        if refs_released:
            return
        refs_released = True
        if coordinator is not None:
            coordinators.discard(coordinator)
            if coordinator.state in ("RUNNING", "CANCELLING"):
                coordinator.mark_cancelled()
            elif coordinator.try_claim_rollback():
                try:
                    if coordinator.target_path is not None:
                        coordinator.target_path.unlink(missing_ok=True)
                except OSError:
                    coordinator.mark_failed("cleanup_error")
                else:
                    coordinator.mark_rolled_back()
        if snapshot is not None:
            async with session.state_lock:
                for iid, dec in snapshot.claimed_ref_counts:
                    img = session.images.get(iid)
                    if img is not None:
                        img.active_export_refs = max(0, img.active_export_refs - dec)

    async def _finalize_published_record() -> ExportResponse:
        assert coordinator is not None
        candidate = coordinator.candidate_record
        if candidate is None:
            coordinator.mark_failed("internal_error")
            raise AppError(
                status_code=500,
                code="internal_error",
                message="Export publication record is unavailable.",
            )
        # Pre-registration disconnect rollback (P8-RV-09 / Stage 3 §8).
        try:
            disconnected = await request.is_disconnected()
        except BaseException:
            coordinator.release_outcome_wait()
            if coordinator.try_claim_rollback():
                try:
                    if coordinator.target_path is not None:
                        coordinator.target_path.unlink(missing_ok=True)
                except OSError:
                    coordinator.mark_failed("cleanup_error")
                else:
                    coordinator.mark_rolled_back()
            raise
        if disconnected:
            if coordinator.begin_rollback():
                try:
                    if coordinator.target_path is not None:
                        coordinator.target_path.unlink(missing_ok=True)
                except OSError:
                    coordinator.mark_failed("cleanup_error")
                else:
                    coordinator.mark_rolled_back()
            raise AppError(
                status_code=499,
                code="client_disconnected",
                message="Client disconnected before export registration.",
            )
        if not coordinator.claim_registration():
            raise AppError(
                status_code=500,
                code="internal_error",
                message="Export registration could not be claimed.",
            )
        try:
            await manager.register_export(session, candidate)
        except BaseException:
            if coordinator.begin_rollback():
                try:
                    if coordinator.target_path is not None:
                        coordinator.target_path.unlink(missing_ok=True)
                except OSError:
                    coordinator.mark_failed("cleanup_error")
                else:
                    coordinator.mark_rolled_back()
            raise
        coordinator.mark_committed()
        return _export_response_from_record(
            settings=settings,
            session_id=session_id,
            record=candidate,
        )

    try:
        target_path = resolve_confined_path(session.exports_dir, stored_name)
        tmp_path = target_path.parent / f".tmp_{export_id}{ext}"
        snapshot = await _capture_export_snapshot(
            session, body, filename_prefix=prefix_stem
        )
        coordinator = ExportOutcomeCoordinator(export_id)
        coordinator.bind_loop(asyncio.get_running_loop())
        coordinators.add(coordinator)
        token = CallableCompletionToken()

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        def _on_fs_published(size_bytes: int) -> None:
            assert coordinator is not None and snapshot is not None
            rec = StoredExportRecord(
                export_id=export_id,
                image_id=None,
                stored_filename=stored_name,
                download_filename=download_filename,
                media_type=media_type,
                format=body.format,
                size_bytes=size_bytes,
                created_at=datetime.now(UTC),
                source_image_ids=snapshot.source_image_ids,
                source_page_ids=snapshot.source_page_ids,
                kind=kind,  # type: ignore[arg-type]
                page_count=len(snapshot.pages),
                skipped_items=snapshot.skipped_items,
            )
            coordinator.mark_fs_published(rec, target_path)

        def _run_multipage() -> None:
            assert coordinator is not None and snapshot is not None
            try:
                if body.format == "pdf":
                    write_multipage_pdf(
                        snapshot.pages,
                        target_path,
                        page_size=body.pdf_page_size,
                        dpi=body.dpi,
                        fit_mode=body.fit_mode,
                        compression=body.compression,
                        quality=resolved_quality,
                        png_compress_level=body.png_compress_level,
                        max_export_bytes=settings.max_export_bytes,
                        tmp_path=tmp_path,
                        cancel_check=lambda: coordinator.state == "CANCELLING",
                        before_publish=coordinator.begin_publish,
                        on_fs_published=_on_fs_published,
                    )
                else:
                    write_bulk_zip(
                        snapshot.pages,
                        target_path,
                        item_format=body.item_format,
                        quality=resolved_quality,
                        dpi=body.dpi,
                        page_size=body.pdf_page_size,
                        fit_mode=body.fit_mode,
                        png_compress_level=body.png_compress_level,
                        naming_pattern=validated_pattern,
                        filename_prefix=prefix_stem,
                        max_export_bytes=settings.max_export_bytes,
                        tmp_path=tmp_path,
                        cancel_check=lambda: coordinator.state == "CANCELLING",
                        before_publish=coordinator.begin_publish,
                        on_fs_published=_on_fs_published,
                    )
            except ExportCancelledError:
                coordinator.mark_cancelled()
                return
            except ExportTooLargeError:
                coordinator.mark_failed("export_too_large")
                raise
            except Exception:
                coordinator.mark_failed("internal_error")
                raise

        try:
            await _run_thread_holding_lease(
                _run_multipage,
                manager=manager,
                session_id=session_id,
                detached_tasks=request.app.state.detached_thread_tasks,
                on_lease_transferred=_mark_transferred,
                on_callable_exit=_release_refs_and_coord,
                completion_token=token,
                timeout_seconds=settings.export_timeout_seconds,
                timeout_message="Document export exceeded the request timeout.",
            )
        except ExportTooLargeError as exc:
            raise PayloadTooLargeError(
                message="Generated export exceeds maximum allowed size.",
                code="export_too_large",
            ) from exc
        except GatewayTimeoutError as exc:
            cancel_res = coordinator.request_cancel()
            if cancel_res == "cancel_accepted":
                raise GatewayTimeoutError(
                    message="Document export exceeded the request timeout.",
                    code="request_timeout",
                ) from exc
            if cancel_res == "publication_in_progress":
                try:
                    settled = await coordinator.wait_left_publishing_async(
                        timeout_seconds=5.0
                    )
                except asyncio.CancelledError:
                    coordinator.release_outcome_wait()
                    if coordinator.try_claim_rollback():
                        try:
                            if coordinator.target_path is not None:
                                coordinator.target_path.unlink(missing_ok=True)
                        except OSError:
                            coordinator.mark_failed("cleanup_error")
                        else:
                            coordinator.mark_rolled_back()
                    raise
                if settled == "PUBLISHING":
                    # Atomically either observe a late FS_PUBLISHED transition
                    # or hand ownership to the detached holder (M-S3-01).
                    settled = coordinator.hand_off_if_still_publishing()
                if settled == "FS_PUBLISHED":
                    return await _finalize_published_record()
                if settled == "COMMITTED" and coordinator.candidate_record is not None:
                    return _export_response_from_record(
                        settings=settings,
                        session_id=session_id,
                        record=coordinator.candidate_record,
                    )
                if settled == "PUBLISHING":
                    raise AppError(
                        status_code=500,
                        code="internal_error",
                        message=(
                            "Export publication did not settle within the wait window; "
                            "unconfirmed output will be rolled back."
                        ),
                    ) from exc
                raise AppError(
                    status_code=500,
                    code="internal_error",
                    message="Export publication failed after deadline.",
                ) from exc
            if cancel_res == "COMMITTED" and coordinator.candidate_record is not None:
                return _export_response_from_record(
                    settings=settings,
                    session_id=session_id,
                    record=coordinator.candidate_record,
                )
            raise AppError(
                status_code=500,
                code="internal_error",
                message="Export failed after deadline.",
            ) from exc

        cur_state = coordinator.state
        if cur_state == "CANCELLED":
            raise GatewayTimeoutError(
                message="Document export was cancelled before publication.",
                code="request_timeout",
            )
        if cur_state == "FS_PUBLISHED":
            return await _finalize_published_record()
        if cur_state == "COMMITTED" and coordinator.candidate_record is not None:
            return _export_response_from_record(
                settings=settings,
                session_id=session_id,
                record=coordinator.candidate_record,
            )
        raise AppError(
            status_code=500,
            code="internal_error",
            message="Export did not reach a valid published state.",
        )
    finally:
        if not lease_transferred:
            await _release_refs_and_coord()
            await manager.release_operation(session_id)


@router.get("/{session_id}/exports/{export_id}")
async def download_export(
    session_id: UUID,
    export_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> FileResponse:
    """Stream a generated export artifact inside its owning session (API-20, F80)."""
    manager: SessionManager = request.app.state.session_manager
    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    released = False
    try:
        export_rec = await manager.get_export_record_locked(session, export_id)
        file_path = resolve_confined_path(
            session.exports_dir, export_rec.stored_filename
        )
        if not file_path.is_file():
            raise NotFoundError(
                message="Export artifact is missing.",
                code="export_not_found",
            )
        released = True
        return _LeaseReleasingFileResponse(
            path=file_path,
            media_type=export_rec.media_type,
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": (
                    f'attachment; filename="{export_rec.download_filename}"'
                ),
            },
            release_cb=lambda: manager.release_operation(session_id),
            detached_tasks=request.app.state.detached_thread_tasks,
        )
    finally:
        if not released:
            await manager.release_operation(session_id)
