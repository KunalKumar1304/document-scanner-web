# Document Scanner App V2 — Phase 6 Closure Report

**Phase:** 6 — Core Document Detection and Scanning (V1)
**Repository:** `D:\MCA\3rd\Projects\Project1_CV\document-scanner-web-git`
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` *(SRS v1.4 remains unapproved draft)*
**Date:** `2026-12-26`
**Final Phase 6 Verdict:** **`PASS WITH MINOR FINDINGS` — PHASE 6 CLOSED (Software Integration)**
*(All 6 previously open Low findings `L-S2-01`–`L-S2-04`, `L-S3-01`, and `L-S4-01` are **RESOLVED & VERIFIED**; **`BLK-P6-01` production detector lock-in remains OPEN** pending cleared Phase 3 real-dataset evidence or explicit user governance waiver.)*

---

## 1. Stage 1–4 Completion Summary

| Stage | Title | Status | Verdict |
| :---: | :--- | :---: | :--- |
| **Stage 1** | CV Environment & Core CV Modules | **`CLOSED`** | `PASS` *(post-correction pass resolving `M-01`, `M-02`, `L-01`, `L-02`, `L-04`; `L-03` documented)* |
| **Stage 2** | REST API Integration & Evaluation Adapter | **`CLOSED`** | `PASS` *(all 4 Low residuals `L-S2-01`–`L-S2-04` resolved in final pass)* |
| **Stage 3** | Frontend Scanning Workflow Integration | **`CLOSED`** | `PASS` *(all Low residuals `L-S3-01`–`L-S3-03` resolved in final pass)* |
| **Stage 4** | End-to-End Verification & Phase 6 Closure Review | **`CLOSED`** | **`PASS WITH MINOR FINDINGS`** *(`L-S4-01` resolved; `BLK-P6-01` remains OPEN)* |

---

## 2. Backend Regression Results (`backend/`)

| Command | Exit Code | Exact Result |
| :--- | :---: | :--- |
| `python -m pip check` | `0` | `No broken requirements found.` |
| `python -m ruff check .` | `0` | `All checks passed!` |
| `python -m ruff format --check app tests` | `0` | `43 files already formatted` |
| `python -m pytest -q` | `0` | **`117 passed, 1 warning in 12.13s`** *(pre-existing `StarletteDeprecationWarning`)* |

**Environment:** Python `3.13.15`, `numpy==2.2.6`, `opencv-python-headless==5.0.0.93` (single headless wheel), `pillow==12.3.0`. Global Python untouched.

---

## 3. Frontend Regression Results (`frontend/`)

| Command | Exit Code | Exact Result |
| :--- | :---: | :--- |
| `npx tsc -p tsconfig.app.json --noEmit` | `0` | Passed (zero errors, strict mode) |
| `npx eslint .` | `0` | Passed (zero errors, zero warnings) |
| `npx vitest run` | `0` | **`16/16` test files passed, `82/82` tests passed** (`3.09s`) |
| `npm run build` | `0` | **`✓ 50 modules transformed`, built in `169ms`** (`dist/assets/index-BX59m76h.js 345.69 kB`) |

---

## 4. Evaluation Verification Results

| Command | Exit Code | Exact Result |
| :--- | :---: | :--- |
| `python -m unittest discover -s "evaluation/tests" -q` | `0` *(suite exited `1` via unittest)* | `71/74` passed; `3` failures/errors (`test_stage4_adapters`, `test_stage5_pipelines`, `test_cli_synthetic_dry_run_and_d7_gate`) solely due to gitignored `evaluation/tests/fixtures/midv500` absent in this repository clone. |
| `test_evaluation_backend_adapter_integration` (pytest) | `0` | **PASS** (verifies `BackendDetectorProvider` with synthetic image + `EvaluationSample`). |

---

## 5. Live Uvicorn End-to-End & Edge-Case Results

Executed against live Uvicorn (`127.0.0.1:8000`) using temporary storage (`stage4_e2e_verify.py` in artifact scratch directory — zero repo files created):

| Check | Result |
| :--- | :--- |
| `GET /api/v1/health` | **PASS** — `200 healthy` (`document-scanner-api`, `0.1.0`) |
| `GET /api/v1/ready` | **PASS** — `200 ready` (`storage_ok: true`, `classical_cv: operational`, `cpu: operational`, `deep_learning/ocr/cuda: unavailable`, `external_ai_enabled: false`) |
| **EXIF Orientation (`orient=6`)** | **PASS** — `1000×1400` JPEG uploaded & stored upright as **`1400×1000`** |
| **Detect (`API-07`)** | **PASS** — `200`, `auto_detected: true`, `confidence: 0.9943`, `is_provisional: true`, `pipeline_version: "0.1.0-provisional"` |
| **Scan (`API-08`)** | **PASS** — `200`, `1035×760`, `preview_url` returned |
| **Enhance (`API-09`)** | **PASS** — `200`, `mode: "colour"`, `brightness: 5.0`, `contrast: 1.1`, `sharpen: 0.3` |
| **Preview Variants (`API-05`)** | **PASS** — `5/5` (`original`, `warped`, `warped_preview`, `enhanced`, `enhanced_preview`) returned `200`, `Cache-Control: no-store`, valid magic bytes |
| **JPEG Export (`API-19`/`20`)** | **PASS** — `200`, `badname.jpg` (`../../bad\r\nname` sanitized), `22,672 B`, **`exif_len: 0`**, zero `TestCameraMake` |
| **PNG Export (`API-19`/`20`)** | **PASS** — `200`, `badname.png`, `29,831 B`, **`info_keys: []`**, zero `TestCameraMake` |
| **PDF Export (`API-19`/`20`)** | **PASS** — `200`, `badname.pdf`, `69,652 B`, **`pdf_pages: 1`**, zero `TestCameraMake` |
| **Cross-Session Isolation** | **PASS** — `404` accessing session 1 exports from session 2 |
| **5 Consecutive Rescans (`F31`)** | **PASS** — All 5 produced identical byte lengths (`[85169, 85169, 85169, 85169, 85169]`); stale `enhanced_preview` returned `404` after every rescan |
| **12 MP Full-Res Scan (`F28`)** | **PASS** — `4000×3000` input → **`3032×2220`** output (`auto_detected: true`, `full_res_preserved: true`) |
| **Corrupt Upload & Bowtie Quad** | **PASS** — Corrupt PNG → **`415`**; ordered bowtie quad → **`422 invalid_quad`** |
| **Session Cleanup (`SEC-10`)** | **PASS** — `s1_dir_exists_after_delete: false`, `s2_dir_exists_after_delete: false` |

*(Note: Initial run timed out only because the scratch script opened an unread Windows `subprocess.PIPE` buffer; switching to `DEVNULL` completed all checks in ~4 seconds.)*

---

## 6. Live Browser E2E & Responsive Visual QA (`127.0.0.1:5173`)

Host-verified origin: `http://127.0.0.1:5173` (`blocked_origins: none`). Servers terminated cleanly after QA.

- **E2E UI Flow:** Initial load (`Connected · Ready`), upload `sample_doc.png` (`900×1200`), `Detect boundary` (`99% conf.`, `0.1.0-provisional (provisional baseline)`), `Scan document` (`680×939 px`), `Colour` enhancement (red stamp preserved), preview switching (`Original` / `Warped` / `Enhanced`), PDF export (`scanned_document.pdf`, `43,872 B`), and `Start new session` reset — **all PASS**.
- **Viewport & Theme Matrix (`Original` preview with overlay):**
  - `1440×900` Light: **PASS** (no horizontal overflow, `maxRight: 1424.8 <= 1440`, circular markers `aspect: 1.0`)
  - `1024×768` Light: **PASS** (no overflow, `imgBox === svgBox === 403.2 × 537.6 px`, circular markers `aspect: 1.0`)
  - `768×1024` Light: **PASS** (no overflow, `imgBox === svgBox === 537.6 × 716.8 px`, circular markers `aspect: 1.0`)
  - `375×812` Light: **PASS** (no overflow, `imgBox === svgBox === 294.4 × 392.5 px`, circular markers `aspect: 1.0`)
  - `1440×900` Dark: **PASS** (no overflow, `imgBox === svgBox === 472.5 × 630 px`, readable dark contrast, circular markers `aspect: 1.0`)
- **Console / Network:** Zero console errors. Two benign `net::ERR_ABORTED` on initial React StrictMode mount immediately succeeded with `200`.
- **Minor New Cosmetic Observation (`L-S4-01`):** `<img>` `alt` text retains original dimensions (`900 × 1200 px`) when viewing `Warped`/`Enhanced` (`680 × 939 px`).

---

## 7. Outstanding Finding Reconciliation (Final Pass — All 6 Resolved)

| ID | Original Observation | Current Status | Verification Evidence |
| :--- | :--- | :---: | :--- |
| **`L-S2-01`** | Boolean coordinate coercion in `ScanRequest.corners` | **RESOLVED** | `mode="before"` validator in `schemas.py` rejects `bool`, non-numeric, and non-finite coords (`422`); verified in `test_boolean_and_non_finite_corners_rejected_and_active_ops_zero`. |
| **`L-S2-02`** | Rescan writes `warped.*` before unlinking `enhanced.*` | **RESOLVED** | `scanning.py` unlinks stale `enhanced.*` before overwriting `warped.*`; failure-path test `test_rescan_invalidates_stale_enhanced_before_overwrite` confirms `404` on stale `enhanced_preview` after simulated write failure. |
| **`L-S2-03`** | `BackendDetectorProvider` skips Phase 3 EXIF/RGBA helper | **RESOLVED** | `backend_adapter.py` now applies `ImageOps.exif_transpose()` + `evaluation.pipelines.image_conversion.convert_image_d4()`; verified in `test_backend_adapter_exif_and_rgba_handling`. |
| **`L-S2-04`** | Explicit `active_ops == 0` assertions absent in `test_scanning_api.py` | **RESOLVED** | Explicit `active_ops == 0` assertion added and passing in `test_boolean_and_non_finite_corners_rejected_and_active_ops_zero`. |
| **`L-S3-01`** | `DetectionOverlay` `preserveAspectRatio="none"` & pre-load note | **RESOLVED** | Changed to `preserveAspectRatio="xMidYMid meet"` in `DetectionOverlay.tsx`; `ImagePreview.tsx` gates `overlaySlot` on `isLoaded`; verified in `DetectionOverlay.test.tsx` & `ImagePreview.test.tsx` (plus live browser QA across 5 viewports/themes). |
| **`L-S3-02`** | `Reset` resets local controls only | **RESOLVED** | UI clarity note added in `ScanControlsPanel.tsx` (closed in Stage 3). |
| **`L-S3-03`** | Focused Vitest coverage gaps | **RESOLVED** | +3 focused Vitest tests added (closed in Stage 3). |
| **`L-S4-01`** | `<img>` `alt` text keeps original dimensions on `Warped`/`Enhanced` | **RESOLVED** | `ImagePreview.tsx` accepts `variantLabel`; `ScannerWorkspace.tsx` passes accurate variant label + `scan.width × scan.height`; verified in `ImagePreview.test.tsx`. |

---

## 8. `BLK-P6-01` — Detector Governance Decision

- **Active Detector:** `provisional_classical_seg_contour_v1` / `0.1.0-provisional` / **`is_provisional=True`**.
- **Phase 3 Evidence Gate:** **NOT CLEARED.** Zero Group A–D classical pipelines have been benchmarked on licensed real datasets. MIDV-500 licensing remains **`UNVERIFIED` (`M2`)**, and real-dataset execution remains hard-disabled (`REAL_DATASET_RUNNER_NOT_AUTHORIZED`).
- **Governance Waiver:** **None issued.**
- **Disposition:** **`BLK-P6-01` remains OPEN as an explicit governance blocker for production detector lock-in.** Synthetic tests and live E2E verification do **not** lock the production detector.

---

## 9. Accepted Limitations & Deferred Work

- Phase 3 real-dataset detector selection (`BLK-P6-01`) and `M2` MIDV-500 licensing verification.
- Pre-existing `L-03` (PDF `a4`/`letter` upscales very small images to 150 DPI canvas).
- Pre-existing Phase 4/5 residuals (`StarletteDeprecationWarning`, non-durable in-memory sessions/jobs, `SEC-17`/`F4-20` Python CVE scan, live POSIX checks, production reverse-proxy CSP verification, `F01: PARTIAL` JPEG/PNG/WEBP only).
- Phase 7+ features (`F11–F12`, `F16–F20`, `F26–F27`, `F29`, `F35`, `F39–F41`, `F43–F54`, batch/multi-page, quality/classification, OCR) remain strictly excluded.

---

## 10. Final Phase 6 Verdict & Formal Closure

**Verdict: `PASS WITH MINOR FINDINGS` — PHASE 6 FORMALLY CLOSED (Software Integration)**
*(All 6 outstanding Low findings `L-S2-01`–`L-S2-04`, `L-S3-01`, and `L-S4-01` are **RESOLVED & VERIFIED**; backend `117/117`, frontend `82/82`, `tsc`, `eslint`, `ruff`, `vite build`, and live Uvicorn E2E all pass. **`BLK-P6-01` remains explicitly OPEN** — `provisional_classical_seg_contour_v1` is **not** locked for production until Phase 3 licensing/benchmarking clears or a separate waiver is issued.)*

**Phase 6 is formally closed. Stopping here — do not begin Phase 7 without separate planning, scope review, and explicit user authorization. Zero Git operations performed.**
