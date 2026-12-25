"""Core evaluation data contracts for Stage 1 (pure representations, no metrics)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from evaluation.taxonomy import (
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    DenominatorMembership,
    EvaluationOutcome,
    GeometryValidity,
    ImageValidity,
    SampleCategory,
    classify_denominator_membership,
)

from .errors import EvaluationError


Point2D = tuple[float, float]


def _is_real_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


@dataclass(frozen=True)
class DocumentQuad:
    """Four-vertex document boundary quadrilateral representation.

    Note: Stage 1 validates point structure, finiteness, and basic representation only.
    Convexity clipping, polygon IoU, and corner-error metrics belong to Stage 2.
    """

    corners: tuple[Point2D, Point2D, Point2D, Point2D]
    coordinate_space: AnnotationCoordinateSpace = AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE
    validity: GeometryValidity = GeometryValidity.VALID_CONVEX_QUAD

    def __post_init__(self) -> None:
        if not isinstance(self.coordinate_space, AnnotationCoordinateSpace):
            raise TypeError("coordinate_space must be AnnotationCoordinateSpace.")
        if not isinstance(self.validity, GeometryValidity):
            raise TypeError("validity must be GeometryValidity.")
        if not isinstance(self.corners, (tuple, list)) or len(self.corners) != 4:
            raise ValueError(
                f"DocumentQuad must contain exactly 4 corner points, got {type(self.corners).__name__} "
                f"of length {len(self.corners) if isinstance(self.corners, (tuple, list)) else 'N/A'}."
            )
        normalized: list[Point2D] = []
        for idx, pt in enumerate(self.corners):
            if not isinstance(pt, (tuple, list)) or len(pt) != 2:
                raise ValueError(f"Corner[{idx}] must be a 2-element (x, y) sequence, got {pt!r}.")
            x, y = pt[0], pt[1]
            if not (_is_real_finite_number(x) and _is_real_finite_number(y)):
                raise ValueError(f"Corner[{idx}] coordinates must be finite real numbers, got {pt!r}.")
            normalized.append((float(x), float(y)))
        object.__setattr__(self, "corners", tuple(normalized))

    def to_dict(self) -> dict[str, Any]:
        return {
            "corners": [[x, y] for x, y in self.corners],
            "coordinate_space": self.coordinate_space.value,
            "validity": self.validity.value,
        }


@dataclass(frozen=True)
class EvaluationSample:
    """Standardized input evaluation sample contract (normalized record core)."""

    dataset_id: DatasetId
    sample_id: str
    image_path: str
    image_width: int
    image_height: int
    image_channels: int
    image_mode: str
    sample_category: SampleCategory
    image_validity: ImageValidity
    evaluation_stratum: str
    exif_orientation: int | None = None
    exif_applied: bool = False
    exclusion_reason: str | None = None
    dataset_metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.dataset_id, DatasetId):
            raise TypeError("dataset_id must be DatasetId.")
        if not isinstance(self.sample_category, SampleCategory):
            raise TypeError("sample_category must be SampleCategory.")
        if not isinstance(self.image_validity, ImageValidity):
            raise TypeError("image_validity must be ImageValidity.")
        if not isinstance(self.sample_id, str) or not self.sample_id.strip():
            raise ValueError("sample_id must be a non-empty string.")
        if not isinstance(self.image_path, str) or not self.image_path.strip():
            raise ValueError("image_path must be a non-empty relative path string.")
        if not isinstance(self.image_width, int) or isinstance(self.image_width, bool) or self.image_width <= 0:
            raise ValueError(f"image_width must be a positive int, got {self.image_width!r}.")
        if not isinstance(self.image_height, int) or isinstance(self.image_height, bool) or self.image_height <= 0:
            raise ValueError(f"image_height must be a positive int, got {self.image_height!r}.")
        if (
            not isinstance(self.image_channels, int)
            or isinstance(self.image_channels, bool)
            or self.image_channels <= 0
        ):
            raise ValueError(f"image_channels must be a positive int, got {self.image_channels!r}.")
        if not isinstance(self.image_mode, str) or not self.image_mode.strip():
            raise ValueError("image_mode must be a non-empty string.")
        if not isinstance(self.evaluation_stratum, str) or not self.evaluation_stratum.strip():
            raise ValueError("evaluation_stratum must be a non-empty string.")
        if self.exif_orientation is not None and self.exif_orientation not in (1, 2, 3, 4, 5, 6, 7, 8):
            raise ValueError(f"exif_orientation must be 1..8 or None, got {self.exif_orientation!r}.")
        if not isinstance(self.exif_applied, bool):
            raise TypeError("exif_applied must be a bool.")
        if not isinstance(self.dataset_metadata, dict):
            raise TypeError("dataset_metadata must be a dict.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id.value,
            "sample_id": self.sample_id,
            "image_path": self.image_path,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "image_channels": self.image_channels,
            "image_mode": self.image_mode,
            "sample_category": self.sample_category.value,
            "image_validity": self.image_validity.value,
            "evaluation_stratum": self.evaluation_stratum,
            "exif_orientation": self.exif_orientation,
            "exif_applied": self.exif_applied,
            "exclusion_reason": self.exclusion_reason,
            "dataset_metadata": dict(sorted(self.dataset_metadata.items())),
        }


@dataclass(frozen=True)
class GroundTruthAnnotation:
    """Standardized ground-truth annotation contract preserving raw and normalized coordinates."""

    sample_id: str
    annotation_source: str | None
    annotation_coordinate_space: AnnotationCoordinateSpace
    annotation_validity: AnnotationValidity
    raw_corners_original: tuple[Point2D, ...] | None = None
    normalized_quad: DocumentQuad | None = None
    exclusion_reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.sample_id, str) or not self.sample_id.strip():
            raise ValueError("sample_id must be a non-empty string.")
        if not isinstance(self.annotation_coordinate_space, AnnotationCoordinateSpace):
            raise TypeError("annotation_coordinate_space must be AnnotationCoordinateSpace.")
        if not isinstance(self.annotation_validity, AnnotationValidity):
            raise TypeError("annotation_validity must be AnnotationValidity.")
        if self.annotation_validity == AnnotationValidity.VALID and self.normalized_quad is None:
            raise ValueError("Valid ground-truth annotation must provide normalized_quad.")
        if self.normalized_quad is not None and not isinstance(self.normalized_quad, DocumentQuad):
            raise TypeError("normalized_quad must be DocumentQuad or None.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_id": self.sample_id,
            "annotation_source": self.annotation_source,
            "annotation_coordinate_space": self.annotation_coordinate_space.value,
            "annotation_validity": self.annotation_validity.value,
            "raw_corners_original": (
                [[x, y] for x, y in self.raw_corners_original]
                if self.raw_corners_original is not None
                else None
            ),
            "normalized_quad": (
                self.normalized_quad.to_dict() if self.normalized_quad is not None else None
            ),
            "exclusion_reason": self.exclusion_reason,
        }


@dataclass(frozen=True)
class DetectionPrediction:
    """Standardized prediction output contract from a detection pipeline adapter."""

    sample_id: str
    pipeline_id: str
    detected: bool
    predicted_quad: DocumentQuad | None = None
    confidence: float | None = None
    stage_timings_ms: dict[str, float] = field(default_factory=dict)
    raw_payload_meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.sample_id, str) or not self.sample_id.strip():
            raise ValueError("sample_id must be a non-empty string.")
        if not isinstance(self.pipeline_id, str) or not self.pipeline_id.strip():
            raise ValueError("pipeline_id must be a non-empty string.")
        if not isinstance(self.detected, bool):
            raise TypeError("detected must be a bool.")
        if self.detected and self.predicted_quad is None:
            raise ValueError("detected=True requires a non-null predicted_quad.")
        if not self.detected and self.predicted_quad is not None:
            raise ValueError("detected=False must have predicted_quad=None.")
        if self.predicted_quad is not None and not isinstance(self.predicted_quad, DocumentQuad):
            raise TypeError("predicted_quad must be DocumentQuad or None.")
        if self.confidence is not None:
            if not _is_real_finite_number(self.confidence) or not (0.0 <= float(self.confidence) <= 1.0):
                raise ValueError(f"confidence must be finite in [0.0, 1.0] or None, got {self.confidence!r}.")
        for k, v in self.stage_timings_ms.items():
            if not _is_real_finite_number(v) or float(v) < 0.0:
                raise ValueError(f"stage_timings_ms[{k!r}] must be finite >= 0.0, got {v!r}.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_id": self.sample_id,
            "pipeline_id": self.pipeline_id,
            "detected": self.detected,
            "predicted_quad": (
                self.predicted_quad.to_dict() if self.predicted_quad is not None else None
            ),
            "confidence": float(self.confidence) if self.confidence is not None else None,
            "stage_timings_ms": dict(sorted(self.stage_timings_ms.items())),
            "raw_payload_meta": dict(sorted(self.raw_payload_meta.items())),
        }


@dataclass(frozen=True)
class EvaluationResult:
    """Standardized per-sample evaluation result contract (no metric formulas in Stage 1)."""

    sample_id: str
    dataset_id: DatasetId
    evaluation_stratum: str
    outcome: EvaluationOutcome
    denominator_membership: DenominatorMembership
    error: EvaluationError | None = None
    prediction: DetectionPrediction | None = None
    iou_score: float | None = None
    mean_normalized_corner_error: float | None = None
    max_normalized_corner_error: float | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.sample_id, str) or not self.sample_id.strip():
            raise ValueError("sample_id must be a non-empty string.")
        if not isinstance(self.dataset_id, DatasetId):
            raise TypeError("dataset_id must be DatasetId.")
        if not isinstance(self.evaluation_stratum, str) or not self.evaluation_stratum.strip():
            raise ValueError("evaluation_stratum must be a non-empty string.")
        if not isinstance(self.outcome, EvaluationOutcome):
            raise TypeError("outcome must be EvaluationOutcome.")
        expected_membership = classify_denominator_membership(self.outcome)
        if self.denominator_membership != expected_membership:
            raise ValueError(
                f"Outcome {self.outcome.value} requires denominator_membership="
                f"{expected_membership.value}, got {self.denominator_membership.value}."
            )
        if self.error is not None and not isinstance(self.error, EvaluationError):
            raise TypeError("error must be EvaluationError or None.")
        if self.outcome in (EvaluationOutcome.TIMEOUT, EvaluationOutcome.ERROR) and self.error is None:
            raise ValueError(f"Outcome {self.outcome.value} must carry a structured EvaluationError.")
        if self.iou_score is not None:
            if not _is_real_finite_number(self.iou_score) or not (0.0 <= float(self.iou_score) <= 1.0):
                raise ValueError(f"iou_score must be finite in [0.0, 1.0] or None, got {self.iou_score!r}.")
        for name, val in [
            ("mean_normalized_corner_error", self.mean_normalized_corner_error),
            ("max_normalized_corner_error", self.max_normalized_corner_error),
        ]:
            if val is not None and (not _is_real_finite_number(val) or float(val) < 0.0):
                raise ValueError(f"{name} must be finite >= 0.0 or None, got {val!r}.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_id": self.sample_id,
            "dataset_id": self.dataset_id.value,
            "evaluation_stratum": self.evaluation_stratum,
            "outcome": self.outcome.value,
            "denominator_membership": self.denominator_membership.value,
            "error": self.error.to_dict() if self.error is not None else None,
            "prediction": self.prediction.to_dict() if self.prediction is not None else None,
            "iou_score": float(self.iou_score) if self.iou_score is not None else None,
            "mean_normalized_corner_error": (
                float(self.mean_normalized_corner_error)
                if self.mean_normalized_corner_error is not None
                else None
            ),
            "max_normalized_corner_error": (
                float(self.max_normalized_corner_error)
                if self.max_normalized_corner_error is not None
                else None
            ),
            "notes": self.notes,
        }
