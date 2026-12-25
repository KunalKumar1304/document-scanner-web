"""Deterministic per-dataset and per-stratum metric aggregation (no cross-dataset pooling)."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Sequence

from evaluation.contracts.errors import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
)
from evaluation.contracts.records import EvaluationResult
from evaluation.taxonomy import DatasetId, EvaluationOutcome, Midv500Stratum

from .thresholds import (
    FAILURE_ZERO_IOU_OUTCOMES,
    ThresholdAccuracyResult,
    compute_accuracy_thresholds,
    resolve_effective_iou,
)

SUCCESSFUL_DETECTION_OUTCOMES: frozenset[EvaluationOutcome] = frozenset(
    {
        EvaluationOutcome.SUCCESS,
        EvaluationOutcome.OUT_OF_BOUNDS_PREDICTION,
    }
)


@dataclass(frozen=True)
class DistributionSummary:
    """Deterministic descriptive summary for a numeric metric series."""

    count: int
    mean: float
    median: float
    min: float
    max: float
    p05: float
    p25: float
    p75: float
    p95: float
    iqr: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "count": self.count,
            "mean": self.mean,
            "median": self.median,
            "min": self.min,
            "max": self.max,
            "p05": self.p05,
            "p25": self.p25,
            "p75": self.p75,
            "p95": self.p95,
            "iqr": self.iqr,
        }


@dataclass(frozen=True)
class CornerErrorSummary:
    """Conditional corner-error aggregation paired with explicit coverage count."""

    matched_count: int
    valid_gt_denominator: int
    coverage_rate: float
    mean_nce: DistributionSummary | None
    max_nce: DistributionSummary | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "matched_count": self.matched_count,
            "valid_gt_denominator": self.valid_gt_denominator,
            "coverage_rate": self.coverage_rate,
            "mean_nce": self.mean_nce.to_dict() if self.mean_nce is not None else None,
            "max_nce": self.max_nce.to_dict() if self.max_nce is not None else None,
        }


@dataclass(frozen=True)
class MetricBucketSummary:
    """Aggregated evaluation metrics for one dataset population or one stratum."""

    total_records: int
    valid_gt_denominator: int
    excluded_or_gt_invalid_count: int
    successful_evaluation_count: int
    failure_count: int
    outcome_counts: dict[str, int]
    iou_stats: DistributionSummary
    corner_error_stats: CornerErrorSummary
    accuracy_thresholds: ThresholdAccuracyResult

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_records": self.total_records,
            "valid_gt_denominator": self.valid_gt_denominator,
            "excluded_or_gt_invalid_count": self.excluded_or_gt_invalid_count,
            "successful_evaluation_count": self.successful_evaluation_count,
            "failure_count": self.failure_count,
            "outcome_counts": dict(sorted(self.outcome_counts.items())),
            "iou_stats": self.iou_stats.to_dict(),
            "corner_error_stats": self.corner_error_stats.to_dict(),
            "accuracy_thresholds": self.accuracy_thresholds.to_dict(),
        }


@dataclass(frozen=True)
class DatasetAggregatedMetrics:
    """Complete metrics for one dataset with separate overall population and per-stratum views.

    Notice: `population_summary` represents the overall dataset evaluation population
    (e.g. MIDV-500 `complete` = 15,000), while `strata` contains only mutually exclusive
    strata (e.g. `in_bounds`, `out_of_bounds`).
    """

    dataset_id: DatasetId
    population_summary: MetricBucketSummary
    strata: dict[str, MetricBucketSummary]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id.value,
            "population_summary": self.population_summary.to_dict(),
            "strata": {k: self.strata[k].to_dict() for k in sorted(self.strata.keys())},
        }


def _percentile(sorted_vals: list[float], p: float) -> float:
    n = len(sorted_vals)
    idx = (n - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def summarize_distribution(values: Sequence[float]) -> DistributionSummary:
    if not values:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.DATA_INTEGRITY,
                    code="EMPTY_DISTRIBUTION",
                    message="Cannot summarize an empty numeric series.",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                )
            ]
        )
    s = sorted(float(v) for v in values)
    p25 = _percentile(s, 0.25)
    p75 = _percentile(s, 0.75)
    return DistributionSummary(
        count=len(s),
        mean=statistics.fmean(s),
        median=_percentile(s, 0.50),
        min=s[0],
        max=s[-1],
        p05=_percentile(s, 0.05),
        p25=p25,
        p75=p75,
        p95=_percentile(s, 0.95),
        iqr=p75 - p25,
    )


def _validate_midv500_strata(results: Sequence[EvaluationResult]) -> None:
    allowed = {s.value for s in Midv500Stratum}
    for res in results:
        if res.dataset_id == DatasetId.MIDV500 and res.evaluation_stratum not in allowed:
            # Allow excluded templates if explicitly marked EXCLUDED_BY_PROTOCOL with template_excluded,
            # otherwise reject 'complete' or unknown strata.
            if (
                res.outcome == EvaluationOutcome.EXCLUDED_BY_PROTOCOL
                and res.evaluation_stratum == "template_excluded"
            ):
                continue
            raise ContractValidationError(
                [
                    EvaluationError(
                        category=ErrorCategory.DATA_INTEGRITY,
                        code="INVALID_MIDV500_STRATUM_FOR_AGGREGATION",
                        message=(
                            f"MIDV-500 stratum must be one of {sorted(allowed)}, got "
                            f"{res.evaluation_stratum!r}. 'complete' is a population scope, not a stratum."
                        ),
                        recoverability=ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL,
                        context={"sample_id": res.sample_id, "stratum": res.evaluation_stratum},
                    )
                ]
            )


def aggregate_bucket(results: Sequence[EvaluationResult]) -> MetricBucketSummary:
    """Aggregate one coherent bucket of EvaluationResult records deterministically."""
    if not results:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.DATA_INTEGRITY,
                    code="EMPTY_RESULT_BUCKET",
                    message="Cannot aggregate an empty list of EvaluationResult records.",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                )
            ]
        )

    _validate_midv500_strata(results)

    thresholds = compute_accuracy_thresholds(results)
    outcome_counts: dict[str, int] = defaultdict(int)
    valid_ious: list[float] = []
    mean_nces: list[float] = []
    max_nces: list[float] = []
    success_count = 0
    failure_count = 0

    for res in results:
        outcome_counts[res.outcome.value] += 1
        eff_iou = resolve_effective_iou(res)
        if eff_iou is None:
            continue
        valid_ious.append(eff_iou)
        if res.outcome in FAILURE_ZERO_IOU_OUTCOMES:
            failure_count += 1
        elif res.outcome in SUCCESSFUL_DETECTION_OUTCOMES:
            success_count += 1
            if res.mean_normalized_corner_error is not None:
                mean_nces.append(float(res.mean_normalized_corner_error))
            if res.max_normalized_corner_error is not None:
                max_nces.append(float(res.max_normalized_corner_error))

    n_valid = thresholds.valid_gt_denominator
    iou_stats = summarize_distribution(valid_ious)

    matched_nce_count = len(mean_nces)
    ce_summary = CornerErrorSummary(
        matched_count=matched_nce_count,
        valid_gt_denominator=n_valid,
        coverage_rate=matched_nce_count / n_valid,
        mean_nce=summarize_distribution(mean_nces) if mean_nces else None,
        max_nce=summarize_distribution(max_nces) if max_nces else None,
    )

    return MetricBucketSummary(
        total_records=len(results),
        valid_gt_denominator=n_valid,
        excluded_or_gt_invalid_count=thresholds.excluded_or_gt_invalid_count,
        successful_evaluation_count=success_count,
        failure_count=failure_count,
        outcome_counts=dict(sorted(outcome_counts.items())),
        iou_stats=iou_stats,
        corner_error_stats=ce_summary,
        accuracy_thresholds=thresholds,
    )


def aggregate_by_dataset(
    results: Sequence[EvaluationResult],
) -> dict[str, DatasetAggregatedMetrics]:
    """Aggregate evaluation results strictly separated per dataset and per stratum.

    Never computes cross-dataset pooled averages (e.g., never pools MIDV-500 and Mendeley).
    """
    if not results:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.DATA_INTEGRITY,
                    code="EMPTY_RESULTS_FOR_AGGREGATION",
                    message="Cannot aggregate an empty evaluation result sequence.",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                )
            ]
        )

    _validate_midv500_strata(results)

    by_dataset: dict[DatasetId, list[EvaluationResult]] = defaultdict(list)
    for res in results:
        by_dataset[res.dataset_id].append(res)

    output: dict[str, DatasetAggregatedMetrics] = {}
    for ds_id in sorted(by_dataset.keys(), key=lambda d: d.value):
        ds_records = by_dataset[ds_id]
        pop_summary = aggregate_bucket(ds_records)

        by_stratum: dict[str, list[EvaluationResult]] = defaultdict(list)
        for r in ds_records:
            by_stratum[r.evaluation_stratum].append(r)

        strata_summaries: dict[str, MetricBucketSummary] = {}
        for stratum in sorted(by_stratum.keys()):
            bucket = by_stratum[stratum]
            # If a stratum contains ONLY excluded/invalid-GT records (e.g. template_excluded),
            # skip threshold aggregation rather than failing the whole dataset, since it has
            # zero valid-GT records by design.
            has_valid_gt = any(resolve_effective_iou(x) is not None for x in bucket)
            if has_valid_gt:
                strata_summaries[stratum] = aggregate_bucket(bucket)

        output[ds_id.value] = DatasetAggregatedMetrics(
            dataset_id=ds_id,
            population_summary=pop_summary,
            strata=strata_summaries,
        )

    return output
