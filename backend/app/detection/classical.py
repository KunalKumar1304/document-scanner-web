"""Provisional classical document detector (ARCH-01, ARCH-02, BLK-P6-01).

IMPORTANT (BLK-P6-01): This detector remains a PROVISIONAL baseline under
Option A (pipeline_id='provisional_classical_seg_contour_v1',
pipeline_version='0.1.0-provisional', is_provisional=True). It is NOT a
benchmark-selected production winner and MUST NOT claim real-dataset
accuracy or statistical confidence calibration until Phase 3 real-dataset
evidence (or an explicit governance waiver) clears detector lock-in.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import cv2
import numpy as np

from app.detection.base import BaseDocumentDetector, CandidateQuad, DetectionResult
from app.detection.geometry import (
    DEFAULT_CANDIDATE_IOU_THRESHOLD,
    CornerTuple,
    build_fallback_quad,
    clamp_corners,
    order_corners_tl_tr_br_bl,
    polygon_area,
    polygon_iou,
    scale_corners,
    validate_quad_points,
)

CONFIDENCE_CLIPPED_CAP = 0.44
DEFAULT_REFINEMENT_GATE_SCORE = 0.72
DEFAULT_MANUAL_REVIEW_THRESHOLD = 0.65
_MASK_PAD_PX = 12


@dataclass(frozen=True)
class _WorkingCandidate:
    quad: CornerTuple
    score: float
    raw_score: float
    is_clipped: bool
    is_ambiguous_border: bool
    solidity: float


def _build_working_candidate(
    quad: CornerTuple,
    raw_score: float,
    *,
    is_clipped: bool,
    is_ambiguous_border: bool,
    solidity: float,
) -> _WorkingCandidate:
    """Apply F17 clipping cap to effective score before candidate ranking."""
    eff_score = min(raw_score, CONFIDENCE_CLIPPED_CAP) if is_clipped else raw_score
    return _WorkingCandidate(
        quad=quad,
        score=round(eff_score, 4),
        raw_score=round(raw_score, 4),
        is_clipped=is_clipped,
        is_ambiguous_border=is_ambiguous_border,
        solidity=solidity,
    )


def _to_grayscale(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    if image.ndim == 3 and image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    if image.ndim == 3 and image.shape[2] == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    raise ValueError(f"Unsupported image shape for detection: {image.shape}")


def _resize_for_working(
    image: np.ndarray,
    max_dim: int,
) -> tuple[np.ndarray, float, float]:
    h, w = image.shape[:2]
    long_edge = max(h, w)
    if long_edge <= max_dim:
        return image, 1.0, 1.0
    scale = float(max_dim) / float(long_edge)
    new_w = max(2, int(round(w * scale)))
    new_h = max(2, int(round(h * scale)))
    resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
    return resized, float(w) / float(new_w), float(h) / float(new_h)


def _build_segmentation_masks(gray: np.ndarray) -> list[np.ndarray]:
    """Generate foreground candidate masks using non-edge-primary segmentation.

    Uses Otsu global thresholding, inverse Otsu (for dark pages on light desks),
    and adaptive Gaussian thresholding followed by morphological sealing.
    """
    h, w = gray.shape[:2]
    blur_k = max(3, (min(h, w) // 160) | 1)
    blur_k = min(blur_k, 11)
    blurred = cv2.GaussianBlur(gray, (blur_k, blur_k), 0)

    # Reject completely flat/constant images early.
    if float(np.std(blurred)) < 2.0:
        return []

    morph_k = max(5, (min(h, w) // 90) | 1)
    morph_k = min(morph_k, 21)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (morph_k, morph_k))
    open_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))

    _, otsu_light = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu_dark = cv2.bitwise_not(otsu_light)

    block_size = max(11, (min(h, w) // 18) | 1)
    block_size = min(block_size, 51)
    adapt = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        block_size,
        7,
    )

    masks: list[np.ndarray] = []
    for raw in (otsu_light, otsu_dark, adapt):
        cleaned = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, kernel, iterations=2)
        cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_OPEN, open_kernel, iterations=1)
        masks.append(cleaned)
    return masks


def _extract_quad_from_contour(
    contour: np.ndarray,
    *,
    work_w: int,
    work_h: int,
) -> tuple[CornerTuple, np.ndarray] | None:
    """Extract an ordered 4-corner quad via convex hull and approxPolyDP."""
    hull = cv2.convexHull(contour)
    peri = cv2.arcLength(hull, True)
    if peri <= 0.0:
        return None

    for eps_factor in (0.015, 0.02, 0.03, 0.04, 0.05, 0.07):
        approx = cv2.approxPolyDP(hull, eps_factor * peri, True)
        if len(approx) == 4:
            pts = approx.reshape(4, 2).tolist()
            try:
                ordered = order_corners_tl_tr_br_bl(pts)
            except ValueError:
                continue
            clamped = clamp_corners(ordered, work_w, work_h)
            ok, _ = validate_quad_points(clamped, min_area=100.0)
            if ok:
                return clamped, hull

    # Fallback: minimum-area bounding rectangle of the convex hull.
    rect = cv2.minAreaRect(hull)
    box = cv2.boxPoints(rect)
    try:
        ordered = order_corners_tl_tr_br_bl(box)
    except ValueError:
        return None
    clamped = clamp_corners(ordered, work_w, work_h)
    ok, _ = validate_quad_points(clamped, min_area=100.0)
    return (clamped, hull) if ok else None


def _point_borders(
    pt: tuple[float, float],
    work_w: int,
    work_h: int,
    tol: float,
) -> set[int]:
    """Return border indices {0:left, 1:top, 2:right, 3:bottom} touched by pt."""
    borders: set[int] = set()
    x, y = pt
    if x <= tol:
        borders.add(0)
    if y <= tol:
        borders.add(1)
    if x >= float(work_w - 1) - tol:
        borders.add(2)
    if y >= float(work_h - 1) - tol:
        borders.add(3)
    return borders


def _edge_angle_deviation_from_border(
    p1: tuple[float, float],
    p2: tuple[float, float],
    border_idx: int,
) -> float:
    """Return acute angle (degrees) between segment p1->p2 and border orientation."""
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    length = math.hypot(dx, dy)
    if length <= 1e-6:
        return 0.0
    if border_idx in (1, 3):  # horizontal borders
        return math.degrees(math.asin(min(1.0, abs(dy) / length)))
    return math.degrees(math.asin(min(1.0, abs(dx) / length)))


def _assess_boundary_clipping(
    quad: CornerTuple,
    hull: np.ndarray | None,
    work_w: int,
    work_h: int,
) -> tuple[bool, bool]:
    """Distinguish boundary contact (F16) from supported clipping (F17).

    Returns ``(is_clipped, is_ambiguous_border)``:
    - Simple vertex touch or clean non-truncated contact -> ``(False, False)``
    - Single parallel flush edge without truncation cues -> ``(False, True)``
      (conservative: do not falsely mark clipped, but request manual review)
    - Affirmative clipping evidence (5+ vertex border-sliced hull, tilted
      border-flush cut whose opposite edge is non-parallel, or >=2 flush
      border cuts) -> ``(True, False)``
    """
    tol = max(3.0, 0.01 * float(min(work_w, work_h)))
    flush_edges: list[tuple[int, int]] = []  # (quad_edge_idx, border_idx)

    for edge_idx in range(4):
        p1 = quad[edge_idx]
        p2 = quad[(edge_idx + 1) % 4]
        shared = _point_borders(p1, work_w, work_h, tol) & _point_borders(
            p2, work_w, work_h, tol
        )
        for b_idx in sorted(shared):
            border_span = float(work_h if b_idx in (0, 2) else work_w)
            seg_len = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if seg_len >= 0.12 * border_span:
                flush_edges.append((edge_idx, b_idx))

    # 1. Multi-border flush cuts indicate the document overflows frame corners.
    distinct_flush_borders = {b for _, b in flush_edges}
    if len(distinct_flush_borders) >= 2:
        return True, False

    # 2. Check un-forced convex hull approximation for >= 5 vertices with a
    #    border-aligned truncation edge (frame sliced a corner off a polygon).
    if hull is not None and hull.size > 0:
        peri = cv2.arcLength(hull, True)
        if peri > 0.0:
            approx = cv2.approxPolyDP(hull, 0.015 * peri, True)
            if len(approx) >= 5:
                pts_h = [(float(p[0][0]), float(p[0][1])) for p in approx]
                n_h = len(pts_h)
                for i in range(n_h):
                    a = pts_h[i]
                    b = pts_h[(i + 1) % n_h]
                    shared_h = _point_borders(a, work_w, work_h, tol) & _point_borders(
                        b, work_w, work_h, tol
                    )
                    if shared_h:
                        span_h = math.hypot(b[0] - a[0], b[1] - a[1])
                        if span_h >= 0.08 * float(min(work_w, work_h)):
                            return True, False

    # 3. Single flush border edge on the 4-point quad: check opposite edge tilt.
    if len(flush_edges) == 1:
        edge_idx, b_idx = flush_edges[0]
        opp_idx = (edge_idx + 2) % 4
        opp_p1 = quad[opp_idx]
        opp_p2 = quad[(opp_idx + 1) % 4]
        if _edge_angle_deviation_from_border(opp_p1, opp_p2, b_idx) >= 8.0:
            return True, False
        # Single upright parallel flush edge lacks enough evidence to distinguish
        # an exact flush full sheet from an upright crop: handle conservatively.
        return False, True

    return False, False


def _boundary_edge_support(quad: CornerTuple, gray: np.ndarray) -> float:
    """Estimate normalized edge-transition strength along the 4 quad sides."""
    h, w = gray.shape[:2]
    if h < 8 or w < 8:
        return 0.0
    gray_f = gray.astype(np.float32)
    # Orthogonal inward/outward intensity step across sampled perimeter points.
    cx = sum(p[0] for p in quad) / 4.0
    cy = sum(p[1] for p in quad) / 4.0
    diffs: list[float] = []
    step = max(2.0, 0.008 * float(min(w, h)))
    for i in range(4):
        p1 = quad[i]
        p2 = quad[(i + 1) % 4]
        for t in (0.2, 0.4, 0.6, 0.8):
            mx = p1[0] + t * (p2[0] - p1[0])
            my = p1[1] + t * (p2[1] - p1[1])
            vx, vy = cx - mx, cy - my
            norm = math.hypot(vx, vy)
            if norm <= 1e-6:
                continue
            ux, uy = vx / norm, vy / norm
            ix = int(round(min(max(mx + ux * step, 0.0), float(w - 1))))
            iy = int(round(min(max(my + uy * step, 0.0), float(h - 1))))
            ox = int(round(min(max(mx - ux * step, 0.0), float(w - 1))))
            oy = int(round(min(max(my - uy * step, 0.0), float(h - 1))))
            diffs.append(abs(float(gray_f[iy, ix]) - float(gray_f[oy, ox])))
    if not diffs:
        return 0.0
    return min(float(np.mean(diffs)) / 50.0, 1.0)


def _score_candidate(
    quad: CornerTuple,
    contour_area: float | None,
    gray: np.ndarray,
    img_area: float,
) -> tuple[float, float]:
    """Compute bounded [0.0, 1.0] heuristic score and solidity (F11–F14, F20)."""
    q_area = polygon_area(quad)
    area_ratio = q_area / max(img_area, 1.0)
    if area_ratio < 0.04 or area_ratio > 0.985:
        return 0.0, 0.0

    rectangularity = (
        min(contour_area / max(q_area, 1.0), 1.0) if contour_area is not None else 0.9
    )
    if rectangularity < 0.58:
        return 0.0, rectangularity

    # Corner-angle sanity (favor plausible perspective quads over slivers).
    min_cos_penalty = 1.0
    for i in range(4):
        p_prev = quad[(i - 1) % 4]
        p_curr = quad[i]
        p_next = quad[(i + 1) % 4]
        v1 = (p_prev[0] - p_curr[0], p_prev[1] - p_curr[1])
        v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
        norm = math.hypot(*v1) * math.hypot(*v2)
        if norm <= 1e-6:
            return 0.0, rectangularity
        cos_theta = abs((v1[0] * v2[0] + v1[1] * v2[1]) / norm)
        if cos_theta > 0.88:
            return 0.0, rectangularity
        min_cos_penalty = min(min_cos_penalty, 1.0 - cos_theta)

    # Interior vs exterior luminance contrast.
    mask = np.zeros(gray.shape[:2], dtype=np.uint8)
    pts_i32 = np.round(np.array(quad, dtype=np.float64)).astype(np.int32)
    cv2.fillConvexPoly(mask, pts_i32, 255)
    interior = gray[mask == 255]
    exterior = gray[mask == 0]
    if interior.size == 0 or exterior.size == 0:
        return 0.0, rectangularity
    contrast_norm = min(
        abs(float(np.mean(interior)) - float(np.mean(exterior))) / 75.0, 1.0
    )
    if contrast_norm < 0.12:
        return 0.0, rectangularity

    # Position-invariant area curve favoring 12%..90% while still accepting
    # smaller off-centre docs (>=4%) and large boundary-touching docs (<=98.5%).
    if area_ratio <= 0.90:
        area_score = min(area_ratio / 0.12, 1.0)
    else:
        area_score = max(0.70, 1.0 - ((area_ratio - 0.90) / 0.085) * 0.30)

    edge_support = _boundary_edge_support(quad, gray)

    score = (
        0.25 * area_score
        + 0.30 * rectangularity
        + 0.25 * contrast_norm
        + 0.10 * edge_support
        + 0.10 * min_cos_penalty
    )
    return float(max(0.0, min(1.0, score))), float(rectangularity)


def _line_from_segment(
    x1: float, y1: float, x2: float, y2: float
) -> tuple[float, float, float, float, float]:
    """Return unit normal (nx, ny), offset d, angle_deg [0, 180), length."""
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    nx = -dy / length
    ny = dx / length
    if nx < 0.0 or (abs(nx) < 1e-9 and ny < 0.0):
        nx, ny = -nx, -ny
    d = nx * x1 + ny * y1
    angle = math.degrees(math.atan2(dy, dx)) % 180.0
    return nx, ny, d, angle, length


def _intersect_lines(
    l1: tuple[float, float, float, float, float],
    l2: tuple[float, float, float, float, float],
    *,
    min_sin_angle: float,
) -> tuple[float, float] | None:
    """Intersect two normalized lines; return None if near-parallel/singular."""
    nx1, ny1, d1, _, _ = l1
    nx2, ny2, d2, _, _ = l2
    det = nx1 * ny2 - ny1 * nx2
    if abs(det) < min_sin_angle:
        return None
    x = (d1 * ny2 - ny1 * d2) / det
    y = (nx1 * d2 - d1 * nx2) / det
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return float(x), float(y)


def _extract_lsd_candidates(
    gray: np.ndarray,
    work_w: int,
    work_h: int,
) -> list[_WorkingCandidate]:
    """Gated Stage F19 refinement using OpenCV LSD line-segment intersections.

    Rejects parallel/near-parallel line pairs, distant intersections outside
    15% frame margin, and invalid/non-convex quadrilaterals.
    """
    lsd = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD)
    detected, _, _, _ = lsd.detect(gray)
    if detected is None or len(detected) == 0:
        return []

    min_seg_len = 0.08 * float(min(work_w, work_h))
    lines: list[tuple[float, float, float, float, float]] = []
    for seg in detected.reshape(-1, 4):
        x1, y1, x2, y2 = (float(seg[0]), float(seg[1]), float(seg[2]), float(seg[3]))
        if math.hypot(x2 - x1, y2 - y1) >= min_seg_len:
            lines.append(_line_from_segment(x1, y1, x2, y2))

    if len(lines) < 4:
        return []

    # Group lines into two dominant orientation families separated by 55..125 deg.
    bins = np.zeros(18, dtype=np.float64)
    for _, _, _, ang, length in lines:
        bins[int(ang // 10.0) % 18] += length
    dom_ang = (float(np.argmax(bins)) + 0.5) * 10.0

    def _ang_dist(a: float, b: float) -> float:
        diff = abs(a - b) % 180.0
        return min(diff, 180.0 - diff)

    fam1 = [ln for ln in lines if _ang_dist(ln[3], dom_ang) <= 25.0]
    fam2 = [ln for ln in lines if 55.0 <= _ang_dist(ln[3], dom_ang) <= 125.0]
    fam1.sort(key=lambda ln: ln[4], reverse=True)
    fam2.sort(key=lambda ln: ln[4], reverse=True)

    # Deduplicate near-collinear lines and keep up to 4 per family.
    def _dedup(
        family: list[tuple[float, float, float, float, float]],
    ) -> list[tuple[float, float, float, float, float]]:
        kept: list[tuple[float, float, float, float, float]] = []
        sep_tol = 0.03 * float(min(work_w, work_h))
        for cand in family:
            if all(
                abs(cand[2] - k[2]) > sep_tol or _ang_dist(cand[3], k[3]) > 8.0
                for k in kept
            ):
                kept.append(cand)
            if len(kept) >= 4:
                break
        return kept

    top1 = _dedup(fam1)
    top2 = _dedup(fam2)
    if len(top1) < 2 or len(top2) < 2:
        return []

    min_sin = math.sin(math.radians(15.0))
    margin = 0.15 * float(max(work_w, work_h))
    min_pair_sep = 0.12 * float(min(work_w, work_h))
    img_area = float(work_w * work_h)
    results: list[_WorkingCandidate] = []

    for i1 in range(len(top1)):
        for i2 in range(i1 + 1, len(top1)):
            l1a, l1b = top1[i1], top1[i2]
            if abs(l1a[2] - l1b[2]) < min_pair_sep and _ang_dist(l1a[3], l1b[3]) < 5.0:
                continue
            for j1 in range(len(top2)):
                for j2 in range(j1 + 1, len(top2)):
                    l2a, l2b = top2[j1], top2[j2]
                    if (
                        abs(l2a[2] - l2b[2]) < min_pair_sep
                        and _ang_dist(l2a[3], l2b[3]) < 5.0
                    ):
                        continue
                    pts: list[tuple[float, float]] = []
                    valid_inter = True
                    for la in (l1a, l1b):
                        for lb in (l2a, l2b):
                            pt = _intersect_lines(la, lb, min_sin_angle=min_sin)
                            if pt is None:
                                valid_inter = False
                                break
                            px, py = pt
                            if (
                                px < -margin
                                or py < -margin
                                or px > float(work_w - 1) + margin
                                or py > float(work_h - 1) + margin
                            ):
                                valid_inter = False
                                break
                            pts.append(pt)
                        if not valid_inter:
                            break
                    if not valid_inter or len(pts) != 4:
                        continue
                    try:
                        ordered = order_corners_tl_tr_br_bl(pts)
                    except ValueError:
                        continue
                    clamped = clamp_corners(ordered, work_w, work_h)
                    ok, _ = validate_quad_points(
                        clamped, min_area=max(100.0, 0.04 * img_area)
                    )
                    if not ok:
                        continue
                    score, solidity = _score_candidate(clamped, None, gray, img_area)
                    if score <= 0.0:
                        continue
                    is_clipped, is_ambig = _assess_boundary_clipping(
                        clamped, None, work_w, work_h
                    )
                    results.append(
                        _build_working_candidate(
                            quad=clamped,
                            raw_score=score,
                            is_clipped=is_clipped,
                            is_ambiguous_border=is_ambig,
                            solidity=solidity,
                        )
                    )
    return results


def _suppress_overlapping_candidates(
    candidates: list[_WorkingCandidate],
    *,
    iou_threshold: float = DEFAULT_CANDIDATE_IOU_THRESHOLD,
    max_candidates: int = 5,
) -> list[_WorkingCandidate]:
    """Validate, deduplicate overlapping detections, and rank by effective score.

    Same-document overlap suppression compares ``raw_score`` first so an
    overlapping unclipped fragment cannot suppress a geometrically tighter
    positively clipped boundary (preserving F17 safety). After NMS, all distinct
    surviving documents are ranked strictly descending by final effective
    ``score`` (with clipping caps already applied) before ``max_candidates``
    truncation.
    """
    valid_pool: list[_WorkingCandidate] = []
    for cand in candidates:
        ok, _ = validate_quad_points(cand.quad, min_area=100.0)
        if ok:
            valid_pool.append(cand)

    valid_pool.sort(key=lambda c: (c.raw_score, c.score), reverse=True)
    kept: list[_WorkingCandidate] = []
    for cand in valid_pool:
        if all(polygon_iou(cand.quad, prev.quad) <= iou_threshold for prev in kept):
            kept.append(cand)

    kept.sort(key=lambda c: (c.score, not c.is_clipped), reverse=True)
    return kept[: max(1, int(max_candidates))]


class ProvisionalClassicalV1Detector(BaseDocumentDetector):
    """Provisional segmentation + contour/hull + gated LSD classical detector."""

    def __init__(
        self,
        *,
        working_max_dim: int = 1024,
        min_confidence: float = 0.45,
        fallback_inset_ratio: float = 0.05,
        refinement_gate_score: float = DEFAULT_REFINEMENT_GATE_SCORE,
        manual_review_threshold: float = DEFAULT_MANUAL_REVIEW_THRESHOLD,
        iou_threshold: float = DEFAULT_CANDIDATE_IOU_THRESHOLD,
    ) -> None:
        self._working_max_dim = max(128, int(working_max_dim))
        self._min_confidence = float(min_confidence)
        self._fallback_inset_ratio = float(fallback_inset_ratio)
        self._refinement_gate_score = float(refinement_gate_score)
        self._manual_review_threshold = float(manual_review_threshold)
        self._iou_threshold = float(iou_threshold)

    @property
    def pipeline_id(self) -> str:
        return "provisional_classical_seg_contour_v1"

    @property
    def pipeline_version(self) -> str:
        return "0.1.0-provisional"

    @property
    def is_provisional(self) -> bool:
        return True

    def detect(
        self,
        image_bgr: np.ndarray,
        *,
        max_candidates: int = 5,
    ) -> DetectionResult:
        if (
            image_bgr is None
            or not isinstance(image_bgr, np.ndarray)
            or image_bgr.size == 0
        ):
            raise ValueError("Input image must be a non-empty NumPy array.")
        if image_bgr.ndim not in (2, 3):
            raise ValueError(f"Unsupported image dimensions: {image_bgr.ndim}")

        full_h, full_w = image_bgr.shape[:2]
        t_start = time.perf_counter()
        if full_h < 16 or full_w < 16:
            return self._fallback(
                full_w,
                full_h,
                "image_too_small",
                stage_path=("size_guard",),
                timings_ms={
                    "total_ms": round((time.perf_counter() - t_start) * 1000.0, 3)
                },
            )

        stage_path: list[str] = ["working_resize"]
        try:
            t0 = time.perf_counter()
            working, scale_x, scale_y = _resize_for_working(
                image_bgr, self._working_max_dim
            )
            gray = _to_grayscale(working)
            t_resize = time.perf_counter()

            stage_path.append("segmentation_masks")
            masks = _build_segmentation_masks(gray)
            t_seg = time.perf_counter()
            if not masks:
                return self._fallback(
                    full_w,
                    full_h,
                    "low_variance_image",
                    stage_path=tuple(stage_path),
                    timings_ms={
                        "resize_ms": round((t_resize - t0) * 1000.0, 3),
                        "segmentation_ms": round((t_seg - t_resize) * 1000.0, 3),
                        "total_ms": round((t_seg - t_start) * 1000.0, 3),
                    },
                )

            work_h, work_w = gray.shape[:2]
            img_area = float(work_w * work_h)
            stage_path.append("contour_hull_primary")

            primary_candidates: list[_WorkingCandidate] = []
            for mask in masks:
                # F16: Pad mask with 0-border so frame-touching edges remain closed.
                padded = cv2.copyMakeBorder(
                    mask,
                    _MASK_PAD_PX,
                    _MASK_PAD_PX,
                    _MASK_PAD_PX,
                    _MASK_PAD_PX,
                    cv2.BORDER_CONSTANT,
                    value=0,
                )
                contours, _ = cv2.findContours(
                    padded, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                )
                for contour in contours:
                    shifted = contour.copy()
                    shifted[:, 0, 0] -= _MASK_PAD_PX
                    shifted[:, 0, 1] -= _MASK_PAD_PX
                    c_area = float(cv2.contourArea(shifted))
                    if c_area < 0.04 * img_area or c_area > 0.985 * img_area:
                        continue
                    extracted = _extract_quad_from_contour(
                        shifted, work_w=work_w, work_h=work_h
                    )
                    if extracted is None:
                        continue
                    quad, hull = extracted
                    score, solidity = _score_candidate(quad, c_area, gray, img_area)
                    if score <= 0.0:
                        continue
                    is_clipped, is_ambig = _assess_boundary_clipping(
                        quad, hull, work_w, work_h
                    )
                    primary_candidates.append(
                        _build_working_candidate(
                            quad=quad,
                            raw_score=score,
                            is_clipped=is_clipped,
                            is_ambiguous_border=is_ambig,
                            solidity=solidity,
                        )
                    )

            t_cand = time.perf_counter()
            best_primary = (
                max(primary_candidates, key=lambda c: c.score)
                if primary_candidates
                else None
            )

            # F96: Gate LSD line refinement strictly to low-score/irregular cases.
            all_candidates = list(primary_candidates)
            needs_refinement = (
                best_primary is None
                or best_primary.score < self._refinement_gate_score
                or best_primary.solidity < 0.85
            )
            if needs_refinement:
                stage_path.append("lsd_line_refinement")
                lsd_cands = _extract_lsd_candidates(gray, work_w, work_h)
                # Preserve existing valid candidates; only add valid LSD quads.
                all_candidates.extend(lsd_cands)

            t_ref = time.perf_counter()
            ranked = _suppress_overlapping_candidates(
                all_candidates,
                iou_threshold=self._iou_threshold,
                max_candidates=max(1, int(max_candidates)),
            )

            # Scale ranked candidates back to full resolution, preserving exact
            # pairing between working metadata and scaled CandidateQuad entries.
            ranked_pairs: list[tuple[_WorkingCandidate, CandidateQuad]] = []
            for cand in ranked:
                scaled_q = clamp_corners(
                    scale_corners(cand.quad, scale_x, scale_y), full_w, full_h
                )
                scaled_q = order_corners_tl_tr_br_bl(scaled_q)
                ok_full, _ = validate_quad_points(scaled_q, min_area=100.0)
                if not ok_full:
                    continue
                ranked_pairs.append(
                    (
                        cand,
                        CandidateQuad(
                            corners=scaled_q,
                            confidence=cand.score,
                            is_clipped=cand.is_clipped,
                        ),
                    )
                )

            ranked_pairs.sort(
                key=lambda pair: (pair[1].confidence, not pair[1].is_clipped),
                reverse=True,
            )
            full_candidates = [pair[1] for pair in ranked_pairs]

            t_score = time.perf_counter()
            timings_ms = {
                "resize_ms": round((t_resize - t0) * 1000.0, 3),
                "segmentation_ms": round((t_seg - t_resize) * 1000.0, 3),
                "candidate_ms": round((t_cand - t_seg) * 1000.0, 3),
                "refinement_ms": round((t_ref - t_cand) * 1000.0, 3),
                "scoring_ms": round((t_score - t_ref) * 1000.0, 3),
                "total_ms": round((t_score - t_start) * 1000.0, 3),
            }

            if not ranked_pairs:
                return self._fallback(
                    full_w,
                    full_h,
                    "no_document_above_threshold",
                    stage_path=tuple(stage_path),
                    timings_ms=timings_ms,
                )

            top_working, top_full = ranked_pairs[0]

            # F17: Positively supported clipping caps confidence below auto-accept
            # and routes to manual review with the detected boundary preserved.
            if top_full.is_clipped:
                return DetectionResult(
                    corners=top_full.corners,
                    confidence=top_full.confidence,
                    auto_detected=False,
                    is_clipped=True,
                    pipeline_id=self.pipeline_id,
                    pipeline_version=self.pipeline_version,
                    is_provisional=True,
                    failure_reason="clipped_document",
                    needs_manual_review=True,
                    candidates=tuple(full_candidates),
                    stage_path=tuple(stage_path),
                    timings_ms=timings_ms,
                )

            if top_full.confidence < self._min_confidence:
                return self._fallback(
                    full_w,
                    full_h,
                    "no_document_above_threshold",
                    confidence=top_full.confidence,
                    candidates=tuple(full_candidates),
                    stage_path=tuple(stage_path),
                    timings_ms=timings_ms,
                )

            needs_review = bool(
                top_working.is_ambiguous_border
                or top_full.confidence < self._manual_review_threshold
            )
            return DetectionResult(
                corners=top_full.corners,
                confidence=top_full.confidence,
                auto_detected=True,
                is_clipped=False,
                pipeline_id=self.pipeline_id,
                pipeline_version=self.pipeline_version,
                is_provisional=True,
                failure_reason=None,
                needs_manual_review=needs_review,
                candidates=tuple(full_candidates),
                stage_path=tuple(stage_path),
                timings_ms=timings_ms,
            )
        except Exception:
            return self._fallback(
                full_w,
                full_h,
                "detection_internal_fallback",
                stage_path=tuple(stage_path),
                timings_ms={
                    "total_ms": round((time.perf_counter() - t_start) * 1000.0, 3)
                },
            )

    def _fallback(
        self,
        width: int,
        height: int,
        reason: str,
        *,
        confidence: float = 0.0,
        candidates: tuple[CandidateQuad, ...] = (),
        stage_path: tuple[str, ...] = (),
        timings_ms: dict[str, float] | None = None,
    ) -> DetectionResult:
        return DetectionResult(
            corners=build_fallback_quad(
                width, height, inset_ratio=self._fallback_inset_ratio
            ),
            confidence=confidence,
            auto_detected=False,
            is_clipped=False,
            pipeline_id=self.pipeline_id,
            pipeline_version=self.pipeline_version,
            is_provisional=True,
            failure_reason=reason,
            needs_manual_review=True,
            candidates=candidates,
            stage_path=stage_path,
            timings_ms=timings_ms,
        )


def get_active_detector(
    *,
    working_max_dim: int = 1024,
) -> BaseDocumentDetector:
    """Return the active classical detector instance.

    Currently returns the provisional V1 baseline pending BLK-P6-01 resolution.
    """
    return ProvisionalClassicalV1Detector(working_max_dim=working_max_dim)
