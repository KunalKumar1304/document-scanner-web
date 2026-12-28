"""Global, local, and foreground/background contrast diagnostics (F114, SRS v1.3 §18).

Uses robust statistical measures (RMS contrast, P95-P5 dynamic range, Michelson
contrast, median 4x4 tile P90-P10 local contrast, and Otsu foreground/background
luminance separation) and exposes a provisional normalized heuristic score in
``[0.0, 1.0]`` (``None`` for blank/uniform images) on canonical BT.601 luminance
``Y ∈ [0, 255]``.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from app.quality.luminance import ColorOrder, to_luminance
from app.quality.schemas import ContrastAssessment, ContrastClassification
from app.quality.thresholds import DEFAULT_CONTRAST_THRESHOLDS, ContrastThresholds


def _michelson(low: float, high: float) -> float:
    denom = high + low
    if denom <= 1e-6:
        return 0.0
    value = (high - low) / denom
    return max(0.0, min(1.0, float(value)))


def _lerp_clamped(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    if x1 <= x0:
        return y1 if x >= x1 else y0
    t = max(0.0, min(1.0, (x - x0) / (x1 - x0)))
    return y0 + t * (y1 - y0)


def _piecewise_score(value: float, low_x: float, ideal_x: float, low_y: float) -> float:
    if value <= 0.0:
        return 0.0
    if value < low_x:
        return _lerp_clamped(value, 0.0, low_x, 0.0, low_y)
    return _lerp_clamped(value, low_x, ideal_x, low_y, 1.0)


def _normalize_contrast_score(
    *,
    dynamic_range: float,
    rms_contrast: float,
    delta: float | None,
    thresholds: ContrastThresholds,
) -> float:
    """Compute provisional normalized contrast heuristic score in [0.0, 1.0]."""
    cutoff_y = thresholds.score_at_low_cutoff
    scores = [
        _piecewise_score(
            dynamic_range,
            thresholds.low_dynamic_range_max,
            thresholds.ideal_dynamic_range,
            cutoff_y,
        ),
        _piecewise_score(
            rms_contrast,
            thresholds.low_rms_max,
            thresholds.ideal_rms,
            cutoff_y,
        ),
    ]
    if delta is not None:
        scores.append(
            _piecewise_score(
                delta,
                thresholds.low_separation_max,
                thresholds.ideal_separation,
                cutoff_y,
            )
        )
    return max(0.0, min(1.0, float(min(scores))))


def _compute_tile_contrasts(
    luminance: np.ndarray,
    *,
    grid_rows: int,
    grid_cols: int,
) -> tuple[tuple[tuple[float, ...], ...], float, float]:
    """Compute per-tile P90-P10 range and median local contrast / Michelson."""
    h, w = luminance.shape
    eff_rows = min(h, grid_rows)
    eff_cols = min(w, grid_cols)
    grid: list[tuple[float, ...]] = []
    flat_ranges: list[float] = []
    flat_michelsons: list[float] = []

    for row_band in np.array_split(luminance, eff_rows, axis=0):
        row_values: list[float] = []
        for tile in np.array_split(row_band, eff_cols, axis=1):
            p10, p90 = (float(v) for v in np.percentile(tile, (10.0, 90.0)))
            tile_range = max(0.0, p90 - p10)
            row_values.append(tile_range)
            flat_ranges.append(tile_range)
            flat_michelsons.append(_michelson(p10, p90))
        grid.append(tuple(row_values))

    median_range = float(np.median(np.asarray(flat_ranges, dtype=np.float64)))
    median_michelson = float(np.median(np.asarray(flat_michelsons, dtype=np.float64)))
    return tuple(grid), median_range, median_michelson


def _compute_fg_bg_separation(
    luminance: np.ndarray,
    *,
    min_class_fraction: float,
) -> tuple[float | None, float | None, float | None, float | None, float | None]:
    """Estimate background/foreground separation using Otsu split on 8-bit luma.

    Returns ``(otsu_threshold, background_mean, foreground_mean,
    foreground_fraction, text_background_delta)``. The majority class is treated
    as background so inverted light-on-dark documents behave consistently.
    """
    y_u8 = np.clip(np.rint(luminance), 0.0, 255.0).astype(np.uint8)
    if int(np.min(y_u8)) == int(np.max(y_u8)):
        return None, None, None, None, None

    otsu_val, binary = cv2.threshold(
        y_u8,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    high_mask = binary == 255
    low_mask = ~high_mask

    total_px = luminance.size
    min_count = max(1, int(math.ceil(total_px * min_class_fraction)))
    high_count = int(np.count_nonzero(high_mask))
    low_count = total_px - high_count
    if high_count < min_count or low_count < min_count:
        return None, None, None, None, None

    if high_count >= low_count:
        bg_mask = high_mask
        fg_mask = low_mask
        fg_count = low_count
    else:
        bg_mask = low_mask
        fg_mask = high_mask
        fg_count = high_count

    bg_mean = float(np.mean(luminance[bg_mask], dtype=np.float64))
    fg_mean = float(np.mean(luminance[fg_mask], dtype=np.float64))
    fg_fraction = float(fg_count) / float(total_px)
    delta = abs(bg_mean - fg_mean)
    return float(otsu_val), bg_mean, fg_mean, fg_fraction, delta


def assess_contrast(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
    thresholds: ContrastThresholds = DEFAULT_CONTRAST_THRESHOLDS,
) -> ContrastAssessment:
    """Assess global contrast, local tile contrast, and fg/bg separation.

    Handles blank/uniform images safely without fabricating foreground text
    classes or triggering false low-contrast warnings. Does not mutate ``image``.
    """
    y = to_luminance(image, color_order=color_order)

    rms_contrast = float(np.std(y, dtype=np.float64))
    p5, p95 = (float(v) for v in np.percentile(y, (5.0, 95.0)))
    dynamic_range = max(0.0, p95 - p5)
    michelson_global = _michelson(p5, p95)

    tile_contrasts, local_contrast_median, local_michelson_median = (
        _compute_tile_contrasts(
            y,
            grid_rows=thresholds.grid_rows,
            grid_cols=thresholds.grid_cols,
        )
    )

    is_blank_or_uniform = rms_contrast < thresholds.flat_std_epsilon
    if is_blank_or_uniform:
        otsu_threshold = None
        bg_mean = None
        fg_mean = None
        fg_fraction = None
        delta = None
        normalized_score: float | None = None
        score_basis = (
            "indeterminate: blank or uniform image; contrast score not fabricated"
        )
    else:
        otsu_threshold, bg_mean, fg_mean, fg_fraction, delta = (
            _compute_fg_bg_separation(
                y,
                min_class_fraction=thresholds.min_class_fraction,
            )
        )
        normalized_score = _normalize_contrast_score(
            dynamic_range=dynamic_range,
            rms_contrast=rms_contrast,
            delta=delta,
            thresholds=thresholds,
        )
        delta_clause = (
            f", delta [{thresholds.low_separation_max:.1f}, "
            f"{thresholds.ideal_separation:.1f}]"
            if delta is not None
            else ""
        )
        score_basis = (
            "provisional min of piecewise-linear scores for "
            f"P95-P5 [{thresholds.low_dynamic_range_max:.1f}, "
            f"{thresholds.ideal_dynamic_range:.1f}], "
            f"RMS [{thresholds.low_rms_max:.1f}, {thresholds.ideal_rms:.1f}]"
            f"{delta_clause} with cutoff {thresholds.score_at_low_cutoff:.2f}; "
            "uncalibrated heuristic, not a probability"
        )

    is_low_dynamic_range = dynamic_range < thresholds.low_dynamic_range_max
    is_low_rms = rms_contrast < thresholds.low_rms_max
    is_low_separation = delta is not None and delta < thresholds.low_separation_max
    is_low_local_contrast = local_contrast_median < thresholds.low_local_contrast_max

    classification: ContrastClassification
    if is_blank_or_uniform:
        classification = "Blank or Uniform"
        warning = False
        interpretation = (
            "Luminance is blank or uniform; no foreground/background separation "
            "was computed to avoid fabricating text evidence."
        )
    elif is_low_dynamic_range or is_low_rms or is_low_separation:
        classification = "Low"
        warning = True
        reasons: list[str] = []
        if is_low_dynamic_range:
            reasons.append(
                f"P95-P5={dynamic_range:.2f} < {thresholds.low_dynamic_range_max:.1f}"
            )
        if is_low_rms:
            reasons.append(f"RMS={rms_contrast:.2f} < {thresholds.low_rms_max:.1f}")
        if is_low_separation and delta is not None:
            reasons.append(f"delta={delta:.2f} < {thresholds.low_separation_max:.1f}")
        interpretation = (
            "Low contrast flagged (" + ", ".join(reasons) + "; provisional thresholds)."
        )
    else:
        classification = "Acceptable"
        warning = False
        sep_note = f"{delta:.2f}" if delta is not None else "n/a"
        interpretation = (
            f"Contrast within provisional acceptable range "
            f"(RMS={rms_contrast:.2f}, P95-P5={dynamic_range:.2f}, delta={sep_note})."
        )

    return ContrastAssessment(
        rms_contrast=rms_contrast,
        dynamic_range=dynamic_range,
        p5=p5,
        p95=p95,
        michelson_global=michelson_global,
        local_contrast_median=local_contrast_median,
        local_michelson_median=local_michelson_median,
        grid_rows=len(tile_contrasts),
        grid_cols=len(tile_contrasts[0]),
        tile_contrasts=tile_contrasts,
        otsu_threshold=otsu_threshold,
        background_mean=bg_mean,
        foreground_mean=fg_mean,
        foreground_fraction=fg_fraction,
        text_background_delta=delta,
        is_blank_or_uniform=is_blank_or_uniform,
        normalized_score=normalized_score,
        normalized_score_basis=score_basis,
        is_low_dynamic_range=is_low_dynamic_range,
        is_low_rms=is_low_rms,
        is_low_separation=is_low_separation,
        is_low_local_contrast=is_low_local_contrast,
        classification=classification,
        warning=warning,
        interpretation=interpretation,
        is_provisional=thresholds.is_provisional,
        calibration_status=thresholds.calibration_status,
    )
