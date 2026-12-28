"""Deterministic unit tests for Phase 9 Stage 1 quality primitives (F111–F114)."""

from __future__ import annotations

import ast
import configparser
import dataclasses
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.quality import (
    BT601_B_WEIGHT,
    BT601_G_WEIGHT,
    BT601_R_WEIGHT,
    DEFAULT_CALIBRATION_STATUS,
    QUALITY_PRIMITIVES_VERSION,
    BlurThresholds,
    BrightnessThresholds,
    ContrastThresholds,
    OverexposureThresholds,
    assess_blur,
    assess_brightness,
    assess_contrast,
    assess_overexposure,
    to_luminance,
    to_luminance_uint8,
    validate_image_array,
)


def _make_text_page(
    *,
    height: int = 320,
    width: int = 280,
    bg_level: int = 200,
    ink_level: int = 30,
) -> np.ndarray:
    """Create a deterministic synthetic page with crisp horizontal text bars."""
    img = np.full((height, width), bg_level, dtype=np.uint8)
    for row in range(40, height - 40, 28):
        for col in range(30, width - 35, 18):
            w_bar = 10 if (row + col) % 3 != 0 else 13
            img[row : row + 8, col : min(width - 25, col + w_bar)] = ink_level
    return img


def _make_checkerboard(
    *,
    height: int = 240,
    width: int = 240,
    block: int = 8,
    low: int = 30,
    high: int = 230,
) -> np.ndarray:
    ys = (np.arange(height) // block)[:, None]
    xs = (np.arange(width) // block)[None, :]
    pattern = ((ys + xs) % 2) == 0
    return np.where(pattern, high, low).astype(np.uint8)


# ---------------------------------------------------------------------------
# Canonical Luminance Conversion (SRS v1.3 §18)
# ---------------------------------------------------------------------------


def test_luminance_grayscale_formats_and_zero_copy_fast_paths() -> None:
    gray_u8 = np.array([[0, 64, 128, 255]], dtype=np.uint8)
    y_u8 = to_luminance_uint8(gray_u8)
    assert y_u8 is gray_u8  # Zero-copy for 2D uint8.

    y_f32_from_u8 = to_luminance(gray_u8)
    assert y_f32_from_u8.dtype == np.float32
    assert y_f32_from_u8.shape == (1, 4)
    assert np.array_equal(
        y_f32_from_u8, np.array([[0.0, 64.0, 128.0, 255.0]], dtype=np.float32)
    )

    gray_f32 = np.array([[0.0, 127.5, 255.0]], dtype=np.float32)
    y_f32 = to_luminance(gray_f32)
    assert y_f32 is gray_f32  # Zero-copy for valid 2D float32.

    gray_3d_u8 = gray_u8[:, :, None]
    y_3d_u8 = to_luminance_uint8(gray_3d_u8)
    assert y_3d_u8.shape == (1, 4)
    assert np.shares_memory(y_3d_u8, gray_3d_u8)

    gray_3d_f32 = gray_f32[:, :, None]
    y_3d_f32 = to_luminance(gray_3d_f32)
    assert y_3d_f32.shape == (1, 3)
    assert np.shares_memory(y_3d_f32, gray_3d_f32)

    gray_f64 = np.array([[0.0, 100.25, 255.0]], dtype=np.float64)
    y_from_f64 = to_luminance(gray_f64)
    assert y_from_f64.dtype == np.float32
    assert np.allclose(y_from_f64, gray_f64)


def test_luminance_bgr_rgb_channel_weights_match_bt601() -> None:
    # Single-row image: pure Red, pure Green, pure Blue, White, Black.
    rgb_u8 = np.array(
        [[[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 255], [0, 0, 0]]],
        dtype=np.uint8,
    )
    bgr_u8 = rgb_u8[:, :, ::-1]  # Non-contiguous flipped slice.

    y_rgb = to_luminance(rgb_u8, color_order="RGB")
    y_bgr = to_luminance(bgr_u8, color_order="BGR")
    assert np.array_equal(y_rgb, y_bgr)

    expected_u8 = np.array(
        [
            [
                round(255 * BT601_R_WEIGHT),
                round(255 * BT601_G_WEIGHT),
                round(255 * BT601_B_WEIGHT),
                255,
                0,
            ]
        ],
        dtype=np.float32,
    )
    assert np.allclose(y_rgb, expected_u8, atol=1.0)
    assert np.array_equal(
        y_bgr, to_luminance_uint8(bgr_u8, color_order="BGR").astype(np.float32)
    )

    # Float32 RGB/BGR uses exact BT.601 weights and stays within [0, 255].
    rgb_f32 = rgb_u8.astype(np.float32)
    bgr_f32 = np.ascontiguousarray(rgb_f32[:, :, ::-1])
    y_rgb_f = to_luminance(rgb_f32, color_order="RGB")
    y_bgr_f = to_luminance(bgr_f32, color_order="BGR")
    assert np.allclose(y_rgb_f, y_bgr_f, atol=1e-5)
    assert np.isclose(float(y_rgb_f[0, 0]), 255.0 * BT601_R_WEIGHT, atol=1e-3)
    assert np.isclose(float(y_rgb_f[0, 1]), 255.0 * BT601_G_WEIGHT, atol=1e-3)
    assert np.isclose(float(y_rgb_f[0, 2]), 255.0 * BT601_B_WEIGHT, atol=1e-3)
    assert float(np.min(y_rgb_f)) >= 0.0
    assert float(np.max(y_rgb_f)) <= 255.0


def test_luminance_alpha_compositing_bgra_and_rgba() -> None:
    # Transparent black -> white (255); half-alpha -> midway; opaque red -> BT.601.
    rgba = np.array(
        [[[0, 0, 0, 0], [0, 0, 0, 128], [255, 0, 0, 255], [255, 255, 255, 255]]],
        dtype=np.uint8,
    )
    bgra = rgba[:, :, [2, 1, 0, 3]]

    y_rgba = to_luminance(rgba, color_order="RGB")
    y_bgra = to_luminance(bgra, color_order="BGR")
    assert np.allclose(y_rgba, y_bgra, atol=1e-5)
    assert np.isclose(float(y_rgba[0, 0]), 255.0, atol=1e-4)
    assert np.isclose(float(y_rgba[0, 1]), 255.0 * (1.0 - 128.0 / 255.0), atol=1e-3)
    assert np.isclose(float(y_rgba[0, 2]), 255.0 * BT601_R_WEIGHT, atol=1e-3)
    assert np.isclose(float(y_rgba[0, 3]), 255.0, atol=1e-4)


def test_luminance_clamps_tiny_float_rounding_overshoot() -> None:
    slightly_over = np.array([[-0.0005, 120.0, 255.0005]], dtype=np.float32)
    y = to_luminance(slightly_over)
    assert float(np.min(y)) == 0.0
    assert float(np.max(y)) == 255.0


@pytest.mark.parametrize(
    "bad_input",
    [
        None,
        [[1, 2], [3, 4]],
        np.array(128, dtype=np.uint8),
        np.zeros((10,), dtype=np.uint8),
        np.zeros((1, 10, 10, 3), dtype=np.uint8),
        np.zeros((0, 0), dtype=np.uint8),
        np.zeros((0, 10), dtype=np.uint8),
        np.zeros((10, 0, 3), dtype=np.uint8),
        np.zeros((10, 10, 2), dtype=np.uint8),
        np.zeros((10, 10, 5), dtype=np.uint8),
        np.zeros((10, 10), dtype=np.bool_),
        np.zeros((10, 10), dtype=np.int32),
        np.zeros((10, 10), dtype=np.uint16),
        np.zeros((10, 10), dtype=np.complex64),
        np.full((8, 8), -1.0, dtype=np.float32),
        np.full((8, 8), 256.0, dtype=np.float32),
        np.full((8, 8, 3), 300.0, dtype=np.float64),
    ],
)
def test_luminance_rejects_invalid_shapes_dtypes_and_ranges(bad_input: object) -> None:
    with pytest.raises(ValueError):
        validate_image_array(bad_input)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        to_luminance(bad_input)  # type: ignore[arg-type]


def test_luminance_rejects_invalid_color_order() -> None:
    img = np.zeros((4, 4, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="color_order"):
        to_luminance(img, color_order="HSV")  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_val", [np.nan, np.inf, -np.inf])
@pytest.mark.parametrize("shape", [(16, 16), (16, 16, 1), (16, 16, 3), (16, 16, 4)])
def test_non_finite_values_rejected_across_all_primitives(
    bad_val: float,
    shape: tuple[int, ...],
) -> None:
    arr = np.full(shape, 128.0, dtype=np.float32)
    arr[(2, 2) if len(shape) == 2 else (2, 2, 0)] = bad_val

    for fn in (
        to_luminance,
        to_luminance_uint8,
        assess_blur,
        assess_brightness,
        assess_overexposure,
        assess_contrast,
    ):
        with pytest.raises(ValueError, match="non-finite"):
            fn(arr)


def test_primitives_do_not_mutate_readonly_inputs() -> None:
    bgr = cv2.cvtColor(_make_text_page(), cv2.COLOR_GRAY2BGR)
    snapshot = bgr.copy()
    bgr.flags.writeable = False

    _ = to_luminance(bgr)
    _ = to_luminance_uint8(bgr)
    _ = assess_blur(bgr)
    _ = assess_brightness(bgr)
    _ = assess_overexposure(bgr)
    _ = assess_contrast(bgr)
    assert np.array_equal(bgr, snapshot)


# ---------------------------------------------------------------------------
# Blur and Sharpness Assessment (F111)
# ---------------------------------------------------------------------------


def test_blur_monotonic_ordering_for_gaussian_and_motion_blur() -> None:
    sharp = _make_checkerboard()
    mild_blur = cv2.GaussianBlur(sharp, (0, 0), sigmaX=1.5, sigmaY=1.5)
    heavy_blur = cv2.GaussianBlur(sharp, (0, 0), sigmaX=4.5, sigmaY=4.5)
    motion_kernel = np.zeros((15, 15), dtype=np.float32)
    motion_kernel[7, :] = 1.0 / 15.0
    motion_blur = cv2.filter2D(sharp, -1, motion_kernel)

    res_sharp = assess_blur(sharp)
    res_mild = assess_blur(mild_blur)
    res_heavy = assess_blur(heavy_blur)
    res_motion = assess_blur(motion_blur)

    assert (
        res_sharp.laplacian_variance
        > res_mild.laplacian_variance
        > res_heavy.laplacian_variance
    )
    assert (
        res_sharp.modified_laplacian
        > res_mild.modified_laplacian
        > res_heavy.modified_laplacian
    )
    assert res_sharp.laplacian_variance > res_motion.laplacian_variance
    assert res_sharp.tier == "Sharp"
    assert not res_sharp.warning
    assert res_heavy.tier == "Blurry"
    assert res_heavy.warning
    assert res_sharp.is_provisional is True
    assert res_sharp.calibration_status == DEFAULT_CALIBRATION_STATUS
    assert res_sharp.algorithm_version == QUALITY_PRIMITIVES_VERSION


def test_blur_handles_flat_nearly_flat_and_small_images() -> None:
    flat_white = np.full((64, 64), 255, dtype=np.uint8)
    flat_res = assess_blur(flat_white)
    assert flat_res.is_flat is True
    assert flat_res.is_too_small is False
    assert flat_res.laplacian_variance == 0.0
    assert flat_res.modified_laplacian == 0.0
    assert flat_res.tier == "Indeterminate"
    assert flat_res.warning is False

    nearly_flat = np.full((64, 64), 180, dtype=np.uint8)
    nearly_flat[10:20, 10:20] = 181
    nf_res = assess_blur(nearly_flat)
    assert nf_res.is_flat is False
    assert nf_res.tier == "Blurry"
    assert nf_res.warning is True

    for shape in [(1, 1), (1, 12), (2, 2), (2, 16)]:
        tiny = np.arange(shape[0] * shape[1], dtype=np.uint8).reshape(shape)
        tiny_res = assess_blur(tiny)
        assert tiny_res.is_too_small is True
        assert tiny_res.laplacian_variance == 0.0
        assert tiny_res.modified_laplacian == 0.0
        assert tiny_res.tier == "Indeterminate"
        assert tiny_res.warning is False

    impulse_3x3 = np.array([[0, 0, 0], [0, 255, 0], [0, 0, 0]], dtype=np.uint8)
    res_3x3 = assess_blur(impulse_3x3)
    assert res_3x3.is_too_small is False
    # |d2x| + |d2y| = |-510| + |-510| = 1020.0 at the center pixel.
    assert res_3x3.modified_laplacian == pytest.approx(1020.0)


def test_blur_working_resolution_standardizes_small_and_large_images() -> None:
    # Eligible small images (<1000 and >=128 long edge) upscale to 1000px.
    small = _make_text_page(height=200, width=160)
    res_small = assess_blur(small)
    assert res_small.original_width == 160
    assert res_small.original_height == 200
    assert max(res_small.working_width, res_small.working_height) == 1000
    assert res_small.scale_factor == pytest.approx(5.0)

    # Exact target edge uses zero-copy native resolution.
    exact = _make_text_page(height=1000, width=800)
    res_exact = assess_blur(exact)
    assert res_exact.working_width == 800
    assert res_exact.working_height == 1000
    assert res_exact.scale_factor == 1.0

    # Large images (>1000) downscale to 1000px with anti-alias prefilter.
    large = _make_text_page(height=2000, width=1500)
    res_large = assess_blur(large)
    assert res_large.original_width == 1500
    assert res_large.original_height == 2000
    assert max(res_large.working_width, res_large.working_height) == 1000
    assert res_large.scale_factor == pytest.approx(0.5)

    # Very small patches (<128 long edge) stay native and document the limit.
    patch = _make_checkerboard(height=64, width=64, block=8)
    res_patch = assess_blur(patch)
    assert res_patch.working_width == 64
    assert res_patch.working_height == 64
    assert res_patch.scale_factor == 1.0
    assert "native resolution" in res_patch.interpretation


def _make_proportional_doc(height: int, width: int) -> np.ndarray:
    img = np.full((height, width), 220, dtype=np.uint8)
    for rf in np.linspace(0.12, 0.88, 12):
        r = int(round(float(rf) * height))
        bh = max(1, int(round(0.025 * height)))
        for cf in np.linspace(0.10, 0.82, 10):
            c = int(round(float(cf) * width))
            bw = max(1, int(round(0.05 * width)))
            img[r : min(height, r + bh), c : min(width, c + bw)] = 30
    return img


@pytest.mark.parametrize(
    ("sigma_ratio", "heights", "expected_tier", "expected_warning"),
    [
        (0.0, [250, 400, 500, 750, 1000, 1500, 2000, 3000], "Sharp", False),
        (0.0025, [300, 500, 750, 1000, 1500, 2000, 3000], "Slightly Soft", False),
        (0.004, [300, 500, 750, 1000, 1500, 2000, 3000], "Blurry", True),
        (0.006, [250, 400, 500, 750, 1000, 1500, 2000, 3000], "Blurry", True),
    ],
)
def test_blur_scale_consistency_across_resolutions(
    sigma_ratio: float,
    heights: list[int],
    expected_tier: str,
    expected_warning: bool,
) -> None:
    """P9-S1-R01: equivalent content keeps consistent blur tier across resolutions."""
    base_h, base_w = 3000, 2400
    base = _make_proportional_doc(base_h, base_w)
    if sigma_ratio > 0.0:
        sigma = base_h * sigma_ratio
        base = cv2.GaussianBlur(base, (0, 0), sigmaX=sigma, sigmaY=sigma)

    results = []
    for target_h in heights:
        target_w = int(round(target_h * 0.8))
        resized = cv2.resize(base, (target_w, target_h), interpolation=cv2.INTER_AREA)
        res = assess_blur(resized)
        assert res.tier == expected_tier, (
            f"sigma_ratio={sigma_ratio} H={target_h} got {res.tier} "
            f"(lap_var={res.laplacian_variance:.2f})"
        )
        assert res.warning is expected_warning
        results.append((target_h, res.laplacian_variance))

    # For blurred content at >= 500px, verify tight variance stability (not >100x),
    # with no non-integer 1500px spike against 2000px/3000px.
    if sigma_ratio >= 0.0025:
        mid_high = [var for h, var in results if h >= 500]
        assert max(mid_high) / min(mid_high) < 1.75
        high = [var for h, var in results if h >= 1500]
        assert max(high) / min(high) < 1.15


def test_blur_threshold_boundaries() -> None:
    """P9-S1-R01/R04: verify exact tier and normalized-score transitions at cutoffs."""
    sharp_img = _make_checkerboard(height=240, width=240, block=8)
    blurred = cv2.GaussianBlur(sharp_img, (0, 0), sigmaX=3.0, sigmaY=3.0)
    raw = assess_blur(blurred).laplacian_variance
    assert raw > 0.0

    # Just below soft cutoff -> Blurry, score < 0.35.
    res_below_soft = assess_blur(
        blurred,
        thresholds=BlurThresholds(
            slightly_soft_min_laplacian_var=raw + 0.01,
            sharp_min_laplacian_var=raw + 10.0,
            score_ideal_laplacian_var=raw + 50.0,
        ),
    )
    assert res_below_soft.tier == "Blurry"
    assert res_below_soft.warning is True
    assert res_below_soft.normalized_score is not None
    assert res_below_soft.normalized_score < 0.35

    # Exact soft cutoff -> Slightly Soft, score == 0.35.
    res_at_soft = assess_blur(
        blurred,
        thresholds=BlurThresholds(
            slightly_soft_min_laplacian_var=raw,
            sharp_min_laplacian_var=raw + 10.0,
            score_ideal_laplacian_var=raw + 50.0,
        ),
    )
    assert res_at_soft.tier == "Slightly Soft"
    assert res_at_soft.warning is False
    assert res_at_soft.normalized_score == pytest.approx(0.35)

    # Exact sharp cutoff -> Sharp, score == 0.60.
    res_at_sharp = assess_blur(
        blurred,
        thresholds=BlurThresholds(
            slightly_soft_min_laplacian_var=raw * 0.5,
            sharp_min_laplacian_var=raw,
            score_ideal_laplacian_var=raw + 50.0,
        ),
    )
    assert res_at_sharp.tier == "Sharp"
    assert res_at_sharp.warning is False
    assert res_at_sharp.normalized_score == pytest.approx(0.60)


def test_blur_consistent_with_precomputed_luminance_and_bgr_rgb() -> None:
    page = _make_text_page()
    bgr = cv2.cvtColor(page, cv2.COLOR_GRAY2BGR)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    y = to_luminance(bgr, color_order="BGR")

    assert assess_blur(bgr, color_order="BGR") == assess_blur(rgb, color_order="RGB")
    assert assess_blur(bgr, color_order="BGR") == assess_blur(y)


# ---------------------------------------------------------------------------
# Brightness and Illumination Assessment (F112)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected_class", "too_dark", "too_bright", "warning"),
    [
        (40, "Underexposed", True, False, True),
        (95, "Dim", False, False, False),
        (160, "Optimal", False, False, False),
        (225, "Bright", False, False, False),
        (248, "Overbright", False, True, True),
    ],
)
def test_brightness_classifications_on_uniform_images(
    value: int,
    expected_class: str,
    too_dark: bool,
    too_bright: bool,
    warning: bool,
) -> None:
    img = np.full((80, 80), value, dtype=np.uint8)
    res = assess_brightness(img)
    assert res.mean == pytest.approx(float(value))
    assert res.std == pytest.approx(0.0)
    assert res.p5 == pytest.approx(float(value))
    assert res.p50 == pytest.approx(float(value))
    assert res.p95 == pytest.approx(float(value))
    assert res.local_mean_std == pytest.approx(0.0)
    assert res.local_range == pytest.approx(0.0)
    assert res.grid_rows == 4
    assert res.grid_cols == 4
    assert res.classification == expected_class
    assert res.is_too_dark is too_dark
    assert res.is_too_bright is too_bright
    assert res.is_uneven is False
    assert res.warning is warning
    assert res.is_provisional is True


def test_brightness_detects_uneven_illumination_and_small_grid() -> None:
    # Left dark (40), right bright (220): mean=130 (Optimal), tile std=90 (uneven).
    uneven = np.empty((120, 160), dtype=np.uint8)
    uneven[:, :80] = 40
    uneven[:, 80:] = 220
    res = assess_brightness(uneven)
    assert res.mean == pytest.approx(130.0)
    assert res.classification == "Optimal"
    assert res.local_mean_std == pytest.approx(90.0)
    assert res.local_min_mean == pytest.approx(40.0)
    assert res.local_max_mean == pytest.approx(220.0)
    assert res.local_range == pytest.approx(180.0)
    assert res.is_uneven is True
    assert res.warning is True

    # Small image smaller than 4x4 grid avoids empty tiles.
    tiny = np.array([[20, 100, 200], [40, 120, 220]], dtype=np.uint8)
    res_tiny = assess_brightness(tiny)
    assert res_tiny.grid_rows == 2
    assert res_tiny.grid_cols == 3
    assert len(res_tiny.tile_means) == 2
    assert len(res_tiny.tile_means[0]) == 3


# ---------------------------------------------------------------------------
# Overexposure and Localized Glare Assessment (F113)
# ---------------------------------------------------------------------------


def test_overexposure_normal_midtone_and_clean_white_background() -> None:
    midtone = _make_text_page(bg_level=195, ink_level=30)
    res_mid = assess_overexposure(midtone)
    assert res_mid.saturated_percent == 0.0
    assert res_mid.localized_glare_cluster_count == 0
    assert res_mid.text_region_clipped is False
    assert res_mid.is_widespread_overexposure is False
    assert res_mid.likely_white_background is False
    assert res_mid.classification == "Normal"
    assert res_mid.warning is False

    # Clean evenly lit white document: >80% white paper (252) with crisp dark ink (25).
    white_doc = _make_text_page(bg_level=252, ink_level=25)
    res_white = assess_overexposure(white_doc)
    assert res_white.saturated_percent > 80.0
    assert res_white.likely_white_background is True
    assert res_white.localized_glare_cluster_count == 0
    assert res_white.has_localized_glare is False
    assert res_white.text_region_clipped is False
    assert res_white.is_widespread_overexposure is False
    assert res_white.classification == "White Background"
    assert res_white.warning is False


def test_overexposure_clean_white_margin_and_table_box_no_false_glare() -> None:
    # White 5% outer margin around a mid-tone interior does not trigger warning.
    h, w = 200, 200
    margin_doc = _make_text_page(height=h, width=w, bg_level=190, ink_level=30)
    margin_doc[:10, :] = 255
    margin_doc[-10:, :] = 255
    margin_doc[:, :10] = 255
    margin_doc[:, -10:] = 255
    res_margin = assess_overexposure(margin_doc)
    assert res_margin.margin_saturated_percent == pytest.approx(100.0)
    assert res_margin.interior_saturated_percent == pytest.approx(0.0)
    assert res_margin.localized_glare_cluster_count == 0
    assert res_margin.warning is False

    # Clean white page with a dark bordered rectangle enclosing pure white paper.
    table_white = _make_text_page(height=320, width=280, bg_level=253, ink_level=25)
    cv2.rectangle(table_white, (40, 180), (240, 270), 25, thickness=4)
    table_white[184:266, 44:236] = 253
    res_table = assess_overexposure(table_white)
    assert res_table.likely_white_background is True
    assert res_table.localized_glare_cluster_count == 0
    assert res_table.warning is False


def test_overexposure_distinguishes_blank_glare_text_glare_and_widespread() -> None:
    # 1. Pure blown-out white frame (no unclipped ink content).
    blown_out = np.full((200, 200), 255, dtype=np.uint8)
    res_blown = assess_overexposure(blown_out)
    assert res_blown.saturated_percent == pytest.approx(100.0)
    assert res_blown.pure_clipped_percent == pytest.approx(100.0)
    assert res_blown.likely_white_background is False
    assert res_blown.is_widespread_overexposure is True
    assert res_blown.has_localized_glare is False
    assert res_blown.classification == "Widespread Overexposure"
    assert res_blown.warning is True

    # 2. Localized bright glare spot in the EMPTY middle of a mid-tone page.
    blank_mid = np.full((300, 300), 185, dtype=np.uint8)
    cv2.circle(blank_mid, (150, 150), 28, 255, thickness=-1)
    res_spot_blank = assess_overexposure(blank_mid)
    assert res_spot_blank.localized_glare_cluster_count == 1
    assert res_spot_blank.has_localized_glare is True
    assert res_spot_blank.text_overlapping_glare_count == 0
    assert res_spot_blank.text_region_clipped is False
    assert res_spot_blank.is_widespread_overexposure is False
    assert res_spot_blank.classification == "Localized Glare"
    assert res_spot_blank.warning is False
    assert res_spot_blank.clusters[0].ring_contrast >= 60.0

    # 3. Localized glare spot directly over text lines.
    text_mid = _make_text_page(height=320, width=280, bg_level=185, ink_level=30)
    cv2.circle(text_mid, (140, 150), 30, 255, thickness=-1)
    res_spot_text = assess_overexposure(text_mid)
    assert res_spot_text.localized_glare_cluster_count == 1
    assert res_spot_text.text_overlapping_glare_count == 1
    assert res_spot_text.text_region_clipped is True
    assert res_spot_text.is_widespread_overexposure is False
    assert res_spot_text.classification == "Localized Glare"
    assert res_spot_text.warning is True

    # 4. Widespread overexposure (>15% interior saturation) with compact glare cluster.
    wide_glare = _make_text_page(height=320, width=280, bg_level=185, ink_level=30)
    wide_glare[40:200, 60:220] = 255  # ~28.5% of total area, compact cluster <= 45%.
    res_wide_glare = assess_overexposure(wide_glare)
    assert res_wide_glare.is_widespread_overexposure is True
    assert res_wide_glare.has_localized_glare is True
    assert res_wide_glare.classification == "Severe Glare and Overexposure"
    assert res_wide_glare.warning is True

    # 5. Broad blown-out region (>45% area) on mid-tone doc: widespread, not localized.
    broad_over = _make_text_page(height=320, width=280, bg_level=185, ink_level=30)
    broad_over[:200, :] = 255
    res_broad_over = assess_overexposure(broad_over)
    assert res_broad_over.is_widespread_overexposure is True
    assert res_broad_over.has_localized_glare is False
    assert res_broad_over.classification == "Widespread Overexposure"
    assert res_broad_over.warning is True

    # 6. Small boundary image and downscaling check.
    tiny = np.array([[255, 100], [255, 100]], dtype=np.uint8)
    res_tiny = assess_overexposure(tiny)
    assert res_tiny.saturated_percent == pytest.approx(50.0)
    assert res_tiny.localized_glare_cluster_count == 0
    assert res_tiny.text_region_clipped is False

    large = _make_text_page(height=1600, width=1200, bg_level=190, ink_level=30)
    res_large = assess_overexposure(large)
    assert res_large.original_width == 1200
    assert res_large.original_height == 1600
    assert max(res_large.working_width, res_large.working_height) == 1000
    assert res_large.scale_factor == pytest.approx(0.625)


def test_overexposure_white_background_glare_cases_a_through_e() -> None:
    """P9-S1-R03: white paper stays clean while destructive glare is detected."""
    # Case A: Clean white document (paper 252, crisp dark ink 25, no clipping).
    case_a = _make_text_page(height=320, width=280, bg_level=252, ink_level=25)
    res_a = assess_overexposure(case_a)
    assert res_a.likely_white_background is True
    assert res_a.localized_glare_cluster_count == 0
    assert res_a.text_region_clipped is False
    assert res_a.classification == "White Background"
    assert res_a.warning is False
    assert res_a.normalized_score == pytest.approx(1.0)

    # Case B: Localized pure-clipped glare (255) over dark text on white paper (252).
    case_b = case_a.copy()
    cv2.circle(case_b, (140, 150), 38, 255, thickness=-1)
    res_b = assess_overexposure(case_b)
    assert res_b.likely_white_background is True
    assert res_b.has_localized_glare is True
    assert res_b.localized_glare_cluster_count == 1
    assert res_b.text_overlapping_glare_count == 1
    assert res_b.text_region_clipped is True
    assert res_b.classification == "Localized Glare"
    assert res_b.warning is True
    assert res_b.normalized_score <= 0.45

    # Case C: Boundary clipping near/touching the left edge on both white and mid-tone.
    case_c_white = case_a.copy()
    case_c_white[95:205, 0:52] = 255
    res_cw = assess_overexposure(case_c_white)
    assert res_cw.has_localized_glare is True
    assert res_cw.text_region_clipped is True
    assert res_cw.warning is True

    case_c_mid = _make_text_page(height=320, width=280, bg_level=185, ink_level=30)
    case_c_mid[95:205, 0:52] = 255
    res_cm = assess_overexposure(case_c_mid)
    assert res_cm.has_localized_glare is True
    assert res_cm.text_region_clipped is True
    assert res_cm.warning is True

    # Case D: Partially destroyed text band on white document (252).
    case_d = case_a.copy()
    case_d[120:168, 35:210] = 255
    res_d = assess_overexposure(case_d)
    assert res_d.has_localized_glare is True
    assert res_d.text_region_clipped is True
    assert res_d.warning is True
    assert res_d.normalized_score < res_a.normalized_score

    # Case E: Non-glare bright regions (digital pure-white 255 page with table box,
    # and clean 253 white page with enclosed empty cell).
    case_e_255 = _make_text_page(height=320, width=280, bg_level=255, ink_level=25)
    cv2.rectangle(case_e_255, (40, 180), (240, 270), 25, thickness=4)
    case_e_255[184:266, 44:236] = 255
    res_e255 = assess_overexposure(case_e_255)
    assert res_e255.likely_white_background is True
    assert res_e255.localized_glare_cluster_count == 0
    assert res_e255.text_region_clipped is False
    assert res_e255.warning is False
    assert res_e255.normalized_score == pytest.approx(1.0)

    case_e_253 = _make_text_page(height=320, width=280, bg_level=253, ink_level=25)
    cv2.rectangle(case_e_253, (40, 180), (240, 270), 25, thickness=4)
    case_e_253[184:266, 44:236] = 253
    res_e253 = assess_overexposure(case_e_253)
    assert res_e253.localized_glare_cluster_count == 0
    assert res_e253.warning is False
    assert res_e253.normalized_score == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Contrast Assessment (F114)
# ---------------------------------------------------------------------------


def test_contrast_blank_nearly_blank_low_and_high() -> None:
    # Blank constant page: safe, no fabricated foreground/background separation.
    blank = np.full((120, 120), 255, dtype=np.uint8)
    res_blank = assess_contrast(blank)
    assert res_blank.is_blank_or_uniform is True
    assert res_blank.rms_contrast == 0.0
    assert res_blank.dynamic_range == 0.0
    assert res_blank.michelson_global == 0.0
    assert res_blank.otsu_threshold is None
    assert res_blank.background_mean is None
    assert res_blank.foreground_mean is None
    assert res_blank.foreground_fraction is None
    assert res_blank.text_background_delta is None
    assert res_blank.classification == "Blank or Uniform"
    assert res_blank.warning is False

    # Nearly blank page with 2 outlier pixels (below min_class_fraction=0.002):
    # no fabricated foreground class.
    dead_px = np.full((100, 100), 250, dtype=np.uint8)
    dead_px[0, 0] = 0
    dead_px[0, 1] = 0
    res_dead = assess_contrast(dead_px)
    assert res_dead.is_blank_or_uniform is False
    assert res_dead.text_background_delta is None
    assert res_dead.classification == "Low"
    assert res_dead.warning is True

    # Nearly constant image with small 5x5 subtle patch (fraction 0.0025 >= 0.002).
    subtle = np.full((100, 100), 180, dtype=np.uint8)
    subtle[20:25, 20:25] = 183
    res_subtle = assess_contrast(subtle)
    assert res_subtle.is_low_rms is True
    assert res_subtle.is_low_dynamic_range is True
    assert res_subtle.is_low_separation is True
    assert res_subtle.text_background_delta == pytest.approx(3.0)
    assert res_subtle.classification == "Low"
    assert res_subtle.warning is True

    # Faded thermal receipt simulation.
    faded = _make_text_page(bg_level=215, ink_level=188)
    res_faded = assess_contrast(faded)
    assert res_faded.dynamic_range < 45.0
    assert res_faded.rms_contrast < 20.0
    assert res_faded.text_background_delta == pytest.approx(27.0)
    assert res_faded.classification == "Low"
    assert res_faded.warning is True

    # High-contrast crisp document.
    crisp = _make_text_page(bg_level=235, ink_level=25)
    res_crisp = assess_contrast(crisp)
    assert res_crisp.text_background_delta == pytest.approx(210.0)
    assert res_crisp.dynamic_range == pytest.approx(210.0)
    assert res_crisp.rms_contrast > 20.0
    assert res_crisp.classification == "Acceptable"
    assert res_crisp.warning is False

    # Inverted light-on-dark document reports positive separation using majority bg.
    inverted = _make_text_page(bg_level=25, ink_level=230)
    res_inv = assess_contrast(inverted)
    assert res_inv.background_mean == pytest.approx(25.0)
    assert res_inv.foreground_mean == pytest.approx(230.0)
    assert res_inv.text_background_delta == pytest.approx(205.0)
    assert res_inv.foreground_fraction is not None
    assert res_inv.foreground_fraction < 0.5
    assert res_inv.classification == "Acceptable"

    # Tiny image smaller than 4x4 grid.
    tiny = np.array([[0, 255], [0, 255]], dtype=np.uint8)
    res_tiny = assess_contrast(tiny)
    assert res_tiny.grid_rows == 2
    assert res_tiny.grid_cols == 2
    assert res_tiny.text_background_delta == pytest.approx(255.0)


# ---------------------------------------------------------------------------
# Threshold Validation, Determinism & Architectural Isolation
# ---------------------------------------------------------------------------


def test_threshold_validation_rejects_invalid_configurations() -> None:
    with pytest.raises(ValueError):
        BlurThresholds(
            sharp_min_laplacian_var=40.0, slightly_soft_min_laplacian_var=50.0
        )
    with pytest.raises(ValueError):
        BlurThresholds(working_max_edge=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        BlurThresholds(flat_std_epsilon=float("nan"))

    with pytest.raises(ValueError):
        BrightnessThresholds(underexposed_mean_max=150.0, optimal_mean_min=110.0)
    with pytest.raises(ValueError):
        BrightnessThresholds(grid_rows=0)

    with pytest.raises(ValueError):
        OverexposureThresholds(margin_fraction=0.5)
    with pytest.raises(ValueError):
        OverexposureThresholds(glare_ring_inner_pad_px=5, glare_ring_outer_pad_px=5)
    with pytest.raises(ValueError):
        OverexposureThresholds(widespread_saturated_percent_min=120.0)

    with pytest.raises(ValueError):
        ContrastThresholds(min_class_fraction=0.5)
    with pytest.raises(ValueError):
        ContrastThresholds(low_rms_max=-1.0)


@pytest.mark.parametrize(
    "cls",
    [
        BlurThresholds,
        BrightnessThresholds,
        OverexposureThresholds,
        ContrastThresholds,
    ],
)
def test_threshold_provisional_metadata_cannot_be_overridden(cls: type) -> None:
    """P9-S1-R02: provisional metadata invariants hold on every construction path."""
    default_cfg = cls()
    assert default_cfg.is_provisional is True
    assert default_cfg.calibration_status == DEFAULT_CALIBRATION_STATUS

    explicit_cfg = cls(
        is_provisional=True, calibration_status=DEFAULT_CALIBRATION_STATUS
    )
    assert explicit_cfg == default_cfg

    # Round-trip dict reconstruction preserves valid provisional config.
    rebuilt = cls(**dataclasses.asdict(default_cfg))
    assert rebuilt == default_cfg

    # Tampered metadata via direct construction, replace(), or dict fails.
    bad_kwargs_list = [
        {"is_provisional": False},
        {"is_provisional": False, "calibration_status": "calibrated"},
        {"is_provisional": True, "calibration_status": "calibrated"},
        {"is_provisional": True, "calibration_status": "approved"},
        {"is_provisional": 1},
        {"calibration_status": ""},
    ]
    for bad_kwargs in bad_kwargs_list:
        with pytest.raises(ValueError):
            cls(**bad_kwargs)
        with pytest.raises(ValueError):
            dataclasses.replace(default_cfg, **bad_kwargs)
        tampered = {**dataclasses.asdict(default_cfg), **bad_kwargs}
        with pytest.raises(ValueError):
            cls(**tampered)

    # Frozen immutability prevents post-construction mutation.
    with pytest.raises(dataclasses.FrozenInstanceError):
        default_cfg.is_provisional = False  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        default_cfg.calibration_status = "calibrated"  # type: ignore[misc]


def test_normalized_scores_bounds_semantics_and_traceability() -> None:
    """P9-S1-R04: normalized [0, 1] scores are deterministic, bounded, and traceable."""
    # Blur: sharp > soft > blurry; flat/tiny -> None.
    sharp = _make_checkerboard(height=240, width=240, block=8)
    mild = cv2.GaussianBlur(sharp, (0, 0), sigmaX=1.5, sigmaY=1.5)
    heavy = cv2.GaussianBlur(sharp, (0, 0), sigmaX=4.5, sigmaY=4.5)
    b_sharp = assess_blur(sharp)
    b_mild = assess_blur(mild)
    b_heavy = assess_blur(heavy)
    b_flat = assess_blur(np.full((64, 64), 200, dtype=np.uint8))
    b_tiny = assess_blur(np.zeros((2, 2), dtype=np.uint8))
    assert b_sharp.normalized_score is not None
    assert b_mild.normalized_score is not None
    assert b_heavy.normalized_score is not None
    assert 1.0 >= b_sharp.normalized_score > b_mild.normalized_score
    assert b_mild.normalized_score > b_heavy.normalized_score >= 0.0
    assert b_flat.normalized_score is None
    assert b_tiny.normalized_score is None
    assert "not a probability" in b_sharp.normalized_score_basis

    # Brightness: exact anchor boundaries and unevenness penalty.
    assert assess_brightness(np.full((40, 40), 0, dtype=np.uint8)).normalized_score == (
        pytest.approx(0.0)
    )
    assert assess_brightness(
        np.full((40, 40), 85, dtype=np.uint8)
    ).normalized_score == (pytest.approx(0.50))
    assert assess_brightness(
        np.full((40, 40), 160, dtype=np.uint8)
    ).normalized_score == pytest.approx(1.0)
    assert assess_brightness(
        np.full((40, 40), 235, dtype=np.uint8)
    ).normalized_score == pytest.approx(0.50)
    assert assess_brightness(
        np.full((40, 40), 255, dtype=np.uint8)
    ).normalized_score == pytest.approx(0.0)
    uneven = np.empty((80, 80), dtype=np.uint8)
    uneven[:, :40] = 40
    uneven[:, 40:] = 220
    br_uneven = assess_brightness(uneven)
    assert br_uneven.is_uneven is True
    assert br_uneven.normalized_score == pytest.approx(0.0)
    assert "not a probability" in br_uneven.normalized_score_basis

    # Overexposure: clean=1.0 > blank_glare > text_glare<=0.45 > blown_out=0.0.
    mid = _make_text_page(height=320, width=280, bg_level=185, ink_level=30)
    blank_mid = np.full((320, 280), 185, dtype=np.uint8)
    cv2.circle(blank_mid, (140, 150), 28, 255, thickness=-1)
    text_glare = mid.copy()
    cv2.circle(text_glare, (140, 150), 28, 255, thickness=-1)
    blown = np.full((200, 200), 255, dtype=np.uint8)

    o_clean = assess_overexposure(mid)
    o_blank_glare = assess_overexposure(blank_mid)
    o_text_glare = assess_overexposure(text_glare)
    o_blown = assess_overexposure(blown)
    assert o_clean.normalized_score == pytest.approx(1.0)
    assert 0.0 < o_blank_glare.normalized_score < 1.0
    assert o_text_glare.normalized_score <= 0.45
    assert o_text_glare.normalized_score < o_blank_glare.normalized_score
    assert o_blown.normalized_score == pytest.approx(0.0)
    assert "not a probability" in o_clean.normalized_score_basis

    # Contrast: blank -> None; checkerboard=1.0, crisp>0.95, faded<0.50, dead -> 0.0.
    c_blank = assess_contrast(np.full((80, 80), 255, dtype=np.uint8))
    c_faded = assess_contrast(_make_text_page(bg_level=215, ink_level=188))
    c_crisp = assess_contrast(_make_text_page(bg_level=235, ink_level=25))
    c_max = assess_contrast(_make_checkerboard(height=160, width=160, block=16))
    dead = np.full((100, 100), 250, dtype=np.uint8)
    dead[0, 0] = 0
    dead[0, 1] = 0
    c_dead = assess_contrast(dead)
    assert c_blank.normalized_score is None
    assert c_max.normalized_score == pytest.approx(1.0)
    assert (
        c_crisp.normalized_score is not None and 0.95 < c_crisp.normalized_score <= 1.0
    )
    assert (
        c_faded.normalized_score is not None and 0.0 < c_faded.normalized_score < 0.50
    )
    assert c_dead.normalized_score == pytest.approx(0.0)
    assert "not a probability" in c_crisp.normalized_score_basis

    # Full dataclass serialization works deterministically for all four outputs.
    for assessment in (b_sharp, br_uneven, o_text_glare, c_crisp):
        serialized = dataclasses.asdict(assessment)
        assert "normalized_score" in serialized
        assert "normalized_score_basis" in serialized
        assert "warning" in serialized
        assert serialized["is_provisional"] is True
        assert serialized["calibration_status"] == DEFAULT_CALIBRATION_STATUS


def test_backend_config_files_have_no_utf8_bom() -> None:
    """P9-S1-R05: pytest.ini and requirements.txt must be UTF-8 without BOM."""
    backend_root = Path(__file__).resolve().parents[1]
    bom = b"\xef\xbb\xbf"
    for rel in ("pytest.ini", "requirements.txt"):
        data = (backend_root / rel).read_bytes()
        assert not data.startswith(bom), f"Unexpected UTF-8 BOM in {rel}"
        data.decode("utf-8")

    parser = configparser.ConfigParser()
    parsed = parser.read(backend_root / "pytest.ini", encoding="utf-8")
    assert len(parsed) == 1
    assert parser.has_section("pytest")
    assert parser.get("pytest", "testpaths") == "tests"
    assert parser.get("pytest", "python_files") == "test_*.py"


def test_repeatability_across_identical_invocations() -> None:
    bgr = cv2.cvtColor(_make_text_page(bg_level=195, ink_level=30), cv2.COLOR_GRAY2BGR)
    cv2.circle(bgr, (140, 150), 22, (255, 255, 255), thickness=-1)

    assert assess_blur(bgr) == assess_blur(bgr)
    assert assess_brightness(bgr) == assess_brightness(bgr)
    assert assess_overexposure(bgr) == assess_overexposure(bgr)
    assert assess_contrast(bgr) == assess_contrast(bgr)


_FORBIDDEN_QUALITY_ROOTS: tuple[str, ...] = (
    "fastapi",
    "starlette",
    "pydantic",
    "pytesseract",
    "torch",
    "tensorflow",
    "app.api",
    "app.detection",
    "app.enhancement",
    "app.classification",
    "app.ocr",
    "app.main",
    "app.services",
)
_STRICT_RUNTIME_ROOTS: tuple[str, ...] = tuple(
    r for r in _FORBIDDEN_QUALITY_ROOTS if r != "pydantic"
)
_ISOLATION_SUBPROCESS_TIMEOUT_S = 30.0


def _normalize_path_pure(
    raw_path: str,
    *,
    case_insensitive: bool,
    cwd_norm: str = "",
) -> str:
    """Normalize Windows/POSIX paths using pure string ops (no FS calls or imports)."""
    path = raw_path.replace("\\", "/")
    if case_insensitive:
        path = path.lower()

    is_unc = path.startswith("//")
    is_drive = len(path) >= 3 and path[1] == ":" and path[2] == "/"
    is_posix_abs = path.startswith("/") and not is_unc
    if not (is_unc or is_drive or is_posix_abs) and cwd_norm:
        base = cwd_norm.replace("\\", "/").rstrip("/")
        if case_insensitive:
            base = base.lower()
        path = f"{base}/{path}"
        is_unc = path.startswith("//")
        is_drive = len(path) >= 3 and path[1] == ":" and path[2] == "/"
        is_posix_abs = path.startswith("/") and not is_unc

    if is_unc:
        prefix = "//"
        body = path[2:]
    elif is_drive:
        prefix = path[:3]
        body = path[3:]
    elif is_posix_abs:
        prefix = "/"
        body = path[1:]
    else:
        prefix = ""
        body = path

    parts: list[str] = []
    for seg in body.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts and parts[-1] != "..":
                parts.pop()
            elif not prefix:
                parts.append("..")
            continue
        parts.append(seg)
    return prefix + "/".join(parts)


def _is_path_in_prefixes(
    file_path: str,
    prefixes: tuple[str, ...],
    *,
    case_insensitive: bool,
    cwd_norm: str = "",
) -> bool:
    norm = _normalize_path_pure(
        file_path,
        case_insensitive=case_insensitive,
        cwd_norm=cwd_norm,
    )
    return any(norm.startswith(p) for p in prefixes)


def _matches_forbidden(module_name: str, forbidden_roots: tuple[str, ...]) -> bool:
    return any(
        module_name == root or module_name.startswith(root + ".")
        for root in forbidden_roots
    )


def _resolve_relative_module(
    name: str,
    package: str | None,
    level: int,
) -> str:
    if level <= 0 or not package:
        return name
    parts = package.split(".")
    drop = level - 1
    base_parts = parts[:-drop] if drop > 0 else parts
    if not name:
        return ".".join(base_parts)
    return ".".join([*base_parts, name]) if base_parts else name


def _find_static_import_violations(
    source: str,
    filename: str,
    *,
    forbidden_roots: tuple[str, ...] = _FORBIDDEN_QUALITY_ROOTS,
    package_name: str = "app.quality",
) -> list[str]:
    """Audit direct imports and literal dynamic imports via static AST."""
    tree = ast.parse(source, filename=filename)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _matches_forbidden(alias.name, forbidden_roots):
                    violations.append(f"{filename}:{node.lineno}:import:{alias.name}")
        elif isinstance(node, ast.ImportFrom):
            resolved = _resolve_relative_module(
                node.module or "", package_name, node.level
            )
            if resolved and _matches_forbidden(resolved, forbidden_roots):
                violations.append(f"{filename}:{node.lineno}:from:{resolved}")
        elif isinstance(node, ast.Call) and node.args:
            func = node.func
            call_kind: str | None = None
            if isinstance(func, ast.Name) and func.id in (
                "__import__",
                "import_module",
            ):
                call_kind = func.id
            elif isinstance(func, ast.Attribute) and func.attr in (
                "__import__",
                "import_module",
            ):
                call_kind = func.attr
            if call_kind is None:
                continue
            first_arg = node.args[0]
            if not (
                isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str)
            ):
                continue
            target = first_arg.value
            if call_kind == "import_module" and target.startswith("."):
                pkg = package_name
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                    if isinstance(node.args[1].value, str):
                        pkg = node.args[1].value
                else:
                    for kw in node.keywords:
                        if (
                            kw.arg == "package"
                            and isinstance(kw.value, ast.Constant)
                            and isinstance(kw.value.value, str)
                        ):
                            pkg = kw.value.value
                            break
                level = len(target) - len(target.lstrip("."))
                target = _resolve_relative_module(target[level:], pkg, level)
            if _matches_forbidden(target, forbidden_roots):
                violations.append(f"{filename}:{node.lineno}:{call_kind}:{target}")
    return violations


def _decode_subprocess_stream(stream: str | bytes | None) -> str:
    if stream is None:
        return ""
    if isinstance(stream, bytes):
        return stream.decode("utf-8", errors="replace")
    return stream


def _run_isolation_subprocess(
    script: str,
    *,
    cwd: Path,
    timeout_seconds: float = _ISOLATION_SUBPROCESS_TIMEOUT_S,
) -> subprocess.CompletedProcess[str]:
    """Run an isolation probe subprocess with explicit finite timeout protection."""
    try:
        return subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        out = _decode_subprocess_stream(exc.stdout)
        err = _decode_subprocess_stream(exc.stderr)
        pytest.fail(
            f"Import-isolation subprocess timed out after {timeout_seconds}s.\n"
            f"stdout:\n{out}\nstderr:\n{err}"
        )


def _build_runtime_isolation_script(
    quality_dir: Path,
    *,
    extra_probe: str = "",
) -> str:
    """Build a self-contained subprocess script with non-recursive import hooks.

    Precomputes normalized path prefixes before installing hooks and uses only
    pure string comparisons plus a thread-local re-entrancy guard inside both
    ``builtins.__import__`` and ``importlib.import_module`` callbacks (no
    ``pathlib.Path.resolve()``, no filesystem syscalls, no imports inside hooks).
    """
    raw_dir = str(quality_dir)
    case_insensitive = os.path.normcase("A") == "a"
    cwd_norm = _normalize_path_pure(
        os.path.abspath(str(quality_dir.parents[1])),
        case_insensitive=case_insensitive,
    )
    prefix_candidates = {
        _normalize_path_pure(
            os.path.abspath(raw_dir), case_insensitive=case_insensitive
        ).rstrip("/")
        + "/",
        _normalize_path_pure(
            os.path.realpath(raw_dir), case_insensitive=case_insensitive
        ).rstrip("/")
        + "/",
    }
    quality_prefixes = tuple(sorted(prefix_candidates))

    return f"""
import builtins
import importlib
import sys
import threading
import types
import numpy as np

QUALITY_PREFIXES = {quality_prefixes!r}
CWD_NORM = {cwd_norm!r}
CASE_INSENSITIVE = {case_insensitive!r}
FORBIDDEN = {_FORBIDDEN_QUALITY_ROOTS!r}
STRICT_RUNTIME = {_STRICT_RUNTIME_ROOTS!r}

# Preload synthetic pydantic to verify transitive third-party presence does not
# trigger false positives attributed to app.quality.
sys.modules["pydantic"] = types.ModuleType("pydantic")

_getframe = sys._getframe
_real_import = builtins.__import__
_real_import_module = importlib.import_module
_guard = threading.local()
violations = []
depth_state = {{"current": 0, "max": 0}}

def _normalize_pure(raw_path):
    path = raw_path.replace("\\\\", "/")
    if CASE_INSENSITIVE:
        path = path.lower()
    is_unc = path.startswith("//")
    is_drive = len(path) >= 3 and path[1] == ":" and path[2] == "/"
    is_posix_abs = path.startswith("/") and not is_unc
    if not (is_unc or is_drive or is_posix_abs) and CWD_NORM:
        path = CWD_NORM.rstrip("/") + "/" + path
        is_unc = path.startswith("//")
        is_drive = len(path) >= 3 and path[1] == ":" and path[2] == "/"
        is_posix_abs = path.startswith("/") and not is_unc
    if is_unc:
        prefix, body = "//", path[2:]
    elif is_drive:
        prefix, body = path[:3], path[3:]
    elif is_posix_abs:
        prefix, body = "/", path[1:]
    else:
        prefix, body = "", path
    parts = []
    for seg in body.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts and parts[-1] != "..":
                parts.pop()
            elif not prefix:
                parts.append("..")
            continue
        parts.append(seg)
    return prefix + "/".join(parts)

def _resolve_rel(name, package, level):
    if level <= 0 or not package:
        return name
    parts = package.split(".")
    drop = level - 1
    base = parts[:-drop] if drop > 0 else parts
    if not name:
        return ".".join(base)
    return ".".join(base + [name]) if base else name

def _is_forbidden(mod_name):
    return any(mod_name == r or mod_name.startswith(r + ".") for r in FORBIDDEN)

def _is_quality_caller(file_path, mod_name):
    if isinstance(mod_name, str) and (
        mod_name == "app.quality" or mod_name.startswith("app.quality.")
    ):
        return True
    if isinstance(file_path, str) and file_path:
        norm = _normalize_pure(file_path)
        return any(norm.startswith(p) for p in QUALITY_PREFIXES)
    return False

def _record_if_forbidden(hook_name, target, file_path, mod_name):
    if target and _is_quality_caller(file_path, mod_name) and _is_forbidden(target):
        violations.append((hook_name, mod_name or file_path, target))

def audited_import(name, globals=None, locals=None, fromlist=(), level=0):
    if getattr(_guard, "active", False):
        return _real_import(name, globals, locals, fromlist, level)
    _guard.active = True
    depth_state["current"] += 1
    if depth_state["current"] > depth_state["max"]:
        depth_state["max"] = depth_state["current"]
    try:
        # Handle 1-arg __import__('pkg') where Python passes globals=None.
        caller_globals = globals
        if not isinstance(caller_globals, dict):
            frame = _getframe(1)
            caller_globals = frame.f_globals if frame is not None else None
        file_path = (
            caller_globals.get("__file__") if isinstance(caller_globals, dict) else None
        )
        mod_name = (
            caller_globals.get("__name__") if isinstance(caller_globals, dict) else None
        )
        pkg = (
            caller_globals.get("__package__")
            if isinstance(caller_globals, dict)
            else None
        )
        target = _resolve_rel(name, pkg, level)
        _record_if_forbidden("__import__", target, file_path, mod_name)
    finally:
        _guard.active = False
    try:
        return _real_import(name, globals, locals, fromlist, level)
    finally:
        depth_state["current"] -= 1

def audited_import_module(name, package=None):
    if getattr(_guard, "active", False):
        return _real_import_module(name, package)
    _guard.active = True
    try:
        frame = _getframe(1)
        f_globals = frame.f_globals if frame is not None else None
        file_path = f_globals.get("__file__") if isinstance(f_globals, dict) else None
        mod_name = f_globals.get("__name__") if isinstance(f_globals, dict) else None
        if isinstance(name, str) and name.startswith("."):
            level = len(name) - len(name.lstrip("."))
            target = _resolve_rel(name[level:], package, level)
        else:
            target = name
        _record_if_forbidden("importlib.import_module", target, file_path, mod_name)
    finally:
        _guard.active = False
    return _real_import_module(name, package)

builtins.__import__ = audited_import
importlib.import_module = audited_import_module
try:
    import app.quality as q

    img = np.full((64, 64, 3), 200, dtype=np.uint8)
    img[20:28, 10:54] = 30
    assert q.assess_blur(img).tier in (
        "Sharp",
        "Slightly Soft",
        "Blurry",
        "Indeterminate",
    )
    assert 0.0 <= q.assess_brightness(img).normalized_score <= 1.0
    assert 0.0 <= q.assess_overexposure(img).normalized_score <= 1.0
    assert q.assess_contrast(img).classification in (
        "Blank or Uniform",
        "Low",
        "Acceptable",
    )
    # Exercise nested stdlib import under active hooks (recursion regression).
    _ = importlib.import_module("json")
{textwrap.indent(extra_probe, "    ") if extra_probe else ""}
finally:
    builtins.__import__ = _real_import
    importlib.import_module = _real_import_module

loaded_strict = [
    m for m in sys.modules
    if any(m == r or m.startswith(r + ".") for r in STRICT_RUNTIME)
]
assert not violations, f"Direct runtime forbidden imports: {{violations}}"
assert not loaded_strict, f"Unexpected loaded modules: {{loaded_strict}}"
"""


def test_quality_package_is_independent_of_fastapi_and_excluded_modules() -> None:
    """P9-S1-R06: static AST and runtime isolation audit (T01, T02, T07-T10)."""
    backend_root = Path(__file__).resolve().parents[1]
    quality_dir = backend_root / "app" / "quality"

    # 1. Static AST check across all quality modules (direct + literal dynamic imports).
    direct_violations: list[str] = []
    for py_file in sorted(quality_dir.glob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        direct_violations.extend(_find_static_import_violations(source, py_file.name))
    assert not direct_violations, f"Direct forbidden imports: {direct_violations}"

    # 2. Subprocess runtime check with finite timeout and non-recursive hooks.
    script = _build_runtime_isolation_script(quality_dir)
    assert "pathlib" not in script
    assert ".resolve(" not in script
    proc = _run_isolation_subprocess(script, cwd=backend_root)
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"


def test_static_import_audit_detects_forbidden_and_allows_legitimate() -> None:
    """P9-S1-R06 (T03-T08): verify AST detector catches direct & dynamic imports."""
    bad_snippets = [
        ("import fastapi\n", "import:fastapi"),
        ("from fastapi import APIRouter\n", "from:fastapi"),
        ("import pydantic\n", "import:pydantic"),
        ("from pydantic import BaseModel\n", "from:pydantic"),
        ("import app.api\n", "import:app.api"),
        ("from app.detection import classical\n", "from:app.detection"),
        ("from ..enhancement import pipeline\n", "from:app.enhancement"),
        ("import pytesseract\n", "import:pytesseract"),
        ("import torch\n", "import:torch"),
        (
            "import importlib\nimportlib.import_module('fastapi')\n",
            "import_module:fastapi",
        ),
        (
            "from importlib import import_module\nimport_module('pydantic')\n",
            "import_module:pydantic",
        ),
        (
            "import importlib\nimportlib.import_module('.api', 'app')\n",
            "import_module:app.api",
        ),
        ("__import__('app.ocr')\n", "__import__:app.ocr"),
    ]
    for snippet, expected_tag in bad_snippets:
        found = _find_static_import_violations(snippet, "_synthetic.py")
        assert any(expected_tag in item for item in found), (
            f"Expected {expected_tag!r} in {found} for snippet: {snippet!r}"
        )

    allowed_snippet = (
        "import math\n"
        "import cv2\n"
        "import numpy as np\n"
        "from dataclasses import dataclass\n"
        "from app.quality.luminance import to_luminance\n"
        "from .thresholds import BlurThresholds\n"
    )
    assert _find_static_import_violations(allowed_snippet, "_allowed.py") == []


def test_runtime_import_hooks_detect_dynamic_and_ignore_transitive() -> None:
    """P9-S1-R06 (T06, T09, T10): verify runtime hook attribution & non-recursion."""
    backend_root = Path(__file__).resolve().parents[1]
    quality_dir = backend_root / "app" / "quality"

    # T06: Prohibited importlib.import_module() and __import__() from quality path
    # must be caught by the runtime hooks (even for preloaded 'pydantic').
    synthetic_quality_file = str(quality_dir / "_synthetic_probe.py")
    probe_forbidden = f"""
code = compile(
    "import importlib\\n"
    "for mod in ('pydantic', 'fastapi'):\\n"
    "    try:\\n"
    "        importlib.import_module(mod)\\n"
    "    except ImportError:\\n"
    "        pass\\n"
    "try:\\n"
    "    __import__('app.api')\\n"
    "except ImportError:\\n"
    "    pass\\n",
    {synthetic_quality_file!r},
    "exec",
)
exec(code, {{"__name__": "_synthetic_probe", "__file__": {synthetic_quality_file!r}}})
"""
    script_bad = _build_runtime_isolation_script(
        quality_dir, extra_probe=probe_forbidden
    )
    proc_bad = _run_isolation_subprocess(script_bad, cwd=backend_root)
    assert proc_bad.returncode != 0
    assert "Direct runtime forbidden imports" in proc_bad.stderr
    assert (
        "('importlib.import_module', '_synthetic_probe', 'pydantic')" in proc_bad.stderr
    )
    assert (
        "('importlib.import_module', '_synthetic_probe', 'fastapi')" in proc_bad.stderr
    )
    assert "('__import__', '_synthetic_probe', 'app.api')" in proc_bad.stderr

    # T09: Third-party caller outside quality_dir importing preloaded pydantic must
    # NOT be attributed to app.quality.
    synthetic_third_party = str(backend_root / "third_party_fake" / "helper.py")
    probe_external = f"""
code = compile(
    "import importlib\\n"
    "import pydantic\\n"
    "importlib.import_module('pydantic')\\n",
    {synthetic_third_party!r},
    "exec",
)
exec(
    code,
    {{"__name__": "third_party_fake.helper", "__file__": {synthetic_third_party!r}}},
)
"""
    script_ext = _build_runtime_isolation_script(
        quality_dir, extra_probe=probe_external
    )
    proc_ext = _run_isolation_subprocess(script_ext, cwd=backend_root)
    assert proc_ext.returncode == 0, (
        f"stdout={proc_ext.stdout}\nstderr={proc_ext.stderr}"
    )


def test_isolation_subprocess_timeout_fails_controlled() -> None:
    """P9-S1-R06 (T11): hung subprocess raises controlled pytest failure on timeout."""
    backend_root = Path(__file__).resolve().parents[1]
    script = (
        "import sys, time; "
        "print('probe-started', flush=True); "
        "print('probe-stderr-note', file=sys.stderr, flush=True); "
        "time.sleep(5.0)"
    )
    with pytest.raises(pytest.fail.Exception) as exc_info:
        _run_isolation_subprocess(script, cwd=backend_root, timeout_seconds=0.3)
    msg = str(exc_info.value)
    assert "subprocess" in msg.lower()
    assert "timed out after 0.3s" in msg


def test_isolation_path_matcher_windows_and_posix_cases() -> None:
    """P9-S1-R06 (T12, T13): pure path matching across Windows and POSIX forms."""
    # T12: Windows semantics (case-insensitive, mixed separators, UNC, sibling guard).
    win_prefixes = ("d:/repo/backend/app/quality/",)
    assert _is_path_in_prefixes(
        r"D:\repo\backend\app\quality\blur.py",
        win_prefixes,
        case_insensitive=True,
    )
    assert _is_path_in_prefixes(
        r"d:/repo\backend/app\quality/sub/helper.py",
        win_prefixes,
        case_insensitive=True,
    )
    assert _is_path_in_prefixes(
        r"D:\repo\backend\app\other\..\quality\blur.py",
        win_prefixes,
        case_insensitive=True,
    )
    assert _is_path_in_prefixes(
        "app/quality/blur.py",
        win_prefixes,
        case_insensitive=True,
        cwd_norm=r"D:\repo\backend",
    )
    assert not _is_path_in_prefixes(
        r"D:\repo\backend\app\quality_extra\blur.py",
        win_prefixes,
        case_insensitive=True,
    )
    assert _is_path_in_prefixes(
        r"\\server\share\backend\app\quality\blur.py",
        ("//server/share/backend/app/quality/",),
        case_insensitive=True,
    )

    # T13: POSIX/Linux path-logic cases (case-sensitive, sibling guard, dot-dot).
    # Note: unit test executes path logic on current OS; live Linux run requires Linux.
    posix_prefixes = ("/srv/repo/backend/app/quality/",)
    assert _is_path_in_prefixes(
        "/srv/repo/backend/app/quality/blur.py",
        posix_prefixes,
        case_insensitive=False,
    )
    assert _is_path_in_prefixes(
        "/srv/repo/backend/app/other/../quality/overexposure.py",
        posix_prefixes,
        case_insensitive=False,
    )
    assert not _is_path_in_prefixes(
        "/srv/repo/backend/app/quality_extra/blur.py",
        posix_prefixes,
        case_insensitive=False,
    )
    assert not _is_path_in_prefixes(
        "/srv/repo/backend/app/Quality/blur.py",
        posix_prefixes,
        case_insensitive=False,
    )
