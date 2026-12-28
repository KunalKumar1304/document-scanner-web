"""Brightness and illumination uniformity diagnostics (F112, SRS v1.3 §18).

Computes global luminance statistics (mean, std, P5, P50, P95), local 4x4 grid
tile means, and a provisional normalized heuristic score in ``[0.0, 1.0]`` on
canonical BT.601 luminance ``Y ∈ [0, 255]``.
"""

from __future__ import annotations

import numpy as np

from app.quality.luminance import ColorOrder, to_luminance
from app.quality.schemas import BrightnessAssessment, BrightnessClassification
from app.quality.thresholds import DEFAULT_BRIGHTNESS_THRESHOLDS, BrightnessThresholds


def _compute_tile_means(
    luminance: np.ndarray,
    *,
    grid_rows: int,
    grid_cols: int,
) -> tuple[tuple[float, ...], ...]:
    """Split luminance into non-empty tiles and return row-major mean values."""
    h, w = luminance.shape
    eff_rows = min(h, grid_rows)
    eff_cols = min(w, grid_cols)
    row_slices = np.array_split(luminance, eff_rows, axis=0)
    grid: list[tuple[float, ...]] = []
    for row_band in row_slices:
        col_tiles = np.array_split(row_band, eff_cols, axis=1)
        grid.append(tuple(float(np.mean(tile, dtype=np.float64)) for tile in col_tiles))
    return tuple(grid)


def _lerp_clamped(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    if x1 <= x0:
        return y1 if x >= x1 else y0
    t = max(0.0, min(1.0, (x - x0) / (x1 - x0)))
    return y0 + t * (y1 - y0)


def _normalize_brightness_score(
    mean_val: float,
    local_mean_std: float,
    thresholds: BrightnessThresholds,
) -> float:
    """Map global mean luminance and tile uniformity to provisional [0.0, 1.0]."""
    cutoff_y = thresholds.score_at_exposure_cutoff
    if mean_val < thresholds.underexposed_mean_max:
        mean_score = _lerp_clamped(
            mean_val, 0.0, thresholds.underexposed_mean_max, 0.0, cutoff_y
        )
    elif mean_val < thresholds.optimal_mean_min:
        mean_score = _lerp_clamped(
            mean_val,
            thresholds.underexposed_mean_max,
            thresholds.optimal_mean_min,
            cutoff_y,
            1.0,
        )
    elif mean_val <= thresholds.optimal_mean_max:
        mean_score = 1.0
    elif mean_val < thresholds.overbright_mean_min:
        mean_score = _lerp_clamped(
            mean_val,
            thresholds.optimal_mean_max,
            thresholds.overbright_mean_min,
            1.0,
            cutoff_y,
        )
    else:
        mean_score = _lerp_clamped(
            mean_val, thresholds.overbright_mean_min, 255.0, cutoff_y, 0.0
        )

    uneven_y = thresholds.score_at_uneven_cutoff
    if local_mean_std <= thresholds.uneven_local_std_min:
        uniformity_score = _lerp_clamped(
            local_mean_std, 0.0, thresholds.uneven_local_std_min, 1.0, uneven_y
        )
    else:
        uniformity_score = _lerp_clamped(
            local_mean_std,
            thresholds.uneven_local_std_min,
            thresholds.uneven_severe_local_std,
            uneven_y,
            0.0,
        )

    return max(0.0, min(1.0, float(min(mean_score, uniformity_score))))


def assess_brightness(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
    thresholds: BrightnessThresholds = DEFAULT_BRIGHTNESS_THRESHOLDS,
) -> BrightnessAssessment:
    """Evaluate global brightness and local illumination uniformity deterministically.

    Does not mutate ``image``.
    """
    y = to_luminance(image, color_order=color_order)

    mean_val = float(np.mean(y, dtype=np.float64))
    std_val = float(np.std(y, dtype=np.float64))
    p5, p50, p95 = (float(v) for v in np.percentile(y, (5.0, 50.0, 95.0)))

    tile_means = _compute_tile_means(
        y,
        grid_rows=thresholds.grid_rows,
        grid_cols=thresholds.grid_cols,
    )
    flat_means = np.asarray(
        [val for row in tile_means for val in row],
        dtype=np.float64,
    )
    local_mean_std = float(np.std(flat_means))
    local_min_mean = float(np.min(flat_means))
    local_max_mean = float(np.max(flat_means))
    local_range = local_max_mean - local_min_mean
    normalized_score = _normalize_brightness_score(mean_val, local_mean_std, thresholds)

    classification: BrightnessClassification
    if mean_val < thresholds.underexposed_mean_max:
        classification = "Underexposed"
    elif mean_val < thresholds.optimal_mean_min:
        classification = "Dim"
    elif mean_val <= thresholds.optimal_mean_max:
        classification = "Optimal"
    elif mean_val < thresholds.overbright_mean_min:
        classification = "Bright"
    else:
        classification = "Overbright"

    is_too_dark = mean_val < thresholds.underexposed_mean_max
    is_too_bright = mean_val >= thresholds.overbright_mean_min
    is_uneven = local_mean_std > thresholds.uneven_local_std_min
    warning = is_too_dark or is_too_bright or is_uneven

    notes = [
        f"Mean luminance {mean_val:.2f} classified as {classification} "
        "(provisional thresholds)"
    ]
    if is_uneven:
        notes.append(
            f"uneven illumination detected (tile std {local_mean_std:.2f} > "
            f"{thresholds.uneven_local_std_min:.1f})"
        )
    else:
        notes.append(f"illumination tile std {local_mean_std:.2f} within uniform range")

    score_basis = (
        "provisional min(mean_exposure_score, uniformity_score) anchored to "
        f"mean [{thresholds.underexposed_mean_max:.1f}, "
        f"{thresholds.optimal_mean_min:.1f}, {thresholds.optimal_mean_max:.1f}, "
        f"{thresholds.overbright_mean_min:.1f}] and tile_std "
        f"[{thresholds.uneven_local_std_min:.1f}, "
        f"{thresholds.uneven_severe_local_std:.1f}]; "
        "uncalibrated heuristic, not a probability"
    )

    return BrightnessAssessment(
        mean=mean_val,
        std=std_val,
        p5=p5,
        p50=p50,
        p95=p95,
        local_mean_std=local_mean_std,
        local_min_mean=local_min_mean,
        local_max_mean=local_max_mean,
        local_range=local_range,
        grid_rows=len(tile_means),
        grid_cols=len(tile_means[0]),
        tile_means=tile_means,
        normalized_score=normalized_score,
        normalized_score_basis=score_basis,
        classification=classification,
        is_too_dark=is_too_dark,
        is_too_bright=is_too_bright,
        is_uneven=is_uneven,
        warning=warning,
        interpretation="; ".join(notes) + ".",
        is_provisional=thresholds.is_provisional,
        calibration_status=thresholds.calibration_status,
    )
