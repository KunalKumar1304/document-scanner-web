"""Phase 7 Stage 4 stage-level benchmark and reporting tests (F98, F109, F110).

Strictly uses synthetic fixtures and temporary output directories.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_ROOT = _REPO_ROOT / "backend"
for _p in (str(_REPO_ROOT), str(_BACKEND_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from scripts.benchmark.stage_benchmark import (  # noqa: E402
    DEFAULT_PROVISIONAL_PIPELINE_ID,
    DEFAULT_PROVISIONAL_PIPELINE_VERSION,
    SYNTHETIC_DATASET_ID,
    generate_synthetic_fixture_dataset,
    run_synthetic_stage_benchmark,
)

CLI_PATH = _REPO_ROOT / "scripts" / "benchmark" / "run_benchmark.py"


def test_stage_level_benchmarks_and_reports_f98_f109_f110(tmp_path: Path) -> None:
    """F98/F109/F110: Generate verified JSON, CSV, and Markdown Stage 4 artifacts."""
    bench_dir = tmp_path / "results" / "benchmarks"
    eval_dir = tmp_path / "results" / "evaluation"

    artifacts = run_synthetic_stage_benchmark(
        benchmark_dir=bench_dir,
        evaluation_dir=eval_dir,
        experiment_id="pytest_stage4_synthetic",
        warmup_runs=3,
        repetitions=4,
        seed=42,
        bootstrap_resamples=25,
    )

    bench_json = json.loads(
        Path(artifacts["benchmark_report_json"]).read_text(encoding="utf-8")
    )
    eval_json = json.loads(
        Path(artifacts["evaluation_summary_json"]).read_text(encoding="utf-8")
    )
    exp_json = json.loads(
        Path(artifacts["experiment_record_json"]).read_text(encoding="utf-8")
    )
    manifest_json = json.loads(
        Path(artifacts["manifest_json"]).read_text(encoding="utf-8")
    )
    bench_md = Path(artifacts["benchmark_report_md"]).read_text(encoding="utf-8")
    eval_md = Path(artifacts["evaluation_report_md"]).read_text(encoding="utf-8")

    # M-S4-02: Mandatory governance & non-MIDV-500 synthetic provenance across JSONs.
    for payload in (bench_json, eval_json, exp_json):
        assert payload["dataset_id"] == SYNTHETIC_DATASET_ID
        assert payload["synthetic_only"] is True
        assert payload["real_dataset_authorized"] is False
        assert payload["detector_is_provisional"] is True
        assert payload["pipeline_id"] == DEFAULT_PROVISIONAL_PIPELINE_ID
        assert payload["pipeline_version"] == DEFAULT_PROVISIONAL_PIPELINE_VERSION
        assert payload["blk_p6_01_status"] == "OPEN"
        assert payload["m2_licensing_status"] == "UNVERIFIED"
        assert payload["blocked_real_datasets"] == ["midv500", "mendeley"]
        assert payload["missing_data"]["real_dataset_iou"] is None
        assert len(payload["manifest_sha256"]) == 64

    assert manifest_json["dataset_id"] == SYNTHETIC_DATASET_ID
    assert manifest_json["synthetic_only"] is True
    assert manifest_json["detector_is_provisional"] is True
    assert manifest_json["pipeline_id"] == DEFAULT_PROVISIONAL_PIPELINE_ID
    assert manifest_json["pipeline_version"] == DEFAULT_PROVISIONAL_PIPELINE_VERSION
    assert "midv500" not in exp_json["aggregated_by_dataset"]
    assert SYNTHETIC_DATASET_ID in exp_json["aggregated_by_dataset"]
    assert exp_json["metadata"]["dataset_id"] == SYNTHETIC_DATASET_ID

    # L-S4-04: Per-sample provenance records carry pipeline identity & synthetic flags.
    for entry in eval_json["per_sample"]:
        assert entry["dataset_id"] == SYNTHETIC_DATASET_ID
        assert entry["pipeline_id"] == DEFAULT_PROVISIONAL_PIPELINE_ID
        assert entry["pipeline_version"] == DEFAULT_PROVISIONAL_PIPELINE_VERSION
        assert entry["synthetic_only"] is True
        assert entry["detector_is_provisional"] is True

    # L-S4-03: Exact Markdown metadata checks (no loose fallback).
    for md_text in (bench_md, eval_md):
        assert f"- **dataset_id:** `{SYNTHETIC_DATASET_ID}`" in md_text
        assert "- **synthetic_only:** `true`" in md_text
        assert "- **detector_is_provisional:** `true`" in md_text
        assert "- **real_dataset_authorized:** `false`" in md_text
        assert "- **BLK-P6-01:** `OPEN`" in md_text
        assert "- **MIDV-500 M2:** `UNVERIFIED`" in md_text
        assert bench_json["manifest_sha256"] in md_text

    # L-S4-01 & L-S4-02: Methodology notes, input shapes, warm-ups/reps, rot alignment.
    assert (
        "NOT be interpreted as statistically robust" in bench_json["statistical_notes"]
    )
    assert "tracemalloc" in bench_json["methodology_notes"]["python_heap_memory"]
    assert "15.625 ms" in bench_json["methodology_notes"]["cpu_timing"]
    assert "Input Shape" in bench_md
    assert "Warm-ups / Reps" in bench_md
    assert "Process Peak RSS" in bench_md
    assert "Measurement Methodology & Caveats" in bench_md
    assert "rotation_deg=0.0" in bench_json["methodology_notes"]["rotation_alignment"]

    stages_by_name = {s["stage_name"]: s for s in bench_json["stages"]}
    for expected_stage in (
        "detect",
        "warp_preview",
        "warp_full_res",
        "enhance_custom",
        "export_jpeg",
        "export_png",
        "export_pdf",
        "end_to_end_pipeline",
    ):
        assert expected_stage in stages_by_name

    assert "rot=0.0" in stages_by_name["warp_full_res"]["operation_detail"]
    assert "rot=0.0" in stages_by_name["end_to_end_pipeline"]["operation_detail"]

    # M-S4-01 & L-S4-01: Verify stage invariants, RSS availability/status, & parity.
    for stage in bench_json["stages"]:
        assert stage["warmup_runs"] == 3
        assert stage["measurement_repetitions"] == 4
        wall = stage["wall_ms"]
        assert 0.0 <= wall["min_ms"] <= wall["median_ms"] <= wall["p95_ms"]
        assert wall["p95_ms"] <= wall["max_ms"] + 1e-9
        mem = stage["memory_and_cpu"]
        assert mem["cpu_median_ms"] >= 0.0
        assert mem["tracemalloc_peak_bytes"] > 0
        assert isinstance(mem["rss_status"], str) and mem["rss_status"]
        if os.name == "nt":
            if mem["rss_status"] == "available":
                assert mem["process_rss_bytes"] > 0
                assert mem["process_peak_rss_bytes"] >= mem["process_rss_bytes"]
            else:
                assert mem["rss_status"].startswith("unavailable:")
        if stage["stage_name"] == "end_to_end_pipeline":
            assert wall["median_ms"] < 5000.0

    # Cross-check benchmark_report.json <-> stage_timings.csv <-> benchmark_report.md.
    with Path(artifacts["stage_timings_csv"]).open(encoding="utf-8") as f:
        bench_rows = list(csv.DictReader(f))
    assert len(bench_rows) == len(bench_json["stages"])
    for row in bench_rows:
        st = stages_by_name[row["stage_name"]]
        assert row["synthetic_only"] == "true"
        assert row["detector_is_provisional"] == "true"
        assert row["pipeline_id"] == DEFAULT_PROVISIONAL_PIPELINE_ID
        assert row["pipeline_version"] == DEFAULT_PROVISIONAL_PIPELINE_VERSION
        assert row["warmup_runs"] == str(st["warmup_runs"])
        assert row["measurement_repetitions"] == str(st["measurement_repetitions"])
        assert row["input_shape"] == "x".join(str(x) for x in st["input_shape"])
        assert float(row["median_ms"]) == pytest.approx(
            round(st["wall_ms"]["median_ms"], 4), abs=1e-4
        )
        assert float(row["p95_ms"]) == pytest.approx(
            round(st["wall_ms"]["p95_ms"], 4), abs=1e-4
        )
        assert float(row["cpu_median_ms"]) == pytest.approx(
            round(st["memory_and_cpu"]["cpu_median_ms"], 4), abs=1e-4
        )
        assert (
            int(row["tracemalloc_peak_bytes"])
            == st["memory_and_cpu"]["tracemalloc_peak_bytes"]
        )
        assert row["rss_status"] == st["memory_and_cpu"]["rss_status"]
        assert f"{st['wall_ms']['median_ms']:.3f}" in bench_md
        assert f"{st['wall_ms']['p95_ms']:.3f}" in bench_md

    # Cross-check evaluation_summary.json <-> summary/sample CSV artifacts.
    with Path(artifacts["summary_metrics_csv"]).open(encoding="utf-8") as f:
        summary_rows = list(csv.DictReader(f))
    pop_row = next(r for r in summary_rows if r["scope_type"] == "population")
    assert pop_row["dataset_id"] == SYNTHETIC_DATASET_ID
    assert pop_row["synthetic_only"] == "true"
    assert pop_row["detector_is_provisional"] == "true"
    assert pop_row["real_dataset_authorized"] == "false"
    assert pop_row["pipeline_id"] == DEFAULT_PROVISIONAL_PIPELINE_ID
    assert pop_row["pipeline_version"] == DEFAULT_PROVISIONAL_PIPELINE_VERSION
    assert float(pop_row["iou_mean"]) == pytest.approx(
        eval_json["synthetic_metrics"]["mean_iou"], abs=1e-5
    )
    assert float(pop_row["iou_median"]) == pytest.approx(
        eval_json["synthetic_metrics"]["median_iou"], abs=1e-5
    )
    assert float(pop_row["acc_at_0_85"]) == pytest.approx(
        eval_json["synthetic_metrics"]["acc_at_0_85"], abs=1e-6
    )
    assert f"{eval_json['synthetic_metrics']['mean_iou']:.4f}" in eval_md

    with Path(artifacts["sample_results_csv"]).open(encoding="utf-8") as f:
        sample_rows = list(csv.DictReader(f))
    assert len(sample_rows) == len(eval_json["per_sample"])
    by_id = {p["sample_id"]: p for p in eval_json["per_sample"]}
    for srow in sample_rows:
        assert srow["dataset_id"] == SYNTHETIC_DATASET_ID
        assert srow["synthetic_only"] == "true"
        assert srow["detector_is_provisional"] == "true"
        assert srow["pipeline_id"] == DEFAULT_PROVISIONAL_PIPELINE_ID
        assert srow["pipeline_version"] == DEFAULT_PROVISIONAL_PIPELINE_VERSION
        assert float(srow["iou_score"]) == pytest.approx(
            by_id[srow["sample_id"]]["iou_score"], abs=1e-9
        )


def test_synthetic_manifest_determinism_and_input_validation(tmp_path: Path) -> None:
    """F109/F110: Identical seed -> identical SHA-256; invalid configs rejected."""
    _, sha_a, _ = generate_synthetic_fixture_dataset(tmp_path / "fx_a", seed=123)
    _, sha_b, _ = generate_synthetic_fixture_dataset(tmp_path / "fx_b", seed=123)
    assert sha_a == sha_b

    for bad_path in ("", "   "):
        with pytest.raises(ValueError, match="non-empty directory path"):
            run_synthetic_stage_benchmark(
                benchmark_dir=bad_path,
                evaluation_dir=tmp_path / "e",
            )

    file_path = tmp_path / "not_a_dir.txt"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="non-directory file"):
        run_synthetic_stage_benchmark(
            benchmark_dir=file_path,
            evaluation_dir=tmp_path / "e",
        )

    with pytest.raises(ValueError, match="warmup_runs"):
        run_synthetic_stage_benchmark(
            benchmark_dir=tmp_path / "b",
            evaluation_dir=tmp_path / "e",
            warmup_runs=1,
        )
    with pytest.raises(ValueError, match="repetitions"):
        run_synthetic_stage_benchmark(
            benchmark_dir=tmp_path / "b",
            evaluation_dir=tmp_path / "e",
            repetitions=0,
        )
    with pytest.raises(ValueError, match="seed"):
        run_synthetic_stage_benchmark(
            benchmark_dir=tmp_path / "b",
            evaluation_dir=tmp_path / "e",
            seed=-5,
        )


def test_cli_synthetic_stage_benchmark_and_real_dataset_still_blocked(
    tmp_path: Path,
) -> None:
    """CLI supports synthetic-stage-benchmark while keeping real-dataset gated."""
    out_dir = tmp_path / "cli_out"
    proc = subprocess.run(
        [
            sys.executable,
            str(CLI_PATH),
            "--mode",
            "synthetic-stage-benchmark",
            "--output-dir",
            str(out_dir),
            "--warmup-runs",
            "3",
            "--repetitions",
            "2",
            "--bootstrap-resamples",
            "10",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    stdout_doc = json.loads(proc.stdout)
    assert stdout_doc["status"] == "ok"
    assert stdout_doc["synthetic_only"] is True
    assert stdout_doc["detector_is_provisional"] is True
    assert stdout_doc["real_dataset_authorized"] is False
    assert Path(stdout_doc["artifacts"]["benchmark_report_json"]).is_file()
    assert Path(stdout_doc["artifacts"]["evaluation_summary_json"]).is_file()

    # Empty CLI path exits 2 (argparse error).
    empty_proc = subprocess.run(
        [
            sys.executable,
            str(CLI_PATH),
            "--mode",
            "synthetic-stage-benchmark",
            "--output-dir",
            "",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert empty_proc.returncode == 2

    # Invalid warmup arg rejected consistently even on dry-run-synthetic.
    bad_dry = subprocess.run(
        [
            sys.executable,
            str(CLI_PATH),
            "--mode",
            "dry-run-synthetic",
            "--output-dir",
            str(out_dir),
            "--warmup-runs",
            "1",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_dry.returncode == 2
    assert json.loads(bad_dry.stderr)["error"]["code"] == "INVALID_WARMUP_RUNS"

    # Real-dataset remains blocked.
    real_proc = subprocess.run(
        [
            sys.executable,
            str(CLI_PATH),
            "--mode",
            "real-dataset",
            "--output-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert real_proc.returncode == 2
    assert json.loads(real_proc.stderr)["error"]["code"] == "D7_LICENSING_GATE_BLOCKED"
