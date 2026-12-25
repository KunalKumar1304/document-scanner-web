"""Deterministic synthetic tests for consolidated remaining work (D3, D4, D5, reporting, CLI).

Zero real datasets are accessed, modified, or benchmarked.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from evaluation.adapters import AdapterRecord
from evaluation.benchmarks import (
    DEFAULT_MEASUREMENT_REPETITIONS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_WARMUP_RUNS,
    capture_runtime_environment,
    measure_with_warmups,
    run_in_killable_worker,
    select_midv500_smoke_subset,
    select_midv500_timing_subset,
)
from evaluation.contracts import (
    ComparabilityKey,
    ContractValidationError,
    DocumentQuad,
    EvaluationConfig,
    EvaluationSample,
    GroundTruthAnnotation,
    ReproducibilityInfo,
    ResultMetadata,
)
from evaluation.pipelines import convert_image_d4
from evaluation.reporting import (
    check_comparability,
    clustered_bootstrap_ci,
    write_experiment_report,
)
from evaluation.taxonomy import (
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    ImageValidity,
    Midv500PopulationScope,
    Midv500Stratum,
    SampleCategory,
)


# --- Top-level picklable callables required by Windows multiprocessing 'spawn' ---
def _worker_add(x: int) -> int:
    return x + 100


def _worker_sleep(seconds: float) -> str:
    time.sleep(seconds)
    return "finished"


def _worker_raise(msg: str) -> None:
    raise RuntimeError(msg)


def _make_synthetic_midv500_full_inventory(
    *,
    num_categories: int = 50,
    clips_per_category: int = 6,
    frames_per_clip: int = 2,
    include_templates: bool = True,
    force_single_stratum: bool = False,
) -> list[AdapterRecord]:
    """Build synthetic in-memory MIDV-500 AdapterRecords without touching disk."""
    records: list[AdapterRecord] = []
    for c_idx in range(1, num_categories + 1):
        cat = f"{c_idx:02d}_syn_doc"
        if include_templates:
            t_sample = EvaluationSample(
                dataset_id=DatasetId.MIDV500,
                sample_id=f"midv500:{cat}:__template__",
                image_path=f"{cat}/images/{cat}.tif",
                image_width=600,
                image_height=400,
                image_channels=4,
                image_mode="RGBA",
                sample_category=SampleCategory.TEMPLATE_ASSET,
                image_validity=ImageValidity.VALID,
                evaluation_stratum=Midv500PopulationScope.TEMPLATE_EXCLUDED.value,
                exclusion_reason="template_excluded",
                dataset_metadata={"category": cat, "is_template": True},
            )
            t_gt = GroundTruthAnnotation(
                sample_id=t_sample.sample_id,
                annotation_source=f"{cat}/ground_truth/{cat}.json",
                annotation_coordinate_space=AnnotationCoordinateSpace.NONE,
                annotation_validity=AnnotationValidity.INVALID_JSON_OR_SCHEMA,
                exclusion_reason="template_excluded",
            )
            records.append(
                AdapterRecord(
                    sample=t_sample,
                    ground_truth=t_gt,
                    population_scope=Midv500PopulationScope.TEMPLATE_EXCLUDED.value,
                    group_or_cluster_id=f"{cat}:template",
                    included_in_evaluation=False,
                    exclusion_reason="template_excluded",
                )
            )
        for cl_idx in range(clips_per_category):
            clip = f"{cat}:CL{cl_idx:02d}"
            for f_idx in range(frames_per_clip):
                if force_single_stratum:
                    stratum = Midv500Stratum.IN_BOUNDS.value
                else:
                    stratum = (
                        Midv500Stratum.IN_BOUNDS.value
                        if cl_idx % 2 == 0
                        else Midv500Stratum.OUT_OF_BOUNDS.value
                    )
                sid = f"midv500:{cat}:CL{cl_idx:02d}/F{f_idx:02d}"
                corners = (
                    ((10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (10.0, 90.0))
                    if stratum == "in_bounds"
                    else ((-10.0, 10.0), (90.0, 10.0), (90.0, 90.0), (-5.0, 90.0))
                )
                sample = EvaluationSample(
                    dataset_id=DatasetId.MIDV500,
                    sample_id=sid,
                    image_path=f"{cat}/images/CL{cl_idx:02d}/F{f_idx:02d}.tif",
                    image_width=100,
                    image_height=100,
                    image_channels=3,
                    image_mode="RGB",
                    sample_category=SampleCategory.FRAME_IMAGE,
                    image_validity=ImageValidity.VALID,
                    evaluation_stratum=stratum,
                    dataset_metadata={"category": cat, "clip_id": clip},
                )
                gt = GroundTruthAnnotation(
                    sample_id=sid,
                    annotation_source=f"{cat}/ground_truth/CL{cl_idx:02d}/F{f_idx:02d}.json",
                    annotation_coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
                    annotation_validity=AnnotationValidity.VALID,
                    raw_corners_original=corners,
                    normalized_quad=DocumentQuad(corners=corners),
                )
                records.append(
                    AdapterRecord(
                        sample=sample,
                        ground_truth=gt,
                        population_scope=Midv500PopulationScope.COMPLETE.value,
                        group_or_cluster_id=clip,
                        included_in_evaluation=True,
                    )
                )
    return records


class TestConsolidatedCapabilities(unittest.TestCase):
    # --- D3: Worker isolation, timeout, recovery, timing, env capture ---
    def test_d3_defaults_and_env_capture(self) -> None:
        self.assertEqual(DEFAULT_TIMEOUT_SECONDS, 10.0)
        self.assertEqual(DEFAULT_WARMUP_RUNS, 3)
        self.assertEqual(DEFAULT_MEASUREMENT_REPETITIONS, 5)
        env = capture_runtime_environment()
        self.assertTrue(env.python_version)
        self.assertGreater(env.cpu_core_count, 0)
        self.assertTrue(env.opencv_version is not None and env.opencv_version.startswith("5.0.0"))

    def test_d3_killable_worker_timeout_and_recovery(self) -> None:
        ok1 = run_in_killable_worker(_worker_add, 42, timeout_seconds=5.0)
        self.assertTrue(ok1.succeeded)
        self.assertFalse(ok1.timed_out)
        self.assertEqual(ok1.value, 142)

        # Force real OS-level timeout termination on a 5-second sleep task.
        to = run_in_killable_worker(_worker_sleep, 5.0, timeout_seconds=0.35, grace_seconds=1.0)
        self.assertFalse(to.succeeded)
        self.assertTrue(to.timed_out)
        self.assertIsNotNone(to.error)
        self.assertEqual(to.error.code, "WORKER_TIMEOUT")

        # Worker error classification
        err_res = run_in_killable_worker(_worker_raise, "synthetic boom", timeout_seconds=5.0)
        self.assertFalse(err_res.succeeded)
        self.assertFalse(err_res.timed_out)
        self.assertEqual(err_res.error.code, "WORKER_EXCEPTION")

        # Immediate recovery with a fresh worker after timeout
        ok2 = run_in_killable_worker(_worker_add, 7, timeout_seconds=5.0)
        self.assertTrue(ok2.succeeded)
        self.assertEqual(ok2.value, 107)

    def test_d3_measure_with_warmups_and_validation(self) -> None:
        calls = 0

        def work() -> None:
            nonlocal calls
            calls += 1

        summary = measure_with_warmups(work, warmup_runs=3, measurement_repetitions=5)
        self.assertEqual(calls, 8)  # 3 warm-ups + 5 measured
        self.assertEqual(summary.warmup_runs, 3)
        self.assertEqual(summary.measurement_repetitions, 5)
        self.assertEqual(len(summary.samples_ms), 5)
        self.assertGreaterEqual(summary.max_ms, summary.median_ms)
        self.assertGreaterEqual(summary.median_ms, summary.min_ms)

        with self.assertRaises(ValueError):
            measure_with_warmups(work, warmup_runs=2, measurement_repetitions=5)

    # --- D4: RGB/RGBA conversion policy ---
    def test_d4_rgb_preserved_and_non_mutating(self) -> None:
        rgb = np.array([[[10, 20, 30], [200, 100, 50]]], dtype=np.uint8)
        res = convert_image_d4(rgb)
        np.testing.assert_array_equal(res.image_rgb, rgb)
        self.assertEqual(res.metadata.original_mode, "RGB")
        self.assertEqual(res.metadata.alpha_condition, "not_applicable")
        self.assertEqual(res.metadata.conversion_operation, "identity_rgb_preserved")
        self.assertEqual(res.metadata.resulting_mode, "RGB")
        # Mutating output must not mutate input
        res.image_rgb[0, 0, 0] = 255
        self.assertEqual(int(rgb[0, 0, 0]), 10)

    def test_d4_opaque_rgba_drops_alpha(self) -> None:
        rgba = np.array([[[12, 34, 56, 255], [200, 150, 100, 255]]], dtype=np.uint8)
        pil_img = Image.fromarray(rgba, mode="RGBA")
        res = convert_image_d4(pil_img)
        np.testing.assert_array_equal(res.image_rgb, rgba[:, :, :3])
        self.assertEqual(res.metadata.original_mode, "RGBA")
        self.assertEqual(res.metadata.alpha_condition, "all_opaque")
        self.assertEqual(res.metadata.conversion_operation, "drop_opaque_alpha")
        self.assertEqual(res.metadata.resulting_channels, 3)

    def test_d4_transparent_rgba_composites_onto_white(self) -> None:
        # Pixel 0: fully transparent black -> pure white (255, 255, 255)
        # Pixel 1: semi-transparent black (alpha=128) -> ~127
        # Pixel 2: opaque red -> (255, 0, 0)
        rgba = np.array(
            [[[0, 0, 0, 0], [0, 0, 0, 128], [255, 0, 0, 255]]],
            dtype=np.uint8,
        )
        res = convert_image_d4(rgba)
        np.testing.assert_array_equal(res.image_rgb[0, 0], [255, 255, 255])
        np.testing.assert_array_equal(res.image_rgb[0, 1], [127, 127, 127])
        np.testing.assert_array_equal(res.image_rgb[0, 2], [255, 0, 0])
        self.assertEqual(res.metadata.alpha_condition, "has_transparency")
        self.assertEqual(res.metadata.conversion_operation, "composite_white_background")

    def test_d4_unsupported_image_modes_raise_structured_error(self) -> None:
        for bad in [
            Image.new("L", (4, 4), 128),
            np.zeros((4, 4, 2), dtype=np.uint8),
            np.zeros((4, 4), dtype=np.uint8),
        ]:
            with self.assertRaises(ContractValidationError) as ctx:
                convert_image_d4(bad)
            self.assertEqual(ctx.exception.errors[0].code, "UNSUPPORTED_IMAGE_MODE_FOR_CONVERSION")

    # --- D5 (150 smoke) & D3 (500 timing) samplers ---
    def test_d5_smoke_subset_determinism_strata_clips_templates(self) -> None:
        records = _make_synthetic_midv500_full_inventory()
        s1 = select_midv500_smoke_subset(records, seed=42)
        s2 = select_midv500_smoke_subset(list(reversed(records)), seed=42)

        self.assertEqual(len(s1.selected_records), 150)
        self.assertEqual(len(s1.category_counts), 50)
        self.assertTrue(all(v == 3 for v in s1.category_counts.values()))
        self.assertEqual(set(s1.stratum_counts.keys()), {"in_bounds", "out_of_bounds"})
        self.assertNotIn("complete", s1.stratum_counts)
        self.assertEqual(s1.distinct_clip_count, 150)  # 3 distinct clips per each of 50 categories
        self.assertTrue(all(r.sample.sample_category != SampleCategory.TEMPLATE_ASSET for r in s1.selected_records))
        # Deterministic across input order
        self.assertEqual(
            [r.sample.sample_id for r in s1.selected_records],
            [r.sample.sample_id for r in s2.selected_records],
        )

    def test_d5_smoke_subset_reports_exact_conflicts(self) -> None:
        # Conflict 1: wrong number of categories (49 instead of 50)
        few_cats = _make_synthetic_midv500_full_inventory(num_categories=49)
        with self.assertRaises(ContractValidationError) as ctx1:
            select_midv500_smoke_subset(few_cats)
        self.assertEqual(ctx1.exception.errors[0].code, "SMOKE_CONSTRAINT_CONFLICT")

        # Conflict 2: single-stratum-only categories cannot satisfy dual-stratum representation
        one_stratum = _make_synthetic_midv500_full_inventory(force_single_stratum=True)
        with self.assertRaises(ContractValidationError) as ctx2:
            select_midv500_smoke_subset(one_stratum)
        self.assertEqual(ctx2.exception.errors[0].code, "SMOKE_CONSTRAINT_CONFLICT")

    def test_d3_timing_subset_500_deterministic_and_distinct_from_smoke(self) -> None:
        records = _make_synthetic_midv500_full_inventory(num_categories=50, clips_per_category=6, frames_per_clip=2)
        t1 = select_midv500_timing_subset(records, target_total=500, seed=99)
        t2 = select_midv500_timing_subset(list(reversed(records)), target_total=500, seed=99)

        self.assertEqual(t1.subset_purpose, "d3_preliminary_timing")
        self.assertEqual(len(t1.selected_records), 500)
        self.assertEqual(len(t1.category_counts), 50)
        self.assertTrue(all(v == 10 for v in t1.category_counts.values()))
        self.assertTrue(all(r.sample.sample_category != SampleCategory.TEMPLATE_ASSET for r in t1.selected_records))
        self.assertEqual(
            [r.sample.sample_id for r in t1.selected_records],
            [r.sample.sample_id for r in t2.selected_records],
        )

    # --- Reporting & Cluster-Aware Bootstrap CIs ---
    def test_reporting_bootstrap_ci_and_comparability_check(self) -> None:
        items = [
            ("c1", 0.90), ("c1", 0.92),
            ("c2", 0.80), ("c2", 0.82),
            ("c3", 0.70), ("c3", 0.74),
        ]
        ci1 = clustered_bootstrap_ci(items, value_fn=lambda x: x[1], cluster_fn=lambda x: x[0], n_resamples=300, seed=42)
        ci2 = clustered_bootstrap_ci(items, value_fn=lambda x: x[1], cluster_fn=lambda x: x[0], n_resamples=300, seed=42)
        self.assertEqual(ci1, ci2)
        self.assertIsNotNone(ci1.ci_low)
        self.assertLessEqual(ci1.ci_low, ci1.point_estimate)
        self.assertLessEqual(ci1.point_estimate, ci1.ci_high)

        single_ci = clustered_bootstrap_ci([("c1", 0.9)], value_fn=lambda x: x[1], cluster_fn=lambda x: x[0])
        self.assertIsNone(single_ci.ci_low)
        self.assertIsNotNone(single_ci.note)

        k1 = ComparabilityKey(DatasetId.MIDV500, "sha1", "in_bounds", "continuous_image_boundary", "1.0")
        k2 = ComparabilityKey(DatasetId.MIDV500, "sha2", "in_bounds", "continuous_image_boundary", "1.0")
        self.assertTrue(check_comparability(k1, k1).comparable)
        rep = check_comparability(k1, k2)
        self.assertFalse(rep.comparable)
        self.assertEqual(len(rep.mismatches), 1)

    # --- CLI end-to-end synthetic dry-run & D7 licensing gate block ---
    def test_cli_synthetic_dry_run_and_d7_gate(self) -> None:
        cli = Path(__file__).resolve().parents[2] / "scripts" / "benchmark" / "run_benchmark.py"
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "run_out"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(cli),
                    "--mode", "dry-run-synthetic",
                    "--output-dir", str(out_dir),
                    "--experiment-id", "test_cli_001",
                    "--seed", "42",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            rec = json.loads((out_dir / "experiment_record.json").read_text(encoding="utf-8"))
            self.assertEqual(rec["metadata"]["experiment_id"], "test_cli_001")
            self.assertIsNone(rec["cross_dataset_pooled_metrics"])
            self.assertEqual(set(rec["aggregated_by_dataset"].keys()), {"midv500", "mendeley_x3nm4cxr83_3"})

            with (out_dir / "sample_results.csv").open(encoding="utf-8") as f:
                s_rows = list(csv.DictReader(f))
            self.assertEqual(len(s_rows), 10)  # 5 synthetic MIDV-500 + 5 synthetic Mendeley

            with (out_dir / "summary_metrics.csv").open(encoding="utf-8") as f:
                m_rows = list(csv.DictReader(f))
            self.assertTrue(len(m_rows) >= 6)

            # Real-dataset mode MUST be blocked without D7 clearance.
            blocked = subprocess.run(
                [sys.executable, str(cli), "--mode", "real-dataset", "--output-dir", str(out_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(blocked.returncode, 2)
            err_payload = json.loads(blocked.stderr)
            self.assertEqual(err_payload["error"]["code"], "D7_LICENSING_GATE_BLOCKED")


if __name__ == "__main__":
    unittest.main()
