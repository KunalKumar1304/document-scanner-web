"""Cyclic corner correspondence and Normalized Corner Error (NCE) metrics."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from evaluation.contracts.errors import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
)
from evaluation.geometry import Point2D, validate_quadrilateral


@dataclass(frozen=True)
class CornerErrorResult:
    """Deterministic cyclic corner-correspondence and normalized error breakdown."""

    mean_normalized_error: float
    max_normalized_error: float
    mean_pixel_error: float
    max_pixel_error: float
    image_diagonal: float
    correspondence_indices: tuple[int, int, int, int]
    is_reversed_winding: bool
    per_corner_pixel_errors: tuple[float, float, float, float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mean_normalized_error": self.mean_normalized_error,
            "max_normalized_error": self.max_normalized_error,
            "mean_pixel_error": self.mean_pixel_error,
            "max_pixel_error": self.max_pixel_error,
            "image_diagonal": self.image_diagonal,
            "correspondence_indices": list(self.correspondence_indices),
            "is_reversed_winding": self.is_reversed_winding,
            "per_corner_pixel_errors": list(self.per_corner_pixel_errors),
        }


def _cyclic_bijections() -> list[tuple[tuple[int, int, int, int], bool]]:
    """Return the exact 8 adjacency-preserving vertex bijections for quadrilaterals.

    4 cyclic shifts preserving order + 4 cyclic shifts of reversed order.
    Arbitrary permutations that break edge adjacency are excluded.
    """
    bijections: list[tuple[tuple[int, int, int, int], bool]] = []
    for shift in range(4):
        bijections.append((tuple((i + shift) % 4 for i in range(4)), False))  # type: ignore[arg-type]
    for shift in range(4):
        bijections.append((tuple((shift - i) % 4 for i in range(4)), True))  # type: ignore[arg-type]
    return bijections


_EIGHT_CYCLIC_BIJECTIONS = _cyclic_bijections()


def _validate_image_dimensions(image_width: Any, image_height: Any) -> tuple[float, float, float]:
    for name, val in [("image_width", image_width), ("image_height", image_height)]:
        if (
            not isinstance(val, (int, float))
            or isinstance(val, bool)
            or not math.isfinite(float(val))
            or float(val) <= 0.0
        ):
            raise ContractValidationError(
                [
                    EvaluationError(
                        category=ErrorCategory.SCHEMA_VALIDATION,
                        code="INVALID_IMAGE_DIMENSION_FOR_NCE",
                        message=f"{name} must be a finite positive number, got {val!r}.",
                        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                        context={"field": name, "value": repr(val)},
                    )
                ]
            )
    w = float(image_width)
    h = float(image_height)
    diag = math.hypot(w, h)
    if not math.isfinite(diag) or diag <= 0.0:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.GEOMETRY,
                    code="INVALID_IMAGE_DIAGONAL",
                    message=f"Computed image diagonal must be finite and > 0, got {diag!r}.",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                )
            ]
        )
    return w, h, diag


def _require_valid_quad_corners(quad: Any, label: str) -> tuple[Point2D, Point2D, Point2D, Point2D]:
    res = validate_quadrilateral(quad)
    if not res.is_valid or res.corners is None:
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
    return res.corners


def compute_corner_error(
    ground_truth_quad: Any,
    predicted_quad: Any,
    image_width: float,
    image_height: float,
) -> CornerErrorResult:
    """Compute cyclic-order-invariant Normalized Corner Error (mean and max).

    Follows evaluation_metrics_specification.md §1.2–1.3:
      - Evaluates the 8 adjacency-preserving vertex bijections to select c* minimizing
        mean Euclidean distance.
      - Normalizes by EXIF-corrected image diagonal D = sqrt(W^2 + H^2).
      - Rejects invalid or incomplete quadrilaterals via ContractValidationError.
    """
    gt = _require_valid_quad_corners(ground_truth_quad, "ground_truth_quad")
    pred = _require_valid_quad_corners(predicted_quad, "predicted_quad")
    _, _, diag = _validate_image_dimensions(image_width, image_height)

    best_mean_px: float | None = None
    best_dists: tuple[float, float, float, float] | None = None
    best_indices: tuple[int, int, int, int] = (0, 1, 2, 3)
    best_reversed = False

    for indices, is_rev in _EIGHT_CYCLIC_BIJECTIONS:
        d0 = math.hypot(gt[0][0] - pred[indices[0]][0], gt[0][1] - pred[indices[0]][1])
        d1 = math.hypot(gt[1][0] - pred[indices[1]][0], gt[1][1] - pred[indices[1]][1])
        d2 = math.hypot(gt[2][0] - pred[indices[2]][0], gt[2][1] - pred[indices[2]][1])
        d3 = math.hypot(gt[3][0] - pred[indices[3]][0], gt[3][1] - pred[indices[3]][1])
        mean_px = 0.25 * (d0 + d1 + d2 + d3)

        if best_mean_px is None or mean_px < best_mean_px:
            best_mean_px = mean_px
            best_dists = (d0, d1, d2, d3)
            best_indices = indices
            best_reversed = is_rev

    assert best_mean_px is not None and best_dists is not None
    max_px = max(best_dists)
    return CornerErrorResult(
        mean_normalized_error=best_mean_px / diag,
        max_normalized_error=max_px / diag,
        mean_pixel_error=best_mean_px,
        max_pixel_error=max_px,
        image_diagonal=diag,
        correspondence_indices=best_indices,
        is_reversed_winding=best_reversed,
        per_corner_pixel_errors=best_dists,
    )
