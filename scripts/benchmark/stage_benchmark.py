"""Phase 7 Stage 4 synthetic regression, stage benchmark, and report utilities.

Covers SRS v1.3 F98, F108, F109, and F110 under synthetic-only governance:
- Strictly synthetic fixtures generated deterministically from a versioned spec.
- Hard-enforced provenance tags (`synthetic_only: true`,
  `detector_is_provisional: true`, `real_dataset_authorized: false`,
  `blk_p6_01_status: "OPEN"`, `m2_licensing_status: "UNVERIFIED"`).
- Reuses `evaluation.benchmarks.measure_with_warmups`,
  `evaluation.benchmarks.capture_runtime_environment`,
  `evaluation.pipelines.BackendDetectorProvider`, `run_evaluation_pipeline`, and
  `evaluation.reporting.write_experiment_report` without modifying closed modules.
- Re-tags Stage 4 emitted evaluation artifacts with `SYNTHETIC_DATASET_ID`
  (`"synthetic_phase7_stage4"`) and explicit provenance columns/fields so no
  output can be mistaken for real MIDV-500 results.
- Uses only Python stdlib (`time`, `statistics`, `tracemalloc`, `ctypes`/`resource`
  RSS helper) plus existing backend/evaluation packages — zero `psutil`, `scipy`,
  or `scikit-image`.
"""

from __future__ import annotations

import csv
import ctypes
import datetime as dt
import hashlib
import json
import os
import statistics
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_ROOT = _PROJECT_ROOT / "backend"
for _p in (str(_PROJECT_ROOT), str(_BACKEND_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from app.detection import (  # noqa: E402
    BaseDocumentDetector,
    DetectionResult,
    get_active_detector,
    order_corners_tl_tr_br_bl,
)
from app.enhancement import EnhancementParams, enhance_document  # noqa: E402
from app.export import export_document  # noqa: E402
from app.scanner import scan_from_original  # noqa: E402

from evaluation.adapters import AdapterRecord  # noqa: E402
from evaluation.benchmarks import (  # noqa: E402
    DEFAULT_MEASUREMENT_REPETITIONS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_WARMUP_RUNS,
    TimingSummary,
    capture_runtime_environment,
    measure_with_warmups,
)
from evaluation.contracts import (  # noqa: E402
    DocumentQuad,
    EvaluationConfig,
    EvaluationSample,
    GroundTruthAnnotation,
    ReproducibilityInfo,
    ResultMetadata,
)
from evaluation.pipelines import PipelineRunOutput, run_evaluation_pipeline  # noqa: E402
from evaluation.pipelines.backend_adapter import BackendDetectorProvider  # noqa: E402
from evaluation.reporting import write_experiment_report  # noqa: E402
from evaluation.taxonomy import (  # noqa: E402
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    ImageValidity,
    SampleCategory,
)

FIXTURE_MANIFEST_VERSION = "phase7_stage4_synthetic_v1.0"
SYNTHETIC_DATASET_ID = "synthetic_phase7_stage4"
BLOCKED_REAL_DATASETS: tuple[str, ...] = ("midv500", "mendeley")
DEFAULT_PROVISIONAL_PIPELINE_ID = "provisional_classical_seg_contour_v1"
DEFAULT_PROVISIONAL_PIPELINE_VERSION = "0.1.0-provisional"


@dataclass(frozen=True)
class SyntheticFixtureSpec:
    """Definition of one deterministic golden synthetic document fixture."""

    sample_id: str
    stratum: str
    width: int
    height: int
    quad: tuple[tuple[int, int], tuple[int, int], tuple[int, int], tuple[int, int]]
    scenario: str


SYNTHETIC_FIXTURE_SPECS: tuple[SyntheticFixtureSpec, ...] = (
    SyntheticFixtureSpec(
        sample_id="syn_p7_portrait_clean",
        stratum="in_bounds_portrait",
        width=960,
        height=1280,
        quad=((180, 140), (790, 165), (810, 1110), (160, 1085)),
        scenario="clean_portrait",
    ),
    SyntheticFixtureSpec(
        sample_id="syn_p7_landscape_off_centre",
        stratum="off_centre_landscape",
        width=1280,
        height=960,
        quad=((480, 110), (1180, 130), (1160, 740), (465, 725)),
        scenario="off_centre_landscape",
    ),
    SyntheticFixtureSpec(
        sample_id="syn_p7_oblique_rotated_28deg",
        stratum="rotated_oblique",
        width=1100,
        height=1100,
        quad=((395, 195), (845, 360), (675, 865), (225, 700)),
        scenario="rotated_oblique",
    ),
    SyntheticFixtureSpec(
        sample_id="syn_p7_boundary_vertex_touch",
        stratum="boundary_touch",
        width=1000,
        height=800,
        quad=((310, 0), (805, 110), (750, 685), (240, 575)),
        scenario="boundary_touch",
    ),
    SyntheticFixtureSpec(
        sample_id="syn_p7_shadowed_skewed_text",
        stratum="shadowed_skewed",
        width=960,
        height=1200,
        quad=((160, 130), (800, 145), (785, 1060), (150, 1045)),
        scenario="shadowed_page",
    ),
    SyntheticFixtureSpec(
        sample_id="syn_p7_irregular_notched",
        stratum="irregular_notched",
        width=1000,
        height=1000,
        quad=((180, 140), (820, 140), (820, 860), (180, 860)),
        scenario="notched_irregular",
    ),
)


@dataclass(frozen=True)
class StageMemoryMetrics:
    """Separate CPU timing, Python heap (`tracemalloc`), and OS RSS metrics."""

    cpu_median_ms: float
    cpu_mean_ms: float
    tracemalloc_current_bytes: int
    tracemalloc_peak_bytes: int
    process_rss_bytes: int | None
    process_peak_rss_bytes: int | None
    rss_status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "cpu_median_ms": round(self.cpu_median_ms, 4),
            "cpu_mean_ms": round(self.cpu_mean_ms, 4),
            "tracemalloc_current_bytes": self.tracemalloc_current_bytes,
            "tracemalloc_peak_bytes": self.tracemalloc_peak_bytes,
            "process_rss_bytes": self.process_rss_bytes,
            "process_peak_rss_bytes": self.process_peak_rss_bytes,
            "rss_status": self.rss_status,
        }


@dataclass(frozen=True)
class StageBenchmarkRow:
    """Benchmark statistics for one processing stage on synthetic inputs."""

    stage_name: str
    operation_detail: str
    input_shape: tuple[int, ...]
    timing: TimingSummary
    memory: StageMemoryMetrics

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage_name": self.stage_name,
            "operation_detail": self.operation_detail,
            "input_shape": list(self.input_shape),
            "warmup_runs": self.timing.warmup_runs,
            "measurement_repetitions": self.timing.measurement_repetitions,
            "wall_ms": self.timing.to_dict(),
            "memory_and_cpu": self.memory.to_dict(),
        }


@dataclass(frozen=True)
class SyntheticRegressionMetrics:
    """Computed evaluation metrics for golden regression tolerance enforcement."""

    total_samples: int
    valid_gt_count: int
    detected_count: int
    mean_iou: float
    median_iou: float
    acc_at_0_75: float
    acc_at_0_85: float
    mean_nce: float
    pipeline_id: str
    pipeline_version: str
    is_provisional: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_samples": self.total_samples,
            "valid_gt_count": self.valid_gt_count,
            "detected_count": self.detected_count,
            "mean_iou": round(self.mean_iou, 6),
            "median_iou": round(self.median_iou, 6),
            "acc_at_0_75": round(self.acc_at_0_75, 6),
            "acc_at_0_85": round(self.acc_at_0_85, 6),
            "mean_nce": round(self.mean_nce, 6),
            "pipeline_id": self.pipeline_id,
            "pipeline_version": self.pipeline_version,
            "is_provisional": self.is_provisional,
        }


@dataclass(frozen=True)
class RegressionTolerances:
    """Strict golden tolerances for synthetic Phase 7 regression gating (F108)."""

    min_mean_iou: float = 0.90
    min_acc_at_0_85: float = 1.0
    max_mean_nce: float = 0.03
    min_detection_rate: float = 1.0


def _read_process_rss_bytes() -> tuple[int | None, int | None, str]:
    """Read current/peak process RSS via stdlib/OS APIs with explicit status.

    Returns ``(current_rss_bytes, peak_rss_bytes, rss_status)`` without ever
    silently converting an OS API failure into an apparently valid value.
    """
    if os.name == "nt":
        try:
            from ctypes import wintypes

            class _ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            # Use isolated WinDLL handles so argtypes/restype are always set safely
            # for 64-bit Windows pseudo-handles (-1 as HANDLE, never truncated c_int).
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.argtypes = []
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            h_proc = kernel32.GetCurrentProcess()

            get_mem = getattr(kernel32, "K32GetProcessMemoryInfo", None)
            if get_mem is None:
                psapi = ctypes.WinDLL("psapi", use_last_error=True)
                get_mem = psapi.GetProcessMemoryInfo

            get_mem.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(_ProcessMemoryCounters),
                wintypes.DWORD,
            ]
            get_mem.restype = wintypes.BOOL

            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
            ok = bool(get_mem(h_proc, ctypes.byref(counters), counters.cb))
            if ok:
                curr = int(counters.WorkingSetSize)
                peak = int(counters.PeakWorkingSetSize)
                return curr, peak, "available"
            err_code = ctypes.get_last_error()
            return None, None, f"unavailable:win32_error_{err_code}"
        except (OSError, AttributeError, ValueError, TypeError) as exc:
            return None, None, f"unavailable:{type(exc).__name__}:{exc}"

    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF)
        rss = int(usage.ru_maxrss)
        # Linux reports KiB, macOS reports bytes. ru_maxrss tracks peak RSS only.
        scale = 1 if sys.platform == "darwin" else 1024
        peak_bytes = rss * scale
        return None, peak_bytes, "available_peak_only"
    except (ImportError, OSError, AttributeError, ValueError) as exc:
        return None, None, f"unavailable:{type(exc).__name__}:{exc}"


def _validate_directory_arg(value: str | Path | None, label: str) -> Path:
    """Reject None, blank strings, null bytes, and existing non-directory files."""
    if value is None:
        raise ValueError(f"{label} must not be None.")
    if isinstance(value, str):
        if not value.strip():
            raise ValueError(f"{label} must be a non-empty directory path.")
        if "\x00" in value:
            raise ValueError(f"{label} must not contain null bytes.")
        path = Path(value)
    elif isinstance(value, Path):
        if "\x00" in str(value):
            raise ValueError(f"{label} must not contain null bytes.")
        path = value
    else:
        raise ValueError(f"{label} must be a Path or non-empty string.")
    if path.exists() and not path.is_dir():
        raise ValueError(f"{label} points to an existing non-directory file: {path}")
    return path


def render_synthetic_fixture(
    spec: SyntheticFixtureSpec, *, seed: int = 42
) -> np.ndarray:
    """Deterministically render one synthetic BGR document capture."""
    if isinstance(seed, bool) or seed < 0:
        raise ValueError(f"seed must be a non-negative integer, got {seed!r}.")
    if spec.width < 64 or spec.height < 64:
        raise ValueError(
            f"Fixture dimensions must be >= 64x64, got {spec.width}x{spec.height}."
        )

    img = np.full((spec.height, spec.width, 3), (38, 42, 48), dtype=np.uint8)
    quad_arr = np.array(spec.quad, dtype=np.int32)

    if spec.scenario == "notched_irregular":
        poly = np.array(
            [
                [180, 140],
                [295, 140],
                [500, 560],
                [705, 140],
                [820, 140],
                [820, 860],
                [180, 860],
            ],
            dtype=np.int32,
        )
        cv2.fillPoly(img, [poly], (138, 140, 142))
    else:
        cv2.fillConvexPoly(img, quad_arr, (242, 240, 236))

    # Deterministic interior text strokes along quad frame.
    ordered = order_corners_tl_tr_br_bl(spec.quad)
    tl, tr, br, bl = ordered
    n_lines = 10
    for idx in range(2, n_lines - 1):
        t = float(idx) / float(n_lines)
        lx = int(round(tl[0] + t * (bl[0] - tl[0])))
        ly = int(round(tl[1] + t * (bl[1] - tl[1])))
        rx = int(round(tr[0] + t * (br[0] - tr[0])))
        ry = int(round(tr[1] + t * (br[1] - tr[1])))
        sx = int(round(lx + 0.14 * (rx - lx)))
        sy = int(round(ly + 0.14 * (ry - ly)))
        ex = int(round(lx + 0.86 * (rx - lx)))
        ey = int(round(ly + 0.86 * (ry - ly)))
        if spec.scenario != "notched_irregular" or sy > 580:
            cv2.line(img, (sx, sy), (ex, ey), (60, 62, 66), 3)

    if spec.scenario == "shadowed_page":
        # Smooth illumination gradient keeping foreground contrast readable.
        xs = np.linspace(1.0, 0.72, spec.width, dtype=np.float32)
        grad = np.broadcast_to(xs[None, :, None], img.shape)
        img = np.clip(np.round(img.astype(np.float32) * grad), 0, 255).astype(np.uint8)

    # Tiny deterministic grain seeded per sample index without blurring boundaries.
    rng = np.random.default_rng(seed + sum(ord(ch) for ch in spec.sample_id))
    noise = rng.integers(-2, 3, size=img.shape, dtype=np.int16)
    return np.clip(img.astype(np.int16) + noise, 0, 255).astype(np.uint8)


def generate_synthetic_fixture_dataset(
    fixtures_dir: str | Path,
    *,
    specs: tuple[SyntheticFixtureSpec, ...] = SYNTHETIC_FIXTURE_SPECS,
    seed: int = 42,
) -> tuple[list[AdapterRecord], str, Path]:
    """Write deterministic synthetic fixtures + SHA-256 manifest and load records."""
    if not specs:
        raise ValueError("Synthetic fixture specs must not be empty.")
    if isinstance(seed, bool) or seed < 0:
        raise ValueError(f"seed must be >= 0, got {seed!r}.")

    out_root = _validate_directory_arg(fixtures_dir, "fixtures_dir")
    out_root.mkdir(parents=True, exist_ok=True)
    images_dir = out_root / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    records: list[AdapterRecord] = []
    manifest_entries: list[dict[str, Any]] = []

    for spec in sorted(specs, key=lambda s: s.sample_id):
        bgr = render_synthetic_fixture(spec, seed=seed)
        img_path = images_dir / f"{spec.sample_id}.png"
        ok, encoded = cv2.imencode(".png", bgr)
        if not ok:
            raise RuntimeError(f"Failed encoding synthetic fixture {spec.sample_id}.")
        raw_bytes = encoded.tobytes()
        img_path.write_bytes(raw_bytes)
        img_sha = hashlib.sha256(raw_bytes).hexdigest()

        ordered_quad = order_corners_tl_tr_br_bl(spec.quad)
        # Note: DatasetId.MIDV500 is used solely as an internal schema adapter bucket
        # for the closed evaluation/ aggregation pipeline; all Stage 4 outputs rewrite
        # external dataset identifiers to SYNTHETIC_DATASET_ID.
        sample = EvaluationSample(
            dataset_id=DatasetId.MIDV500,
            sample_id=spec.sample_id,
            image_path=str(img_path),
            image_width=spec.width,
            image_height=spec.height,
            image_channels=3,
            image_mode="RGB",
            sample_category=SampleCategory.FRAME_IMAGE,
            image_validity=ImageValidity.VALID,
            evaluation_stratum="in_bounds",
            dataset_metadata={
                "synthetic_only": True,
                "dataset_label": SYNTHETIC_DATASET_ID,
                "scenario": spec.scenario,
                "scenario_stratum": spec.stratum,
            },
        )
        gt = GroundTruthAnnotation(
            sample_id=spec.sample_id,
            annotation_source="synthetic_fixture_manifest",
            annotation_coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
            annotation_validity=AnnotationValidity.VALID,
            raw_corners_original=ordered_quad,
            normalized_quad=DocumentQuad(corners=ordered_quad),
        )
        records.append(
            AdapterRecord(
                sample=sample,
                ground_truth=gt,
                included_in_evaluation=True,
                group_or_cluster_id=spec.stratum,
            )
        )
        manifest_entries.append(
            {
                "sample_id": spec.sample_id,
                "stratum": spec.stratum,
                "width": spec.width,
                "height": spec.height,
                "quad": [[x, y] for x, y in ordered_quad],
                "image_sha256": img_sha,
                "synthetic_only": True,
            }
        )

    canonical_payload = json.dumps(
        {"manifest_version": FIXTURE_MANIFEST_VERSION, "entries": manifest_entries},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    manifest_sha256 = hashlib.sha256(canonical_payload).hexdigest()

    manifest_path = out_root / "manifest.json"
    manifest_doc = {
        "manifest_version": FIXTURE_MANIFEST_VERSION,
        "manifest_sha256": manifest_sha256,
        "dataset_id": SYNTHETIC_DATASET_ID,
        "synthetic_only": True,
        "detector_is_provisional": True,
        "pipeline_id": DEFAULT_PROVISIONAL_PIPELINE_ID,
        "pipeline_version": DEFAULT_PROVISIONAL_PIPELINE_VERSION,
        "seed": seed,
        "entries": manifest_entries,
    }
    manifest_path.write_text(
        json.dumps(manifest_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return records, manifest_sha256, manifest_path


def evaluate_regression_tolerances(
    run_output: PipelineRunOutput,
    *,
    detector: BaseDocumentDetector,
    tolerances: RegressionTolerances = RegressionTolerances(),
) -> SyntheticRegressionMetrics:
    """Compute golden synthetic regression metrics and enforce strict tolerances."""
    if not detector.is_provisional:
        raise AssertionError(
            "Governance violation: active detector must preserve is_provisional=True."
        )
    if detector.pipeline_id != DEFAULT_PROVISIONAL_PIPELINE_ID:
        raise AssertionError(f"Unexpected pipeline_id: {detector.pipeline_id!r}")
    if detector.pipeline_version != DEFAULT_PROVISIONAL_PIPELINE_VERSION:
        raise AssertionError(
            f"Unexpected pipeline_version: {detector.pipeline_version!r}"
        )

    ds_agg = run_output.aggregated_by_dataset.get(DatasetId.MIDV500.value)
    if ds_agg is None:
        raise AssertionError("Synthetic dataset aggregation missing from run output.")

    pop = ds_agg.population_summary
    detected_count = pop.successful_evaluation_count
    det_rate = (
        float(detected_count) / float(pop.valid_gt_denominator)
        if pop.valid_gt_denominator > 0
        else 0.0
    )
    mean_iou = float(pop.iou_stats.mean)
    median_iou = float(pop.iou_stats.median)
    acc_075 = float(pop.accuracy_thresholds.acc_at_0_75)
    acc_085 = float(pop.accuracy_thresholds.acc_at_0_85)
    mean_nce = (
        float(pop.corner_error_stats.mean_nce.mean)
        if pop.corner_error_stats.mean_nce is not None
        else float("inf")
    )

    metrics = SyntheticRegressionMetrics(
        total_samples=run_output.total_samples_seen,
        valid_gt_count=run_output.valid_gt_count,
        detected_count=detected_count,
        mean_iou=mean_iou,
        median_iou=median_iou,
        acc_at_0_75=acc_075,
        acc_at_0_85=acc_085,
        mean_nce=mean_nce,
        pipeline_id=detector.pipeline_id,
        pipeline_version=detector.pipeline_version,
        is_provisional=detector.is_provisional,
    )

    if det_rate < tolerances.min_detection_rate:
        raise AssertionError(
            f"Regression failure: detection rate {det_rate:.3f} < "
            f"{tolerances.min_detection_rate:.3f}."
        )
    if mean_iou < tolerances.min_mean_iou:
        raise AssertionError(
            f"Regression failure: mean synthetic IoU {mean_iou:.4f} < "
            f"{tolerances.min_mean_iou:.4f}."
        )
    if acc_085 < tolerances.min_acc_at_0_85:
        raise AssertionError(
            f"Regression failure: Acc@0.85 {acc_085:.4f} < "
            f"{tolerances.min_acc_at_0_85:.4f}."
        )
    if mean_nce > tolerances.max_mean_nce:
        raise AssertionError(
            f"Regression failure: mean NCE {mean_nce:.4f} > "
            f"{tolerances.max_mean_nce:.4f}."
        )

    return metrics


def _benchmark_stage(
    stage_name: str,
    operation_detail: str,
    input_shape: tuple[int, ...],
    fn: Callable[[], Any],
    *,
    warmup_runs: int,
    repetitions: int,
) -> StageBenchmarkRow:
    """Measure warm-up, median/P95 wall latency, CPU time, and tracemalloc/RSS."""
    # Pass 1: Wall-clock timing isolated from tracemalloc tracing overhead.
    timing = measure_with_warmups(
        fn, warmup_runs=warmup_runs, measurement_repetitions=repetitions
    )

    # Pass 2: CPU time + Python heap peak allocation (excludes native C++ heap).
    cpu_samples_ms: list[float] = []
    was_tracing = tracemalloc.is_tracing()
    if was_tracing:
        tracemalloc.stop()
    tracemalloc.start()
    try:
        for _ in range(repetitions):
            c0 = time.process_time()
            fn()
            cpu_samples_ms.append((time.process_time() - c0) * 1000.0)
        tm_curr, tm_peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        if was_tracing:
            tracemalloc.start()

    rss_curr, rss_peak, rss_status = _read_process_rss_bytes()
    cpu_med = float(statistics.median(cpu_samples_ms))
    cpu_mean = float(statistics.fmean(cpu_samples_ms))

    mem = StageMemoryMetrics(
        cpu_median_ms=cpu_med,
        cpu_mean_ms=cpu_mean,
        tracemalloc_current_bytes=int(tm_curr),
        tracemalloc_peak_bytes=int(tm_peak),
        process_rss_bytes=rss_curr,
        process_peak_rss_bytes=rss_peak,
        rss_status=rss_status,
    )
    return StageBenchmarkRow(
        stage_name=stage_name,
        operation_detail=operation_detail,
        input_shape=input_shape,
        timing=timing,
        memory=mem,
    )


def _validate_benchmark_inputs(
    *,
    warmup_runs: int,
    repetitions: int,
    seed: int,
    benchmark_dir: str | Path,
    evaluation_dir: str | Path,
) -> tuple[Path, Path]:
    if isinstance(warmup_runs, bool) or warmup_runs < DEFAULT_WARMUP_RUNS:
        raise ValueError(
            f"warmup_runs must be >= {DEFAULT_WARMUP_RUNS}, got {warmup_runs!r}."
        )
    if isinstance(repetitions, bool) or repetitions < 1:
        raise ValueError(f"repetitions must be >= 1, got {repetitions!r}.")
    if isinstance(seed, bool) or seed < 0:
        raise ValueError(f"seed must be >= 0, got {seed!r}.")
    bench_path = _validate_directory_arg(benchmark_dir, "benchmark_dir")
    eval_path = _validate_directory_arg(evaluation_dir, "evaluation_dir")
    return bench_path, eval_path


def _governance_provenance_block() -> dict[str, Any]:
    return {
        "dataset_id": SYNTHETIC_DATASET_ID,
        "dataset_scope": "synthetic_only",
        "synthetic_only": True,
        "real_dataset_authorized": False,
        "detector_is_provisional": True,
        "pipeline_id": DEFAULT_PROVISIONAL_PIPELINE_ID,
        "pipeline_version": DEFAULT_PROVISIONAL_PIPELINE_VERSION,
        "blk_p6_01_status": "OPEN",
        "m2_licensing_status": "UNVERIFIED",
        "blocked_real_datasets": list(BLOCKED_REAL_DATASETS),
        "missing_data": {
            "real_dataset_iou": None,
            "real_dataset_clipped_safety_audit": None,
            "empirical_confidence_calibration_ece": None,
            "reason": (
                "BLK-P6-01 OPEN / M2 UNVERIFIED / REAL_DATASET_RUNNER_NOT_AUTHORIZED"
            ),
        },
        "disclaimer": (
            "Synthetic fixtures only. Does not validate real-world accuracy, "
            "calibrate statistical confidence, or select a production detector."
        ),
    }


def _emit_stage4_tagged_eval_artifacts(
    *,
    staging_artifacts: dict[str, Path],
    eval_root: Path,
    provenance: dict[str, Any],
    pipeline_id: str,
    pipeline_version: str,
) -> dict[str, str]:
    """Re-tag closed writer outputs so every artifact carries synthetic provenance."""
    internal_key = DatasetId.MIDV500.value

    # 1. experiment_record.json: explicit top-level provenance + synthetic dataset ID.
    raw_record = json.loads(
        staging_artifacts["experiment_record_json"].read_text(encoding="utf-8")
    )
    agg_raw = raw_record.get("aggregated_by_dataset", {})
    retagged_agg: dict[str, Any] = {}
    for k, v in agg_raw.items():
        if k == internal_key and isinstance(v, dict):
            v_copy = dict(v)
            v_copy["dataset_id"] = SYNTHETIC_DATASET_ID
            retagged_agg[SYNTHETIC_DATASET_ID] = v_copy
        else:
            retagged_agg[k] = v

    cis_raw = raw_record.get("cluster_bootstrap_iou_ci", {})
    retagged_cis = {
        (SYNTHETIC_DATASET_ID if k == internal_key else k): v
        for k, v in cis_raw.items()
    }
    meta_copy = dict(raw_record.get("metadata", {}))
    meta_copy["dataset_id"] = SYNTHETIC_DATASET_ID
    meta_copy["synthetic_only"] = True
    meta_copy["detector_is_provisional"] = True
    meta_copy["internal_schema_adapter_note"] = (
        "Closed evaluation/ pipeline used DatasetId.MIDV500 strictly as an internal "
        "aggregation schema bucket; all Stage 4 fixtures are 100% synthetic."
    )

    tagged_record = {
        **raw_record,
        **provenance,
        "dataset_id": SYNTHETIC_DATASET_ID,
        "metadata": meta_copy,
        "aggregated_by_dataset": retagged_agg,
        "cluster_bootstrap_iou_ci": retagged_cis,
    }
    exp_json_path = eval_root / "experiment_record.json"
    exp_json_path.write_text(
        json.dumps(tagged_record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    # 2. sample_results.csv: synthetic dataset_id + explicit provenance columns.
    sample_csv_out = eval_root / "sample_results.csv"
    with staging_artifacts["sample_results_csv"].open(
        encoding="utf-8", newline=""
    ) as fin:
        reader = csv.DictReader(fin)
        in_fields = list(reader.fieldnames or [])
        extra_cols = [
            "synthetic_only",
            "detector_is_provisional",
            "pipeline_id",
            "pipeline_version",
        ]
        out_fields = in_fields + extra_cols
        with sample_csv_out.open("w", encoding="utf-8", newline="") as fout:
            writer = csv.DictWriter(fout, fieldnames=out_fields)
            writer.writeheader()
            for row in reader:
                row["dataset_id"] = SYNTHETIC_DATASET_ID
                row["synthetic_only"] = "true"
                row["detector_is_provisional"] = "true"
                row["pipeline_id"] = pipeline_id
                row["pipeline_version"] = pipeline_version
                writer.writerow(row)

    # 3. summary_metrics.csv: synthetic dataset_id + explicit provenance columns.
    summary_csv_out = eval_root / "summary_metrics.csv"
    with staging_artifacts["summary_metrics_csv"].open(
        encoding="utf-8", newline=""
    ) as fin:
        reader = csv.DictReader(fin)
        in_fields = list(reader.fieldnames or [])
        extra_cols = [
            "synthetic_only",
            "detector_is_provisional",
            "real_dataset_authorized",
            "pipeline_id",
            "pipeline_version",
        ]
        out_fields = in_fields + extra_cols
        with summary_csv_out.open("w", encoding="utf-8", newline="") as fout:
            writer = csv.DictWriter(fout, fieldnames=out_fields)
            writer.writeheader()
            for row in reader:
                row["dataset_id"] = SYNTHETIC_DATASET_ID
                row["synthetic_only"] = "true"
                row["detector_is_provisional"] = "true"
                row["real_dataset_authorized"] = "false"
                row["pipeline_id"] = pipeline_id
                row["pipeline_version"] = pipeline_version
                writer.writerow(row)

    return {
        "experiment_record_json": str(exp_json_path),
        "sample_results_csv": str(sample_csv_out),
        "summary_metrics_csv": str(summary_csv_out),
    }


def _format_rss_mib(rss_bytes: int | None, rss_status: str) -> str:
    if rss_bytes is not None:
        return f"{rss_bytes / (1024.0 * 1024.0):.1f} MiB ({rss_status})"
    return f"unavailable ({rss_status})"


def run_synthetic_stage_benchmark(
    *,
    benchmark_dir: str | Path,
    evaluation_dir: str | Path,
    experiment_id: str = "phase7_stage4_synthetic_001",
    warmup_runs: int = DEFAULT_WARMUP_RUNS,
    repetitions: int = DEFAULT_MEASUREMENT_REPETITIONS,
    seed: int = 42,
    bootstrap_resamples: int = 200,
) -> dict[str, Any]:
    """Run F98 stage benchmarks + F108/F110 synthetic evaluation and emit reports."""
    bench_root, eval_root = _validate_benchmark_inputs(
        warmup_runs=warmup_runs,
        repetitions=repetitions,
        seed=seed,
        benchmark_dir=benchmark_dir,
        evaluation_dir=evaluation_dir,
    )
    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise ValueError("experiment_id must be a non-empty string.")
    if isinstance(bootstrap_resamples, bool) or bootstrap_resamples < 1:
        raise ValueError("bootstrap_resamples must be >= 1.")

    bench_root.mkdir(parents=True, exist_ok=True)
    eval_root.mkdir(parents=True, exist_ok=True)

    # 1. Generate deterministic synthetic fixture dataset + SHA-256 manifest.
    fixtures_dir = eval_root / "synthetic_fixtures"
    records, manifest_sha256, manifest_path = generate_synthetic_fixture_dataset(
        fixtures_dir, seed=seed
    )

    # 2. Run synthetic evaluation pipeline via BackendDetectorProvider (F108/F110).
    detector = get_active_detector(working_max_dim=1024)
    provider = BackendDetectorProvider(detector)
    config = EvaluationConfig(
        coordinate_convention="continuous_image_boundary",
        metric_spec_version="1.0",
        rgba_policy="opaque_drop_alpha_transparent_white_composite",
        timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
        warmup_runs=warmup_runs,
        measurement_repetitions=repetitions,
        algorithm_parameters={
            "mode": "synthetic-stage-benchmark",
            "seed": seed,
            "working_max_dim": 1024,
            "synthetic_only": True,
            "dataset_label": SYNTHETIC_DATASET_ID,
        },
    )
    t_eval_start = time.perf_counter()
    run_out = run_evaluation_pipeline(
        records,
        provider,
        config,
        manifest_sha256=manifest_sha256,
    )
    eval_duration_s = round(time.perf_counter() - t_eval_start, 6)

    env = capture_runtime_environment()
    metadata = ResultMetadata(
        experiment_id=experiment_id,
        dataset_id=DatasetId.MIDV500,
        pipeline_id=provider.pipeline_id,
        pipeline_version=provider.pipeline_version,
        start_timestamp_utc=run_out.start_timestamp_utc,
        end_timestamp_utc=run_out.end_timestamp_utc,
        duration_seconds=eval_duration_s,
        runtime_environment=env,
        evaluation_config=config,
        reproducibility=ReproducibilityInfo(
            manifest_version=FIXTURE_MANIFEST_VERSION,
            manifest_sha256=manifest_sha256,
            random_seeds={"fixture": seed, "bootstrap": seed},
            notes=(
                "Synthetic-only Phase 7 Stage 4 evaluation; internal adapter used "
                "DatasetId.MIDV500 schema bucket only; BLK-P6-01 OPEN, M2 UNVERIFIED."
            ),
        ),
        ground_truth_provenance="SYNTHETIC_PROGRAMMATIC_GENERATOR",
        prediction_provenance="PROVISIONAL_CLASSICAL_V1_SYNTHETIC_ONLY",
        licensing_status="SYNTHETIC_FIXTURES_ONLY",
    )
    cluster_map = {
        r.sample.sample_id: (r.group_or_cluster_id or r.sample.sample_id)
        for r in records
    }
    provenance = _governance_provenance_block()
    with tempfile.TemporaryDirectory() as staging_tmp:
        staging_artifacts = write_experiment_report(
            output_dir=Path(staging_tmp),
            run_output=run_out,
            metadata=metadata,
            cluster_map=cluster_map,
            bootstrap_resamples=bootstrap_resamples,
            bootstrap_seed=seed,
        )
        eval_artifacts = _emit_stage4_tagged_eval_artifacts(
            staging_artifacts=staging_artifacts,
            eval_root=eval_root,
            provenance=provenance,
            pipeline_id=provider.pipeline_id,
            pipeline_version=provider.pipeline_version,
        )

    # 3. Stage-level benchmarks on canonical synthetic 1080x1440 page (F98/F109).
    bench_spec = SyntheticFixtureSpec(
        sample_id="bench_synthetic_1080x1440",
        stratum="benchmark_canonical",
        width=1080,
        height=1440,
        quad=((160, 150), (920, 175), (900, 1275), (140, 1250)),
        scenario="shadowed_page",
    )
    bench_img = render_synthetic_fixture(bench_spec, seed=seed)
    det_res: DetectionResult = detector.detect(bench_img)
    warp_full = scan_from_original(
        bench_img,
        det_res.to_corner_list(),
        assume_ordered=True,
        aspect_mode="auto",
        rotation_deg=0.0,
        auto_align=True,
        preview_only=False,
    )
    enh_params = EnhancementParams(
        mode="adaptive_threshold",
        clahe=True,
        shadow=True,
        denoise=0.35,
    )

    stage_rows: list[StageBenchmarkRow] = [
        _benchmark_stage(
            "detect",
            "working_max_dim=1024",
            bench_img.shape,
            lambda: detector.detect(bench_img),
            warmup_runs=warmup_runs,
            repetitions=repetitions,
        ),
        _benchmark_stage(
            "warp_preview",
            "preview_only=True, rot=0.0",
            bench_img.shape,
            lambda: scan_from_original(
                bench_img,
                det_res.to_corner_list(),
                assume_ordered=True,
                rotation_deg=0.0,
                preview_only=True,
            ),
            warmup_runs=warmup_runs,
            repetitions=repetitions,
        ),
        _benchmark_stage(
            "warp_full_res",
            "preview_only=False, rot=0.0, auto_align=True",
            bench_img.shape,
            lambda: scan_from_original(
                bench_img,
                det_res.to_corner_list(),
                assume_ordered=True,
                rotation_deg=0.0,
                auto_align=True,
                preview_only=False,
            ),
            warmup_runs=warmup_runs,
            repetitions=repetitions,
        ),
        _benchmark_stage(
            "enhance_custom",
            "adaptive_threshold+shadow+clahe+denoise=0.35",
            warp_full.image.shape,
            lambda: enhance_document(warp_full.image, enh_params),
            warmup_runs=warmup_runs,
            repetitions=repetitions,
        ),
        _benchmark_stage(
            "export_jpeg",
            "fmt=jpeg, quality=90",
            warp_full.image.shape,
            lambda: export_document(warp_full.image, fmt="jpeg", quality=90),
            warmup_runs=warmup_runs,
            repetitions=repetitions,
        ),
        _benchmark_stage(
            "export_png",
            "fmt=png",
            warp_full.image.shape,
            lambda: export_document(warp_full.image, fmt="png"),
            warmup_runs=warmup_runs,
            repetitions=repetitions,
        ),
        _benchmark_stage(
            "export_pdf",
            "fmt=pdf, page_size=a4, quality=90",
            warp_full.image.shape,
            lambda: export_document(
                warp_full.image, fmt="pdf", pdf_page_size="a4", quality=90
            ),
            warmup_runs=warmup_runs,
            repetitions=repetitions,
        ),
        _benchmark_stage(
            "end_to_end_pipeline",
            "detect->warp(rot=0.0,auto_align=True)->enhance_custom->export_jpeg",
            bench_img.shape,
            lambda: export_document(
                enhance_document(
                    scan_from_original(
                        bench_img,
                        detector.detect(bench_img).to_corner_list(),
                        assume_ordered=True,
                        rotation_deg=0.0,
                        auto_align=True,
                        preview_only=False,
                    ).image,
                    enh_params,
                ),
                fmt="jpeg",
                quality=90,
            ),
            warmup_runs=warmup_runs,
            repetitions=repetitions,
        ),
    ]

    reg_metrics = evaluate_regression_tolerances(run_out, detector=detector)
    generated_utc = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")

    statistical_notes = (
        f"Descriptive measurements from {warmup_runs} discarded warm-up runs and "
        f"{repetitions} measured repetitions per stage. With small repetition counts "
        "(e.g., n=5), linear-interpolated P05/P95 lie close to sample min/max and "
        "MUST NOT be interpreted as statistically robust tail percentiles."
    )
    methodology_notes = {
        "wall_clock_timing": (
            "Measured via time.perf_counter() in Pass 1 with tracemalloc disabled "
            "so allocation tracing does not distort wall-clock latency."
        ),
        "cpu_timing": (
            "Measured via time.process_time() in Pass 2 while tracemalloc is active "
            "(minor Python tracing overhead). Sums CPU time across all OpenCV worker "
            f"threads ({env.opencv_threads or 'unknown'} threads), so CPU ms can "
            "exceed wall-clock ms. On Windows, resolution is quantized to ~15.625 ms "
            "(64 Hz) OS timer ticks."
        ),
        "python_heap_memory": (
            "tracemalloc_peak_bytes tracks Python heap peak allocations across Pass 2 "
            "only and excludes native C++/OpenCV allocations."
        ),
        "process_rss_memory": (
            "process_rss_bytes / process_peak_rss_bytes measure OS working-set / "
            "resident memory (including native OpenCV buffers) via Windows "
            "K32GetProcessMemoryInfo or POSIX resource.getrusage. Kept distinct from "
            "tracemalloc; see rss_status for availability."
        ),
        "rotation_alignment": (
            "warp_full_res and end_to_end_pipeline both use rotation_deg=0.0, "
            "auto_align=True, preview_only=False; export_jpeg uses quality=90."
        ),
    }

    # 4. Write structured Benchmark JSON, CSV, Markdown reports (F98/F109/F110).
    bench_json_path = bench_root / "benchmark_report.json"
    bench_csv_path = bench_root / "stage_timings.csv"
    bench_md_path = bench_root / "benchmark_report.md"

    bench_payload = {
        "schema_version": "phase7_stage4_benchmark_v1.1",
        "experiment_id": experiment_id,
        "generated_utc": generated_utc,
        **provenance,
        "manifest_version": FIXTURE_MANIFEST_VERSION,
        "manifest_sha256": manifest_sha256,
        "seed": seed,
        "warmup_runs": warmup_runs,
        "measurement_repetitions": repetitions,
        "statistical_notes": statistical_notes,
        "methodology_notes": methodology_notes,
        "runtime_environment": env.to_dict(),
        "stages": [r.to_dict() for r in stage_rows],
    }
    bench_json_path.write_text(
        json.dumps(bench_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    csv_fields = [
        "stage_name",
        "operation_detail",
        "input_shape",
        "warmup_runs",
        "measurement_repetitions",
        "median_ms",
        "mean_ms",
        "min_ms",
        "max_ms",
        "p05_ms",
        "p95_ms",
        "cpu_median_ms",
        "cpu_mean_ms",
        "tracemalloc_peak_bytes",
        "process_rss_bytes",
        "process_peak_rss_bytes",
        "rss_status",
        "pipeline_id",
        "pipeline_version",
        "synthetic_only",
        "detector_is_provisional",
    ]
    with bench_csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fields)
        writer.writeheader()
        for row in stage_rows:
            writer.writerow(
                {
                    "stage_name": row.stage_name,
                    "operation_detail": row.operation_detail,
                    "input_shape": "x".join(str(x) for x in row.input_shape),
                    "warmup_runs": row.timing.warmup_runs,
                    "measurement_repetitions": row.timing.measurement_repetitions,
                    "median_ms": round(row.timing.median_ms, 4),
                    "mean_ms": round(row.timing.mean_ms, 4),
                    "min_ms": round(row.timing.min_ms, 4),
                    "max_ms": round(row.timing.max_ms, 4),
                    "p05_ms": round(row.timing.p05_ms, 4),
                    "p95_ms": round(row.timing.p95_ms, 4),
                    "cpu_median_ms": round(row.memory.cpu_median_ms, 4),
                    "cpu_mean_ms": round(row.memory.cpu_mean_ms, 4),
                    "tracemalloc_peak_bytes": row.memory.tracemalloc_peak_bytes,
                    "process_rss_bytes": (
                        ""
                        if row.memory.process_rss_bytes is None
                        else row.memory.process_rss_bytes
                    ),
                    "process_peak_rss_bytes": (
                        ""
                        if row.memory.process_peak_rss_bytes is None
                        else row.memory.process_peak_rss_bytes
                    ),
                    "rss_status": row.memory.rss_status,
                    "pipeline_id": DEFAULT_PROVISIONAL_PIPELINE_ID,
                    "pipeline_version": DEFAULT_PROVISIONAL_PIPELINE_VERSION,
                    "synthetic_only": "true",
                    "detector_is_provisional": "true",
                }
            )

    rss_summary_row = stage_rows[-1].memory
    md_lines = [
        f"# Phase 7 Stage 4 — Synthetic Stage Benchmark Report (`{experiment_id}`)",
        "",
        f"- **Generated (UTC):** `{generated_utc}`",
        f"- **dataset_id:** `{SYNTHETIC_DATASET_ID}`",
        "- **synthetic_only:** `true`",
        "- **real_dataset_authorized:** `false`",
        "- **detector_is_provisional:** `true`",
        f"- **pipeline_id:** `{DEFAULT_PROVISIONAL_PIPELINE_ID}`",
        f"- **pipeline_version:** `{DEFAULT_PROVISIONAL_PIPELINE_VERSION}`",
        "- **BLK-P6-01:** `OPEN`",
        "- **MIDV-500 M2:** `UNVERIFIED`",
        f"- **Manifest SHA-256:** `{manifest_sha256}`",
        f"- **Warm-up Runs / Measured Repetitions:** `{warmup_runs}` / `{repetitions}`",
        f"- **RSS Availability:** `{rss_summary_row.rss_status}`",
        f"- **Environment:** Python `{env.python_version}`, `{env.os_platform}`, "
        f"OpenCV `{env.opencv_version}` (`threads={env.opencv_threads}`), "
        f"NumPy `{env.numpy_version}`, Pillow `{env.pillow_version}`",
        "",
        (
            "> **Notice:** Synthetic fixtures only. Measurements do not represent "
            "licensed real-dataset accuracy or production detector performance."
        ),
        "",
        (
            "| Stage | Input Shape | Warm-ups / Reps | Wall Median (ms) | "
            "Wall P95 (ms)* | CPU Median (ms)** | Python Heap Peak (KiB) | "
            "Process Peak RSS |"
        ),
        "| :--- | :---: | :---: | ---: | ---: | ---: | ---: | :--- |",
    ]
    for row in stage_rows:
        shape_str = "x".join(str(x) for x in row.input_shape)
        rss_cell = _format_rss_mib(
            row.memory.process_peak_rss_bytes, row.memory.rss_status
        )
        md_lines.append(
            f"| `{row.stage_name}` | `{shape_str}` | "
            f"{row.timing.warmup_runs}/{row.timing.measurement_repetitions} | "
            f"{row.timing.median_ms:.3f} | {row.timing.p95_ms:.3f} | "
            f"{row.memory.cpu_median_ms:.3f} | "
            f"{row.memory.tracemalloc_peak_bytes / 1024.0:.1f} | {rss_cell} |"
        )
    md_lines.extend(
        [
            "",
            "## Measurement Methodology & Caveats",
            "",
            f"- **\\*Descriptive percentiles (`n={repetitions}`):** "
            f"{statistical_notes}",
            f"- **Wall-clock timing:** {methodology_notes['wall_clock_timing']}",
            f"- **\\*\\*CPU timing:** {methodology_notes['cpu_timing']}",
            f"- **Python heap (`tracemalloc`):** "
            f"{methodology_notes['python_heap_memory']}",
            f"- **Process RSS:** {methodology_notes['process_rss_memory']}",
            f"- **Alignment of warp & end-to-end settings:** "
            f"{methodology_notes['rotation_alignment']}",
        ]
    )
    bench_md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # 5. Write Stage 4 Evaluation Summary JSON + Markdown alongside tagged artifacts.
    eval_summary_json = eval_root / "evaluation_summary.json"
    eval_md_path = eval_root / "evaluation_report.md"

    eval_summary_payload = {
        "schema_version": "phase7_stage4_evaluation_v1.1",
        "experiment_id": experiment_id,
        "generated_utc": generated_utc,
        **provenance,
        "manifest_version": FIXTURE_MANIFEST_VERSION,
        "manifest_sha256": manifest_sha256,
        "runtime_environment": env.to_dict(),
        "synthetic_metrics": reg_metrics.to_dict(),
        "per_sample": [
            {
                "dataset_id": SYNTHETIC_DATASET_ID,
                "sample_id": r.sample_id,
                "stratum": r.evaluation_stratum,
                "outcome": r.outcome.value,
                "iou_score": r.iou_score,
                "mean_normalized_corner_error": r.mean_normalized_corner_error,
                "pipeline_id": provider.pipeline_id,
                "pipeline_version": provider.pipeline_version,
                "synthetic_only": True,
                "detector_is_provisional": True,
            }
            for r in run_out.results
        ],
    }
    eval_summary_json.write_text(
        json.dumps(eval_summary_payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    eval_md_lines = [
        f"# Phase 7 Stage 4 — Synthetic Evaluation Report (`{experiment_id}`)",
        "",
        f"- **Generated (UTC):** `{generated_utc}`",
        f"- **dataset_id:** `{SYNTHETIC_DATASET_ID}`",
        "- **synthetic_only:** `true`",
        "- **real_dataset_authorized:** `false`",
        "- **detector_is_provisional:** `true`",
        f"- **pipeline_id:** `{DEFAULT_PROVISIONAL_PIPELINE_ID}`",
        f"- **pipeline_version:** `{DEFAULT_PROVISIONAL_PIPELINE_VERSION}`",
        "- **BLK-P6-01:** `OPEN`",
        "- **MIDV-500 M2:** `UNVERIFIED`",
        f"- **Manifest SHA-256:** `{manifest_sha256}`",
        "",
        "## Synthetic Regression Summary",
        "",
        f"- **Samples evaluated (valid synthetic GT):** `{reg_metrics.valid_gt_count}`",
        f"- **Detected count:** `{reg_metrics.detected_count}`",
        f"- **Mean IoU (synthetic):** `{reg_metrics.mean_iou:.4f}`",
        f"- **Median IoU (synthetic):** `{reg_metrics.median_iou:.4f}`",
        f"- **Acc@0.85 (synthetic):** `{reg_metrics.acc_at_0_85:.4f}`",
        f"- **Mean NCE (synthetic):** `{reg_metrics.mean_nce:.4f}`",
        "",
        "## Blocked / Deferred Real-Dataset Scope",
        "",
        (
            "- **Blocked datasets:** `midv500`, `mendeley` "
            "(`REAL_DATASET_RUNNER_NOT_AUTHORIZED`)"
        ),
        (
            "- **missing_data:** `real_dataset_iou: null`, "
            "`real_dataset_clipped_safety_audit: null`, "
            "`empirical_confidence_calibration_ece: null`"
        ),
        "",
        (
            "> **Notice:** Synthetic fixtures only. Does not validate real-world "
            "accuracy, calibrate statistical confidence, or select a production "
            "detector."
        ),
    ]
    eval_md_path.write_text("\n".join(eval_md_lines) + "\n", encoding="utf-8")

    return {
        "manifest_json": str(manifest_path),
        "benchmark_report_json": str(bench_json_path),
        "stage_timings_csv": str(bench_csv_path),
        "benchmark_report_md": str(bench_md_path),
        "evaluation_summary_json": str(eval_summary_json),
        "evaluation_report_md": str(eval_md_path),
        **eval_artifacts,
    }
