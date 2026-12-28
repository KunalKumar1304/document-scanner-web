"""Canonical perceptual luminance conversion for quality assessment (SRS v1.3 §18).

Standardizes all F111–F114 diagnostics on BT.601 luminance ``Y`` in ``[0.0, 255.0]``:
``Y = 0.299 * R + 0.587 * G + 0.114 * B``.

Supported inputs:
- 2D grayscale ``(H, W)`` or 3D single-channel ``(H, W, 1)``
- 3-channel color ``(H, W, 3)`` with explicit ``color_order`` (``"BGR"`` or ``"RGB"``)
- 4-channel color with alpha ``(H, W, 4)`` composited onto white (``255.0``),
  consistent with the existing enhancement and scanner modules; alpha values
  are interpreted on the ``[0, 255]`` scale for both ``uint8`` and float inputs.
- Dtypes: ``uint8``, ``float32``, ``float64`` (float inputs must be finite and
  within ``[0.0, 255.0]`` up to a tiny rounding tolerance).
"""

from __future__ import annotations

from typing import Literal

import cv2
import numpy as np

ColorOrder = Literal["BGR", "RGB"]

BT601_R_WEIGHT = 0.299
BT601_G_WEIGHT = 0.587
BT601_B_WEIGHT = 0.114
LUMINANCE_MIN = 0.0
LUMINANCE_MAX = 255.0

_VALID_COLOR_ORDERS: frozenset[str] = frozenset({"BGR", "RGB"})
_FLOAT_RANGE_TOL = 1e-3


def validate_image_array(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
) -> np.ndarray:
    """Validate image structure, dtype, finiteness, and value range without copying."""
    if color_order not in _VALID_COLOR_ORDERS:
        raise ValueError(
            f"Unsupported color_order {color_order!r}; expected 'BGR' or 'RGB'."
        )
    if image is None or not isinstance(image, np.ndarray):
        raise ValueError("Input image must be a NumPy ndarray.")
    if image.ndim not in (2, 3):
        raise ValueError(
            f"Unsupported image dimensions: expected 2D or 3D array, got {image.ndim}D."
        )
    if image.size == 0 or image.shape[0] < 1 or image.shape[1] < 1:
        raise ValueError("Input image must be non-empty.")
    if image.ndim == 3 and image.shape[2] not in (1, 3, 4):
        raise ValueError(
            f"Unsupported channel count: expected 1, 3, or 4, got {image.shape[2]}."
        )
    if image.dtype not in (np.uint8, np.float32, np.float64):
        raise ValueError(
            f"Unsupported image dtype: {image.dtype}. "
            "Expected uint8, float32, or float64."
        )

    if image.dtype != np.uint8:
        if not bool(np.all(np.isfinite(image))):
            raise ValueError("Input image contains non-finite pixel values.")
        min_val = float(np.min(image))
        max_val = float(np.max(image))
        if (
            min_val < LUMINANCE_MIN - _FLOAT_RANGE_TOL
            or max_val > LUMINANCE_MAX + _FLOAT_RANGE_TOL
        ):
            raise ValueError(
                f"Floating-point image values must lie in [0, 255]; "
                f"got [{min_val}, {max_val}]."
            )
    return image


def _rgb_bt601_float32(
    image: np.ndarray,
    *,
    color_order: ColorOrder,
) -> np.ndarray:
    """Compute BT.601 luminance in float32 using channel views without 3ch copy."""
    if color_order == "BGR":
        b = image[:, :, 0].astype(np.float32, copy=False)
        g = image[:, :, 1].astype(np.float32, copy=False)
        r = image[:, :, 2].astype(np.float32, copy=False)
    else:
        r = image[:, :, 0].astype(np.float32, copy=False)
        g = image[:, :, 1].astype(np.float32, copy=False)
        b = image[:, :, 2].astype(np.float32, copy=False)
    y = np.multiply(r, np.float32(BT601_R_WEIGHT), dtype=np.float32)
    y += np.multiply(g, np.float32(BT601_G_WEIGHT), dtype=np.float32)
    y += np.multiply(b, np.float32(BT601_B_WEIGHT), dtype=np.float32)
    return y


def _alpha_composite_white_float32(
    luma_f32: np.ndarray,
    alpha_channel: np.ndarray,
) -> np.ndarray:
    """Composite luminance onto a white (255.0) background using alpha in [0, 255]."""
    alpha = alpha_channel.astype(np.float32, copy=False) * np.float32(1.0 / 255.0)
    # In-place on our newly allocated luminance buffer to avoid extra copies.
    luma_f32 *= alpha
    luma_f32 += np.float32(255.0) * (np.float32(1.0) - alpha)
    return luma_f32


def _clamp_luminance_float32(y: np.ndarray) -> np.ndarray:
    """Clamp luminance strictly into [0.0, 255.0] in float32 without extra copy."""
    min_val = float(np.min(y))
    max_val = float(np.max(y))
    if min_val >= LUMINANCE_MIN and max_val <= LUMINANCE_MAX:
        return y
    return np.clip(y, np.float32(LUMINANCE_MIN), np.float32(LUMINANCE_MAX))


def to_luminance(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
) -> np.ndarray:
    """Convert an accepted image to canonical 2D ``float32`` luminance ``Y ∈ [0, 255]``.

    Returns the input array (or a zero-copy squeeze view for ``(H, W, 1)``) directly
    when it is already finite ``float32`` strictly within ``[0.0, 255.0]``.
    Never mutates the input array.
    """
    src = validate_image_array(image, color_order=color_order)

    if src.ndim == 2 or (src.ndim == 3 and src.shape[2] == 1):
        gray = src if src.ndim == 2 else src[:, :, 0]
        if gray.dtype == np.float32:
            return _clamp_luminance_float32(gray)
        if gray.dtype == np.uint8:
            return gray.astype(np.float32, copy=False)
        # float64
        out = gray.astype(np.float32, copy=False)
        return _clamp_luminance_float32(out)

    channels = src.shape[2]
    if channels == 3:
        if src.dtype == np.uint8:
            code = cv2.COLOR_BGR2GRAY if color_order == "BGR" else cv2.COLOR_RGB2GRAY
            gray_u8 = cv2.cvtColor(src, code)
            return gray_u8.astype(np.float32, copy=False)
        y = _rgb_bt601_float32(src, color_order=color_order)
        return np.clip(y, np.float32(LUMINANCE_MIN), np.float32(LUMINANCE_MAX), out=y)

    # channels == 4 (BGRA or RGBA): composite onto white background.
    y = _rgb_bt601_float32(src, color_order=color_order)
    _alpha_composite_white_float32(y, src[:, :, 3])
    return np.clip(y, np.float32(LUMINANCE_MIN), np.float32(LUMINANCE_MAX), out=y)


def to_luminance_uint8(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
) -> np.ndarray:
    """Convert an accepted image to canonical 2D ``uint8`` luminance ``Y ∈ [0, 255]``.

    Returns the input array (or a zero-copy view for ``(H, W, 1)``) directly when
    it is already grayscale ``uint8``. Never mutates the input array.
    """
    src = validate_image_array(image, color_order=color_order)

    if src.ndim == 2 or (src.ndim == 3 and src.shape[2] == 1):
        gray = src if src.ndim == 2 else src[:, :, 0]
        if gray.dtype == np.uint8:
            return gray
        return np.clip(np.rint(gray), LUMINANCE_MIN, LUMINANCE_MAX).astype(np.uint8)

    if src.shape[2] == 3 and src.dtype == np.uint8:
        code = cv2.COLOR_BGR2GRAY if color_order == "BGR" else cv2.COLOR_RGB2GRAY
        return cv2.cvtColor(src, code)

    y_f32 = to_luminance(src, color_order=color_order)
    return np.clip(np.rint(y_f32), LUMINANCE_MIN, LUMINANCE_MAX).astype(np.uint8)


def resize_to_max_edge(
    luminance: np.ndarray,
    max_edge: int,
) -> tuple[np.ndarray, float]:
    """Downscale 2D luminance with ``INTER_AREA`` only when longest edge exceeds cap.

    Returns ``(working_luminance, scale_factor)`` where ``scale_factor <= 1.0``.
    Small images are returned without upscaling or copying to avoid synthetic blur.
    """
    h, w = luminance.shape[:2]
    long_edge = max(h, w)
    if long_edge <= max_edge:
        return luminance, 1.0
    scale = float(max_edge) / float(long_edge)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    resized = cv2.resize(luminance, (new_w, new_h), interpolation=cv2.INTER_AREA)
    effective_scale = float(max(new_h, new_w)) / float(long_edge)
    return resized, effective_scale
