"""Stage 2 geometry engine: validation, float64 polygon ops, and OpenCV convex IoU."""

from .intersection import intersection_area, quadrilateral_iou, union_area
from .polygon import (
    Point2D,
    cross_product,
    edge_length,
    has_out_of_bounds_corner,
    polygon_area,
    signed_polygon_area,
    winding_direction,
)
from .validation import (
    DEFAULT_AREA_EPS,
    DEFAULT_COORD_EPS,
    GeometryValidationResult,
    validate_quadrilateral,
)

__all__ = [
    "Point2D",
    "DEFAULT_COORD_EPS",
    "DEFAULT_AREA_EPS",
    "GeometryValidationResult",
    "validate_quadrilateral",
    "signed_polygon_area",
    "polygon_area",
    "cross_product",
    "edge_length",
    "winding_direction",
    "has_out_of_bounds_corner",
    "intersection_area",
    "union_area",
    "quadrilateral_iou",
]
