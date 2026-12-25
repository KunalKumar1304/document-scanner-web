"""IoU accuracy threshold metrics (Acc@0.75, Acc@0.85, Acc@0.90) & denominator rules."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from evaluation.contracts.errors import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
)
from evaluation.contracts.records import EvaluationResult
from evaluation.taxonomy import DenominatorMembership, EvaluationOutcome

ACCURACY_THRESHOLDS: tuple[float, float, float] = (0.75, 0.85, 0.90)

# Failure outcomes that MUST remain in the valid-GT denominator and score IoU = 0.0.
FAILURE_ZERO_IOU_OUTCOMES: frozenset[EvaluationOutcome] = frozenset(
    {
        EvaluationOutcome.NO_DETECTION,
        EvaluationOutcome.INVALID_GEOMETRY,
        EvaluationOutcome.TIMEOUT,
        EvaluationOutcome.ERROR,
    }
)


@dataclass(frozen=True)
class ThresholdAccuracyResult:
    """Accuracy results at approved IoU thresholds over the valid-GT denominator."""

    valid_gt_denominator: int
    excluded_or_gt_invalid_count: int
    acc_at_0_75: float
    acc_at_0_85: float
    acc_at_0_90: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid_gt_denominator": self.valid_gt_denominator,
            "excluded_or_gt_invalid_count": self.excluded_or_gt_invalid_count,
            "acc_at_0_75": self.acc_at_0_75,
            "acc_at_0_85": self.acc_at_0_85,
            "acc_at_0_90": self.acc_at_0_90,
        }


def resolve_effective_iou(result: EvaluationResult) -> float | None:
    """Resolve effective IoU for an EvaluationResult enforcing denominator rules.

    Returns:
      - `0.0` for `NO_DETECTION`, `INVALID_GEOMETRY`, `TIMEOUT`, `ERROR` (valid-GT failures).
      - `result.iou_score` for `SUCCESS` and `OUT_OF_BOUNDS_PREDICTION`.
      - `None` for GT-invalid or protocol-excluded outcomes (`INVALID_IMAGE`,
        `INVALID_ANNOTATION`, `EXCLUDED_BY_PROTOCOL`).
    """
    if not isinstance(result, EvaluationResult):
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.SCHEMA_VALIDATION,
                    code="INVALID_RESULT_TYPE",
                    message=f"Expected EvaluationResult, got {type(result).__name__}.",
                    recoverability=ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL,
                )
            ]
        )

    if result.denominator_membership == DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL:
        return None

    if result.outcome in FAILURE_ZERO_IOU_OUTCOMES:
        if result.iou_score is not None and abs(float(result.iou_score) - 0.0) > 1e-12:
            raise ContractValidationError(
                [
                    EvaluationError(
                        category=ErrorCategory.DATA_INTEGRITY,
                        code="FAILURE_OUTCOME_NONZERO_IOU",
                        message=(
                            f"Failure outcome {result.outcome.value} must have IoU 0.0 or None, "
                            f"got {result.iou_score!r}."
                        ),
                        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                        context={"sample_id": result.sample_id, "outcome": result.outcome.value},
                    )
                ]
            )
        return 0.0

    # SUCCESS or OUT_OF_BOUNDS_PREDICTION
    if result.iou_score is None or not math.isfinite(float(result.iou_score)):
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.DATA_INTEGRITY,
                    code="MISSING_IOU_FOR_SUCCESS_OUTCOME",
                    message=f"Outcome {result.outcome.value} requires a valid finite iou_score.",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                    context={"sample_id": result.sample_id, "outcome": result.outcome.value},
                )
            ]
        )
    return float(result.iou_score)


def compute_accuracy_thresholds(results: Sequence[EvaluationResult]) -> ThresholdAccuracyResult:
    """Compute Acc@0.75, Acc@0.85, and Acc@0.90 over valid-GT samples.

    Raises ContractValidationError explicitly if the valid-GT denominator is empty (0).
    """
    valid_ious: list[float] = []
    excluded_count = 0

    for res in results:
        eff_iou = resolve_effective_iou(res)
        if eff_iou is None:
            excluded_count += 1
        else:
            valid_ious.append(eff_iou)

    n = len(valid_ious)
    if n == 0:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.DATA_INTEGRITY,
                    code="EMPTY_VALID_GT_DENOMINATOR",
                    message=(
                        "Cannot compute accuracy thresholds: valid-ground-truth denominator is 0 "
                        f"({excluded_count} excluded/invalid-GT records)."
                    ),
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                    context={"excluded_or_gt_invalid_count": excluded_count},
                )
            ]
        )

    acc_75 = sum(1 for v in valid_ious if v >= 0.75) / n
    acc_85 = sum(1 for v in valid_ious if v >= 0.85) / n
    acc_90 = sum(1 for v in valid_ious if v >= 0.90) / n

    return ThresholdAccuracyResult(
        valid_gt_denominator=n,
        excluded_or_gt_invalid_count=excluded_count,
        acc_at_0_75=acc_75,
        acc_at_0_85=acc_85,
        acc_at_0_90=acc_90,
    )
