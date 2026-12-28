# Document Scanner App V2 — Phase 9 Stage 5 Evaluation & Verification Report

**Document:** `Documentation/Phase9/STAGE5_IMPLEMENTATION_REPORT.md`  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Stage:** 5 — Evaluation, Regression, Security & Phase Closure  
**Date:** 2026-12-28  
**Authorization:** Explicitly authorized by user (`2026-12-28`; evaluation/verification only — no source/test modifications)  
**Authoritative Requirements Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` (`SRS v1.4` unapproved and non-authoritative)  
**Stage 5 Status:** **`CLOSED`** (`2026-12-28`)  
**Phase 9 Closure Verdict:** **`CLOSED — APPROVED WITH DOCUMENTED RESIDUAL FINDINGS AND DEFERRED DATA/CALIBRATION GATE`** (effective `2026-12-28`; Phase 10 OCR remains **`NOT AUTHORIZED`**)

---

## 1. Environment & Versions

- **OS:** `Windows-11-10.0.26300-SP0` (WSL binary present, `wsl -l -q` returned empty — **no Linux distro installed**, so live Linux execution unavailable)
- **Backend (`backend\.venv\Scripts\python.exe`):** Python `3.13.15`, FastAPI `0.168.1`, Uvicorn `0.58.0`, Pydantic `2.14.4`, NumPy `2.2.6`, `opencv-python-headless` `5.0.0.93`, Pillow `12.3.0`, pytest `9.2.0`, Ruff `0.17.8`
- **Frontend (`frontend/`):** Node `C:\Program Files\nodejs\node.EXE`, React `^19.3.1`, React Router `^7.18.8`, TypeScript `~6.0.3`, Vite `8.4.4` (manifest `^8.4.3`), Vitest `5.1.2`, ESLint `^10.17.0`

*(No packages were installed, upgraded, downgraded, or removed.)*

---

## 2. Evaluation Reports Summary

1. **Quality Evaluation (`F111–F116`)** — see [QUALITY_EVALUATION_REPORT.md](./QUALITY_EVALUATION_REPORT.md):
   - No human-rated quality dataset or rubric exists locally (`datasets/annotations/`, `evaluation/`, `input/` empty; `MIDV-500` excluded).
   - Human-agreement metrics are **`UNAVAILABLE`**; `is_provisional=True`, `is_calibrated=False`, `calibration_status="provisional_uncalibrated"`, and SRS human-rated calibration acceptance remains **`OPEN`**.
   - Synthetic controlled degradation sweeps (`seed=42`, `1200×1600` BGR) confirmed determinism (`True`), non-mutation (`True`), monotonic blur (`97.187 → 45.000`), monotonic contrast (`97.187 → 58.474 → Indeterminate`), monotonic uneven illumination (`0.8593 → 0.5646`), text-region glare capping (`critical_text_region_glare` at `r ≥ 60 px`), and recorded boundary observations (`P9-S5-R04`).
2. **Seven-Class Classification Evaluation (`F117–F122`)** — see [CLASSIFICATION_EVALUATION_REPORT.md](./CLASSIFICATION_EVALUATION_REPORT.md):
   - Exact 7 SRS v1.3 labels verified. No lawful independently labeled seven-class dataset exists locally (`MIDV-500` excluded); real-world Precision/Recall/Macro-F1/Accuracy/7×7 CM are **`UNAVAILABLE`**.
   - Synthetic diagnostic probe only: `7/7` canonical fixtures, `21/21` scale/brightness variants, `35/42` total variants; all `7` misses occurred on mild `±3°/±5°` rotation (`Invoices`/`Forms`/`Certificates` misclassified as `Letters` with `is_uncertain=False`, `conf=0.62–0.83` — **Finding `P9-S5-R02`, Medium**).
   - `F122` verified: deterministic top-K, `confidence_kind="heuristic_estimate"`, zero `probability` keys, provisional gates `< 0.55` / `< 0.12`, fallback capped at `0.49`.

---

## 3. API-11 and API-12 Verification

Executed read-only against isolated `tempfile.TemporaryDirectory` storage (`scratch/run_stage5_eval.py`, `TestClient`, `base_url="http://127.0.0.1"`):

| Check | API-11 (`POST .../quality`) | API-12 (`POST .../classify`) | Result |
|---|---|---|---|
| Valid `original` request | `200`, deterministic (`r1 == r2`), `prob_keys=[]` | `200`, deterministic (`c1 == c2`), `target="original"`, `all_scores=7`, `top_k=3`, `confidence_kind="heuristic_estimate"`, `prob_keys=[]` | PASS |
| Valid `warped` target (after `/scan` on dark-desk fixture) | `200`, `target="warped"`, non-mutated | `200`, `target="warped"`, non-mutated | PASS |
| Missing `warped` image | `422` (`warped_image_unavailable`; no silent fallback) | Uses `original` and reports `target="original"` | PASS |
| Invalid `target` / extra field | `422` (`thumbnail`, `extra=1`) | `422` (`use_ocr_cues=true`, `use_ocr_cues=false`, `ocr=true`) | PASS |
| Malformed non-UUIDv4 ID (`...0001`) | `422` (`invalid_image_id` / `invalid_session_id`) | `422` (`invalid_session_id`) | PASS |
| Missing UUIDv4 session / image | Covered in `test_quality_api.py` (`404`) | Covered in `test_classification_api.py` (`404`) | PASS |
| Cross-session image/owner isolation | `404` (`image_not_found`) | `404` (`image_not_found`) | PASS |
| Path traversal (`..%2F..%2Fetc%2Fpasswd`) | `404` | — (same FastAPI UUID path param + `resolve_confined_path`) | PASS |
| Corrupt upload (`NOT_A_REAL_PNG_BYTES`) | `415` (`invalid_image_signature`) | — | PASS |
| Session-dir SHA-256 snapshot before/after | Identical (`True`) | Identical (`True`) | PASS |
| Absolute path leakage across 13 error bodies | `0` leaks | `0` leaks | PASS |
| Safe `500` handling | Verified in `test_quality_api.py` | Verified in `test_classification_api.py` | PASS |

---

## 4. Full Regression Verification

### 4.1 Backend

| Command (from `backend/`) | Collected / Files | Result | Duration | Exit |
|---|---|---|---:|---:|
| `.\.venv\Scripts\ruff.exe check app tests` | `app`, `tests` | `All checks passed!` | — | `0` |
| `.\.venv\Scripts\ruff.exe format --check app tests` | `81` files | `81 files already formatted` | — | `0` |
| `.\.venv\Scripts\python.exe -m pytest -v` | `348` tests | **`347 passed, 1 failed, 1 warning`** | `74.02s` | **`1`** |

Per-file breakdown parsed from `task-755.log` (`348` total):
- **Phase 9 tests (`113/113` passed):** `test_quality_primitives.py` (`68`), `test_quality_scoring.py` (`10`), `test_classification.py` (`26`), `test_confidence.py` (`5`), `test_quality_api.py` (`2`), `test_classification_api.py` (`2`).
- **Phase 7 tests (`93/93` passed):** `test_detection.py` (`38`), `test_enhancement.py` (`12`), `test_scanner.py` (`17`), `test_scanning_api.py` (`15`), `test_export.py` (`11`).
- **Phase 8 & core platform tests (`141 passed, 1 failed`):** `test_phase8_batch_stress.py` (`3/3`, incl. 20-page 12MP stress), `test_batch_api.py` (`15`), `test_batch_upload.py` (`10`), `test_concurrency_and_isolation.py` (`14`), `test_config_and_errors.py` (`9`), `test_health.py` (`3`), `test_jobs_and_readiness.py` (`9`), `test_multipage_export.py` (`15`), `test_pages_api.py` (`15`), `test_sessions_and_storage.py` (`9`), `test_subprocess_runner.py` (`16`), `test_uploads_and_security.py` (`11`), and `tests/integration/test_phase8_batch_multipage.py` (`12 passed, 1 failed`).
- **Single failure (original Stage 5 evaluation run) — `P9-S5-R01` (Medium):** `tests/integration/test_phase8_batch_multipage.py::test_f04_camera_blob_e2e_and_phase7_exclusions` line 1145 failed (`AssertionError: assert 25 == 23`; line 1146 also forbade `"classify"` in paths). OpenAPI currently exposes `25` paths = `23` Phase 8 paths + `2` authorized Phase 9 paths (`/quality`, `/classify`), `0` OCR paths. Isolated read-only execution of the remaining F04 steps passed cleanly, including `searchable_pdf -> 422 ocr_not_available`. *(Subsequently addressed via separately authorized targeted test-only correction; see §10.)*
- **Warning:** Pre-existing `StarletteDeprecationWarning` (`httpx` in `fastapi/testclient.py:1`).

### 4.2 Frontend

| Command (from `frontend/`) | Result | Duration | Exit |
|---|---|---:|---:|
| `npm run lint` (`eslint .`) | Clean (`0` errors) | — | `0` |
| `npm test` (`vitest run`) | **`29/29` test files passed, `164/164` tests passed** | `6.31s` | `0` |
| `npx tsc --noEmit -p tsconfig.app.json` | **`12` pre-existing errors** strictly in untouched Phase 8 test files (`CameraCaptureModal.test.tsx`: 5, `MultiPageExportPanel.test.tsx`: 6, `MultiPageContext.test.tsx`: 1); `0` errors in Stage 4 files | — | **`2`** |
| `npm run build` (`tsc -b && vite build`) | Stopped by the same `12` pre-existing Phase 8 test-file TS errors (**full `tsc -b && vite build` did NOT pass**) | — | **`2`** |
| `npx vite build` | `✓ built in 212ms` (`dist/index.html` `0.78 kB`, CSS `51.69 kB`, JS `496.43 kB`) | `0.21s` | `0` |

*Note:* `npx vite build` alone is **not** reported as a passing full TypeScript-plus-production build; see **`P9-S5-R05`**.

---

## 5. Security Verification

| Area | Verification Basis | Result |
|---|---|---|
| Session isolation & ownership | `test_uploads_and_security.py` (`11/11`), `test_batch_api.py` (`15/15`), `test_sessions_and_storage.py` (`9/9`), Stage 5 cross-session probe (`404`) | PASS |
| Path confinement | `resolve_confined_path` + traversal probe (`404`) + `test_uploads_and_security.py` | PASS |
| Input validation | Malformed UUID (`422`), bad target (`422`), unknown/OCR fields (`422`), corrupt PNG upload (`415`) | PASS |
| Filesystem / unintended writes | Session-dir SHA-256 snapshot identical before/after sequential & concurrent API-11/API-12 calls (`True`) | PASS |
| Data isolation & concurrency | `test_concurrency_and_isolation.py` (`14/14`) + 6-worker concurrent API-11/API-12 probe (`6/6` `200`, identical JSON, snapshot unchanged) | PASS |
| Error sanitization | `0` absolute path leaks across `13` error bodies + safe `500` tests in `test_quality_api.py` / `test_classification_api.py` | PASS |
| OCR / ML / GPU / network / subprocess absence | Static AST audit of `21` Phase 9 Python modules (`app/quality/*`, `app/classification/*`, `classification_confidence.py`, `api/quality.py`, `api/classification.py`) | **`0` violations** |
| Non-mutation of images / page state | Raw NumPy buffer SHA-256 unchanged (`True`) + API snapshot checks (`True`) | PASS |
| Frontend runtime API validation | Stage 4 accepted residual `P9-S4-R01` remains unchanged (`OPEN — ACCEPTED RESIDUAL`) | Preserved |

---

## 6. Performance & Reliability Characterization

Measured on CPU (single-process Python `3.13.15` / `TestClient`, Windows 11) on deterministic synthetic PNGs (`1` warmup + `7` measured runs for direct CV; `10` calls at `1280×960`, `5` at `2400×1800` for API). **No post-hoc performance acceptance thresholds were invented.**

### 6.1 Direct CV Latency & Python Heap (`tracemalloc`)

| Resolution | MP | Quality p50 (ms) | Quality p95 (ms) | Quality Max (ms) | Classify p50 (ms) | Classify p95 (ms) | Classify Max (ms) | Py Heap Current (KiB) | Py Heap Peak (MiB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `640×480` | `0.31` | `47.22` | `49.33` | `49.77` | `24.36` | `25.05` | `25.05` | `18.8` | `43.96` |
| `1280×960` | `1.23` | `101.58` | `105.05` | `105.59` | `83.94` | `85.44` | `85.96` | `16.1` | `47.48` |
| `1920×1080` | `2.07` | `142.20` | `143.75` | `144.37` | `96.25` | `98.83` | `99.61` | `15.9` | `39.96` |
| `2400×1800` | `4.32` | `268.80` | `299.90` | `312.68` | `132.54` | `135.31` | `135.95` | `16.4` | `59.27` |
| `4000×3000` | `12.00` | `658.30` | `695.54` | `707.91` | `249.87` | `276.90` | `287.23` | `16.5` | `137.40` |

*Caveat:* `tracemalloc` tracks Python heap allocations only and does **not** measure OpenCV native C++ allocations. Retained heap after 7 iterations stayed flat (`15.9–18.8 KiB`), consistent with clean release of Python buffers.

### 6.2 End-to-End API Latency & Concurrency

- **API-11 (`1280×960`, 10 calls):** `p50 = 84.99 ms`, `p95 = 85.70 ms`
- **API-12 (`1280×960`, 10 calls):** `p50 = 50.77 ms`, `p95 = 52.88 ms`
- **API-11 (`2400×1800`, 5 calls):** `p50 = 301.86 ms`, `p95 = 305.12 ms`
- **API-12 (`2400×1800`, 5 calls):** `p50 = 99.96 ms`, `p95 = 100.41 ms`
- **Concurrency (`ThreadPoolExecutor(max_workers=6)`, mixed 3× API-11 + 3× API-12 on same image):** `6/6` HTTP `200`, deterministic payloads matched baseline (`True`/`True`), session snapshot unchanged (`True`).
- **Bounded frontend requests (static inspection of `QualityAssessmentPanel.tsx` & `ClassificationPanel.tsx`):** Strictly user-click triggered (zero auto-fetch/polling/fan-out); each panel uses `AbortController` + monotonic `seqRef` to cancel superseded or unmounted requests.

---

## 7. Live Browser QA Verification

Executed via `browser` subagent (`024ec917-4dc2-42d1-a345-bfa9d132a356`) against temporary FastAPI (`127.0.0.1:8000`) and Vite (`127.0.0.1:5173`) servers using **synthetic** `s5_qa_invoice.png` (`600×840`, `19.1 KB`, generated from `test_classification.py::_make_invoice`). Host-verified via `BROWSER_HOST_FACTS` (`visited_origins: http://127.0.0.1:5173`, `blocked_origins: none`) and screenshot `final_step_24.png` (visually inspected by coordinator):

1. **Initial load & backend status (`1280×800`) — `PASS`:** `Connected · Ready`, clean empty workspace, `0` uncaught console/page errors (note 2 initial React StrictMode-aborted `/health` & `/ready` fetches followed immediately by `200`).
2. **Upload & pre-run states — `PASS`:** Both `Quality assessment` and `Document classification` cards rendered pre-run instructions.
3. **`API-11` (`Warped` before scan) — `PASS`:** Returned expected HTTP `422` rendered as inline `role="alert"` (`Warped Scan Unavailable`), zero crash, no silent substitution of `original`.
4. **`API-11` (`Original`) — `PASS`:** Switching target cleared the prior alert; `Assess quality` rendered `Excellent (90.8 / 100)`, `Provisional · Uncalibrated`, all 4 sub-scores (`100%`, `66%`, `100%`, `91%`), and 4 ordered recommendations with evidence keys and manual-only action IDs (`apply_brightness_mild_reduce`, `apply_clahe`); zero `probability` text.
5. **`API-12` — `PASS` (minor ARIA note):** Rendered `Invoices`, `Clear heuristic match`, `Provisional · Uncalibrated`, `Raw rule score: 0.83`, `Heuristic estimate: 0.89 (not probability)`, `Top-two margin: 0.46`, `Assessed target: Original`, 3 top-K candidates, and keyboard-toggled (`Enter`/`Space`) `<details>` displaying 6 rule contributions.
6. **Keyboard & accessibility — `PASS` (minor ARIA notes):** `ArrowLeft`/`ArrowRight` toggled target radios; `Tab` traversed buttons/disclosures with visible focus outlines. Minor notes recorded under `P9-S5-R06`.
7. **Responsive mobile (`390×844`) — `PASS`:** Zero horizontal overflow (`horizontalScrollOccurred: false`); both cards measured `343.2 px` wide inside `375.2 px` viewport body.
8. **Phase 8 route preservation (`/batch`, `1280×800`) — `PASS`:** `Processing Dashboard`, `Provisional detector` notice, upload zone, batch queue, `Page Organizer`, and `Multi-Page Export` rendered cleanly with zero uncaught errors.

Both temporary dev servers were terminated immediately after QA.

---

## 8. Consolidated Findings Register

| ID | Severity | Area | Final Disposition | Summary & Evidence |
|---|---|---|---|---|
| `P9-S5-R03` | **High (Data Gate)** | Evaluation data & calibration | **`OPEN — ACCEPTED DEFERRED DATA/CALIBRATION GATE`** | No lawful human-rated quality set or labeled 7-class dataset exists locally; `MIDV-500` excluded (`M2 = UNVERIFIED`). Real-world seven-class benchmark remains `UNAVAILABLE`; human-rated quality calibration acceptance remains `OPEN`. Explicitly accepted as a deferred limitation under user's Phase 9 closure authorization (`2026-12-28`). Not technically resolved. |
| `P9-S5-R01` | **Medium** | `backend/tests/integration/test_phase8_batch_multipage.py:1142-1183` | **`INDEPENDENTLY VERIFIED — CORRECTION COMPLETE`** | Original defect: hardcoded pre-Phase-9 `len(paths) == 23` and no-`"classify"` assertions failed against the `25`-path OpenAPI surface. Targeted test-only correction replaced those with explicit route-and-HTTP-method membership assertions for all `23` Phase 8 routes + `API-11` (`/quality`) + `API-12` (`/classify`), retained `0` OCR-route exclusion and all F04 / Phase 7 / `422 ocr_not_available` checks. Source SHA-256 `9721A2D1337B46A083833D1CE8AA7FDF355D3EF43EE98714BD1B594008FB5C16` matched and full backend suite independently reproduced (`348 passed, 1 warning`, `73.80s`, exit `0`). See §10. |
| `P9-S5-R02` | **Medium** | `backend/app/classification/` skew sensitivity | **`OPEN — ACCEPTED PROVISIONAL CLASSIFICATION LIMITATION`** | Synthetic `±3°/±5°` rotation caused `Invoices`, `Forms`, and `Certificates` to misclassify as `Letters` with `is_uncertain=False` (`conf=0.62–0.83`). Accepted as a documented provisional limitation (`2026-12-28`); not technically resolved. |
| `P9-S5-R04` | **Low** | Quality scoring boundary behavior | **`OPEN — ACCEPTED CALIBRATION NOTE`** | Blank `255` page (`overexposure_score=0.0`, `Indeterminate`, no cap), `81.28%` saturation w/ unclipped dark text (`Excellent 87.26`), `0.45` glare-score floor (`r=60–240`), minor `0.0024` uptick (`factor 1.15→1.30`), low-contrast margin patch (`r=28`) undetected. Accepted for future human-rated calibration; not technically resolved. |
| `P9-S5-R05` | **Low** | Frontend `tsc -b` / `npm run build` | **`OPEN — ACCEPTED PRE-EXISTING FRONTEND TYPE-CHECK FINDING`** | `12` pre-existing TS errors in untouched Phase 8 test files block `npm run build` (`exit 2`); `0` errors in Stage 4 files; `npx vite build` succeeds (`212ms`). Accepted as pre-existing residual; not technically resolved. |
| `P9-S5-R06` | **Low** | Accessibility / minor ARIA | **`OPEN — ACCEPTED ACCESSIBILITY FINDING`** | `<summary>` omits explicit `aria-expanded` (native HTML5 `<details>` semantics work); `Target image` `<fieldset>` exposes `role="group"` instead of `role="radiogroup"`. Accepted as non-blocking residual; not technically resolved. |
| `P9-S5-R07` | **Informational** | Environment / warnings | **`INFORMATIONAL — DOCUMENTED`** | Pre-existing `StarletteDeprecationWarning` (`httpx`), `backend/requirements-dev.txt` UTF-8 BOM, no WSL Linux distro, React StrictMode initial aborted `/health`+`/ready` fetches, `tracemalloc` Python-heap-only scope. |
| `P9-S4-R01` | **Low** | `frontend/src/services/api.ts` | **`OPEN — ACCEPTED RESIDUAL`** | Stage 4 accepted residual preserved unchanged (nested runtime validators check presence and broad container types rather than every nested field/value type). Not technically resolved. |

---

## 9. Protected-File Integrity & Non-Activity Confirmation

- **Pre-Stage-5 baseline captured:** `354` workspace files (excluding `.git`, `.venv`, `node_modules`, caches, `dist`, `datasets/`, `archives/`) + `4` prior Phase 9 review archives (`scratch/pre_stage5_baseline.json`).
- **Outside baseline hash scope (not individually hashed):** `datasets/acquisition/midv500/` (excluded per `M2 = UNVERIFIED`), `node_modules/`, `.venv/`, `.git/`.
- **Post-Stage-5 verification:** Executed after creating Stage 5 reports and updating `PHASE9_IMPLEMENTATION_PLAN.md` (exact counts and `0`-diff confirmation recorded in the consolidated completion report).
- **Prohibited activities NOT performed:** Phase 7 implementation and tests: untouched. Phase 8 production implementation: untouched. Phase 9 Stages 1–4 implementation and tests: untouched. Closed-stage reports (`STAGE0–STAGE4`), `P9-S4-R01`, classification heuristics, quality weights/thresholds/caps, confidence gates, detector weights, dependencies/manifests, datasets, existing archives, and legacy Streamlit app: untouched. One Phase 8 integration test was modified under the separately authorized, test-only `P9-S5-R01` correction: `backend/tests/integration/test_phase8_batch_multipage.py` (see §10); no other Phase 8 files were modified. Zero OCR/ML/DL/GPU additions; zero Git operations; Phase 10 NOT started.

---

## 10. Targeted Correction Cycle — `P9-S5-R01` (`2026-12-28`)

- **Authorization:** Separate user authorization for `P9-S5-R01` test-only correction (Phase 8 production code, Phase 7, Phase 9 Stages 1–4, other findings, and prior review archives untouched).
- **Original defect:** `backend/tests/integration/test_phase8_batch_multipage.py::test_f04_camera_blob_e2e_and_phase7_exclusions` asserted `len(paths) == 23` and forbade `"classify"` in OpenAPI paths, causing `pytest -v` to fail (`347 passed, 1 failed, 1 warning`, exit `1`) after authorized `API-11` (`/quality`) and `API-12` (`/classify`) were added.
- **Exact test modification (`backend/tests/integration/test_phase8_batch_multipage.py`, lines `1142–1183`):** Replaced the brittle global path-count and no-`"classify"` assertions with explicit path-and-HTTP-method contract assertions (`actual_methods == expected_methods`) covering all `23` original Phase 8 routes plus `POST /api/v1/sessions/{session_id}/images/{image_id}/quality` (`API-11`) and `POST /api/v1/sessions/{session_id}/images/{image_id}/classify` (`API-12`), while retaining `assert not any("ocr" in p.lower() for p in paths)`. All F04 camera-blob, Phase 7 provisional, thumbnail, `422 ocr_not_available`, non-empty session dir, and no-temp-file assertions remain unchanged.
- **Reason for replacing the obsolete assertion:** A global path count (`23`) breaks whenever an authorized endpoint is added, whereas explicit route/method membership detects dropped routes, unintended HTTP methods, and OCR route creep without rejecting authorized Phase 9 APIs.
- **Post-correction verification (`backend/`, Python `3.13.15`, pytest `9.2.0`, Ruff `0.17.8`):**

| Check | Exact Command | Result | Duration | Exit |
|---|---|---|---:|---:|
| Bytecode compile | `.\.venv\Scripts\python.exe -m py_compile tests\integration\test_phase8_batch_multipage.py` | Clean | — | `0` |
| Ruff lint | `.\.venv\Scripts\ruff.exe check app tests` | `All checks passed!` | — | `0` |
| Ruff format | `.\.venv\Scripts\ruff.exe format --check app tests` | `81 files already formatted` | — | `0` |
| Check 1 — F04 test | `.\.venv\Scripts\python.exe -m pytest tests/integration/test_phase8_batch_multipage.py::test_f04_camera_blob_e2e_and_phase7_exclusions -v` | `1 passed, 1 warning` | `0.87s` | `0` |
| Check 2 — Full module | `.\.venv\Scripts\python.exe -m pytest tests/integration/test_phase8_batch_multipage.py -v` | `13 passed, 1 warning` | `5.14s` | `0` |
| Check 3 — Phase 8 stress | `.\.venv\Scripts\python.exe -m pytest tests/performance/test_phase8_batch_stress.py -v` | `3 passed, 1 warning` | `36.69s` | `0` |
| Check 4 — Phase 9 APIs | `.\.venv\Scripts\python.exe -m pytest tests/test_quality_api.py tests/test_classification_api.py -v` | `4 passed, 1 warning` | `1.10s` | `0` |
| Check 5 — Full backend | `.\.venv\Scripts\python.exe -m pytest -v` | **`348 passed, 1 warning`** | `73.50s` | `0` |

*(Warning across all pytest runs: pre-existing `StarletteDeprecationWarning` on `httpx` in `fastapi/testclient.py:1`.)*

- **`P9-S5-R01` Status:** **`INDEPENDENTLY VERIFIED — CORRECTION COMPLETE`** (SHA-256 `9721A2D1337B46A083833D1CE8AA7FDF355D3EF43EE98714BD1B594008FB5C16` matched; independent re-verification reproduced F04 `1 passed` in `0.78s`, module `13 passed` in `5.13s`, stress `3 passed` in `36.51s`, Phase 9 API `4 passed` in `1.17s`, full backend **`348 passed, 1 warning`** in `73.80s` / exit `0`, Ruff lint clean, Ruff format `81 files already formatted`; `176/176` protected files unchanged). Existing review archives (including pre-correction `Phase9_Stage5_Independent_Review.zip`) were **not** modified or rebuilt.
- **Stage 5 & Phase 9 Formal Closure (`2026-12-28`):** User explicitly authorized formal closure with verdict **`CLOSED — APPROVED WITH DOCUMENTED RESIDUAL FINDINGS AND DEFERRED DATA/CALIBRATION GATE`**. Residual findings `P9-S5-R02`, `P9-S5-R03` (High deferred data/calibration gate), `P9-S5-R04`–`R06`, and `P9-S4-R01` remain **`OPEN`** (not technically resolved); `P9-S5-R07` is **`INFORMATIONAL — DOCUMENTED`**. Calibration and real-world benchmark criteria remain unachieved (`is_provisional=True`, `is_calibrated=False`, `calibration_status="provisional_uncalibrated"`, `BLK-P6-01=OPEN`, `M2=UNVERIFIED`, `MIDV-500` excluded, SRS v1.3 authoritative). Phase 10 OCR remains **`NOT AUTHORIZED`**.
