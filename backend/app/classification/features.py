"""Classical feature-extraction orchestrator (Phase 9 Stage 3, F117–F121).

Reuses canonical BT.601 luminance conversion and area downscaling from
``app.quality.luminance`` (zero duplicated validation or conversion logic) to keep
classification deterministic, resolution-controlled, non-mutating, and free of OCR,
learned models, FastAPI, Pydantic, and GPU dependencies.
"""

from __future__ import annotations

import cv2
import numpy as np

from app.classification.geometry import clamp01, extract_geometric_features
from app.classification.layout import extract_layout_features
from app.classification.schemas import (
    CLASSIFICATION_FEATURE_VERSION,
    DEFAULT_CLASSIFICATION_CONFIG,
    ClassificationConfig,
    DocumentFeatures,
    GeometricFeatures,
    LayoutFeatures,
    StructuralFeatures,
)
from app.quality.luminance import ColorOrder, resize_to_max_edge, to_luminance_uint8


def _empty_features(
    orig_w: int,
    orig_h: int,
    work_w: int,
    work_h: int,
    scale_factor: float,
    lum_std: float,
    dyn_range: float,
    reason: str,
) -> DocumentFeatures:
    aspect_hw = float(orig_h) / float(max(1, orig_w))
    aspect_wh = float(orig_w) / float(max(1, orig_h))
    orientation = (
        "landscape"
        if orig_w > orig_h * 1.05
        else ("portrait" if orig_h > orig_w * 1.05 else "square")
    )
    return DocumentFeatures(
        geometry=GeometricFeatures(
            original_width=orig_w,
            original_height=orig_h,
            working_width=work_w,
            working_height=work_h,
            scale_factor=scale_factor,
            aspect_ratio_hw=aspect_hw,
            aspect_ratio_wh=aspect_wh,
            long_short_ratio=max(aspect_hw, aspect_wh),
            orientation=orientation,
            region_occupancy=0.0,
            margin_top=0.5,
            margin_bottom=0.5,
            margin_left=0.5,
            margin_right=0.5,
            has_outer_border=False,
            outer_border_coverage=0.0,
            outer_border_thickness_norm=0.0,
            decorative_border_score=0.0,
            compact_card_ratio_score=0.0,
            standard_page_ratio_score=0.0,
            receipt_ratio_score=0.0,
        ),
        structural=StructuralFeatures(
            horizontal_line_density=0.0,
            vertical_line_density=0.0,
            h_line_count=0,
            v_line_count=0,
            intersection_count=0,
            grid_cell_count=0,
            grid_regularity=0.0,
            table_grid_score=0.0,
            checkbox_count=0,
            checkbox_score=0.0,
            field_box_count=0,
            field_box_score=0.0,
            underline_count=0,
            underline_score=0.0,
        ),
        layout=LayoutFeatures(
            ink_density=0.0,
            text_region_density=0.0,
            text_line_count=0,
            mean_line_width_ratio=0.0,
            max_line_width_ratio=0.0,
            active_col_width_ratio=0.0,
            center_symmetry_score=0.0,
            prose_paragraph_score=0.0,
            sparse_field_band_score=0.0,
            top_letterhead_margin_score=0.0,
            salutation_signature_spacing_score=0.0,
            item_price_row_score=0.0,
            aligned_amount_col_score=0.0,
            footer_totals_score=0.0,
            signature_area_score=0.0,
            photo_box_score=0.0,
            seal_emblem_score=0.0,
            label_field_alternation_score=0.0,
            narrow_column_score=0.0,
        ),
        luminance_std=lum_std,
        dynamic_range=dyn_range,
        is_blank_or_low_info=True,
        low_info_reason=reason,
        feature_version=CLASSIFICATION_FEATURE_VERSION,
    )


def _binarize_ink(gray_u8: np.ndarray) -> np.ndarray:
    """Produce a binary foreground ink mask (255 = ink/line/graphic, 0 = paper)."""
    h, w = gray_u8.shape
    smooth = cv2.GaussianBlur(gray_u8, (3, 3), 0)
    block = max(15, int(round(min(h, w) * 0.05))) | 1
    if block >= min(h, w):
        block = max(3, (min(h, w) - 1) | 1)
    adapt = cv2.adaptiveThreshold(
        smooth,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        block,
        10,
    )
    # Complement adaptive thresholding with global Otsu for solid dark fills
    # (e.g., ID photo regions or filled seals) when paper background is light.
    p50 = float(np.percentile(smooth, 50.0))
    if p50 > 127.0:
        otsu_t, otsu = cv2.threshold(
            smooth, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU
        )
        otsu_frac = float(np.mean(otsu > 0))
        if (p50 - float(otsu_t)) >= 20.0 and otsu_frac <= 0.45:
            return cv2.bitwise_or(adapt, otsu)
    return adapt


def _count_distinct_lines(
    line_mask: np.ndarray,
    *,
    axis: int,
    min_span_frac: float,
) -> tuple[int, list[int]]:
    """Count merged structural lines spanning >= ``min_span_frac`` of axis length."""
    proj = np.mean(line_mask > 0, axis=axis)
    active = proj >= min_span_frac
    positions: list[int] = []
    start: int | None = None
    gap = 0
    for idx, flag in enumerate(active):
        if flag:
            if start is None:
                start = idx
            gap = 0
        elif start is not None:
            gap += 1
            if gap >= 4:
                end = idx - gap
                positions.append((start + end) // 2)
                start = None
                gap = 0
    if start is not None:
        positions.append((start + len(active) - 1 - gap) // 2)
    return len(positions), positions


def _spacing_regularity(positions: list[int]) -> float:
    """Measure consistency of spacing between ordered line positions in [0, 1]."""
    if len(positions) < 3:
        return 0.0
    gaps = np.diff(np.sort(np.asarray(positions, dtype=np.float32)))
    mean_gap = float(np.mean(gaps))
    if mean_gap <= 1e-6:
        return 0.0
    cv = float(np.std(gaps)) / mean_gap
    return clamp01(1.0 - cv / 0.85)


def _extract_structural_features(
    ink_mask: np.ndarray,
) -> tuple[StructuralFeatures, np.ndarray]:
    """Extract morphological line, grid, intersection, box, checkbox, underline cues."""
    h, w = ink_mask.shape
    min_dim = max(1, min(h, w))
    # Slight dilation preserves line connectivity under mild skew/perspective.
    skew_tol = cv2.dilate(ink_mask, np.ones((3, 3), dtype=np.uint8), iterations=1)

    h_len = max(18, int(round(w * 0.065)))
    v_len = max(18, int(round(h * 0.065)))
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (h_len, 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, v_len))

    h_lines = cv2.morphologyEx(skew_tol, cv2.MORPH_OPEN, h_kernel)
    v_lines = cv2.morphologyEx(skew_tol, cv2.MORPH_OPEN, v_kernel)
    # Re-mask to near actual ink strokes so thickness is not overstated.
    h_lines = cv2.bitwise_and(h_lines, skew_tol)
    v_lines = cv2.bitwise_and(v_lines, skew_tol)

    h_density = float(np.mean(h_lines > 0))
    v_density = float(np.mean(v_lines > 0))

    h_count, h_pos = _count_distinct_lines(h_lines, axis=1, min_span_frac=0.22)
    v_count, v_pos = _count_distinct_lines(v_lines, axis=0, min_span_frac=0.18)

    # Interior line counts exclude lines hugging the outer 5% frame margin.
    int_h_pos = [p for p in h_pos if 0.06 * h <= p <= 0.94 * h]
    int_v_pos = [p for p in v_pos if 0.06 * w <= p <= 0.94 * w]

    # Line intersections (suppressing the 4 outer border corners).
    inter_mask = cv2.bitwise_and(
        cv2.dilate(h_lines, np.ones((3, 3), dtype=np.uint8)),
        cv2.dilate(v_lines, np.ones((3, 3), dtype=np.uint8)),
    )
    n_inter, _, i_stats, i_centroids = cv2.connectedComponentsWithStats(inter_mask)
    interior_intersections = 0
    for lbl in range(1, n_inter):
        if int(i_stats[lbl, cv2.CC_STAT_AREA]) < 1:
            continue
        cx, cy = i_centroids[lbl]
        in_corner_x = cx < 0.08 * w or cx > 0.92 * w
        in_corner_y = cy < 0.08 * h or cy > 0.92 * h
        if not (in_corner_x and in_corner_y):
            interior_intersections += 1

    # Grid cells enclosed by long horizontal + vertical lines.
    grid_mask = cv2.dilate(
        cv2.bitwise_or(h_lines, v_lines), np.ones((3, 3), dtype=np.uint8)
    )
    page_area = float(max(1, h * w))
    g_contours, g_hier = cv2.findContours(
        grid_mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    grid_cells: list[tuple[int, int, int, int]] = []
    if g_hier is not None:
        for idx, cnt in enumerate(g_contours):
            # Inner hole contours (parent >= 0) represent true enclosed table cells.
            if int(g_hier[0][idx][3]) < 0:
                continue
            area = float(cv2.contourArea(cnt))
            area_frac = area / page_area
            if not (0.0005 <= area_frac <= 0.28):
                continue
            x, y, bw, bh = cv2.boundingRect(cnt)
            if bw < 8 or bh < 8:
                continue
            rect_area = float(bw * bh)
            if area / max(1.0, rect_area) < 0.72:
                continue
            aspect = float(bw) / float(bh)
            if not (0.06 <= aspect <= 18.0):
                continue
            grid_cells.append((x, y, bw, bh))

    grid_cell_count = len(grid_cells)
    row_reg = _spacing_regularity(int_h_pos if len(int_h_pos) >= 3 else h_pos)
    col_reg = _spacing_regularity(int_v_pos if len(int_v_pos) >= 3 else v_pos)
    grid_regularity = (
        0.5 * (row_reg + col_reg)
        if (row_reg > 0.0 and col_reg > 0.0)
        else max(row_reg, col_reg)
    )

    # Checkboxes: small hollow square contours inside ink_mask.
    cb_min_side = max(7, int(round(min_dim * 0.012)))
    cb_max_side = max(14, int(round(min_dim * 0.060)))
    c_contours, c_hier = cv2.findContours(
        ink_mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    checkbox_count = 0
    if c_hier is not None:
        for idx, cnt in enumerate(c_contours):
            # Check inner hole contours so nested hollow square checkboxes match once.
            if int(c_hier[0][idx][3]) < 0:
                continue
            x, y, bw, bh = cv2.boundingRect(cnt)
            if not (
                cb_min_side <= bw <= cb_max_side and cb_min_side <= bh <= cb_max_side
            ):
                continue
            aspect = float(bw) / float(bh)
            if not (0.72 <= aspect <= 1.38):
                continue
            area = float(cv2.contourArea(cnt))
            if area / float(max(1, bw * bh)) < 0.68:
                continue
            # Ensure interior is mostly paper (not a solid dot or filled blob).
            roi = ink_mask[y : y + bh, x : x + bw]
            inner_ink = float(np.mean(roi > 0))
            if inner_ink <= 0.25:
                checkbox_count += 1

    # Standalone field boxes vs multi-column invoice table cells:
    # Detect hollow wide rectangles in ink_mask, then exclude boxes tightly packed
    # into a dense multi-row, multi-column shared-wall grid (table cells).
    fb_contours, fb_hier = cv2.findContours(
        ink_mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    raw_boxes: list[tuple[int, int, int, int]] = []
    if fb_hier is not None:
        for idx, cnt in enumerate(fb_contours):
            if int(fb_hier[0][idx][3]) < 0:
                continue
            x, y, bw, bh = cv2.boundingRect(cnt)
            if not (0.09 * w <= bw <= 0.88 * w):
                continue
            if not (0.018 * h <= bh <= 0.11 * h):
                continue
            if float(bw) / float(max(1, bh)) < 1.8:
                continue
            area = float(cv2.contourArea(cnt))
            if area / float(max(1, bw * bh)) < 0.72:
                continue
            inner = ink_mask[y : y + bh, x : x + bw]
            if float(np.mean(inner > 0)) <= 0.22:
                raw_boxes.append((x, y, bw, bh))

    # A box belongs to a shared-wall table if it shares its edge closely with >= 2
    # neighboring cells (checked against ALL grid_cells, not only wide boxes).
    neighbor_pool = grid_cells if grid_cells else raw_boxes
    standalone_boxes: list[tuple[int, int, int, int]] = []
    for x1, y1, w1, h1 in raw_boxes:
        neighbors = 0
        for x2, y2, w2, h2 in neighbor_pool:
            if abs(x1 - x2) <= 4 and abs(y1 - y2) <= 4 and abs(w1 - w2) <= 4:
                continue
            h_touch = abs((x1 + w1) - x2) <= 10 or abs((x2 + w2) - x1) <= 10
            v_overlap = min(y1 + h1, y2 + h2) - max(y1, y2) > 0.5 * min(h1, h2)
            v_touch = abs((y1 + h1) - y2) <= 10 or abs((y2 + h2) - y1) <= 10
            h_overlap = min(x1 + w1, x2 + w2) - max(x1, x2) > 0.5 * min(w1, w2)
            if (h_touch and v_overlap) or (v_touch and h_overlap):
                neighbors += 1
        if neighbors < 2:
            standalone_boxes.append((x1, y1, w1, h1))

    field_box_count = len(standalone_boxes)

    # Underlines: horizontal line segments NOT intersecting vertical lines AND NOT
    # forming the top/bottom border wall of a standalone hollow entry box.
    v_dil = cv2.dilate(v_lines, np.ones((9, 9), dtype=np.uint8), iterations=1)
    n_hcomp, _, h_stats, _ = cv2.connectedComponentsWithStats(h_lines)
    underline_count = 0
    for lbl in range(1, n_hcomp):
        x = int(h_stats[lbl, cv2.CC_STAT_LEFT])
        y = int(h_stats[lbl, cv2.CC_STAT_TOP])
        bw = int(h_stats[lbl, cv2.CC_STAT_WIDTH])
        bh = int(h_stats[lbl, cv2.CC_STAT_HEIGHT])
        if not (0.08 * w <= bw <= 0.62 * w):
            continue
        if bh > max(8, int(round(0.025 * h))):
            continue
        if y < 0.06 * h or y > 0.96 * h:
            continue
        roi_v = v_dil[y : y + bh, x : x + bw]
        if int(np.count_nonzero(roi_v)) != 0:
            continue
        cy_line = y + 0.5 * bh
        on_box_wall = any(
            (abs(cy_line - by) <= 6 or abs(cy_line - (by + bh_box)) <= 6)
            and (min(x + bw, bx + bw_box) - max(x, bx)) > 0.5 * bw
            for bx, by, bw_box, bh_box in standalone_boxes
        )
        if not on_box_wall:
            underline_count += 1

    # Table-grid score requires real multi-row AND multi-column interior structure so
    # standalone entry boxes or outer borders alone do not mimic an invoice table.
    if len(int_h_pos) >= 2 and len(int_v_pos) >= 2 and interior_intersections >= 4:
        inter_cue = clamp01(interior_intersections / 14.0)
        cell_cue = clamp01(grid_cell_count / 12.0)
        span_cue = clamp01(
            0.5 * clamp01(len(int_h_pos) / 5.0) + 0.5 * clamp01(len(int_v_pos) / 4.0)
        )
        # Discount grids composed solely of detached boxes without shared walls.
        table_grid_score = clamp01(
            0.40 * inter_cue
            + 0.30 * cell_cue
            + 0.15 * span_cue
            + 0.15 * grid_regularity
        )
    else:
        table_grid_score = 0.0

    checkbox_score = clamp01(checkbox_count / 3.0)
    field_box_score = clamp01(field_box_count / 3.0)
    underline_score = clamp01(underline_count / 3.0)

    struct = StructuralFeatures(
        horizontal_line_density=h_density,
        vertical_line_density=v_density,
        h_line_count=h_count,
        v_line_count=v_count,
        intersection_count=interior_intersections,
        grid_cell_count=grid_cell_count,
        grid_regularity=grid_regularity,
        table_grid_score=table_grid_score,
        checkbox_count=checkbox_count,
        checkbox_score=checkbox_score,
        field_box_count=field_box_count,
        field_box_score=field_box_score,
        underline_count=underline_count,
        underline_score=underline_score,
    )
    struct_mask = cv2.bitwise_or(h_lines, v_lines)
    return struct, struct_mask


def extract_document_features(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
    config: ClassificationConfig = DEFAULT_CLASSIFICATION_CONFIG,
) -> DocumentFeatures:
    """Extract deterministic, OCR-free classical CV features from a document image."""
    if config.feature_version != CLASSIFICATION_FEATURE_VERSION:
        raise ValueError(
            f"Unsupported feature_version {config.feature_version!r}; "
            f"expected {CLASSIFICATION_FEATURE_VERSION!r}."
        )
    gray_u8 = to_luminance_uint8(image, color_order=color_order)
    orig_h, orig_w = gray_u8.shape
    work_gray, scale_factor = resize_to_max_edge(gray_u8, config.working_max_edge)
    wh, ww = work_gray.shape

    lum_std = float(np.std(work_gray))
    p2, p98 = np.percentile(work_gray, [2.0, 98.0])
    dyn_range = float(p98 - p2)

    if min(orig_h, orig_w) < config.min_dimension_px:
        return _empty_features(
            orig_w,
            orig_h,
            ww,
            wh,
            scale_factor,
            lum_std,
            dyn_range,
            "too_small_for_layout",
        )

    if lum_std < config.blank_std_min or dyn_range < config.blank_dynamic_range_min:
        return _empty_features(
            orig_w,
            orig_h,
            ww,
            wh,
            scale_factor,
            lum_std,
            dyn_range,
            "blank_or_low_information",
        )

    ink_mask = _binarize_ink(work_gray)
    ink_density = float(np.mean(ink_mask > 0))
    if ink_density < config.blank_ink_density_min:
        return _empty_features(
            orig_w,
            orig_h,
            ww,
            wh,
            scale_factor,
            lum_std,
            dyn_range,
            "blank_or_low_information",
        )

    geometry = extract_geometric_features(
        ink_mask,
        original_width=orig_w,
        original_height=orig_h,
        scale_factor=scale_factor,
    )
    structural, struct_mask = _extract_structural_features(ink_mask)

    # Remove long structural lines so text projections reflect layout content only.
    suppressed = cv2.dilate(struct_mask, np.ones((3, 3), dtype=np.uint8), iterations=1)
    text_mask = cv2.bitwise_and(ink_mask, cv2.bitwise_not(suppressed))

    is_compact_ratio = geometry.compact_card_ratio_score >= 0.40
    layout = extract_layout_features(
        work_gray,
        ink_mask,
        text_mask,
        underline_count=structural.underline_count,
        field_box_count=structural.field_box_count,
        is_compact_ratio=is_compact_ratio,
    )

    # Orientation robustness for 90°-rotated receipt strips: re-check vertical
    # projection by rotating 90° clockwise when aspect ratio is wide and elongated.
    if geometry.aspect_ratio_wh >= 1.70:
        rot_gray = cv2.rotate(work_gray, cv2.ROTATE_90_CLOCKWISE)
        rot_ink = cv2.rotate(ink_mask, cv2.ROTATE_90_CLOCKWISE)
        rot_text = cv2.rotate(text_mask, cv2.ROTATE_90_CLOCKWISE)
        rot_layout = extract_layout_features(
            rot_gray,
            rot_ink,
            rot_text,
            underline_count=structural.underline_count,
            field_box_count=structural.field_box_count,
            is_compact_ratio=is_compact_ratio,
        )
        if rot_layout.item_price_row_score > layout.item_price_row_score:
            layout = LayoutFeatures(
                ink_density=layout.ink_density,
                text_region_density=layout.text_region_density,
                text_line_count=max(layout.text_line_count, rot_layout.text_line_count),
                mean_line_width_ratio=rot_layout.mean_line_width_ratio,
                max_line_width_ratio=rot_layout.max_line_width_ratio,
                active_col_width_ratio=rot_layout.active_col_width_ratio,
                center_symmetry_score=layout.center_symmetry_score,
                prose_paragraph_score=layout.prose_paragraph_score,
                sparse_field_band_score=layout.sparse_field_band_score,
                top_letterhead_margin_score=layout.top_letterhead_margin_score,
                salutation_signature_spacing_score=layout.salutation_signature_spacing_score,
                item_price_row_score=rot_layout.item_price_row_score,
                aligned_amount_col_score=layout.aligned_amount_col_score,
                footer_totals_score=layout.footer_totals_score,
                signature_area_score=layout.signature_area_score,
                photo_box_score=layout.photo_box_score,
                seal_emblem_score=layout.seal_emblem_score,
                label_field_alternation_score=layout.label_field_alternation_score,
                narrow_column_score=max(
                    layout.narrow_column_score, rot_layout.narrow_column_score
                ),
            )

    return DocumentFeatures(
        geometry=geometry,
        structural=structural,
        layout=layout,
        luminance_std=lum_std,
        dynamic_range=dyn_range,
        is_blank_or_low_info=False,
        low_info_reason=None,
        feature_version=CLASSIFICATION_FEATURE_VERSION,
    )
