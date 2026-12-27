"""Document detection, scanning, enhancement, corners, and export endpoints.

Covers SRS v1.3 API-07, API-08, API-09, API-10, API-19, and API-20.
Reuses Phase 4 session operation leases, atomic storage, path confinement,
and _LeaseReleasingFileResponse.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

import cv2
import numpy as np
from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import FileResponse

from app.api.sessions import _LeaseReleasingFileResponse, _run_thread_holding_lease
from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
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
from app.export import export_document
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
    ScanRequest,
    ScanResponse,
)
from app.scanner import (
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
        image = await manager.get_image_record_locked(session, image_id)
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
                ):
                    resolve_confined_path(cache_dir, stale_name).unlink(missing_ok=True)

        await manager.invalidate_and_update_image_state(
            session,
            image_id,
            artifact_fn=_cleanup_on_corners_change,
            bump_state_revision=True,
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
            session, image_id, preview_only=req_body.preview_only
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

        def _run_scan() -> tuple[
            int,
            int,
            list[list[float]],
            bool,
            float,
            float,
            dict[str, float],
            bytes,
            bytes | None,
        ]:
            t0 = time.perf_counter()
            original = _load_bgr_image(src_path)
            t_load = time.perf_counter()

            detect_ms = 0.0
            if req_body.corners is not None:
                corners = req_body.corners
                assume_ordered = True
                auto_detected = False
            elif stored_manual_corners is not None:
                corners = stored_manual_corners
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
                detect_ms = (time.perf_counter() - t_load) * 1000.0

            t_warp_start = time.perf_counter()
            warp = scan_from_original(
                original,
                corners,
                assume_ordered=assume_ordered,
                aspect_mode=req_body.aspect_mode,
                rotation_deg=req_body.rotation_deg,
                auto_align=req_body.auto_align,
                preview_only=req_body.preview_only,
                preview_max_dim=settings.preview_max_dim,
                trim_margin_px=req_body.trim_margin_px,
                max_pixels=settings.max_warp_pixels,
                max_dimension=settings.max_warp_dimension,
            )
            t_warp_end = time.perf_counter()

            preview_jpg = encode_preview_jpeg(
                warp.image,
                max_dim=settings.preview_max_dim,
                quality=settings.preview_jpeg_quality,
            )
            warped_png: bytes | None = None
            if not req_body.preview_only:
                warped_png = encode_lossless_png(warp.image)

            t_end = time.perf_counter()
            timings_ms = {
                "load_ms": round((t_load - t0) * 1000.0, 2),
                "detect_ms": round(detect_ms, 2),
                "warp_ms": round((t_warp_end - t_warp_start) * 1000.0, 2),
                "encode_ms": round((t_end - t_warp_end) * 1000.0, 2),
                "total_ms": round((t_end - t0) * 1000.0, 2),
            }
            ordered_list = [[round(x, 2), round(y, 2)] for x, y in warp.ordered_corners]
            return (
                warp.width,
                warp.height,
                ordered_list,
                auto_detected,
                warp.applied_rotation_deg,
                warp.deskew_angle_deg,
                timings_ms,
                preview_jpg,
                warped_png,
            )

        try:
            (
                out_w,
                out_h,
                ordered_corners,
                auto_detected,
                applied_rotation_deg,
                deskew_angle_deg,
                timings_ms,
                preview_jpg,
                warped_png,
            ) = await _run_thread_holding_lease(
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
                session, image_id, live_seq, _write_live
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
                scan_id=scan_id,
                warped_width=out_w,
                warped_height=out_h,
                auto_detected=auto_detected,
                has_warped=True,
                has_enhanced=False,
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
        image = await manager.get_image_record_locked(session, image_id)
        if not image.has_warped or image.scan_id is None:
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

        def _run_enhance() -> dict[str, float]:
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
            t_end = time.perf_counter()
            return {
                "load_ms": round((t_load - t0) * 1000.0, 2),
                "enhance_ms": round((t_enh - t_load) * 1000.0, 2),
                "encode_ms": round((t_end - t_enh) * 1000.0, 2),
                "total_ms": round((t_end - t0) * 1000.0, 2),
            }

        timings_ms = await _run_thread_holding_lease(
            _run_enhance,
            manager=manager,
            session_id=session_id,
            detached_tasks=request.app.state.detached_thread_tasks,
            on_lease_transferred=_mark_transferred,
            timeout_seconds=settings.request_timeout_seconds,
            timeout_message="Image enhancement exceeded the request timeout.",
        )

        await manager.update_image_scan_state(session, image_id, has_enhanced=True)

        return EnhanceResponse(
            scan_id=image.scan_id,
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
    """Generate a single-page JPEG, PNG, or PDF export artifact (API-19, F72–F74)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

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
                fmt=body.format,
                filename=body.filename,
                quality=body.quality,
                pdf_page_size=body.pdf_page_size,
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

        return ExportResponse(
            export_id=export_rec.export_id,
            download_url=(
                f"{settings.api_v1_prefix}/sessions/{session_id}"
                f"/exports/{export_rec.export_id}"
            ),
            filename=export_rec.download_filename,
            format=body.format,
            size_bytes=export_rec.size_bytes,
        )
    finally:
        if not lease_transferred:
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
