"""Unit tests for V1 basic image enhancement (F32–F34, F36–F38, F42)."""

from __future__ import annotations

import numpy as np
import pytest

from app.enhancement import (
    EnhancementParams,
    apply_brightness_contrast,
    apply_colour_mode,
    apply_otsu_threshold,
    apply_sharpening,
    enhance_document,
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
        EnhancementParams(mode="clahe")  # type: ignore[arg-type]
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
