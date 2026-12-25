"""Convex quadrilateral intersection, union, and IoU using cv2.intersectConvexConvex (D2).

Precision Note:
    `cv2.intersectConvexConvex` requires `np.float32` vertex arrays.
    Before casting to `float32`, both polygons are shifted by a shared float64
    origin `(ox, oy)` (an exact area-preserving translation) to minimize float32
    cancellation for large-offset or out-of-bounds coordinates. Original caller
    coordinates are never modified or clamped. Individual polygon areas (`area_a`,
    `area_b`) are computed in `float64` via the shoelace formula.
"""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np

from evaluation.contracts.errors import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
)

from .polygon import Point2D
from .validation import DEFAULT_AREA_EPS, DEFAULT_COORD_EPS, validate_quadrilateral


def _require_valid_quad(
    quad: Any,
    label: str,
    *,
    coord_eps: float,
    area_eps: float,
) -> tuple[tuple[Point2D, Point2D, Point2D, Point2D], float]:
    res = validate_quadrilateral(quad, coord_eps=coord_eps, area_eps=area_eps)
    if not res.is_valid or res.corners is None or res.area is None:
        err = res.error or EvaluationError(
            category=ErrorCategory.GEOMETRY,
            code="QUAD_INVALID",
            message=f"{label} failed quadrilateral validation.",
            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
            context={"quad_label": label},
        )
        raise ContractValidationError(
            [
                EvaluationError(
                    category=err.category,
                    code=err.code,
                    message=f"{label}: {err.message}",
                    recoverability=err.recoverability,
                    context={**err.context, "quad_label": label},
                )
            ]
        )
    return res.corners, res.area


def _to_normalized_float32(
    pts_a: tuple[Point2D, Point2D, Point2D, Point2D],
    pts_b: tuple[Point2D, Point2D, Point2D, Point2D],
) -> tuple[np.ndarray, np.ndarray, float]:
    """Shift by shared origin and isotropically scale for optimal float32 precision.

    Returns (arr_a, arr_b, scale) such that returned area must be divided by scale^2.
    Translation and isotropic scaling preserve polygon similarity and IoU exactly.
    """
    all_pts = pts_a + pts_b
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    ox = min(xs)
    oy = min(ys)
    extent = max(max(xs) - ox, max(ys) - oy)
    scale = (1.0 / extent) if (extent > 0.0 and (extent < 1.0 or extent > 1e4)) else 1.0
    arr_a = np.array([[(p[0] - ox) * scale, (p[1] - oy) * scale] for p in pts_a], dtype=np.float32)
    arr_b = np.array([[(p[0] - ox) * scale, (p[1] - oy) * scale] for p in pts_b], dtype=np.float32)
    return arr_a, arr_b, scale


def intersection_area(
    quad_a: Any,
    quad_b: Any,
    *,
    coord_eps: float = DEFAULT_COORD_EPS,
    area_eps: float = DEFAULT_AREA_EPS,
) -> float:
    """Compute continuous intersection area of two valid convex quadrilaterals.

    Raises ContractValidationError with structured EvaluationError on invalid geometry
    or numerical failure — never silently returns 0.0 for invalid inputs.
    """
    pts_a, area_a = _require_valid_quad(quad_a, "quad_a", coord_eps=coord_eps, area_eps=area_eps)
    pts_b, area_b = _require_valid_quad(quad_b, "quad_b", coord_eps=coord_eps, area_eps=area_eps)

    try:
        arr_a, arr_b, scale = _to_normalized_float32(pts_a, pts_b)
        raw_area, _ = cv2.intersectConvexConvex(arr_a, arr_b, handleNested=True)
    except Exception as exc:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.GEOMETRY,
                    code="INTERSECTION_BACKEND_ERROR",
                    message=f"cv2.intersectConvexConvex failed: {type(exc).__name__}: {exc}",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                )
            ]
        ) from exc

    inter = float(raw_area) / (scale * scale)
    if not math.isfinite(inter):
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.GEOMETRY,
                    code="INTERSECTION_NON_FINITE",
                    message=f"cv2.intersectConvexConvex returned non-finite area: {inter!r}.",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                )
            ]
        )

    if inter < 0.0:
        inter = 0.0
    max_possible = min(area_a, area_b)
    # Guard only against tiny float32 rounding overshoot beyond the smaller polygon area.
    if inter > max_possible:
        if inter - max_possible <= max(1e-5 * max_possible, 1e-10):
            inter = max_possible
        else:
            raise ContractValidationError(
                [
                    EvaluationError(
                        category=ErrorCategory.GEOMETRY,
                        code="INTERSECTION_NUMERICAL_INCONSISTENCY",
                        message=(
                            f"Intersection area {inter:.8g} exceeds min(area_a, area_b)={max_possible:.8g} "
                            "beyond float32 rounding tolerance."
                        ),
                        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                    )
                ]
            )
    return inter


def union_area(
    quad_a: Any,
    quad_b: Any,
    *,
    coord_eps: float = DEFAULT_COORD_EPS,
    area_eps: float = DEFAULT_AREA_EPS,
) -> float:
    """Compute continuous union area: area(A) + area(B) - area(A ∩ B)."""
    _, area_a = _require_valid_quad(quad_a, "quad_a", coord_eps=coord_eps, area_eps=area_eps)
    _, area_b = _require_valid_quad(quad_b, "quad_b", coord_eps=coord_eps, area_eps=area_eps)
    inter = intersection_area(quad_a, quad_b, coord_eps=coord_eps, area_eps=area_eps)
    total = area_a + area_b - inter
    return max(total, max(area_a, area_b))


def quadrilateral_iou(
    quad_a: Any,
    quad_b: Any,
    *,
    coord_eps: float = DEFAULT_COORD_EPS,
    area_eps: float = DEFAULT_AREA_EPS,
) -> float:
    """Compute continuous, unclamped IoU = Area(A ∩ B) / Area(A ∪ B) in [0.0, 1.0].

    Requires both inputs to be valid convex quadrilaterals. Raises ContractValidationError
    on invalid geometry or numerical errors; never silently maps invalid inputs to 0.0.
    """
    _, area_a = _require_valid_quad(quad_a, "quad_a", coord_eps=coord_eps, area_eps=area_eps)
    _, area_b = _require_valid_quad(quad_b, "quad_b", coord_eps=coord_eps, area_eps=area_eps)
    inter = intersection_area(quad_a, quad_b, coord_eps=coord_eps, area_eps=area_eps)
    u_area = area_a + area_b - inter
    if u_area <= 0.0 or not math.isfinite(u_area):
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.GEOMETRY,
                    code="UNION_NON_POSITIVE",
                    message=f"Invalid union area for IoU calculation: {u_area!r}.",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                )
            ]
        )
    iou = inter / u_area
    return min(1.0, max(0.0, iou))
