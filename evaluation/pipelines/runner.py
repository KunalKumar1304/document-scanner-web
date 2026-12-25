"""Deterministic evaluation pipeline orchestrator integrating Stages 1–4.

Reuses:
  - Stage 1 contracts & taxonomy (`EvaluationResult`, `EvaluationOutcome`, `EvaluationError`)
  - Stage 2 geometry (`validate_quadrilateral`, `has_out_of_bounds_corner`)
  - Stage 3 metrics (`compute_quadrilateral_iou`, `compute_corner_error`, `aggregate_by_dataset`)
  - Stage 4 adapters (`AdapterRecord`)

Zero duplicated geometry/metric math. No model inference, CLI, or profiling.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Sequence

from evaluation.adapters import AdapterRecord
from evaluation.contracts import (
    ContractValidationError,
    DetectionPrediction,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationConfig,
    EvaluationError,
    EvaluationResult,
)
from evaluation.geometry import has_out_of_bounds_corner, validate_quadrilateral
from evaluation.metrics import (
    DatasetAggregatedMetrics,
    aggregate_by_dataset,
    compute_corner_error,
    compute_quadrilateral_iou,
)
from evaluation.taxonomy import (
    AnnotationValidity,
    DenominatorMembership,
    EvaluationOutcome,
    ImageValidity,
    classify_denominator_membership,
)

from .provider import PredictionProvider, ProviderResponse


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class PipelineRunOutput:
    """Immutable output bundle of one deterministic evaluation pipeline run."""

    pipeline_id: str
    pipeline_version: str
    evaluation_config: EvaluationConfig
    manifest_sha256: str | None
    start_timestamp_utc: str
    end_timestamp_utc: str
    total_samples_seen: int
    valid_gt_count: int
    excluded_or_gt_invalid_count: int
    results: tuple[EvaluationResult, ...]
    aggregated_by_dataset: dict[str, DatasetAggregatedMetrics] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pipeline_id": self.pipeline_id,
            "pipeline_version": self.pipeline_version,
            "evaluation_config": self.evaluation_config.to_dict(),
            "manifest_sha256": self.manifest_sha256,
            "start_timestamp_utc": self.start_timestamp_utc,
            "end_timestamp_utc": self.end_timestamp_utc,
            "total_samples_seen": self.total_samples_seen,
            "valid_gt_count": self.valid_gt_count,
            "excluded_or_gt_invalid_count": self.excluded_or_gt_invalid_count,
            "results": [r.to_dict() for r in self.results],
            "aggregated_by_dataset": {
                k: v.to_dict() for k, v in sorted(self.aggregated_by_dataset.items())
            },
        }


def _classify_excluded_outcome(rec: AdapterRecord) -> EvaluationOutcome:
    reason = rec.exclusion_reason or ""
    if rec.sample.image_validity != ImageValidity.VALID and reason in ("invalid_image", "missing_image"):
        return EvaluationOutcome.INVALID_IMAGE
    if rec.ground_truth.annotation_validity != AnnotationValidity.VALID and reason in (
        "invalid_annotation",
        "missing_annotation",
        "malformed_annotation",
        "annotation_invalid_geometry",
        "annotation_invalid_json_or_schema",
    ):
        return EvaluationOutcome.INVALID_ANNOTATION
    return EvaluationOutcome.EXCLUDED_BY_PROTOCOL


def _evaluate_single_record(
    rec: AdapterRecord,
    provider: PredictionProvider,
) -> EvaluationResult:
    sample = rec.sample
    gt = rec.ground_truth

    # 1. Separate protocol exclusions and GT-side failures from valid-GT denominator.
    if not rec.included_in_evaluation:
        outcome = _classify_excluded_outcome(rec)
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=outcome,
            denominator_membership=classify_denominator_membership(outcome),
            error=rec.errors[0] if rec.errors else None,
            notes=rec.exclusion_reason,
        )

    if sample.image_validity != ImageValidity.VALID:
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=EvaluationOutcome.INVALID_IMAGE,
            denominator_membership=DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL,
            error=rec.errors[0] if rec.errors else None,
            notes=sample.image_validity.value,
        )

    if gt.annotation_validity != AnnotationValidity.VALID or gt.normalized_quad is None:
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=EvaluationOutcome.INVALID_ANNOTATION,
            denominator_membership=DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL,
            error=rec.errors[0] if rec.errors else None,
            notes=gt.annotation_validity.value,
        )

    # 2. Validate GT geometry explicitly via Stage 2 (never trust pre-attached flags blindly).
    gt_geo = validate_quadrilateral(gt.normalized_quad)
    if not gt_geo.is_valid or gt_geo.corners is None:
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=EvaluationOutcome.INVALID_ANNOTATION,
            denominator_membership=DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL,
            error=gt_geo.error,
            notes="ground_truth_failed_geometry_validation",
        )

    # 3. Invoke external PredictionProvider safely (failures remain in valid-GT denominator).
    try:
        raw_resp = provider.predict(sample)
    except Exception as exc:
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=EvaluationOutcome.ERROR,
            denominator_membership=DenominatorMembership.INCLUDED,
            error=EvaluationError(
                category=ErrorCategory.PIPELINE_EXECUTION,
                code="PROVIDER_EXCEPTION",
                message=f"Prediction provider raised {type(exc).__name__}: {exc}",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"sample_id": sample.sample_id, "pipeline_id": provider.pipeline_id},
            ),
            iou_score=0.0,
        )

    if isinstance(raw_resp, ProviderResponse):
        if raw_resp.explicit_outcome is not None:
            return EvaluationResult(
                sample_id=sample.sample_id,
                dataset_id=sample.dataset_id,
                evaluation_stratum=sample.evaluation_stratum,
                outcome=raw_resp.explicit_outcome,
                denominator_membership=DenominatorMembership.INCLUDED,
                error=raw_resp.error,
                prediction=raw_resp.prediction,
                iou_score=0.0,
            )
        pred = raw_resp.prediction
    elif isinstance(raw_resp, DetectionPrediction):
        pred = raw_resp
    else:
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=EvaluationOutcome.ERROR,
            denominator_membership=DenominatorMembership.INCLUDED,
            error=EvaluationError(
                category=ErrorCategory.SCHEMA_VALIDATION,
                code="INVALID_PROVIDER_RESPONSE_TYPE",
                message=(
                    f"Provider returned unsupported type {type(raw_resp).__name__}; "
                    "expected DetectionPrediction or ProviderResponse."
                ),
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"sample_id": sample.sample_id},
            ),
            iou_score=0.0,
        )

    if pred is None or not pred.detected or pred.predicted_quad is None:
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=EvaluationOutcome.NO_DETECTION,
            denominator_membership=DenominatorMembership.INCLUDED,
            prediction=pred,
            iou_score=0.0,
        )

    # 4. Validate predicted quadrilateral geometry via Stage 2.
    pred_geo = validate_quadrilateral(pred.predicted_quad)
    if not pred_geo.is_valid or pred_geo.corners is None:
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=EvaluationOutcome.INVALID_GEOMETRY,
            denominator_membership=DenominatorMembership.INCLUDED,
            error=pred_geo.error,
            prediction=pred,
            iou_score=0.0,
        )

    # 5. Compute IoU and cyclic normalized corner error via Stage 3.
    try:
        iou = compute_quadrilateral_iou(gt_geo.corners, pred_geo.corners)
        ce = compute_corner_error(
            gt_geo.corners,
            pred_geo.corners,
            float(sample.image_width),
            float(sample.image_height),
        )
    except ContractValidationError as exc:
        return EvaluationResult(
            sample_id=sample.sample_id,
            dataset_id=sample.dataset_id,
            evaluation_stratum=sample.evaluation_stratum,
            outcome=EvaluationOutcome.ERROR,
            denominator_membership=DenominatorMembership.INCLUDED,
            error=exc.errors[0],
            prediction=pred,
            iou_score=0.0,
        )

    is_pred_oob = has_out_of_bounds_corner(
        pred_geo.corners,
        float(sample.image_width),
        float(sample.image_height),
    )
    outcome = (
        EvaluationOutcome.OUT_OF_BOUNDS_PREDICTION if is_pred_oob else EvaluationOutcome.SUCCESS
    )
    return EvaluationResult(
        sample_id=sample.sample_id,
        dataset_id=sample.dataset_id,
        evaluation_stratum=sample.evaluation_stratum,
        outcome=outcome,
        denominator_membership=DenominatorMembership.INCLUDED,
        prediction=pred,
        iou_score=iou,
        mean_normalized_corner_error=ce.mean_normalized_error,
        max_normalized_corner_error=ce.max_normalized_error,
    )


def run_evaluation_pipeline(
    records: Sequence[AdapterRecord],
    provider: PredictionProvider,
    evaluation_config: EvaluationConfig,
    *,
    manifest_sha256: str | None = None,
) -> PipelineRunOutput:
    """Execute deterministic evaluation pipeline over AdapterRecord items.

    - Rejects empty input explicitly with ContractValidationError('EMPTY_PIPELINE_INPUT').
    - Processes records in deterministic sorted order.
    - Preserves valid-GT denominator rules and per-dataset/per-stratum separation.
    """
    if not records:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.DATA_INTEGRITY,
                    code="EMPTY_PIPELINE_INPUT",
                    message="Cannot execute evaluation pipeline on an empty record sequence.",
                    recoverability=ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL,
                )
            ]
        )

    start_ts = _utc_now_iso()
    ordered_records = sorted(
        records,
        key=lambda r: (r.sample.dataset_id.value, r.sample.sample_id, r.sample.image_path),
    )

    results = tuple(_evaluate_single_record(rec, provider) for rec in ordered_records)
    valid_gt_count = sum(
        1 for r in results if r.denominator_membership == DenominatorMembership.INCLUDED
    )
    excluded_count = len(results) - valid_gt_count

    aggregated: dict[str, DatasetAggregatedMetrics] = {}
    if valid_gt_count > 0:
        # Aggregate per dataset independently (only datasets with >=1 valid-GT sample).
        by_ds: dict[str, list[EvaluationResult]] = {}
        for r in results:
            by_ds.setdefault(r.dataset_id.value, []).append(r)
        for ds_key in sorted(by_ds.keys()):
            ds_items = by_ds[ds_key]
            if any(x.denominator_membership == DenominatorMembership.INCLUDED for x in ds_items):
                aggregated.update(aggregate_by_dataset(ds_items))

    end_ts = _utc_now_iso()
    return PipelineRunOutput(
        pipeline_id=provider.pipeline_id,
        pipeline_version=provider.pipeline_version,
        evaluation_config=evaluation_config,
        manifest_sha256=manifest_sha256,
        start_timestamp_utc=start_ts,
        end_timestamp_utc=end_ts,
        total_samples_seen=len(results),
        valid_gt_count=valid_gt_count,
        excluded_or_gt_invalid_count=excluded_count,
        results=results,
        aggregated_by_dataset=aggregated,
    )
