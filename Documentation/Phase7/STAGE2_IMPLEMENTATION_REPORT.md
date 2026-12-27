# Phase 7 — Stage 2 Implementation Report (Option A: Provisional)

**Stage:** Stage 2 — Provisional Advanced Detection, Confidence Governance & API-07 Extensions (Option A)  
**Date:** `2026-12-27`  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` *(sole authoritative requirements baseline)*  
**Plan Reference:** `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md`  
**Status:** **`CLOSED — PASS WITH MINOR FINDINGS` (Option A — `2026-12-27`)**

---

## 1. Requirements Implemented (Stage 2 Provisional Scope Only)

| Req / API | Status | Summary |
| :--- | :---: | :--- |
| **F11** Off-Centre Detection | Implemented (Synthetic-Verified) | Full-frame working analysis without centre bias; accepts smaller off-centre documents (`area_ratio >= 0.04`); verified across all 9 spatial zones and cluttered distractor scenes. |
| **F12** Rotated Document Detection | Implemented (Synthetic-Verified) | Orientation-agnostic quadrilateral ordering and scoring across `0°/±15°/±30°/±45°/90°/180°/270°`. |
| **F16** Boundary-Touch Detection | Implemented (Synthetic-Verified) | `pad=12` px mask padding prior to `cv2.findContours`, unpadded and clamped strictly to `[0..W-1, 0..H-1]`. Unambiguous short-edge/vertex contact auto-detects with `needs_manual_review=False`. |
| **F17** Clipped Document Detection | Implemented (Synthetic-Verified) | Distinguishes boundary contact from positively supported clipping; applies `CONFIDENCE_CLIPPED_CAP = 0.44` before final multi-document ranking (`M-S2-01`) so capped clipped candidates cannot outrank valid unclipped documents while single-doc/clipped-only `F17` safety remains intact. Ambiguous flush-border contacts stay conservatively `is_clipped=False` with `needs_manual_review=True`. |
| **F18** Multiple Document Detection | Implemented (Synthetic-Verified) | Deduplicates same-object overlaps (`polygon_iou > 0.35`, `DEFAULT_CANDIDATE_IOU_THRESHOLD`) and ranks all distinct surviving documents strictly descending by effective `confidence` before `max_candidates` truncation. |
| **F19** Irregular Boundary Handling | Implemented (Synthetic-Verified) | Fast path uses `cv2.convexHull` + polygon approximation/`minAreaRect`; gated `cv2.createLineSegmentDetector` (`LSD`) 4-line intersection refinement validates non-parallelism, frame-margin bounds, convexity (`validate_quad_points`), and score improvement, preserving valid candidates or emitting safe `F22` fallback on failure. |
| **F20** Heuristic Confidence & Manual Review | Implemented (Heuristic Only) | Bounded `[0.0, 1.0]` multi-factor heuristic scalar score with explicit `needs_manual_review` flag. **No statistical or empirical confidence calibration claims are made.** |
| **F96** Conditional Stage Gating | Implemented (Verified via `stage_path`) | `lsd_line_refinement` runs strictly when primary `best_score < 0.72` or `solidity < 0.85`; clean high-contrast captures bypass it cleanly. |
| **F97** Detection Timing | Implemented (Verified) | Per-stage `time.perf_counter()` millisecond timings (`resize_ms`, `segmentation_ms`, `candidate_ms`, `refinement_ms`, `scoring_ms`, `total_ms`). |
| **API-07** `POST /detect` (Extended) | Implemented & Backward-Compatible | Optional `DetectRequest` (`diagnostic: bool = False`, `max_candidates: int = 5` `[1..10]`) and additive `DetectResponse` fields (`needs_manual_review`, `candidates`, `stage_path`, `timings_ms`). Empty-body POST preserves existing compatibility (`stage_path=None`, `timings_ms=None`). On `F22` fallback paths with zero qualified candidates, `DetectResponse.candidates` is returned as `[]` (empty list, schema field default `None` when omitted). |

---

## 2. Files Modified

- `backend/app/detection/geometry.py` — Added `DEFAULT_CANDIDATE_IOU_THRESHOLD = 0.35` and fail-safe `polygon_iou` (`cv2.intersectConvexConvex` with degenerate/non-convex/zero-area protection returning `0.0`).
- `backend/app/detection/base.py` — Added frozen `CandidateQuad` dataclass and immutable-default fields on `DetectionResult` (`needs_manual_review`, `candidates`, `stage_path`, `timings_ms`).
- `backend/app/detection/__init__.py` — Exported `CandidateQuad`, `DEFAULT_CANDIDATE_IOU_THRESHOLD`, and `polygon_iou`.
- `backend/app/detection/classical.py` — Implemented Stage 2 upgrades (`F11`, `F12`, `F16`, `F17`, `F18`, `F19`, `F20`, `F96`, `F97`, `CONFIDENCE_CLIPPED_CAP = 0.44`) and resolved `M-S2-01` via `_build_working_candidate`, two-stage same-object NMS + effective-confidence ranking, and paired full-resolution candidate selection while preserving non-Canny/non-Sobel constraints (`ARCH-01`).
- `backend/app/models/schemas.py` — Added `CandidateQuadSchema`, `DetectRequest` (with `extra="forbid"` and strict boolean/int validators), and additive fields on `DetectResponse`.
- `backend/app/api/scanning.py` — Extended `detect_document` (`API-07`) to accept optional `DetectRequest`, pass `max_candidates` to `ProvisionalClassicalV1Detector.detect`, populate `needs_manual_review` and `candidates` (`[]` on `F22` fallback), and gate `stage_path`/`timings_ms` behind `diagnostic=True`.
- `frontend/src/types/api.ts` — Added optional additive TypeScript DTO definitions (`DetectCandidateQuad`, `DetectRequest`, and optional `needs_manual_review`, `candidates`, `stage_path`, `timings_ms` on `DetectResponse`) with zero runtime behaviour change.
- `backend/tests/test_detection.py` — Added synthetic positive, negative, fallback, and remediation tests covering all 9 `F11` zones, cluttered distractors, `0°/±15°/±30°/±45°/90°/180°/270°` rotations, `F16` vertex contact vs. ambiguous flush border vs. `F17` clipping, `M-S2-01` mixed clipped/unclipped ranking, `F18` malformed `polygon_iou`, `F19`/`F96`/`F97` (including failed LSD without primary -> `F22` fallback and LSD score improvement on a notched primary), and `F20`.
- `backend/tests/test_scanning_api.py` — Extended `test_api07_detect_compatibility_and_diagnostic_mode` with `F22` empty-candidates (`[]`) check alongside empty-body compatibility, `diagnostic=True`, `max_candidates` capping, and `422` validation guards.
- `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md` — Final documentation cleanup and formal closure update: reconciled Stage 1 (`CLOSED`), Stage 2 (`CLOSED — PASS WITH MINOR FINDINGS`, Option A), Stage 3 (`CLOSED — PASS`), Stage 4 (`NOT AUTHORIZED`), `BLK-P6-01` (`OPEN`), `M2` (`UNVERIFIED`), and updated lines `174`, `177`, `423`, and `449–450` (`L-S2-01`).

---

## 3. Technical Summary & Audit Remediation

1. **Detection Geometry (`geometry.py`):** `polygon_iou` validates both quads via `validate_quad_points(..., min_area=1e-6)` before calling `cv2.intersectConvexConvex`. Any invalid, collinear, non-convex, self-intersecting, or unordered/bowtie polygon is rejected and returns `0.0` rather than attempting independent canonicalization of arbitrary corner lists; canonical `[TL, TR, BR, BL]` ordering runs upstream inside `classical.py` (`order_corners_tl_tr_br_bl`).
2. **`M-S2-01` Clipping Cap & Multi-Document Ranking (`classical.py`):** `_build_working_candidate` applies `CONFIDENCE_CLIPPED_CAP` (`0.44`) to `effective_score` immediately after `_assess_boundary_clipping`. `_suppress_overlapping_candidates` performs same-object overlap deduplication (`IoU > 0.35`, using `raw_score` tie-breaking so an interior/fragment mask cannot erase a tighter clipped boundary on the same page), and then sorts **all** surviving distinct candidates strictly descending by effective `score` (`confidence`) prior to `max_candidates` truncation. Scaled full-resolution candidates retain exact pairing with working metadata so `top_full` (`candidates[0]`) and `top_working` stay strictly synchronized. Consequently, an eligible unclipped document (e.g., `0.82`) always outranks a capped clipped document (`0.44`), even when `max_candidates=1`.
3. **Boundary vs. Clipping Governance (`classical.py`):** `pad=12` px padding closes frame-touching contours without artificial breaks, simple vertex/short edge contact (`flush_edges == []`) auto-detects cleanly (`is_clipped=False, needs_manual_review=False`), ambiguous flush borders conservatively avoid false clipping while requesting review (`is_clipped=False, needs_manual_review=True`), and positively supported clipping enforces `CONFIDENCE_CLIPPED_CAP = 0.44`, `auto_detected=False`, and `needs_manual_review=True`.
4. **Gated Line Refinement (`F19`/`F96`):** `lsd_line_refinement` runs strictly when `best_primary` is absent, `score < 0.72`, or `solidity < 0.85`. Degenerate/parallel/distant intersections are discarded without overwriting valid primary candidates; when both primary and LSD fail, `F22` safe fallback is emitted (`auto_detected=False`, `needs_manual_review=True`).
5. **API-07 & TypeScript Contract (`scanning.py`, `types/api.ts`):** `POST /detect` preserves empty-body compatibility (`stage_path=None`, `timings_ms=None`), emits `candidates: []` on `F22` fallback responses, and exposes optional additive fields cleanly in `frontend/src/types/api.ts`.

---

## 4. Verification Results

*(Backend checks executed using `.\.venv\Scripts\python.exe` with `PYTHONPATH` referencing the local Python 3.13 `site-packages` for existing `numpy`/`opencv-python-headless`, per `ENV-P7-01`; zero new packages installed.)*

| Suite / Check | Command | Exact Result |
| :--- | :--- | :--- |
| **Ruff Format Check** | `.\.venv\Scripts\python.exe -m ruff format --check app tests` | **Passed** (`43 files already formatted`) |
| **Ruff Lint** | `.\.venv\Scripts\python.exe -m ruff check .` | **Passed** (`All checks passed!`) |
| **Full Backend Regression** | `.\.venv\Scripts\python.exe -m pytest -q` | **`164 passed, 1 warning`** in `12.89s` (`StarletteDeprecationWarning`) |
| **Targeted Stage 2 + Adapter** | `.\.venv\Scripts\python.exe -m pytest -v tests/test_detection.py tests/test_scanning_api.py -k "m_s2_01 or f11 or f12 or f16 or f19 or api07 or backend_adapter"` | **`29 passed, 24 deselected, 1 warning`** in `1.76s` |
| **Frontend TypeScript (`tsc`)** | `npx tsc -p tsconfig.app.json --noEmit` | **Passed** (exit `0`) |
| **Frontend ESLint** | `npx eslint .` | **Passed** (exit `0`) |
| **Frontend Vitest** | `npx vitest run` | **`17 test files passed (17)`, `91 passed (91)`** in `3.59s` |
| **Frontend Vite Build** | `npm run build` (`tsc -b && vite build`) | **Passed** (`56 modules transformed`, built in `181ms`) |

---

## 5. Governance, Identity & Open Blockers

- **Provisional Detector Identity Preserved:**
  - `pipeline_id == "provisional_classical_seg_contour_v1"`
  - `pipeline_version == "0.1.0-provisional"`
  - `is_provisional == True`
- **Blockers & Restrictions Preserved:**
  - **`BLK-P6-01` remains `OPEN`.**
  - **`M2` (MIDV-500 licensing status) remains `UNVERIFIED`.**
  - **Real-dataset execution is `NOT AUTHORIZED`** (zero real-dataset experiments executed; all Stage 2 verification used synthetic fixtures only).
  - **No statistical/empirical confidence calibration claims.**
  - **No production detector lock-in**, **zero new dependencies added** (`SciPy`/`scikit-image` remain deferred), and **zero Git operations performed**.
  - **Stage 3 remains `CLOSED` (`PASS`); Stage 4 remains `NOT AUTHORIZED`.**

---

## 6. Remaining Limitations

1. **Synthetic-Only Validation:** Synthetic pages cannot replicate licensed real camera noise, desk clutter complexity, specular glare, lens distortion, or physical multi-page overlap near borders.
2. **Heuristic Confidence Only:** `confidence` and `needs_manual_review` thresholds remain bounded classical heuristics until `BLK-P6-01` and `M2` clear for licensed real-dataset calibration.
3. **Evaluation Harness Adapter:** `BackendDetectorProvider` preserves Phase 6 interoperability using core `DetectionResult` attributes; surfacing multi-candidate or diagnostic fields in offline reports belongs to future authorized work.
4. **Local Python Environment Note (`ENV-P7-01`):** Running backend pytest in this workspace relies on `PYTHONPATH` referencing Python 3.13 `site-packages` for `numpy` and `opencv-python-headless`.
5. **Runtime Minor Observation (Non-Blocking):** On clipped-only high-contrast scenes, capping the clipped working candidate score at `0.44 < 0.72` causes `lsd_line_refinement` to execute harmlessly while preserving `F17` safety.

---

## 7. Formal Closure Verdict & Audit Resolution

- **Closure Verdict:** **`CLOSED — PASS WITH MINOR FINDINGS` (Option A — `2026-12-27`)**
- **Independent Read-Only Review:** Completed.
  - **`M-S2-01` (Medium — Clipped/unclipped multi-document ranking):** **RESOLVED.**
  - **`L-S2-02` (Low — Synthetic coverage, API `F22` `candidates: []` parity, report wording, and TS DTO types):** **RESOLVED.**
  - **`L-S2-01` (Low — Phase 7 plan status consistency & final footer/sub-heading cleanup):** **RESOLVED** through final documentation cleanup in `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md`.
- **Next Step:** Stage 2 (Option A) is formally closed. **STOP** and await separate explicit user authorization before beginning Stage 4.
