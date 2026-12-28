"""OCR-free layout, projection, and region-cue extraction (Phase 9 Stage 3).

Analyzes connected components and horizontal/vertical projections of the text-only
ink mask (with long structural grid lines suppressed) to measure prose paragraphs,
symmetry, sparse field bands, item/price receipt rows, right-aligned amount columns,
footer totals, signature regions, off-center photo boxes, and centered seals.

Strictly classical CV: zero OCR, zero text recognition, zero learned models.
"""

from __future__ import annotations

import cv2
import numpy as np

from app.classification.geometry import clamp01
from app.classification.schemas import LayoutFeatures


def _find_text_bands(
    text_mask: np.ndarray,
) -> list[tuple[int, int, int, int, float, float]]:
    """Return horizontal text-like bands as ``(y0, y1, x0, x1, fill, span_ratio)``.

    Groups consecutive active projection rows across small gaps while filtering
    single-pixel speckle noise.
    """
    h, w = text_mask.shape
    row_proj = np.mean(text_mask > 0, axis=1)
    active = row_proj >= 0.012
    min_band_h = max(2, int(round(h * 0.004)))
    max_band_h = max(10, int(round(h * 0.14)))

    bands: list[tuple[int, int, int, int, float, float]] = []
    start: int | None = None
    gap = 0
    for y in range(h):
        if active[y]:
            if start is None:
                start = y
            gap = 0
        elif start is not None:
            gap += 1
            if gap >= max(2, int(round(h * 0.005))):
                end = y - gap + 1
                if min_band_h <= (end - start) <= max_band_h:
                    strip = text_mask[start:end, :]
                    cols = np.where(np.sum(strip > 0, axis=0) > 0)[0]
                    if cols.size >= 4:
                        x0, x1 = int(cols[0]), int(cols[-1])
                        span_ratio = float(x1 - x0 + 1) / float(max(1, w))
                        fill = float(np.mean(strip[:, x0 : x1 + 1] > 0))
                        bands.append((start, end, x0, x1, fill, span_ratio))
                start = None
                gap = 0
    if start is not None:
        end = h - gap
        if min_band_h <= (end - start) <= max_band_h:
            strip = text_mask[start:end, :]
            cols = np.where(np.sum(strip > 0, axis=0) > 0)[0]
            if cols.size >= 4:
                x0, x1 = int(cols[0]), int(cols[-1])
                span_ratio = float(x1 - x0 + 1) / float(max(1, w))
                fill = float(np.mean(strip[:, x0 : x1 + 1] > 0))
                bands.append((start, end, x0, x1, fill, span_ratio))
    return bands


def _extract_word_segments(
    strip: np.ndarray,
) -> list[tuple[int, int]]:
    """Merge nearby horizontal ink columns in a line band into ``(x0, x1)`` spans."""
    col_active = np.sum(strip > 0, axis=0) > 0
    w = strip.shape[1]
    merge_gap = max(3, int(round(w * 0.025)))
    segments: list[tuple[int, int]] = []
    start: int | None = None
    gap = 0
    for x in range(w):
        if col_active[x]:
            if start is None:
                start = x
            gap = 0
        elif start is not None:
            gap += 1
            if gap >= merge_gap:
                end = x - gap + 1
                if end - start >= 3:
                    segments.append((start, end))
                start = None
                gap = 0
    if start is not None:
        end = w - gap
        if end - start >= 3:
            segments.append((start, end))
    return segments


def _detect_photo_box(
    gray_u8: np.ndarray,
    ink_mask: np.ndarray,
    *,
    is_compact_ratio: bool,
) -> float:
    """Detect an off-center rectangular portrait/photo-like region (F118).

    Looks for filled/textured portrait rectangles (area 5%–32% of page, aspect
    0.58–1.18, positioned off-center horizontally) so centered certificate seals
    do NOT falsely score as ID-card photo boxes.
    """
    h, w = gray_u8.shape
    page_area = float(max(1, h * w))
    # Work with mildly smoothed luminance deviation from paper background.
    bg_luma = float(np.percentile(gray_u8, 85.0))
    tone_diff = np.abs(gray_u8.astype(np.float32) - bg_luma)
    filled_mask = (tone_diff >= 28.0).astype(np.uint8) * 255
    # Remove thin text strokes via morphological opening, keeping solid photo blocks.
    open_k = max(5, int(round(min(h, w) * 0.025))) | 1
    opened = cv2.morphologyEx(
        filled_mask, cv2.MORPH_OPEN, np.ones((open_k, open_k), dtype=np.uint8)
    )
    # Also allow framed empty/light photo boxes via closed border contours.
    combined = cv2.bitwise_or(
        opened, cv2.dilate(ink_mask, np.ones((3, 3), dtype=np.uint8))
    )

    best_score = 0.0
    for source_name, mask in (("filled", opened), ("framed", combined)):
        contours, _ = cv2.findContours(
            mask,
            cv2.RETR_EXTERNAL if source_name == "filled" else cv2.RETR_LIST,
            cv2.CHAIN_APPROX_SIMPLE,
        )
        for cnt in contours:
            area = float(cv2.contourArea(cnt))
            area_frac = area / page_area
            if not (0.055 <= area_frac <= 0.34):
                continue
            x, y, bw, bh = cv2.boundingRect(cnt)
            if bw < 10 or bh < 10:
                continue
            # Ignore outer card border itself.
            if bw > 0.88 * w or bh > 0.88 * h:
                continue
            rect_area = float(bw * bh)
            rectangularity = area / max(1.0, rect_area)
            if rectangularity < 0.72:
                continue
            aspect_wh = float(bw) / float(bh)
            # Accept portrait photo box OR rotated-90° landscape photo slot.
            in_portrait_range = 0.58 <= aspect_wh <= 1.18
            in_rotated_range = is_compact_ratio and (0.85 <= aspect_wh <= 1.65)
            if not (in_portrait_range or in_rotated_range):
                continue

            cx = (x + 0.5 * bw) / float(max(1, w))
            cy = (y + 0.5 * bh) / float(max(1, h))
            # Off-center along at least one axis distinguishes photo from centered seal.
            horiz_offset = abs(cx - 0.5)
            vert_offset = abs(cy - 0.5)
            if max(horiz_offset, vert_offset if is_compact_ratio else 0.0) < 0.14:
                continue

            roi = gray_u8[y : y + bh, x : x + bw]
            roi_std = float(np.std(roi))
            roi_diff = float(np.mean(np.abs(roi.astype(np.float32) - bg_luma)))
            if source_name == "filled":
                texture_cue = clamp01(
                    0.5 * clamp01(roi_diff / 60.0) + 0.5 * clamp01(roi_std / 35.0)
                )
            else:
                # Framed photo box still needs meaningful tone/texture inside,
                # otherwise it is just a large empty form field box.
                if roi_diff < 18.0 and roi_std < 18.0:
                    continue
                texture_cue = clamp01(
                    0.5 * clamp01(roi_diff / 65.0) + 0.5 * clamp01(roi_std / 40.0)
                )

            offset_cue = clamp01(max(horiz_offset, 0.85 * vert_offset) / 0.25)
            size_cue = clamp01(1.0 - abs(area_frac - 0.16) / 0.18)
            score = clamp01(
                0.40 * texture_cue
                + 0.30 * rectangularity
                + 0.18 * offset_cue
                + 0.12 * size_cue
            )
            if score > best_score:
                best_score = score

    return best_score


def _detect_seal_emblem(gray_u8: np.ndarray, text_mask: np.ndarray) -> float:
    """Detect a compact horizontally centered seal or emblem blob (F119)."""
    h, w = gray_u8.shape
    page_area = float(max(1, h * w))
    # Merge concentric ring strokes of a seal without swallowing nearby text lines.
    k = max(3, int(round(min(h, w) * 0.012))) | 1
    closed = cv2.morphologyEx(
        text_mask, cv2.MORPH_CLOSE, np.ones((k, k), dtype=np.uint8)
    )
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = 0.0
    for cnt in contours:
        area = float(cv2.contourArea(cnt))
        area_frac = area / page_area
        if not (0.006 <= area_frac <= 0.11):
            continue
        x, y, bw, bh = cv2.boundingRect(cnt)
        if bw < 10 or bh < 10:
            continue
        aspect = float(bw) / float(bh)
        if not (0.65 <= aspect <= 1.48):
            continue
        cx = (x + 0.5 * bw) / float(max(1, w))
        cy = (y + 0.5 * bh) / float(max(1, h))
        if abs(cx - 0.5) > 0.20:
            continue
        # Seals typically sit in the top header zone or lower certificate zone.
        if not (cy <= 0.32 or cy >= 0.58):
            continue
        peri = float(cv2.arcLength(cnt, True))
        if peri <= 1e-6:
            continue
        circularity = clamp01((4.0 * float(np.pi) * area) / (peri * peri))
        hull = cv2.convexHull(cnt)
        hull_area = float(cv2.contourArea(hull))
        solidity = clamp01(area / max(1.0, hull_area))
        # Reject sparse wide hollow rectangles/boxes; keep compact solid/ring emblems.
        roi_ink = float(np.mean(text_mask[y : y + bh, x : x + bw] > 0))
        if roi_ink < 0.18:
            continue
        center_cue = clamp01(1.0 - abs(cx - 0.5) / 0.20)
        score = clamp01(
            0.35 * circularity
            + 0.30 * solidity
            + 0.20 * center_cue
            + 0.15 * clamp01(roi_ink / 0.55)
        )
        if score > best:
            best = score
    return best


def _score_item_price_and_amount_columns(
    text_mask: np.ndarray,
    bands: list[tuple[int, int, int, int, float, float]],
) -> tuple[float, float, float]:
    """Compute item/price row score, right-aligned amount col score, footer totals."""
    h, w = text_mask.shape
    if not bands:
        return 0.0, 0.0, 0.0

    item_price_rows = 0
    right_edges: list[float] = []
    footer_right_hits = 0

    for y0, y1, x0, _x1, _fill, span_ratio in bands:
        cy = 0.5 * (y0 + y1) / float(max(1, h))
        segs = _extract_word_segments(text_mask[y0:y1, :])
        if len(segs) >= 2:
            left_seg = segs[0]
            right_seg = segs[-1]
            left_x = float(left_seg[0]) / float(max(1, w))
            right_x_end = float(right_seg[1]) / float(max(1, w))
            right_w = float(right_seg[1] - right_seg[0]) / float(max(1, w))
            gap = float(right_seg[0] - segs[-2][1]) / float(max(1, w))
            # Left item description + clear gap + short right numeric/price blob.
            if (
                left_x <= 0.38
                and right_x_end >= 0.60
                and 0.04 <= right_w <= 0.30
                and gap >= 0.05
            ):
                item_price_rows += 1
                right_edges.append(right_x_end)
                if cy >= 0.72 and right_x_end >= 0.65:
                    footer_right_hits += 1
        elif (
            0.04 <= span_ratio <= 0.42 and x0 / float(max(1, w)) >= 0.48 and cy >= 0.72
        ):
            footer_right_hits += 1

    # Also inspect bottom-right region ink presence for compact totals blocks.
    footer_roi = text_mask[int(round(0.72 * h)) : int(round(0.96 * h)), int(0.50 * w) :]
    left_footer = text_mask[
        int(round(0.72 * h)) : int(round(0.96 * h)), : int(0.50 * w)
    ]
    footer_right_density = float(np.mean(footer_roi > 0)) if footer_roi.size else 0.0
    footer_left_density = float(np.mean(left_footer > 0)) if left_footer.size else 0.0
    right_bias = clamp01(
        (footer_right_density - footer_left_density)
        / max(0.01, footer_right_density + 0.01)
    )

    item_price_score = clamp01(item_price_rows / 4.0)

    if len(right_edges) >= 3:
        edge_std = float(np.std(right_edges))
        alignment_tightness = clamp01(1.0 - edge_std / 0.08)
        count_factor = clamp01(len(right_edges) / 5.0)
        aligned_amount_score = clamp01(0.60 * alignment_tightness + 0.40 * count_factor)
    elif len(right_edges) == 2:
        edge_std = float(np.std(right_edges))
        aligned_amount_score = 0.45 * clamp01(1.0 - edge_std / 0.08)
    else:
        aligned_amount_score = 0.0

    footer_totals_score = clamp01(
        0.55 * clamp01(footer_right_hits / 2.0)
        + 0.45 * (right_bias * clamp01(footer_right_density / 0.03))
    )
    return item_price_score, aligned_amount_score, footer_totals_score


def _score_label_field_alternation(
    text_mask: np.ndarray,
    bands: list[tuple[int, int, int, int, float, float]],
    underline_count: int,
    field_box_count: int,
) -> float:
    """Measure alternating short label/entry-gap patterns across form rows."""
    if not bands:
        return 0.0
    w = text_mask.shape[1]
    alternating_rows = 0
    for y0, y1, _x0, _x1, _fill, _span in bands:
        segs = _extract_word_segments(text_mask[y0:y1, :])
        # Classic form rows have 2–6 short segments separated by wide entry gaps.
        if 2 <= len(segs) <= 6:
            widths = [(b - a) / float(max(1, w)) for a, b in segs]
            if max(widths) <= 0.45:
                alternating_rows += 1
    row_cue = clamp01(alternating_rows / 4.0)
    prompt_cue = clamp01((underline_count + field_box_count) / 4.0)
    return clamp01(0.55 * row_cue + 0.45 * prompt_cue)


def extract_layout_features(
    gray_u8: np.ndarray,
    ink_mask: np.ndarray,
    text_mask: np.ndarray,
    *,
    underline_count: int,
    field_box_count: int,
    is_compact_ratio: bool,
) -> LayoutFeatures:
    """Extract OCR-free layout, symmetry, prose, and region cues."""
    h, w = gray_u8.shape
    ink_density = float(np.mean(ink_mask > 0))
    text_density = float(np.mean(text_mask > 0))

    # Build mild horizontal dilation for text-region occupancy without merging lines.
    dil_w = max(5, int(round(w * 0.015))) | 1
    text_blobs = cv2.dilate(text_mask, np.ones((1, dil_w), dtype=np.uint8))
    text_region_density = float(np.mean(text_blobs > 0))

    bands = _find_text_bands(text_mask)
    line_count = len(bands)

    # Check active horizontal column width from text pixel quantiles (excluding noise).
    _, xs = np.nonzero(text_mask > 0)
    if xs.size >= 16:
        x_lo, x_hi = np.percentile(xs, [5.0, 95.0])
        active_col_width_ratio = clamp01(float(x_hi - x_lo + 1.0) / float(max(1, w)))
    else:
        active_col_width_ratio = 0.0

    if bands:
        spans = [b[5] for b in bands]
        mean_line_width = float(np.mean(spans))
        max_line_width = float(np.percentile(spans, 90.0))

        # Horizontal centering symmetry across bands.
        sym_vals = [
            clamp01(1.0 - abs((b[2] / float(w)) - ((w - 1 - b[3]) / float(w))) / 0.25)
            for b in bands
        ]
        center_symmetry = float(np.mean(sym_vals))

        # Left-aligned wide single-column prose bands (Letters): exclude centered
        # lines and multi-column lines split by a wide interior whitespace gutter.
        left_aligned_wide = 0
        for y0, y1, x0, x1, _fill, span in bands:
            if not (
                span >= 0.48
                and (x0 / float(w)) <= 0.22
                and ((x0 / float(w)) < ((w - 1 - x1) / float(w)) + 0.06)
            ):
                continue
            segs = _extract_word_segments(text_mask[y0:y1, :])
            max_gap = max(
                (
                    (segs[i + 1][0] - segs[i][1]) / float(max(1, w))
                    for i in range(len(segs) - 1)
                ),
                default=0.0,
            )
            if max_gap <= 0.075:
                left_aligned_wide += 1
        # Check whether wide lines stay tightly grouped into paragraph blocks.
        paragraph_gap_score = 0.0
        if line_count >= 4:
            centers = [0.5 * (b[0] + b[1]) / float(max(1, h)) for b in bands]
            gaps = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
            tight_gaps = sum(1 for g in gaps if g <= 0.065)
            paragraph_gap_score = clamp01(tight_gaps / max(3.0, float(len(gaps))))

        prose_paragraph_score = clamp01(
            0.55 * clamp01(left_aligned_wide / 5.0)
            + 0.25 * paragraph_gap_score
            + 0.20 * clamp01(1.0 - max(0.0, center_symmetry - 0.72) / 0.28)
        )

        # Sparse aligned field bands (ID cards / certificates): few short lines.
        short_lines = sum(1 for b in bands if b[5] <= 0.62)
        sparse_density_cue = clamp01(1.0 - max(0.0, text_region_density - 0.08) / 0.24)
        sparse_count_cue = clamp01(1.0 - max(0.0, float(line_count - 7)) / 10.0)
        if line_count >= 2:
            short_frac = float(short_lines) / float(line_count)
            sparse_field_band_score = clamp01(
                0.45 * short_frac + 0.30 * sparse_density_cue + 0.25 * sparse_count_cue
            )
        else:
            sparse_field_band_score = 0.0

        # Top letterhead margin & gap before body.
        top_y = bands[0][0] / float(max(1, h))
        top_letterhead_score = clamp01(
            0.5 * (1.0 if 0.04 <= top_y <= 0.28 else 0.0)
            + 0.5
            * (
                1.0
                if len(bands) >= 2
                and (bands[1][0] - bands[0][1]) / float(max(1, h)) >= 0.025
                else 0.0
            )
        )

        # Salutation + signature spacing (short line before body, lower short sign-off).
        upper_short = any(
            0.14 <= (b[0] / float(h)) <= 0.45 and b[5] <= 0.42 for b in bands
        )
        lower_bands = [b for b in bands if (b[0] / float(h)) >= 0.70]
        lower_signoff = any(b[5] <= 0.45 for b in lower_bands)
        lower_gap = False
        for i in range(len(bands) - 1):
            if (bands[i + 1][0] / float(h)) >= 0.68:
                gap_frac = (bands[i + 1][0] - bands[i][1]) / float(max(1, h))
                if gap_frac >= 0.045:
                    lower_gap = True
                    break
        salutation_sig_score = clamp01(
            0.35 * (1.0 if upper_short else 0.0)
            + 0.35 * (1.0 if lower_signoff else 0.0)
            + 0.30 * (1.0 if lower_gap else 0.0)
        )

        # Signature area in bottom 26% (isolated short stroke or sparse sign-off).
        sig_zone_bands = [
            b for b in bands if (b[0] / float(h)) >= 0.70 and b[5] <= 0.42
        ]
        sig_zone_density = float(np.mean(text_mask[int(round(0.74 * h)) :, :] > 0))
        sig_sparse = clamp01(1.0 - max(0.0, sig_zone_density - 0.025) / 0.12)
        signature_area_score = clamp01(
            (0.65 if sig_zone_bands else 0.25 if underline_count >= 1 else 0.0)
            * sig_sparse
            + (0.35 if (underline_count >= 1 and sig_zone_bands) else 0.0)
        )
    else:
        mean_line_width = max_line_width = center_symmetry = 0.0
        prose_paragraph_score = sparse_field_band_score = 0.0
        top_letterhead_score = salutation_sig_score = 0.0
        signature_area_score = 0.0

    item_price_score, aligned_amount_score, footer_totals_score = (
        _score_item_price_and_amount_columns(text_mask, bands)
    )
    label_field_score = _score_label_field_alternation(
        text_mask, bands, underline_count, field_box_count
    )
    photo_box_score = _detect_photo_box(
        gray_u8, ink_mask, is_compact_ratio=is_compact_ratio
    )
    seal_emblem_score = _detect_seal_emblem(gray_u8, text_mask)

    # Narrow single-column score: rewards compact column widths typical of receipts.
    # Also tolerates empty margins without penalizing crisp narrow thermal strips.
    narrow_col_score = clamp01(
        0.65 * clamp01((0.92 - active_col_width_ratio) / 0.32)
        + 0.35 * clamp01(text_density / 0.03)
    )
    if line_count >= 5 and mean_line_width <= 0.85:
        narrow_col_score = max(narrow_col_score, 0.55)

    return LayoutFeatures(
        ink_density=ink_density,
        text_region_density=text_region_density,
        text_line_count=line_count,
        mean_line_width_ratio=mean_line_width,
        max_line_width_ratio=max_line_width,
        active_col_width_ratio=active_col_width_ratio,
        center_symmetry_score=center_symmetry,
        prose_paragraph_score=prose_paragraph_score,
        sparse_field_band_score=sparse_field_band_score,
        top_letterhead_margin_score=top_letterhead_score,
        salutation_signature_spacing_score=salutation_sig_score,
        item_price_row_score=item_price_score,
        aligned_amount_col_score=aligned_amount_score,
        footer_totals_score=footer_totals_score,
        signature_area_score=signature_area_score,
        photo_box_score=photo_box_score,
        seal_emblem_score=seal_emblem_score,
        label_field_alternation_score=label_field_score,
        narrow_column_score=narrow_col_score,
    )
