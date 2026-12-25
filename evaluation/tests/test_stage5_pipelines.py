"""Stage 5 synthetic integration tests integrating Stages 1–5.

Uses ONLY synthetic fixtures under `evaluation/tests/fixtures/`.
Zero real datasets are accessed, scanned, or benchmarked.
"""

from __future__ import annotations

import hashlib
import unittest
from pathlib import Path
from typing import Callable

from evaluation.adapters import MendeleyAdapter, Midv500Adapter, build_manifest
from evaluation.contracts import (
    ContractValidationError,
    DetectionPrediction,
    DocumentQuad,
    EvaluationConfig,
    EvaluationSample,
)
from evaluation.pipelines import (
    PredictionProvider,
    ProviderResponse,
    run_evaluation_pipeline,
)
from evaluation.taxonomy import (
    DatasetId,
    DenominatorMembership,
    EvaluationOutcome,
    Midv500Stratum,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
MIDV_FIXTURE = FIXTURES_DIR / "midv500"
MENDELEY_FIXTURE = FIXTURES_DIR / "mendeley"
MENDELEY_LEDGER = MENDELEY_FIXTURE / "ledger.json"


def _default_config() -> EvaluationConfig:
    return EvaluationConfig(
        coordinate_convention="continuous_image_boundary",
        metric_spec_version="1.0",
        rgba_policy="opaque_drop_alpha_transparent_white_composite",
        timeout_seconds=10.0,
        warmup_runs=3,
        measurement_repetitions=5,
        algorithm_parameters={"provider": "synthetic_stub"},
    )


class StubProvider(PredictionProvider):
    """Deterministic stub provider mapping sample_id -> response/exception."""

    def __init__(
        self,
        fn: Callable[[EvaluationSample], DetectionPrediction | ProviderResponse],
        pipeline_id: str = "stub_provider",
        pipeline_version: str = "1.0.0",
    ) -> None:
        self._fn = fn
        self._id = pipeline_id
        self._ver = pipeline_version

    @property
    def pipeline_id(self) -> str:
        return self._id

    @property
    def pipeline_version(self) -> str:
        return self._ver

    def predict(self, sample: EvaluationSample) -> DetectionPrediction | ProviderResponse:
        return self._fn(sample)


def _snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


class TestStage5Pipelines(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.midv_before = _snapshot(MIDV_FIXTURE)
        cls.men_before = _snapshot(MENDELEY_FIXTURE)
        cls.midv_records = Midv500Adapter(MIDV_FIXTURE).load_records()
        cls.men_records = MendeleyAdapter(MENDELEY_FIXTURE, MENDELEY_LEDGER).load_records()
        cls.midv_manifest = build_manifest(cls.midv_records, dataset_id=DatasetId.MIDV500)

    def _exact_or_oob_provider(self) -> StubProvider:
        quad_map = {
            # Exact match for MIDV CA01_01 (in_bounds)
            "midv500:01_syn_id:CA/CA01_01": ((10.0, 20.0), (90.0, 20.0), (90.0, 180.0), (10.0, 180.0)),
            # Exact match for MIDV CS01_01 (out_of_bounds)
            "midv500:01_syn_id:CS/CS01_01": ((-15.0, 20.0), (90.0, 20.0), (90.0, 180.0), (-10.0, 180.0)),
            # Exact match for Mendeley men_001
            "men_001": ((10.0, 10.0), (90.0, 10.0), (90.0, 70.0), (10.0, 70.0)),
            # Exact match for Mendeley men_002 (EXIF orientation 6 transformed coords)
            "men_002": ((60.0, 10.0), (60.0, 90.0), (20.0, 90.0), (20.0, 10.0)),
        }

        def fn(sample: EvaluationSample) -> DetectionPrediction:
            corners = quad_map[sample.sample_id]
            return DetectionPrediction(
                sample_id=sample.sample_id,
                pipeline_id="exact_stub",
                detected=True,
                predicted_quad=DocumentQuad(corners=corners),
                confidence=0.99,
            )

        return StubProvider(fn, pipeline_id="exact_stub")

    def test_01_end_to_end_synthetic_success_and_oob_classification(self) -> None:
        out = run_evaluation_pipeline(
            self.midv_records,
            self._exact_or_oob_provider(),
            _default_config(),
            manifest_sha256=self.midv_manifest.manifest_sha256,
        )
        self.assertEqual(out.total_samples_seen, 5)
        self.assertEqual(out.valid_gt_count, 2)
        self.assertEqual(out.excluded_or_gt_invalid_count, 3)
        self.assertEqual(out.manifest_sha256, self.midv_manifest.manifest_sha256)

        by_id = {r.sample_id: r for r in out.results}
        self.assertEqual(by_id["midv500:01_syn_id:CA/CA01_01"].outcome, EvaluationOutcome.SUCCESS)
        self.assertAlmostEqual(by_id["midv500:01_syn_id:CA/CA01_01"].iou_score, 1.0, places=6)
        self.assertAlmostEqual(by_id["midv500:01_syn_id:CA/CA01_01"].mean_normalized_corner_error, 0.0, places=9)

        # Out-of-bounds valid prediction is NOT treated as failure!
        self.assertEqual(
            by_id["midv500:01_syn_id:CS/CS01_01"].outcome,
            EvaluationOutcome.OUT_OF_BOUNDS_PREDICTION,
        )
        self.assertAlmostEqual(by_id["midv500:01_syn_id:CS/CS01_01"].iou_score, 1.0, places=6)

        # Excluded template + missing/malformed annotations stay outside valid-GT denominator
        self.assertEqual(by_id["midv500:01_syn_id:__template__"].outcome, EvaluationOutcome.EXCLUDED_BY_PROTOCOL)
        self.assertEqual(by_id["midv500:01_syn_id:CA/CA01_02"].outcome, EvaluationOutcome.INVALID_ANNOTATION)
        self.assertEqual(by_id["midv500:01_syn_id:CS/CS01_02"].outcome, EvaluationOutcome.INVALID_ANNOTATION)

    def test_02_no_detection_stays_in_denominator(self) -> None:
        def fn(sample: EvaluationSample) -> DetectionPrediction:
            return DetectionPrediction(sample_id=sample.sample_id, pipeline_id="nodet", detected=False)

        out = run_evaluation_pipeline(self.midv_records, StubProvider(fn, "nodet"), _default_config())
        midv_agg = out.aggregated_by_dataset["midv500"]
        self.assertEqual(midv_agg.population_summary.valid_gt_denominator, 2)
        self.assertEqual(midv_agg.population_summary.failure_count, 2)
        self.assertAlmostEqual(midv_agg.population_summary.iou_stats.mean, 0.0, places=9)
        self.assertAlmostEqual(midv_agg.population_summary.accuracy_thresholds.acc_at_0_75, 0.0, places=9)

    def test_03_invalid_prediction_geometry_stays_in_denominator(self) -> None:
        def fn(sample: EvaluationSample) -> DetectionPrediction:
            if sample.sample_id == "midv500:01_syn_id:CA/CA01_01":
                return DetectionPrediction(
                    sample_id=sample.sample_id,
                    pipeline_id="bad_geom",
                    detected=True,
                    predicted_quad=DocumentQuad(corners=((10, 20), (90, 20), (90, 180), (10, 180))),
                )
            # Bowtie self-intersecting quad on CS01_01
            return DetectionPrediction(
                sample_id=sample.sample_id,
                pipeline_id="bad_geom",
                detected=True,
                predicted_quad=DocumentQuad(corners=((0, 0), (50, 50), (50, 0), (0, 50))),
            )

        out = run_evaluation_pipeline(self.midv_records, StubProvider(fn, "bad_geom"), _default_config())
        by_id = {r.sample_id: r for r in out.results}
        self.assertEqual(by_id["midv500:01_syn_id:CS/CS01_01"].outcome, EvaluationOutcome.INVALID_GEOMETRY)
        self.assertEqual(by_id["midv500:01_syn_id:CS/CS01_01"].denominator_membership, DenominatorMembership.INCLUDED)
        self.assertAlmostEqual(out.aggregated_by_dataset["midv500"].population_summary.iou_stats.mean, 0.5, places=6)

    def test_04_structured_timeout_and_error_responses(self) -> None:
        def fn(sample: EvaluationSample) -> ProviderResponse:
            if sample.sample_id == "midv500:01_syn_id:CA/CA01_01":
                return ProviderResponse.timeout("Exceeded 10s budget", context={"sample_id": sample.sample_id})
            return ProviderResponse.error_response("Synthetic algorithm failure", code="ALG_ERR")

        out = run_evaluation_pipeline(self.midv_records, StubProvider(fn, "fail_stub"), _default_config())
        by_id = {r.sample_id: r for r in out.results}
        self.assertEqual(by_id["midv500:01_syn_id:CA/CA01_01"].outcome, EvaluationOutcome.TIMEOUT)
        self.assertEqual(by_id["midv500:01_syn_id:CS/CS01_01"].outcome, EvaluationOutcome.ERROR)
        midv_pop = out.aggregated_by_dataset["midv500"].population_summary
        self.assertEqual(midv_pop.valid_gt_denominator, 2)
        self.assertEqual(midv_pop.failure_count, 2)
        self.assertAlmostEqual(midv_pop.iou_stats.mean, 0.0, places=9)

    def test_05_provider_exception_and_invalid_return_type_captured(self) -> None:
        def fn(sample: EvaluationSample):  # type: ignore[no-untyped-def]
            if sample.sample_id == "midv500:01_syn_id:CA/CA01_01":
                raise RuntimeError("boom inside external provider")
            return "not_a_valid_response_object"

        out = run_evaluation_pipeline(self.midv_records, StubProvider(fn, "crash_stub"), _default_config())
        by_id = {r.sample_id: r for r in out.results}
        self.assertEqual(by_id["midv500:01_syn_id:CA/CA01_01"].outcome, EvaluationOutcome.ERROR)
        self.assertEqual(by_id["midv500:01_syn_id:CA/CA01_01"].error.code, "PROVIDER_EXCEPTION")
        self.assertEqual(by_id["midv500:01_syn_id:CS/CS01_01"].outcome, EvaluationOutcome.ERROR)
        self.assertEqual(by_id["midv500:01_syn_id:CS/CS01_01"].error.code, "INVALID_PROVIDER_RESPONSE_TYPE")
        self.assertEqual(out.aggregated_by_dataset["midv500"].population_summary.valid_gt_denominator, 2)

    def test_06_per_dataset_and_per_stratum_separation(self) -> None:
        combined = list(self.midv_records) + list(self.men_records)
        out = run_evaluation_pipeline(combined, self._exact_or_oob_provider(), _default_config())
        self.assertEqual(set(out.aggregated_by_dataset.keys()), {"midv500", "mendeley_x3nm4cxr83_3"})
        self.assertNotIn("pooled", out.aggregated_by_dataset)

        midv = out.aggregated_by_dataset["midv500"]
        self.assertEqual(
            set(midv.strata.keys()),
            {Midv500Stratum.IN_BOUNDS.value, Midv500Stratum.OUT_OF_BOUNDS.value},
        )
        self.assertNotIn("complete", midv.strata)
        self.assertEqual(midv.population_summary.valid_gt_denominator, 2)

        men = out.aggregated_by_dataset["mendeley_x3nm4cxr83_3"]
        self.assertEqual(set(men.strata.keys()), {"verified_individual", "verified_stratum_inferred"})
        self.assertEqual(men.population_summary.valid_gt_denominator, 2)
        self.assertEqual(men.population_summary.excluded_or_gt_invalid_count, 3)

    def test_07_empty_input_and_excluded_only_handling(self) -> None:
        with self.assertRaises(ContractValidationError) as ctx:
            run_evaluation_pipeline([], self._exact_or_oob_provider(), _default_config())
        self.assertEqual(ctx.exception.errors[0].code, "EMPTY_PIPELINE_INPUT")

        excluded_only = [r for r in self.midv_records if not r.included_in_evaluation]
        out = run_evaluation_pipeline(excluded_only, self._exact_or_oob_provider(), _default_config())
        self.assertEqual(out.total_samples_seen, 3)
        self.assertEqual(out.valid_gt_count, 0)
        self.assertEqual(out.aggregated_by_dataset, {})

    def test_08_deterministic_ordering_and_fixture_readonly(self) -> None:
        out_a = run_evaluation_pipeline(self.midv_records, self._exact_or_oob_provider(), _default_config())
        out_b = run_evaluation_pipeline(
            list(reversed(self.midv_records)),
            self._exact_or_oob_provider(),
            _default_config(),
        )
        self.assertEqual([r.sample_id for r in out_a.results], [r.sample_id for r in out_b.results])
        self.assertEqual(
            [r.to_dict() for r in out_a.results],
            [r.to_dict() for r in out_b.results],
        )
        self.assertEqual(
            out_a.aggregated_by_dataset["midv500"].to_dict(),
            out_b.aggregated_by_dataset["midv500"].to_dict(),
        )
        # Verify synthetic fixtures were never modified
        self.assertEqual(_snapshot(MIDV_FIXTURE), self.midv_before)
        self.assertEqual(_snapshot(MENDELEY_FIXTURE), self.men_before)


if __name__ == "__main__":
    unittest.main()
