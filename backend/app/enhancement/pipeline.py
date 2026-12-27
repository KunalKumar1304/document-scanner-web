"""Document image enhancement pipeline (F32–F42, F44).

Implements V1 core modes plus Phase 7 Stage 1 classical enhancements:
- F35 Adaptive Threshold (odd resolution-scaled block size >= 3)
- F39 CLAHE (colour-preserving L* or grayscale luminance)
- F40 Shadow Correction (background illumination estimation & division)
- F41 Noise Reduction (bounded bilateral / binary speckle removal)
- F44 Custom Enhancement (deterministic canonical stage order)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np

EnhanceMode = Literal[
    "original",
    "colour",
    "grayscale",
    "otsu",
    "adaptive_threshold",
]

VALID_ENHANCE_MODES: frozenset[str] = frozenset(
    {"original", "colour", "grayscale", "otsu", "adaptive_threshold"}
)
BRIGHTNESS_MIN = -100.0
BRIGHTNESS_MAX = 100.0
CONTRAST_MIN = 0.5
CONTRAST_MAX = 2.5
SHARPEN_MIN = 0.0
SHARPEN_MAX = 2.0
CLAHE_CLIP_MIN = 1.0
CLAHE_CLIP_MAX = 4.0
DENOISE_MIN = 0.0
DENOISE_MAX = 1.0
ADAPTIVE_BLOCK_MIN = 3
ADAPTIVE_BLOCK_MAX = 255
ADAPTIVE_C_MIN = -50.0
ADAPTIVE_C_MAX = 50.0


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


def _validate_adaptive_block_size(block_size: int | None) -> None:
    if block_size is None:
        return
    if isinstance(block_size, bool) or not isinstance(block_size, int):
        raise ValueError("adaptive_block_size must be an odd integer >= 3 or None.")
    if block_size < ADAPTIVE_BLOCK_MIN or block_size > ADAPTIVE_BLOCK_MAX:
        raise ValueError(
            f"adaptive_block_size must be in "
            f"[{ADAPTIVE_BLOCK_MIN}, {ADAPTIVE_BLOCK_MAX}], got {block_size}."
        )
    if block_size % 2 == 0:
        raise ValueError(f"adaptive_block_size must be odd, got {block_size}.")


@dataclass(frozen=True)
class EnhancementParams:
    """Validated enhancement parameters (V1 + Phase 7 Stage 1)."""

    mode: EnhanceMode = "original"
    brightness: float = 0.0
    contrast: float = 1.0
    sharpen: float = 0.0
    clahe: bool = False
    clahe_clip_limit: float = 2.0
    shadow: bool = False
    denoise: float = 0.0
    adaptive_block_size: int | None = None
    adaptive_c: float = 10.0

    def __post_init__(self) -> None:
        if self.mode not in VALID_ENHANCE_MODES:
            raise ValueError(f"Unsupported enhancement mode: {self.mode!r}")
        _validate_numeric_range(
            "brightness", self.brightness, BRIGHTNESS_MIN, BRIGHTNESS_MAX
        )
        _validate_numeric_range("contrast", self.contrast, CONTRAST_MIN, CONTRAST_MAX)
        _validate_numeric_range("sharpen", self.sharpen, SHARPEN_MIN, SHARPEN_MAX)
        if not isinstance(self.clahe, bool):
            raise ValueError("clahe must be a boolean.")
        if not isinstance(self.shadow, bool):
            raise ValueError("shadow must be a boolean.")
        _validate_numeric_range(
            "clahe_clip_limit", self.clahe_clip_limit, CLAHE_CLIP_MIN, CLAHE_CLIP_MAX
        )
        _validate_numeric_range("denoise", self.denoise, DENOISE_MIN, DENOISE_MAX)
        _validate_adaptive_block_size(self.adaptive_block_size)
        _validate_numeric_range(
            "adaptive_c", self.adaptive_c, ADAPTIVE_C_MIN, ADAPTIVE_C_MAX
        )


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


def resolve_adaptive_block_size(image_shape: tuple[int, ...]) -> int:
    """Compute odd resolution-scaled adaptive neighborhood block size (F35)."""
    h, w = image_shape[:2]
    scaled = int(round(min(h, w) / 12.0))
    scaled = max(11, min(71, scaled))
    if scaled % 2 == 0:
        scaled += 1
    return max(ADAPTIVE_BLOCK_MIN, min(ADAPTIVE_BLOCK_MAX, scaled))


def apply_adaptive_threshold(
    image: np.ndarray,
    *,
    block_size: int | None = None,
    c: float = 10.0,
) -> np.ndarray:
    """Local adaptive Gaussian binarization producing {0, 255} output (F35)."""
    _validate_adaptive_block_size(block_size)
    _validate_numeric_range("adaptive_c", c, ADAPTIVE_C_MIN, ADAPTIVE_C_MAX)
    gray = _to_grayscale_u8(_ensure_uint8(image))
    if float(np.std(gray)) < 1e-6:
        val = 255 if int(gray[0, 0]) >= 128 else 0
        return np.full_like(gray, val, dtype=np.uint8)
    ksize = (
        resolve_adaptive_block_size(gray.shape) if block_size is None else block_size
    )
    binary = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY,
        ksize,
        float(c),
    )
    return np.ascontiguousarray(binary)


def apply_clahe(
    image: np.ndarray,
    *,
    clip_limit: float = 2.0,
    tile_grid_size: tuple[int, int] = (8, 8),
) -> np.ndarray:
    """Apply bounded CLAHE on L* (colour-preserving) or grayscale channel (F39)."""
    src = _ensure_uint8(image)
    _validate_numeric_range(
        "clahe_clip_limit", clip_limit, CLAHE_CLIP_MIN, CLAHE_CLIP_MAX
    )
    clahe_op = cv2.createCLAHE(clipLimit=float(clip_limit), tileGridSize=tile_grid_size)
    if src.ndim == 2:
        return np.ascontiguousarray(clahe_op.apply(src))
    bgr = _strip_alpha_to_bgr(src)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    l_eq = clahe_op.apply(l_chan)
    merged = cv2.merge((l_eq, a_chan, b_chan))
    return np.ascontiguousarray(cv2.cvtColor(merged, cv2.COLOR_LAB2BGR))


def apply_shadow_correction(image: np.ndarray) -> np.ndarray:
    """Remove uneven illumination/cast shadows via background division (F40)."""
    src = _ensure_uint8(image)
    h, w = src.shape[:2]
    # Scale closing kernel to image size while keeping CPU runtime bounded.
    ksize = max(15, min(51, (min(h, w) // 20) | 1))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    eps = 1.0

    def _normalize_luminance(lum: np.ndarray) -> np.ndarray:
        bg = cv2.morphologyEx(lum, cv2.MORPH_CLOSE, kernel)
        bg = cv2.medianBlur(bg, 15 if min(h, w) >= 30 else 5)
        bg_f = bg.astype(np.float32) + eps
        norm = (lum.astype(np.float32) / bg_f) * 255.0
        return np.clip(np.round(norm), 0, 255).astype(np.uint8)

    if src.ndim == 2:
        return np.ascontiguousarray(_normalize_luminance(src))

    bgr = _strip_alpha_to_bgr(src)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)
    l_corr = _normalize_luminance(l_chan)
    merged = cv2.merge((l_corr, a_chan, b_chan))
    return np.ascontiguousarray(cv2.cvtColor(merged, cv2.COLOR_LAB2BGR))


def _is_binary_u8(image: np.ndarray) -> bool:
    if image.ndim != 2:
        return False
    unique_vals = np.unique(image)
    return unique_vals.size <= 2 and bool(
        np.all((unique_vals == 0) | (unique_vals == 255))
    )


def apply_noise_reduction(image: np.ndarray, *, strength: float = 0.0) -> np.ndarray:
    """Suppress sensor grain or isolated 1-2 px binary speckles (F41)."""
    src = _ensure_uint8(image)
    _validate_numeric_range("denoise", strength, DENOISE_MIN, DENOISE_MAX)
    if strength <= 1e-9:
        return src

    if _is_binary_u8(src):
        # Remove tiny isolated dark speckles on white paper while preserving text.
        inv = cv2.bitwise_not(src)
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
            inv, connectivity=8
        )
        max_speckle_area = 1 if strength < 0.5 else 2
        cleaned = inv.copy()
        for label_id in range(1, num_labels):
            if int(stats[label_id, cv2.CC_STAT_AREA]) <= max_speckle_area:
                cleaned[labels == label_id] = 0
        return np.ascontiguousarray(cv2.bitwise_not(cleaned))

    bgr_or_gray = _strip_alpha_to_bgr(src) if src.ndim == 3 else src
    sigma = 20.0 + 55.0 * float(strength)
    filtered = cv2.bilateralFilter(bgr_or_gray, d=5, sigmaColor=sigma, sigmaSpace=sigma)
    return np.ascontiguousarray(filtered)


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
    """Apply the canonical enhancement pipeline without mutating input (F32–F44).

    Deterministic stage order:
      1. shadow correction (F40)
      2. CLAHE local contrast equalization (F39)
      3. mode (original | colour | grayscale | otsu | adaptive_threshold)
      4. brightness / contrast (re-binarize for binary modes)
      5. noise reduction (F41)
      6. unsharp sharpening (tonal modes only, F42)
    """
    src = _ensure_uint8(image)
    out = np.ascontiguousarray(src.copy())

    # 1. Shadow correction (F40).
    if params.shadow:
        out = apply_shadow_correction(out)

    # 2. CLAHE local contrast enhancement (F39).
    if params.clahe:
        out = apply_clahe(out, clip_limit=params.clahe_clip_limit)

    # 3. Primary enhancement mode.
    if params.mode == "original":
        pass
    elif params.mode == "colour":
        out = apply_colour_mode(out)
    elif params.mode == "grayscale":
        out = _to_grayscale_u8(out)
    elif params.mode == "otsu":
        out = apply_otsu_threshold(out)
    elif params.mode == "adaptive_threshold":
        out = apply_adaptive_threshold(
            out,
            block_size=params.adaptive_block_size,
            c=params.adaptive_c,
        )
    else:  # pragma: no cover - guarded by EnhancementParams.__post_init__
        raise ValueError(f"Unsupported enhancement mode: {params.mode!r}")

    # 4. Brightness/contrast; for binary modes re-binarize after adjustment.
    is_binary_mode = params.mode in ("otsu", "adaptive_threshold")
    if abs(params.brightness) >= 1e-9 or abs(params.contrast - 1.0) >= 1e-9:
        out = apply_brightness_contrast(
            out,
            brightness=params.brightness,
            contrast=params.contrast,
        )
        if params.mode == "otsu":
            out = apply_otsu_threshold(out)
        elif params.mode == "adaptive_threshold":
            out = apply_adaptive_threshold(
                out,
                block_size=params.adaptive_block_size,
                c=params.adaptive_c,
            )

    # 5. Noise reduction (F41).
    if params.denoise > 1e-9:
        out = apply_noise_reduction(out, strength=params.denoise)

    # 6. Unsharp sharpening for tonal modes (F42).
    if params.sharpen > 1e-9 and not is_binary_mode:
        out = apply_sharpening(out, strength=params.sharpen)

    return np.ascontiguousarray(out)
