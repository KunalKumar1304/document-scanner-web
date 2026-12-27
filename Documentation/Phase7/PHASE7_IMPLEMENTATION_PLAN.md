# Phase 7 — Consolidated Implementation Plan

**Document:** `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md`  
**Phase:** 7 — Advanced Detection, Geometry, Enhancement, Manual Adjustment & Synthetic Verification (V2)  
**Status:** **STAGE 1 CLOSED; STAGE 2 CLOSED (`PASS WITH MINOR FINDINGS` — Option A); STAGE 3 CLOSED (`PASS`); STAGE 4 CLOSED (`PASS WITH MINOR FINDINGS` — Synthetic-Only)**  
**Date:** `2026-12-27`  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` *(sole authoritative requirements baseline)*  
**Prior Closure Reference:** `Documentation/Phase6/PHASE6_CLOSURE_REPORT.md` *(Phase 6 formally closed: `PASS WITH MINOR FINDINGS`; `BLK-P6-01` OPEN)*

---

## 1. Purpose, Authorization, and Scope Boundaries

This document defines a single, consolidated, dependency-ordered implementation plan for **Phase 7** of Document Scanner App V2, strictly scoped to the applicable **SRS v1.3** requirements.

### Authorization
- **Historical authorization:** Planning-document creation was initially authorized alone. Stage 1, Stage 2 (Option A), and Stage 3 were subsequently authorized, verified, independently reviewed, and formally closed; Stage 4 (synthetic-only scope) was subsequently authorized for implementation.
- **Current status:** **Stage 1: CLOSED** (`Documentation/Phase7/STAGE1_IMPLEMENTATION_REPORT.md`); **Stage 2: CLOSED (`PASS WITH MINOR FINDINGS` — Option A)** (`Documentation/Phase7/STAGE2_IMPLEMENTATION_REPORT.md`, `2026-12-27`); **Stage 3: CLOSED (`PASS`)** (`Documentation/Phase7/STAGE3_IMPLEMENTATION_REPORT.md`, `2026-12-27`); **Stage 4: CLOSED (`PASS WITH MINOR FINDINGS` — Synthetic-Only)** (`Documentation/Phase7/STAGE4_IMPLEMENTATION_REPORT.md`, `2026-12-27`); **`BLK-P6-01`: OPEN**; **`M2`: UNVERIFIED**.
- **Not authorized:** Configuration/dependency/dataset changes, real-dataset evaluation, production detector lock-in, subsequent phases (Phase 8+), or Git operations.
- Separate, explicit user authorization is required before beginning any new phase or real-dataset evaluation.

### Mandatory Restrictions
1. **`BLK-P6-01` remains OPEN** (no production detector lock-in).
2. **MIDV-500 licensing status `M2` remains `UNVERIFIED`**.
3. **Real-dataset evaluation is NOT authorized** (`REAL_DATASET_RUNNER_NOT_AUTHORIZED` remains enforced).
4. **No production detector is approved or locked**; active classical detector remains `is_provisional=True`.
5. **No new dependencies** may be added without demonstrated necessity and explicit user approval.
6. **SciPy and scikit-image remain DEFERRED** (see Section 10).
7. **Phase 8–12 functionality is excluded** (batch/multi-page, quality assessment, classification, OCR, deep learning, advanced deployment/packaging).
8. **Optional `F130–F132` and unapproved SRS v1.4 draft requirements are excluded.**
9. **All Phase 6 historical evidence and closure records are preserved unmodified.**

---

## 2. Baseline and Source-of-Truth Documents

| Document | Role | Authority |
| :--- | :--- | :--- |
| `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` | Functional requirements, acceptance criteria, API contracts (`API-07`–`API-10`), dependency notes | **Authoritative baseline** |
| `Documentation/Phase6/PHASE6_CLOSURE_REPORT.md` | Post-Phase 6 readiness audit, regression baseline (backend `117/117`, frontend `82/82`), resolved findings (`L-S2-01`–`L-S2-04`, `L-S3-01`–`L-S3-03`, `L-S4-01`), open `BLK-P6-01` | **Authoritative readiness input** |
| `Documentation/Phase6/STAGE3_CLOSURE_REVIEW_REPORT.md` | Historical Stage 3 closure record | Preserved read-only |
| `Documentation/Document_Scanner_App_V2_SRS_v1.4.docx` | Unapproved draft | **NOT authoritative — ignored** |

**Verified Phase 6 Environment Baseline (read-only reference):**
- Backend: Python `3.13.15`, `fastapi==0.168.1`, `uvicorn==0.58.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.4`, `python-multipart==0.0.32`, `pillow==12.3.0`, `numpy==2.2.6`, `opencv-python-headless==5.0.0.93`.
- Frontend: React + TypeScript strict mode (`erasableSyntaxOnly: true`), Vite, Tailwind CSS, Vitest, ESLint.
- Evaluation: `evaluation/` adapter and harness (`BackendDetectorProvider` operational on synthetic inputs; 3/74 unit tests depend on gitignored `midv500` fixture absent in clone).

---

## 3. SRS v1.3 Requirement Traceability Matrix

All requirement wording and acceptance criteria below are verified directly against `Document_Scanner_App_V2_SRS_v1.3.docx`.

| Req ID | SRS v1.3 Title | Priority | Stage | Verification Type (SRS v1.3) | `BLK-P6-01` Gate | Key Acceptance Summary (SRS v1.3) |
| :--- | :--- | :---: | :---: | :--- | :---: | :--- |
| **F11** | Off-Centre Detection | High | Stage 2 | Pytest + Stratified Benchmark* | Provisional | Detect docs in left/right/top/bottom/corner zones without centre bias. |
| **F12** | Rotated Document Detection | High | Stage 2 | Pytest + Stratified Benchmark* | Provisional | Detect docs at `0/90/180/270°` and oblique angles without orientation bias. |
| **F16** | Boundary-Touch Detection | High | Stage 2 | Pytest + Benchmark* | Provisional | Detect full docs whose edges touch frame borders; clamp to `[0..W-1, 0..H-1]`. |
| **F17** | Clipped Document Detection | High | Stage 2 | Pytest + Clipped Safety Audit* | Provisional | Flag missing-corner docs with `is_clipped: true`, `needs_manual_review: true`, reduced confidence. |
| **F18** | Multiple Document Detection | Medium | Stage 2 | Pytest + Multi-Doc Fixtures | Provisional | Return top-N non-overlapping scored quads (IoU suppression) alongside primary quad. |
| **F19** | Irregular Boundary Handling | Medium | Stage 2 | Pytest + Irregular Fixtures | Provisional | Convex hull / line-fit bridges small notches/curls; expensive refinement gated (`F96`). |
| **F20** | Confidence Scoring | High | Stage 2 | Pytest + Calibration Audit* | Provisional (no real calibration) | Bounded `[0.0, 1.0]` `confidence` + `needs_manual_review`; clipped/degenerate quads capped below auto-accept. |
| **F26** | Orientation Correction | High | Stage 1 | Pytest Unit + Integration | Unblocked | Lossless `90/180/270°` rotations preserve sharpness and swap dimensions cleanly. |
| **F27** | Aspect Ratio Preservation | High | Stage 1 | Pytest Unit | Unblocked | Estimate true width/height under foreshortening; optional A4/Letter ratio fitting; guard zero/inverted dims. |
| **F29** | Automatic Alignment | Medium | Stage 1 | Pytest Unit + Synthetic Skew | Unblocked | Residual skew (`±3°`) aligns within `±0.5°` using projection-profile/line orientation when angle confidence is high. |
| **F35** | Adaptive Threshold | High | Stage 1 | Pytest Unit + Regression | Unblocked | Local adaptive binarization (`{0, 255}`) with odd resolution-scaled `block_size >= 3` and offset `C`. |
| **F39** | CLAHE Enhancement | Medium | Stage 1 | Pytest Unit + Receipt Fixtures | Unblocked | `cv2.createCLAHE` on `L*` (colour) or `Y` (gray) with bounded `clipLimit` and `tileGridSize`. |
| **F40** | Shadow Correction | High | Stage 1 | Pytest Unit + Shadow Fixtures | Unblocked | Background illumination division via large-kernel closing/median blur with epsilon guard. |
| **F41** | Noise Reduction | Medium | Stage 1 | Pytest Unit | Unblocked | Bilateral/median filter (tonal) or bounded morphological despeckling (binary) preserving thin strokes. |
| **F43** | Enhancement Comparison | Medium | Stage 3 | Vitest + Integration | Unblocked | Preset switching and split/side-by-side comparison reusing cached warped baseline (`F95`). |
| **F44** | Custom Enhancement | Medium | Stage 1 + 3 | Pytest + Vitest | Unblocked | Deterministic canonical stage order combining mode, shadow, CLAHE, brightness, contrast, denoise, sharpen. |
| **F45** | Manual Corner Adjustment | High | Stage 3 | Vitest + Integration | Unblocked | Dedicated editable `[TL, TR, BR, BL]` overlay on source image; reject degenerate/non-convex quads (`F102`). |
| **F46** | Drag-and-Drop Corners | High | Stage 3 | Vitest + Browser QA | Unblocked | Pointer/touch drag handles + 2x–4x offset magnifier loupe; live convexity validation (invalid in red). |
| **F47** | Numerical Coordinates | Medium | Stage 3 | Vitest + Pytest API | Unblocked | Exact `(x, y)` numeric inputs + `1/5/20 px` nudge controls synchronized bidirectionally with canvas drag. |
| **F48** | Zoom In | Medium | Stage 3 | Vitest | Unblocked | Zoom up to 400% preserving exact source pixel coordinate mapping; prevent browser page zoom collision. |
| **F49** | Zoom Out | Medium | Stage 3 | Vitest | Unblocked | Zoom out / Fit-to-Screen clamping minimum zoom so document remains usable. |
| **F50** | Pan | Medium | Stage 3 | Vitest | Unblocked | Drag-to-pan on non-handle surface (or Space+drag) when zoomed > 100%, clamped within viewport bounds. |
| **F51** | Reset Corners | High | Stage 3 | Vitest + Pytest | Unblocked | Reset to stored `auto_detected_corners` or full-frame/inset bounds; push prior state onto local undo stack. |
| **F52** | Rotate Image | High | Stage 1 + 3 | Pytest + Vitest | Unblocked | `90/-90/180°` lossless steps and bounded fine free-angle slider `[-45, +45]°` with alignment gridlines. |
| **F53** | Real-Time Preview | Medium | Stage 3 | Vitest + Integration | Unblocked | 100–200 ms debounced live preview + `AbortController` cancellation of superseded requests. |
| **F54** | Recalculate Perspective | High | Stage 1 + 3 | Pytest + Integration | Unblocked | Apply manual corners via `PUT /corners` + `POST /scan` from original source; mark stale downstream outputs. |
| **F87** | Before/After Comparison | Medium | Stage 3 | Vitest + Browser QA | Unblocked | Single / Side-by-Side / Split-Slider modes sharing pan/zoom state without text selection or layout shift. |
| **F89** | Keyboard Shortcuts | Low | Stage 3 | Vitest | Unblocked | Shortcuts (Zoom +/-, Rotate, Undo/Redo, Reset, Apply) + guide; inert when focus is inside editable inputs. |
| **F95** | Pipeline Optimization | High | Stage 1 | Pytest + Stage Timing | Unblocked | Reuse cached warped baseline on enhancement changes; invalidate immediately on corner/rotation/source change. |
| **F96** | Conditional Algorithm Execution | High | Stage 2 | Pytest + Pipeline Benchmark* | Provisional | Gate expensive refinement strictly to low-confidence irregular cases; log executed stage path. |
| **F97** | Processing Time Measurement | Medium | Stage 1 + 2 | Pytest + Benchmark* | Unblocked | `time.perf_counter()` per-stage ms timing (`< 1 ms` overhead) across detection, warp, enhancement, export. |
| **F98** | Stage-Level Benchmarking | High | Stage 4 | Performance Benchmark Suite* | Synthetic-only | Measure warm-up, median/P95 latency, CPU, peak RSS per stage in `tests/performance/` → `results/benchmarks/`. |
| **F108** | Regression Tests | High | Stage 4 | Pytest Regression | Synthetic-only | Golden synthetic fixture regression tests in `tests/integration/` with strict tolerances. |
| **F109** | Performance Tests | High | Stage 4 | Performance Suite | Synthetic-only | Automated latency, P95, and peak RSS tests in `tests/performance/` with environment metadata. |
| **F110** | Evaluation Reports | Medium | Stage 4 | Benchmark / Eval Runner | Synthetic-only | Reproducible JSON/CSV/Markdown reports in `results/benchmarks/` & `results/evaluation/` with SHA-256 provenance. |

*\*Real-dataset stratified benchmarking, real clipped safety audit, and statistical confidence calibration remain gated by `BLK-P6-01` and `M2`. Phase 7 executes these strictly on synthetic fixtures.*

**Total SRS v1.3 requirements mapped:** **35** (all requested requirements covered).

---

## 4. Architecture and Existing-Component Reuse Assessment

Phase 7 extends the existing Phase 6 architecture without unnecessary refactoring or new abstraction layers:

| Existing Module / Component | Current Role (Phase 6) | Phase 7 Reuse Strategy |
| :--- | :--- | :--- |
| `backend/app/detection/base.py` | `BaseDocumentDetector`, `DetectionResult` contract | Extend `DetectionResult` with optional `needs_manual_review`, `candidates`, `stage_path`, `timings_ms` (backward-compatible defaults). |
| `backend/app/detection/classical.py` | `ProvisionalClassicalV1Detector` (non-Sobel/Canny, `ARCH-01`) | Evolve provisionally (`is_provisional=True`) with off-centre/rotated parity, border padding, clipping cues, multi-candidate IoU suppression, hull/line-fit notch bridging, and gated refinement. |
| `backend/app/detection/geometry.py` | `order_corners_tl_tr_br_bl`, `validate_quad_points`, `clamp_corners`, `polygon_area` | Reuse directly for `API-10` validation, multi-doc IoU suppression, and geometry guards. |
| `backend/app/scanner/homography.py` | Normalized float64 DLT homography, `estimate_target_dimensions`, `warp_document_full_res`, `apply_margin_trim` | Add `aspect_mode` (`auto`/`a4`/`letter`), lossless `rotate_orthogonal`, bounded fine rotation, and `deskew_residual_skew` (`F26`, `F27`, `F29`, `F52`). |
| `backend/app/scanner/service.py` | `scan_from_original`, `build_preview_image`, `encode_preview_jpeg`, `encode_lossless_png` | Reuse directly; add optional preview-resolution warp helper for fast `F53` live preview if needed without altering full-res `F28`. |
| `backend/app/enhancement/pipeline.py` | `EnhancementParams`, `enhance_document` (`original`/`colour`/`grayscale`/`otsu`, brightness/contrast/sharpen) | Extend with `adaptive_threshold`, `clahe`, `shadow`, `denoise` inside the canonical ordered pipeline (`F35`, `F39`–`F41`, `F44`). |
| `backend/app/api/scanning.py` | `API-07`/`08`/`09`/`19`/`20`, operation leases, atomic writes, `_load_bgr_image` | Reuse session lease, path confinement, and stale-cache invalidation (`enhanced.*` unlinked before overwriting `warped.*`). Add `API-10` (`PUT /corners`) and extend `API-08`/`09`/`07`. |
| `backend/app/models/schemas.py` | Strict Pydantic v2 DTOs (`extra="forbid"`, bool/NaN guards) | Extend `ScanRequest`, `EnhanceRequest`, `DetectResponse`; add `CornersUpdateRequest`/`Response` and optional timing/diagnostic fields. |
| `frontend/src/types/api.ts` & `services/api.ts` | TypeScript DTOs (no `enum`, `erasableSyntaxOnly: true`) & fetch client | Extend DTOs and add `updateCorners` + `AbortSignal` support for `F53`. |
| `frontend/src/hooks/useDocumentScanner.ts` | Upload → detect → scan → enhance → export state machine | Extend with manual corner state, local undo/redo stack, rotation/aspect/auto-align params, advanced enhancement params, debounced preview abort controller. |
| `frontend/src/components/workspace/DetectionOverlay.tsx` | Responsive SVG overlay (`preserveAspectRatio="xMidYMid meet"`) | Evolve into interactive editable overlay with draggable corner handles, convexity warning state, and optional loupe integration. |
| `frontend/src/components/workspace/ImagePreview.tsx` | Loaded-gated preview wrapper with dynamic `variantLabel` | Reuse inside pan/zoom viewport container and `F87` comparison modes (Single / Side-by-Side / Split-Slider). |
| `frontend/src/components/workspace/ScanControlsPanel.tsx` | Enhancement mode, sliders, reset note, export controls | Extend with `adaptive_threshold`, CLAHE, shadow, denoise, rotation/auto-align/aspect controls, and numeric corner inspector tab/section. |
| `frontend/src/components/workspace/ScannerWorkspace.tsx` | Main workspace composition | Wire manual adjustment mode, comparison toggle, shortcut handler (`F89`), and provisional review banners (`is_clipped`, `needs_manual_review`). |
| `evaluation/pipelines/backend_adapter.py` | `BackendDetectorProvider` with Phase 3 EXIF/RGBA helper | Reuse unchanged (or add read-only metadata forwarding for `needs_manual_review`). |
| `scripts/benchmark/run_benchmark.py` | Existing benchmark entry-point stub | Inspect and reuse/extend in Stage 4 rather than duplicating runner logic. |

---

## 5. Proposed Stage Breakdown and Deliverables

Four substantial, dependency-ordered stages isolate `BLK-P6-01`-gated detector work from unblocked geometry, enhancement, manual-adjustment UI, and synthetic verification work.

```mermaid
flowchart LR
    S1["Stage 1: Backend Geometry, Enhancement & API-08/09/10 (Unblocked)"] --> S3["Stage 3: Frontend Manual Adjustment, Compare & UX (Unblocked)"]
    S2["Stage 2: Provisional Detection & Scoring (Gated: BLK-P6-01)"] -.->|"Additive flags & synthetic fixtures"| S3
    S1 --> S4["Stage 4: Synthetic Regression, Benchmarks & Reports"]
    S2 --> S4
    S3 --> S4
```

### Stage 1 — Backend Geometry, Advanced Enhancement, Timing & API Extensions (CLOSED)
- **Closure Status:** **CLOSED** (`Documentation/Phase7/STAGE1_IMPLEMENTATION_REPORT.md`).
- **Status relative to `BLK-P6-01`:** **UNBLOCKED** (completely independent of detector lock-in).
- **Requirements Covered:** `F26`, `F27`, `F29`, `F35`, `F39`, `F40`, `F41`, `F44` (backend), `F52` (backend), `F54` (backend), `F95`, `F97`; `API-08`, `API-09`, `API-10`.
- **Files/Modules Expected to Change (estimates):**
  - `backend/app/scanner/homography.py` (aspect modes `auto`/`a4`/`letter`, lossless orthogonal rotation, fine rotation)
  - `backend/app/scanner/alignment.py` *(new small module, optional; or helper in `homography.py`)* (residual skew estimation/deskew `F29`)
  - `backend/app/scanner/service.py` (integrate rotation/align/aspect options)
  - `backend/app/enhancement/pipeline.py` (adaptive threshold, CLAHE, shadow correction, denoising, canonical stage order)
  - `backend/app/models/schemas.py` (`ScanRequest`, `EnhanceRequest`, `CornersUpdateRequest`/`Response`, optional `timings_ms`)
  - `backend/app/api/scanning.py` (`API-08` & `API-09` extensions, new `API-10` `PUT /corners`, corner persistence, `F95` cache invalidation, `F97` `time.perf_counter()` timings)
  - `backend/app/core/config.py` *(only if a small bounded preview/timeout setting is needed)*
  - `backend/tests/test_scanner.py`, `test_enhancement.py`, `test_scanning_api.py`
- **Dependencies & Prerequisites:** Closed Phase 6 backend baseline. Zero new packages.
- **Deliverables:**
  1. Lossless `90/180/270°` and bounded `[-45, +45]°` fine rotation (`F26`, `F52`).
  2. Aspect ratio modes (`auto`, `a4`, `letter`) with zero/inverted dimension guards (`F27`).
  3. Residual text skew deskew (`F29`) with confidence gate so blank/graphic pages are untouched.
  4. Canonical enhancement pipeline: `shadow → clahe → mode (original|colour|grayscale|otsu|adaptive_threshold) → brightness/contrast → denoise → sharpen` (`F35`, `F39`–`F41`, `F44`).
  5. `API-10` (`PUT /corners`) validating bounds `[0..W-1, 0..H-1]`, convexity (`F102`), non-bool/finite coords, persisting updated corners in session metadata, and marking downstream warped/enhanced state stale.
  6. `F95` cached warped baseline reuse verified by skipping detect+warp during enhance calls; `F97` per-stage `time.perf_counter()` timings.
- **Tests & Verification (during authorized implementation):**
  - Unit tests: lossless 90/180/270° dimension swap & pixel identity; A4/Letter foreshortened synthetic quads; `±3°` synthetic text skew → `±0.5°`; adaptive threshold odd `block_size >= 3` on flat/high-res/shadowed buffers; CLAHE clip-limit & colour preservation; shadow correction epsilon guard on black regions; denoising preserving 1–2 px synthetic text strokes; `F97` non-negative timing assertions.
  - API tests: `API-08` new fields + invalid angle `422`; `API-09` new modes/params + bool/NaN `422`; `API-10` valid/out-of-bounds/bowtie/bool/cross-session `404`/`422` + `active_ops == 0`; `F95` enhance call does not invoke detect/warp.
- **Acceptance Criteria:** All Stage 1 unit/API tests pass; existing Phase 6 `117/117` backend tests, `ruff check`, `ruff format --check`, and `pip check` remain clean.
- **Known Limitations & Blockers:** Does not change detector behavior; `F29` deskew is tuned on synthetic skewed text fixtures only until real-dataset testing is authorized.

### Stage 2 — Provisional Advanced Detection & Confidence Governance (Option A — CLOSED)
- **Closure Status:** **FORMALLY CLOSED — `PASS WITH MINOR FINDINGS` (Option A — `2026-12-27`)** — see `Documentation/Phase7/STAGE2_IMPLEMENTATION_REPORT.md` (independent read-only review completed; `M-S2-01`, `L-S2-01`, and `L-S2-02` resolved).
- **Status relative to `BLK-P6-01`:** **PROVISIONAL / GATED (Option A).** Implements SRS v1.3 Stage 2 software capabilities under `pipeline_id="provisional_classical_seg_contour_v1"`, `pipeline_version="0.1.0-provisional"`, and **`is_provisional=True`**. Does **not** lock a production detector, execute real-dataset benchmarks, resolve `BLK-P6-01`, verify `M2`, or claim statistical calibration.
- **Requirements Covered:** `F11`, `F12`, `F16`, `F17`, `F18`, `F19`, `F20`, `F96`, `F97` (detection stage timings), plus additive `API-07` fields.
- **Existing Components Reused:**
  - `backend/app/detection/base.py` (`BaseDocumentDetector`, `DetectionResult`)
  - `backend/app/detection/geometry.py` (`order_corners_tl_tr_br_bl`, `validate_quad_points`, `clamp_corners`, `scale_corners`, `build_fallback_quad`, `polygon_area`)
  - `backend/app/detection/classical.py` (`ProvisionalClassicalV1Detector`, `_resize_for_working`, `_build_segmentation_masks`, `_extract_quad_from_contour`)
  - `backend/app/api/scanning.py` (`detect_document`, `_run_thread_holding_lease`), `backend/app/models/schemas.py` (`DetectResponse`)
  - `evaluation/pipelines/backend_adapter.py` (`BackendDetectorProvider` — continues working unchanged via `corners`, `confidence`, `auto_detected`, `is_provisional`)
- **Implemented Source-Code Changes (Option A — Verified):**
  - `backend/app/detection/base.py`: Added frozen `CandidateQuad(corners, confidence, is_clipped)` dataclass and immutable-default additive fields on `DetectionResult`: `needs_manual_review: bool = False`, `candidates: tuple[CandidateQuad, ...] = ()`, `stage_path: tuple[str, ...] = ()`, `timings_ms: dict[str, float] | None = None` (zero mutable class/dataclass defaults).
  - `backend/app/detection/geometry.py` + `__init__.py`: Added `polygon_iou(quad_a, quad_b)` using `cv2.intersectConvexConvex` (existing OpenCV wheel, zero new dependencies) and centralized `DEFAULT_CANDIDATE_IOU_THRESHOLD = 0.35`:
    - Validates both quads via `validate_quad_points(..., min_area=1e-6)` and rejects degenerate, non-convex, self-intersecting, or unordered/bowtie quads cleanly with `0.0` (canonical `[TL, TR, BR, BL]` ordering runs upstream in `classical.py` via `order_corners_tl_tr_br_bl`).
    - Clamp intersection area `>= 0.0` (handling zero-area disjoint/tangent cases and floating-point precision); compute `union = area_a + area_b - inter_area`, returning `0.0` if `union <= 1e-6` and clamping output to `[0.0, 1.0]`.
  - `backend/app/detection/classical.py`:
    1. **Off-centre & rotation parity (`F11`, `F12`):** Analyze full working frame without centre bias; lower minimum contour area ratio to `0.04` (keeping noise-speck rejection) for smaller off-centre docs across all 9 spatial zones, `0/90/180/270°`, and oblique tilts.
    2. **Boundary-touch handling (`F16`):** Pad working grayscale/masks by a thin contrasting border (`pad=12 px`) prior to `cv2.findContours` so contours touching frame borders close cleanly; shift back by `-pad` and clamp to `[0..W-1, 0..H-1]`.
    3. **Clipped vs. boundary-contact classification (`F17`):** Explicitly distinguish simple boundary contact (full sheet touching an edge with intact corner geometry inside `[0..W-1, 0..H-1]`) from positively supported clipping:
       - Set `is_clipped=True` **only** when affirmative clipping evidence is present (extended border-aligned contour run flush along ≥1 frame edge *combined with* missing-corner geometry or abrupt truncation where the document edge exits the frame without returning).
       - Never classify every boundary-touching document as clipped.
       - **Conservative ambiguous handling:** When boundary evidence is insufficient to distinguish full contact from genuine clipping, keep `is_clipped=False` (do not falsely assert clipping or apply the clipping cap), set `needs_manual_review=True`, and avoid high-confidence auto-certification.
       - Apply the clipping confidence cap (`<= 0.44`, strictly below `min_confidence=0.45`) **only** when `is_clipped=True` is positively supported.
    4. **Multi-document ranking & IoU suppression (`F18`):** Validate and order all candidates first (discarding malformed geometries before suppression), sort descending by score, suppress overlaps using centralized `DEFAULT_CANDIDATE_IOU_THRESHOLD` (`polygon_iou > 0.35`), and retain up to `max_candidates` (`5` default).
    5. **Irregular boundary handling (`F19`) & conditional gating (`F96`):** Fast path uses `cv2.convexHull` + `approxPolyDP` / `minAreaRect`; gate OpenCV `cv2.createLineSegmentDetector()` (`LSD`) 4-line intersection reconstruction strictly to low-confidence/irregular cases (`best_score < 0.72` or solidity `< 0.85`). Zero `cv2.Canny`/`cv2.Sobel`, zero DL, zero SciPy/scikit-image. Record executed `stage_path`:
       - **Strict geometric validation on LSD intersections:** Reject parallel/near-parallel pairs (`abs(sin(angle)) < sin(15°)`), singular intersections, vertices projecting excessively far outside the working frame (`> 0.15 * max(W, H)`), non-convex/self-intersecting/degenerate quads (`validate_quad_points`), and reconstructions whose score does not beat the best pre-refinement candidate.
       - **Preservation & fallback:** Always preserve the best existing valid candidate if LSD reconstruction fails or underperforms; if no valid candidate reaches `min_confidence`, emit the `F22` safe fallback quad with `auto_detected=False` and `needs_manual_review=True`.
    6. **Bounded heuristic scoring (`F20`) & stage timing (`F97`):** Bounded `[0.0, 1.0]` heuristic score (area ratio, rectangularity/solidity, interior/exterior luminance contrast, boundary transition contrast, corner-angle sanity, clipping cap when `is_clipped=True`) + `needs_manual_review` (`not auto_detected or is_clipped or confidence < 0.65` or ambiguous boundary); instrument `time.perf_counter()` per-stage timings (`resize_ms`, `segmentation_ms`, `candidate_ms`, `refinement_ms`, `scoring_ms`, `total_ms`).
  - `backend/app/models/schemas.py` & `backend/app/api/scanning.py`: Add optional `DetectRequest` (`diagnostic: bool = False`, `max_candidates: int = Field(default=5, ge=1, le=10)`, `extra="forbid"`, non-bool guards), `CandidateQuadSchema`, and additive `DetectResponse` fields (`needs_manual_review: bool = False`, `candidates: list[CandidateQuadSchema] | None = None`, `stage_path: list[str] | None = None`, `timings_ms: dict[str, float] | None = None` — using `None`/fresh per-request instances, zero mutable defaults). Empty `POST /detect` body remains 100% valid.
  - `backend/tests/test_detection.py` & `backend/tests/test_scanning_api.py`: Add synthetic Stage 2 positive, negative, fallback, and `API-07` tests.
- **Dependencies & Prerequisites:** Closed Phase 6 & Stage 3 baselines. **Zero new dependencies** (`SciPy` / `scikit-image` remain **DEFERRED**).
- **Synthetic Verification & Regression Strategy (During Authorized Implementation):**
  - **Positive synthetic tests:** 9 spatial zones (`F11`), `0/90/180/270°` + `±15/30/45°` rotations (`F12`), flush boundary-touching full document (`F16`, `is_clipped=False`), positively clipped document (`F17`, `is_clipped=True`, `needs_manual_review=True`, `confidence <= 0.44`), 2–3 non-overlapping documents (`F18`, `polygon_iou <= 0.35`), gently notched/curved document (`F19`), clean vs. cluttered score ordering (`F20`), `F96` bypass on clean high-contrast page vs. execution on low-contrast/notched page, `F97` non-negative stage timings.
  - **Negative, boundary & fallback tests:**
    - *False-clipping rejection:* Boundary-touching full doc with visible corners must NOT set `is_clipped=True` and must NOT apply the clipping confidence cap; ambiguous boundary-edge case triggers `needs_manual_review=True` conservatively without falsely asserting `is_clipped=True`.
    - *Failed LSD reconstruction:* Parallel/divergent/distant/non-convex LSD line configs are rejected safely, preserving any valid pre-refinement candidate or falling back to `F22` (`auto_detected=False`, `needs_manual_review=True`) without crashing.
    - *Malformed `polygon_iou`:* Degenerate, bowtie, or zero-area polygons yield `0.0` IoU and never suppress valid distinct documents.
  - **API-07 & regression invariants:** Empty `POST /detect` body returns `200` with `stage_path=None`, `timings_ms=None`, and `candidates` capped at default `5`; `{"diagnostic": true, "max_candidates": 3}` populates `stage_path` & `timings_ms` and caps `candidates` at `3`; `422` on invalid types/booleans; `active_ops == 0`; `ARCH-01` (`no Canny/Sobel`), `is_provisional=True`, `pipeline_version="0.1.0-provisional"`, 24-permutation `F15`, `F22` blank/noise fallback, full backend `pytest`, `ruff check`, `ruff format --check`, and `BackendDetectorProvider` integration check.
- **Acceptance Criteria:** All synthetic positive/negative/fallback Stage 2 unit & API tests + existing backend regression suite (`135+` tests) pass; `is_provisional=True`, `pipeline_version="0.1.0-provisional"`; boundary-touching full docs are not falsely marked clipped; positively clipped docs never auto-accept; failed LSD refinement preserves valid candidates or falls back cleanly (no unconditional requirement to reconstruct every occluded corner); `F96` bypass verified via `stage_path`; `BackendDetectorProvider` and frontend `DetectResponse` contracts remain 100% compatible.
- **Known Limitations & Blockers:** **`BLK-P6-01` OPEN**, **`M2` UNVERIFIED**. **Synthetic-only verification limitations:** synthetic fixtures cannot fully capture real-world edge illumination bleed, surface texture, camera lens distortion, or genuine physical clipping edge cases near borders; statistical confidence calibration (`F20`), real-dataset stratified IoU benchmarks (`F11`/`F12`/`F16`), real clipped safety audit (`F17`), and Group D active-contour evaluation (`F19`) remain **strictly deferred** until licensed real datasets are cleared.

### Stage 3 — Frontend Manual Adjustment, Enhancement Comparison & Workspace UX (CLOSED)
- **Closure Status:** **FORMALLY CLOSED — `PASS` (`2026-12-27`)** — see `Documentation/Phase7/STAGE3_IMPLEMENTATION_REPORT.md` (all review findings `R-S3-01`, `R-S3-01B`, `R-S3-01C`, `R-S3-02`, `R-S3-03`, and `L-S3-REV-01` resolved).
- **Status relative to `BLK-P6-01`:** **UNBLOCKED** (consumes Stage 1 APIs; gracefully renders Stage 2 optional `is_clipped` / `needs_manual_review` / `candidates` fields when present).
- **Requirements Covered:** `F43`, `F44` (UI), `F45`, `F46`, `F47`, `F48`, `F49`, `F50`, `F51`, `F52` (UI), `F53`, `F54` (UI), `F87`, `F89`.
- **Files/Modules Expected to Change (estimates):**
  - `frontend/src/types/api.ts` (mirror Stage 1 & additive Stage 2 DTOs; preserve `erasableSyntaxOnly: true`)
  - `frontend/src/services/api.ts` (`updateCorners`, extended `scanDocument`/`enhanceDocument`, `AbortSignal`)
  - `frontend/src/hooks/useDocumentScanner.ts` (manual corners, undo/redo history, zoom/pan/rotation/aspect/auto-align state, advanced enhancement state, debounced live preview + abort)
  - `frontend/src/components/workspace/DetectionOverlay.tsx` (interactive drag handles, live convexity validation highlight, optional loupe trigger)
  - `frontend/src/components/workspace/CornerInspector.tsx` *(new component)* (numeric X/Y inputs + `1/5/20 px` nudges + Reset-to-Auto / Reset-Full-Frame + Undo/Redo)
  - `frontend/src/components/workspace/ZoomPanViewport.tsx` *(new component)* (up to 400% zoom, Fit, clamped pan, wheel guard)
  - `frontend/src/components/workspace/ComparisonView.tsx` *(new component)* (Single / Side-by-Side / Split-Slider sharing pan/zoom)
  - `frontend/src/components/workspace/MagnifierLoupe.tsx` *(new component)* (2x–4x canvas/CSS loupe anchored away from active vertex)
  - `frontend/src/components/workspace/ScanControlsPanel.tsx` (`adaptive_threshold`, CLAHE, shadow, denoise, rotation/fine-angle slider, auto-align toggle, aspect mode selector)
  - `frontend/src/components/workspace/ScannerWorkspace.tsx` (wire adjustment mode, comparison view, provisional review alerts, `F89` shortcut listener + guide modal/popover)
  - Corresponding `*.test.tsx` Vitest files.
- **Dependencies & Prerequisites:** Stage 1 APIs (`API-08`, `API-09`, `API-10`). Stage 2 optional fields are consumed defensively. Zero new npm packages.
- **Deliverables:**
  1. Interactive drag-and-drop corner adjustment (`F45`, `F46`) with 2x–4x offset magnifier loupe and red non-convex feedback.
  2. Numeric coordinate editor with `1/5/20 px` directional nudges synced bidirectionally with drag (`F47`).
  3. Zoom In (up to 400%), Zoom Out/Fit, and clamped Pan (`F48`–`F50`) preserving invariant source-pixel mapping.
  4. Reset Corners (auto-detected / full-frame / 10% inset) with local undo/redo (`F51`).
  5. Rotation controls (`90°/-90°/180°` + `[-45, +45]°` slider with gridlines), auto-align toggle, and aspect-mode selector (`F52`, `F26`, `F27`, `F29`).
  6. Debounced (100–200 ms) live preview with `AbortController` cancelling superseded requests (`F53`) and full perspective recalculation (`F54`).
  7. Advanced enhancement controls (`F35`, `F39`–`F41`, `F44`) and preset/comparison views (`F43`, `F87`).
  8. Keyboard shortcuts (`Zoom +/-`, `Rotate`, `Undo/Redo`, `Reset`, `Apply`) + in-app guide, inert inside text inputs (`F89`).
- **Tests & Verification (during authorized implementation):**
  - Vitest unit/component tests covering drag coordinate mapping (including at 200–400% zoom), convexity warning, numeric input validation/nudge sync, undo/redo on reset, `AbortController` cancellation on rapid slider bursts, comparison mode switching, and `F89` input-focus suppression.
  - Live browser responsive QA across `375px`, `768px`, `1024px`, `1440px` (Light/Dark themes) verifying handle usability, loupe offset, split-slider drag stability, and zero horizontal overflow.
- **Acceptance Criteria:** `tsc --noEmit`, `eslint .`, `vitest run`, `vite build`, and live browser QA pass with zero console errors; existing Phase 6 `82/82` frontend tests remain green.
- **Known Limitations & Blockers:** `Next/Prev Page` shortcut from `F89` is a documented no-op stub until multi-page/batch arrives in Phase 8+.

### Stage 4 — Synthetic Regression, Stage-Level Benchmarking & Evaluation Reporting (CLOSED)
- **Closure Status:** **FORMALLY CLOSED — `PASS WITH MINOR FINDINGS` (`2026-12-27`)** — see `Documentation/Phase7/STAGE4_IMPLEMENTATION_REPORT.md` (independent read-only review completed; all 6 audit findings `M-S4-01`, `M-S4-02`, `L-S4-01`–`L-S4-04` resolved; 5 Low residuals `L-S4-REV-01`–`L-S4-REV-05` accepted and documented).
- **Status relative to `BLK-P6-01`:** **SYNTHETIC-ONLY.** Real-dataset execution remains **hard-disabled** (`REAL_DATASET_RUNNER_NOT_AUTHORIZED`).
- **Requirements Covered:** `F98`, `F108`, `F109`, `F110`.
- **Files/Modules Expected to Change (estimates):**
  - `tests/integration/test_phase7_regression.py` *(new)* (golden synthetic fixtures & metric tolerances for detection, warp, enhancement, rotation, deskew)
  - `tests/performance/test_phase7_benchmarks.py` *(new)* (stage-level latency, P95, CPU, peak RSS on synthetic manifest)
  - `scripts/benchmark/run_benchmark.py` *(reuse/extend existing stub)* (emit structured JSON/CSV/Markdown reports with environment metadata and SHA-256 provenance)
  - Output directories (runtime-generated only during authorized runs): `results/benchmarks/`, `results/evaluation/`
- **Dependencies & Prerequisites:** Stages 1–3 complete. Zero new packages (use stdlib `time.perf_counter`, `tracemalloc` / `resource` or cross-platform fallback; do **not** add `psutil` without approval).
- **Deliverables:**
  1. Versioned synthetic regression suite (`F108`) catching injected drops in IoU, corner error, enhancement parity, or deskew accuracy.
  2. Reproducible synthetic stage-level benchmark runner (`F98`, `F109`) measuring warm-up, median/P95 latency, and peak memory per stage.
  3. Structured JSON/CSV/Markdown report generator (`F110`) attaching hardware/OS/Python/OpenCV/NumPy metadata, dataset manifest SHA-256, and explicit `dataset_scope: "synthetic_only"`, `real_dataset_authorized: false`, `detector_is_provisional: true`.
- **Tests & Verification (during authorized implementation):**
  - Execute regression and synthetic benchmark suites; verify report schema completeness, non-fabricated observed values, and transparent `missing_data` / `blocked_real_datasets` fields.
- **Acceptance Criteria:** Golden synthetic regression tests catch an intentionally degraded assertion; benchmark reports generate cleanly with full environment + checksum provenance and explicitly mark `BLK-P6-01` and `M2` status.
- **Known Limitations & Blockers:** Cannot produce real-dataset accuracy/latency claims, approve a production detector, or satisfy `BLK-P6-01`.

---

## 6. Backend API and Data-Contract Changes

All changes preserve Pydantic v2 `extra="forbid"`, strict non-boolean numeric validation, UUIDv4 checks, session ownership/lease enforcement, and `Cache-Control: no-store` image responses.

### 6.1 `API-08` — `POST /api/v1/sessions/{session_id}/images/{image_id}/scan` (Extended)
Request additions (all optional, backward-compatible defaults):
```json
{
  "corners": [[0, 0], [100, 0], [100, 100], [0, 100]],
  "trim_margin_px": 0,
  "rotation_deg": 0.0,
  "auto_align": false,
  "aspect_mode": "auto",
  "preview_only": false
}
```
- `rotation_deg`: single float in the normalized half-open range **`[-180.0, 180.0)`** (values outside `[-180.0, 180.0)` are rejected with `HTTP 422`).
  - **Rotation direction convention:** **Clockwise positive** (`+90°` = 90° clockwise, `-90°` = 90° counter-clockwise, `-180°` = 180° flip). Matches standard document-viewer UX and `cv2.rotate` mapping.
  - **Lossless orthogonal fast path:** Exact multiples of `90°` (`0`, `90`, `-90`, `-180`, within `1e-6` tolerance) execute via lossless `cv2.rotate` with exact pixel preservation and dimension swap for `±90°`. Non-orthogonal angles decompose into the nearest orthogonal step plus a fine residual rotation in `[-45°, +45°]` using clean paper/white border fill (`cv2.INTER_CUBIC`).
- `auto_align`: bool (default `false`); runs `F29` residual skew correction when angle confidence passes threshold.
- `aspect_mode`: `Literal["auto", "a4", "letter"]` (default `"auto"`).
- `preview_only`: bool (default `false`); when `true`, produces a reduced-resolution interactive preview warp (`max_dim=1600`) for fast `F53` UI responsiveness without overwriting the full-resolution `warped.png` baseline; when `false`, performs full-resolution confirmation processing (`F28`).
- Response (`ScanResponse`): retains `scan_id`, `width`, `height`, `preview_url`, `ordered_corners`, `auto_detected`; adds optional `applied_rotation_deg`, `deskew_angle_deg`, `aspect_mode`, `preview_only`, `timings_ms`.
- When `preview_only=false`, invalidates stale `enhanced.*` **before** overwriting `warped.*` (preserves `L-S2-02` fix).

### 6.2 `API-09` — `POST /api/v1/sessions/{session_id}/images/{image_id}/enhance` (Extended)
Request additions (all optional, backward-compatible defaults):
```json
{
  "mode": "original",
  "brightness": 0.0,
  "contrast": 1.0,
  "sharpen": 0.0,
  "clahe": false,
  "clahe_clip_limit": 2.0,
  "shadow": false,
  "denoise": 0.0,
  "adaptive_block_size": null,
  "adaptive_c": 10.0
}
```
- `mode`: `Literal["original", "colour", "grayscale", "otsu", "adaptive_threshold"]`.
- `clahe_clip_limit`: bounded float `[1.0, 4.0]` (guards excessive grain amplification per `F39`).
- `denoise`: bounded float `[0.0, 1.0]` (`0.0` disabled; bounded bilateral/despeckle kernels per `F41`).
- `adaptive_block_size`: optional odd int `>= 3` (`None` = auto resolution-scaled per `F35`).
- Strict `mode="before"` validators reject `bool`, `NaN`, and `Inf`.
- Reuses cached `warped.png` (`F95`) — returns `404`/`422` if no warped baseline exists.
- Response (`EnhanceResponse`): retains `scan_id`, `preview_url`, `applied_params`; adds optional `timings_ms`.

### 6.3 `API-10` — `PUT /api/v1/sessions/{session_id}/images/{image_id}/corners` (New)
Request:
```json
{ "corners": [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] }
```
Response (`200`):
```json
{ "corners": [[x0, y0], [x1, y1], [x2, y2], [x3, y3]], "is_valid": true, "preview_url": "..." }
```
- Validates exactly 4 finite non-bool `[x, y]` pairs within `[0..W-1, 0..H-1]`, non-degenerate area, and strict convexity (`F102`).
- Returns `404` for missing/unauthorized session or image; `422` for invalid quad/bounds.
- Persists user corners in session image record and marks prior warped/enhanced/downstream state stale.

### 6.4 `API-07` — `POST /api/v1/sessions/{session_id}/images/{image_id}/detect` (Additive Extension)
- Optional request body `{ "diagnostic": false, "max_candidates": 5 }` (fully backward-compatible with an empty POST body, matching existing frontend `detectDocument()` calls).
- **Normal vs. diagnostic behaviour:**
  - **Normal (`diagnostic=false` or empty body):** returns `corners`, `confidence`, `auto_detected`, `is_clipped`, `needs_manual_review`, `candidates` (bounded by `max_candidates`, default `5`), `pipeline_id`, `pipeline_version`, `is_provisional`, `failure_reason`; `stage_path` and `timings_ms` remain `None`.
  - **Diagnostic (`diagnostic=true`):** populates `stage_path` and `timings_ms` alongside all normal fields; `max_candidates` (`[1..10]`) bounds `candidates` identically in both modes.
- Additive response fields (all defaulted safely with `None` — zero shared mutable defaults):
  - `needs_manual_review: bool = False`
  - `candidates: list[CandidateQuadSchema] | None = None` (each `{ "corners": [[x, y]x4], "confidence": float, "is_clipped": bool }`)
  - `stage_path: list[str] | None = None` *(populated when `diagnostic: true`)*
  - `timings_ms: dict[str, float] | None = None` *(populated when `diagnostic: true`)*
- Retains `corners`, `confidence`, `auto_detected`, `is_clipped`, `pipeline_id="provisional_classical_seg_contour_v1"`, `pipeline_version="0.1.0-provisional"`, `is_provisional=True`, and `failure_reason`.

---

## 7. Frontend Interaction and Accessibility Requirements

- **Keyboard Accessibility:** All corner handles, nudge controls, zoom/pan buttons, rotation controls, comparison toggles, and shortcut guide triggers must be keyboard-focusable with clear `aria-label` attributes and visible focus rings.
- **Shortcut Isolation (`F89`):** Global shortcut listener ignores keystrokes when `document.activeElement` is `<input>`, `<textarea>`, `<select>`, or `contentEditable`.
- **Pointer/Touch Safety (`F46`, `F50`, `F87`):** Use `setPointerCapture` / `touch-action: none` on draggable handles and split-slider divider; prevent browser text selection during drag; prevent page zoom collision inside viewport (`F48`).
- **Live Feedback:** Announce invalid non-convex quad errors via `role="alert"`; show clear provisional warning badges when `is_provisional`, `is_clipped`, or `needs_manual_review` is true.
- **Theme & Responsive Parity:** Support Light/Dark themes and viewports from `375×812` to `1440×900` with no horizontal overflow.

---

## 8. Detection and Confidence-Scoring Governance

- **Active Detector Status:** `provisional_classical_seg_contour_v1` / `0.1.0-provisional` remains **`is_provisional=True`**.
- **`ARCH-01` Compliance:** No Sobel or Canny primary boundary detectors; no deep-learning models or neural networks.
- **`BLK-P6-01` Isolation:** Production detector selection and lock-in remain **BLOCKED** pending either (a) cleared Phase 3 real-dataset licensing (`M2`) and benchmark evidence, or (b) a separate explicit user governance waiver.
- **Confidence Scoring (`F20`):** Phase 7 implements the bounded `[0.0, 1.0]` scoring interface, `needs_manual_review` flag, and clipping cap strictly as a provisional heuristic. **Empirical calibration (e.g., ECE/reliability curves) requires licensed real datasets and is NOT part of Phase 7.**
- **Transparency:** UI and exported benchmark reports must explicitly surface `is_provisional=True` and never certify synthetic performance as production accuracy.

---

## 9. Evaluation and Benchmarking Strategy

| Track | Status | Scope | Allowed Fixtures | Output / Gate |
| :--- | :---: | :--- | :--- | :--- |
| **Synthetic Verification** | Authorized during Phase 7 impl. | Functional unit/API/UI checks, golden regression (`F108`), stage timing (`F97`), synthetic benchmarks (`F98`, `F109`, `F110`) | Programmatically generated images (zones, rotations, skew, shadows, noise, multi-doc, clipped, notched) | `results/benchmarks/` & `results/evaluation/` tagged `synthetic_only: true` |
| **Real-Dataset Evaluation** | **BLOCKED / NOT AUTHORIZED** | MIDV-500 / Mendeley stratified IoU benchmarks, real clipped safety audit, statistical `F20` calibration, detector lock-in | Requires verified `M2` licensing & lifting `REAL_DATASET_RUNNER_NOT_AUTHORIZED` | Hard-disabled; out of Phase 7 scope |

---

## 10. Dependency Policy and SciPy / scikit-image Decision

- **Proposed new dependencies for Phase 7:** **NONE.**
- **Backend (`requirements.txt`):** All Stage 1–2 operations (`cv2.adaptiveThreshold`, `cv2.createCLAHE`, `cv2.morphologyEx`, `cv2.medianBlur`, `cv2.bilateralFilter`, `cv2.warpAffine`, `cv2.getRotationMatrix2D`, `cv2.findHomography`, `cv2.convexHull`, `cv2.approxPolyDP`, `cv2.createLineSegmentDetector`, `time.perf_counter`) are available natively in already-installed `opencv-python-headless==5.0.0.93` + `numpy==2.2.6`.
- **Frontend (`package.json`):** Pointer Events, SVG overlay, Canvas loupe, CSS clip-path split-slider, and `AbortController` are all native browser APIs.
- **SciPy / scikit-image Decision:** **KEEP DEFERRED.** SRS v1.3 §16 notes `scikit-image` + `scipy` are only needed if `active_contour` (Group D) or `felzenszwalb` is selected by real-dataset evaluation. Because `BLK-P6-01` and `M2` remain open and no real-dataset evidence exists showing OpenCV hull/line-fit is insufficient, adding SciPy/scikit-image now would inflate wheel footprint without evidence. Revisit only after Phase 3 real-dataset benchmarking clears.
- **Telemetry/RSS (`F109`):** Prefer Python stdlib (`tracemalloc`, `time.perf_counter`, optional OS-native read); do **not** add `psutil` without separate approval.

---

## 11. Security, Privacy, and Performance Considerations

- **Path Confinement & Session Isolation:** `API-10` and extended `API-08`/`09` must reuse `resolve_confined_path`, UUIDv4 validation, principal ownership checks, and session operation leases (`active_ops == 0` verified on error paths).
- **Input Hardening (`F101`–`F103`):** Strict Pydantic bounds, `extra="forbid"`, `bool`/NaN/Inf rejection, finite homography condition-number checks, bounded CLAHE/denoise/adaptive kernel sizes, and `max_pixels`/`max_dimension` warp caps (`F28`).
- **Privacy & Export Hygiene:** No source image persistence beyond session TTL; all enhanced/warped intermediates stay under confined session `work_dir` and purge on session delete (`SEC-10`). EXIF stripping on exports preserved.
- **Performance Guardrails:**
  - `F95` warped baseline reuse ensures enhancement tweaks never re-run detection or perspective warp.
  - `F53` frontend debounce (100–200 ms) + `AbortController` prevents backend request pileups.
  - `F96` gates expensive fallback detection stages away from clean high-contrast captures.
  - `F97` `time.perf_counter()` instrumentation targets `< 1 ms` overhead.
  - Avoid unbounded in-memory caching across sessions.

---

## 12. Stage-Specific Acceptance Criteria

| Stage | Exit Gate Summary |
| :--- | :--- |
| **Stage 1** | `F26`, `F27`, `F29`, `F35`, `F39`–`F41`, `F44` (backend), `F52` (backend), `F54` (backend), `F95`, `F97` + `API-08`/`09`/`10` implemented; new + existing backend tests, `ruff`, `ruff format`, `pip check` pass; zero new deps. |
| **Stage 2** | `F11`, `F12`, `F16`–`F20`, `F96` implemented provisionally (`is_provisional=True`); synthetic zone/rotation/boundary/clipped/multi-doc/irregular/scoring/gating tests pass; `ARCH-01` preserved; `BLK-P6-01` stays OPEN. |
| **Stage 3** | `F43`, `F44` (UI), `F45`–`F54`, `F87`, `F89` implemented; `tsc`, `eslint`, `vitest`, `vite build` pass; live browser responsive QA (`375px`–`1440px`, Light/Dark) passes with zero console errors. |
| **Stage 4** | `F98`, `F108`–`F110` synthetic regression, benchmark, and report generators implemented & executed on synthetic fixtures only; reports carry full metadata + SHA-256 + `synthetic_only: true`. |

---

## 13. Verification Strategy and Regression Requirements

When Phase 7 implementation is separately authorized, verification will run after each stage:
- **Backend:** `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check app tests`, `python -m pytest -q` (must preserve Phase 6's `117` passing tests + new Stage 1/2 tests).
- **Frontend:** `npx tsc -p tsconfig.app.json --noEmit`, `npx eslint .`, `npx vitest run` (must preserve Phase 6's `82` passing tests + new Stage 3 tests), `npm run build`.
- **Evaluation Adapter:** Verify `evaluation/tests` (expected 71/74 unchanged unless gitignored `midv500` fixture is absent) and `test_evaluation_backend_adapter_integration`.
- **Live E2E & Visual QA (after Stage 3):** Uvicorn + Vite smoke covering upload → detect → manual drag/numeric/zoom/pan/reset → `PUT /corners` → scan (rotate/auto-align/aspect) → enhance (shadow/CLAHE/adaptive/denoise) → split-slider compare → export JPEG/PNG/PDF → session cleanup.
- **No silent relaxation:** Existing golden tolerances and assertions may not be weakened without documented approval.

---

## 14. Risks, Blockers, Assumptions, and Unresolved Decisions

| ID | Type | Description | Mitigation / Owner |
| :--- | :---: | :--- | :--- |
| **`BLK-P6-01`** | Blocker | Production detector lock-in blocked pending Phase 3 real-dataset evidence or waiver. | Keep `is_provisional=True`; isolate Stage 2; require separate user sign-off. |
| **`M2`** | Blocker | MIDV-500 licensing status `UNVERIFIED`. | Keep real-dataset runner hard-disabled; synthetic-only verification. |
| **R-P7-01** | Risk | Fine-angle rotation combined with `90/180/270°` step could double-rotate or degrade pixels if ambiguous. | Separate orthogonal lossless step from fine residual angle (decision below). |
| **R-P7-02** | Risk | Live `F53` corner/slider previews on 12 MP sources could spike CPU latency. | Use preview-resolution warp (`max_dim=1600`) for interactive preview and full-res on confirm/export (`F28`). |
| **R-P7-03** | Risk | Cross-platform peak RSS measurement without `psutil`. | Use `tracemalloc` (Python heap) + optional platform-specific RSS helper with graceful `null` fallback. |
| **R-P7-04** | Risk | `F19` irregular boundary handling may be weaker on severe folds without Active Contours. | Acceptable provisional limitation; revisit `scikit-image` only after real-dataset evidence. |

### Approved Technical Decisions (Incorporated `2026-12-26`)
1. **`API-08` `rotation_deg` contract:** Single `rotation_deg` field normalized to **`[-180.0, 180.0)`** (`422` outside range). **Clockwise positive** convention (`+90°` = CW, `-90°` = CCW, `-180°` = 180°). Exact multiples of `90°` use the lossless `cv2.rotate` fast path.
2. **`API-08` `preview_only` & `F53` resolution strategy:** Optional `preview_only: bool` (default `false`). When `true`, returns reduced-resolution interactive preview without replacing full-res `warped.png`; when `false`, performs full-resolution confirmation processing (`F28`).
3. **`F46` loupe magnification (Stage 3):** Default **`3x`**, user-configurable from **`2x` to `4x`**.
4. **Historical Stage 1 authorization (`2026-12-26`):** Initial implementation authorization covered Stage 1 only (`F26`, `F27`, `F29`, `F35`, `F39–F41`, `F44` backend, `F52` backend, `F54` backend, `F95`, `F97`, `API-08`, `API-09`, `API-10`); all four Phase 7 stages — Stage 1, Stage 2 (Option A — `PASS WITH MINOR FINDINGS`), Stage 3 (`PASS`), and Stage 4 (synthetic-only — `PASS WITH MINOR FINDINGS`) — have since been formally closed (`2026-12-27`).

**SRS v1.3 Compatibility Check:** All approved decisions align with SRS v1.3 (`API-08` single `rotation_deg`, `F26`/`F52` lossless 90° steps, `F28` full-res preservation, `F53` fast preview-resolution warps, `F46` `2x–4x` magnifier loupe) and preserve backward compatibility with all existing Phase 6 DTO fields and defaults.

---

## 15. Explicit Exclusions and Completion Criteria

### Explicitly Excluded from Phase 7
- Phase 8–12 features: Batch / multi-page processing (`F56–F76`), quality assessment (`F111–F116`, `API-11`), document classification (`F117–F122`, `API-12`), OCR (`F123–F129`, `API-13`/`14`), deep learning / CUDA models, production deployment/packaging.
- Optional requirements **`F130–F132`**.
- All unapproved **SRS v1.4** draft requirements.
- **SciPy**, **scikit-image**, `opencv-contrib-python`, and any unapproved packages.
- Real-dataset evaluation execution, MIDV-500 licensing resolution, statistical confidence calibration, and production detector lock-in (`BLK-P6-01`).
- Pre-existing unrelated Phase 4/5/6 residuals (`L-03` PDF small-image upscale, `StarletteDeprecationWarning`, in-memory session durability, `SEC-17` CVE scan, POSIX checks, `F01: PARTIAL` JPEG/PNG/WEBP).

### Phase 7 Completion Criteria
Phase 7 may be submitted for closure review only when:
1. Stages 1–4 exit gates in Section 12 are met and verified against exact command outputs.
2. Backend, frontend, and synthetic regression/benchmark suites pass with zero unapproved test suppressions.
3. `results/benchmarks/` and `results/evaluation/` artifacts clearly label `synthetic_only: true` and `detector_is_provisional: true`.
4. All SRS v1.3 requirements in Section 3 are reconciled (with gated real-dataset portions explicitly recorded as deferred under `BLK-P6-01` / `M2`).
5. Zero unauthorized dependencies, zero Phase 8–12 / v1.4 scope creep, and preserved Phase 6 historical evidence.

---

**STAGE 1 CLOSED; STAGE 2 CLOSED (`PASS WITH MINOR FINDINGS` — Option A, `2026-12-27`); STAGE 3 CLOSED (`PASS` — `2026-12-27`); STAGE 4 CLOSED (`PASS WITH MINOR FINDINGS` — Synthetic-Only, `2026-12-27`); `BLK-P6-01` OPEN; `M2` UNVERIFIED.**  
*All four authorized Phase 7 stages are formally closed: Stage 1 (`Documentation/Phase7/STAGE1_IMPLEMENTATION_REPORT.md`), Stage 2 Option A (`Documentation/Phase7/STAGE2_IMPLEMENTATION_REPORT.md` — `PASS WITH MINOR FINDINGS`; `M-S2-01`, `L-S2-01`, `L-S2-02` resolved), Stage 3 (`Documentation/Phase7/STAGE3_IMPLEMENTATION_REPORT.md` — `PASS`; `R-S3-01`, `R-S3-01B`, `R-S3-01C`, `R-S3-02`, `R-S3-03`, `L-S3-REV-01` resolved), and Stage 4 (`Documentation/Phase7/STAGE4_IMPLEMENTATION_REPORT.md` — `PASS WITH MINOR FINDINGS`; `M-S4-01`, `M-S4-02`, `L-S4-01`–`L-S4-04` resolved; `L-S4-REV-01`–`L-S4-REV-05` accepted as documented Low residuals). Dependency/configuration/dataset changes, real-dataset evaluation (`REAL_DATASET_RUNNER_NOT_AUTHORIZED`), production detector lock-in (`BLK-P6-01` OPEN, `M2` UNVERIFIED), subsequent phases (Phase 8+), and Git operations remain NOT authorized.*
