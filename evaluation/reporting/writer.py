"""Deterministic JSON/CSV benchmark reporting, comparability guards, and cluster CIs.

Preserves existing denominator/aggregation policies and NEVER emits cross-dataset
pooled headline averages.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from evaluation.contracts import ComparabilityKey, EvaluationResult, ResultMetadata
from evaluation.metrics import resolve_effective_iou
from evaluation.pipelines import PipelineRunOutput

from .bootstrap import BootstrapCIResult, clustered_bootstrap_ci


@dataclass(frozen=True)
class ComparabilityReport:
    """Result of comparing two experiment comparability keys."""

    comparable: bool
    mismatches: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"comparable": self.comparable, "mismatches": list(self.mismatches)}


def check_comparability(key_a: ComparabilityKey, key_b: ComparabilityKey) -> ComparabilityReport:
    """Verify two runs share matching dataset, manifest hash, stratum, coordinate, and metric versions."""
    mismatches: list[str] = []
    for field_name in (
        "dataset_id",
        "manifest_sha256",
        "evaluation_scope_or_stratum",
        "coordinate_convention",
        "metric_spec_version",
    ):
        va = getattr(key_a, field_name)
        vb = getattr(key_b, field_name)
        if va != vb:
            mismatches.append(f"{field_name}: {va!r} != {vb!r}")
    return ComparabilityReport(comparable=len(mismatches) == 0, mismatches=tuple(mismatches))


def _compute_iou_cis(
    results: tuple[EvaluationResult, ...],
    cluster_map: Mapping[str, str] | None,
    n_resamples: int,
    seed: int,
) -> dict[str, dict[str, Any]]:
    by_ds: dict[str, list[EvaluationResult]] = defaultdict(list)
    for r in results:
        if resolve_effective_iou(r) is not None:
            by_ds[r.dataset_id.value].append(r)

    def _cluster_of(res: EvaluationResult) -> str:
        if cluster_map and res.sample_id in cluster_map:
            return cluster_map[res.sample_id]
        return res.sample_id

    out: dict[str, dict[str, Any]] = {}
    for ds_key in sorted(by_ds.keys()):
        ds_items = by_ds[ds_key]
        pop_ci: BootstrapCIResult = clustered_bootstrap_ci(
            ds_items,
            value_fn=lambda r: float(resolve_effective_iou(r) or 0.0),
            cluster_fn=_cluster_of,
            n_resamples=n_resamples,
            seed=seed,
        )
        by_stratum: dict[str, list[EvaluationResult]] = defaultdict(list)
        for r in ds_items:
            by_stratum[r.evaluation_stratum].append(r)

        strata_cis = {
            st: clustered_bootstrap_ci(
                by_stratum[st],
                value_fn=lambda r: float(resolve_effective_iou(r) or 0.0),
                cluster_fn=_cluster_of,
                n_resamples=n_resamples,
                seed=seed,
            ).to_dict()
            for st in sorted(by_stratum.keys())
        }
        out[ds_key] = {
            "population_iou_ci": pop_ci.to_dict(),
            "strata_iou_ci": strata_cis,
        }
    return out


def write_experiment_report(
    output_dir: Path,
    run_output: PipelineRunOutput,
    metadata: ResultMetadata,
    *,
    cluster_map: Mapping[str, str] | None = None,
    bootstrap_resamples: int = 200,
    bootstrap_seed: int = 42,
) -> dict[str, Path]:
    """Write deterministic JSON and CSV benchmark report artifacts.

    Outputs:
      - `experiment_record.json` (metadata, manifest hash, per-dataset/stratum metrics, cluster CIs)
      - `sample_results.csv` (one row per sample, incl. excluded & failure outcomes)
      - `summary_metrics.csv` (one row per dataset population / stratum; zero cross-dataset pooling)
    """
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    cis = _compute_iou_cis(run_output.results, cluster_map, bootstrap_resamples, bootstrap_seed)

    experiment_record = {
        "schema_version": "1.0",
        "metadata": metadata.to_dict(),
        "manifest_sha256": run_output.manifest_sha256,
        "total_samples_seen": run_output.total_samples_seen,
        "valid_gt_count": run_output.valid_gt_count,
        "excluded_or_gt_invalid_count": run_output.excluded_or_gt_invalid_count,
        "aggregated_by_dataset": {
            k: v.to_dict() for k, v in sorted(run_output.aggregated_by_dataset.items())
        },
        "cluster_bootstrap_iou_ci": cis,
        "cross_dataset_pooled_metrics": None,  # Explicitly prohibited by protocol.
    }

    json_path = out_path / "experiment_record.json"
    with json_path.open("w", encoding="utf-8") as f:
        json.dump(experiment_record, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")

    sample_csv_path = out_path / "sample_results.csv"
    sample_fields = [
        "dataset_id",
        "sample_id",
        "evaluation_stratum",
        "outcome",
        "denominator_membership",
        "iou_score",
        "mean_normalized_corner_error",
        "max_normalized_corner_error",
        "error_code",
        "notes",
    ]
    with sample_csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=sample_fields)
        writer.writeheader()
        for r in run_output.results:
            writer.writerow(
                {
                    "dataset_id": r.dataset_id.value,
                    "sample_id": r.sample_id,
                    "evaluation_stratum": r.evaluation_stratum,
                    "outcome": r.outcome.value,
                    "denominator_membership": r.denominator_membership.value,
                    "iou_score": "" if r.iou_score is None else r.iou_score,
                    "mean_normalized_corner_error": (
                        "" if r.mean_normalized_corner_error is None else r.mean_normalized_corner_error
                    ),
                    "max_normalized_corner_error": (
                        "" if r.max_normalized_corner_error is None else r.max_normalized_corner_error
                    ),
                    "error_code": r.error.code if r.error is not None else "",
                    "notes": r.notes or "",
                }
            )

    summary_csv_path = out_path / "summary_metrics.csv"
    summary_fields = [
        "dataset_id",
        "scope_type",
        "scope_name",
        "total_records",
        "valid_gt_denominator",
        "excluded_or_gt_invalid_count",
        "successful_evaluation_count",
        "failure_count",
        "iou_mean",
        "iou_median",
        "acc_at_0_75",
        "acc_at_0_85",
        "acc_at_0_90",
        "nce_matched_count",
        "nce_coverage_rate",
        "iou_ci_low",
        "iou_ci_high",
        "iou_ci_clusters",
    ]
    with summary_csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=summary_fields)
        writer.writeheader()
        for ds_key in sorted(run_output.aggregated_by_dataset.keys()):
            ds_agg = run_output.aggregated_by_dataset[ds_key]
            ds_ci = cis.get(ds_key, {})

            def _write_row(scope_type: str, scope_name: str, bucket: Any, ci_dict: dict[str, Any]) -> None:
                writer.writerow(
                    {
                        "dataset_id": ds_key,
                        "scope_type": scope_type,
                        "scope_name": scope_name,
                        "total_records": bucket.total_records,
                        "valid_gt_denominator": bucket.valid_gt_denominator,
                        "excluded_or_gt_invalid_count": bucket.excluded_or_gt_invalid_count,
                        "successful_evaluation_count": bucket.successful_evaluation_count,
                        "failure_count": bucket.failure_count,
                        "iou_mean": bucket.iou_stats.mean,
                        "iou_median": bucket.iou_stats.median,
                        "acc_at_0_75": bucket.accuracy_thresholds.acc_at_0_75,
                        "acc_at_0_85": bucket.accuracy_thresholds.acc_at_0_85,
                        "acc_at_0_90": bucket.accuracy_thresholds.acc_at_0_90,
                        "nce_matched_count": bucket.corner_error_stats.matched_count,
                        "nce_coverage_rate": bucket.corner_error_stats.coverage_rate,
                        "iou_ci_low": "" if ci_dict.get("ci_low") is None else ci_dict["ci_low"],
                        "iou_ci_high": "" if ci_dict.get("ci_high") is None else ci_dict["ci_high"],
                        "iou_ci_clusters": ci_dict.get("n_clusters", 0),
                    }
                )

            _write_row(
                "population",
                "dataset_population",
                ds_agg.population_summary,
                ds_ci.get("population_iou_ci", {}),
            )
            for st_key in sorted(ds_agg.strata.keys()):
                _write_row(
                    "stratum",
                    st_key,
                    ds_agg.strata[st_key],
                    ds_ci.get("strata_iou_ci", {}).get(st_key, {}),
                )

    return {
        "experiment_record_json": json_path,
        "sample_results_csv": sample_csv_path,
        "summary_metrics_csv": summary_csv_path,
    }
