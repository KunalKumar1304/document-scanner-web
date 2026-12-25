"""Stage 6 targeted tests closing genuine coverage gaps across Stages 1–5.

Every test here covers a previously untested contract, invariant, or branch
identified in the Stage 6 coverage matrix. Zero duplicate padding tests.
Zero external datasets accessed.
"""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from evaluation.adapters import (
    AdapterRecord,
    Midv500Adapter,
    exif_corrected_dimensions,
    image_channels_from_mode,
    parse_mendeley_csv_quad,
    transform_corners_exif,
)
from evaluation.contracts import (
    ComparabilityKey,
    ContractValidationError,
    DetectionPrediction,
    DocumentQuad,
    EvaluationConfig,
    EvaluationResult,
    EvaluationSample,
    GroundTruthAnnotation,
)
from evaluation.metrics import compute_corner_error, resolve_effective_iou
from evaluation.pipelines import PredictionProvider, ProviderResponse, run_evaluation_pipeline
from evaluation.taxonomy import (
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    DenominatorMembership,
    EvaluationOutcome,
    ImageValidity,
    SampleCategory,
)


def _cfg() -> EvaluationConfig:
    return EvaluationConfig(
        coordinate_convention="continuous_image_boundary",
        metric_spec_version="1.0",
        rgba_policy="opaque_drop_alpha_transparent_white_composite",
        timeout_seconds=10.0,
        warmup_runs=3,
        measurement_repetitions=5,
    )


class _CallableProvider(PredictionProvider):
    def __init__(self, fn) -> None:  # type: ignore[no-untyped-def]
        self._fn = fn

    @property
    def pipeline_id(self) -> str:
        return "gap_provider"

    @property
    def pipeline_version(self) -> str:
        return "1.0"

    def predict(self, sample: EvaluationSample):  # type: ignore[no-untyped-def]
        return self._fn(sample)


class TestStage6CoverageGaps(unittest.TestCase):
    # Gap 1: Protocol §11 #1 — EXIF orientation inverse / round-trip checks
    def test_01_exif_round_trip_inverse_composition(self) -> None:
        w, h = 120.0, 80.0
        pts = [(10.0, 15.0), (105.0, 12.0), (110.0, 70.0), (8.0, 68.0)]

        # 1 composed with 1 is identity
        t1 = transform_corners_exif(pts, w, h, 1)
        t11 = transform_corners_exif(t1, w, h, 1)
        self.assertEqual(t11, tuple(pts))

        # 3 composed with 3 returns original coordinates & dimensions
        w3, h3 = exif_corrected_dimensions(int(w), int(h), 3)
        t3 = transform_corners_exif(pts, w, h, 3)
        t33 = transform_corners_exif(t3, float(w3), float(h3), 3)
        self.assertEqual((w3, h3), (120, 80))
        self.assertEqual(t33, tuple(pts))

        # 6 (90° CW) followed by 8 (270° CW) returns original coordinates & dimensions
        w6, h6 = exif_corrected_dimensions(int(w), int(h), 6)
        self.assertEqual((w6, h6), (80, 120))
        t6 = transform_corners_exif(pts, w, h, 6)
        w68, h68 = exif_corrected_dimensions(w6, h6, 8)
        t68 = transform_corners_exif(t6, float(w6), float(h6), 8)
        self.assertEqual((w68, h68), (120, 80))
        self.assertEqual(t68, tuple(pts))

    # Gap 2: Protocol §11 #3 — Exhaustive 8 cyclic bijections on asymmetric quad
    def test_02_exhaustive_8_cyclic_bijections_asymmetric_quad(self) -> None:
        asym = [(10.0, 20.0), (130.0, 25.0), (140.0, 95.0), (5.0, 80.0)]
        for shift in range(4):
            fwd = [asym[(i + shift) % 4] for i in range(4)]
            ce_f = compute_corner_error(asym, fwd, 200.0, 150.0)
            self.assertAlmostEqual(ce_f.mean_normalized_error, 0.0, places=12)
            self.assertAlmostEqual(ce_f.max_normalized_error, 0.0, places=12)
            self.assertFalse(ce_f.is_reversed_winding)

            rev = [asym[(shift - i) % 4] for i in range(4)]
            ce_r = compute_corner_error(asym, rev, 200.0, 150.0)
            self.assertAlmostEqual(ce_r.mean_normalized_error, 0.0, places=12)
            self.assertAlmostEqual(ce_r.max_normalized_error, 0.0, places=12)
            self.assertTrue(ce_r.is_reversed_winding)

    # Gap 3: Protocol §11 #9 — ComparabilityKey checks all 5 fields
    def test_03_comparability_key_rejects_every_field_mismatch(self) -> None:
        base = ComparabilityKey(
            dataset_id=DatasetId.MIDV500,
            manifest_sha256="hash_1",
            evaluation_scope_or_stratum="in_bounds",
            coordinate_convention="continuous_image_boundary",
            metric_spec_version="1.0",
        )
        mismatches = [
            ComparabilityKey(DatasetId.MENDELEY, "hash_1", "in_bounds", "continuous_image_boundary", "1.0"),
            ComparabilityKey(DatasetId.MIDV500, "hash_2", "in_bounds", "continuous_image_boundary", "1.0"),
            ComparabilityKey(DatasetId.MIDV500, "hash_1", "out_of_bounds", "continuous_image_boundary", "1.0"),
            ComparabilityKey(DatasetId.MIDV500, "hash_1", "in_bounds", "pixel_center", "1.0"),
            ComparabilityKey(DatasetId.MIDV500, "hash_1", "in_bounds", "continuous_image_boundary", "2.0"),
        ]
        for other in mismatches:
            self.assertFalse(base.is_comparable_to(other))

    # Gap 4: Protocol §11 #7 — Unsupported image mode rejected cleanly
    def test_04_unsupported_image_mode_rejected(self) -> None:
        self.assertEqual(image_channels_from_mode("RGB"), 3)
        self.assertEqual(image_channels_from_mode("RGBA"), 4)
        with self.assertRaises(ContractValidationError) as ctx:
            image_channels_from_mode("UNSUPPORTED_MODE_XYZ")
        self.assertEqual(ctx.exception.errors[0].code, "UNSUPPORTED_IMAGE_MODE")

    # Gap 5: Stage 3 thresholds.py consistency guards
    def test_05_resolve_effective_iou_consistency_guards(self) -> None:
        bad_failure_iou = EvaluationResult(
            sample_id="s1",
            dataset_id=DatasetId.MIDV500,
            evaluation_stratum="in_bounds",
            outcome=EvaluationOutcome.NO_DETECTION,
            denominator_membership=DenominatorMembership.INCLUDED,
            iou_score=0.5,
        )
        with self.assertRaises(ContractValidationError) as ctx1:
            resolve_effective_iou(bad_failure_iou)
        self.assertEqual(ctx1.exception.errors[0].code, "FAILURE_OUTCOME_NONZERO_IOU")

        missing_success_iou = EvaluationResult(
            sample_id="s2",
            dataset_id=DatasetId.MIDV500,
            evaluation_stratum="in_bounds",
            outcome=EvaluationOutcome.SUCCESS,
            denominator_membership=DenominatorMembership.INCLUDED,
            iou_score=None,
        )
        with self.assertRaises(ContractValidationError) as ctx2:
            resolve_effective_iou(missing_success_iou)
        self.assertEqual(ctx2.exception.errors[0].code, "MISSING_IOU_FOR_SUCCESS_OUTCOME")

    # Gap 6: Stage 4 orphan annotation JSON without image + malformed Mendeley CSV column/row count
    def test_06_midv500_orphan_annotation_and_mendeley_csv_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ann_dir = root / "01_syn" / "ground_truth" / "CA"
            ann_dir.mkdir(parents=True)
            (ann_dir / "ORPHAN_01.json").write_text(
                json.dumps({"quad": [[10, 10], [50, 10], [50, 50], [10, 50]]}),
                encoding="utf-8",
            )
            recs = Midv500Adapter(root).load_records()
            self.assertEqual(len(recs), 1)
            self.assertFalse(recs[0].included_in_evaluation)
            self.assertEqual(recs[0].exclusion_reason, "missing_image")
            self.assertEqual(recs[0].sample.image_validity, ImageValidity.MISSING)
            self.assertTrue(any(e.code == "MISSING_IMAGE" for e in recs[0].errors))

            bad_cols = root / "bad_cols.csv"
            with bad_cols.open("w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerow([1, 2, 3, 4, 5, 6, 7])
            with self.assertRaises(ValueError):
                parse_mendeley_csv_quad(bad_cols)

            bad_rows = root / "bad_rows.csv"
            with bad_rows.open("w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerow([0, 0, 10, 0, 10, 10, 0, 10])
                csv.writer(f).writerow([0, 0, 10, 0, 10, 10, 0, 10])
            with self.assertRaises(ValueError):
                parse_mendeley_csv_quad(bad_rows)

    # Gap 7: Stage 5 explicit ProviderResponse.no_detection, GT concave re-validation, concave pred, to_dict JSON
    def test_07_pipeline_explicit_nodet_gt_revalidation_and_json_serialization(self) -> None:
        sample_valid = EvaluationSample(
            dataset_id=DatasetId.MIDV500,
            sample_id="s_valid",
            image_path="a/s_valid.tif",
            image_width=100,
            image_height=100,
            image_channels=3,
            image_mode="RGB",
            sample_category=SampleCategory.FRAME_IMAGE,
            image_validity=ImageValidity.VALID,
            evaluation_stratum="in_bounds",
        )
        gt_valid = GroundTruthAnnotation(
            sample_id="s_valid",
            annotation_source="a/s_valid.json",
            annotation_coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
            annotation_validity=AnnotationValidity.VALID,
            normalized_quad=DocumentQuad(corners=((10, 10), (90, 10), (90, 90), (10, 90))),
        )
        sample_bad_gt = EvaluationSample(
            dataset_id=DatasetId.MIDV500,
            sample_id="s_concave_gt",
            image_path="a/s_concave_gt.tif",
            image_width=100,
            image_height=100,
            image_channels=3,
            image_mode="RGB",
            sample_category=SampleCategory.FRAME_IMAGE,
            image_validity=ImageValidity.VALID,
            evaluation_stratum="in_bounds",
        )
        # Concave GT carrying default VALID_CONVEX_QUAD flag -> must be caught by Stage 5 GT re-validation!
        gt_concave = GroundTruthAnnotation(
            sample_id="s_concave_gt",
            annotation_source="a/s_concave_gt.json",
            annotation_coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
            annotation_validity=AnnotationValidity.VALID,
            normalized_quad=DocumentQuad(corners=((0, 0), (80, 0), (30, 30), (0, 80))),
        )
        sample_concave_pred = EvaluationSample(
            dataset_id=DatasetId.MIDV500,
            sample_id="s_concave_pred",
            image_path="a/s_concave_pred.tif",
            image_width=100,
            image_height=100,
            image_channels=3,
            image_mode="RGB",
            sample_category=SampleCategory.FRAME_IMAGE,
            image_validity=ImageValidity.VALID,
            evaluation_stratum="in_bounds",
        )
        gt_valid_2 = GroundTruthAnnotation(
            sample_id="s_concave_pred",
            annotation_source="a/s_concave_pred.json",
            annotation_coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
            annotation_validity=AnnotationValidity.VALID,
            normalized_quad=DocumentQuad(corners=((10, 10), (90, 10), (90, 90), (10, 90))),
        )

        recs = [
            AdapterRecord(sample=sample_valid, ground_truth=gt_valid, included_in_evaluation=True),
            AdapterRecord(sample=sample_bad_gt, ground_truth=gt_concave, included_in_evaluation=True),
            AdapterRecord(sample=sample_concave_pred, ground_truth=gt_valid_2, included_in_evaluation=True),
        ]

        def fn(sample: EvaluationSample):  # type: ignore[no-untyped-def]
            if sample.sample_id == "s_valid":
                return ProviderResponse.no_detection()
            return DetectionPrediction(
                sample_id=sample.sample_id,
                pipeline_id="gap_provider",
                detected=True,
                predicted_quad=DocumentQuad(corners=((0, 0), (80, 0), (30, 30), (0, 80))),
            )

        out = run_evaluation_pipeline(recs, _CallableProvider(fn), _cfg())
        by_id = {r.sample_id: r for r in out.results}
        self.assertEqual(by_id["s_valid"].outcome, EvaluationOutcome.NO_DETECTION)
        self.assertEqual(by_id["s_concave_gt"].outcome, EvaluationOutcome.INVALID_ANNOTATION)
        self.assertEqual(by_id["s_concave_gt"].denominator_membership, DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL)
        self.assertEqual(by_id["s_concave_pred"].outcome, EvaluationOutcome.INVALID_GEOMETRY)
        self.assertEqual(by_id["s_concave_pred"].denominator_membership, DenominatorMembership.INCLUDED)
        self.assertEqual(out.valid_gt_count, 2)
        self.assertEqual(out.excluded_or_gt_invalid_count, 1)

        # Full output bundle must serialize cleanly to JSON
        serialized = json.dumps(out.to_dict())
        self.assertIsInstance(json.loads(serialized), dict)


if __name__ == "__main__":
    unittest.main()
