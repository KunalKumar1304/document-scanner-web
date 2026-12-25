"""Strict quadrilateral structural and geometric validation (no silent clamping).

Separates structural validity (4 finite 2D real coordinates) from geometric validity
(non-duplicate, non-degenerate, non-self-intersecting, strictly convex quadrilateral).
Never assumes an unverified input or DocumentQuad is valid and convex.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from evaluation.contracts.errors import ErrorCategory, ErrorRecoverability, EvaluationError
from evaluation.contracts.records import DocumentQuad
from evaluation.taxonomy import GeometryValidity

from .polygon import Point2D, cross_product, edge_length, signed_polygon_area

DEFAULT_COORD_EPS = 1e-9
DEFAULT_AREA_EPS = 1e-12


@dataclass(frozen=True)
class GeometryValidationResult:
    """Deterministic result of quadrilateral validation."""

    is_structurally_valid: bool
    is_geometrically_valid: bool
    validity: GeometryValidity
    corners: tuple[Point2D, Point2D, Point2D, Point2D] | None = None
    signed_area: float | None = None
    area: float | None = None
    winding: str | None = None
    error: EvaluationError | None = None

    @property
    def is_valid(self) -> bool:
        return self.is_structurally_valid and self.is_geometrically_valid


def _geo_err(code: str, message: str, context: dict[str, Any] | None = None) -> EvaluationError:
    return EvaluationError(
        category=ErrorCategory.GEOMETRY,
        code=code,
        message=message,
        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
        context=context or {},
    )


def _is_finite_real(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _segments_properly_cross(p1: Point2D, q1: Point2D, p2: Point2D, q2: Point2D, eps: float) -> bool:
    """Return True if open segments p1-q1 and p2-q2 strictly cross (bowtie intersection)."""
    o1 = cross_product(p1, q1, p2)
    o2 = cross_product(p1, q1, q2)
    o3 = cross_product(p2, q2, p1)
    o4 = cross_product(p2, q2, q1)
    return ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    )


def validate_quadrilateral(
    raw_input: Any,
    *,
    coord_eps: float = DEFAULT_COORD_EPS,
    area_eps: float = DEFAULT_AREA_EPS,
) -> GeometryValidationResult:
    """Strictly validate a 4-corner 2D quadrilateral without modifying or clamping coordinates.

    Accepts either a DocumentQuad (ignoring any pre-attached `validity` flag) or a raw
    4-element sequence of 2-element (x, y) coordinate sequences.
    """
    corners_raw = raw_input.corners if isinstance(raw_input, DocumentQuad) else raw_input

    # 1. Structural validation: exactly 4 points, each with 2 real finite coordinates.
    if not isinstance(corners_raw, (list, tuple)) or len(corners_raw) != 4:
        return GeometryValidationResult(
            is_structurally_valid=False,
            is_geometrically_valid=False,
            validity=GeometryValidity.INVALID_POINT_COUNT,
            error=_geo_err(
                "QUAD_INVALID_POINT_COUNT",
                "Quadrilateral must contain exactly 4 corner points.",
                {"received_type": type(corners_raw).__name__},
            ),
        )

    pts: list[Point2D] = []
    for idx, pt in enumerate(corners_raw):
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            return GeometryValidationResult(
                is_structurally_valid=False,
                is_geometrically_valid=False,
                validity=GeometryValidity.INVALID_COORDINATE,
                error=_geo_err(
                    "QUAD_INVALID_POINT_SHAPE",
                    f"Corner[{idx}] must be a 2D (x, y) sequence.",
                    {"index": idx},
                ),
            )
        x, y = pt[0], pt[1]
        if not isinstance(x, (int, float)) or isinstance(x, bool) or not isinstance(y, (int, float)) or isinstance(y, bool):
            return GeometryValidationResult(
                is_structurally_valid=False,
                is_geometrically_valid=False,
                validity=GeometryValidity.INVALID_COORDINATE,
                error=_geo_err(
                    "QUAD_NON_NUMERIC_COORDINATE",
                    f"Corner[{idx}] contains non-numeric coordinates.",
                    {"index": idx},
                ),
            )
        xf, yf = float(x), float(y)
        if not (math.isfinite(xf) and math.isfinite(yf)):
            return GeometryValidationResult(
                is_structurally_valid=False,
                is_geometrically_valid=False,
                validity=GeometryValidity.NON_FINITE_COORDINATE,
                error=_geo_err(
                    "QUAD_NON_FINITE_COORDINATE",
                    f"Corner[{idx}] contains NaN or infinite coordinates.",
                    {"index": idx},
                ),
            )
        pts.append((xf, yf))

    quad: tuple[Point2D, Point2D, Point2D, Point2D] = (pts[0], pts[1], pts[2], pts[3])

    # 2. Duplicate corners check (all pairs).
    for i in range(4):
        for j in range(i + 1, 4):
            if edge_length(quad[i], quad[j]) <= coord_eps:
                return GeometryValidationResult(
                    is_structurally_valid=True,
                    is_geometrically_valid=False,
                    validity=GeometryValidity.DUPLICATE_CORNERS,
                    corners=quad,
                    error=_geo_err(
                        "QUAD_DUPLICATE_CORNERS",
                        f"Corners {i} and {j} are coincident within tolerance {coord_eps}.",
                        {"indices": [i, j], "coord_eps": coord_eps},
                    ),
                )

    # 3. Self-intersection check FIRST (symmetric bowties have signed area = 0.0,
    #    so running self-intersection before area avoids misclassifying them as degenerate).
    s_area = signed_polygon_area(quad)
    abs_area = abs(s_area)
    # Estimate bounding-box area scale so epsilon remains appropriate even for symmetric bowties.
    xs = [p[0] for p in quad]
    ys = [p[1] for p in quad]
    bbox_area = max((max(xs) - min(xs)) * (max(ys) - min(ys)), 0.0)
    scale_cross = max(abs_area, bbox_area, 1.0)
    cross_eps = area_eps if scale_cross <= 1.0 else max(area_eps, 1e-12 * scale_cross)
    if _segments_properly_cross(quad[0], quad[1], quad[2], quad[3], cross_eps) or _segments_properly_cross(
        quad[1], quad[2], quad[3], quad[0], cross_eps
    ):
        return GeometryValidationResult(
            is_structurally_valid=True,
            is_geometrically_valid=False,
            validity=GeometryValidity.SELF_INTERSECTING,
            corners=quad,
            signed_area=s_area,
            area=abs_area,
            error=_geo_err(
                "QUAD_SELF_INTERSECTING",
                "Non-adjacent quadrilateral edges intersect (self-intersecting polygon).",
            ),
        )

    # 4. Signed area & degenerate polygon check.
    if abs_area <= area_eps:
        return GeometryValidationResult(
            is_structurally_valid=True,
            is_geometrically_valid=False,
            validity=GeometryValidity.DEGENERATE_AREA,
            corners=quad,
            signed_area=s_area,
            area=abs_area,
            winding="degenerate",
            error=_geo_err(
                "QUAD_DEGENERATE_AREA",
                f"Quadrilateral area {abs_area:.6g} is degenerate (<= {area_eps}).",
                {"area": abs_area, "area_eps": area_eps},
            ),
        )

    # 5. Strict convexity check (all 4 consecutive turn cross products share the same non-zero sign).
    signs: list[int] = []
    for i in range(4):
        c = cross_product(quad[i], quad[(i + 1) % 4], quad[(i + 2) % 4])
        if c > cross_eps:
            signs.append(1)
        elif c < -cross_eps:
            signs.append(-1)
        else:
            signs.append(0)

    if 0 in signs:
        return GeometryValidationResult(
            is_structurally_valid=True,
            is_geometrically_valid=False,
            validity=GeometryValidity.DEGENERATE_AREA,
            corners=quad,
            signed_area=s_area,
            area=abs_area,
            error=_geo_err(
                "QUAD_COLLINEAR_VERTEX",
                "Quadrilateral contains collinear consecutive vertices.",
                {"turn_signs": signs},
            ),
        )

    if len(set(signs)) != 1:
        return GeometryValidationResult(
            is_structurally_valid=True,
            is_geometrically_valid=False,
            validity=GeometryValidity.NON_CONVEX,
            corners=quad,
            signed_area=s_area,
            area=abs_area,
            error=_geo_err(
                "QUAD_NON_CONVEX",
                "Quadrilateral is concave (not strictly convex).",
                {"turn_signs": signs},
            ),
        )

    winding = "cw" if s_area > 0.0 else "ccw"
    return GeometryValidationResult(
        is_structurally_valid=True,
        is_geometrically_valid=True,
        validity=GeometryValidity.VALID_CONVEX_QUAD,
        corners=quad,
        signed_area=s_area,
        area=abs_area,
        winding=winding,
        error=None,
    )
