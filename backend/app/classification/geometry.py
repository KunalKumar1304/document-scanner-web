"""Geometric and outer-border feature extraction (Phase 9 Stage 3, F117–F121).

Computes smooth, resolution-normalized aspect-ratio cues, page occupancy, margins,
outer frame coverage, and decorative/double-border strength from canonical grayscale
and binary ink masks. No OCR, learned models, or mutations of caller arrays.
"""

from __future__ import annotations

import cv2
import numpy as np

from app.classification.schemas import GeometricFeatures, OrientationKind


def clamp01(value: float) -> float:
    """Clamp a scalar float into ``[0.0, 1.0]``."""
    if value <= 0.0:
        return 0.0
    if value >= 1.0:
        return 1.0
    return float(value)


def trapezoid_score(
    value: float,
    low_zero: float,
    low_full: float,
    high_full: float,
    high_zero: float,
) -> float:
    """Smooth piecewise-linear plateau membership in ``[0.0, 1.0]``."""
    if value <= low_zero or value >= high_zero:
        return 0.0
    if low_full <= value <= high_full:
        return 1.0
    if value < low_full:
        return clamp01((value - low_zero) / max(1e-6, low_full - low_zero))
    return clamp01((high_zero - value) / max(1e-6, high_zero - high_full))


def _band_line_presence(mask: np.ndarray, *, axis: int) -> float:
    """Estimate max continuous line coverage ratio across a thin strip."""
    if mask.size == 0:
        return 0.0
    projection = np.mean(mask > 0, axis=axis)
    return float(np.max(projection)) if projection.size else 0.0


def _measure_border_thickness(
    top_band: np.ndarray,
    bottom_band: np.ndarray,
    left_band: np.ndarray,
    right_band: np.ndarray,
    min_dim: int,
) -> float:
    """Estimate normalized average thickness of strong border lines."""
    thicknesses: list[float] = []
    for band, axis in (
        (top_band, 1),
        (bottom_band, 1),
        (left_band, 0),
        (right_band, 0),
    ):
        if band.size == 0:
            continue
        proj = np.mean(band > 0, axis=axis)
        strong = int(np.sum(proj >= 0.45))
        if strong > 0:
            thicknesses.append(float(strong))
    if not thicknesses:
        return 0.0
    return clamp01((sum(thicknesses) / len(thicknesses)) / max(1.0, float(min_dim)))


def _measure_outer_border(
    ink_mask: np.ndarray,
) -> tuple[bool, float, float, float]:
    """Measure outer frame coverage, thickness, and decorative double/ornate score."""
    h, w = ink_mask.shape
    min_dim = max(1, min(h, w))
    # Dilate gently so thin borders tilted by mild skew/perspective remain connected.
    dilated = cv2.dilate(ink_mask, np.ones((3, 3), dtype=np.uint8), iterations=1)

    outer_y = max(3, int(round(h * 0.12)))
    outer_x = max(3, int(round(w * 0.12)))

    top_band = dilated[:outer_y, :]
    bottom_band = dilated[h - outer_y :, :]
    left_band = dilated[:, :outer_x]
    right_band = dilated[:, w - outer_x :]

    top_cov = _band_line_presence(top_band, axis=1)
    bot_cov = _band_line_presence(bottom_band, axis=1)
    left_cov = _band_line_presence(left_band, axis=0)
    right_cov = _band_line_presence(right_band, axis=0)

    # Also evaluate largest external contour covering most of the page for mild tilt.
    contour_cov = 0.0
    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if contours:
        page_area = float(h * w)
        best = max(contours, key=cv2.contourArea)
        area = float(cv2.contourArea(best))
        bx, by, bw, bh = cv2.boundingRect(best)
        rect_area = float(max(1, bw * bh))
        rectangularity = area / rect_area
        if area >= 0.45 * page_area and rectangularity >= 0.72:
            peri = float(cv2.arcLength(best, True))
            approx = cv2.approxPolyDP(best, 0.035 * peri, True)
            if 4 <= len(approx) <= 8:
                contour_cov = clamp01(area / (0.85 * page_area))

    band_cov = (top_cov + bot_cov + left_cov + right_cov) / 4.0
    sides_present = sum(1 for c in (top_cov, bot_cov, left_cov, right_cov) if c >= 0.50)
    outer_border_coverage = clamp01(max(band_cov, 0.85 * contour_cov))
    has_outer_border = bool(
        (sides_present == 4 and band_cov >= 0.55)
        or (sides_present >= 3 and contour_cov >= 0.70)
    )

    thickness_norm = _measure_border_thickness(
        top_band, bottom_band, left_band, right_band, min_dim
    )

    # Decorative border: double parallel frame lines or ornate edge clusters strictly
    # inside the outer frame band (2%–15% from page edges), distinct from a single
    # plain card outline.
    decorative_score = 0.0
    if has_outer_border or sides_present >= 3:
        double_sides = 0
        for band, axis in (
            (ink_mask[:outer_y, :], 1),
            (ink_mask[h - outer_y :, :], 1),
            (ink_mask[:, :outer_x], 0),
            (ink_mask[:, w - outer_x :], 0),
        ):
            if band.size == 0:
                continue
            proj = np.mean(band > 0, axis=axis)
            active = proj >= 0.40
            # Count separated runs along the normal to detect double/triple frame lines.
            runs = 0
            in_run = False
            gap = 0
            for flag in active:
                if flag:
                    if not in_run:
                        runs += 1
                        in_run = True
                    gap = 0
                elif in_run:
                    gap += 1
                    if gap >= 2:
                        in_run = False
            if runs >= 2:
                double_sides += 1

        double_frame_cue = clamp01(double_sides / 3.0)

        # Secondary ornate cue: corner motifs strictly inside outer border margin
        # (<= 11% from edges) and only when a double frame or heavy ornate ring
        # exists, so ID-card text/photo near corners does not mimic certificate art.
        corner_y = max(6, int(round(h * 0.11)))
        corner_x = max(6, int(round(w * 0.11)))
        corner_mask = np.zeros_like(ink_mask)
        corner_mask[:corner_y, :corner_x] = ink_mask[:corner_y, :corner_x]
        corner_mask[:corner_y, w - corner_x :] = ink_mask[:corner_y, w - corner_x :]
        corner_mask[h - corner_y :, :corner_x] = ink_mask[h - corner_y :, :corner_x]
        corner_mask[h - corner_y :, w - corner_x :] = ink_mask[
            h - corner_y :, w - corner_x :
        ]
        n_labels, _, stats, _ = cv2.connectedComponentsWithStats(corner_mask)
        ornament_count = sum(
            1
            for lbl in range(1, n_labels)
            if 10 <= int(stats[lbl, cv2.CC_STAT_AREA]) <= int(0.008 * h * w)
        )
        ornate_cue = clamp01((ornament_count - 4) / 8.0) if double_sides >= 2 else 0.0
        thickness_cue = (
            clamp01((thickness_norm - 0.010) / 0.020) if double_sides >= 2 else 0.0
        )
        decorative_score = clamp01(
            (0.65 * double_frame_cue + 0.25 * ornate_cue + 0.10 * thickness_cue)
            * clamp01(outer_border_coverage / 0.70)
        )

    return has_outer_border, outer_border_coverage, thickness_norm, decorative_score


def extract_geometric_features(
    ink_mask: np.ndarray,
    *,
    original_width: int,
    original_height: int,
    scale_factor: float,
) -> GeometricFeatures:
    """Extract geometric and border/frame cues from a working binary ink mask."""
    wh, ww = ink_mask.shape
    aspect_hw = float(original_height) / float(max(1, original_width))
    aspect_wh = float(original_width) / float(max(1, original_height))
    long_short = max(aspect_hw, aspect_wh)

    if original_width > original_height * 1.05:
        orientation: OrientationKind = "landscape"
    elif original_height > original_width * 1.05:
        orientation = "portrait"
    else:
        orientation = "square"

    # Robust foreground occupancy & margins (ignore 1–2 px noise specks).
    ys, xs = np.nonzero(ink_mask > 0)
    if ys.size >= 16:
        y_lo, y_hi = np.percentile(ys, [2.0, 98.0])
        x_lo, x_hi = np.percentile(xs, [2.0, 98.0])
        margin_top = clamp01(float(y_lo) / float(max(1, wh)))
        margin_bottom = clamp01(float(wh - 1 - y_hi) / float(max(1, wh)))
        margin_left = clamp01(float(x_lo) / float(max(1, ww)))
        margin_right = clamp01(float(ww - 1 - x_hi) / float(max(1, ww)))
        span_h = max(0.0, float(y_hi - y_lo + 1.0)) / float(max(1, wh))
        span_w = max(0.0, float(x_hi - x_lo + 1.0)) / float(max(1, ww))
        occupancy = clamp01(span_h * span_w)
    else:
        margin_top = margin_bottom = margin_left = margin_right = 0.5
        occupancy = 0.0

    has_border, border_cov, border_thick, decorative_score = _measure_outer_border(
        ink_mask
    )

    # Smooth aspect-ratio cues using long/short ratio for rotation resilience.
    compact_card_score = trapezoid_score(long_short, 1.32, 1.46, 1.68, 1.98)
    standard_page_score = trapezoid_score(long_short, 1.08, 1.24, 1.46, 1.68)
    # Full credit for elongated portrait strip (H/W >= 1.8); partial credit when
    # rotated 90° so rotated receipts remain distinguishable from pages.
    portrait_receipt_score = trapezoid_score(aspect_hw, 1.60, 1.95, 20.0, 30.0)
    rotated_receipt_score = 0.85 * trapezoid_score(aspect_wh, 1.65, 2.00, 20.0, 30.0)
    receipt_ratio_score = max(portrait_receipt_score, rotated_receipt_score)

    return GeometricFeatures(
        original_width=original_width,
        original_height=original_height,
        working_width=ww,
        working_height=wh,
        scale_factor=scale_factor,
        aspect_ratio_hw=aspect_hw,
        aspect_ratio_wh=aspect_wh,
        long_short_ratio=long_short,
        orientation=orientation,
        region_occupancy=occupancy,
        margin_top=margin_top,
        margin_bottom=margin_bottom,
        margin_left=margin_left,
        margin_right=margin_right,
        has_outer_border=has_border,
        outer_border_coverage=border_cov,
        outer_border_thickness_norm=border_thick,
        decorative_border_score=decorative_score,
        compact_card_ratio_score=compact_card_score,
        standard_page_ratio_score=standard_page_score,
        receipt_ratio_score=receipt_ratio_score,
    )
