"""Stage 3 deterministic synthetic tests for evaluation/metrics (20 required categories).

Uses analytical expected values only. Zero external datasets are accessed.
"""

from __future__ import annotations

import math
import unittest

from evaluation.contracts import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
    EvaluationResult,
)
from evaluation.metrics import (
    aggregate_bucket,
    aggregate_by_dataset,
    compute_accuracy_thresholds,
    compute_corner_error,
    compute_quadrilateral_iou,
)
from evaluation.taxonomy import (
    DatasetId,
    DenominatorMembership,
    EvaluationOutcome,
    Midv500Stratum,
)


def _err(code: str = "ERR_CODE") -> EvaluationError:
    return EvaluationError(
        category=ErrorCategory.PIPELINE_EXECUTION,
        code=code,
        message="synthetic failure",
        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
    )


def _res(
    sample_id: str,
    dataset_id: DatasetId,
    stratum: str,
    outcome: EvaluationOutcome,
    iou: float | None = None,
    mean_nce: float | None = None,
    max_nce: float | None = None,
    error: EvaluationError | None = None,
) -> EvaluationResult:
    membership = (
        DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL
        if outcome
        in (
            EvaluationOutcome.INVALID_IMAGE,
            EvaluationOutcome.INVALID_ANNOTATION,
            EvaluationOutcome.EXCLUDED_BY_PROTOCOL,
        )
        else DenominatorMembership.INCLUDED
    )
    return EvaluationResult(
        sample_id=sample_id,
        dataset_id=dataset_id,
        evaluation_stratum=stratum,
        outcome=outcome,
        denominator_membership=membership,
        error=error,
        iou_score=iou,
        mean_normalized_corner_error=mean_nce,
        max_normalized_corner_error=max_nce,
    )


class TestStage3Metrics(unittest.TestCase):
    # 1. Identical quadrilateral IoU
    def test_01_identical_quad_iou(self) -> None:
        q = [(10.0, 20.0), (110.0, 20.0), (110.0, 120.0), (10.0, 120.0)]
        self.assertAlmostEqual(compute_quadrilateral_iou(q, q), 1.0, places=6)

    # 2. Disjoint quadrilateral IoU
    def test_02_disjoint_quad_iou(self) -> None:
        a = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        b = [(100.0, 100.0), (110.0, 100.0), (110.0, 110.0), (100.0, 110.0)]
        self.assertAlmostEqual(compute_quadrilateral_iou(a, b), 0.0, places=6)

    # 3. Partial-overlap IoU (exact 1/3)
    def test_03_partial_overlap_iou(self) -> None:
        a = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        b = [(5.0, 0.0), (15.0, 0.0), (15.0, 10.0), (5.0, 10.0)]
        self.assertAlmostEqual(compute_quadrilateral_iou(a, b), 1.0 / 3.0, places=6)

    # 4. Valid out-of-bounds prediction
    def test_04_valid_out_of_bounds_prediction_iou(self) -> None:
        gt = [(-50.0, 0.0), (50.0, 0.0), (50.0, 100.0), (-50.0, 100.0)]
        pred = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
        self.assertAlmostEqual(compute_quadrilateral_iou(gt, pred), 1.0 / 3.0, places=6)

    # 5. Invalid quadrilateral handling
    def test_05_invalid_quad_raises_structured_error(self) -> None:
        valid = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        bowtie = [(0.0, 0.0), (10.0, 10.0), (10.0, 0.0), (0.0, 10.0)]
        with self.assertRaises(ContractValidationError):
            compute_quadrilateral_iou(valid, bowtie)
        with self.assertRaises(ContractValidationError):
            compute_corner_error(valid, bowtie, 100.0, 100.0)

    # 6. Cyclic corner correspondence (cyclic shift & reversed winding)
    def test_06_cyclic_corner_correspondence(self) -> None:
        gt = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
        # Shifted by 2 and reversed (CCW starting at bottom-right)
        pred_rev_shifted = [(100.0, 100.0), (100.0, 0.0), (0.0, 0.0), (0.0, 100.0)]
        ce = compute_corner_error(gt, pred_rev_shifted, 300.0, 400.0)
        self.assertAlmostEqual(ce.mean_pixel_error, 0.0, places=9)
        self.assertAlmostEqual(ce.max_pixel_error, 0.0, places=9)
        self.assertTrue(ce.is_reversed_winding)

    # 7. Corner-error calculation (analytical pixel distances)
    def test_07_corner_error_calculation(self) -> None:
        gt = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
        # Corner 0 shifted by (3, 4) -> dist=5; corners 1,2,3 exact -> dist=0
        # Shifted starting vertex in pred so cyclic correspondence must align it!
        pred = [(100.0, 0.0), (100.0, 100.0), (0.0, 100.0), (3.0, 4.0)]
        ce = compute_corner_error(gt, pred, 300.0, 400.0)
        self.assertAlmostEqual(ce.mean_pixel_error, 5.0 / 4.0, places=9)
        self.assertAlmostEqual(ce.max_pixel_error, 5.0, places=9)
        self.assertEqual(ce.correspondence_indices, (3, 0, 1, 2))

    # 8. Corner-error normalization by image diagonal sqrt(W^2 + H^2)
    def test_08_corner_error_normalization(self) -> None:
        gt = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
        pred = [(3.0, 4.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
        # W=300, H=400 => diagonal D = 500
        ce = compute_corner_error(gt, pred, 300.0, 400.0)
        self.assertAlmostEqual(ce.image_diagonal, 500.0, places=9)
        self.assertAlmostEqual(ce.mean_normalized_error, (5.0 / 4.0) / 500.0, places=9)
        self.assertAlmostEqual(ce.max_normalized_error, 5.0 / 500.0, places=9)

    # 9. Acc@0.75
    def test_09_acc_at_0_75(self) -> None:
        recs = [
            _res("1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.75),
            _res("2", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.749),
        ]
        th = compute_accuracy_thresholds(recs)
        self.assertAlmostEqual(th.acc_at_0_75, 0.5, places=9)

    # 10. Acc@0.85
    def test_10_acc_at_0_85(self) -> None:
        recs = [
            _res("1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.86),
            _res("2", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.85),
            _res("3", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.849),
            _res("4", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.80),
        ]
        th = compute_accuracy_thresholds(recs)
        self.assertAlmostEqual(th.acc_at_0_85, 0.5, places=9)

    # 11. Acc@0.90
    def test_11_acc_at_0_90(self) -> None:
        recs = [
            _res("1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.95),
            _res("2", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.90),
            _res("3", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.899),
            _res("4", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.50),
        ]
        th = compute_accuracy_thresholds(recs)
        self.assertAlmostEqual(th.acc_at_0_90, 0.5, places=9)

    # 12. NO_DETECTION denominator handling (scores IoU = 0.0 inside denominator)
    def test_12_no_detection_denominator_handling(self) -> None:
        recs = [
            _res("1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.90, mean_nce=0.01, max_nce=0.02),
            _res("2", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.NO_DETECTION),
        ]
        b = aggregate_bucket(recs)
        self.assertEqual(b.valid_gt_denominator, 2)
        self.assertEqual(b.failure_count, 1)
        self.assertAlmostEqual(b.iou_stats.mean, 0.45, places=9)
        self.assertAlmostEqual(b.accuracy_thresholds.acc_at_0_75, 0.5, places=9)

    # 13. INVALID_GEOMETRY denominator handling
    def test_13_invalid_geometry_denominator_handling(self) -> None:
        recs = [
            _res("1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.80, mean_nce=0.02, max_nce=0.03),
            _res("2", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.INVALID_GEOMETRY),
        ]
        b = aggregate_bucket(recs)
        self.assertEqual(b.valid_gt_denominator, 2)
        self.assertAlmostEqual(b.iou_stats.mean, 0.40, places=9)
        self.assertAlmostEqual(b.accuracy_thresholds.acc_at_0_75, 0.5, places=9)

    # 14. TIMEOUT denominator handling
    def test_14_timeout_denominator_handling(self) -> None:
        recs = [
            _res("1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=1.0, mean_nce=0.0, max_nce=0.0),
            _res("2", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.TIMEOUT, error=_err("TIMEOUT_10S")),
        ]
        b = aggregate_bucket(recs)
        self.assertEqual(b.valid_gt_denominator, 2)
        self.assertAlmostEqual(b.iou_stats.mean, 0.50, places=9)
        self.assertAlmostEqual(b.accuracy_thresholds.acc_at_0_90, 0.5, places=9)

    # 15. ERROR denominator handling
    def test_15_error_denominator_handling(self) -> None:
        recs = [
            _res("1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.92, mean_nce=0.01, max_nce=0.015),
            _res("2", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.ERROR, error=_err("PROC_ERR")),
            _res("3", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.INVALID_ANNOTATION),
        ]
        b = aggregate_bucket(recs)
        # Only 1 & 2 are in valid-GT denominator; 3 is excluded
        self.assertEqual(b.valid_gt_denominator, 2)
        self.assertEqual(b.excluded_or_gt_invalid_count, 1)
        self.assertAlmostEqual(b.iou_stats.mean, 0.46, places=9)

    # 16. Empty denominator handling
    def test_16_empty_denominator_handling(self) -> None:
        with self.assertRaises(ContractValidationError) as ctx:
            compute_accuracy_thresholds([])
        self.assertEqual(ctx.exception.errors[0].code, "EMPTY_VALID_GT_DENOMINATOR")

        only_excluded = [
            _res("t1", DatasetId.MIDV500, "template_excluded", EvaluationOutcome.EXCLUDED_BY_PROTOCOL)
        ]
        with self.assertRaises(ContractValidationError) as ctx2:
            aggregate_bucket(only_excluded)
        self.assertEqual(ctx2.exception.errors[0].code, "EMPTY_VALID_GT_DENOMINATOR")

    # 17. Per-dataset aggregation (no pooled average across MIDV-500 & Mendeley)
    def test_17_per_dataset_aggregation_separated(self) -> None:
        recs = [
            _res("m1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.90, mean_nce=0.01, max_nce=0.02),
            _res("men1", DatasetId.MENDELEY, "verified_individual", EvaluationOutcome.SUCCESS, iou=0.70, mean_nce=0.03, max_nce=0.05),
        ]
        agg = aggregate_by_dataset(recs)
        self.assertEqual(set(agg.keys()), {"midv500", "mendeley_x3nm4cxr83_3"})
        self.assertAlmostEqual(agg["midv500"].population_summary.iou_stats.mean, 0.90, places=9)
        self.assertAlmostEqual(agg["mendeley_x3nm4cxr83_3"].population_summary.iou_stats.mean, 0.70, places=9)

    # 18. Per-stratum aggregation (MIDV-500 uses strictly in_bounds & out_of_bounds; 'complete' rejected)
    def test_18_per_stratum_aggregation(self) -> None:
        recs = [
            _res("1", DatasetId.MIDV500, Midv500Stratum.IN_BOUNDS.value, EvaluationOutcome.SUCCESS, iou=0.95, mean_nce=0.005, max_nce=0.01),
            _res("2", DatasetId.MIDV500, Midv500Stratum.OUT_OF_BOUNDS.value, EvaluationOutcome.OUT_OF_BOUNDS_PREDICTION, iou=0.80, mean_nce=0.02, max_nce=0.04),
        ]
        agg = aggregate_by_dataset(recs)
        midv = agg["midv500"]
        self.assertEqual(set(midv.strata.keys()), {"in_bounds", "out_of_bounds"})
        self.assertAlmostEqual(midv.strata["in_bounds"].iou_stats.mean, 0.95, places=9)
        self.assertAlmostEqual(midv.strata["out_of_bounds"].iou_stats.mean, 0.80, places=9)
        self.assertAlmostEqual(midv.population_summary.iou_stats.mean, 0.875, places=9)

        # Reject 'complete' passed as a stratum
        bad_stratum = [
            _res("bad", DatasetId.MIDV500, "complete", EvaluationOutcome.SUCCESS, iou=0.90)
        ]
        with self.assertRaises(ContractValidationError) as ctx:
            aggregate_by_dataset(bad_stratum)
        self.assertEqual(ctx.exception.errors[0].code, "INVALID_MIDV500_STRATUM_FOR_AGGREGATION")

    # 19. Dataset separation (no global pooled summary object emitted)
    def test_19_dataset_separation_no_cross_dataset_pool(self) -> None:
        recs = [
            _res("m1", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=1.0),
            _res("k1", DatasetId.MENDELEY, "verified_individual", EvaluationOutcome.NO_DETECTION),
        ]
        agg = aggregate_by_dataset(recs)
        self.assertNotIn("pooled", agg)
        self.assertNotIn("overall", agg)
        self.assertAlmostEqual(agg["midv500"].population_summary.iou_stats.mean, 1.0, places=9)
        self.assertAlmostEqual(agg["mendeley_x3nm4cxr83_3"].population_summary.iou_stats.mean, 0.0, places=9)

    # 20. Deterministic metric output (order-independent input produces identical dict)
    def test_20_deterministic_metric_output(self) -> None:
        r1 = _res("a", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.SUCCESS, iou=0.92, mean_nce=0.01, max_nce=0.02)
        r2 = _res("b", DatasetId.MIDV500, "out_of_bounds", EvaluationOutcome.OUT_OF_BOUNDS_PREDICTION, iou=0.78, mean_nce=0.03, max_nce=0.05)
        r3 = _res("c", DatasetId.MIDV500, "in_bounds", EvaluationOutcome.NO_DETECTION)

        d1 = aggregate_by_dataset([r1, r2, r3])["midv500"].to_dict()
        d2 = aggregate_by_dataset([r3, r1, r2])["midv500"].to_dict()
        self.assertEqual(d1, d2)


if __name__ == "__main__":
    unittest.main()
