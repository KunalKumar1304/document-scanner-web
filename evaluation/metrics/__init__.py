"""Stage 3 evaluation metrics layer: IoU, cyclic NCE, Acc@t, and disaggregated aggregation."""

from .aggregation import (
    CornerErrorSummary,
    DatasetAggregatedMetrics,
    DistributionSummary,
    MetricBucketSummary,
    aggregate_bucket,
    aggregate_by_dataset,
    summarize_distribution,
)
from .corner_error import CornerErrorResult, compute_corner_error
from .iou import compute_quadrilateral_iou
from .thresholds import (
    ACCURACY_THRESHOLDS,
    FAILURE_ZERO_IOU_OUTCOMES,
    ThresholdAccuracyResult,
    compute_accuracy_thresholds,
    resolve_effective_iou,
)

__all__ = [
    "compute_quadrilateral_iou",
    "CornerErrorResult",
    "compute_corner_error",
    "ACCURACY_THRESHOLDS",
    "FAILURE_ZERO_IOU_OUTCOMES",
    "ThresholdAccuracyResult",
    "resolve_effective_iou",
    "compute_accuracy_thresholds",
    "DistributionSummary",
    "CornerErrorSummary",
    "MetricBucketSummary",
    "DatasetAggregatedMetrics",
    "summarize_distribution",
    "aggregate_bucket",
    "aggregate_by_dataset",
]
