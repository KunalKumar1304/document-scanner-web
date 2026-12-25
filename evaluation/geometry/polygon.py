"""Pure-Python float64 polygon primitives for validated document quadrilaterals."""

from __future__ import annotations

import math
from typing import Sequence

Point2D = tuple[float, float]


def signed_polygon_area(points: Sequence[Point2D]) -> float:
    """Compute signed area via the shoelace formula in float64 precision.

    In image coordinates (+X right, +Y down):
      - signed_area > 0 corresponds to clockwise (CW) winding visually.
      - signed_area < 0 corresponds to counterclockwise (CCW) winding visually.
    """
    n = len(points)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x1, y1 = float(points[i][0]), float(points[i][1])
        x2, y2 = float(points[(i + 1) % n][0]), float(points[(i + 1) % n][1])
        total += x1 * y2 - x2 * y1
    return 0.5 * total


def polygon_area(points: Sequence[Point2D]) -> float:
    """Return non-negative polygon area in float64 precision."""
    return abs(signed_polygon_area(points))


def cross_product(o: Point2D, a: Point2D, b: Point2D) -> float:
    """2D cross product (a - o) x (b - o) in float64 precision."""
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def edge_length(a: Point2D, b: Point2D) -> float:
    """Euclidean distance between two 2D points."""
    return math.hypot(b[0] - a[0], b[1] - a[1])


def winding_direction(points: Sequence[Point2D], *, area_eps: float = 1e-12) -> str:
    """Classify winding direction in image coordinates (+X right, +Y down)."""
    s = signed_polygon_area(points)
    if s > area_eps:
        return "cw"
    if s < -area_eps:
        return "ccw"
    return "degenerate"


def has_out_of_bounds_corner(points: Sequence[Point2D], width: float, height: float) -> bool:
    """Read-only check whether any corner lies outside [0, width) x [0, height).

    Never modifies or clamps coordinates.
    """
    return any(x < 0.0 or x >= width or y < 0.0 or y >= height for x, y in points)
