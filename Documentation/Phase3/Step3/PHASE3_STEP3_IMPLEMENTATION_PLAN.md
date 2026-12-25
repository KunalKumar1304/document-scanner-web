# Phase 3 — Step 3: Benchmark Harness Implementation Plan

- **Project:** Document Scanner App V2
- **Phase:** 3 — Classical Computer Vision Algorithm Benchmarking
- **Status:** **REVISED PROPOSED PLAN — AWAITING USER REVIEW & APPROVAL**
- **Note:** Zero implementation files or tests have been created. No benchmarking has been executed.

---

## 1. Ordered Implementation Stages

| Stage | Objective | Planned Modules / Artifacts (Future) | Dependencies | Acceptance Criteria |
|---:| :--- | :--- | :--- | :--- |
| **1. Core Contracts & Schema** | Define typed dataclasses/schemas for `NormalizedEvaluationRecord`, `OutcomeTaxonomy`, `ExperimentRecord`, and comparability guards. | `contracts.py`, `taxonomy.py` | None | Schema validates valid/invalid samples deterministically; rejects missing required fields; preserves original + normalized coords. |
| **2. Coordinate & Geometry Engine** | Implement EXIF orientation transforms (`1, 3, 6, 8`), double-correction guard, polygon validity checks, continuous IoU, and cyclic corner correspondence (`Acc@{0.75, 0.85, 0.90}`). | `coordinates.py`, `geometry.py`, `metrics.py` | Stage 1 | Passes unit tests for all 4 EXIF orientations, all 4 cyclic shifts + CW/CCW reversals, bowtie rejection, OOB preservation, and exact IoU edge cases. |
| **3. Dataset Adapters & Manifest Builders** | Implement read-only adapters for **MIDV-500** (preserving 3 strata, excluding 50 templates) and **Mendeley verified subset** (`526` pairs, preserving quarantine log). | `adapters/midv500.py`, `adapters/mendeley.py`, `manifest.py` | Stages 1–2 | Generated manifests match authoritative Step 2 counts exactly (`15,000` / `9,737` / `5,263` / `50 excluded` for MIDV-500; `526` verified / `538` quarantined for Mendeley); SHA-256 verified. |
| **4. Image Loader & Pipeline Adapter Interface** | Implement read-only RGB/RGBA image loader (`exif_applied` tracking) and uniform pipeline adapter wrapper with timeout isolation, exception capture, and `perf_counter` stage hooks. | `image_loader.py`, `pipeline_adapter.py`, `timing.py` | Stages 1–2 | Handles RGB & RGBA cleanly; catches exceptions as `PROCESSING_ERROR` and timeouts as `TIMEOUT` without aborting runs; records CPU/thread controls. |
| **5. Runner, Aggregation & Metadata Manager** | Implement deterministic batch runner, denominator-preserving failure classifier, per-dataset/per-stratum aggregator, clustered bootstrap CI helper, and `experiment_record.json` writer with comparability guard. | `runner.py`, `aggregator.py`, `metadata.py` | Stages 1–4 | Produces reproducible reports on a dry-run mock pipeline; flags mismatched manifest hashes as `NON-COMPARABLE`; no cross-domain pooled headlines. |
| **6. Validation Test Suite** | Author automated unit & integration tests covering all 10 planned test categories from `PHASE3_STEP3_EVALUATION_PROTOCOL.md`. | `tests/evaluation/test_*.py` | Stages 1–5 | All tests pass locally with zero modifications to source datasets. |
| **7. SmartDoc 2015 Integration Slot (Deferred)** | Add read-only adapter + automated audit **only after** SmartDoc 2015 acquisition is approved and completed. | `adapters/smartdoc2015.py` | User acquisition approval | Full integrity & annotation audit passes; manifest frozen with confirmed `CC BY 4.0` notice. |

---

## 2. Key Dependencies & Constraints
- Existing Python 3.13 environment (verify OpenCV/NumPy/Pillow/Shapely availability before deciding whether polygon clipping uses pure-Python Sutherland–Hodgman or an already-installed library; **do not install new packages without approval**).
- Read-only access to `datasets/acquisition/midv500/` and legacy `Document Scanner App/archives/x3nm4cxr83-3.zip`.
- All benchmark outputs written under a dedicated results directory (e.g., `results/benchmarks/phase3/`), never inside dataset directories.
- Primary IoU geometry is restricted to valid convex quadrilaterals. Non-convex and self-intersecting predictions are `INVALID_GEOMETRY`; backend choice remains open.
- Timeout enforcement must use killable process isolation (one worker process per task or a bounded reusable worker process with a hard termination/replacement policy). A thread/future timeout alone is not sufficient because it cannot reliably stop a running native/OpenCV call. The exact worker lifecycle, start method, and timeout budget remain implementation decisions.

---

## 3. Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| Frame autocorrelation in MIDV-500 (`30` frames/clip) | Overconfident CIs if treated as i.i.d. | Group bootstrap CIs by video clip ID; inspect per-category spread. |
| RGBA images (`12` TIFFs in MIDV-500) | Pipeline crash or silent channel drop | Enforce explicit alpha-handling policy in `preprocessing_policy` and test RGBA explicitly. |
| Polygon intersection numerical edge cases | Wrong IoU on collinear/touching/OOB quads | Test against analytical fixtures and degenerate cases in Stage 6. |
| Double EXIF correction on Mendeley | Silent coordinate mismatch & corrupted metrics | Mandatory `exif_applied` boolean guard + unit tests for orientations `1, 3, 6, 8`. |
| Mendeley raw vs. unique count drift | Manifest mismatch against legacy audits | Anchor manifest to Step 3 verified subset (`526`) and document excluded/quarantined counts explicitly. |
| Unverified licensing (MIDV-500) | Accidental redistribution of restricted data | Keep local-only; do not include dataset assets in code, reports, or public releases. |

---

## 4. Unresolved Decisions Requiring User Sign-Off Before Stage 1
1. **Implementation directory location** for the evaluation harness (e.g., `tests/benchmark/` vs. `evaluation/` vs. `scripts/benchmark/`).
2. **Polygon clipping backend:** Pure-Python Sutherland–Hodgman / standard library vs. already-installed OpenCV (`cv2.intersectConvexConvex`) — confirm available packages in the existing environment first.
3. **Timing subset size & timeout budget:** Per-image timeout (e.g., `5s` or `10s`) and repeat count for CPU latency benchmarking.
4. **RGBA handling convention** for 3-channel classical CV pipelines (drop alpha vs. composite onto white background).
5. **MIDV-500 full vs. clip-stratified smoke subset** for rapid iteration before full `15,000`-frame runs.
6. **SmartDoc 2015 acquisition decision:** Whether to acquire now or hold as a deferred add-in slot.
7. **Dataset licensing clearance:** Approve the evidence-based verification procedure and confirm whether benchmark execution may proceed under the verified terms for MIDV-500 and Mendeley; SmartDoc 2015 remains gated until acquired and checked.
