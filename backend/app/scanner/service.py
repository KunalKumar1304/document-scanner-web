"""Scan preview generation and non-destructive rescan helpers (F30, F31, ARCH-06)."""

from __future__ import annotations

import cv2
import numpy as np

from app.detection.geometry import CornerTuple
from app.scanner.homography import WarpResult, warp_document_full_res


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


def scan_from_original(
    original_image: np.ndarray,
    corners: CornerTuple | list[list[float]] | list[tuple[float, float]],
    *,
    assume_ordered: bool = False,
    trim_margin_px: int = 0,
    max_pixels: int = 40_000_000,
    max_dimension: int = 12_000,
) -> WarpResult:
    """Run a non-destructive full-res scan without mutating source (F28, F31)."""
    # Pass original_image directly to warpPerspective (read-only) so repeated
    # rescans never accumulate resampling or compression artifacts.
    return warp_document_full_res(
        original_image,
        corners,
        assume_ordered=assume_ordered,
        trim_margin_px=trim_margin_px,
        max_pixels=max_pixels,
        max_dimension=max_dimension,
    )
