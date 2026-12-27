"""Unit tests for V1 basic image enhancement (F32–F34, F36–F38, F42)."""

from __future__ import annotations

import numpy as np
import pytest

from app.enhancement import (
    EnhancementParams,
    apply_adaptive_threshold,
    apply_brightness_contrast,
    apply_clahe,
    apply_colour_mode,
    apply_noise_reduction,
    apply_otsu_threshold,
    apply_shadow_correction,
    apply_sharpening,
    enhance_document,
    resolve_adaptive_block_size,
)


def _sample_colour_doc() -> np.ndarray:
    img = np.full((200, 160, 3), 215, dtype=np.uint8)
    # Dark text block.
    img[30:60, 20:140] = (40, 40, 40)
    # Red ink stamp (BGR).
    img[110:150, 90:130] = (30, 30, 210)
    return img


def test_original_mode_exact_passthrough() -> None:
    """F32: Original mode returns exact pixel values unmodified."""
    src = _sample_colour_doc()
    out = enhance_document(src, EnhancementParams(mode="original"))
    assert np.array_equal(out, src)
    assert out is not src


def test_colour_mode_preserves_chroma_and_handles_grayscale() -> None:
    """F33: Colour mode keeps stamps distinct and handles grayscale input."""
    src = _sample_colour_doc()
    out = enhance_document(src, EnhancementParams(mode="colour"))
    assert out.shape == src.shape
    assert out.dtype == np.uint8
    # Red channel remains strongly dominant over blue/green inside the stamp region.
    stamp = out[115:145, 95:125]
    assert float(np.mean(stamp[:, :, 2])) > float(np.mean(stamp[:, :, 0])) + 50.0

    gray = np.full((80, 60), 140, dtype=np.uint8)
    out_gray = enhance_document(gray, EnhancementParams(mode="colour"))
    assert out_gray.shape == (80, 60, 3)


def test_grayscale_mode_single_channel_u8() -> None:
    """F34: Grayscale returns contiguous 2D uint8 and handles 2D input."""
    src = _sample_colour_doc()
    out = enhance_document(src, EnhancementParams(mode="grayscale"))
    assert out.ndim == 2
    assert out.dtype == np.uint8
    assert out.flags.c_contiguous

    out_again = enhance_document(out, EnhancementParams(mode="grayscale"))
    assert np.array_equal(out, out_again)


def test_otsu_binary_output_and_flat_image_safety() -> None:
    """F36: Otsu produces strictly {0, 255} and handles flat blank images safely."""
    src = _sample_colour_doc()
    out = enhance_document(src, EnhancementParams(mode="otsu"))
    assert out.ndim == 2
    assert set(np.unique(out).tolist()).issubset({0, 255})

    flat_white = np.full((50, 50), 255, dtype=np.uint8)
    flat_black = np.zeros((50, 50), dtype=np.uint8)
    assert np.all(apply_otsu_threshold(flat_white) == 255)
    assert np.all(apply_otsu_threshold(flat_black) == 0)


def test_brightness_contrast_no_uint8_wraparound() -> None:
    """F37 & F38: Extreme brightness/contrast clip cleanly to [0, 255]."""
    img = np.array([[0, 128, 255]], dtype=np.uint8)
    bright = apply_brightness_contrast(img, brightness=100.0, contrast=1.0)
    assert int(bright[0, 2]) == 255
    assert int(bright[0, 0]) == 100

    dark = apply_brightness_contrast(img, brightness=-100.0, contrast=1.0)
    assert int(dark[0, 0]) == 0
    assert int(dark[0, 2]) == 155

    high_c = apply_brightness_contrast(img, brightness=0.0, contrast=2.5)
    assert int(high_c[0, 0]) == 0
    assert int(high_c[0, 2]) == 255


def test_sharpening_and_parameter_validation() -> None:
    """F42: Sharpening works cleanly and out-of-range raises ValueError."""
    src = _sample_colour_doc()
    sharp = enhance_document(src, EnhancementParams(mode="original", sharpen=1.2))
    assert sharp.shape == src.shape
    assert sharp.dtype == np.uint8

    with pytest.raises(ValueError):
        EnhancementParams(mode="invalid_mode")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        EnhancementParams(brightness=150.0)
    with pytest.raises(ValueError):
        EnhancementParams(contrast=0.1)
    with pytest.raises(ValueError):
        EnhancementParams(sharpen=5.0)


def test_enhancement_rejects_booleans_and_direct_helper_bad_inputs() -> None:
    """L-04: Reject bools for numeric params and validate inputs on direct helpers."""
    with pytest.raises(ValueError):
        EnhancementParams(brightness=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        EnhancementParams(contrast=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        EnhancementParams(sharpen=False)  # type: ignore[arg-type]

    float_img = np.zeros((16, 16, 3), dtype=np.float32)
    with pytest.raises(ValueError):
        apply_colour_mode(float_img)
    with pytest.raises(ValueError):
        apply_otsu_threshold(float_img)
    with pytest.raises(ValueError):
        apply_brightness_contrast(float_img, brightness=10.0, contrast=1.0)
    with pytest.raises(ValueError):
        apply_sharpening(float_img, strength=0.5)

    u8_img = np.zeros((16, 16, 3), dtype=np.uint8)
    with pytest.raises(ValueError):
        apply_brightness_contrast(u8_img, brightness=True, contrast=1.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        apply_sharpening(u8_img, strength=True)  # type: ignore[arg-type]


def test_adaptive_threshold_shadow_and_flat_safety() -> None:
    """F35: Adaptive threshold produces {0,255} with odd scaled block size."""
    assert resolve_adaptive_block_size((1200, 900)) % 2 == 1
    assert resolve_adaptive_block_size((40, 40)) >= 3

    # Gradient shadow across page with dark text stripes.
    h, w = 240, 320
    gradient = np.tile(np.linspace(90, 240, w, dtype=np.uint8), (h, 1))
    gradient[60:72, 40:280] = 25
    gradient[140:152, 40:280] = 25
    out = apply_adaptive_threshold(gradient)
    assert out.shape == (h, w)
    assert set(np.unique(out).tolist()).issubset({0, 255})
    # Text remains black (0) on white paper (255) on both shadowed & bright sides.
    assert int(out[66, 60]) == 0
    assert int(out[66, 260]) == 0
    assert int(out[100, 60]) == 255

    # Even block_size rejected.
    with pytest.raises(ValueError):
        EnhancementParams(mode="adaptive_threshold", adaptive_block_size=12)
    # Flat blank image stays safe.
    flat = np.full((64, 64), 255, dtype=np.uint8)
    assert np.all(apply_adaptive_threshold(flat) == 255)


def test_clahe_preserves_colour_and_bounds_clip_limit() -> None:
    """F39: CLAHE enhances faint contrast while preserving stamp chroma."""
    src = _sample_colour_doc()
    out = apply_clahe(src, clip_limit=2.0)
    assert out.shape == src.shape
    stamp = out[115:145, 95:125]
    assert float(np.mean(stamp[:, :, 2])) > float(np.mean(stamp[:, :, 0])) + 50.0

    with pytest.raises(ValueError):
        apply_clahe(src, clip_limit=8.0)


def test_shadow_correction_equalizes_gradient_and_handles_black() -> None:
    """F40: Shadow correction reduces gradient spread and guards div-by-zero."""
    h, w = 200, 240
    grad = np.tile(np.linspace(80, 235, w, dtype=np.uint8), (h, 1))
    bgr = np.stack([grad, grad, grad], axis=-1)
    corrected = apply_shadow_correction(bgr)
    left_mean = float(np.mean(corrected[:, 20:50]))
    right_mean = float(np.mean(corrected[:, 190:220]))
    assert abs(right_mean - left_mean) < 35.0

    all_black = np.zeros((40, 40, 3), dtype=np.uint8)
    out_black = apply_shadow_correction(all_black)
    assert out_black.dtype == np.uint8 and np.all(np.isfinite(out_black))


def test_noise_reduction_despeckles_binary_and_preserves_text() -> None:
    """F41: Removes isolated 1px speckles while keeping larger character strokes."""
    binary = np.full((80, 80), 255, dtype=np.uint8)
    binary[10, 10] = 0  # 1-px speckle
    binary[30:38, 20:28] = 0  # solid 8x8 glyph block
    cleaned = apply_noise_reduction(binary, strength=0.6)
    assert int(cleaned[10, 10]) == 255
    assert int(cleaned[34, 24]) == 0


def test_custom_enhancement_deterministic_pipeline() -> None:
    """F44: Combined custom enhancement pipeline executes deterministically."""
    src = _sample_colour_doc()
    params = EnhancementParams(
        mode="colour",
        shadow=True,
        clahe=True,
        clahe_clip_limit=2.0,
        brightness=5.0,
        contrast=1.1,
        denoise=0.3,
        sharpen=0.4,
    )
    out1 = enhance_document(src, params)
    out2 = enhance_document(src, params)
    assert np.array_equal(out1, out2)
    assert out1.shape == src.shape
