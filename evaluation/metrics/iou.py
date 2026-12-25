"""Quadrilateral IoU metric backed by Stage 2 geometry engine."""

from __future__ import annotations

from typing import Any

from evaluation.geometry import quadrilateral_iou


def compute_quadrilateral_iou(ground_truth_quad: Any, predicted_quad: Any) -> float:
    """Compute continuous, unclamped quadrilateral IoU via Stage 2 geometry engine.

    Delegates validation and `cv2.intersectConvexConvex` clipping to
    `evaluation.geometry.quadrilateral_iou`. Raises `ContractValidationError` on
    invalid geometry — never silently converts invalid geometry into IoU = 0.0.
    """
    return quadrilateral_iou(ground_truth_quad, predicted_quad)
