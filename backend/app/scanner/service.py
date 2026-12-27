"""Scan preview generation and non-destructive rescan helpers (F26–F31, F52)."""

from __future__ import annotations

import cv2
import numpy as np

from app.detection.geometry import CornerTuple
from app.scanner.homography import (
    AspectMode,
    WarpResult,
    apply_rotation,
    estimate_residual_skew_deg,
    validate_rotation_deg,
    warp_document_full_res,
)

_AUTO_ALIGN_MIN_CONFIDENCE = 0.35
_AUTO_ALIGN_MIN_ANGLE_DEG = 0.15
_AUTO_ALIGN_MAX_ANGLE_DEG = 5.0


def build_preview_image(image: np.ndarray, *, max_dim: int = 1600) -> np.ndarray:
    """Create a bounded screen-sized copy for fast UI preview rendering (F30)."""
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("Preview input image must be non-empty.")
    h, w = image.shape[:2]
    long_edge = max(h, w)
    if long_edge <= max_dim:
        return image
    scale = float(max_dim) / float(long_edge)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)


def _composite_bgra_white(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[:, :, 3:4].astype(np.float32) / 255.0
        bgr = image[:, :, :3].astype(np.float32)
        composited = bgr * alpha + 255.0 * (1.0 - alpha)
        return np.ascontiguousarray(
            np.clip(np.round(composited), 0, 255).astype(np.uint8)
        )
    return image


def encode_preview_jpeg(
    image: np.ndarray, *, max_dim: int = 1600, quality: int = 85
) -> bytes:
    """Encode a fast screen-sized JPEG preview buffer in memory (F30).

    Transparent 4-channel BGRA inputs are composited onto white before encoding.
    """
    preview = _composite_bgra_white(build_preview_image(image, max_dim=max_dim))
    ok, encoded = cv2.imencode(
        ".jpg",
        preview,
        [int(cv2.IMWRITE_JPEG_QUALITY), int(max(10, min(100, quality)))],
    )
    if not ok:
        raise RuntimeError("Failed to encode scan preview image.")
    return encoded.tobytes()


def encode_lossless_png(image: np.ndarray, *, compression: int = 3) -> bytes:
    """Encode a lossless PNG buffer suitable for internal cache storage (ARCH-06)."""
    ok, encoded = cv2.imencode(
        ".png",
        image,
        [int(cv2.IMWRITE_PNG_COMPRESSION), int(max(0, min(9, compression)))],
    )
    if not ok:
        raise RuntimeError("Failed to encode cached PNG image.")
    return encoded.tobytes()


def _scale_source_for_preview(
    original_image: np.ndarray,
    corners: CornerTuple | list[list[float]] | list[tuple[float, float]],
    *,
    max_dim: int,
) -> tuple[np.ndarray, list[tuple[float, float]]]:
    h, w = original_image.shape[:2]
    long_edge = max(h, w)
    if long_edge <= max_dim:
        return original_image, [(float(p[0]), float(p[1])) for p in corners]
    scale = float(max_dim) / float(long_edge)
    new_w = max(2, int(round(w * scale)))
    new_h = max(2, int(round(h * scale)))
    sx = float(new_w) / float(w)
    sy = float(new_h) / float(h)
    resized = cv2.resize(original_image, (new_w, new_h), interpolation=cv2.INTER_AREA)
    scaled_corners = [(float(p[0]) * sx, float(p[1]) * sy) for p in corners]
    return resized, scaled_corners


def scan_from_original(
    original_image: np.ndarray,
    corners: CornerTuple | list[list[float]] | list[tuple[float, float]],
    *,
    assume_ordered: bool = False,
    aspect_mode: AspectMode = "auto",
    rotation_deg: float = 0.0,
    auto_align: bool = False,
    preview_only: bool = False,
    preview_max_dim: int = 1600,
    trim_margin_px: int = 0,
    max_pixels: int = 40_000_000,
    max_dimension: int = 12_000,
) -> WarpResult:
    """Run a non-destructive scan without mutating source (F26–F29, F31, F52–F54).

    When ``preview_only=True``, scales a working copy of ``original_image`` and
    corners to ``preview_max_dim`` for fast interactive preview while keeping
    ``ordered_corners`` reported in original full-resolution pixel coordinates.
    When ``preview_only=False`` (default), warps full-resolution source pixels
    directly (F28).
    """
    validated_rot = validate_rotation_deg(rotation_deg)

    if preview_only:
        src_h, src_w = original_image.shape[:2]
        src_img, work_corners = _scale_source_for_preview(
            original_image, corners, max_dim=preview_max_dim
        )
        w_h, w_w = src_img.shape[:2]
        inv_sx = float(src_w) / float(w_w)
        inv_sy = float(src_h) / float(w_h)
        warp = warp_document_full_res(
            src_img,
            work_corners,
            assume_ordered=assume_ordered,
            aspect_mode=aspect_mode,
            trim_margin_px=trim_margin_px,
            max_pixels=max_pixels,
            max_dimension=min(max_dimension, preview_max_dim),
            interpolation=cv2.INTER_LINEAR,
        )
        out_corners = tuple((x * inv_sx, y * inv_sy) for x, y in warp.ordered_corners)  # type: ignore[assignment]
    else:
        warp = warp_document_full_res(
            original_image,
            corners,
            assume_ordered=assume_ordered,
            aspect_mode=aspect_mode,
            trim_margin_px=trim_margin_px,
            max_pixels=max_pixels,
            max_dimension=max_dimension,
        )
        out_corners = warp.ordered_corners

    img = warp.image
    if abs(validated_rot) >= 1e-6:
        img = apply_rotation(img, validated_rot)

    deskew_angle = 0.0
    if auto_align:
        est_angle, confidence = estimate_residual_skew_deg(
            img, max_skew_deg=_AUTO_ALIGN_MAX_ANGLE_DEG
        )
        if (
            confidence >= _AUTO_ALIGN_MIN_CONFIDENCE
            and _AUTO_ALIGN_MIN_ANGLE_DEG <= abs(est_angle) <= _AUTO_ALIGN_MAX_ANGLE_DEG
        ):
            img = apply_rotation(img, est_angle)
            deskew_angle = est_angle

    out_h, out_w = img.shape[:2]
    return WarpResult(
        image=np.ascontiguousarray(img),
        homography=warp.homography,
        width=out_w,
        height=out_h,
        ordered_corners=out_corners,
        applied_rotation_deg=validated_rot,
        deskew_angle_deg=deskew_angle,
    )
