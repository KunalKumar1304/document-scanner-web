"""Structured validation schemas for evaluation input, GT, output, outcome, and metadata."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from evaluation.taxonomy import (
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    EvaluationOutcome,
    ImageValidity,
    Midv500Stratum,
    SampleCategory,
    classify_denominator_membership,
    normalize_outcome_label,
)

from .errors import ErrorCategory, ErrorRecoverability, EvaluationError


@dataclass(frozen=True)
class ValidationReport:
    """Deterministic validation result returning structured errors instead of raw exceptions."""

    valid: bool
    errors: tuple[EvaluationError, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": [err.to_dict() for err in self.errors],
        }


def _err(
    code: str,
    message: str,
    *,
    category: ErrorCategory = ErrorCategory.SCHEMA_VALIDATION,
    recoverability: ErrorRecoverability = ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
    context: dict[str, Any] | None = None,
) -> EvaluationError:
    return EvaluationError(
        category=category,
        code=code,
        message=message,
        recoverability=recoverability,
        context=context or {},
    )


def _check_required_keys(payload: Any, required: tuple[str, ...], schema_name: str) -> list[EvaluationError]:
    if not isinstance(payload, dict):
        return [_err("SCHEMA_NOT_OBJECT", f"{schema_name} payload must be a JSON object/dict.")]
    missing = [k for k in required if k not in payload]
    if missing:
        return [
            _err(
                "SCHEMA_MISSING_FIELDS",
                f"{schema_name} missing required fields: {missing}.",
                context={"missing_fields": missing, "schema": schema_name},
            )
        ]
    return []


def _validate_quad_points(quad: Any, field_name: str) -> list[EvaluationError]:
    if not isinstance(quad, (list, tuple)) or len(quad) != 4:
        return [
            _err(
                "QUAD_INVALID_POINT_COUNT",
                f"{field_name} must contain exactly 4 corner points.",
                category=ErrorCategory.GEOMETRY,
                context={"field": field_name},
            )
        ]
    errors: list[EvaluationError] = []
    for idx, pt in enumerate(quad):
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            errors.append(
                _err(
                    "QUAD_INVALID_POINT_SHAPE",
                    f"{field_name}[{idx}] must be a 2-element coordinate sequence.",
                    category=ErrorCategory.GEOMETRY,
                    context={"field": field_name, "index": idx},
                )
            )
            continue
        x, y = pt[0], pt[1]
        if (
            not isinstance(x, (int, float))
            or isinstance(x, bool)
            or not isinstance(y, (int, float))
            or isinstance(y, bool)
        ):
            errors.append(
                _err(
                    "QUAD_NON_NUMERIC_COORDINATE",
                    f"{field_name}[{idx}] contains non-numeric coordinates.",
                    category=ErrorCategory.GEOMETRY,
                    context={"field": field_name, "index": idx},
                )
            )
            continue
        if not (math.isfinite(float(x)) and math.isfinite(float(y))):
            errors.append(
                _err(
                    "QUAD_NON_FINITE_COORDINATE",
                    f"{field_name}[{idx}] contains non-finite coordinates.",
                    category=ErrorCategory.GEOMETRY,
                    context={"field": field_name, "index": idx},
                )
            )
    return errors


def validate_evaluation_input_schema(payload: Any) -> ValidationReport:
    required = (
        "dataset_id",
        "sample_id",
        "image_path",
        "image_width",
        "image_height",
        "image_channels",
        "image_mode",
        "sample_category",
        "image_validity",
        "evaluation_stratum",
    )
    errors = _check_required_keys(payload, required, "evaluation_input")
    if errors:
        return ValidationReport(valid=False, errors=tuple(errors))

    try:
        ds_id = DatasetId(payload["dataset_id"])
    except Exception:
        errors.append(
            _err("INVALID_DATASET_ID", f"Unknown dataset_id: {payload['dataset_id']!r}.")
        )
        ds_id = None

    try:
        SampleCategory(payload["sample_category"])
    except Exception:
        errors.append(
            _err("INVALID_SAMPLE_CATEGORY", f"Unknown sample_category: {payload['sample_category']!r}.")
        )

    try:
        ImageValidity(payload["image_validity"])
    except Exception:
        errors.append(
            _err("INVALID_IMAGE_VALIDITY", f"Unknown image_validity: {payload['image_validity']!r}.")
        )

    for dim in ("image_width", "image_height", "image_channels"):
        val = payload[dim]
        if not isinstance(val, int) or isinstance(val, bool) or val <= 0:
            errors.append(_err("INVALID_IMAGE_DIMENSION", f"{dim} must be a positive int, got {val!r}."))

    # Enforce approved D5 correction: MIDV-500 frame strata are strictly in_bounds / out_of_bounds.
    if ds_id == DatasetId.MIDV500 and payload.get("sample_category") == SampleCategory.FRAME_IMAGE.value:
        allowed = {s.value for s in Midv500Stratum}
        if payload["evaluation_stratum"] not in allowed:
            errors.append(
                _err(
                    "INVALID_MIDV500_STRATUM",
                    f"MIDV-500 frame evaluation_stratum must be one of {sorted(allowed)}, "
                    f"got {payload['evaluation_stratum']!r}. 'complete' is a population scope, not a stratum.",
                )
            )

    return ValidationReport(valid=len(errors) == 0, errors=tuple(errors))


def validate_ground_truth_schema(payload: Any) -> ValidationReport:
    required = (
        "sample_id",
        "annotation_coordinate_space",
        "annotation_validity",
    )
    errors = _check_required_keys(payload, required, "ground_truth_input")
    if errors:
        return ValidationReport(valid=False, errors=tuple(errors))

    try:
        AnnotationCoordinateSpace(payload["annotation_coordinate_space"])
    except Exception:
        errors.append(
            _err(
                "INVALID_COORDINATE_SPACE",
                f"Unknown annotation_coordinate_space: {payload['annotation_coordinate_space']!r}.",
            )
        )

    try:
        ann_val = AnnotationValidity(payload["annotation_validity"])
    except Exception:
        errors.append(
            _err(
                "INVALID_ANNOTATION_VALIDITY",
                f"Unknown annotation_validity: {payload['annotation_validity']!r}.",
            )
        )
        ann_val = None

    if ann_val == AnnotationValidity.VALID:
        quad = payload.get("quad")
        if quad is None:
            errors.append(_err("MISSING_GT_QUAD", "Valid ground-truth input requires 'quad'."))
        else:
            errors.extend(_validate_quad_points(quad, "quad"))

    return ValidationReport(valid=len(errors) == 0, errors=tuple(errors))


def validate_detection_output_schema(payload: Any) -> ValidationReport:
    required = ("sample_id", "pipeline_id", "detected")
    errors = _check_required_keys(payload, required, "detection_output")
    if errors:
        return ValidationReport(valid=False, errors=tuple(errors))

    detected = payload["detected"]
    if not isinstance(detected, bool):
        errors.append(_err("INVALID_DETECTED_FLAG", "'detected' must be a boolean."))
    elif detected:
        if "predicted_quad" not in payload or payload["predicted_quad"] is None:
            errors.append(_err("MISSING_PREDICTED_QUAD", "detected=True requires 'predicted_quad'."))
        else:
            errors.extend(_validate_quad_points(payload["predicted_quad"], "predicted_quad"))
    else:
        if payload.get("predicted_quad") is not None:
            errors.append(_err("UNEXPECTED_PREDICTED_QUAD", "detected=False must not include 'predicted_quad'."))

    conf = payload.get("confidence")
    if conf is not None:
        if (
            not isinstance(conf, (int, float))
            or isinstance(conf, bool)
            or not math.isfinite(float(conf))
            or not (0.0 <= float(conf) <= 1.0)
        ):
            errors.append(_err("INVALID_CONFIDENCE", "confidence must be finite in [0.0, 1.0]."))

    return ValidationReport(valid=len(errors) == 0, errors=tuple(errors))


def validate_evaluation_outcome_schema(payload: Any) -> ValidationReport:
    required = ("sample_id", "outcome", "denominator_membership")
    errors = _check_required_keys(payload, required, "evaluation_outcome")
    if errors:
        return ValidationReport(valid=False, errors=tuple(errors))

    try:
        outcome = normalize_outcome_label(payload["outcome"])
    except Exception:
        errors.append(_err("INVALID_OUTCOME", f"Unknown outcome: {payload['outcome']!r}."))
        return ValidationReport(valid=False, errors=tuple(errors))

    expected = classify_denominator_membership(outcome).value
    if payload["denominator_membership"] != expected:
        errors.append(
            _err(
                "DENOMINATOR_MEMBERSHIP_MISMATCH",
                f"Outcome {outcome.value} requires denominator_membership={expected!r}, "
                f"got {payload['denominator_membership']!r}.",
            )
        )

    if outcome in (EvaluationOutcome.TIMEOUT, EvaluationOutcome.ERROR) and not payload.get("error"):
        errors.append(
            _err("MISSING_STRUCTURED_ERROR", f"Outcome {outcome.value} requires a structured 'error' object.")
        )

    return ValidationReport(valid=len(errors) == 0, errors=tuple(errors))


def validate_result_metadata_schema(payload: Any) -> ValidationReport:
    required = (
        "experiment_id",
        "dataset_id",
        "pipeline_id",
        "pipeline_version",
        "start_timestamp_utc",
        "end_timestamp_utc",
        "duration_seconds",
        "runtime_environment",
        "evaluation_config",
        "reproducibility",
    )
    errors = _check_required_keys(
        payload,
        required,
        "result_metadata",
    )
    if errors:
        return ValidationReport(valid=False, errors=tuple(errors))

    try:
        DatasetId(payload["dataset_id"])
    except Exception:
        errors.append(_err("INVALID_DATASET_ID", f"Unknown dataset_id: {payload['dataset_id']!r}."))

    dur = payload["duration_seconds"]
    if not isinstance(dur, (int, float)) or isinstance(dur, bool) or not math.isfinite(float(dur)) or dur < 0:
        errors.append(_err("INVALID_DURATION", "duration_seconds must be a finite number >= 0."))

    for nested in ("runtime_environment", "evaluation_config", "reproducibility"):
        if not isinstance(payload[nested], dict):
            errors.append(_err("INVALID_NESTED_METADATA", f"{nested} must be a dict."))

    return ValidationReport(valid=len(errors) == 0, errors=tuple(errors))
