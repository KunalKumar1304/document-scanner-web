#!/usr/bin/env python3
"""Thin deterministic benchmark CLI wrapper supporting synthetic end-to-end dry-run.

Real-dataset benchmark execution remains gated by D7 licensing clearance.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Ensure project root is importable when invoked as a script.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.adapters import MendeleyAdapter, Midv500Adapter, build_manifest
from evaluation.benchmarks import (
    DEFAULT_MEASUREMENT_REPETITIONS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_WARMUP_RUNS,
    capture_runtime_environment,
    validate_licensing_evidence_file,
)
from evaluation.contracts import (
    ContractValidationError,
    DetectionPrediction,
    DocumentQuad,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationConfig,
    EvaluationError,
    EvaluationSample,
    ReproducibilityInfo,
    ResultMetadata,
)
from evaluation.pipelines import PredictionProvider, run_evaluation_pipeline
from evaluation.reporting import write_experiment_report
from evaluation.taxonomy import DatasetId


class _SyntheticDryRunProvider(PredictionProvider):
    """Deterministic stub provider used strictly for synthetic CLI dry-run verification."""

    _QUAD_MAP = {
        "midv500:01_syn_id:CA/CA01_01": (
            (10.0, 20.0),
            (90.0, 20.0),
            (90.0, 180.0),
            (10.0, 180.0),
        ),
        "midv500:01_syn_id:CS/CS01_01": (
            (-15.0, 20.0),
            (90.0, 20.0),
            (90.0, 180.0),
            (-10.0, 180.0),
        ),
        "men_001": ((10.0, 10.0), (90.0, 10.0), (90.0, 70.0), (10.0, 70.0)),
        "men_002": ((60.0, 10.0), (60.0, 90.0), (20.0, 90.0), (20.0, 10.0)),
    }

    @property
    def pipeline_id(self) -> str:
        return "synthetic_dry_run_stub"

    @property
    def pipeline_version(self) -> str:
        return "1.0.0"

    def predict(self, sample: EvaluationSample) -> DetectionPrediction:
        if sample.sample_id not in self._QUAD_MAP:
            return DetectionPrediction(
                sample_id=sample.sample_id, pipeline_id=self.pipeline_id, detected=False
            )
        return DetectionPrediction(
            sample_id=sample.sample_id,
            pipeline_id=self.pipeline_id,
            detected=True,
            predicted_quad=DocumentQuad(corners=self._QUAD_MAP[sample.sample_id]),
            confidence=1.0,
        )


def _emit_error(
    code: str, message: str, category: ErrorCategory = ErrorCategory.CONFIGURATION
) -> int:
    err = EvaluationError(
        category=category,
        code=code,
        message=message,
        recoverability=ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL,
    )
    print(json.dumps({"error": err.to_dict()}, indent=2), file=sys.stderr)
    return 2


def _parse_non_empty_path(raw: str) -> Path:
    if not raw or not raw.strip():
        raise argparse.ArgumentTypeError("Directory path must not be empty.")
    if "\x00" in raw:
        raise argparse.ArgumentTypeError("Directory path must not contain null bytes.")
    return Path(raw)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Document Scanner App V2 — Evaluation Benchmark CLI"
    )
    parser.add_argument(
        "--mode",
        choices=("dry-run-synthetic", "synthetic-stage-benchmark", "real-dataset"),
        required=True,
        help="Execution mode. Real-dataset execution is gated by D7 licensing clearance.",
    )
    parser.add_argument(
        "--output-dir",
        type=_parse_non_empty_path,
        required=True,
        help="Output directory for deterministic experiment JSON/CSV/MD reports.",
    )
    parser.add_argument(
        "--benchmark-dir",
        type=_parse_non_empty_path,
        default=None,
        help="Optional explicit stage benchmark output dir.",
    )
    parser.add_argument(
        "--evaluation-dir",
        type=_parse_non_empty_path,
        default=None,
        help="Optional explicit synthetic evaluation output dir.",
    )
    parser.add_argument(
        "--experiment-id",
        default="dryrun_synthetic_001",
        help="Unique experiment identifier.",
    )
    parser.add_argument(
        "--bootstrap-resamples",
        type=int,
        default=200,
        help="Cluster-aware bootstrap resample count.",
    )
    parser.add_argument(
        "--warmup-runs",
        type=int,
        default=DEFAULT_WARMUP_RUNS,
        help="Warm-up iterations before measured repetitions.",
    )
    parser.add_argument(
        "--repetitions",
        type=int,
        default=DEFAULT_MEASUREMENT_REPETITIONS,
        help="Measured repetitions per stage.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Deterministic seed for sampling/bootstrap.",
    )
    parser.add_argument(
        "--licensing-evidence",
        type=Path,
        default=None,
        help="Path to structured D7 licensing evidence JSON artifact (required for real-dataset mode).",
    )
    parser.add_argument(
        "--licensing-root",
        type=Path,
        default=None,
        help="Optional root directory for verifying SHA-256 hashes listed in the licensing evidence manifest.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.bootstrap_resamples < 1:
        return _emit_error(
            "INVALID_BOOTSTRAP_RESAMPLES", "--bootstrap-resamples must be >= 1."
        )
    if args.seed < 0:
        return _emit_error("INVALID_SEED", "--seed must be >= 0.")
    if args.warmup_runs < DEFAULT_WARMUP_RUNS:
        return _emit_error(
            "INVALID_WARMUP_RUNS",
            f"--warmup-runs must be >= {DEFAULT_WARMUP_RUNS}.",
        )
    if args.repetitions < 1:
        return _emit_error("INVALID_REPETITIONS", "--repetitions must be >= 1.")

    if args.mode == "synthetic-stage-benchmark":
        from scripts.benchmark.stage_benchmark import run_synthetic_stage_benchmark

        bench_dir = args.benchmark_dir or (args.output_dir / "benchmarks")
        eval_dir = args.evaluation_dir or (args.output_dir / "evaluation")
        exp_id = (
            "phase7_stage4_synthetic_001"
            if args.experiment_id == "dryrun_synthetic_001"
            else args.experiment_id
        )
        try:
            artifacts = run_synthetic_stage_benchmark(
                benchmark_dir=bench_dir,
                evaluation_dir=eval_dir,
                experiment_id=exp_id,
                warmup_runs=args.warmup_runs,
                repetitions=args.repetitions,
                seed=args.seed,
                bootstrap_resamples=args.bootstrap_resamples,
            )
        except (
            ValueError,
            TypeError,
            OSError,
            RuntimeError,
            AssertionError,
            ContractValidationError,
        ) as exc:
            return _emit_error(
                "SYNTHETIC_BENCHMARK_FAILED", f"{type(exc).__name__}: {exc}"
            )
        print(
            json.dumps(
                {
                    "status": "ok",
                    "mode": args.mode,
                    "experiment_id": exp_id,
                    "synthetic_only": True,
                    "detector_is_provisional": True,
                    "real_dataset_authorized": False,
                    "artifacts": artifacts,
                },
                indent=2,
            )
        )
        return 0

    if args.mode == "real-dataset":
        if args.licensing_evidence is None:
            return _emit_error(
                "D7_LICENSING_GATE_BLOCKED",
                "Real-dataset benchmark execution is blocked: --licensing-evidence <path.json> is required.",
                category=ErrorCategory.LICENSING_GATE,
            )
        lic_report = validate_licensing_evidence_file(
            args.licensing_evidence,
            file_root=args.licensing_root,
        )
        if not lic_report.structurally_valid:
            print(
                json.dumps(
                    {
                        "error": {
                            "category": ErrorCategory.LICENSING_GATE.value,
                            "code": "D7_LICENSING_EVIDENCE_INVALID",
                            "message": "Supplied licensing evidence artifact failed structural or hash validation.",
                            "recoverability": ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL.value,
                            "context": lic_report.to_dict(),
                        }
                    },
                    indent=2,
                ),
                file=sys.stderr,
            )
            return 2
        if not lic_report.permits_intended_operation:
            print(
                json.dumps(
                    {
                        "error": {
                            "category": ErrorCategory.LICENSING_GATE.value,
                            "code": "D7_LICENSING_GATE_BLOCKED",
                            "message": (
                                "Licensing evidence is structurally valid but does NOT clear the dataset "
                                "for execution (verification_status must be 'independently_verified' and "
                                "intended_operation_decision must be 'permitted')."
                            ),
                            "recoverability": ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL.value,
                            "context": lic_report.to_dict(),
                        }
                    },
                    indent=2,
                ),
                file=sys.stderr,
            )
            return 2
        # Hard execution safeguard: real-dataset execution remains disabled regardless of evidence supplied.
        return _emit_error(
            "REAL_DATASET_RUNNER_NOT_AUTHORIZED",
            "Real-dataset benchmark execution is intentionally disabled even when valid licensing evidence is supplied.",
            category=ErrorCategory.LICENSING_GATE,
        )

    fx_root = _PROJECT_ROOT / "evaluation" / "tests" / "fixtures"
    midv_root = fx_root / "midv500"
    men_root = fx_root / "mendeley"
    men_ledger = men_root / "ledger.json"

    if not midv_root.is_dir() or not men_ledger.is_file():
        return _emit_error(
            "MISSING_SYNTHETIC_FIXTURES",
            f"Synthetic fixtures not found under {fx_root}.",
        )

    midv_records = Midv500Adapter(midv_root).load_records()
    men_records = MendeleyAdapter(men_root, men_ledger).load_records()
    midv_manifest = build_manifest(midv_records, dataset_id=DatasetId.MIDV500)

    config = EvaluationConfig(
        coordinate_convention="continuous_image_boundary",
        metric_spec_version="1.0",
        rgba_policy="opaque_drop_alpha_transparent_white_composite",
        timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
        warmup_runs=DEFAULT_WARMUP_RUNS,
        measurement_repetitions=DEFAULT_MEASUREMENT_REPETITIONS,
        algorithm_parameters={"mode": "dry-run-synthetic", "seed": args.seed},
    )

    all_records = list(midv_records) + list(men_records)
    cluster_map = {
        r.sample.sample_id: (r.group_or_cluster_id or r.sample.sample_id)
        for r in all_records
    }
    provider = _SyntheticDryRunProvider()
    run_out = run_evaluation_pipeline(
        all_records,
        provider,
        config,
        manifest_sha256=midv_manifest.manifest_sha256,
    )

    env = capture_runtime_environment()
    metadata = ResultMetadata(
        experiment_id=args.experiment_id,
        dataset_id=DatasetId.MIDV500,
        pipeline_id=provider.pipeline_id,
        pipeline_version=provider.pipeline_version,
        start_timestamp_utc=run_out.start_timestamp_utc,
        end_timestamp_utc=run_out.end_timestamp_utc,
        duration_seconds=0.0,
        runtime_environment=env,
        evaluation_config=config,
        reproducibility=ReproducibilityInfo(
            manifest_version=midv_manifest.manifest_version,
            manifest_sha256=midv_manifest.manifest_sha256,
            random_seeds={"bootstrap": args.seed},
            notes="Synthetic fixture dry-run only; no real datasets accessed.",
        ),
        licensing_status="SYNTHETIC_FIXTURES_ONLY",
    )

    artifacts = write_experiment_report(
        output_dir=args.output_dir,
        run_output=run_out,
        metadata=metadata,
        cluster_map=cluster_map,
        bootstrap_resamples=args.bootstrap_resamples,
        bootstrap_seed=args.seed,
    )
    print(
        json.dumps(
            {
                "status": "ok",
                "mode": args.mode,
                "experiment_id": args.experiment_id,
                "total_samples_seen": run_out.total_samples_seen,
                "valid_gt_count": run_out.valid_gt_count,
                "excluded_or_gt_invalid_count": run_out.excluded_or_gt_invalid_count,
                "artifacts": {k: str(v) for k, v in sorted(artifacts.items())},
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
