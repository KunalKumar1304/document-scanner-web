# Phase 7 — Stage 4 Implementation & Closure Report (Synthetic Regression, Benchmarks & Reporting)

**Stage:** Stage 4 — Synthetic Regression, Stage-Level Benchmarking & Evaluation Reporting  
**Date:** `2026-12-27`  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` *(sole authoritative requirements baseline)*  
**Plan Reference:** `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md`  
**Status:** **`CLOSED` — `PASS WITH MINOR FINDINGS` (`2026-12-27`)**

---

## 1. Requirements Implemented (Stage 4 Scope Only)

| Req ID | Status | Summary |
| :--- | :---: | :--- |
| **F98** Stage-Level Benchmarking | Closed (Synthetic-Only) | Measures warm-up (`>= 3`), median, mean, min, max, P05, P95 wall-clock latency (`time.perf_counter()`), CPU median (`statistics.median()`) / mean (`statistics.fmean()`), `tracemalloc` Python heap peak, and 64-bit Windows/POSIX OS RSS (`rss_status`) across `detect`, `warp_preview`, `warp_full_res`, `enhance_custom`, `export_jpeg`, `export_png`, `export_pdf`, and `end_to_end_pipeline`. |
| **F108** Regression Tests | Closed | Golden synthetic suite (`tests/integration/test_phase7_regression.py`) verifies deterministic detection tolerances (`mean IoU >= 0.90`, `Acc@0.85 == 1.0`, `mean NCE <= 0.03`), `F96` gating, pixel-exact orthogonal rotations (`+90°`/`-90°`/`-180°`), foreshortened portrait/landscape `a4`/`letter` aspect ratios, signed deskew accuracy (`±0.5°`), `F35`/`F39`–`F41`/`F44` enhancement parity, JPEG EXIF stripping + decoded JPEG/PNG dimensions + PDF size, and intentional degradation detection. |
| **F109** Performance Tests | Closed | Automated performance & CLI suite (`tests/performance/test_phase7_benchmarks.py`) verifies warm-up/P95/memory/RSS invariants, deterministic SHA-256 manifests, JSON/CSV/Markdown numeric parity, empty/whitespace/null-byte/non-directory path rejection, consistent `--warmup-runs`/`--repetitions` validation across all CLI modes, and hard-disabled `--mode real-dataset` gating. |
| **F110** Evaluation Reports | Closed | Emits tagged JSON, CSV, and Markdown benchmark and evaluation reports (`phase7_stage4_benchmark_v1.1` / `phase7_stage4_evaluation_v1.1`) under `results/benchmarks/` and `results/evaluation/` with explicit `dataset_id: "synthetic_phase7_stage4"`, `synthetic_only: true`, `detector_is_provisional: true`, `real_dataset_authorized: false`, `pipeline_id`, `pipeline_version`, `blk_p6_01_status: "OPEN"`, `m2_licensing_status: "UNVERIFIED"`, `blocked_real_datasets`, `missing_data`, and methodology caveats. |

---

## 2. Independent Audit Findings Remediated (All 6 Resolved & Verified)

| Finding | Severity | Status | Resolution & Independent Verification Summary |
| :--- | :---: | :---: | :--- |
| **M-S4-01** Windows RSS collection | Medium | **RESOLVED** | `_read_process_rss_bytes()` in `scripts/benchmark/stage_benchmark.py` (`L243-L308`) uses isolated `ctypes.WinDLL("kernel32", use_last_error=True)` with explicit `argtypes`/`restype` for `GetCurrentProcess` (`wintypes.HANDLE`) and `K32GetProcessMemoryInfo` (with `psapi.GetProcessMemoryInfo` fallback), returning `available` / `available_peak_only` / explicit `unavailable:...`. Independently verified 64-bit `PROCESS_MEMORY_COUNTERS` layout (`sizeof = 72`, exact field offsets), live call `(47710208, 47710208, 'available')`, and `rss_status = "available"` across all 8 stages. |
| **M-S4-02** Synthetic evaluation provenance | Medium | **RESOLVED** | `_emit_stage4_tagged_eval_artifacts()` (`L676-L784`) re-tags closed `evaluation/` outputs via a staging temp dir without modifying `evaluation/`. Independently verified zero bare `"midv500"` dataset/aggregation keys across all 4 JSONs (`manifest.json` has zero `midv` hits; other JSONs reference `midv500` only in `blocked_real_datasets` or the transparent `internal_schema_adapter_note` / `reproducibility.notes`). CSVs and Markdown carry synthetic provenance and provisional detector identity/version. |
| **L-S4-01** Statistical reporting | Low | **RESOLVED** | CPU median uses `statistics.median()` (mean via `statistics.fmean()`). `warmup_runs=3` and `measurement_repetitions=5` appear in JSON/CSV/Markdown. Verified warm-ups are excluded in `evaluation/benchmarks/worker_isolation.py` (`L202-L222`). `statistical_notes` explicitly discloses that `P05`/`P95` at small `n` (`n=5`) are descriptive only, not statistically robust tail percentiles. |
| **L-S4-02** Benchmark methodology | Low | **RESOLVED** | Pass 1 wall-clock timing (`time.perf_counter()`, `tracemalloc` off), Pass 2 CPU timing (`time.process_time()`, `tracemalloc` on, 12-thread sum, Windows `~15.625 ms` quantization), Python heap peak (`tracemalloc_peak_bytes`, excludes native C++/OpenCV buffers), and OS process RSS are separated and disclosed. `warp_full_res` and `end_to_end_pipeline` are aligned to `rotation_deg=0.0, auto_align=True, preview_only=False`; `input_shape` and `operation_detail` are emitted. |
| **L-S4-03** Regression assertion quality | Low | **RESOLVED** | Verified against `backend/app/scanner/homography.py` (`L260-L287`) that `estimate_residual_skew_deg` returns CW-positive correction matching `true_skew`. `tests/integration/test_phase7_regression.py` (`L162-L289`) verifies signed `±3.0°` deskew (`<= 0.5°`), blank guard, `np.array_equal` for `+90°`/`-90°`/`-180°`, foreshortened portrait/landscape `a4`/`letter` ratios, JPEG EXIF stripping (`len(getexif()) == 0`, no `info["exif"]`), decoded JPEG/PNG dimensions, and PDF `size_bytes > 1000`. `tests/performance/test_phase7_benchmarks.py` (`L95-L216`) verifies exact Markdown backtick tags and JSON ↔ CSV ↔ Markdown numeric parity. |
| **L-S4-04** CLI and manifest validation | Low | **RESOLVED** | `scripts/benchmark/run_benchmark.py` (`L99-L105`, `L182-L194`, `L216-L226`) rejects empty/whitespace/null-byte paths, validates `--bootstrap-resamples`, `--seed`, `--warmup-runs`, and `--repetitions` prior to mode dispatch, and narrows `except Exception` to `(ValueError, TypeError, OSError, RuntimeError, AssertionError, ContractValidationError)`. Every `per_sample` entry (`stage_benchmark.py:L1218-L1232`) carries `dataset_id`, `pipeline_id`, `pipeline_version`, `synthetic_only`, and `detector_is_provisional`. |

---

## 3. Files Modified & Regenerated (Prior to Documentation-Only Closure)

- `scripts/benchmark/stage_benchmark.py` — Stage 4 implementation and remediation (`phase7_stage4_benchmark_v1.1` / `phase7_stage4_evaluation_v1.1`).
- `scripts/benchmark/run_benchmark.py` — CLI extension (`--mode synthetic-stage-benchmark`), `_parse_non_empty_path`, unified validation, narrowed exception tuple.
- `tests/integration/test_phase7_regression.py` — Golden synthetic regression suite (`F108`).
- `tests/performance/test_phase7_benchmarks.py` — Stage-level benchmark, provenance, RSS, parity, and CLI validation suite (`F98`, `F109`, `F110`).
- `Documentation/Phase7/STAGE4_IMPLEMENTATION_REPORT.md` — Formal closure record (`2026-12-27`).
- `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md` — Stage 4 status updated to formally `CLOSED` (`PASS WITH MINOR FINDINGS`; Stages 1–3 closure records untouched).

Runtime-generated gitignored artifacts (unchanged during documentation-only closure):
- `results/benchmarks/benchmark_report.json`, `stage_timings.csv`, `benchmark_report.md`
- `results/evaluation/evaluation_summary.json`, `evaluation_report.md`, `experiment_record.json`, `sample_results.csv`, `summary_metrics.csv`, `synthetic_fixtures/manifest.json`

---

## 4. Regenerated Synthetic Benchmark & Evaluation Evidence (`phase7_stage4_synthetic_001`)

*(Generated via `python scripts/benchmark/run_benchmark.py --mode synthetic-stage-benchmark --output-dir results --benchmark-dir results/benchmarks --evaluation-dir results/evaluation --warmup-runs 3 --repetitions 5`; **synthetic fixtures only** — manifest SHA-256 `de2ea85a3ceeff26a4de1e11260fbf3d2c6f999f9d55611367e6d3dca55becc7`, UTC `2026-12-27T05:07:11+00:00`, Windows-11 `10.0.26300-SP0` / Python `3.13.15` / OpenCV `5.0.0.93` (`threads=12`) / NumPy `2.2.6` / Pillow `12.3.0`.)*

### Synthetic Evaluation Summary (`dataset_id = "synthetic_phase7_stage4"`, `6` fixtures)
- `detected_count = 6/6`, `mean_iou = 0.9960` (`0.995968`), `median_iou = 0.9968` (`0.996759`), `acc_at_0_75 = 1.0`, `acc_at_0_85 = 1.0`, `acc_at_0_90 = 1.0`, `mean_nce = 0.0008` (`0.000768`).
- `cluster_bootstrap_iou_ci.synthetic_phase7_stage4.population_iou_ci.point_estimate = 0.9959679185969356` (`n_samples = 6`, `n_clusters = 6`).
- `blocked_real_datasets = ["midv500", "mendeley"]` (`REAL_DATASET_RUNNER_NOT_AUTHORIZED`).

### Stage Timings & Memory (`3` discarded warm-ups, `5` measured repetitions; Windows RSS: `available`)

| Stage | Input Shape | Wall Median (ms) | Wall P95 (ms)* | CPU Median (ms)** | Python Heap Peak (KiB) | Process Peak RSS |
| :--- | :---: | ---: | ---: | ---: | ---: | :--- |
| `detect` | `1440x1080x3` | `18.714` | `19.359` | `15.625` | `10801.3` | `98.7 MiB` (`available`) |
| `warp_preview` | `1440x1080x3` | `1.480` | `1.769` | `0.000` | `2451.2` | `98.7 MiB` (`available`) |
| `warp_full_res` | `1440x1080x3` | `33.285` | `33.550` | `203.125` | `9864.0` | `98.7 MiB` (`available`) |
| `enhance_custom` | `1100x760x3` | `471.980` | `481.193` | `484.375` | `21230.3` | `98.7 MiB` (`available`) |
| `export_jpeg` | `1100x760x3` | `8.530` | `8.727` | `15.625` | `2451.8` | `98.7 MiB` (`available`) |
| `export_png` | `1100x760x3` | `88.885` | `91.085` | `93.750` | `2451.0` | `98.7 MiB` (`available`) |
| `export_pdf` | `1100x760x3` | `37.584` | `38.324` | `46.875` | `2452.0` | `101.0 MiB` (`available`) |
| `end_to_end_pipeline` | `1440x1080x3` | `578.789` | `584.996` | `671.875` | `23681.1` | `101.0 MiB` (`available`) |

*\*Descriptive values (`n=5`); not statistically robust tail percentile estimates.*  
*\*\*Multi-threaded `time.process_time()` (12 threads) in Pass 2 with `tracemalloc` active; Windows timer resolution quantized to `~15.625 ms`.*

---

## 5. Verification & Independent Read-Only Review Evidence

*(No code tests or benchmarks were re-run during documentation-only closure. Results below preserve the exact remediation run and independent read-only review outputs.)*

### Remediation Suite Verification
| Check | Exact Result |
| :--- | :--- |
| Stage 4 Targeted Tests (`test_phase7_regression.py`, `test_phase7_benchmarks.py`) | Exit `0` — **`7 passed in 27.64s`** |
| Stage 4 CLI Regeneration (`--mode synthetic-stage-benchmark`) | Exit `0` — `status: "ok"`, `9` artifacts emitted |
| Stage 4 Ruff Format & Lint (`stage_benchmark.py`, `tests/integration`, `tests/performance`) | Exit `0` — `3 files already formatted`, `All checks passed!` |
| CLI `run_benchmark.py` Ruff Check | Exit `1` — `18` pre-existing Phase 3 findings (`6` `E402`, `12` `E501`); zero new lint defects |
| Evaluation Unit Suite (`evaluation/tests`) | Exit `0` — **`Ran 102 tests in 3.681s` (`OK`)** |
| Backend Ruff Format & Lint (`app`, `tests`) | Exit `0` — `43 files already formatted`, `All checks passed!` |
| Full Backend Regression (`backend/pytest -q`) | Exit `0` — **`164 passed, 1 warning in 12.52s`** (`StarletteDeprecationWarning`) |

### Independent Read-Only Review Spot-Checks (`2026-12-27`)
- **64-bit Windows `PROCESS_MEMORY_COUNTERS`:** `sizeof = 72`; offsets `cb: 0`, `PageFaultCount: 4`, `PeakWorkingSetSize: 8`, `WorkingSetSize: 16`, `QuotaPeakPagedPoolUsage: 24`, `QuotaPagedPoolUsage: 32`, `QuotaPeakNonPagedPoolUsage: 40`, `QuotaNonPagedPoolUsage: 48`, `PagefileUsage: 56`, `PeakPagefileUsage: 64`; `c_void_p`/`HANDLE`/`c_size_t` = `8` bytes; `BOOL`/`DWORD` = `4` bytes. Live `_read_process_rss_bytes()` returned `(47710208, 47710208, 'available')`.
- **Manifest & PNG integrity:** Recomputed `manifest_sha256` matches `de2ea85a3ceeff26a4de1e11260fbf3d2c6f999f9d55611367e6d3dca55becc7`; all `6/6` PNG `image_sha256` digests match files on disk.
- **Provenance & metric parity:** Recursive case-insensitive `midv` scan verified zero bare `"midv500"` keys; wall median/mean match `statistics.median`/`statistics.fmean` across all 8 stages; `benchmark_report.json` ↔ `stage_timings.csv` and `evaluation_summary.json` ↔ `experiment_record.json` ↔ `summary_metrics.csv` ↔ `sample_results.csv` ↔ `cluster_bootstrap_iou_ci` match exactly.
- **Compatibility & invariants:** `run_benchmark.py --mode dry-run-synthetic --output-dir <temp> --seed 42` exited `0` (`10` seen, `4` valid GT, `6` excluded); `--mode real-dataset` (no evidence) exited `2` (`D7_LICENSING_GATE_BLOCKED`); `REAL_DATASET_RUNNER_NOT_AUTHORIZED` intact (`L293-L297`). Active detector verified `provisional_classical_seg_contour_v1` / `0.1.0-provisional` / `is_provisional=True`; zero `cv2.Canny`/`cv2.Sobel` in `backend/app/detection/classical.py`. `backend/requirements.txt` (8 packages) and `frontend/package.json` unchanged.

---

## 6. Accepted Low Residuals & Preserved Limitations

### Five Accepted Low Residuals (Documented, Non-Blocking)
- **`L-S4-REV-01` (Low):** `benchmark_report.md` header `RSS Availability` reads `stage_rows[-1].memory.rss_status` (`stage_benchmark.py:L1143`) rather than aggregating across all 8 rows (per-row values remain shown in the Markdown table and CSV).
- **`L-S4-REV-02` (Low):** Standalone CSV completeness — `stage_timings.csv` (`L1082-L1104`) omits `dataset_id`, `real_dataset_authorized`, `blk_p6_01_status`, `m2_licensing_status`, and `manifest_sha256`; `sample_results.csv` (`L735-L740`) omits `real_dataset_authorized`. Every row still carries `synthetic_only=true`, `detector_is_provisional=true`, and pipeline identity/version.
- **`L-S4-REV-03` (Low):** `manifest_sha256` (`L472-L477`) hashes `manifest_version` and `entries` (including per-entry `synthetic_only` and `image_sha256`), **not** top-level `manifest.json` envelope metadata (`dataset_id`, `detector_is_provisional`, `pipeline_id`, `pipeline_version`, `seed`).
- **`L-S4-REV-04` (Low):** `_validate_directory_arg()` (`L321-L325`) rejects whitespace-only `str` inputs but not whitespace-only `Path("   ")` objects passed directly via the Python API (CLI parses via `_parse_non_empty_path(raw: str)`).
- **`L-S4-REV-05` (Low):** In `dry-run-synthetic`, `run_benchmark.py` (`L319-L320`) validates custom `--warmup-runs`/`--repetitions` prior to mode dispatch while continuing to populate `EvaluationConfig` with `DEFAULT_WARMUP_RUNS`/`DEFAULT_MEASUREMENT_REPETITIONS`.

### Preserved Informational & Environmental Limitations
- **`I-S4-01`:** Upstream Stage 1 pure-Python connected-component despeckling loop in `backend/app/enhancement/pipeline.py` drives `enhance_custom` (`~472 ms` of `~579 ms` end-to-end synthetic latency); left untouched per Stage 4 scope boundary.
- **`runtime_environment.ram_bytes`:** Remains `null` (originates in closed stdlib-only `evaluation/benchmarks` helper; process-level RSS is collected natively on 64-bit Windows).
- **Windows CPU timing quantization:** `time.process_time()` aggregates across 12 OpenCV threads and is quantized to `~15.625 ms` (64 Hz) OS timer ticks.
- **Descriptive percentiles:** `P05`/`P95` are descriptive measurements with `n=5` repetitions, not statistically robust tail percentile estimates.
- **`StarletteDeprecationWarning`:** Pre-existing FastAPI/Starlette test-client warning preserved unchanged.
- **Pre-existing `run_benchmark.py` Ruff items:** `18` pre-existing Phase 3 `E402`/`E501` items (`L19–L41`, `L45`, `L115`, `L168`, `L174`, `L247–L295`).

---

## 7. Governance Confirmation & Formal Closure Verdict

- **Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` remains authoritative.
- **Detector Identity Preserved:** `pipeline_id="provisional_classical_seg_contour_v1"`, `pipeline_version="0.1.0-provisional"`, `is_provisional=True`.
- **Mandatory Gates Preserved:** `BLK-P6-01 = OPEN`; MIDV-500 licensing `M2 = UNVERIFIED`; `REAL_DATASET_RUNNER_NOT_AUTHORIZED`; `real_dataset_authorized: false`; no production detector lock-in; zero new dependencies (`SciPy`, `scikit-image`, `psutil` deferred); zero real-dataset execution; Stages 1–3 closure records untouched; zero Git operations performed.
- **Formal Closure Verdict (`2026-12-27`):** **`CLOSED — PASS WITH MINOR FINDINGS`** *(authorized by explicit user approval following independent read-only review).*
- **Next Step:** **STOP.** Do not begin another phase or real-dataset evaluation without separate explicit authorization.
