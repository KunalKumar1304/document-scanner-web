"""Stage 1 deterministic unit tests covering all 10 required test categories.

No external datasets, OpenCV calls, or third-party packages are used.
"""

from __future__ import annotations

import math
import unittest

from evaluation.contracts import (
    ComparabilityKey,
    ContractValidationError,
    DetectionPrediction,
    DocumentQuad,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationConfig,
    EvaluationError,
    EvaluationResult,
    EvaluationSample,
    GroundTruthAnnotation,
    ReproducibilityInfo,
    ResultMetadata,
    RuntimeEnvironment,
    validate_detection_output_schema,
    validate_evaluation_input_schema,
    validate_evaluation_outcome_schema,
    validate_ground_truth_schema,
    validate_result_metadata_schema,
)
from evaluation.taxonomy import (
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    DenominatorMembership,
    EvaluationOutcome,
    GeometryValidity,
    ImageValidity,
    MendeleyStratum,
    Midv500PopulationScope,
    Midv500Stratum,
    SampleCategory,
    classify_denominator_membership,
    normalize_outcome_label,
)


def _sample_quad() -> DocumentQuad:
    return DocumentQuad(corners=((10.0, 20.0), (110.0, 20.0), (110.0, 220.0), (10.0, 220.0)))


def _sample_runtime() -> RuntimeEnvironment:
    return RuntimeEnvironment(
        python_version="3.13.15",
        os_platform="Windows-11",
        cpu_model="Test-CPU",
        cpu_core_count=8,
        cuda_available=False,
        opencv_version="5.0.0",
    )


def _sample_config() -> EvaluationConfig:
    return EvaluationConfig(
        coordinate_convention="continuous_image_boundary",
        metric_spec_version="1.0",
        rgba_policy="opaque_drop_alpha_transparent_white_composite",
        timeout_seconds=10.0,
        warmup_runs=3,
        measurement_repetitions=5,
        algorithm_parameters={"canny_low": 50, "canny_high": 150},
    )


def _sample_repro() -> ReproducibilityInfo:
    return ReproducibilityInfo(
        manifest_version="1.0",
        manifest_sha256="abcdef0123456789",
        random_seeds={"sampler": 42},
    )


class TestStage1ContractsAndTaxonomy(unittest.TestCase):
    # 1. Evaluation data contract validation
    def test_01_evaluation_sample_contract_and_serialization(self) -> None:
        sample = EvaluationSample(
            dataset_id=DatasetId.MIDV500,
            sample_id="midv500:01_alb_id:CA/CA01_01",
            image_path="01_alb_id/images/CA/CA01_01.tif",
            image_width=1080,
            image_height=1920,
            image_channels=3,
            image_mode="RGB",
            sample_category=SampleCategory.FRAME_IMAGE,
            image_validity=ImageValidity.VALID,
            evaluation_stratum=Midv500Stratum.IN_BOUNDS.value,
            exif_orientation=1,
            exif_applied=True,
            dataset_metadata={"clip_id": "CA01", "category": "01_alb_id"},
        )
        d = sample.to_dict()
        self.assertEqual(d["dataset_id"], "midv500")
        self.assertEqual(d["evaluation_stratum"], "in_bounds")
        self.assertTrue(d["exif_applied"])

        with self.assertRaises(ValueError):
            EvaluationSample(
                dataset_id=DatasetId.MIDV500,
                sample_id="bad",
                image_path="a/b.tif",
                image_width=0,
                image_height=100,
                image_channels=3,
                image_mode="RGB",
                sample_category=SampleCategory.FRAME_IMAGE,
                image_validity=ImageValidity.VALID,
                evaluation_stratum="in_bounds",
            )

    # 2. Ground-truth schema validation
    def test_02_ground_truth_schema_validation(self) -> None:
        valid_payload = {
            "sample_id": "s1",
            "annotation_coordinate_space": "exif_corrected_space",
            "annotation_validity": "valid",
            "quad": [[0, 0], [100, 0], [100, 100], [0, 100]],
        }
        report = validate_ground_truth_schema(valid_payload)
        self.assertTrue(report.valid)
        self.assertEqual(len(report.errors), 0)

        missing_quad = {
            "sample_id": "s1",
            "annotation_coordinate_space": "exif_corrected_space",
            "annotation_validity": "valid",
        }
        bad_report = validate_ground_truth_schema(missing_quad)
        self.assertFalse(bad_report.valid)
        self.assertEqual(bad_report.errors[0].code, "MISSING_GT_QUAD")

        gt = GroundTruthAnnotation(
            sample_id="s1",
            annotation_source="01_alb_id/ground_truth/CA/CA01_01.json",
            annotation_coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
            annotation_validity=AnnotationValidity.VALID,
            raw_corners_original=((0, 0), (100, 0), (100, 100), (0, 100)),
            normalized_quad=_sample_quad(),
        )
        self.assertEqual(gt.to_dict()["annotation_validity"], "valid")

    # 3. Prediction schema validation
    def test_03_prediction_schema_validation(self) -> None:
        valid_det = {
            "sample_id": "s1",
            "pipeline_id": "classical_canny",
            "detected": True,
            "predicted_quad": [[10, 10], [90, 10], [90, 90], [10, 90]],
            "confidence": 0.92,
        }
        self.assertTrue(validate_detection_output_schema(valid_det).valid)

        valid_nodet = {
            "sample_id": "s1",
            "pipeline_id": "classical_canny",
            "detected": False,
        }
        self.assertTrue(validate_detection_output_schema(valid_nodet).valid)

        inconsistent = {
            "sample_id": "s1",
            "pipeline_id": "classical_canny",
            "detected": False,
            "predicted_quad": [[10, 10], [90, 10], [90, 90], [10, 90]],
        }
        rep = validate_detection_output_schema(inconsistent)
        self.assertFalse(rep.valid)
        self.assertEqual(rep.errors[0].code, "UNEXPECTED_PREDICTED_QUAD")

        pred = DetectionPrediction(
            sample_id="s1",
            pipeline_id="classical_canny",
            detected=True,
            predicted_quad=_sample_quad(),
            confidence=0.85,
            stage_timings_ms={"preprocessing_ms": 1.2, "detection_ms": 3.4},
        )
        self.assertEqual(pred.to_dict()["confidence"], 0.85)

    # 4. Geometry representation validation
    def test_04_geometry_representation_validation(self) -> None:
        q = _sample_quad()
        self.assertEqual(len(q.corners), 4)
        self.assertEqual(q.to_dict()["validity"], GeometryValidity.VALID_CONVEX_QUAD.value)

        with self.assertRaises(ValueError):
            DocumentQuad(corners=((0, 0), (1, 0), (1, 1)))  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            DocumentQuad(corners=((0, 0), (float("nan"), 0), (1, 1), (0, 1)))

        with self.assertRaises(ValueError):
            DocumentQuad(corners=((0, 0), (True, 0), (1, 1), (0, 1)))

    # 5. Structured outcome validation
    def test_05_structured_outcome_validation(self) -> None:
        for outcome in (
            EvaluationOutcome.SUCCESS,
            EvaluationOutcome.OUT_OF_BOUNDS_PREDICTION,
            EvaluationOutcome.NO_DETECTION,
            EvaluationOutcome.INVALID_GEOMETRY,
            EvaluationOutcome.TIMEOUT,
            EvaluationOutcome.ERROR,
        ):
            self.assertEqual(
                classify_denominator_membership(outcome),
                DenominatorMembership.INCLUDED,
            )

        for outcome in (
            EvaluationOutcome.INVALID_IMAGE,
            EvaluationOutcome.INVALID_ANNOTATION,
            EvaluationOutcome.EXCLUDED_BY_PROTOCOL,
        ):
            self.assertEqual(
                classify_denominator_membership(outcome),
                DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL,
            )

        # Alias mapping from protocol wording PROCESSING_ERROR -> ERROR
        self.assertEqual(normalize_outcome_label("PROCESSING_ERROR"), EvaluationOutcome.ERROR)

        # EvaluationResult rejects mismatched denominator membership
        with self.assertRaises(ValueError):
            EvaluationResult(
                sample_id="s1",
                dataset_id=DatasetId.MIDV500,
                evaluation_stratum="in_bounds",
                outcome=EvaluationOutcome.NO_DETECTION,
                denominator_membership=DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL,
            )

        # Schema requires structured error on TIMEOUT / ERROR
        rep = validate_evaluation_outcome_schema(
            {
                "sample_id": "s1",
                "outcome": "TIMEOUT",
                "denominator_membership": "included",
            }
        )
        self.assertFalse(rep.valid)
        self.assertEqual(rep.errors[0].code, "MISSING_STRUCTURED_ERROR")

    # 6. Error representation validation
    def test_06_error_representation_validation(self) -> None:
        err = EvaluationError(
            category=ErrorCategory.TIMEOUT,
            code="PIPELINE_TIMEOUT_10S",
            message="Worker exceeded 10.0s timeout budget.",
            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
            context={"timeout_seconds": 10.0, "sample_id": "s1"},
        )
        serialized = err.to_dict()
        restored = EvaluationError.from_dict(serialized)
        self.assertEqual(restored, err)

        exc = ContractValidationError([err])
        self.assertIn("PIPELINE_TIMEOUT_10S", str(exc))

        with self.assertRaises(ValueError):
            EvaluationError(
                category=ErrorCategory.INTERNAL,
                code=" ",
                message="empty code invalid",
                recoverability=ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL,
            )

    # 7. Metadata validation
    def test_07_metadata_and_comparability_key_validation(self) -> None:
        meta = ResultMetadata(
            experiment_id="exp_001",
            dataset_id=DatasetId.MIDV500,
            pipeline_id="classical_v1",
            pipeline_version="0.1.0",
            start_timestamp_utc="2026-12-25T09:00:00Z",
            end_timestamp_utc="2026-12-25T09:01:00Z",
            duration_seconds=60.0,
            runtime_environment=_sample_runtime(),
            evaluation_config=_sample_config(),
            reproducibility=_sample_repro(),
            licensing_status="PENDING VERIFICATION",
        )
        d = meta.to_dict()
        self.assertTrue(validate_result_metadata_schema(d).valid)

        k1 = ComparabilityKey(DatasetId.MIDV500, "hashA", "in_bounds", "continuous_image_boundary", "1.0")
        k2 = ComparabilityKey(DatasetId.MIDV500, "hashA", "in_bounds", "continuous_image_boundary", "1.0")
        k3 = ComparabilityKey(DatasetId.MIDV500, "hashB", "in_bounds", "continuous_image_boundary", "1.0")
        self.assertTrue(k1.is_comparable_to(k2))
        self.assertFalse(k1.is_comparable_to(k3))

    # 8. Dataset taxonomy validation
    def test_08_dataset_taxonomy_validation(self) -> None:
        self.assertEqual(DatasetId.MIDV500.value, "midv500")
        self.assertEqual(DatasetId.MENDELEY.value, "mendeley_x3nm4cxr83_3")
        self.assertEqual(DatasetId.SMARTDOC_2015_C1.value, "smartdoc_2015_c1")
        self.assertIn(MendeleyStratum.VERIFIED_INDIVIDUAL, list(MendeleyStratum))
        self.assertIn(MendeleyStratum.QUARANTINED_UNRESOLVED_SPACE, list(MendeleyStratum))

    # 9. Stratum classification validation (approved D5 correction)
    def test_09_midv500_stratum_classification_no_complete_stratum(self) -> None:
        strata_values = {s.value for s in Midv500Stratum}
        self.assertEqual(strata_values, {"in_bounds", "out_of_bounds"})
        self.assertNotIn("complete", strata_values)
        self.assertEqual(Midv500PopulationScope.COMPLETE.value, "complete")

        # Schema must reject 'complete' when used as a MIDV-500 frame evaluation_stratum
        bad_input = {
            "dataset_id": "midv500",
            "sample_id": "s1",
            "image_path": "01_alb_id/images/CA/CA01_01.tif",
            "image_width": 1080,
            "image_height": 1920,
            "image_channels": 3,
            "image_mode": "RGB",
            "sample_category": "frame_image",
            "image_validity": "valid",
            "evaluation_stratum": "complete",
        }
        rep = validate_evaluation_input_schema(bad_input)
        self.assertFalse(rep.valid)
        self.assertEqual(rep.errors[0].code, "INVALID_MIDV500_STRATUM")

    # 10. Invalid and boundary-case input handling
    def test_10_invalid_and_boundary_case_inputs(self) -> None:
        # Non-object payload
        self.assertFalse(validate_evaluation_input_schema(["not", "a", "dict"]).valid)
        # Infinite coordinate
        rep_inf = validate_ground_truth_schema(
            {
                "sample_id": "s1",
                "annotation_coordinate_space": "raw_image_space",
                "annotation_validity": "valid",
                "quad": [[0, 0], [math.inf, 0], [1, 1], [0, 1]],
            }
        )
        self.assertFalse(rep_inf.valid)
        self.assertEqual(rep_inf.errors[0].code, "QUAD_NON_FINITE_COORDINATE")
        # Boolean dimension rejected
        bad_dim = {
            "dataset_id": "midv500",
            "sample_id": "s1",
            "image_path": "a/b.tif",
            "image_width": True,
            "image_height": 100,
            "image_channels": 3,
            "image_mode": "RGB",
            "sample_category": "frame_image",
            "image_validity": "valid",
            "evaluation_stratum": "in_bounds",
        }
        self.assertFalse(validate_evaluation_input_schema(bad_dim).valid)
        # Negative confidence rejected
        bad_conf = {
            "sample_id": "s1",
            "pipeline_id": "p1",
            "detected": True,
            "predicted_quad": [[0, 0], [10, 0], [10, 10], [0, 10]],
            "confidence": 1.5,
        }
        self.assertFalse(validate_detection_output_schema(bad_conf).valid)
        # Negative duration rejected in metadata
        bad_meta = {
            "experiment_id": "e1",
            "dataset_id": "midv500",
            "pipeline_id": "p1",
            "pipeline_version": "0.1",
            "start_timestamp_utc": "2026-12-25T00:00:00Z",
            "end_timestamp_utc": "2026-12-25T00:00:00Z",
            "duration_seconds": -1.0,
            "runtime_environment": {},
            "evaluation_config": {},
            "reproducibility": {},
        }
        self.assertFalse(validate_result_metadata_schema(bad_meta).valid)
        # Negative out-of-bounds coordinates ARE preserved in DocumentQuad (no clamping)
        oob_quad = DocumentQuad(corners=((-63.0, 1329.0), (900.0, 600.0), (930.0, 1140.0), (120.0, 1185.0)))
        self.assertEqual(oob_quad.corners[0], (-63.0, 1329.0))


if __name__ == "__main__":
    unittest.main()
