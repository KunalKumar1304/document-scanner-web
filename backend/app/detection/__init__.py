"""Document detection package (pluggable ARCH-01/02 architecture)."""

from app.detection.base import BaseDocumentDetector, CandidateQuad, DetectionResult
from app.detection.classical import ProvisionalClassicalV1Detector, get_active_detector
from app.detection.geometry import (
    DEFAULT_CANDIDATE_IOU_THRESHOLD,
    CornerTuple,
    build_fallback_quad,
    clamp_corners,
    has_self_intersection,
    is_strictly_convex,
    order_corners_tl_tr_br_bl,
    polygon_area,
    polygon_iou,
    scale_corners,
    validate_quad_points,
)

__all__ = [
    "DEFAULT_CANDIDATE_IOU_THRESHOLD",
    "BaseDocumentDetector",
    "CandidateQuad",
    "CornerTuple",
    "DetectionResult",
    "ProvisionalClassicalV1Detector",
    "build_fallback_quad",
    "clamp_corners",
    "get_active_detector",
    "has_self_intersection",
    "is_strictly_convex",
    "order_corners_tl_tr_br_bl",
    "polygon_area",
    "polygon_iou",
    "scale_corners",
    "validate_quad_points",
]
