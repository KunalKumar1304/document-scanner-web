# Document Scanner App V2 — Phase 9 Stage 4 Implementation Report

**Document:** `Documentation/Phase9/STAGE4_IMPLEMENTATION_REPORT.md`  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Stage:** 4 — Classification Confidence & Uncertainty (`F122`), `API-11`, `API-12` & Frontend Integration  
**Date:** 2026-12-28  
**Authoritative Requirements Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` (`SRS v1.4` remains unapproved and non-authoritative)  
**Stage 3 Closure Recorded:** `CLOSED — PASS — APPROVED FOR FORMAL PHASE 9 STAGE 3 CLOSURE` (`2026-12-28`; `P9-S3-R01 — RESOLVED`)  
**Stage 4 Status:** **`CLOSED — PASS WITH ONE LOW-SEVERITY FINDING`** (user approval `2026-12-28`)

> **Phase 9 Stage 4 is formally CLOSED (`2026-12-28`).** Independent review returned **`PASS WITH ONE LOW-SEVERITY FINDING — APPROVED FOR FORMAL PHASE 9 STAGE 4 CLOSURE`**, and the user explicitly approved formal closure on `2026-12-28`. Finding **`P9-S4-R01`** (Low — frontend runtime API validation) is retained without correction as **`OPEN — ACCEPTED RESIDUAL`**. Phase 9 is **NOT** complete. Stage 5 and Phase 10 OCR have **NOT** been started and remain **`NOT AUTHORIZED`**.

---

## 1. Stage 4 Objectives & Status Distinction

Implemented:
1. **`F122` — Classification confidence estimate & uncertainty** (`backend/app/services/classification_confidence.py`).
2. **`API-11` — Read-only document quality assessment endpoint** (`backend/app/api/quality.py`).
3. **`API-12` — Read-only document classification endpoint** (`backend/app/api/classification.py`).
4. **Frontend integration** (`types/api.ts`, `services/api.ts`, `utils/errorMessages.ts`, `components/quality/*`, `components/classification/*`, and `ScannerWorkspace.tsx`).
5. **Backend unit/API tests, frontend Vitest component tests, Ruff lint/format, ESLint, Vite production build, and live Browser QA.**

Status matrix:

| Area | Implemented | Tested | Independently Verified | Provisional / Uncalibrated | Evaluated on Real Labeled Data |
|---|:---:|:---:|:---:|:---:|:---:|
| `F122` confidence & uncertainty | Yes | Yes (5 unit tests + API-12) | **No** | Yes (`< 0.55` / `< 0.12`) | **No** (Stage 5) |
| `API-11` (`POST .../quality`) | Yes | Yes (2 API tests + Browser QA) | **No** | Yes (`provisional_uncalibrated`) | **No** (Stage 5) |
| `API-12` (`POST .../classify`) | Yes | Yes (2 API tests + Browser QA) | **No** | Yes (`provisional_uncalibrated`) | **No** (Stage 5) |
| Frontend UI (`QualityAssessmentPanel`, `ClassificationPanel`) | Yes | Yes (13 new Vitest + Browser QA) | **No** | Displays provisional state | **No** (Stage 5) |

---

## 2. `F122` — Confidence & Uncertainty Implementation

**Architectural placement note:** `F122` lives in `backend/app/services/classification_confidence.py` (following the repository's `backend/app/services/` convention alongside `batch_service.py` and `session_manager.py`) rather than adding a file inside `backend/app/classification/`, because all seven Stage 3 modules and `backend/tests/test_classification.py` (line 557: `assert len(py_files) == 7`) are frozen and unmodified. It reuses Stage 3 `DocumentClassificationResult` and `ClassScore` with zero duplication and zero FastAPI/Pydantic/OCR/ML/GPU imports.

**Terminology & formula (`CLASSIFICATION_CONFIDENCE_VERSION = "classification-confidence-v1"`):**
- `classification_score`: raw Stage 3 heuristic score in `[0.0, 1.0]`.
- `margin`: `top1 - top2` computed across competing specific classes (`!= "General Documents"`) so the catch-all fallback score does not mask competing-class margins; `0.0` for empty/single-candidate/blank inputs.
- `confidence_estimate`: deterministic bounded indicator `clamp01(0.65 * top1 + 0.35 * clamp01(margin / 0.40))`.
- **No `probability` or `calibrated_probability` field is exposed anywhere** (verified by unit and API tests).
- **Provisional SRS uncertainty gates:** `is_uncertain = True` when `confidence_estimate < 0.55` (`low_confidence_estimate`), `margin < 0.12` (`small_top_two_margin`), single candidate (`single_candidate_no_margin`), empty candidates (`no_candidates_available`), blank/low-info (`blank_or_low_information` / `too_small_for_layout`), or `General Documents` fallback (`confidence_estimate` capped at `0.49`).
- Preserves all seven `all_class_scores` without mutating Stage 3 objects; ranks `top_k_candidates` deterministically by `(-raw_score, label)`.
- `ConfidenceConfig` enforces `is_provisional=True`, `is_calibrated=False`, `calibration_status="provisional_uncalibrated"`, finite non-bool numeric parameters, `strength_weight + margin_weight == 1.0 ± 1e-9`, and `confidence_version == CLASSIFICATION_CONFIDENCE_VERSION`.

---

## 3. API Contracts (`API-11` & `API-12`)

Both routers are registered on `api_v1_router` in `backend/app/api/router.py`, reuse `SessionManager.acquire_operation` / `get_image_record_locked`, `_load_bgr_image`, `resolve_confined_path`, `_run_thread_holding_lease`, and the existing `ErrorResponse` handlers. Neither endpoint writes files, mutates session/page/batch/export state, or triggers scanning/detection.

### 3.1 `API-11` — `POST /api/v1/sessions/{session_id}/images/{image_id}/quality`
- Request: `QualityAssessRequest` (`extra="forbid"`, `target: "original" | "warped" = "warped"`).
- Missing `warped.png` or `not image.has_warped` when `target="warped"` returns structured **HTTP `422`** (`warped_image_unavailable`); **never** silently substitutes `original`.
- Response (`QualityAssessResponse`): `target`, `width`, `height`, `algorithm_version`, `scoring_config_version`, `recommendations_version`, `is_provisional`, `is_calibrated`, `calibration_status`, `blur`, `brightness`, `overexposure`, `contrast`, `sub_scores`, `raw_weighted_score`, `score`, `tier`, `is_indeterminate`, `indeterminate_reasons`, `applied_caps`, `weights`, and ordered `recommendations` (with `evidence_keys`, `suggested_action.action_id`, and `irreversible_loss_note`).
- Errors: `404` (`session_not_found`, `image_not_found`, cross-session isolation), `422` (`validation_error`, `warped_image_unavailable`, `invalid_image_state`), safe `500` (`internal_error`, no filesystem paths or exception text leaked).

### 3.2 `API-12` — `POST /api/v1/sessions/{session_id}/images/{image_id}/classify`
- Request: `ClassifyRequest` (`extra="forbid"`, empty `{}` or no body). Unsupported OCR fields (`use_ocr_cues=true/false`, `ocr`) and unknown fields are rejected with **HTTP `422`** (`validation_error`).
- Target selection: uses existing `warped.png` if available, else `original` (independent of boundary detection), explicitly reporting `target`.
- Response (`ClassifyResponse`): `label`, `classification_score`, `confidence_estimate`, `margin`, `is_uncertain`, `uncertainty_reasons`, `confidence_kind="heuristic_estimate"`, `confidence_version`, `confidence_threshold`, `margin_threshold`, `score_kind`, `fallback_reason`, `top_k`, `all_scores` (all 7 labels), `target`, dimensions, `scale_factor`, `is_blank_or_low_info`, `feature_version`, `algorithm_version`, `is_provisional`, `is_calibrated`, `calibration_status`, and `provisional_note`. No `probability` field.

---

## 4. Frontend Architecture

- **Types (`frontend/src/types/api.ts`):** Added Stage 4 DTOs and `as const` unions (compliant with `erasableSyntaxOnly: true`, no `enum`, no `probability` field).
- **API client (`frontend/src/services/api.ts`):** Added `isQualityAssessResponse`, `assessImageQuality`, `isClassifyResponse`, and `classifyDocumentImage` using existing `executeRequest`, CSRF/request-ID headers, timeout (`SCAN_TIMEOUT_MS`), and `AbortSignal`.
- **Error mapping (`frontend/src/utils/errorMessages.ts`):** Added plain-language mappings for `warped_image_unavailable` and `invalid_image_state`.
- **Components:**
  - `components/quality/QualityScoreBadge.tsx` — color + explicit text tier/score and `Provisional · Uncalibrated` badges.
  - `components/quality/QualityRecommendations.tsx` — ordered `Capture advice` vs `Optional enhancement` cards, `evidence_keys`, irreversible-loss caveats, and manual-only `action_id` display.
  - `components/quality/QualityAssessmentPanel.tsx` — target radio group (`Original` / `Warped`), explicit on-demand `Assess quality` button, `AbortController` + sequence-number stale-response guard, loading/empty/error/retry states, applied caps, 4 diagnostic sub-scores + raw metrics, and recommendations.
  - `components/classification/ClassificationCandidates.tsx` — ordered top-K list with score bars and keyboard-accessible `<details>` rule-contribution breakdowns.
  - `components/classification/ClassificationPanel.tsx` — on-demand `Classify document` button, stale-response guard, loading/empty/error/retry states, predicted class, raw rule score, heuristic estimate labeled **`(not probability)`**, top-two margin, non-color-only `Uncertain — review manually` / `Clear heuristic match` badge, uncertainty reasons, provisional note, and top-K candidates.
- **Integration (`components/workspace/ScannerWorkspace.tsx`):** Added both cards to the workspace sidebar keyed by `${activeImage.sessionId}-${activeImage.imageId}`. Zero changes to Phase 8 `BatchPage`, `PageOrganizer`, `BatchQueuePanel`, `MultiPageExportPanel`, or `ScanControlsPanel`.

---

## 5. Exact Files Created & Modified

### Created
1. `backend/app/services/classification_confidence.py`
2. `backend/app/api/quality.py`
3. `backend/app/api/classification.py`
4. `backend/tests/test_confidence.py`
5. `backend/tests/test_quality_api.py`
6. `backend/tests/test_classification_api.py`
7. `frontend/src/components/quality/QualityScoreBadge.tsx`
8. `frontend/src/components/quality/QualityRecommendations.tsx`
9. `frontend/src/components/quality/QualityAssessmentPanel.tsx`
10. `frontend/src/components/quality/QualityAssessmentPanel.test.tsx`
11. `frontend/src/components/classification/ClassificationCandidates.tsx`
12. `frontend/src/components/classification/ClassificationPanel.tsx`
13. `frontend/src/components/classification/ClassificationPanel.test.tsx`
14. `Documentation/Phase9/STAGE4_IMPLEMENTATION_REPORT.md` (this report)

### Modified
15. `backend/app/api/router.py` — registered `quality_router` and `classification_router`.
16. `frontend/src/types/api.ts` — additive Stage 4 DTOs.
17. `frontend/src/services/api.ts` — additive `assessImageQuality` and `classifyDocumentImage` helpers.
18. `frontend/src/utils/errorMessages.ts` — added `warped_image_unavailable` and `invalid_image_state`.
19. `frontend/src/components/workspace/ScannerWorkspace.tsx` — mounted both read-only sidebar panels.
20. `Documentation/Phase9/STAGE3_IMPLEMENTATION_REPORT.md` — recorded approved Stage 3 formal closure (`2026-12-28`).
21. `Documentation/Phase9/PHASE9_IMPLEMENTATION_PLAN.md` — recorded Stage 3 closure and Stage 4 progress.

*(Final SHA-256 digests of every file are recorded in the completion report and verified against the review ZIP.)*

---

## 6. Verification Commands and Actual Results

**Environment:** Windows `11-10.0.26300-SP0`; Backend `backend\.venv\Scripts\python.exe` (Python `3.13.15`, OpenCV `5.0.0`, NumPy `2.2.6`, pytest `9.2.0`, Ruff `0.17.8`); Frontend Node/Vite `8.4.4`, Vitest `5.1.2`, ESLint `10.17.0`, TypeScript `~6.0.3`.

| Check | Exact Command | Actual Result | Exit |
|---|---|---|---:|
| Backend Ruff lint | `.\.venv\Scripts\ruff.exe check app tests` | `All checks passed!` (after fixing 4 initial E501 lines in `classification_confidence.py` and `test_confidence.py`) | `0` |
| Backend Ruff format | `.\.venv\Scripts\ruff.exe format --check app tests` | `81 files already formatted` | `0` |
| Backend bytecode compile | `.\.venv\Scripts\python.exe -m py_compile` (7 Stage 4 `.py` files) | Clean compilation | `0` |
| Backend pytest (Stage 4 + Phase 9 + Phase 7/8 integration) | `.\.venv\Scripts\python.exe -m pytest tests/test_confidence.py tests/test_quality_api.py tests/test_classification_api.py tests/test_classification.py tests/test_quality_primitives.py tests/test_quality_scoring.py tests/test_detection.py tests/test_scanner.py tests/test_enhancement.py tests/test_scanning_api.py tests/test_batch_api.py tests/test_pages_api.py tests/test_sessions_and_storage.py -q` | **`234 passed, 1 warning in 19.01s`** (`0` failed, `0` skipped; warning is pre-existing `StarletteDeprecationWarning` on `httpx`) | `0` |
| Backend F122 re-run after E501 wrap | `.\.venv\Scripts\python.exe -m pytest tests/test_confidence.py -q` | **`5 passed in 0.14s`** | `0` |
| Frontend ESLint | `npm run lint` | Clean (`0` errors) | `0` |
| Frontend Vitest | `npm test` | **`29` test files passed, `164` tests passed in `5.91s`** (after adding `cleanup()` in `afterEach` of the 2 new test files) | `0` |
| Frontend `tsc` | `npx tsc --noEmit -p tsconfig.app.json` | **`0` errors in Stage 4 files**; `12` pre-existing errors in untouched Phase 8 test files (`CameraCaptureModal.test.tsx`, `MultiPageExportPanel.test.tsx`, `MultiPageContext.test.tsx`) | `2` |
| Frontend production build | `npx vite build` | **`✓ built in 251ms`** (`dist/index.html` `0.78 kB`, CSS `51.69 kB`, JS `496.43 kB`) | `0` |

*Note on `npm run build`: Because `package.json` defines `build` as `tsc -b && vite build`, `npm run build` stops at the `12` pre-existing Phase 8 test-file TypeScript errors (`FE_BUILD_EXIT=2`), whereas `npx vite build` succeeds cleanly. Those Phase 8 test files were intentionally left unmodified to honor protected-file boundaries.*

---

## 7. Live Browser QA (Automated Subagent)

Executed against live FastAPI (`http://127.0.0.1:8000`) and Vite dev server (`http://127.0.0.1:5173`) using a staged synthetic `sample_invoice.png` (`600 × 840 px`, `14.1 KB`):

- **Workspace load (`/`):** `PASS` (`Connected · Ready`, `0` uncaught console/page errors; note 2 initial StrictMode-aborted `/health` & `/ready` fetches on mount).
- **Upload + sidebar panels:** `PASS` — session activated, `Quality assessment` and `Document classification` cards appeared.
- **`API-11` (`Original`):** `PASS` — `Excellent (90.6 / 100)`, `Provisional · Uncalibrated`, all 4 sub-scores (`Blur 100%`, `Brightness 65%`, `Overexposure 100%`, `Contrast 90%`), 4 ordered recommendations with evidence keys and manual-only action IDs (`apply_brightness_mild_reduce`, `apply_clahe`).
- **`API-11` (`Warped` before scan):** `PASS` — expected HTTP `422` rendered graceful inline alert (`Warped Scan Unavailable` — no uncaught errors, never substituted `original`).
- **`API-12`:** `PASS` — `Invoices`, `Uncertain — review manually`, `Provisional · Uncalibrated`, `Raw rule score: 0.48`, `Heuristic estimate: 0.54 (not probability)`, `Top-two margin: 0.26`, `Assessed target: Original`, `Uncertainty reasons: low_confidence_estimate`, 3 top-K candidates, and expanded 6 rule contributions cleanly rendered.
- **Responsive mobile (`390×844`):** `PASS` — cards measured `343.2 px` wide inside `375.2 px` body; zero horizontal clipping/overflow.
- **Phase 8 route preservation (`/batch`):** `PASS` — rendered `Processing Dashboard`, `Provisional detector` (`BLK-P6-01 open, is_provisional=True`), upload zone, queue, organizer, and multi-page export sections cleanly (host-verified screenshot: `final_step_19.png`).
- **Minor accessibility observation (non-blocking):** Browser QA noted the native `<details><summary>` toggle for rule contributions did not expose an explicit `aria-expanded` attribute in its accessibility-tree dump (standard HTML5 disclosure keyboard semantics remain active).

Both temporary dev servers were terminated after QA.

---

## 8. Security, Non-Mutation & Performance Notes

- **Security:** Session ownership checked via `manager.acquire_operation(...)` (404 on missing/cross-session); path traversal blocked via `resolve_confined_path`; `extra="forbid"` rejects unknown/`use_ocr_cues` fields with 422; `500` error tests confirmed zero path/exception leakage.
- **Non-mutation & determinism:** Both API test suites verified identical SHA-256 session-directory snapshots (bytes & file list) before/after calls and identical repeated JSON responses.
- **Bounded frontend requests:** Panels trigger strictly on explicit button click (no automatic per-page fan-out or polling), abort in-flight requests on unmount/target/image change, and guard state updates with monotonic request sequence counters.
- **Latency note:** Live synthetic `sample_invoice.png` assessments completed interactively in milliseconds on CPU (no formal Stage 5 p50/p95 benchmark harness executed; Stage 5 work remains unauthorized).

---

## 9. Known Limitations & Remaining Stage 5 Work

1. **Unverified calibration & evaluation (High):** All quality thresholds/weights/caps, classification heuristics, and `F122` gates (`< 0.55`, `< 0.12`) remain `provisional_uncalibrated`. Human-rated quality calibration and seven-class labeled evaluation (`Macro-F1`, confusion matrix) belong to **Stage 5** (`M2 = UNVERIFIED`; MIDV-500 unused).
2. **Pre-existing Phase 8 test TypeScript errors (`12` errors):** `npm run build` (`tsc -b && vite build`) fails solely on untouched Phase 8 test files (`CameraCaptureModal.test.tsx`, `MultiPageExportPanel.test.tsx`, `MultiPageContext.test.tsx`); `0` errors exist in Stage 4 files, and `npx vite build` succeeds.
3. **Pre-existing environment items:** `StarletteDeprecationWarning` (`httpx` in `fastapi/testclient.py:1`) and `backend/requirements-dev.txt` UTF-8 BOM remain untouched.
4. **Full backend stress/performance suite & live Linux execution:** Full `pytest` including 12MP stress tests was not re-run (234 targeted Stage 4 + Phase 7/8 integration tests passed); live Linux execution unavailable on this Windows host.
5. **Independent `F122` module location:** Placed in `backend/app/services/classification_confidence.py` to keep frozen Stage 3 `backend/app/classification/` (7 files) and `backend/tests/test_classification.py` untouched.
6. **Minor browser QA note:** Native `<details>` disclosure toggle lacks explicit `aria-expanded` in the tested accessibility dump.

---

## 10. Mandatory Invariants & Formal Closure Record

| Invariant | Verified State |
|---|---|
| Authoritative SRS | `v1.3` only (`v1.4` non-authoritative) |
| `BLK-P6-01` | `OPEN` |
| `M2` | `UNVERIFIED` (MIDV-500 unused) |
| `is_provisional` / `is_calibrated` / `calibration_status` | `True` / `False` / `"provisional_uncalibrated"` |
| `F130–F132` | `EXCLUDED` |
| Human-rated quality calibration acceptance | `OPEN` |
| Phase 7, Phase 8, Phase 9 Stages 0–3 | `CLOSED` / unchanged (verified via SHA-256) |
| Phase 9 Stage 4 | **`CLOSED`** (user approval `2026-12-28`) |
| `P9-S4-R01` (Low) | **`OPEN — ACCEPTED RESIDUAL`** (no correction authorized) |
| Stage 5 & Phase 10 OCR | `NOT AUTHORIZED` (not started) |
| Dependencies / datasets / existing archives | Unchanged |
| Git operations | None performed |

- **Review archive:** `C:\Users\kunal\Desktop\Phase9_Stage4_Independent_Review.zip` (`89,603` bytes, `21` entries, SHA-256 `FA7EC955E321721537858E98177D7C19AFC65DF33E3E84188981673F9C7650FD`; unchanged during documentation-only closure).
- **Approved review verdict:** **`PASS WITH ONE LOW-SEVERITY FINDING — APPROVED FOR FORMAL PHASE 9 STAGE 4 CLOSURE`**
- **Final Stage 4 verdict:** **`PASS WITH ONE LOW-SEVERITY FINDING`**
- **Independent review recommendation:** Approved for formal closure.
- **User closure approval date:** `2026-12-28` (documentation-only administrative closure; no source code, tests, builds, benchmarks, or browser QA were modified or rerun).
- **Formal Stage 4 status:** **`CLOSED`** (Phase 9 is NOT complete; Stage 5 and Phase 10 OCR remain **`NOT AUTHORIZED`**).

### 10.1 Accepted Residual Finding — `P9-S4-R01`

| Field | Value |
|---|---|
| Finding ID | `P9-S4-R01` |
| Severity | `Low` |
| Area | Frontend runtime API validation |
| Status | **`OPEN — ACCEPTED RESIDUAL`** |
| Description | The frontend runtime validators check the presence and broad container types of nested response structures but do not validate every nested field and value type consumed by the components. Malformed API responses could therefore pass validation and potentially cause frontend runtime errors. |
| Recommendation | Strengthen nested runtime validation in a future separately authorized task. |
| Closure Disposition | Accepted as a documented Low-severity residual. It does not prevent formal Stage 4 closure. Not implemented during Stage 4 closure. |
