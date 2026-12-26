"""Basic V1 image enhancement pipeline (F32–F34, F36–F38, F42).

Explicitly excludes Phase 7 advanced enhancement (F35 Adaptive Threshold,
F39 CLAHE, F40 Shadow Correction, F41 Noise Reduction, F43–F44 Comparison).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np

EnhanceMode = Literal["original", "colour", "grayscale", "otsu"]

VALID_ENHANCE_MODES: frozenset[str] = frozenset(
    {"original", "colour", "grayscale", "otsu"}
)
BRIGHTNESS_MIN = -100.0
BRIGHTNESS_MAX = 100.0
CONTRAST_MIN = 0.5
CONTRAST_MAX = 2.5
SHARPEN_MIN = 0.0
SHARPEN_MAX = 2.0


def _validate_numeric_range(
    name: str,
    value: float,
    min_val: float,
    max_val: float,
) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number, not {type(value).__name__}.")
    if not (math.isfinite(value) and min_val <= float(value) <= max_val):
        raise ValueError(f"{name} must be in [{min_val}, {max_val}], got {value}.")


@dataclass(frozen=True)
class EnhancementParams:
    """Validated V1 enhancement parameters."""

    mode: EnhanceMode = "original"
    brightness: float = 0.0
    contrast: float = 1.0
    sharpen: float = 0.0

    def __post_init__(self) -> None:
        if self.mode not in VALID_ENHANCE_MODES:
            raise ValueError(f"Unsupported enhancement mode: {self.mode!r}")
        _validate_numeric_range(
            "brightness", self.brightness, BRIGHTNESS_MIN, BRIGHTNESS_MAX
        )
        _validate_numeric_range("contrast", self.contrast, CONTRAST_MIN, CONTRAST_MAX)
        _validate_numeric_range("sharpen", self.sharpen, SHARPEN_MIN, SHARPEN_MAX)


def _ensure_uint8(image: np.ndarray) -> np.ndarray:
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("Input image must be a non-empty NumPy array.")
    if image.dtype != np.uint8:
        raise ValueError(f"Expected uint8 image buffer, got {image.dtype}.")
    if image.ndim not in (2, 3):
        raise ValueError(f"Unsupported image dimensions: {image.ndim}.")
    if image.ndim == 3 and image.shape[2] not in (3, 4):
        raise ValueError(f"Unsupported channel count: {image.shape[2]}.")
    return image


def _strip_alpha_to_bgr(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[:, :, 3:4].astype(np.float32) / 255.0
        rgb = image[:, :, :3].astype(np.float32)
        composited = rgb * alpha + 255.0 * (1.0 - alpha)
        return np.clip(np.round(composited), 0, 255).astype(np.uint8)
    return image


def _to_grayscale_u8(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return np.ascontiguousarray(image.copy())
    bgr = _strip_alpha_to_bgr(image)
    return np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))


def apply_colour_mode(image: np.ndarray) -> np.ndarray:
    """Colour-preserving luminance enhancement in LAB space (F33)."""
    image = _ensure_uint8(image)
    if image.ndim == 2:
        bgr = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    else:
        bgr = _strip_alpha_to_bgr(image)

    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)

    # Mild percentile stretch on L* to brighten paper while preserving ink/stamp chroma.
    low, high = np.percentile(l_chan, (1.0, 99.0))
    if float(high - low) > 10.0:
        l_float = (l_chan.astype(np.float32) - float(low)) * (
            250.0 / float(high - low)
        ) + 5.0
        l_enhanced = np.clip(np.round(l_float), 0, 255).astype(np.uint8)
    else:
        l_enhanced = l_chan

    merged = cv2.merge((l_enhanced, a_chan, b_chan))
    return np.ascontiguousarray(cv2.cvtColor(merged, cv2.COLOR_LAB2BGR))


def apply_otsu_threshold(image: np.ndarray) -> np.ndarray:
    """Global Otsu binarization producing pure {0, 255} output (F36)."""
    gray = _to_grayscale_u8(_ensure_uint8(image))
    # Safe handling for completely flat/constant-intensity blank images.
    if float(np.std(gray)) < 1e-6:
        val = 255 if int(gray[0, 0]) >= 128 else 0
        return np.full_like(gray, val, dtype=np.uint8)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return np.ascontiguousarray(binary)


def apply_brightness_contrast(
    image: np.ndarray,
    *,
    brightness: float = 0.0,
    contrast: float = 1.0,
) -> np.ndarray:
    """Apply bounded brightness and midpoint contrast without wraparound (F37–F38)."""
    image = _ensure_uint8(image)
    _validate_numeric_range("brightness", brightness, BRIGHTNESS_MIN, BRIGHTNESS_MAX)
    _validate_numeric_range("contrast", contrast, CONTRAST_MIN, CONTRAST_MAX)
    if abs(brightness) < 1e-9 and abs(contrast - 1.0) < 1e-9:
        return image
    arr = image.astype(np.float32)
    adjusted = (arr - 127.5) * float(contrast) + 127.5 + float(brightness)
    return np.ascontiguousarray(np.clip(np.round(adjusted), 0, 255).astype(np.uint8))


def apply_sharpening(image: np.ndarray, *, strength: float = 0.0) -> np.ndarray:
    """Apply bounded unsharp masking to sharpen character edges (F42)."""
    image = _ensure_uint8(image)
    _validate_numeric_range("strength", strength, SHARPEN_MIN, SHARPEN_MAX)
    if strength <= 1e-9:
        return image
    blurred = cv2.GaussianBlur(image, (0, 0), sigmaX=1.2, sigmaY=1.2)
    sharpened = image.astype(np.float32) + float(strength) * (
        image.astype(np.float32) - blurred.astype(np.float32)
    )
    return np.ascontiguousarray(np.clip(np.round(sharpened), 0, 255).astype(np.uint8))


def enhance_document(image: np.ndarray, params: EnhancementParams) -> np.ndarray:
    """Apply the V1 enhancement pipeline without mutating the input buffer."""
    src = _ensure_uint8(image)

    # F32: Original mode passthrough when no tonal/sharpening adjustments requested.
    if params.mode == "original":
        out = np.ascontiguousarray(src.copy())
    elif params.mode == "colour":
        out = apply_colour_mode(src)
    elif params.mode == "grayscale":
        out = _to_grayscale_u8(src)
    elif params.mode == "otsu":
        out = apply_otsu_threshold(src)
    else:  # pragma: no cover - guarded by EnhancementParams.__post_init__
        raise ValueError(f"Unsupported enhancement mode: {params.mode!r}")

    # Apply brightness/contrast/sharpen for tonal modes; for Otsu only re-binarize
    # if user explicitly adjusted brightness/contrast.
    if abs(params.brightness) >= 1e-9 or abs(params.contrast - 1.0) >= 1e-9:
        out = apply_brightness_contrast(
            out,
            brightness=params.brightness,
            contrast=params.contrast,
        )
        if params.mode == "otsu":
            out = apply_otsu_threshold(out)

    if params.sharpen > 1e-9 and params.mode != "otsu":
        out = apply_sharpening(out, strength=params.sharpen)

    return np.ascontiguousarray(out)
