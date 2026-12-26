"""V1 document detection, scanning, enhancement, and export endpoints.

Covers SRS v1.3 API-07, API-08, API-09, API-19, and API-20.
Reuses Phase 4 session operation leases, atomic storage, path confinement,
and _LeaseReleasingFileResponse.
"""

from __future__ import annotations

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
from app.detection import get_active_detector
from app.enhancement import EnhancementParams, enhance_document
from app.export import export_document
from app.models.schemas import (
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

router = APIRouter(prefix="/sessions", tags=["Scanning"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]

_WARPED_FILE = "warped.png"
_WARPED_PREVIEW_FILE = "warped_preview.jpg"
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
) -> DetectResponse:
    """Run provisional classical V1 boundary detection (SRS v1.3 API-07, F10–F22)."""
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
            bgr = _load_bgr_image(src_path)
            detector = get_active_detector(
                working_max_dim=settings.detection_working_max_dim
            )
            result = detector.detect(bgr)
            return DetectResponse(
                corners=result.to_corner_list(),
                confidence=result.confidence,
                auto_detected=result.auto_detected,
                is_clipped=result.is_clipped,
                pipeline_id=result.pipeline_id,
                pipeline_version=result.pipeline_version,
                is_provisional=result.is_provisional,
                failure_reason=result.failure_reason,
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
    """Warp full-res original via 4-point homography (API-08, F23–F25, F28, F30–F31)."""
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
        image = await manager.get_image_record_locked(session, image_id)
        src_path = resolve_confined_path(session.uploads_dir, image.filename)
        if not src_path.is_file():
            raise NotFoundError(
                message="Stored image file is missing.",
                code="image_not_found",
            )
        cache_dir = _image_cache_dir(session.work_dir, image_id)

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        def _run_scan() -> tuple[int, int, list[list[float]], bool]:
            original = _load_bgr_image(src_path)
            if req_body.corners is not None:
                corners = req_body.corners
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

            warp = scan_from_original(
                original,
                corners,
                assume_ordered=assume_ordered,
                trim_margin_px=req_body.trim_margin_px,
                max_pixels=settings.max_warp_pixels,
                max_dimension=settings.max_warp_dimension,
            )

            ensure_secure_directory(
                cache_dir, enforce_windows_acl=settings.enforce_windows_acl
            )
            warped_png = encode_lossless_png(warp.image)
            preview_jpg = encode_preview_jpeg(
                warp.image,
                max_dim=settings.preview_max_dim,
                quality=settings.preview_jpeg_quality,
            )

            # Invalidate stale enhanced cache BEFORE overwriting warped artifacts
            # so a mid-write failure cannot expose stale outputs (L-S2-02).
            for stale_name in (_ENHANCED_FILE, _ENHANCED_PREVIEW_FILE):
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

            ordered_list = [[round(x, 2), round(y, 2)] for x, y in warp.ordered_corners]
            return warp.width, warp.height, ordered_list, auto_detected

        try:
            (
                out_w,
                out_h,
                ordered_corners,
                auto_detected,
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

        scan_id = uuid.uuid4()
        await manager.update_image_scan_state(
            session,
            image_id,
            scan_id=scan_id,
            warped_width=out_w,
            warped_height=out_h,
            auto_detected=auto_detected,
            has_warped=True,
            has_enhanced=False,
        )

        return ScanResponse(
            scan_id=scan_id,
            width=out_w,
            height=out_h,
            preview_url=(
                f"{settings.api_v1_prefix}/sessions/{session_id}/images/{image_id}"
                "?variant=warped_preview"
            ),
            ordered_corners=ordered_corners,
            auto_detected=auto_detected,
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
    """Apply V1 enhancement to cached warped scan (API-09, F32–F34, F36–F38, F42)."""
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
        )

        def _run_enhance() -> None:
            warped = _load_bgr_image(warped_path)
            enhanced = enhance_document(warped, params)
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

        await _run_thread_holding_lease(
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
            },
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
