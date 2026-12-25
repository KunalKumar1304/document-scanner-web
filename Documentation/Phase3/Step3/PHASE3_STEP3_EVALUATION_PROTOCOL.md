# Phase 3 — Step 3: Evaluation Protocol & Harness Design

- **Project:** Document Scanner App V2
- **Phase:** 3 — Classical Computer Vision Algorithm Benchmarking
- **Step:** 3 — Evaluation Protocol & Harness Design
- **Mode:** **STRICT PLANNING ONLY** (no implementation, benchmarking, or dataset modifications performed)
- **Date (UTC):** `2026-12-19`
- **Aligned Requirements:** Approved SRS v1.4 (`Documentation/Document_Scanner_App_V2_SRS_v1.4.docx`) and Phase 3 Step 2 consolidated inventory (`datasets/audit/phase3_step2/dataset_inventory.json`).

---

## 1. Objective & Scope

This document defines a reproducible, dataset-independent evaluation protocol and conceptual benchmark harness for comparing classical computer-vision document detection and scanning pipelines. It establishes evaluation contracts, coordinate conventions, EXIF normalization, corner-order-invariant correspondence, geometric metrics, unified failure scoring, performance measurement, reproducibility tracking, and statistical reporting **before** pipeline combinations are finalized or implementation begins.

### Out of Scope for Step 3
- Writing or modifying application source code or evaluation implementation modules.
- Installing, upgrading, or removing Python/Node dependencies.
- Downloading, extracting, modifying, moving, or deleting datasets or legacy archives.
- Executing algorithm benchmarks or generating experimental results.
- Git operations.

---

## 2. Conceptual Evaluation Architecture

The harness is organized into **12 modular conceptual components** (machine-readable specification in `evaluation_architecture.json`). This is a conceptual design only; no modules have been implemented in this step.

| # | Component ID | Responsibility | Primary Dependencies |
|---:| :--- | :--- | :--- |
| 1 | `dataset_adapter` | Maps dataset-specific directory layouts and annotation files into raw records without mutating source files. | None (leaf) |
| 2 | `dataset_manifest` | Produces and verifies immutable, versioned, hash-anchored sample manifests with explicit strata and exclusions. | `dataset_adapter` |
| 3 | `image_loader` | Decodes images read-only (RGB/RGBA), records raw dimensions, channels, EXIF orientation, and file hashes. | `dataset_manifest` |
| 4 | `annotation_normalizer` | Parses raw annotation coordinates, preserves original values, validates numeric/polygon structure, and tracks coordinate-space provenance. | `dataset_manifest` |
| 5 | `coordinate_transform_manager` | Applies deterministic EXIF orientation transforms (1, 3, 6, 8) exactly once, maps raw vs. corrected coordinates, and prevents double correction. | `image_loader`, `annotation_normalizer` |
| 6 | `detection_pipeline_adapter` | Executes a candidate classical CV pipeline through a uniform interface with timeout capture and stage timing hooks. | `image_loader`, `coordinate_transform_manager` |
| 7 | `prediction_validator` | Validates predicted quadrilaterals (finite numeric coords, 4 points, area > 0, no self-intersection, bounds status) without mutating predictions. | `detection_pipeline_adapter` |
| 8 | `geometric_metric_engine` | Computes Polygon IoU, cyclic corner error (mean & max normalized by image diagonal), and `Acc@{0.75, 0.85, 0.90}`. | `coordinate_transform_manager`, `prediction_validator` |
| 9 | `failure_classifier` | Assigns a single canonical outcome taxonomy label per sample and enforces denominator inclusion rules. | `image_loader`, `annotation_normalizer`, `detection_pipeline_adapter`, `prediction_validator` |
| 10 | `performance_measurement_engine` | Captures CPU-only wall-clock latency (`perf_counter`), warm-up/repeat runs, stage timings, memory footprint, and thread/OpenCV controls. | `detection_pipeline_adapter` |
| 11 | `aggregation_reporting_engine` | Computes per-dataset, per-stratum, and diagnostic aggregates with denominators, variability, and uncertainty intervals (no misleading cross-domain pooling). | `geometric_metric_engine`, `failure_classifier`, `performance_measurement_engine` |
| 12 | `experiment_metadata_manager` | Records experiment IDs, manifest hashes, pipeline params, software/hardware env, seeds, timestamps, and comparability guards. | `dataset_manifest`, `aggregation_reporting_engine` |

**Design Principle:** Avoid overengineering. Each component represents a single cohesive stage communicating through plain typed records/dicts (no plugin frameworks or dynamic runtime registries required for Phase 3).

---

## 3. Common Normalized Evaluation Record

Every sample entering evaluation is represented conceptually by one normalized record:

| Field | Type | Description |
| :--- | :--- | :--- |
| `dataset_id` | `str` | Canonical dataset identifier (`midv500`, `mendeley_x3nm4cxr83_3`, future `smartdoc_2015_c1`). |
| `sample_id` | `str` | Unique deterministic identifier scoped to `(dataset_id, relative_subdir, stem)`. |
| `image_path` | `str` | Read-only relative path from dataset root (POSIX separators). |
| `image_width` | `int` | Width `W` of the **EXIF-corrected** image in pixels (`> 0`). |
| `image_height` | `int` | Height `H` of the **EXIF-corrected** image in pixels (`> 0`). |
| `image_channels` | `int` | Decoded channel count (e.g., `3` for RGB, `4` for RGBA). |
| `image_mode` | `str` | Source color mode (`RGB`, `RGBA`, etc.) preserved before any pipeline conversion. |
| `annotation_source` | `str \| null` | Relative path to original annotation file (null if absent). |
| `annotation_coordinate_space` | `enum` | `raw_image_space`, `exif_corrected_space`, `ambiguous_unresolved`, or `none`. |
| `exif_orientation` | `int \| null` | Original EXIF Tag 274 value (`1, 3, 6, 8`, or `null` if absent). |
| `exif_applied` | `bool` | Whether the image loader applied an EXIF transform (prevents double correction). |
| `raw_corners_original` | `list[[x,y]] \| null` | Unmodified original coordinates exactly as stored on disk. |
| `ground_truth_corners` | `list[[x,y]] \| null` | Four numeric corners in **EXIF-corrected** normalized image coordinate space. |
| `ground_truth_polygon` | `dict \| null` | Validated polygon metadata (signed area, winding direction `cw`/`ccw`, convexity, bbox, `in_bounds` flag, `oob_corner_count`). |
| `image_validity` | `enum` | `valid`, `invalid_corrupt`, `unsupported_format`, `zero_byte`, `missing`. |
| `annotation_validity` | `enum` | `valid`, `missing`, `invalid_json_or_schema`, `invalid_geometry`, `unresolved_space`. |
| `evaluation_stratum` | `str` | Dataset-specific stratum label (e.g., `in_bounds`, `out_of_bounds`, `verified_individual`, `verified_stratum_inferred`). |
| `exclusion_reason` | `str \| null` | Explicit reason when excluded by protocol (e.g., `template_excluded`, `quarantined_unresolved_space`). |
| `dataset_metadata` | `dict` | Preserved dataset-specific provenance (e.g., MIDV-500 category/clip ID, Mendeley duplicate cluster ID & CSV schema). |

### Data Contract Rules
- **Supported image formats:** TIFF (`.tif`/`.tiff`), JPEG (`.jpg`/`.jpeg`), PNG (`.png`). Extensions checked case-insensitively.
- **RGB and RGBA handling:** Loader must accept both `RGB` (3 channels) and `RGBA` (4 channels). If a downstream classical CV pipeline requires 3-channel input, the pipeline adapter performs deterministic alpha handling (documented explicitly in pipeline config, e.g., compositing on white vs. dropping alpha) and records it in experiment metadata.
- **Dimension & numeric validation:** `W > 0`, `H > 0`; coordinates must be finite real numbers (`int`/`float`, rejecting `bool`, `NaN`, `±Inf`).
- **Polygon validity:** Exactly 4 distinct vertices, strictly positive area (`> 1e-9`), non-self-intersecting, and convex. Non-convex or self-intersecting four-point shapes are classified `INVALID_GEOMETRY` and excluded from geometric scoring; convexity is mandatory for the planned convex-polygon clipping implementations. Record the validation reason.
- **Duplicate sample detection:** Manifest builder detects exact identifier collisions and SHA-256 content duplicates (preserving cluster IDs so correlated duplicates are traceable).
- **Missing annotation / invalid image:** Never silently dropped. Classified explicitly as `INVALID_ANNOTATION` or `INVALID_IMAGE` and recorded in manifest diagnostics.

---

## 4. Coordinate System Convention

**Adopted Normalized Image Coordinate System:**
- Origin `(0, 0)` at the **top-left**.
- Positive `X` points **right**; positive `Y` points **down**.
- Coordinates reference the **EXIF-corrected** image of width `W` and height `H`.
- **No silent clamping:** Out-of-bounds coordinates (e.g., `x < 0`, `x >= W`, `y < 0`, `y >= H`) are preserved verbatim.

### Continuous Image-Boundary vs. Pixel-Center Coordinates
**Decision:** Adopt **continuous image-boundary coordinates** where the image canvas spans `[0, W] × [0, H]` (with integer pixel indices occupying `[0, W-1] × [0, H-1]` for discrete bounds checks `0 <= x < W` and `0 <= y < H`, consistent with the MIDV-500 audit).

**Rationale & Consequences:**
- Polygon intersection and union areas (via continuous Sutherland–Hodgman / Shapely-equivalent polygon clipping) are invariant to sub-pixel float coordinates and match projective homography annotations (like MIDV-500).
- Switching to pixel-center convention shifts boundaries by `±0.5 px`, which changes IoU negligibly on `1080 × 1920` documents (`< 0.001` typical) but would introduce inconsistent comparisons against audit bounds (`0 <= x < W`, `0 <= y < H`) unless documented globally.
- Therefore, discrete pixel-index bounds (`0 <= x < W`, `0 <= y < H`) are used strictly for the `in_bounds` / `out_of_bounds` stratum classification (matching the accepted MIDV-500 audit), while polygon area/IoU/corner-error math operates in continuous float coordinates.

---

## 5. EXIF & Annotation Normalization Protocol

1. **Supported EXIF Orientation Tag (274) mappings** use the adopted continuous image-boundary coordinate convention (image width `W_raw`, height `H_raw`; domain `[0, W_raw] × [0, H_raw]`). These mappings transform geometric boundary coordinates, not discrete pixel-index locations:
   - **Orientation `1` (Normal):** Identity `(x, y) → (x, y)`; corrected size `(W_raw, H_raw)`.
   - **Orientation `3` (Rotate 180°):** `(x, y) → (W_raw - x, H_raw - y)`; corrected size `(W_raw, H_raw)`.
   - **Orientation `6` (Rotate 90° CW):** `(x, y) → (H_raw - y, x)`; corrected size `(H_raw, W_raw)`.
   - **Orientation `8` (Rotate 270° CW / 90° CCW):** `(x, y) → (y, W_raw - x)`; corrected size `(H_raw, W_raw)`.
   - Corrected dimensions are `(W_raw, H_raw)` for orientations `1` and `3`, and `(H_raw, W_raw)` for orientations `6` and `8`.
   - Other EXIF values (`2, 4, 5, 7`) or invalid metadata are flagged explicitly and quarantined unless verified.
   - Pixel-library transpose operations act on discrete pixel indices and may internally use `W-1` / `H-1`; annotation geometry must use the boundary-coordinate mappings above. Tests must verify that decoded image orientation and transformed boundary coordinates describe the same displayed image.
2. **Preventing Double EXIF Correction:**
   - The `image_loader` tracks `exif_applied: bool`. Once pixels are transposed into corrected space, no downstream pipeline adapter may call an EXIF-transpose helper again.
3. **Coordinate-Space Provenance:**
   - `raw_image_space`: annotations authored in raw un-transposed pixel space → transform corners by the EXIF mapping into corrected space.
   - `exif_corrected_space`: annotations already authored in corrected pixel space → keep coordinates unchanged (identity).
   - `ambiguous_unresolved`: cannot be verified deterministically → quarantine (`EXCLUDED_BY_PROTOCOL`).
4. **Mendeley Preservation:** Retain the exact Step 3 verified coordinate-space decisions (`corrected_direct`, `missing_exif_visual_identity`, `raw_transformed`) from the legacy audit; never override them heuristically.
5. **Original + Normalized Preservation:** Always store both `raw_corners_original` and `ground_truth_corners` in the normalized record.

---

## 6. Corner Correspondence Policy

Because datasets do not guarantee consistent starting vertices (e.g., MIDV-500 has 17 frames where `quad[0]` is not centroid-top-left), evaluation must be **cyclic-order invariant**:
- Support both CW and CCW winding by normalizing candidate polygon cycles (4 cyclic shifts for same winding, plus 4 cyclic shifts of the reversed cycle when comparing against a prediction of opposite winding).
- **Only adjacency-preserving cyclic shifts (and single reversal) are permitted** — arbitrary permutations that twist a quadrilateral into a bowtie/self-intersecting shape are **forbidden**.
- Full mathematical formulas are specified in `evaluation_metrics_specification.md`.

---

## 7. Failure Handling & Unified Outcome Taxonomy

| Outcome | In Valid-GT Denominator? | IoU Score | Corner Error Score | Description |
| :--- | :---: | :---: | :---: | :--- |
| `SUCCESS` | Yes | Computed `[0, 1]` | Computed `>= 0` | Valid 4-corner prediction evaluated against valid GT. |
| `NO_DETECTION` | Yes | `0.0` | Penalized / excluded from conditional success-only corner error (reported separately) | Pipeline returned no document candidate. |
| `INVALID_GEOMETRY` | Yes | `0.0` | Not computed (counted as failure) | Prediction failed 4-point, finite-coord, positive-area, or non-self-intersection check. |
| `OUT_OF_BOUNDS_PREDICTION` | Yes | Computed `[0, 1]` + flagged | Computed + flagged | Valid quadrilateral geometry whose corners extend outside `[0, W) × [0, H)`. |
| `PROCESSING_ERROR` | Yes | `0.0` | Not computed (counted as failure) | Unhandled runtime exception inside pipeline adapter (never silently dropped). |
| `TIMEOUT` | Yes | `0.0` | Not computed (counted as failure) | Pipeline exceeded configured per-image timeout budget. |
| `INVALID_IMAGE` | No (reported separately) | N/A | N/A | Source image unreadable/corrupt; GT-side failure, not prediction error. |
| `INVALID_ANNOTATION` | No (reported separately) | N/A | N/A | Source GT missing/corrupt/invalid geometry; never conflated with model errors. |
| `EXCLUDED_BY_PROTOCOL` | No (reported separately) | N/A | N/A | Deliberately excluded by dataset policy (e.g., 50 MIDV-500 templates, 538 Mendeley quarantined). |

**Critical rule:** Predictions that fail (`NO_DETECTION`, `INVALID_GEOMETRY`, `PROCESSING_ERROR`, `TIMEOUT`) **always remain in the denominator** for primary IoU and `Acc@t` metrics, receiving `IoU = 0.0`.

---

## 8. Performance Measurement Protocol

- **Clock:** `time.perf_counter()` (monotonic high-resolution wall-clock timing).
- **Execution Mode:** CPU-only by default (consistent baseline across classical CV algorithms).
- **Controls:** Explicitly pin and record thread counts (`OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `cv2.setNumThreads(...)`) and `cv2.useOptimized()` state.
- **Warm-up & Repeats:** Execute warm-up iterations before timing (e.g., 3 warm-up runs on representative images, excluded from aggregates) and repeat measurements on the timing subset (e.g., 3 repeats per image or controlled timing pass) to estimate median and spread.
- **Stage-Level Breakdown:** Measure separately:
  1. `preprocessing_ms`
  2. `detection_ms`
  3. `candidate_extraction_ms`
  4. `geometry_refinement_ms`
  5. `postprocessing_ms`
  6. `total_pipeline_ms` (end-to-end latency excluding disk I/O unless reported separately).
- **Resolution Policy:** Record both native image resolution and any internal working resolution used by the pipeline. Never let an adapter silently resize ground truth without scaling predictions back into EXIF-corrected native image coordinates.
- **Memory Measurement:** Record peak resident set size (`RSS` / `tracemalloc` for Python allocations) on a documented representative subset; note native OpenCV C++ allocations are captured via OS RSS, not `tracemalloc` alone.
- **Environment Capture:** CPU model, core count, RAM, OS, Python version, OpenCV/NumPy/Pillow versions.

---

## 9. Reproducibility & Experiment Tracking

Every future benchmark run must emit an immutable `experiment_record.json` containing:
- `experiment_id` (unique deterministic/UUID tag)
- `dataset_id`, `manifest_version`, `manifest_sha256`
- `pipeline_id`, `pipeline_version`, `algorithm_parameters`
- `preprocessing_policy` (including RGBA handling and working resolution)
- `software_versions` (Python, OpenCV, NumPy, Pillow, OS)
- `hardware_profile` (CPU, RAM, core count)
- `thread_controls` (OpenCV threads, optimization flags)
- `random_seeds` (explicit `null` if fully deterministic)
- `input_image_hashes` (manifest-level SHA-256 reference; per-image hashes in manifest)
- `start_timestamp_utc`, `end_timestamp_utc`
- `metrics_summary`, `failure_counts`, `stage_timings`
- `output_artifact_references`

**Comparability Guard:** Before comparing two experiments, the reporting engine must assert matching `(dataset_id, manifest_sha256, evaluation_stratum, coordinate_convention, metric_spec_version)`. Mismatched runs must be flagged **NON-COMPARABLE** rather than silently tabulated side-by-side.

---

## 10. Statistical Reporting Rules

- Report **per-dataset** and **per-stratum** tables independently (never compute a single pooled headline average across ID cards, smartphone photos, and A4 sheets without explicit domain warning).
- Always display `N_denominator`, `N_success`, `N_failure`, and per-outcome failure percentages beside every metric.
- Report both central tendency and variability: **mean**, **median**, **IQR**, **P05/P95**, and **min/max** where applicable.
- Uncertainty reporting: recommend bootstrap confidence intervals (95% CI) **clustered by video clip / duplicate group** (especially for MIDV-500 where 30 frames share a clip, and Mendeley where duplicates exist) to avoid overconfident intervals caused by frame autocorrelation.
- Include optional **confidence-versus-IoU** diagnostics only for pipelines that expose meaningful confidence scores; do not fabricate pseudo-confidence scores for pipelines without one.

---

## 11. Planned Testing Strategy (Not Implemented Yet)

Future unit and integration tests before running any benchmark:
1. EXIF orientations `1, 3, 6, 8` corner & dimension transformations (including inverse/round-trip checks and double-correction guard).
2. Coordinate normalization preserving original values and refusing silent clamping.
3. Cyclic corner-order invariance across all 4 shifts and CW/CCW reversals.
4. Rejection of twisted/bowtie permutations and self-intersecting polygons.
5. Polygon IoU accuracy on exact-match (`1.0`), disjoint (`0.0`), partial-overlap, and out-of-bounds quads.
6. Unified failure scoring (`NO_DETECTION`, `INVALID_GEOMETRY`, `PROCESSING_ERROR`, `TIMEOUT` → `IoU = 0.0` in denominator).
7. RGB and RGBA image loading without crashes.
8. Manifest integrity checks (SHA-256 verification, duplicate detection, template exclusion).
9. Reproducible aggregation and comparability-guard rejection of mismatched manifest hashes.
10. Timing instrumentation sanity (stage sums vs. total latency, warm-up exclusion).

### Geometry Backend Compatibility
The initial harness contract accepts only finite, simple, convex quadrilaterals for primary polygon IoU. This makes both `cv2.intersectConvexConvex` and a Sutherland–Hodgman implementation with a convex clip polygon suitable candidates. The backend remains an implementation decision and must be selected only after checking already-installed dependencies; no package installation is implied. Backend tests must cover vertex winding, collinear edges, edge-touching, disjoint polygons, and out-of-bounds coordinates.
