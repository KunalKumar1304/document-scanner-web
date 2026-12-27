"""Deterministic quadrilateral geometry helpers (F15, F18, F22)."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

import cv2
import numpy as np

CornerTuple = tuple[
    tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]
]

DEFAULT_CANDIDATE_IOU_THRESHOLD = 0.35
_EPS = 1e-9


def _cross_2d(
    o: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_segment(
    a: tuple[float, float],
    b: tuple[float, float],
    p: tuple[float, float],
) -> bool:
    return (
        min(a[0], b[0]) - _EPS <= p[0] <= max(a[0], b[0]) + _EPS
        and min(a[1], b[1]) - _EPS <= p[1] <= max(a[1], b[1]) + _EPS
    )


def _segments_intersect(
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    p4: tuple[float, float],
) -> bool:
    d1 = _cross_2d(p3, p4, p1)
    d2 = _cross_2d(p3, p4, p2)
    d3 = _cross_2d(p1, p2, p3)
    d4 = _cross_2d(p1, p2, p4)

    if ((d1 > _EPS and d2 < -_EPS) or (d1 < -_EPS and d2 > _EPS)) and (
        (d3 > _EPS and d4 < -_EPS) or (d3 < -_EPS and d4 > _EPS)
    ):
        return True

    if abs(d1) <= _EPS and _on_segment(p3, p4, p1):
        return True
    if abs(d2) <= _EPS and _on_segment(p3, p4, p2):
        return True
    if abs(d3) <= _EPS and _on_segment(p1, p2, p3):
        return True
    return abs(d4) <= _EPS and _on_segment(p1, p2, p4)


def signed_polygon_area(points: Sequence[tuple[float, float]]) -> float:
    """Shoelace signed area in image coordinates (x right, y down).

    Positive area corresponds to clockwise winding in screen/image coordinates.
    """
    n = len(points)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return 0.5 * total


def polygon_area(points: Sequence[tuple[float, float]]) -> float:
    return abs(signed_polygon_area(points))


def has_self_intersection(quad: Sequence[tuple[float, float]]) -> bool:
    """Return True if opposite edges of a 4-point polygon intersect (bowtie)."""
    if len(quad) != 4:
        return True
    p0, p1, p2, p3 = quad[0], quad[1], quad[2], quad[3]
    return _segments_intersect(p0, p1, p2, p3) or _segments_intersect(p1, p2, p3, p0)


def is_strictly_convex(quad: Sequence[tuple[float, float]], eps: float = 1e-6) -> bool:
    """Return True iff all 4 turns share the same non-zero sign."""
    if len(quad) != 4:
        return False
    signs: list[int] = []
    for i in range(4):
        cross = _cross_2d(quad[i], quad[(i + 1) % 4], quad[(i + 2) % 4])
        if abs(cross) <= eps:
            return False
        signs.append(1 if cross > 0.0 else -1)
    return len(set(signs)) == 1


def order_corners_tl_tr_br_bl(
    points: Sequence[Sequence[float]] | np.ndarray,
) -> CornerTuple:
    """Order 4 vertices deterministically as [TL, TR, BR, BL] clockwise (F15).

    Permutation-invariant across all 24 input orderings:
    1. Canonicalize points by sorting around their centroid by polar angle
       (image coordinates: x right, y down -> ascending angle is clockwise).
    2. Rotate the cyclic order so the top-left vertex (minimum ``x + y``,
       tie-broken by minimum ``y``, then ``x``) is at index 0.
    3. Ensure clockwise winding in image coordinates (positive signed area).
    """
    if len(points) != 4:
        raise ValueError(f"Expected exactly 4 corner points, got {len(points)}.")

    pts: list[tuple[float, float]] = [(float(p[0]), float(p[1])) for p in points]
    for x, y in pts:
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("Corner coordinates must be finite numbers.")

    # Sort deterministically before centroid computation so floating-point
    # summation order is invariant across all 24 input permutations.
    canonical = sorted(pts, key=lambda p: (p[0], p[1]))
    cx = sum(p[0] for p in canonical) / 4.0
    cy = sum(p[1] for p in canonical) / 4.0

    # Sort clockwise around centroid (atan2 increases clockwise when y points down).
    cyclic = sorted(
        canonical,
        key=lambda p: (math.atan2(p[1] - cy, p[0] - cx), p[0], p[1]),
    )

    if signed_polygon_area(cyclic) < 0.0:
        cyclic = [cyclic[0], cyclic[3], cyclic[2], cyclic[1]]

    # Select top-left anchor deterministically.
    tl_idx = min(
        range(4),
        key=lambda i: (cyclic[i][0] + cyclic[i][1], cyclic[i][1], cyclic[i][0]),
    )
    rotated = [cyclic[(tl_idx + k) % 4] for k in range(4)]

    # Guard against edge cases where bowtie inputs collapse angular sorting.
    if has_self_intersection(rotated):
        best_area = -1.0
        best_perm: list[tuple[float, float]] | None = None
        for perm in itertools.permutations(canonical):
            if (
                not has_self_intersection(perm)
                and signed_polygon_area(perm) > best_area
            ):
                best_area = signed_polygon_area(perm)
                best_perm = list(perm)
        if best_perm is not None:
            tl_idx = min(
                range(4),
                key=lambda i: (
                    best_perm[i][0] + best_perm[i][1],
                    best_perm[i][1],
                    best_perm[i][0],
                ),
            )
            rotated = [best_perm[(tl_idx + k) % 4] for k in range(4)]

    return (rotated[0], rotated[1], rotated[2], rotated[3])


def validate_quad_points(
    corners: Sequence[tuple[float, float]],
    *,
    min_area: float = 100.0,
) -> tuple[bool, str | None]:
    """Validate that 4 points form a finite, non-degenerate, convex, simple quad."""
    if len(corners) != 4:
        return False, "invalid_corner_count"
    for x, y in corners:
        if not (math.isfinite(x) and math.isfinite(y)):
            return False, "non_finite_coordinates"
    if has_self_intersection(corners):
        return False, "self_intersecting_quad"
    if not is_strictly_convex(corners):
        return False, "non_convex_or_collinear_quad"
    if polygon_area(corners) < min_area:
        return False, "degenerate_area"
    return True, None


def scale_corners(
    corners: CornerTuple,
    scale_x: float,
    scale_y: float,
) -> CornerTuple:
    """Scale corner coordinates from working resolution back to full resolution."""
    return (
        (corners[0][0] * scale_x, corners[0][1] * scale_y),
        (corners[1][0] * scale_x, corners[1][1] * scale_y),
        (corners[2][0] * scale_x, corners[2][1] * scale_y),
        (corners[3][0] * scale_x, corners[3][1] * scale_y),
    )


def clamp_corners(
    corners: CornerTuple,
    width: int,
    height: int,
) -> CornerTuple:
    """Clamp corner coordinates safely inside [0, width - 1] x [0, height - 1]."""
    max_x = float(max(0, width - 1))
    max_y = float(max(0, height - 1))
    return (
        (min(max(corners[0][0], 0.0), max_x), min(max(corners[0][1], 0.0), max_y)),
        (min(max(corners[1][0], 0.0), max_x), min(max(corners[1][1], 0.0), max_y)),
        (min(max(corners[2][0], 0.0), max_x), min(max(corners[2][1], 0.0), max_y)),
        (min(max(corners[3][0], 0.0), max_x), min(max(corners[3][1], 0.0), max_y)),
    )


def build_fallback_quad(
    width: int,
    height: int,
    *,
    inset_ratio: float = 0.05,
) -> CornerTuple:
    """Return a safe, valid inset full-frame [TL, TR, BR, BL] fallback quad (F22)."""
    w = max(2, int(width))
    h = max(2, int(height))
    dx = max(0.0, min(w * inset_ratio, (w - 1) * 0.25))
    dy = max(0.0, min(h * inset_ratio, (h - 1) * 0.25))
    left = dx
    top = dy
    right = float(w - 1) - dx
    bottom = float(h - 1) - dy
    if right <= left:
        left, right = 0.0, float(w - 1)
    if bottom <= top:
        top, bottom = 0.0, float(h - 1)
    return ((left, top), (right, top), (right, bottom), (left, bottom))


def polygon_iou(
    quad_a: Sequence[tuple[float, float]],
    quad_b: Sequence[tuple[float, float]],
) -> float:
    """Compute convex quadrilateral IoU in [0.0, 1.0] (F18).

    Fail-safe on malformed input: returns 0.0 if either polygon is
    degenerate, non-convex, self-intersecting, or zero-area so invalid
    geometry can never suppress a distinct valid document.
    """
    ok_a, _ = validate_quad_points(quad_a, min_area=1e-6)
    ok_b, _ = validate_quad_points(quad_b, min_area=1e-6)
    if not ok_a or not ok_b:
        return 0.0

    area_a = polygon_area(quad_a)
    area_b = polygon_area(quad_b)
    if area_a <= 1e-6 or area_b <= 1e-6:
        return 0.0

    pts_a = np.asarray(quad_a, dtype=np.float32).reshape(-1, 2)
    pts_b = np.asarray(quad_b, dtype=np.float32).reshape(-1, 2)
    inter_area, _ = cv2.intersectConvexConvex(pts_a, pts_b)
    inter = max(0.0, float(inter_area))
    if not math.isfinite(inter) or inter <= 0.0:
        return 0.0

    union = area_a + area_b - inter
    if union <= 1e-6 or not math.isfinite(union):
        return 0.0
    return float(max(0.0, min(1.0, inter / union)))
