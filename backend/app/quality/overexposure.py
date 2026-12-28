"""Overexposure and localized glare diagnostics (F113, SRS v1.3 §18).

Uses explainable classical image statistics on canonical BT.601 luminance
``Y ∈ [0, 255]`` to separate:
- legitimate evenly lit white document backgrounds with crisp dark content,
- widespread overexposure / highlight clipping, and
- compact localized glare clusters and whether they interrupt text-bearing regions.

P9-S1-R03 correction:
    A white-background heuristic (``paper >= 250``, low mid-tone paper, crisp
    dark content) no longer suppresses localized glare detection. When a page
    exhibits a white-background signature, connected-component glare inspection
    still runs on the pure-clipped mask (``Y >= thresholds.pure_clipped_level``),
    requiring surrounding unclipped bright paper
    (``ring_median >= thresholds.white_bg_min_ring_paper_luminance``) and positive
    contrast (``ring_contrast >= thresholds.pure_clip_surrounding_contrast_min``),
    while masking only the pure-clipped rim from Sobel edge evidence so dark text
    strokes remain visible. Fundamental limit: if unlit paper and glare are both
    identically clipped at ``255``, they are intensity-indistinguishable without
    semantic/OCR cues.

No OCR or learned models are used.
"""

from __future__ import annotations

import cv2
import numpy as np

from app.quality.luminance import ColorOrder, resize_to_max_edge, to_luminance
from app.quality.schemas import (
    GlareCluster,
    OverexposureAssessment,
    OverexposureClassification,
)
from app.quality.thresholds import (
    DEFAULT_OVEREXPOSURE_THRESHOLDS,
    OverexposureThresholds,
)


def _compute_interior_mask(
    height: int,
    width: int,
    margin_fraction: float,
) -> np.ndarray:
    """Return boolean mask marking the non-margin document interior."""
    interior = np.ones((height, width), dtype=bool)
    if margin_fraction <= 0.0:
        return interior
    pad_y = int(round(height * margin_fraction))
    pad_x = int(round(width * margin_fraction))
    if 2 * pad_y >= height:
        pad_y = 0
    if 2 * pad_x >= width:
        pad_x = 0
    if pad_y > 0:
        interior[:pad_y, :] = False
        interior[height - pad_y :, :] = False
    if pad_x > 0:
        interior[:, :pad_x] = False
        interior[:, width - pad_x :] = False
    return interior


def _build_text_edge_evidence(
    work: np.ndarray,
    exclude_mask_u8: np.ndarray,
    thresholds: OverexposureThresholds,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute non-glare-rim Sobel edge mask and per-tile text-bearing boolean grid."""
    gx = cv2.Sobel(work, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(work, cv2.CV_32F, 0, 1, ksize=3)
    grad_mag = cv2.magnitude(gx, gy)

    # Exclude pixels immediately adjacent to candidate glare regions so the sharp
    # rim of a flash spot on blank paper is not mistaken for printed text edges.
    pad = thresholds.glare_ring_inner_pad_px
    rim_k = 2 * pad + 1
    rim_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rim_k, rim_k))
    excluded_rim = cv2.dilate(exclude_mask_u8, rim_kernel) > 0
    edge_mask = (grad_mag >= thresholds.text_gradient_threshold) & (~excluded_rim)

    h, w = work.shape
    eff_rows = min(h, thresholds.grid_rows)
    eff_cols = min(w, thresholds.grid_cols)
    tile_flags = np.zeros((eff_rows, eff_cols), dtype=bool)
    row_indices = np.array_split(np.arange(h), eff_rows)
    col_indices = np.array_split(np.arange(w), eff_cols)
    for r_idx, rows in enumerate(row_indices):
        for c_idx, cols in enumerate(col_indices):
            non_sat_sub = ~excluded_rim[np.ix_(rows, cols)]
            valid_count = int(np.count_nonzero(non_sat_sub))
            if valid_count == 0:
                tile_flags[r_idx, c_idx] = False
                continue
            edge_count = int(np.count_nonzero(edge_mask[np.ix_(rows, cols)]))
            density = float(edge_count) / float(valid_count)
            tile_flags[r_idx, c_idx] = density >= thresholds.text_tile_edge_density_min

    return edge_mask, tile_flags


def _cluster_overlaps_text_tile(
    comp_mask: np.ndarray,
    tile_flags: np.ndarray,
) -> bool:
    """Return True if a component intersects any text-bearing grid tile."""
    h, w = comp_mask.shape
    eff_rows, eff_cols = tile_flags.shape
    row_indices = np.array_split(np.arange(h), eff_rows)
    col_indices = np.array_split(np.arange(w), eff_cols)
    for r_idx, rows in enumerate(row_indices):
        for c_idx, cols in enumerate(col_indices):
            if tile_flags[r_idx, c_idx] and bool(np.any(comp_mask[np.ix_(rows, cols)])):
                return True
    return False


def _detect_localized_clusters(
    work: np.ndarray,
    candidate_mask: np.ndarray,
    interior_mask: np.ndarray,
    thresholds: OverexposureThresholds,
    *,
    min_ring_contrast: float,
    min_ring_median: float | None = None,
) -> tuple[list[GlareCluster], float]:
    """Identify compact interior highlight clusters brighter than surroundings."""
    h, w = work.shape
    total_px = h * w
    interior_cand_u8 = (candidate_mask & interior_mask).astype(np.uint8)
    cand_u8 = candidate_mask.astype(np.uint8)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
        interior_cand_u8,
        connectivity=8,
    )
    if num_labels <= 1:
        return [], 0.0

    areas = stats[1:, cv2.CC_STAT_AREA]
    largest_area_pct = (float(np.max(areas)) / float(total_px)) * 100.0

    if min(h, w) < 3:
        return [], largest_area_pct

    min_cluster_px = max(
        thresholds.glare_min_cluster_area_px,
        int(round(total_px * thresholds.glare_min_cluster_area_fraction)),
    )
    edge_mask, tile_flags = _build_text_edge_evidence(work, cand_u8, thresholds)

    inner_k = 2 * thresholds.glare_ring_inner_pad_px + 1
    outer_k = 2 * thresholds.glare_ring_outer_pad_px + 1
    inner_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (inner_k, inner_k))
    outer_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (outer_k, outer_k))

    clusters: list[GlareCluster] = []
    for label_id in range(1, num_labels):
        area_px = int(stats[label_id, cv2.CC_STAT_AREA])
        if area_px < min_cluster_px:
            continue
        area_fraction = float(area_px) / float(total_px)
        if area_fraction > thresholds.glare_max_cluster_area_fraction:
            continue

        x = int(stats[label_id, cv2.CC_STAT_LEFT])
        y0 = int(stats[label_id, cv2.CC_STAT_TOP])
        bw = int(stats[label_id, cv2.CC_STAT_WIDTH])
        bh = int(stats[label_id, cv2.CC_STAT_HEIGHT])

        # Operate on a padded ROI to keep morphological dilation cheap on large pages.
        pad = thresholds.glare_ring_outer_pad_px + 1
        rx0 = max(0, x - pad)
        ry0 = max(0, y0 - pad)
        rx1 = min(w, x + bw + pad)
        ry1 = min(h, y0 + bh + pad)

        comp_roi = (labels[ry0:ry1, rx0:rx1] == label_id).astype(np.uint8)
        cand_roi = candidate_mask[ry0:ry1, rx0:rx1]
        work_roi = work[ry0:ry1, rx0:rx1]
        edge_roi = edge_mask[ry0:ry1, rx0:rx1]

        comp_bool = comp_roi > 0
        comp_mean = float(np.mean(work_roi[comp_bool], dtype=np.float64))

        # Surrounding non-candidate ring for background-luminance contrast check.
        outer_dilated = cv2.dilate(comp_roi, outer_kernel) > 0
        inner_dilated = cv2.dilate(comp_roi, inner_kernel) > 0
        ring_mask = outer_dilated & (~cand_roi)
        if np.any(ring_mask):
            ring_median: float | None = float(np.median(work_roi[ring_mask]))
            ring_contrast = comp_mean - ring_median
        else:
            ring_median = None
            ring_contrast = 0.0

        if min_ring_median is not None and (
            ring_median is None or ring_median < min_ring_median
        ):
            continue
        if ring_contrast < min_ring_contrast:
            continue

        # Outer band (beyond inner rim pad) for text-stroke proximity check.
        outer_band = outer_dilated & (~inner_dilated) & (~cand_roi)
        outer_band_count = int(np.count_nonzero(outer_band))
        if outer_band_count > 0:
            outer_edge_density = float(np.count_nonzero(edge_roi & outer_band)) / float(
                outer_band_count
            )
        else:
            outer_edge_density = 0.0

        comp_full = labels == label_id
        overlaps_tile = _cluster_overlaps_text_tile(comp_full, tile_flags)
        overlaps_text = overlaps_tile or (
            outer_edge_density >= thresholds.text_outer_ring_edge_density_min
        )

        clusters.append(
            GlareCluster(
                bbox=(x, y0, bw, bh),
                area_px=area_px,
                area_percent=area_fraction * 100.0,
                mean_luminance=comp_mean,
                ring_median_luminance=ring_median,
                ring_contrast=ring_contrast,
                overlaps_text_region=overlaps_text,
                outer_ring_edge_density=outer_edge_density,
            )
        )

    clusters.sort(key=lambda c: (-c.area_px, c.bbox))
    return clusters, largest_area_pct


def _lerp_clamped(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    if x1 <= x0:
        return y1 if x >= x1 else y0
    t = max(0.0, min(1.0, (x - x0) / (x1 - x0)))
    return y0 + t * (y1 - y0)


def _normalize_overexposure_score(
    *,
    effective_saturated_pct: float,
    has_localized_glare: bool,
    text_region_clipped: bool,
    text_overlapping_glare_count: int,
    thresholds: OverexposureThresholds,
) -> float:
    """Compute provisional normalized overexposure heuristic score in [0.0, 1.0]."""
    widespread = thresholds.widespread_saturated_percent_min
    severe = thresholds.severe_saturated_percent
    cutoff_y = thresholds.score_at_widespread_cutoff

    if effective_saturated_pct <= 0.0:
        sat_score = 1.0
    elif effective_saturated_pct < widespread:
        sat_score = _lerp_clamped(
            effective_saturated_pct, 0.0, widespread, 1.0, cutoff_y
        )
    else:
        sat_score = _lerp_clamped(
            effective_saturated_pct, widespread, severe, cutoff_y, 0.0
        )

    if text_region_clipped:
        extra_penalty = min(0.8, 0.25 * max(0, text_overlapping_glare_count - 1))
        score = min(sat_score, thresholds.score_cap_text_glare) * (1.0 - extra_penalty)
    elif has_localized_glare:
        score = sat_score - thresholds.score_penalty_blank_glare
    else:
        score = sat_score
    return max(0.0, min(1.0, float(score)))


def assess_overexposure(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
    thresholds: OverexposureThresholds = DEFAULT_OVEREXPOSURE_THRESHOLDS,
) -> OverexposureAssessment:
    """Detect saturation, widespread overexposure, and localized glare clusters.

    Distinguishes clean evenly lit white paper backgrounds (high saturation,
    negligible mid-tone paper, crisp dark ink, no localized pure-clipped glare)
    from destructive glare or blown-out overexposure. Does not mutate ``image``.
    """
    y = to_luminance(image, color_order=color_order)
    orig_h, orig_w = y.shape
    work, scale_factor = resize_to_max_edge(y, thresholds.working_max_edge)
    work_h, work_w = work.shape

    sat_mask = work >= thresholds.saturated_level
    pure_mask = work >= thresholds.pure_clipped_level
    interior_mask = _compute_interior_mask(work_h, work_w, thresholds.margin_fraction)
    margin_mask = ~interior_mask

    saturated_pct = float(np.mean(sat_mask, dtype=np.float64)) * 100.0
    pure_clipped_pct = float(np.mean(pure_mask, dtype=np.float64)) * 100.0

    interior_vals = work[interior_mask]
    interior_sat_pct = float(np.mean(sat_mask[interior_mask], dtype=np.float64)) * 100.0
    if np.any(margin_mask):
        margin_sat_pct = float(np.mean(sat_mask[margin_mask], dtype=np.float64)) * 100.0
    else:
        margin_sat_pct = 0.0

    midtone_paper_mask = (interior_vals >= thresholds.midtone_paper_low) & (
        interior_vals < thresholds.saturated_level
    )
    dark_content_mask = interior_vals < thresholds.midtone_paper_low
    midtone_paper_pct = float(np.mean(midtone_paper_mask, dtype=np.float64)) * 100.0
    dark_content_pct = float(np.mean(dark_content_mask, dtype=np.float64)) * 100.0

    likely_white_background = (
        interior_sat_pct >= thresholds.white_bg_min_saturated_percent
        and midtone_paper_pct <= thresholds.white_bg_max_midtone_percent
        and dark_content_pct >= thresholds.white_bg_min_dark_content_percent
    )

    if likely_white_background:
        # P9-S1-R03: still inspect compact pure-clipped clusters (Y >= 254.5)
        # sitting on unclipped white paper (ring_median >= 200) so flash glare
        # over text on white documents is not silently suppressed.
        clusters, pure_largest_pct = _detect_localized_clusters(
            work,
            pure_mask,
            interior_mask,
            thresholds,
            min_ring_contrast=thresholds.pure_clip_surrounding_contrast_min,
            min_ring_median=thresholds.white_bg_min_ring_paper_luminance,
        )
        interior_sat_u8 = (sat_mask & interior_mask).astype(np.uint8)
        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(
            interior_sat_u8,
            connectivity=8,
        )
        sat_largest_pct = (
            (float(np.max(stats[1:, cv2.CC_STAT_AREA])) / float(work_h * work_w))
            * 100.0
            if num_labels > 1
            else 0.0
        )
        largest_area_pct = max(sat_largest_pct, pure_largest_pct)
    else:
        clusters, largest_area_pct = _detect_localized_clusters(
            work,
            sat_mask,
            interior_mask,
            thresholds,
            min_ring_contrast=thresholds.glare_surrounding_contrast_min,
        )

    glare_count = len(clusters)
    text_overlap_count = sum(1 for c in clusters if c.overlaps_text_region)
    has_localized_glare = glare_count >= thresholds.glare_cluster_count_warning_min
    text_region_clipped = text_overlap_count > 0

    is_widespread_overexposure = (
        interior_sat_pct > thresholds.widespread_saturated_percent_min
        and not likely_white_background
    )
    warning = is_widespread_overexposure or text_region_clipped

    effective_sat_pct = (
        sum(c.area_percent for c in clusters)
        if likely_white_background
        else interior_sat_pct
    )
    normalized_score = _normalize_overexposure_score(
        effective_saturated_pct=effective_sat_pct,
        has_localized_glare=has_localized_glare,
        text_region_clipped=text_region_clipped,
        text_overlapping_glare_count=text_overlap_count,
        thresholds=thresholds,
    )

    classification: OverexposureClassification
    if is_widespread_overexposure and has_localized_glare:
        classification = "Severe Glare and Overexposure"
    elif is_widespread_overexposure:
        classification = "Widespread Overexposure"
    elif has_localized_glare:
        classification = "Localized Glare"
    elif likely_white_background:
        classification = "White Background"
    else:
        classification = "Normal"

    if classification == "White Background":
        interpretation = (
            f"High saturation ({interior_sat_pct:.1f}% interior) is consistent with "
            "an evenly lit white document background with unclipped dark content "
            f"(mid-tone paper {midtone_paper_pct:.1f}%, dark content "
            f"{dark_content_pct:.1f}%; no localized pure-clipped glare detected; "
            "provisional heuristic)."
        )
    elif classification == "Severe Glare and Overexposure":
        interpretation = (
            f"Widespread interior saturation ({interior_sat_pct:.1f}% > "
            f"{thresholds.widespread_saturated_percent_min:.1f}%) with "
            f"{glare_count} localized glare cluster(s), {text_overlap_count} "
            "overlapping text-bearing regions (provisional thresholds)."
        )
    elif classification == "Widespread Overexposure":
        interpretation = (
            f"Widespread interior saturation ({interior_sat_pct:.1f}% > "
            f"{thresholds.widespread_saturated_percent_min:.1f}%) without clean "
            "white-background characteristics (provisional thresholds)."
        )
    elif classification == "Localized Glare":
        overlap_note = (
            f"{text_overlap_count} overlapping text-bearing region(s)"
            if text_region_clipped
            else "no detected text-region overlap"
        )
        bg_note = " on white-background page" if likely_white_background else ""
        interpretation = (
            f"Detected {glare_count} localized bright cluster(s){bg_note} with "
            f"{overlap_note} (interior saturation {interior_sat_pct:.1f}%, "
            f"pure clipped {pure_clipped_pct:.1f}%; provisional thresholds)."
        )
    else:
        interpretation = (
            f"Interior saturation {interior_sat_pct:.1f}% within provisional range "
            "with no localized glare clusters detected."
        )

    sat_metric_name = (
        "localized_pure_clipped_cluster_area_percent"
        if likely_white_background
        else "interior_saturated_percent"
    )
    score_basis = (
        f"provisional saturation penalty on {sat_metric_name} "
        f"[0%->1.00, {thresholds.widespread_saturated_percent_min:.1f}%->"
        f"{thresholds.score_at_widespread_cutoff:.2f}, "
        f"{thresholds.severe_saturated_percent:.1f}%->0.00] "
        f"with text-glare cap {thresholds.score_cap_text_glare:.2f} / "
        f"blank-glare penalty {thresholds.score_penalty_blank_glare:.2f}; "
        "uncalibrated heuristic, not a probability"
    )

    return OverexposureAssessment(
        saturated_percent=saturated_pct,
        interior_saturated_percent=interior_sat_pct,
        margin_saturated_percent=margin_sat_pct,
        pure_clipped_percent=pure_clipped_pct,
        midtone_paper_percent=midtone_paper_pct,
        dark_content_percent=dark_content_pct,
        largest_cluster_area_percent=largest_area_pct,
        localized_glare_cluster_count=glare_count,
        text_overlapping_glare_count=text_overlap_count,
        clusters=tuple(clusters),
        original_width=orig_w,
        original_height=orig_h,
        working_width=work_w,
        working_height=work_h,
        scale_factor=scale_factor,
        normalized_score=normalized_score,
        normalized_score_basis=score_basis,
        likely_white_background=likely_white_background,
        has_localized_glare=has_localized_glare,
        is_widespread_overexposure=is_widespread_overexposure,
        text_region_clipped=text_region_clipped,
        classification=classification,
        warning=warning,
        interpretation=interpretation,
        is_provisional=thresholds.is_provisional,
        calibration_status=thresholds.calibration_status,
    )
