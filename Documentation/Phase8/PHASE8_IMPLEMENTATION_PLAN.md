# Phase 8 — Batch Processing and Multi-Page Management (V3) — Implementation Plan

**Document:** `Documentation/Phase8/PHASE8_IMPLEMENTATION_PLAN.md`  
**Phase:** 8 — Batch Processing and Multi-Page Management (V3)  
**Version:** `2.3 (Phase 8 Formally Closed — 2026-12-28)`  
**Date:** `2026-12-27` *(Phase 8 formally closed `2026-12-28`)*  
**Branch (reference only; no Git operations performed):** `main`  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` *(sole authoritative requirements baseline)*  
**Prior Closure References:** Phase 6 (`Documentation/Phase6/PHASE6_CLOSURE_REPORT.md` — `BLK-P6-01: OPEN`); Phase 7 Stages 1–4 (`STAGE1_IMPLEMENTATION_REPORT.md`, `STAGE2_IMPLEMENTATION_REPORT.md` Option A `PASS WITH MINOR FINDINGS`, `STAGE3_IMPLEMENTATION_REPORT.md` `PASS`, `STAGE4_IMPLEMENTATION_REPORT.md` `PASS WITH MINOR FINDINGS` — synthetic-only)

> **FINAL STATUS: `CLOSED — APPROVED FOR FORMAL PHASE 8 CLOSURE WITH MINOR FINDINGS (2026-12-28)`**  
> All six Phase 8 stages are formally closed under the v2.3 plan baseline. Overall Phase 8 closure is recorded in `Documentation/Phase8/PHASE8_CLOSURE_REPORT.md` following explicit project-owner authorization (`2026-12-28`). All approved architectural decisions (D1–D10), historical Stage 3–6 closure entries, Low-severity residuals, measurement/hardware limitations, and mandatory invariants (`BLK-P6-01 = OPEN`, `M2 = UNVERIFIED`, `is_provisional = True`, SRS v1.3 authoritative, SRS v1.4 unapproved) remain intact. Phase 9 planning is the next intended milestone; **Phase 9 implementation (and Phase 10 OCR) remains NOT AUTHORIZED**. There is no separate Phase 8 approval checklist file — Section 14 of this document is the sole authoritative Phase 8 approval checklist.

---

## 1. Phase Objective, Approved Decisions, and Boundaries

### 1.1 Objective
Deliver the V3 **Batch Processing and Multi-Page Management** capabilities of Document Scanner App V2 on top of the closed Phase 7 single-document pipeline, reusing existing dependencies and enforcing deterministic concurrency, ownership, memory, error-isolation, and export guarantees:

- **A. Batch Input (`F02`, `F04`, `F06`, `F101`):** Dedicated multi-file upload endpoint (`POST .../images/batch`), browser WebRTC camera capture feeding the existing single-upload pipeline, independent per-file validation, and isolated rejection of invalid inputs.
- **B. Batch Processing (`F56–F61`, `F63`, `F99`, `F104`):** Asynchronous bounded-worker batch orchestration reusing `JobManager`, sequential item execution per worker slot, independent per-document detection/warp/state, shared enhancement preset validation, adaptive polling progress, granular status enum, cooperative cancellation, retry of eligible failed/cancelled items, server-side `HTTP 409` ownership protection, and `F61` single-item edit handoff.
- **C. Multi-Page Management (`F64–F70`):** Ordered `PageRecord` stack persisted atomically via `state.json`, drag-and-drop and accessible Up/Down reordering, safe removal, independent lossless orthogonal page rotation (`0°/90°/180°/270°`), lazy `variant=thumbnail` strip and expandable grid overview, append/insert addition, and in-place replacement.
- **D. Document Assembly & Export (`F62`, `F71`, `F75–F79`, `F81`):** Zero-dependency streaming incremental PDF 1.4 writer (`DCTDecode` / `FlateDecode`, mixed portrait/landscape & page sizes, explicit PNG alpha/depth normalization), disk-backed streaming ZIP packager with collision-free sequential naming, `150/200/300` DPI, `id_card`, `fit_mode`, no-raster-upsampling policy (distinguished from PDF placement scaling), backward-compatible `API-19`, immutable finalized export snapshots, and independent PDF verification.
- **E. Supporting UX (`F86`, `F89–F91`):** Phase 8-scoped processing dashboard, `Next/Prev Page` keyboard navigation completing the Phase 7 Stage 3 stub, and standardized plain-language error recovery.

### 1.2 Summary of Approved Architectural Decisions (D1–D10)

| ID | Decision Area | Approved Resolution | Integrated In |
| :---: | :--- | :--- | :--- |
| **D1** | Multi-file upload API | Add dedicated `POST /api/v1/sessions/{sid}/images/batch`; preserve single-file `POST /api/v1/sessions/{sid}/images` (`201`) unchanged. | §2.3, §4.2, §7.1, Stage 1 |
| **D2** | Rate limits & concurrency | Preserve `rate_limit_requests=120`, window `60.0 s`, and `max_concurrent_requests=32` unchanged. Mitigate pressure via batch upload, lazy thumbnails, adaptive polling, and `Retry-After` backoff. | §4.2, §5.6, §6.2, §9 |
| **D3** | Independent page rotation | Decouple `PageRecord.rotation_deg` (`0\|90\|180\|270` lossless CW-positive post-rotation) from `scan_config.rotation_deg` (warp/fine-angle geometry). Zero re-warp on page rotation. | §4.4, §5.2, §7.3, Stage 1/5 |
| **D4** | Backward-compatible `API-19` & export ownership | Support existing singular `image_id` **or** `page_ids`/`batch_id` (mutually exclusive). Exports are immutable finalized snapshots unaffected by later image deletion. Synchronous streaming export with `export_timeout_seconds=120.0` (async `JobManager` export `> 20` pages requires separate approval). | §4.5, §5.2, §5.7, §7.5, Stage 3 |
| **D5** | Single-page export compatibility | Preserve existing V1 single-page `150 DPI` behavior and `test_export.py` expectations. Apply `150/200/300` DPI, `id_card`, `fit_mode`, and no-raster-upsampling policy (§4.6) only to the Phase 8 multi-page/explicit-DPI path. | §4.5, §4.6, §7.5, Stage 3 |
| **D6** | Image formats | Retain `("JPEG", "PNG", "WEBP")` exclusively across upload, thumbnail, batch, and export paths. No BMP or TIFF support. | §3.3, §4.2, Stage 1–3 |
| **D7** | Phase 7 enhancement pipeline | Do **not** modify `backend/app/enhancement/pipeline.py`. Do **not** implement the binary despeckling optimization. Track `I-S4-01` as a documented risk measurable during Stage 6 verification only. | §2.1, §10 |
| **D8** | PDF implementation | Zero-dependency stdlib incremental PDF 1.4 writer (`backend/app/export/pdf_writer.py`). Explicit PNG color/alpha/bit-depth normalization, `<= 1.5 GB` RSS target for 20 pages, and independent PDF parser/reader verification. | §4.6, §9.2, Stage 3/6 |
| **D9** | Optional requirements | `F130–F132` remain explicitly excluded and must not be introduced directly or indirectly. Preserve `F01–F129`. | §1.3, §3.3, §12 |
| **D10** | Environment verification | `ENV-P7-01` resolution and interpreter verification is a **mandatory Stage 1 entry gate**. No silent global `site-packages` fallback. | §1.4, Stage 1 |

### 1.3 Mandatory Restrictions & Phase 7/Baseline Protection
1. **Governing baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` remains sole authority. `Document_Scanner_App_V2_SRS_v1.4.docx` is unapproved and ignored.
2. **Requirement inventory:** All 129 core requirements (`F01–F129`) are preserved without renumbering or semantic drift; optional `F130–F132` are excluded.
3. **Phase 7 protection & `BLK-P6-01`:** `BLK-P6-01` remains **`OPEN`**; MIDV-500 licensing `M2` remains **`UNVERIFIED`**; `REAL_DATASET_RUNNER_NOT_AUTHORIZED` remains intact. Active detector remains `provisional_classical_seg_contour_v1` / `0.1.0-provisional` / **`is_provisional=True`**. Phase 8 must NOT modify `backend/app/detection/*`, `backend/app/enhancement/pipeline.py`, detector weights, production detector status, or claim production readiness.
4. **Phase 9 & Phase 10 factual status:**
   - **Phase 9** (`F111–F116` Quality, `F117–F122` Classification, `API-11`/`API-12`) is **not implemented** and excluded from Phase 8.
   - **Phase 10** (`F123–F129` OCR, `API-13`/`API-14`, `searchable_pdf`, Tesseract subprocess execution) is **not yet implemented** in the repository (`backend/app/api/router.py` mounts only `health`, `sessions`, `scanning`, `jobs`; `backend/app/core/subprocess_runner.py:L222` states OCR is intentionally omitted). Existing Phase 4 hooks (`backend/app/services/readiness.py:L174–188` `_default_ocr_probe()` and `backend/app/core/security.py:L611–624` `ensure_external_ai_allowed()`) must be preserved intact. Requests for `searchable_pdf` return `HTTP 422` (`code="ocr_not_available"`).
5. **Dependencies & archives:** Zero new packages added to `backend/requirements.txt` or `frontend/package.json`. Legacy archives, datasets, `results/` benchmarks, `evaluation/`, and closed Phase 4–7 reports remain untouched.

### 1.4 Verified Environment Baseline & `ENV-P7-01` Gate (Read-Only Inspection)
- **Declared backend dependencies (`backend/requirements.txt`, 8 packages):** `fastapi==0.168.1`, `uvicorn==0.58.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.4`, `python-multipart==0.0.32`, `pillow==12.3.0`, `numpy==2.2.6`, `opencv-python-headless==5.0.0.93`.
- **Direct read-only inspection of `backend/.venv/Lib/site-packages` (confirmed `ENV-P7-01`):**
  - Present: `fastapi` (`0.168.1`), `uvicorn` (`0.58.0`), `pydantic` (`2.14.4`), `pydantic_core` (`2.50.5`), `pydantic_settings` (`2.16.4`), `multipart`, `PIL` (`pillow 12.3.0`).
  - **MISSING:** `numpy` and `opencv-python-headless` (`cv2`).
- **Frontend (`frontend/package.json`):** `react ^19.3.1`, `react-dom ^19.3.1`, `react-router ^7.18.8`, TypeScript `~6.0.3` (strict, `erasableSyntaxOnly: true`), Vite `^8.4.3`, Tailwind CSS `^4.3.5`, Vitest `^5.1.2`.
- **Recorded Phase 7 closure counts (reference only; not re-executed during planning):** Backend `164 passed, 1 warning` (`12` test files; `STAGE4_IMPLEMENTATION_REPORT.md`); Phase 7 Stage 4 suites `7 passed`; Evaluation `102 passed`; Frontend `17/17` files, `91/91` tests (`STAGE3_IMPLEMENTATION_REPORT.md`).
- **Mandatory `ENV-P7-01` Stage 1 entry gate (D10):** Stage 1 implementation is **BLOCKED** until the following checks pass using the single intended interpreter (`backend\.venv\Scripts\python.exe`, with NO global `PYTHONPATH` fallback):
  1. Identify exact executable path (`sys.executable`) and verify Python version (`3.13.x` matching Phase 7 baseline).
  2. Verify `import numpy`, `import cv2`, and `import PIL` succeed from `backend\.venv`.
  3. Verify minimal OpenCV operation (`cv2.GaussianBlur` on `4×4 uint8` array, matching `readiness.py:L88–92`, plus `cv2.rotate` and `cv2.imencode(".jpg", ...)`).
  4. Compare `pip freeze` / package metadata strictly against all 8 pinned versions in `backend/requirements.txt` and run `pip check`.
  5. Confirm FastAPI app starts cleanly with `GET /api/v1/ready` returning `classical_cv.state == "operational"`.
  6. Document the exact reproducible setup command (`backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt`, executed only under explicit user authorization) in the Stage 1 report.

---

## 2. Current Architecture Assessment & Codebase Reconciliation

Inspection of `backend/app/` and `frontend/src/` confirms **zero** existing `batch` or `pages` routes, schemas, services, or components. Existing Phase 4–7 infrastructure provides nearly all core primitives.

### 2.1 Backend Reuse Assessment

| Module | Verified Existing Capabilities & Symbols | Phase 8 Action |
| :--- | :--- | :--- |
| `backend/app/core/config.py` | Frozen Pydantic `Settings` (`SCANNER_*` prefix). Verified defaults: `max_upload_bytes=25 MiB`, `upload_chunk_bytes=64 KiB`, `upload_read_timeout_seconds=30.0`, `multipart_overhead_bytes=256 KiB`, `max_image_width/height=12000`, `max_image_pixels=40_000_000`, `allowed_image_formats=("JPEG","PNG","WEBP")`, `detection_working_max_dim=1024`, `preview_max_dim=1600`, `preview_jpeg_quality=85`, `default_jpeg_quality=90`, `max_concurrent_requests=32`, `rate_limit_requests=120`, `rate_limit_window_seconds=60.0`, `rate_limit_max_buckets=10_000`, `request_timeout_seconds=30.0`, `worker_concurrency=2`, `worker_queue_max_size=32`, `worker_job_timeout_seconds=120.0`, `worker_shutdown_grace_seconds=5.0`, `job_retention_seconds=1800`, `session_idle_ttl_seconds=1800`, `session_max_lifetime_seconds=14400`, `session_cleanup_grace_seconds=5.0`, `max_active_sessions=100`. | **Extend** with Phase 8 limits (§5.6). Preserve `rate_limit_requests`, `rate_limit_window_seconds`, `max_concurrent_requests`, `allowed_image_formats`, `worker_concurrency`, `worker_queue_max_size`, and `worker_job_timeout_seconds` unchanged. |
| `backend/app/core/storage.py` | `validate_safe_segment`, `resolve_confined_path`, `ensure_secure_directory` (POSIX `0700` / verified Windows DACL), `atomic_write_bytes` (`mkstemp(".tmp_*")` + `fsync` + `os.replace`), `atomic_write_json`, `remove_tree_safe`, `generate_safe_filename`. | **Reuse unchanged.** Directory ACL inheritance already protects batch uploads, thumbnails, `state.json`, and exports without per-file `icacls` calls. |
| `backend/app/core/security.py` | `SecurityMiddleware` (Host check `400`, Origin/Referer check `403`, cookie CSRF `403`, `SlidingWindowRateLimiter` `429` with shared overflow bucket `max_requests // 4 = 30`, `_active_requests` gate `503 server_busy`), `AuthPrincipal`, `get_current_principal`, `ensure_external_ai_allowed`. **Note:** `SecurityMiddleware` does NOT enforce a blanket `Content-Length` cap; handlers enforce streaming byte caps. | **Reuse unchanged.** Enforce request-level and cumulative streaming caps inside `POST .../images/batch` handler. |
| `backend/app/core/errors.py` & `logging.py` | `AppError` subclasses (`BadRequestError` `400`, `UnauthorizedError` `401`, `ForbiddenError` `403`, `NotFoundError` `404`, `ConflictError` `409`, `PayloadTooLargeError` `413`, `UnsupportedMediaTypeError` `415`, `UnprocessableEntityError` `422`, `RateLimitError` `429`, `ServiceUnavailableError` `503`, `GatewayTimeoutError` `504`), `ErrorResponse`, `StructuredJsonFormatter` (redacts `filename`, `payload`, `base64`, paths, tokens), `redact_filename`. | **Reuse unchanged.** Emit only opaque IDs (`session_id`, `batch_id`, `job_id`, `image_id`, `page_id`), counts, status codes, and timings in logs. |
| `backend/app/services/session_manager.py` | `SessionManager` (`_lock`, `active_ops`, `ops_drained`, `acquire_operation`, `release_operation`, `use_session`, `begin_session_close`, `wait_for_ops_drained`, `finalize_session_delete`, `reap_expired`, `cleanup_all`, `register_image`, `get_image_record_locked`, `update_image_scan_state`, `capture_scan_context`, `invalidate_and_update_image_state`, `commit_live_preview_artifact`, `register_export`, `get_export_record_locked`, `delete_image`). Storage subdirs: `uploads/`, `work/`, `exports/`. | **Targeted refactor (§5.1–§5.3):** move disk I/O out of global `_lock` onto per-session `state_lock`; add `PageRecord`, `BatchRecord`, `BatchItemRecord`, extended `StoredImageRecord` & `StoredExportRecord`; atomic `state.json` persistence; `409 image_processing` ownership guards; page-unlink on `delete_image`. |
| `backend/app/services/job_manager.py` | `JobManager` (`submit_job`, `get_job`, `cancel_job`, `cancel_session_jobs`, `wait_for_session_jobs`, `prune_expired_jobs`, `pending_count`), `JobContext` (`job_id`, `cancellation_token`, `set_progress`, `register_temp_artifact`, `allowed_workspace`), `CancellationToken`, `JobCancelledError`. Started/stopped in `main.py` lifespan. | **Reuse directly (§5.5).** Single worker pool; no second queue. `DELETE /sessions/{sid}` (`api/sessions.py:L168–219`) already cancels and drains all session jobs before deleting the workspace. |
| `backend/app/services/upload_validator.py` | `read_upload_bounded` (streaming chunk read + byte cap + per-chunk timeout), `detect_magic_format` (`JPEG`/`PNG`/`WEBP`), `_check_filename_sanity`, `validate_and_normalize_image` (never mutates global `Image.MAX_IMAGE_PIXELS`; full `img.load()`; `ImageOps.exif_transpose`; metadata-stripping re-encode). | **Reuse directly** for `API-04`, `API-04b` (`images/batch`), and camera-captured frames (`F04`). |
| `backend/app/detection/*` | `get_active_detector`, `ProvisionalClassicalV1Detector` (`is_provisional=True`, no Canny/Sobel), `DetectionResult` (`corners`, `confidence`, `auto_detected`, `is_clipped`, `needs_manual_review`, `candidates`, `stage_path`, `timings_ms`). | **Read-only reuse (NO changes).** Persist summary fields into `StoredImageRecord` and `BatchItemRecord`. |
| `backend/app/scanner/homography.py` & `service.py` | `scan_from_original`, `apply_rotation`, `_apply_orthogonal_rotation` (`cv2.rotate` lossless `0/90/180/270` CW-positive), `encode_preview_jpeg`, `encode_lossless_png`. | **Reuse.** Expose `_apply_orthogonal_rotation` as public `rotate_orthogonal(image, ortho_deg)` (keeping private alias) for `F67` thumbnail/export rotation. |
| `backend/app/enhancement/pipeline.py` | `EnhancementParams`, `enhance_document`. Contains known `I-S4-01` Python connected-component loop at `L284–286` (`~472 ms` of `~579 ms` synthetic end-to-end latency on `1100×760`). | **FROZEN — NO CHANGES (D7).** Document `I-S4-01` as risk `R-P8-02`; measure impact during Stage 6 only. |
| `backend/app/export/encoder.py` | `encode_jpeg` (EXIF-stripped `exif=b""`), `encode_png` (`compress_level=0..9`, lossless), `encode_single_page_pdf` (`_DEFAULT_PDF_DPI=150`, `L-03` small-image upscale), `sanitize_export_filename` (strips `.jpg/.jpeg/.png/.pdf`, **not** `.zip`). | **Preserve V1 single-page behavior (D5).** Add `.zip` stripping to `sanitize_export_filename` and add sibling `pdf_writer.py` & `zip_writer.py` (D8). |
| `backend/app/api/sessions.py` & `scanning.py` | `_LeaseReleasingFileResponse`, `_run_thread_holding_lease`, `API-02–10`, `API-19`, `API-20`. `_VARIANT_FILES` holds 5 variants (`warped`, `warped_preview`, `warped_preview_live`, `enhanced`, `enhanced_preview`). | **Reuse helpers.** Add `thumbnail` variant (`rot` query optional); add `POST .../images/batch` (D1); extract shared single-image pipeline helper from `scanning.py`; add `409 image_processing` checks; extend `POST .../export` (D4). |
| `backend/app/api/jobs.py` & `router.py` | Existing `GET/POST /sessions/{sid}/jobs/{jid}[/cancel]` (`API-25/26`) and operator routes; `api_v1_router`. | **Preserve `/jobs` unchanged.** Mount `batches_router` and `pages_router` on `api_v1_router`. |
| `backend/app/services/readiness.py` | `evaluate_readiness`, `_default_classical_cv_probe` (`cv2.GaussianBlur`), `_default_ocr_probe` (`shutil.which("tesseract")`, optional/unverified). | **Preserve unchanged.** Used for `ENV-P7-01` Stage 1 entry verification. |

### 2.2 Frontend Reuse Assessment

| Module | Verified Existing Structure | Phase 8 Action |
| :--- | :--- | :--- |
| `frontend/src/App.tsx` & `Header.tsx` | `ThemeProvider → NotificationProvider → SessionProvider → Routes` (`/` → `ScannerWorkspace`). `Header.tsx` uses `NavLink` (`Single Scan`) in desktop & mobile navs. | Mount `MultiPageProvider` inside `SessionProvider`; add `/batch` route (`BatchPage`) and `Batch & Multi-Page` `NavLink`. Zero disruption to `/`. |
| `frontend/src/contexts/SessionContext.tsx` | Epoch-guarded lazy `ensureSession()`, `markSessionExpired`, `resetSession`, `closeSession`. | Reuse directly. Note: expose `sessionEpoch` (read-only counter increment on expiry/reset) or key `MultiPageProvider` cleanly on `sessionId` transitions so stale batch/page/upload state clears immediately on reset/expiry. |
| `frontend/src/types/api.ts` & `services/api.ts` | `erasableSyntaxOnly: true` (`as const` unions, no `enum`), CSRF double-submit header, `X-Request-ID`, first-abort-cause `ApiClientError`, `DEFAULT_TIMEOUT_MS=15s`, `UPLOAD_TIMEOUT_MS=45s`, `SCAN_TIMEOUT_MS=45s`. | Extend additively with batch/page/multi-upload/export DTOs & functions, plus `BATCH_UPLOAD_TIMEOUT_MS` and `MULTI_EXPORT_TIMEOUT_MS=130_000` (client margin above backend `120 s`). Keep all existing signatures unchanged. |
| `frontend/src/utils/validation.ts` | `validateImageFile(file)` (JPEG/PNG/WEBP, `25 MiB`, extension/MIME check). | Reuse per file inside `batchValidation.ts` (`validateBatchSelection`). |
| `frontend/src/utils/errorMessages.ts` | `ERROR_CODE_MAP` translating backend error codes to `UserErrorMessage` (`F91`). | Add mappings for Phase 8 error codes (`batch_not_found`, `batch_capacity_exceeded`, `batch_already_terminal`, `batch_upload_limit_exceeded`, `empty_batch_upload`, `session_image_limit_exceeded`, `image_processing`, `page_limit_exceeded`, `invalid_page_order`, `page_not_found`, `no_completed_pages`, `ocr_not_available`, `export_too_large`, `camera_*`). |
| `frontend/src/components/upload/DropZone.tsx` | Single-file picker & drag/drop. | Preserve unchanged for `/`. Reuse visual patterns inside `BatchDropZone`. |
| `frontend/src/hooks/useDocumentScanner.ts` & `ScannerWorkspace.tsx` | Phase 7 editor, `F45–F54` manual corners, undo/redo, live preview, `F87` compare, `F89` shortcuts (`Next/Prev Page` deferred stub). | Preserve `/` default behavior unchanged. Add `F61` `?imageId=<uuid>&from=batch` hydration & "Back to Batch / Pages" bar + `F89` `Next/Prev Page` shortcuts (`[` / `]` or `Alt+ArrowLeft` / `Alt+ArrowRight`). |
| `frontend/src/components/workspace/ScanControlsPanel.tsx` & `ShortcutGuideModal.tsx` | Full enhancement/geometry/export controls and shortcut dialog. | Share enhancement bounds/constants in `BatchQueuePanel` preset selector (no duplication); update `ShortcutGuideModal` with `Next/Prev Page` entries. |

### 2.3 Identified Existing-Code Discrepancies & Incompatibilities Reconciled

| # | Discrepancy Found in Actual Repo | Affected Contract / Decision | Smallest Compatible Resolution |
| :---: | :--- | :--- | :--- |
| **G1** | `SessionManager._lock` (global) is held across `await asyncio.to_thread(...)` in `invalidate_and_update_image_state` (`L758`) and `commit_live_preview_artifact` (`L808`). | §5.1 Concurrency | Introduce per-session `SessionRecord.state_lock`; keep `_lock` strictly in-memory with zero `to_thread` calls. |
| **G2** | `StoredExportRecord.image_id: UUID` is singular (`L45`) and `delete_image` (`L890–899`) cascades all exports matching `image_id`. | D4 / §5.2 | Make `image_id: UUID \| None`, add `source_image_ids`, `source_page_ids`, `kind`, `page_count`. Cascade deletes `kind == "single"` only; preserve finalized multi-page/ZIP snapshots. |
| **G3** | `POST /images` (`API-04`) is single-file `201 {image_id, width, height, format, preview_url}`, vs. SRS v1.3 prose `file (1 or N)`. | D1 | Preserve `POST .../images` unchanged; add `POST .../images/batch` returning `200` with deterministic `results[]`. |
| **G4** | `POST /export` (`API-19`) requires singular `image_id`, vs. SRS v1.3 `page_ids`. | D4 | Strict mutually exclusive Pydantic union: V1 `image_id` path **or** V3 `page_ids`/`batch_id` path. |
| **G5** | `sanitize_export_filename` (`encoder.py:L72`) strips `.jpg/.jpeg/.png/.pdf` only, not `.zip`. | `F79`, `F81` | Add `.zip` to known-extension strip tuple (without changing existing V1 format outputs). |
| **G6** | `SRS §21.2` prose names `originals/`, `cache/`, `exports/`; live code uses `uploads/`, `work/`, `exports/`. | Storage layout | Retain live `uploads/`, `work/`, `exports/` to preserve Phase 4–7 tests and confinement paths. |
| **G7** | Existing job endpoints use `/jobs` (`API-25/26`); SRS v1.3 uses `/batches` (`API-15–17`). | §5.5 / §7 | Keep `/jobs` intact; expose `/batches` backed internally by `JobManager`. |
| **G8** | `encoder.py` hardcodes `_DEFAULT_PDF_DPI=150` and upscales small images on `a4`/`letter` (`L-03`). | D5 / `F77` | Keep V1 single-page path intact for `test_export.py`; enforce `150/200/300` DPI, `id_card`, `fit_mode`, and no-raster-upsampling policy (§4.6) in Phase 8 `pdf_writer.py` / `zip_writer.py`. |
| **G9** | `JobManager._execute_job` (`L518–534`) cancels `task` on timeout and sets `TIMED_OUT` immediately, while native `to_thread` CV calls cannot be forcibly killed. | §5.4, §5.5 | Batch worker shields/awaits the in-flight item thread inside `finally` (or transfers lease + `active_batch_id` release to a detached `app.state.detached_thread_tasks` holder) before releasing ownership or session lease. |
| **G10** | `ENV-P7-01`: `backend/.venv` lacks `numpy` and `opencv-python-headless`. | D10 | Mandatory Stage 1 entry gate; Stage 1 remains blocked until reconciled cleanly. |

---

## 3. Requirements Traceability (SRS v1.3)

### 3.1 Phase 8 Core Requirements Matrix (`F01–F129` Preserved)

| Req ID | SRS v1.3 Title | Priority | Backend Design | Frontend Design | Stage | Notes / Gate |
| :--- | :--- | :---: | :--- | :--- | :---: | :--- |
| **F02** | Multiple Image Upload | High | `API-04b` `POST .../images/batch` (D1) | `BatchDropZone` (`multiple`, per-file chips) | S1 / S4 | Formats `JPEG`/`PNG`/`WEBP` only (D6). |
| **F04** | Camera Capture | Medium | Reuses `API-04` `POST .../images` | `useCameraCapture` + `CameraCaptureModal` | S4 | 3-level QA (§11); secure-context gate. |
| **F56** | Batch Scanning | High | `API-15` `POST .../batches` (`JobManager`) | `BatchQueuePanel` submit & queue | S2 / S4 | Provisional detector (`is_provisional=True`). |
| **F57** | Individual Processing | High | Independent `StoredImageRecord` & `BatchItemRecord` | Per-item mixed-orientation/size view | S2 / S4 | Shared preset never alters EXIF/aspect. |
| **F58** | Batch Enhancement | Medium | Validate `EnhanceRequest` once at submit (`422`) | Shared preset/custom config selector | S2 / S4 | Overridable per item via `F61`. |
| **F59** | Processing Progress | High | `API-16` derived counts + `percent` | Adaptive polling (`1–2 s`) + progress bar | S2 / S4 | Stops on terminal state / unmount. |
| **F60** | Processing Status | High | Atomic status transitions + `API-17` cancel | Status badges, cancel, retry controls | S2 / S4 | `!auto_detected\|is_clipped\|needs_manual_review` → `needs_review`. |
| **F61** | Individual Rescan | Medium | `409 image_processing` lock; existing `API-07–10` | `/?imageId=<uuid>&from=batch` handoff | S2 / S5 | Never reruns whole batch. |
| **F62** | Batch Export | High | `API-19` `batch_id` → ordered completed PDF/ZIP | `MultiPageExportPanel` + skipped notice | S3 / S5 | `searchable_pdf` → `422 ocr_not_available`. |
| **F63** | Error Isolation | High | Per-item `try/except`, cleanup, continue | Readable per-item error + Retry/Remove | S2 / S4 | Corrupt/timeout item never halts batch. |
| **F64** | Multi-Page Scanning | High | `SessionRecord.pages` + `API-18` + `state.json` | `MultiPageContext` synced to `API-18` | S1 / S5 | Atomic `state.json` writes (no restart recovery). |
| **F65** | Page Reordering | High | `PUT /pages` (`action: "reorder"`, permutation check) | Drag-and-drop + Up/Down buttons | S1 / S5 | Optimistic UI + rollback on error. |
| **F66** | Page Removal | High | `PUT /pages` (`action: "remove"`, re-index `0..N-1`) | Remove + confirm/undo affordance | S1 / S5 | Empty stack permitted. |
| **F67** | Page Rotation | Medium | `PUT /pages` (`action: "rotate"`, `0\|90\|180\|270` CW) | Single/multi-select rotate controls | S1 / S5 | Decoupled lossless post-rotation (D3). |
| **F68** | Page Preview | Medium | `GET .../images/{iid}?variant=thumbnail&rot=` | Lazy thumbnail strip + expandable grid | S1 / S5 | `max_dim=320` JPEG (~10–25 KiB). |
| **F69** | Page Addition | High | `PUT /pages` (`action: "add"`, `insert_index`, cap `100`) | Append/insert from upload/camera/batch | S1 / S5 | Preserves existing pages' edits. |
| **F70** | Page Replacement | Medium | `PUT /pages` (`action: "replace"`, `409` if locked) | Replace at exact index | S1 / S5 | Surrounding pages untouched. |
| **F71** | PDF Merging | High | `pdf_writer.py` mixed portrait/landscape & sizes | Merged PDF layout & fit controls | S3 / S5 | Zero new deps (D8). |
| **F75** | Multi-Page PDF | High | Incremental disk-backed PDF 1.4 (`O(1)` page RAM) | Multi-page PDF export button | S3 / S5 | No OCR text layer (`422 ocr_not_available`). |
| **F76** | Image Quality Settings | High | `quality: 10..100` + `compact/balanced/archival` | Quality tier + slider | S3 / S5 | Defaults preserve V1 `quality=90`. |
| **F77** | Resolution Settings | Medium | `dpi: 150\|200\|300`, `id_card`, `fit_mode`, no raster upsampling | DPI, paper-size & fit selectors | S3 / S5 | Multi-page/explicit-DPI path only (D5); placement scaling distinguished (§4.6). |
| **F78** | Compression Settings | Medium | PNG `compress_level` (`0..9`), JPEG `quality`, PDF `jpeg\|flate` | Format-specific compression control | S3 / S5 | TIFF export/compression excluded (D6). |
| **F79** | File Naming | Medium | Extended `sanitize_export_filename` (`.zip`, `prefix/date/page_index`) | Prefix/pattern input + sanitized preview | S3 / S5 | Classification token deferred to Phase 9. |
| **F81** | Bulk Download | Medium | Streaming `zip_writer.py` (`001_<stem>.<ext>`, dedupe) | Bulk ZIP export & download | S3 / S5 | `422 no_completed_pages` if empty. |
| **F86** | Processing Dashboard | Medium | `GET .../batches` + `GET .../pages` | Phase 8 status summary & jump links | S2 / S5 | No Phase 9 quality/classification badges. |
| **F89** | Keyboard Shortcuts | Low | N/A | `Next/Prev Page` (`[`/`]` or `Alt+Arrows`), paused in inputs | S5 | Completes Phase 7 Stage 3 stub. |
| **F99** | Concurrent Batch Processing | High | Existing `JobManager` (`worker_concurrency=2`) + `state_lock` | Non-blocking UI + `429` backoff | S1 / S2 / S6 | Zero second worker pool. |

### 3.2 Reused Existing Core Requirements (Unchanged)
`F01`, `F03`, `F05–F09`, `F10–F55`, `F72–F74`, `F80`, `F82–F85`, `F87–F88`, `F90–F97`, `F100–F107`.

### 3.3 Explicit SRS v1.3 Conflicts & Deferred Scope
- **Input formats (`F01`/`F02`/`F06` vs. D6):** SRS v1.3 mentions `BMP`/`TIFF`; Phase 8 retains `JPEG`/`PNG`/`WEBP` (`F01: PARTIAL`).
- **`searchable_pdf` (`F62`/`F75`):** Phase 10 OCR is not implemented; Phase 8 returns `HTTP 422` (`ocr_not_available`).
- **Quality & Classification (`F86` badges, `F79` classification token):** Phase 9 scope; excluded from Phase 8 (reserved cleanly as absent/`null` extension points only).
- **DPI / `L-03` (`F77` vs. D5):** Single-page V1 keeps `150 DPI` default (`test_export.py` unchanged); Phase 8 multi-page/explicit-DPI enforces `150/200/300`, `id_card`, `fit_mode`, and no-upscale.
- **Directory & job endpoint naming:** Live `uploads/`/`work/`/`exports/` and `/jobs` (`API-25/26`) remain intact alongside `/batches` (`API-15–17`).
- **Optional `F130–F132` (D9):** Excluded (`Scan History`, `Document Comparison`, `Processing Configuration Profiles`).
- **SRS v1.4 draft:** Ignored completely.

---

## 4. Proposed Architecture and Data Flow

### 4.1 System Component Architecture

```mermaid
flowchart TB
    subgraph FE["Frontend (React 19 + TS strict + Tailwind 4)"]
        HDR["Header (Single Scan '/' | Batch & Multi-Page '/batch')"]
        SC["SessionContext (epoch-guarded UUIDv4)"]
        MP["MultiPageContext (pages, batches, uploads, polling)"]
        ED["ScannerWorkspace '/' (Phase 7 + F61 Edit Handoff)"]
        BW["BatchPage '/batch' (DropZone, Camera, Queue, Organizer, Dashboard, Export)"]
        CL["services/api.ts (CSRF, X-Request-ID, AbortSignal, Retry-After)"]
    end

    subgraph BE["Backend (FastAPI Modular Monolith — CPU-First)"]
        SEC["SecurityMiddleware (120/60s, max 32 req, Host/Origin/CSRF)"]
        R_SES["api/sessions.py (API-02..06 + images/batch + thumbnail)"]
        R_SCN["api/scanning.py (API-07..10, 19, 20)"]
        R_BAT["api/batches.py (API-15..17 + list + retry)"]
        R_PAG["api/pages.py (API-18 GET/PUT pages)"]
        SM["SessionManager (global _lock: registry | per-session state_lock: state + I/O)"]
        JM["JobManager (existing bounded queue: max 32, workers: 2)"]
        BS["batch_service.py (sequential per-worker orchestration + fault isolation)"]
        PIPE["Existing CV Pipeline (upload_validator, detection, scanner, enhancement[frozen])"]
        EXP["Export (encoder.py V1 | pdf_writer.py PDF 1.4 | zip_writer.py ZIP)"]
        FS["Session Dir: uploads/ | work/<image_id>/ | exports/ | meta.json | state.json"]
    end

    HDR --> ED & BW
    SC --> MP
    ED <-->|"F61 (?imageId&from=batch)"| MP
    BW --> MP --> CL --> SEC
    SEC --> R_SES & R_SCN & R_BAT & R_PAG
    R_BAT --> BS --> JM
    JM -->|"<= worker_concurrency active"| BS
    BS --> PIPE
    R_SES & R_SCN & R_BAT & R_PAG & BS --> SM
    R_SCN --> EXP
    PIPE & EXP --> FS
    SM --> FS
```

### 4.2 Multi-File Upload Flow & Partial-Validation Semantics (D1, D2, D6)
- `POST /api/v1/sessions/{sid}/images/batch` accepts `multipart/form-data` with repeated `files` parts.
- **Request-level rejections (nothing stored):**
  - Session missing/expired/closing → `404` / `409`.
  - `len(files) == 0` → `422 empty_batch_upload`.
  - `len(files) > max_batch_upload_files (20)` → `422 batch_upload_limit_exceeded`.
  - `Content-Length > max_batch_upload_total_bytes (150 MiB) + batch_multipart_overhead_bytes (2 MiB)` → `413 payload_too_large`.
- **Sequential per-file execution (bounds RAM to 1 file buffer at a time — never buffers `20 × 25 MiB` concurrently):**
  1. Check session capacity: if `len(session.images) >= max_session_images (150)`, record item-level `failed` (`429 session_image_limit_exceeded`) without exceeding cap.
  2. Read via existing `read_upload_bounded(..., max_bytes=25 MiB, chunk_bytes=64 KiB, read_timeout_seconds=30.0)`; close `UploadFile` in `finally`.
  3. Enforce cumulative `total_bytes_read <= max_batch_upload_total_bytes (150 MiB)`: once exceeded, reject the overflowing file (and any unread remaining files) at item level with `upload_batch_size_exceeded` (`413`) and close remaining handles immediately.
  4. Execute `validate_and_normalize_image()` (`JPEG`/`PNG`/`WEBP`, magic bytes, extension match, `40 MP`, `12000×12000`, full decode, EXIF normalize, metadata strip) inside `_run_thread_holding_lease(..., timeout_seconds=request_timeout_seconds)`.
  5. Write atomically (`atomic_write_bytes`) into `uploads/` and register `StoredImageRecord` under `session.state_lock`.
  6. Explicitly `del raw_bytes, validated` before advancing to `index + 1`.
  7. Any `AppError` (or decode/timeout error) on file `i` appends `{index: i, status: "failed", error: ErrorDetail}` and continues cleanly to `i + 1`. Invalid files **never** receive an `image_id` and **never** enter processing queues or `pages`.
- **Total request safety:** Outer batch upload deadline (`batch_upload_timeout_seconds = 120.0`, distinct from per-chunk `30.0 s`) prevents a slow client from holding one of the `32` `SecurityMiddleware` request slots indefinitely (already-committed valid items remain valid and returned if deadline fires mid-batch with remaining items marked `upload_timeout`, or `504` if none committed).
- **Rate-limit / burst mitigation (D2):** Uploading `20` images uses **1 HTTP request** instead of `20`, preserving ample headroom under `120 requests / 60s`.

### 4.3 Batch Processing, Cancellation & Retry Flow (`F56–F63`, `F99`)

```mermaid
sequenceDiagram
    participant UI as MultiPageContext
    participant API as api/batches.py
    participant BS as batch_service.py
    participant SM as SessionManager
    participant JM as JobManager (2 workers)
    participant CV as Pipeline (detect/scan/enhance)

    UI->>API: POST /batches {image_ids, scan_config, enhance_config}
    API->>SM: acquire_operation + lock state_lock
    API->>SM: validate image_ids, active_batch_id==None, caps, EnhanceRequest
    API->>BS: claim active_batch_id, persist BatchRecord + state.json
    API->>JM: submit_job(kind="batch_scan", timeout=batch_job_timeout_seconds)
    API-->>UI: 202 Accepted {batch_id, job_id, status: "queued"}

    loop Adaptive polling (1s -> 2s, honor Retry-After)
        UI->>API: GET /batches/{batch_id}
        API-->>UI: {status, progress, items[]}
    end

    JM->>BS: execute(JobContext) [sequential per worker]
    loop For each image_id in batch
        alt cancellation_token.is_cancelled
            BS->>SM: mark remaining queued items cancelled, release claims
        else process item
            BS->>SM: item status = processing (acquire session op lease)
            BS->>CV: detect -> full-res warp -> previews -> thumb -> [enhance] (30s timeout)
            alt success
                BS->>SM: atomic commit (state_lock + state_revision++), clear active_batch_id
                BS->>BS: status = needs_review (if !auto_detected or clipped or review) else completed
            else item error / timeout
                BS->>SM: clean .tmp_* only, record safe error, clear active_batch_id, status = failed
            end
            BS->>BS: del numpy arrays (release RAM immediately)
        end
    end
    BS->>SM: finalize BatchRecord + append succeeded items to pages (if add_to_pages) + save state.json
```

- **Cooperative cancellation semantics (`API-17`):**
  - If `queued`: cancels `JobManager` job immediately, marks every item `cancelled`, clears all `active_batch_id` claims, persists `state.json`, returns `200 {status: "cancelled"}`.
  - If `processing`: sets `CancellationToken` + `batch.status = "cancelling"`, returns `200 {status: "cancelling"}`. The **in-flight item finishes or hits `request_timeout_seconds=30.0`**; ownership (`active_batch_id` and session lease) clears **only** after the executor callable's `CallableCompletionToken.exited` confirms actual native exit (§5.7 — never merely because the asyncio wrapper task is cancelled or done). All unstarted `queued` items are marked `cancelled` and released immediately once the worker observes the token. Final status becomes `cancelled`.
- **Retry semantics (`API-15b`):**
  - Accepts optional `image_ids` subset (default: all `failed`/`cancelled` items of source batch).
  - Rejects `completed`/`needs_review` items (or returns them unchanged as idempotent no-ops — **explicit rule:** `422 invalid_retry_items` if caller explicitly specifies an item already `completed`/`needs_review`; default omitted list selects strictly `failed`/`cancelled` items!).
  - Creates a **new** `BatchRecord` linked via `retried_from_batch_id` (preserving historical diagnostics of the failed batch cleanly without mutating terminal state!). Rejects if source batch is still non-terminal (`409 batch_not_terminal`) or target images are locked by another active batch (`409 image_processing`).
  - Existing valid `uploads/` remain untouched, so retries are non-destructive and safe.

### 4.4 Independent Page Rotation & Coordinate Semantics (D3, `F67`)
- **`PageRecord.rotation_deg`** ∈ `{0, 90, 180, 270}` (CW-positive lossless right-angle post-rotation) is **strictly separate** from **`scan_config.rotation_deg`** ∈ `[-180.0, 180.0)` (fine deskew + homography warp angle).
- **Update rule (anti-corruption):** Always compute `next_deg = ((current_deg + delta_deg) % 360 + 360) % 360` with strict integer `delta_deg ∈ {-270, -180, -90, 90, 180, 270}` (or explicit `rotation_deg ∈ {0, 90, 180, 270}`), rejecting booleans/floats/non-multiples with `422`. Never accumulate floats and never modify `warped.png`, `enhanced.png`, `scan_id`, or `manual_corners`.
- **Dimension swap for display & export:** For warped/enhanced buffer of size `(W, H)`:
  - `0°` or `180°` → `(W, H)`
  - `90°` or `270°` → `(H, W)`
- **Exact CW point transform** (mapping a pixel `(x, y)` in `[0..W-1, 0..H-1]` of the unrotated warped image into the rotated frame, if ever needed by overlays):
  - `0°`: `(x, y)`
  - `90°` CW: `(H - 1 - y, x)`
  - `180°`: `(W - 1 - x, H - 1 - y)`
  - `270°` CW: `(y, W - 1 - x)`
- **Source-coordinate invariance (`F61`):** `manual_corners` and `auto_detected_corners` always reside in **EXIF-normalized original upload pixel space** (`uploads/`). Opening a page in `ScannerWorkspace` edits those original-space corners directly with zero interference from `PageRecord.rotation_deg`. The workspace displays a page-rotation indicator badge separately so the user never double-rotates by mistake.
- **Rendering consistency:** `GET .../images/{iid}?variant=thumbnail&rot=<deg>` applies lossless `rotate_orthogonal()` in-memory to the tiny `<= 320 px` thumbnail (`< 0.5 ms`, zero extra disk cache files); `pdf_writer.py` and `zip_writer.py` apply `rotate_orthogonal()` to the full-res source PNG prior to export encoding.

### 4.5 Export Snapshot Semantics & Backward Compatibility (D4, D5)
- **Snapshot isolation (preventing mid-export drift):**
  1. At the start of `POST .../export` (V3 `page_ids` or `batch_id`), acquire `session.state_lock` briefly (in-memory only!) to capture an immutable `ExportSnapshot`:
     - Ordered list of `(page_id | None, image_id, source_variant_path, page_rotation_deg, safe_stem)`.
     - Verify `active_batch_id is None` for every included image (return `409 image_processing` if any targeted image is actively being written by a batch — or skip failed items when exporting by `batch_id` and record them in `skipped_items`).
     - Record `export_source_revisions: dict[UUID, int]` (`image.state_revision`).
     - **Selected export-read ownership mechanism (`active_export_refs`):** Track `active_export_refs: int = 0` on `StoredImageRecord`. Under `session.state_lock`, increment `active_export_refs` for every included snapshot `image_id` before releasing `state_lock`. While `active_export_refs > 0`, mutating endpoints (`PUT /corners`, `POST /scan`, `POST /enhance`, `DELETE /images/{id}`, and `PUT /pages` `replace`) return `HTTP 409 export_in_progress`, preventing source-image mutation or deletion during snapshot reads while keeping non-mutating reads (`GET /batches`, `GET /pages`, thumbnail/preview reads) unblocked and avoiding Windows file-sharing violations. Decrement `active_export_refs` strictly after the executor callable signals `CallableCompletionToken.exited` (never merely because an asyncio wrapper task is done or cancelled; see §5.7).
  2. **Post-commitment immutability:** Once an export reaches `COMMITTED` (both filesystem publication **and** registration in `session.exports` succeeded), deleting or modifying any original image later does **NOT** remove, invalidate, or mutate the finalized export artifact, and cancellation can **no longer** delete it. It remains downloadable via `API-20` until explicit `DELETE /sessions/{sid}` or TTL expiry (`SEC-09`/`SEC-10`).
- **Execution mode & timeout behavior (D4, `export_timeout_seconds=120.0`):** Synchronous streaming assembly executes via `asyncio.to_thread` wrapped with `CallableCompletionToken` (§5.7) and bounded by `settings.export_timeout_seconds` (`120.0 s` default). **Option (NOT enabled silently):** Async `JobManager`-backed export for `> 20` pages remains excluded unless separately approved.
  1. **Scope & clock start:** The `120.0 s` timer begins when the handler dispatches the export callable (after `ExportSnapshot` capture and `active_export_refs` claim) and covers source image reads, orthogonal rotations, PNG normalization, encoding, temporary file writes, and validation prior to entering publication. Middleware/request parsing prior to handler entry is outside this timer.
  2. **Synchronized cancellation, publication, and registration state machine (`ExportOutcomeCoordinator`):** Each V3 export creates one per-export `ExportOutcomeCoordinator` (tracked in `app.state.active_export_coordinators` until terminal so shutdown can signal it, and shared with the executor callable and any detached holder). A single `threading.Lock` protects pure in-memory transitions only (never held across disk I/O or `await`):
     - **States & transitions (exactly one terminal outcome wins):**
       - `RUNNING` *(active)* → `CANCELLING` → `CANCELLED` *(terminal: cancellation won before publication started)*
       - `RUNNING` → `PUBLISHING` *(transitional: publication won the cancellation race; `os.replace()` is now being attempted — NOT yet succeeded!)* → `FS_PUBLISHED` *(transitional: `os.replace()` succeeded on disk; NOT yet registered or committed!)* → `COMMITTED` *(terminal success: BOTH `os.replace()` AND `session.exports` registration succeeded)*
       - `FS_PUBLISHED` → `ROLLING_BACK` → `ROLLED_BACK` *(terminal: registration failed or pre-registration disconnect observed; final file unlinked cleanly)* **or** `FAILED` *(terminal: rollback unlink failed; logged with opaque `export_id`)*
       - `RUNNING` / `PUBLISHING` → `FAILED` *(terminal: encoding/validation/`os.replace()` error; `.tmp_*` unlinked, no stale success state)*
     - **`request_cancel()` semantics:** Under `coordinator._lock`: from `RUNNING`, atomically transitions to `CANCELLING` and returns `"cancel_accepted"`. From `PUBLISHING` or `FS_PUBLISHED`, leaves state unchanged and returns `"publication_in_progress"` *(meaning publication won the cancellation race and its outcome is now being resolved — does **NOT** imply `os.replace()` or registration has succeeded)*. From any terminal state (`CANCELLED`, `COMMITTED`, `ROLLED_BACK`, `FAILED`), leaves state unchanged and returns that exact terminal state.
     - **Publication & registration sequence:** After `.tmp_<export_id>.(pdf|zip)` is completely written, flushed, and validated, the callable invokes `begin_publish()` under `coordinator._lock`: `RUNNING → PUBLISHING` returns `True`; `CANCELLING` returns `False` (skip `os.replace()` and registration). Inside `PUBLISHING` (outside `_lock`), the callable executes `os.replace(.tmp_<id> → <id>)`: on `OSError`, transition `PUBLISHING → FAILED` and unlink `.tmp_<id>` before `token.exited.set()`; on success, transition `PUBLISHING → FS_PUBLISHED` (storing the candidate `StoredExportRecord`). Next, while `active_export_refs > 0` and `active_ops >= 1` remain held, the handler checks no pre-registration cancellation occurred and calls `register_export()` under `session.state_lock`, transitioning `FS_PUBLISHED → COMMITTED` **only after** `session.exports[export_id] = record` succeeds.
     - **Registration failure / rollback path:** If `register_export()` raises (or pre-registration disconnect is observed while still in `FS_PUBLISHED` prior to registration), transition `FS_PUBLISHED → ROLLING_BACK` (never `COMMITTED`), unlink `<exports_dir>/<export_id>.<ext>` (`missing_ok=True`) strictly when no executor callable or `API-20` download lease owns it, omit the `session.exports` entry, and transition to `ROLLED_BACK` (or `FAILED` if unlink raises `OSError`, logged with opaque `export_id`). Never leave a stale `COMMITTED` state or an orphaned usable artifact.
     - **Outcome A (`"cancel_accepted"`):** Callable skips `os.replace()` and registration, unlinks `.tmp_<id>` in its `finally` before `token.exited.set()`, transitions `CANCELLING → CANCELLED`, and the handler returns `HTTP 504 Gateway Timeout` (`ErrorResponse`, `code="request_timeout"`, `message="Document export exceeded the request timeout."`, correlation ID).
     - **Outcome B (`"publication_in_progress"` on timeout):** The timeout handler must **not** return a false `HTTP 504` claiming publication was prevented. It resolves the actual outcome: `COMMITTED` → return `HTTP 201 Created`; `ROLLED_BACK` or `FAILED` → return `HTTP 500` (matching actual terminal state).
  3. **Distinct HTTP delivery stages & artifact retention policy (`P8-RV-09`):** Do not conflate application preparation with client receipt; track five distinct concepts:
     - *(a)* Filesystem publication (`FS_PUBLISHED`), *(b)* session registration (`COMMITTED`), *(c)* HTTP `201` response object prepared, *(d)* HTTP response handed to / transmitted by the ASGI server, and *(e)* client receipt *(which the server cannot always establish)*.
     - **Policy:** Incomplete/failed/rolled-back exports (`FAILED`, `CANCELLED`, `ROLLED_BACK`) are cleaned up safely (never left usable). If cancellation/disconnect is observed *before* session registration (`RUNNING` or `FS_PUBLISHED`), execute `CANCELLING → CANCELLED` or `ROLLING_BACK → ROLLED_BACK` as above. Once an export is `COMMITTED` (both `os.replace()` and `session.exports` succeeded), cancellation **must not** delete it: hand the prepared `201` response to ASGI; if delivery is uncertain after handoff (or disconnect occurs post-`COMMITTED`), **do NOT** delete a valid registered export merely because client receipt cannot be proven. It remains safely retained under normal session lifecycle rules (downloadable via `API-20` if the client holds `export_id`; removed on `DELETE /sessions/{sid}` or TTL expiry per `SEC-09`/`SEC-10`, never deleted while an `API-20` download lease is streaming it). No new listing endpoint or extra infrastructure is added.
  4. **Incomplete artifact cleanup:** Callable `finally` unlinks `.tmp_<export_id>.(pdf|zip)` on encoding failure, `CANCELLING`, or `FAILED` strictly **before** `token.exited.set()` (never while a write handle remains open). If the process terminates abruptly before unwinding, later session deletion or TTL reaping cleans leftovers only once no active callable accesses them (§5.7).
  5. **Ownership & lease release:** On `TimeoutError`, `asyncio.CancelledError`, or shutdown, release of `active_export_refs`, `active_export_coordinators` removal, and `SessionManager.release_operation()` transfers to a detached holder bound to `CallableCompletionToken.exited` — never releasing until the underlying callable genuinely exits (§5.7).
  6. **Source-access safety:** While `active_export_refs > 0` and `active_ops >= 1` remain held, concurrent mutating requests return `HTTP 409 export_in_progress` and `DELETE /sessions/{sid}` waits or returns `HTTP 409 session_cleanup_pending`.
  7. **Frontend timeout handling:** `services/api.ts` uses `MULTI_EXPORT_TIMEOUT_MS=130_000` (client margin above backend `120.0 s`). On `HTTP 504` (`request_timeout`) or `client_timeout`, `MultiPageExportPanel` displays a clear non-destructive error stating the request timed out (and for `504`, no export was committed), keeps the page stack intact, and suggests retrying with fewer pages, lower DPI (`150`), or `Compact` quality tier (`F91`).
  - *Throughput note:* No measured page-count capacity within `120.0 s` is asserted in this plan; practical synchronous export size will be determined empirically during Stage 6 (§9.1).
- **Single-page V1 preservation (D5):** `image_id`-only requests route straight to the unchanged `encoder.py:export_document()` (`_DEFAULT_PDF_DPI=150`, `auto/a4/letter`, existing `test_export.py` behavior preserved 100%).

### 4.6 Zero-Dependency Incremental PDF 1.4 Writer Architecture (D8)

```mermaid
flowchart LR
    SNAP["ExportSnapshot (ordered pages, rotations, paths)"] --> LOOP["For each page i (1 page in RAM at a time)"]
    LOOP --> LOAD["Load PNG (warped/enhanced) via Pillow/OpenCV"]
    LOAD --> ROT["Apply rotate_orthogonal(page_rotation_deg)"]
    ROT --> NORM["Normalize color/alpha/depth -> RGB or L (uint8, composite alpha onto white)"]
    NORM --> SCALE["Compute target DPI/paper/fit_mode (downscale only; NO raster upsampling)"]
    SCALE --> ENC["Encode single stream: DCTDecode (JPEG, exif=b'') OR FlateDecode (zlib raw samples)"]
    ENC --> WRITE["Append img_obj + content_obj + page_obj to .tmp_<export_id>.pdf; record byte offsets"]
    WRITE --> FREE["del arrays/buffers immediately"]
    FREE -->|"next page"| LOOP
    LOOP -->|"all pages written"| FIN["Write /Pages (/Count N) + /Catalog + xref (20B entries) + trailer + startxref + %%EOF"]
    FIN --> VAL["Check size <= max_export_bytes & %PDF- header"]
    VAL --> PUB["os.replace(.tmp_<id>.pdf -> <id>.pdf)"]
    FIN -.->|"any exception/cancel"| CLN["Unlink .tmp_<id>.pdf in finally"]
```

- **PDF 1.4 object layout (`backend/app/export/pdf_writer.py`, stdlib `io`/`os`/`zlib` + existing Pillow/OpenCV):**
  - **Header:** `%PDF-1.4\n%\xe2\xe3\xcf\xd3\n` (marks binary stream cleanly).
  - **Object ID allocation (no backpatching/seeking required):**
    - `1`: `/Catalog` → `<< /Type /Catalog /Pages 2 0 R >>` *(written at finalization)*.
    - `2`: `/Pages` → `<< /Type /Pages /Count N /Kids [ p0 0 R p1 0 R ... ] >>` *(written at finalization once exact `N` and kid IDs are known)*.
    - For page `i` (`0..N-1`), IDs `img_id = 3 + 3*i`, `cnt_id = 4 + 3*i`, `pag_id = 5 + 3*i`:
      - `img_id`: `<< /Type /XObject /Subtype /Image /Width W /Height H /ColorSpace (/DeviceRGB|/DeviceGray) /BitsPerComponent 8 /Filter (/DCTDecode|/FlateDecode) /Length L >>\nstream\n<bytes>\nendstream\nendobj\n`
      - `cnt_id`: `q <draw_w_pt> 0 0 <draw_h_pt> <off_x_pt> <off_y_pt> cm /Im0 Do Q` (exact byte length `/Length`). For `fit_mode="cover"`, wrap with clipping rectangle `0 0 <page_w_pt> <page_h_pt> re W n q ... Q` so cropped overflow stays strictly clipped to the `MediaBox`!
      - `pag_id`: `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 <page_w_pt> <page_h_pt>] /Resources << /XObject << /Im0 <img_id> 0 R >> /ProcSet [/PDF /ImageC /ImageB] >> /Contents <cnt_id> 0 R >>`
  - **Byte offsets & `xref`:** Maintain `offsets: dict[int, int]` capturing `f.tell()` immediately prior to writing each `<id> 0 obj\n` (`~< 3 KiB` even for 100 pages!). Write `xref\n0 <max_id+1>\n`, entry `0` as `0000000000 65535 f \r\n` (20 bytes), each object `1..max_id` as `f"{offsets[obj_id]:010d} 00000 n \r\n"` (exact 20 bytes).
  - **Trailer:** `trailer\n<< /Size <max_id+1> /Root 1 0 R >>\nstartxref\n<xref_offset>\n%%EOF\n`.
- **Mandatory PNG normalization matrix (NEVER embed raw PNG file bytes!):**
  - Raw PNG bytes contain `IHDR`/`IDAT` chunks, PNG row-filter predictor bytes, `PLTE`/`tRNS`, and metadata incompatible with PDF `/FlateDecode` image XObjects. Every input MUST be decoded and normalized before encoding:

| Decoded Input Mode / Depth | PDF Target | Handling Rule |
| :--- | :--- | :--- |
| `RGB` (8-bit) | `/DeviceRGB`, `8 bpc` | OpenCV BGR → RGB contiguous bytes (`pil_img.tobytes()` for `FlateDecode`, or Pillow JPEG for `DCTDecode`). |
| `L` (8-bit grayscale) | `/DeviceGray`, `8 bpc` | Direct single-channel row-major bytes (`W × H` bytes). |
| `1` (1-bit binary) | `/DeviceGray`, `8 bpc` | Convert to `L` (`{0, 255}` uint8) so byte length matches `W × H` unconditionally (safe across viewers; `FlateDecode` compresses `{0, 255}` tightly). |
| `RGBA` / `LA` / `P` with transparency | `/DeviceRGB` or `/DeviceGray`, `8 bpc` | Alpha-composite onto solid opaque white `(255, 255, 255)` / `255` before encoding (consistent with `encoder.py` JPEG/PDF policy; avoids unsupported raw alpha or complex `/SMask` trees). |
| `P` (opaque palette) | `/DeviceRGB`, `8 bpc` | Convert via Pillow `.convert("RGB")`. |
| `I;16` / `uint16` (16-bit PNG) | `/DeviceGray` or `/DeviceRGB`, `8 bpc` | Linear scale `arr >> 8` (or `arr / 257.0` rounded to `uint8`) so `BitsPerComponent 8` matches sample byte length strictly. |
| `CMYK` or unexpected mode | `/DeviceRGB`, `8 bpc` | Convert via Pillow `.convert("RGB")` prior to encoding. |

  - **`FlateDecode` stream:** `zlib.compress(pil_img.tobytes(), level=compress_level)` — raw row-major pixel samples only, verified `len(raw) == W * H * (3 if RGB else 1)`.
  - **`DCTDecode` stream:** `pil_img.save(buf, format="JPEG", quality=quality, optimize=True, exif=b"")` (`RGB` or `L` only, zero EXIF/GPS metadata).
- **DPI, paper size, `fit_mode`, and no-raster-upsampling rules (`F77`, D5):**
  - PDF coordinate unit: `1 inch = 72 pt`.
  - Paper sizes (auto-oriented to match rotated image aspect ratio when `page_size` is fixed):
    - `a4`: `8.27 × 11.69 in` (`595.44 × 841.68 pt`)
    - `letter`: `8.5 × 11.0 in` (`612.0 × 792.0 pt`)
    - `id_card` (ISO/IEC 7810 ID-1): `3.370 × 2.125 in` (`242.64 × 153.0 pt`)
    - `auto` / `original`: `MediaBox = [0, 0, (W / dpi) * 72, (H / dpi) * 72]`; placement fills `[0, 0, page_w_pt, page_h_pt]` directly so effective DPI equals the requested `dpi`.
  - Fixed paper pixel box at target `dpi`: `box_w = round(paper_w_in * dpi)`, `box_h = round(paper_h_in * dpi)`.
  - **Three distinct resolution & scaling concepts (must never be conflated):**
    1. **Raster resampling (pixel dimensions embedded in the PDF Image XObject):** The export pipeline **MUST NOT** resample a source raster upward to synthesize additional pixels (`embedded_w_px <= rotated_src_w_px` and `embedded_h_px <= rotated_src_h_px` always). When `rotated_src_w_px > box_w` or `rotated_src_h_px > box_h`, downscale once via `Image.Resampling.LANCZOS` to fit the target pixel box (preserving aspect ratio for `contain`/`cover`, or target box dimensions for `stretch`). When the source raster is smaller than the target pixel box, embed the original pixel dimensions unchanged.
    2. **PDF placement / scaling (`cm` matrix in the PDF page content stream):** Independently of raster pixel count, the page content stream positions and scales the embedded image rectangle (`draw_w_pt × draw_h_pt`) within `MediaBox [0, 0, page_w_pt, page_h_pt]`:
       - `contain`: preserves image aspect ratio, scales placement rectangle proportionally to fit completely inside `MediaBox`, and centers it on a white background (never clips).
       - `cover`: preserves image aspect ratio, scales placement rectangle to fill `MediaBox` completely, and clips overflow strictly with `0 0 page_w_pt page_h_pt re W n`.
       - `stretch`: maps the image placement rectangle directly to `[0, 0, page_w_pt, page_h_pt]` (may alter visual aspect ratio; performs zero raster upsampling).
       *(Enlarging physical placement dimensions on a PDF page displays the original pixels over a larger area — it does **NOT** resample pixels or create higher real resolution, and must not be described as raster upscaling.)*
    3. **Effective DPI:** Computed directly from embedded raster dimensions and physical placement dimensions: `eff_dpi_x = embedded_w_px / (draw_w_pt / 72.0)`, `eff_dpi_y = embedded_h_px / (draw_h_pt / 72.0)`. When placement scales a small image up to fit a fixed paper page, `effective DPI < requested dpi` (and for `stretch`, `eff_dpi_x` and `eff_dpi_y` may differ). `write_multipage_pdf()` computes and returns per-page `(eff_dpi_x, eff_dpi_y)` metadata internally for verification/diagnostics (preserving existing V1 `API-19` Mode A response compatibility unchanged per D5).
- **Failure & cleanup guarantees:**
  - Disk exhaustion (`OSError`/`ENOSPC`), invalid/corrupt source image, `max_export_bytes` overrun, timeout/cancellation, or publication/registration failure: coordinate strictly via `ExportOutcomeCoordinator` (§4.5). Cancellation winning leaves `.tmp_<export_id>.pdf` unlinked in the callable's `finally` before `token.exited.set()` and returns `HTTP 504 request_timeout`; registration failure rolls back `<id>.pdf` via `ROLLING_BACK → ROLLED_BACK` (or `FAILED` if unlink fails); `active_export_refs` and session lease release strictly after `CallableCompletionToken.exited` confirms callable exit (§5.7).
- **Independent PDF validation (mandatory — never trust writer self-checks alone):**
  - Test suite includes a standalone strict structural PDF 1.4 validator (written independently of `pdf_writer.py`, zero new deps) asserting: `%PDF-1.4` header; `startxref` → valid `xref` table; every `n` entry points to exact `<id> 0 obj`; zero dangling references; `/Catalog → /Pages → /Count` equals expected page count; every `/Page` carries valid `/MediaBox` matching expected orientation and physical dimensions (`±1 pt`); embedded raster dimensions satisfy `embedded_w_px <= source_w_px` and `embedded_h_px <= source_h_px` (no raster upsampling); `cm` placement rectangle matches `contain`/`cover`/`stretch` geometry (including `re W n` clipping for `cover`); computed effective DPI `(eff_dpi_x, eff_dpi_y)` matches `embedded_px / (draw_pt / 72.0)` (showing `eff_dpi == requested dpi` on `auto`/`original` and `eff_dpi < requested dpi` when a small raster is placement-scaled onto a larger page); every `/Image` stream independently decodes via `zlib.decompress` (verifying `len == W * H * C`) or `PIL.Image.open` (verifying exact `(W, H)` and mode); `/ColorSpace` & `/BitsPerComponent` match; alpha PNG produces white-background opaque output; interrupted writes leave zero `.tmp_*` files.
  - Conditional external viewer/parser verification during Stage 6: inspect PDF in Chromium/Edge headless or installed `pdfinfo`/`pdftoppm` if present on host (documented honestly if absent — no third-party dependency added without separate approval).

### 4.7 Disk-Backed Streaming ZIP Writer (`backend/app/export/zip_writer.py`)
- Streams straight to `<exports_dir>/.tmp_<export_id>.zip` via stdlib `zipfile.ZipFile`.
- Uses `ZIP_STORED` when `item_format == "jpeg"` (avoids wasted deflate CPU on already-compressed JPEG) and `ZIP_DEFLATED` (`compresslevel=png_compress_level` clamped `0..9`, default `6`) for `png`/`pdf`.
- Encodes **1 page at a time**, applies `rotate_orthogonal`, optional DPI resize (no-upscale), strips EXIF/metadata, writes sanitized entry name `f"{idx:03d}_{stem}{ext}"` (collision-deduplicated with `_2`, `_3`, …; never uses raw client path separators), checks cumulative archive size against `max_export_bytes (250 MiB)`, `del`s page buffers immediately, atomically `os.replace`s to `<export_id>.zip`, unlinks `.tmp_*` on any error.

---

## 5. Backend Concurrency, Data Models, and State Persistence

### 5.1 `SessionManager` Two-Level Lock Architecture (§5.1 Mandatory Invariants)

**Verified existing issue:** `backend/app/services/session_manager.py` currently holds the single global `self._lock` across `await asyncio.to_thread(artifact_fn)` (`invalidate_and_update_image_state:L758`) and `await asyncio.to_thread(write_fn)` (`commit_live_preview_artifact:L808`).

**Required two-level lock design:**

| Lock | Scope | Protected State & Allowed Operations | Forbidden Inside Lock |
| :--- | :--- | :--- | :--- |
| `SessionManager._lock` | Process-global | `_sessions` registry dict (lookup/insert/pop), `max_active_sessions` capacity check, `active_ops` increment/decrement, `ops_drained` Event signal, `record.state` (`"active"` ↔ `"closing"`), `reap_expired` / `cleanup_all` candidate selection. | **ALL** filesystem I/O, `atomic_write_*`, `remove_tree_safe`, `await asyncio.to_thread(...)`, `icacls`/subprocess calls, acquiring `session.state_lock`. |
| `SessionRecord.state_lock` | Per-session (`asyncio.Lock`) | `images` dict mutations & metadata (`StoredImageRecord`), `pages` list mutations & re-indexing (`PageRecord`), `batches` dict & `BatchItemRecord` updates, `active_batch_id` & `active_export_refs` claims/releases, `exports` dict mutations, `state_revision` / `preview_seq` / `committed_preview_seq`, per-image artifact commit/invalidation, and `state.json` atomic snapshot writes. | Acquiring `SessionManager._lock`. |

**Deadlock-free acquisition order (mandatory invariant):**
1. Callers holding `active_ops >= 1` acquire `SessionManager._lock` **only** to fetch/validate the `SessionRecord` reference, then **release** `SessionManager._lock` **before** acquiring `session.state_lock`.
2. **Never** acquire `SessionManager._lock` while holding `session.state_lock`.
3. `session.last_access_mono = time.monotonic()` is written directly under `state_lock` (atomic float assignment in single-loop `asyncio`, no nested `_lock` needed).
4. **Delete safety:** `begin_session_close` transitions `state = "closing"` under `_lock`, blocking all new `acquire_operation` calls. `reap_expired` and `finalize_session_delete` require `active_ops == 0` under `_lock` and `jobs_drained`. Because every operation holding `state_lock` holds `active_ops >= 1`, deletion can **never** overlap an in-flight `state_lock` holder or artifact write.

**Exact affected `SessionManager` methods:**
- Unchanged (already `_lock`-safe, no I/O): `acquire_operation`, `release_operation`, `begin_session_close`, `wait_for_ops_drained`, `finalize_session_delete`, `reap_expired`, `cleanup_all`, `get_active_ops`, `expire_session_for_testing`.
- Updated to release `_lock` and use `session.state_lock`: `register_image`, `get_image_record_locked`, `update_image_scan_state`, `capture_scan_context`, `reserve_live_preview_context`, `invalidate_and_update_image_state`, `commit_live_preview_artifact`, `next_preview_seq`, `try_commit_preview_seq`, `register_export`, `get_export_record_locked`, `delete_image` (checks `active_batch_id` & `active_export_refs`, cascades `kind == "single"` exports + referencing `PageRecord`s, persists `state.json`, unlinks files after releasing `state_lock` while holding `active_ops >= 1`).
- New helpers under `session.state_lock`: `claim_batch_images`, `release_batch_image`, `claim_export_images`, `release_export_images`, `get_pages_snapshot`, `apply_page_action`, `register_batch`, `update_batch_item`, `finalize_batch`, `list_batches_snapshot`, `get_batch_snapshot`, `_persist_state_snapshot_locked`.

### 5.2 Authoritative vs. Derived Data Models

#### `PageRecord` *(new dataclass in `session_manager.py`)*
| Field | Type | Authoritative? | Notes |
| :--- | :--- | :---: | :--- |
| `page_id` | `UUID` (v4) | Yes | Immutable identity across reorder/rotate/replace. |
| `image_id` | `UUID` (v4) | Yes | References existing `SessionRecord.images` entry. |
| `order_index` | `int` (`0..N-1`) | Yes | Maintained contiguous strictly by `apply_page_action` / unlink. |
| `rotation_deg` | `Literal[0, 90, 180, 270]` | Yes | Independent lossless CW-positive post-rotation (D3). |
| `created_at`, `updated_at` | `datetime` (UTC) | Yes | Lifecycle timestamps. |

*(Page-level export overrides are intentionally kept out of `PageRecord` for Phase 8 simplicity; export layout/DPI/fit apply uniformly per `API-19` export call.)*

#### `BatchItemRecord` & `BatchRecord` *(new dataclasses)*
- **`BatchItemRecord` (authoritative):** `image_id: UUID`, `order_index: int`, `status: BatchItemStatus`, `auto_detected: bool | None = None`, `confidence: float | None = None`, `is_clipped: bool = False`, `needs_manual_review: bool = False`, `is_provisional: bool = True`, `error_code: str | None = None`, `error_message: str | None = None`, `timings_ms: dict[str, float] | None = None`, `started_at: datetime | None = None`, `finished_at: datetime | None = None`.
- **`BatchRecord` (authoritative):** `batch_id: UUID`, `session_id: UUID`, `job_id: UUID`, `status: BatchStatus`, `scan_config: dict[str, Any]`, `enhance_config: dict[str, Any] | None`, `add_to_pages: bool`, `preset_name: str | None`, `items: list[BatchItemRecord]`, `retried_from_batch_id: UUID | None`, `created_at: datetime`, `updated_at: datetime`.
- **Derived on read (NEVER duplicated in storage):** `total_items`, `queued_count`, `processing_count`, `completed_count`, `needs_review_count`, `failed_count`, `cancelled_count`, `percent` (`round((completed + needs_review + failed + cancelled) / total * 100, 1)`), `retry_eligible_count`.

#### `StoredImageRecord` *(extended backward-compatibly)*
- **Existing (preserved):** `image_id`, `filename` (UUIDv4 stored name), `width`, `height`, `format`, `media_type`, `size_bytes`, `created_at`, `scan_id`, `warped_width`, `warped_height`, `auto_detected`, `manual_corners`, `has_warped`, `has_enhanced`, `preview_seq`, `committed_preview_seq`, `state_revision`.
- **New authoritative fields (defaulted cleanly):**
  - `auto_detected_corners: list[list[float]] | None = None` (saved by detect/batch so `F61` Reset-to-Auto works)
  - `detection_confidence: float | None = None`
  - `is_clipped: bool = False`
  - `needs_manual_review: bool = False`
  - `last_scan_params: dict[str, Any] | None = None`
  - `last_enhance_params: dict[str, Any] | None = None`
  - `has_thumbnail: bool = False`
  - `active_batch_id: UUID | None = None` *(server-side `409` edit/delete/replace lock)*
  - `active_export_refs: int = 0` *(server-side `409 export_in_progress` snapshot read guard)*
- **Derived:** `is_provisional` (always read from active detector status while `BLK-P6-01` is open); thumbnail/preview URLs.

#### `StoredExportRecord` *(extended backward-compatibly, D4)*
- `export_id: UUID`, `stored_filename: str`, `download_filename: str`, `media_type: str`, `format: str`, `size_bytes: int`, `created_at: datetime`
- `image_id: UUID | None = None` *(populated for `kind == "single"` only; `None` for multi-page/ZIP)*
- `source_image_ids: tuple[UUID, ...] = ()` *(immutable snapshot record)*
- `source_page_ids: tuple[UUID, ...] = ()` *(immutable snapshot record)*
- `kind: Literal["single", "merged_pdf", "zip_archive"] = "single"`
- `page_count: int = 1`
- `skipped_items: tuple[dict[str, str], ...] = ()` *(opaque `image_id` + `reason_code` only)*

### 5.3 Atomic `state.json` Persistence Specification
- **Location:** `<session_dir>/state.json` (distinct from immutable creation-time `meta.json`).
- **Schema:** `{ "schema_version": 1, "session_id": "<uuid4>", "updated_at": "<iso>", "pages": [...], "batches": [...] }` — **no** raw bytes, **no** base64, **no** unredacted client filenames.
- **Serialization validation:** Prior to write, verify UUIDv4 strings, contiguous `order_index` `0..N-1`, `rotation_deg in {0, 90, 180, 270}`, and valid enum values.
- **Atomicity & concurrency:** Executed strictly inside `session.state_lock` using `atomic_write_json` (same-dir `mkstemp(".tmp_*")` + `flush` + `os.fsync` + POSIX `0600` + `os.replace`; unlinks `.tmp_*` on any exception).
- **Failure rollback rule:** Compute the **candidate** new `pages`/`batches` state first, serialize and call `await asyncio.to_thread(atomic_write_json, ...)`, and **commit** the mutated in-memory structure **only after** `atomic_write_json` returns without error. On `OSError` / disk-full, in-memory state remains identical to the last valid `state.json`, preventing divergence.
- **Scope & recovery limit (NOT durable restart recovery):** Temporary-file writing (`mkstemp(".tmp_*")` + `flush` + `os.fsync`) and atomic `os.replace` protect against **partially written or truncated `state.json` files** during supported write operations (and write-before-commit rollback prevents in-memory/on-disk divergence on write failures such as `OSError` or disk-full). This does **NOT** establish durable session recovery or session restoration after a process/application restart: persisted `state.json` is **NOT** automatically reloaded on startup, and existing ephemeral session lifecycle and cleanup behavior remain unchanged (consistent with `test_in_memory_queue_not_durable_across_restart`).

### 5.4 Server-Side Ownership Protection (`HTTP 409`)
While `image.active_batch_id is not None` (or `image.active_export_refs > 0`):

| Operation | HTTP Code | Error Code | Server Guard Location |
| :--- | :---: | :--- | :--- |
| `PUT .../corners`, `POST .../scan`, `POST .../enhance` | `409` | `image_processing` / `export_in_progress` | `api/scanning.py` (under `session.state_lock`) |
| `DELETE .../images/{image_id}` | `409` | `image_processing` / `export_in_progress` | `session_manager.py:delete_image` |
| `PUT .../pages` (`action: "replace"` targeting that image or replacing with a locked image) | `409` | `image_processing` / `export_in_progress` | `session_manager.py:apply_page_action` |
| `POST .../batches` or `/retry` containing an already-claimed `image_id` | `409` | `image_processing` | `batch_service.py` (atomic all-or-nothing claim) |

- **Ownership release point:** `active_batch_id` is cleared **only** after the item's worker thread has fully exited and either committed atomically or cleaned up `.tmp_*` files. Cooperative cancellation (`API-17`) **never** clears `active_batch_id` on an actively running thread until exit!
- **All-or-nothing batch claim:** If any image in a submitted batch is already claimed, zero images are claimed and `409 image_processing` is returned with offending opaque `image_id`s in `details`.
- Frontend button disabling is UX polish only — never relied upon for consistency.

### 5.5 Existing `JobManager` Reuse & Batch Timeout Policy
- **Exact reused interfaces (`backend/app/services/job_manager.py`):**
  - `submit_job(*, kind="batch_scan", work, scope=JobScope.SESSION, session_id, owner_subject, owner_authenticated, workspace=session.work_dir, timeout_seconds=settings.batch_job_timeout_seconds) -> JobRecord` *(invoked while holding `SessionManager.use_session()` lease per `job_manager.py:L348–351` contract!)*.
  - `cancel_job(...)`, `cancel_session_jobs(session_id)`, `wait_for_session_jobs(session_id, timeout_seconds=...)`, `get_job(...)`.
  - `JobContext.cancellation_token`, `JobContext.set_progress(pct)` (updated cleanly after each item), `JobContext.register_temp_artifact(path)`.
- **Preserved settings:** `worker_concurrency=2`, `worker_queue_max_size=32`, `worker_job_timeout_seconds=120.0` (unchanged for all non-batch jobs!), `job_retention_seconds=1800`.
- **Sequential per-worker execution:** Each `JobManager` worker runs items inside its assigned batch **one at a time**, so peak parallel CV executions across the entire server never exceed `worker_concurrency` (`2`).
- **Explicit timeout configuration justification (NOT silently changed!):**
  - Existing `worker_job_timeout_seconds = 120.0` remains **unchanged**.
  - Add a separate explicit setting `batch_job_timeout_seconds: float = 600.0` (`ge=30.0, le=3600.0`) passed explicitly to `submit_job(..., timeout_seconds=settings.batch_job_timeout_seconds)`.
  - **Justification:** At `max_batch_items=100` (or `20` 12 MP pages with `I-S4-01` binary despeckling untouched per D7, potentially `~5–15 s/page`), a healthy batch easily exceeds `120 s`. Individual hung items remain bounded by `request_timeout_seconds=30.0`.
  - **Thread-exit safety on job timeout/cancel (G9):** Wrap every per-item `asyncio.to_thread` call with `asyncio.shield` and a detached lease + `active_batch_id` release task registered on `app.state.detached_thread_tasks` if `TimeoutError` or `CancelledError` fires mid-item. Shutdown draining and grace-timeout behavior are specified in §5.7.

### 5.6 Proposed Phase 8 Configuration Additions (`backend/app/core/config.py`)

| Setting (`SCANNER_*`) | Proposed Default | Bounds | Justification |
| :--- | :---: | :---: | :--- |
| `max_batch_upload_files` | `20` | `1..100` | Caps files per `POST .../images/batch` request (D1). |
| `max_batch_upload_total_bytes` | `150 MiB` | `1 MiB..500 MiB` | Streaming cumulative cap per batch upload request (each file still `<= 25 MiB`). |
| `batch_multipart_overhead_bytes` | `2 MiB` | `256 KiB..16 MiB` | Request `Content-Length` envelope margin for `<= 20` multipart parts. |
| `batch_upload_timeout_seconds` | `120.0` | `30.0..600.0` | Outer request deadline preventing slow clients from holding a concurrency slot indefinitely. |
| `max_session_images` | `150` | `1..500` | Bounds total session disk accumulation across uploads and retries. |
| `max_batch_items` | `100` | `1..200` | Matches SRS v1.3 `F69` proposed 100-page document cap. |
| `max_pages_per_document` | `100` | `1..200` | Enforces SRS v1.3 `F69` maximum page stack length. |
| `max_active_batches_per_session` | `2` | `1..10` | Prevents one session from starving the shared `JobManager` queue (`SEC-05`). |
| `batch_job_timeout_seconds` | `600.0` | `30.0..3600.0` | Passed to `JobManager.submit_job()` for batches only; leaves `worker_job_timeout_seconds=120.0` untouched (§5.5). |
| `thumbnail_max_dim` | `320` | `128..640` | Bounds `variant=thumbnail` dimensions (`~10–25 KiB`/thumbnail, `F68`). |
| `thumbnail_jpeg_quality` | `78` | `40..95` | Balances grid sharpness and payload size. |
| `max_export_bytes` | `250 MiB` | `1 MiB..1 GiB` | Caps disk/output footprint for multi-page PDF/ZIP exports (`SEC-06`). |
| `export_timeout_seconds` | `120.0` | `30.0..600.0` | Synchronous streaming multi-page PDF/ZIP export deadline (D4). |

*(Preserved unchanged: `rate_limit_requests=120`, `rate_limit_window_seconds=60.0`, `max_concurrent_requests=32`, `allowed_image_formats=("JPEG","PNG","WEBP")`, `worker_concurrency=2`, `worker_queue_max_size=32`, `worker_job_timeout_seconds=120.0`, `worker_shutdown_grace_seconds=5.0`, `session_cleanup_grace_seconds=5.0`, `request_timeout_seconds=30.0`.)*

### 5.7 Application Shutdown & Detached Native-Thread Lifecycle

Python cannot forcibly terminate a worker thread blocked inside native OpenCV, Pillow, or zlib execution via `asyncio` cancellation. Phase 8 keeps the single existing `JobManager` worker pool and defines an explicit fail-closed shutdown lifecycle grounded in `backend/app/main.py:L38–50`, `api/sessions.py:L113–120`, `job_manager.py:L250–298`, and `session_manager.py:L933–952`:

#### Mandatory Native-Callable Completion & Detached-Holder Contract (`P8-RV-08`)
- **Distinction between asyncio wrapper and executor callable (mandatory):**
  1. **Asyncio wrapper (`thread_task` / `Future`):** Represents the coroutine awaiting `asyncio.to_thread(...)`. Cancelling the wrapper (or using `asyncio.shield()`) does **NOT** prove the underlying native callable exited; `thread_task.done()` can become `True` (`CANCELLED`) while OpenCV/Pillow/zlib code is still running in the default `ThreadPoolExecutor`.
  2. **Executor callable (`CallableCompletionToken`):** A per-operation object holding `exited = threading.Event()` wrapped directly around the callable dispatched to `asyncio.to_thread`:
     ```python
     try:
         return fn()
     finally:
         token.exited.set()  # fires ONLY when fn() returns or raises past cleanup
     ```
- **Existing code gap identified (`api/sessions.py:L113–120`):** The current `_release_after_thread()` helper runs `release_operation()` inside an unguarded `finally:` after `except BaseException: pass` — meaning holder cancellation while the native callable still executes releases `active_ops` **prematurely**.
- **Required Phase 8 holder rules (zero new worker pool, zero new deps):**
  1. Ownership (`active_ops`, `active_batch_id`, `active_export_refs`) may be released **strictly when `token.exited.is_set()` is `True`** — never based solely on `thread_task.done()`, `asyncio.shield()`, caller cancellation, or shutdown grace expiry.
  2. Inside the callable's `finally` (immediately after `token.exited.set()`), schedule a single wake-up onto the owning event loop via `loop.call_soon_threadsafe(...)` guarded against `RuntimeError` if the loop is already closed. While the loop is live, the detached holder executes lease/claim release **only** after observing `token.exited.is_set()`; if cancelled while `not token.exited.is_set()`, it MUST NOT release ownership.
  3. Never use `asyncio.wait_for()` on `app.state.detached_thread_tasks` during shutdown (it cancels pending tasks); use `asyncio.wait(pending_holders, timeout=settings.worker_shutdown_grace_seconds)` so grace expiry leaves pending holder tasks **uncancelled**.
  4. **Event-loop shutdown limitation:** If the event loop closes while a callable is still executing (`not token.exited.is_set()`), `call_soon_threadsafe` catches `RuntimeError` safely without crashing or prematurely releasing ownership while the app was live; `cleanup_all()` has already skipped the session (`active_ops > 0`), and the default executor drains naturally (or terminates atomically on hard OS exit).

#### Explicit Nine-Step Shutdown Sequence
1. **Stop accepting new work:** `job_manager.stop()` sets `_accepting = False` (rejecting new `API-15`/retry submissions with `503 job_queue_unavailable`), ASGI shutdown stops accepting new HTTP export requests, and `begin_session_close()` blocks new operations on closing sessions (`409 session_closing`).
2. **Signal cancellation:** `job_manager.stop()` cancels queued jobs as `cancelled` and sets `CancellationToken` + `JobStatus.CANCELLING` on running batch jobs; lifespan shutdown calls `coordinator.request_cancel()` on every entry in `app.state.active_export_coordinators` so exports still in `RUNNING` commit `CANCELLING` (while any export already in `PUBLISHING`/`FS_PUBLISHED` resolves deterministically per §4.5).
3. **Allow native operations to unwind naturally:** No unsafe thread killing or forced interruption is attempted; in-flight callables unwind through their `finally` blocks (unlinking `.tmp_*` before setting `token.exited`).
4. **Keep holder tasks and ownership leases alive:** Detached holder tasks in `app.state.detached_thread_tasks` remain uncancelled and continue holding `active_ops`, `active_batch_id`, and `active_export_refs` until `token.exited.is_set()` confirms callable exit.
5. **Bounded wait using existing configuration:** Existing `main.py:L46–49` awaits `asyncio.gather(*list(detached_thread_tasks), return_exceptions=True)` unboundedly. During Phase 8 Stage 2, replace that unbounded gather with `done, pending = await asyncio.wait(pending_holders, timeout=settings.worker_shutdown_grace_seconds)` (reusing existing `worker_shutdown_grace_seconds = 5.0`; `session_cleanup_grace_seconds = 5.0` remains unchanged for per-session `DELETE /sessions/{sid}`). No second worker pool or new config option is added.
6. **Handle grace-period expiry without premature release:** Shutdown timeout MUST NOT be interpreted as proof that native work has stopped. If `pending` is non-empty when `5.0 s` expires (or any `token.exited` remains unset), **do NOT** cancel pending holders, **do NOT** remove them from `app.state.detached_thread_tasks`, and **do NOT** clear `active_ops`, `active_batch_id`, or `active_export_refs`.
7. **Account for event-loop and default-executor shutdown:** `asyncio.to_thread()` dispatches work onto the event loop's default `ThreadPoolExecutor` (no separate pool). When `lifespan` exits with `pending` callables still running, uvicorn/asyncio subsequently cancels remaining event-loop tasks (which MUST **not** release leases because `token.exited.is_set()` is `False`) and invokes `loop.shutdown_default_executor()`. In Python `3.13`, default-executor shutdown waits for running executor threads to complete unless the OS/host forces process termination (`SIGKILL`/hard exit), which terminates the loop and running executor threads atomically. Because step 8 skips still-active session directories **before** `lifespan` returns, no in-process cleanup can race with or delete files still accessed by those executor threads.
8. **Perform session cleanup only when safe:** Call `session_manager.stop()` (`cleanup_all()`). Existing `session_manager.py:L937` skips every session with `active_ops > 0`, ensuring files/directories still potentially accessed by active callables are never deleted, overwritten, or reused (`DELETE /sessions/{sid}` likewise returns `HTTP 409 session_cleanup_pending`).
9. **Report incomplete shutdown explicitly (fail-closed):** If `pending` is non-empty or any session was skipped during `cleanup_all()`, set `app.state.incomplete_shutdown = True` (recording opaque `pending_holder_count`, skipped `session_id`s, and pending `active_ops` counts — zero PII/filenames), emit a structured `ERROR`/`WARNING` log, retain ownership state until actual completion or OS exit, and **never** falsely report clean shutdown or completed cleanup.

---

## 6. Frontend Architecture

Preserves React 19, TypeScript strict (`erasableSyntaxOnly: true`), Vite, Tailwind CSS 4, and zero new npm packages.

### 6.1 `MultiPageContext` (`frontend/src/contexts/MultiPageContext.tsx`)
Mounted inside `SessionProvider` in `App.tsx`. Does **NOT** duplicate `SessionContext` (`sessionId`, `ensureSession`, `resetSession`, `closeSession`, expiry lifecycle).
- **State:** `pages: PageResponse[]`, `batches: BatchSummaryResponse[]`, `activeBatch: BatchStatusResponse | null`, `uploadQueue: UploadQueueItem[]`, `selectedPageIds: string[]`, `pendingEditImageId: string | null`, `isLoadingPages: boolean`, `error: UserErrorMessage | null`.
- **Lifecycle safety:** Subscribes to `SessionContext` (`sessionId`, `status`); on `expired`/`idle`/changed `sessionId`, aborts all active polling/upload `AbortController`s, increments context `epochRef`, clears stale arrays/maps, and ignores delayed responses from obsolete epochs.
- **Actions:** `uploadFiles(files)` (single `POST .../images/batch` request per chunk of `<= 20` files with client pre-validation), `submitBatch(...)`, `cancelBatch(batchId)`, `retryBatch(batchId, imageIds?)`, `refreshPages()`, `addPages(...)`, `insertPages(idx, ids)`, `reorderPages(pageOrder)` (optimistic + rollback on error), `removePages(pageIds)` (with single-step undo snapshot of previous order/metadata where image still exists!), `replacePage(pageId, imageId)`, `rotatePages(pageIds, deltaDeg)`, `markItemReviewed(imageId)` (updates local metadata after `F61` edit).

### 6.2 Component Responsibilities & Adaptive Polling

| Component / Hook | Responsibilities | Key Edge / Failure States |
| :--- | :--- | :--- |
| `BatchDropZone.tsx` | Multi-file picker (`multiple`, `IMAGE_ACCEPT_ATTRIBUTE` for `JPEG/PNG/WEBP`), drag-and-drop, camera trigger button, per-file inline validation & upload status chips (`validating`, `uploading`, `uploaded`, `rejected`) with Dismiss & retry for network errors. | `> 20` files split hint or reject; invalid BMP/TIFF/oversized/empty files isolated inline without blocking valid files; disabled during session close. |
| `useCameraCapture.ts` + `CameraCaptureModal.tsx` | Checks `window.isSecureContext` & `navigator.mediaDevices?.getUserMedia`; requests camera (`facingMode: 'environment'` default); enumerates/switches cameras; draws snapshot to `<canvas>` → `toBlob('image/jpeg', 0.92)` → `File` → `validateImageFile()` → `POST .../images` (`API-04`). Guarantees `stream.getTracks().forEach(t => t.stop())` in `finally`/close/unmount. | Permission denied, no device found, device in use, insecure LAN HTTP origin, `toBlob` failure — clear fallback directing user to file upload (`F04`). |
| `BatchQueuePanel.tsx` | Submits batches with shared scan/enhancement config (reusing Phase 7 parameter bounds constants); renders per-item thumbnails, statuses (`queued`, `processing`, `completed`, `needs_review`, `failed`, `cancelled`), provisional/clipped warning badges, Cancel Batch, Retry Failed, Edit in Scanner (`F61`), Add to Pages. **Adaptive polling:** `1000 ms` while `processing`/`cancelling`, `2000 ms` after `10 s` unchanged progress or `queued`, exponential backoff honoring `Retry-After` on `429` (up to `15 s`), stops immediately on terminal state / tab hidden pause + resume / unmount. | `429` backoff banner, `409` item busy indicator, server restart `404` recovery notice, empty queue state. |
| `PageOrganizer.tsx` | Scrollable thumbnail strip **plus** toggleable expandable grid overview (`F68`, lazy `<img loading="lazy">` fetching `variant=thumbnail&rot=<deg>&rev=<state_revision>`), page numbers, orientation badge, review badge, multi-select checkboxes, HTML5/pointer drag-and-drop reorder **plus** accessible `Move Up`/`Move Down` buttons (`F65`), Rotate `−90°`/`+90°`/`180°` single & multi-select (`F67`), Append/Insert (`F69`), Replace (`F70`), Remove with confirmation & undo (`F66`). | Empty stack, `100`-page cap warning, rollback toast if `PUT /pages` fails, `409` locked page disable + message. |
| `ProcessingDashboard.tsx` | **Phase 8 scope only:** Summary counters (Total Pages, Active/Queued, Completed, Needs Review, Failed), overall progress bar (`F59`, `F86`), active batch status badge, Cancel/Retry shortcuts, quick-jump buttons to `needs_review` / `failed` items. **No** Phase 9 quality/classification badges. | Zero items empty state, provisional detector disclaimer banner (`is_provisional=True`). |
| `MultiPageExportPanel.tsx` | Format (`pdf`, `zip`), ZIP member format (`jpeg`, `png`, `pdf`), source (`Selected pages` / `All pages` / `Completed batch items`), quality tier (`Compact=60`, `Balanced=82`, `Archival=95`) + custom `10..100` slider (`F76`), DPI (`150`, `200`, `300`), paper size (`Original`, `Auto`, `A4`, `Letter`, `ID Card`), fit mode (`contain`, `cover`, `stretch`) (`F77`), compression (`PNG 0..9`, PDF `jpeg \| flate`) (`F78`), naming prefix/pattern (`prefix`, `date`, `page_index`) + live sanitized preview (`F79`), review-needed & skipped-items warnings (`F62`), progress notice (`120 s` backend timeout; `130 s` client timeout), download link (`F81`). | `422 no_completed_pages`, `422 ocr_not_available`, `413 export_too_large`, `409 image_processing` / `export_in_progress`, `504` / `client_timeout` (no partial file published; keep page stack; suggest fewer pages, `150 DPI`, or `Compact`). |
| `F61` Handoff (`ScannerWorkspace.tsx`) | When navigated via `/?imageId=<uuid>&from=batch`, hydrates image metadata & saved corners/params from `MultiPageContext` (re-fetching `GET .../pages` or `GET .../batches/{bid}` if needed). Saves edits via existing `PUT /corners`, `POST /scan`, `POST /enhance` **for that image only**; refreshes `thumbnail` cache-buster (`rev=state_revision`); shows `Back to Batch / Pages` bar + page index (`Page X of N`). | `409 image_processing` banner if locked; `404` if image removed; zero changes to default `/` single-scan flow. |
| `F89` Shortcuts | Wire `[` / `]` (and `Alt+ArrowLeft` / `Alt+ArrowRight`) for `Prev Page` / `Next Page` when editing from a multi-page stack, strictly ignoring keystrokes inside `<input>`, `<textarea>`, `<select>`, `[contentEditable]`, or modal dialogs/buttons where navigation conflicts. Update `ShortcutGuideModal.tsx`. | No-op when `pages.length <= 1` or on `/` single-scan mode. |

---

## 7. Complete API Contract Specifications

All endpoints share the existing `ErrorResponse` envelope (`{"error": {"code", "message", "correlation_id", "details?"}}`), UUIDv4 path/body validation, `extra="forbid"`, strict non-bool/finite numeric validators, `SecurityMiddleware` Host/Origin/CSRF/rate-limit enforcement, `get_current_principal` + session ownership checks (`403` on mismatch in authenticated/remote modes; `404` on cross-session resource IDs), and `Cache-Control: no-store` on binary responses.

### 7.1 `API-04b` — Multi-File Upload (`D1`, `F02`)
- **Method & URL:** `POST /api/v1/sessions/{session_id}/images/batch`
- **Auth/Session:** Active session + `AuthPrincipal` + ownership check (`acquire_operation`).
- **Request:** `multipart/form-data`, repeated field `files` (`1..20` parts; max `25 MiB`/file; max `150 MiB` total payload + `2 MiB` multipart overhead).
- **Response (`200 OK`):**
```json
{
  "total": 2,
  "succeeded_count": 1,
  "failed_count": 1,
  "results": [
    {
      "index": 0,
      "status": "succeeded",
      "image": {
        "image_id": "550e8400-e29b-41d4-a716-446655440000",
        "width": 1440,
        "height": 1080,
        "format": "PNG",
        "preview_url": "/api/v1/sessions/<sid>/images/<iid>"
      }
    },
    {
      "index": 1,
      "status": "failed",
      "error": {
        "code": "unsupported_format",
        "message": "Unsupported or invalid image file signature.",
        "correlation_id": "<cid>"
      }
    }
  ]
}
```
- **Validation & Rules:** Per-file `read_upload_bounded` + `validate_and_normalize_image` (`JPEG`/`PNG`/`WEBP` only, magic bytes, ext match, `40 MP`, `12000×12000`, EXIF normalize). Invalid files rejected without `image_id`.
- **Errors & Status Codes:** `400` (`invalid_host`/`bad_request`), `404` (`session_not_found`/`session_expired`), `409` (`session_closing`), `413` (`payload_too_large` request-level), `422` (`empty_batch_upload`, `batch_upload_limit_exceeded`, `invalid_session_id`), `429` (`rate_limited`), `500` (`internal_error`), `503` (`server_busy`), `504` (`upload_timeout`). Item-level errors surface inside `results[i].error` with `200 OK`.
- **Concurrency:** Single `active_ops` lease; sequential per-file processing; each file registered under `session.state_lock`.
- **Backward Compatibility:** New route; `POST /sessions/{sid}/images` (`API-04`, single `file`, `201`) untouched.
- **Tests:** Mixed valid/invalid, empty/over-cap, total-bytes cap, traversal names, EXIF normalize, rate-limit compatibility, session-delete isolation.

### 7.2 `API-05` (Extended) — Thumbnail Variant (`F68`, `F67`)
- **Method & URL:** `GET /api/v1/sessions/{session_id}/images/{image_id}?variant=thumbnail&rot=0`
- **Auth/Session:** Active session + `AuthPrincipal` + ownership check (`_LeaseReleasingFileResponse`).
- **Validation:** `variant` adds `"thumbnail"`; `rot` optional int strictly in `{0, 90, 180, 270}` (default `0`). Generates & caches `work/<image_id>/thumbnail.jpg` (`max_dim=320`, `quality=78`, source = `enhanced_preview` → `warped_preview` → `original`) lazily on first miss; applies `rot` in-memory via `rotate_orthogonal`.
- **Response:** `200 image/jpeg` (`Cache-Control: no-store`).
- **Errors:** `400`, `404`, `422` (`invalid variant` / `invalid rot`), `429`, `500`.
- **Concurrency:** Lease held through streaming; thumbnail generation runs in worker thread under lease and commits atomically via `atomic_write_bytes`.
- **Backward Compatibility:** All 5 existing variants and default `original` unchanged.
- **Tests:** Lazy generation, rotation dimension swap, invalid `rot` `422`, cache invalidation on rescan/enhance.

### 7.3 `API-15` / `API-16` / `API-17` / `API-15b` — Batch Processing
Common **Auth/Session:** Active session + `AuthPrincipal` + ownership check.

#### `API-15` — Create Batch (`POST /api/v1/sessions/{sid}/batches`)
- **Request:**
```json
{
  "image_ids": ["<uuid-1>", "<uuid-2>"],
  "scan_config": { "trim_margin_px": 0, "rotation_deg": 0.0, "auto_align": false, "aspect_mode": "auto" },
  "enhance_config": { "mode": "colour", "brightness": 0.0, "contrast": 1.0, "sharpen": 0.0, "clahe": false, "shadow": false, "denoise": 0.0 },
  "add_to_pages": true,
  "preset_name": "Clean Colour"
}
```
- **Response (`202 Accepted`):**
```json
{
  "batch_id": "<uuid4>",
  "job_id": "<uuid4>",
  "status": "queued",
  "total_items": 2,
  "created_at": "2026-12-27T10:00:00Z"
}
```
- **Validation:** `1 <= len(image_ids) <= max_batch_items (100)`; no duplicate `image_ids` (`422 duplicate_batch_image`); all exist in session (`404 image_not_found`); `scan_config` & `enhance_config` validated once upfront (`422`); none actively claimed (`409 image_processing`); `active_batches < max_active_batches_per_session (2)` & `JobManager` queue not full (`429`).
- **Errors:** `400`, `404`, `409` (`image_processing`, `session_closing`), `422`, `429` (`batch_capacity_exceeded`, `job_queue_full`, `rate_limited`), `500`, `503` (`job_queue_unavailable`).
- **Concurrency:** Atomic claim under `session.state_lock`; `submit_job` called while holding `use_session()` lease.
- **Backward Compatibility:** New endpoint; existing `/jobs` untouched.
- **Tests:** Valid submit, `422` bad preset/dupes/over-cap, `404` foreign image, `409` double-submit, `429` queue/session saturation.

#### `API-16` — List & Retrieve Batch Status (`GET /api/v1/sessions/{sid}/batches` & `/{batch_id}`)
- **Response (`200 OK`):**
```json
{
  "batch_id": "<uuid4>",
  "job_id": "<uuid4>",
  "status": "completed_with_errors",
  "is_provisional": true,
  "preset_name": "Clean Colour",
  "retried_from_batch_id": null,
  "progress": {
    "total_items": 2,
    "queued_count": 0,
    "processing_count": 0,
    "completed_count": 1,
    "needs_review_count": 0,
    "failed_count": 1,
    "cancelled_count": 0,
    "percent": 100.0
  },
  "items": [
    {
      "image_id": "<uuid-1>",
      "order_index": 0,
      "status": "completed",
      "auto_detected": true,
      "confidence": 0.91,
      "is_clipped": false,
      "needs_manual_review": false,
      "is_provisional": true,
      "error_code": null,
      "error_message": null,
      "timings_ms": { "detect_ms": 19.2, "warp_ms": 32.1, "enhance_ms": 48.0, "total_ms": 112.4 }
    },
    {
      "image_id": "<uuid-2>",
      "order_index": 1,
      "status": "failed",
      "auto_detected": null,
      "confidence": null,
      "is_clipped": false,
      "needs_manual_review": false,
      "is_provisional": true,
      "error_code": "singular_homography",
      "error_message": "The document boundary could not be rectified into a flat page.",
      "timings_ms": null
    }
  ],
  "created_at": "2026-12-27T10:00:00Z",
  "updated_at": "2026-12-27T10:00:02Z"
}
```
- **Validation & Concurrency:** Non-blocking atomic snapshot read under `session.state_lock` (`touch=False` avoids spurious TTL extension during background polling!). Errors: `400`, `404` (`session_not_found`, `batch_not_found`), `422` (`invalid_batch_id`), `429`, `500`.
- **Tests:** Progress increments, terminal states, `needs_review` mapping, cross-session `404`, non-blocking while worker active.

#### `API-17` — Cancel Batch (`POST /api/v1/sessions/{sid}/batches/{batch_id}/cancel`)
- **Response (`200 OK`):** `{ "batch_id": "<uuid4>", "status": "cancelling" | "cancelled" }`.
- **Validation & Errors:** `400`, `404`, `409` (`batch_already_terminal`), `422`, `429`, `500`.
- **Concurrency:** Signals `JobManager.cancel_job` / `CancellationToken`; NEVER releases `active_batch_id` on an actively running worker thread until thread exits.
- **Tests:** Cancel queued (immediate `cancelled`), cancel running (finishes current item, halts queued items, releases claims), double-cancel `409`.

#### `API-15b` — Retry Failed/Cancelled Items (`POST /api/v1/sessions/{sid}/batches/{batch_id}/retry`)
- **Request:** `{ "image_ids": null }` *(optional subset; `null` selects all `failed`/`cancelled` items)*.
- **Response (`202 Accepted`):** `{ "batch_id": "<new-uuid4>", "job_id": "<new-uuid4>", "status": "queued", "total_items": 1, "retried_from_batch_id": "<old-uuid4>" }`.
- **Errors:** `400`, `404`, `409` (`batch_not_terminal`, `image_processing`), `422` (`no_retryable_items`, `invalid_retry_items`), `429`, `500`, `503`.
- **Tests:** Retry failed-only, reject already-completed explicit item (`422`), reject active source batch (`409`), source batch remains unchanged.

### 7.4 `API-18` — Multi-Page Management (`GET` / `PUT /api/v1/sessions/{sid}/pages`)
- **`GET` Response (`200 OK`):** `{ "pages": [PageResponse], "total_pages": N, "max_pages": 100 }`, where `PageResponse` embeds `page_id`, `image_id`, `order_index`, `rotation_deg`, `width`, `height`, `warped_width`, `warped_height`, `has_warped`, `has_enhanced`, `auto_detected`, `auto_detected_corners`, `manual_corners`, `detection_confidence`, `is_clipped`, `needs_manual_review`, `is_provisional`, `state_revision`, `active_batch_id`, `thumbnail_url`, `created_at`, `updated_at` *(enables `F61` edit-handoff hydration without an extra metadata endpoint!)*.
- **`PUT` Discriminated Request (`action` field):**
  - `{"action": "add", "image_ids": ["<uuid>"], "insert_index": null}` *(`insert_index` validated in `[0..len(pages)]`, `null` appends; rejects duplicate `image_id`s within the same request payload with `422 duplicate_image_id`; skips/rejects an `image_id` already present in `pages` with `422 duplicate_page_image` so each session image maps to at most one page; enforces `len(pages) + len(image_ids) <= max_pages_per_document (100)`)*.
  - `{"action": "remove", "page_ids": ["<uuid>"]}` *(re-indexes `0..N-1`; empty stack allowed)*.
  - `{"action": "reorder", "page_order": ["<uuid>", ...]}` *(strict permutation of current `page_id` set; dupes/missing/unknown → `422 invalid_page_order`)*.
  - `{"action": "replace", "page_id": "<uuid>", "image_id": "<uuid>", "preserve_rotation": false}` *(keeps `page_id` & `order_index`; `409` if old or new image is locked)*.
  - `{"action": "rotate", "page_ids": ["<uuid>"], "delta_deg": 90}` *(strict int in `{-270,-180,-90,90,180,270}`, normalized mod 360)*.
- **Response (`200 OK`):** `{ "pages": [PageResponse], "total_pages": N }`.
- **Errors:** `400`, `404` (`session_not_found`, `page_not_found`, `image_not_found`), `409` (`image_processing`, `export_in_progress`, `session_closing`), `422` (`page_limit_exceeded`, `invalid_page_order`, `invalid_rotation`, `duplicate_page_id`), `429`, `500`.
- **Concurrency:** Atomic copy → persist `state.json` → commit under `session.state_lock`.
- **Tests:** All 5 actions, invalid permutation/delta/cap `422`, `409` locked replace, persistence rollback on simulated write failure, cross-session `404`.

### 7.5 `API-19` (Extended) — Backward-Compatible Single, Multi-Page PDF & ZIP Export (`D4`, `D5`, `D8`)
- **Method & URL:** `POST /api/v1/sessions/{session_id}/export`
- **Mutually Exclusive Modes (strict Pydantic `@model_validator`):**
  - **Mode A — V1 Single-Image (UNCHANGED per D5):**
    `{ "image_id": "<uuid>", "format": "jpeg"|"png"|"pdf", "quality": 90, "pdf_page_size": "auto"|"a4"|"letter", "filename": null }` → routes to unchanged `encoder.py:export_document()`.
  - **Mode B — V3 Multi-Page / Batch Bundle (NEW):**
```json
{
  "page_ids": ["<p1>", "<p2>"],
  "batch_id": null,
  "format": "pdf",
  "item_format": "jpeg",
  "quality": null,
  "quality_tier": "balanced",
  "dpi": 200,
  "pdf_page_size": "a4",
  "fit_mode": "contain",
  "compression": "jpeg",
  "png_compress_level": 6,
  "filename": "quarterly_receipts",
  "naming_pattern": "{prefix}_{index:03d}"
}
```
- **Validation Rules:**
  - Exactly one of `image_id`, `page_ids`, `batch_id` must be supplied (`422` if 0 or >1 supplied).
  - `format == "searchable_pdf"` → **`HTTP 422`**, `error.code = "ocr_not_available"`, `message = "Searchable PDF export requires OCR (Phase 10), which is not available."` (no OCR code added!).
  - `format` in V3 mode: `"pdf" | "zip"` (`"jpeg"`/`"png"` rejected with `422` in multi-page mode).
  - `quality_tier`: `"compact"` (`60`), `"balanced"` (`82`), `"archival"` (`95`); explicit `quality` (`10..100`) overrides tier; strict non-bool int checks.
  - `dpi`: `150 | 200 | 300` (default `150`). `pdf_page_size`: `original | auto | a4 | letter | id_card`. `fit_mode`: `contain | cover | stretch`. `compression`: `jpeg | flate` (for PDF). `png_compress_level`: `0..9`.
  - `naming_pattern` allowlist tokens: `{prefix}`, `{date}` (`YYYYMMDD`), `{index}` / `{index:03d}` only (reject arbitrary Python format strings / attribute access to prevent format-string injection!).
  - Zero eligible completed pages → `422 no_completed_pages`.
- **Response (`201 Created`):**
```json
{
  "export_id": "<uuid4>",
  "download_url": "/api/v1/sessions/<sid>/exports/<eid>",
  "filename": "quarterly_receipts.pdf",
  "format": "pdf",
  "size_bytes": 482190,
  "page_count": 2,
  "skipped_items": []
}
```
*(In V1 Mode A, `page_count` defaults to `1` and `skipped_items` is omitted/empty for compatibility.)*
- **Errors & Status Codes:** `400`, `404`, `409` (`scan_required`, `image_processing`, `export_in_progress`, `session_closing`), `413` (`export_too_large`), `422` (`ocr_not_available`, `no_completed_pages`, `invalid_naming_pattern`, validation errors), `429`, `500`, `503`, `504` (`request_timeout` — returned strictly when cancellation won via `cancel_accepted` → `CANCELLED`; see §4.5).
- **Concurrency:** Snapshot + `active_export_refs` claim under `state_lock`; streaming write outside locks; `ExportOutcomeCoordinator` separates `PUBLISHING` (attempting `os.replace()`), `FS_PUBLISHED` (renamed, unregistered), `COMMITTED` (registered in `session.exports` — immutable, never deleted on uncertain client receipt), `ROLLING_BACK` → `ROLLED_BACK`, `CANCELLED`, and `FAILED` (§4.5); `active_export_refs` and session lease released strictly after `CallableCompletionToken.exited` confirms callable exit (§5.7).
- **Backward Compatibility:** Existing Mode A clients & `test_export.py` unaffected.
- **Tests:** V1 regression (`jpeg/png/pdf`), mixed PDF orientations/sizes/DPI/alpha/16-bit, raster non-upsampling vs. PDF placement scaling & effective DPI, ZIP collision dedupe/`.zip` strip, `searchable_pdf` `422 ocr_not_available`, concurrent edit blocked `409 export_in_progress`, finalized export survives source `DELETE /images/{id}`, `ExportOutcomeCoordinator` race tests (`cancel_accepted` → `CANCELLED`/`504`; `publication_in_progress` during timeout resolves to `201` on `COMMITTED` or `500` on `ROLLED_BACK`/`FAILED`; registration failure rolls back `FS_PUBLISHED` → `ROLLED_BACK` leaving no orphan or stale success; post-`COMMITTED` uncertain delivery retains valid registered export under session lifecycle), interrupted write cleanup.

---

## 8. Six-Stage Implementation Plan

### Stage 1 — Backend Foundations & `API-18` Pages
*(Explicitly excludes `batch_service.py`, `JobManager` worker dispatch, and `API-15–17` routes.)*
- **Objective:** Satisfy `ENV-P7-01`, fix `SessionManager` lock contention (G1), introduce multi-page/batch data models, atomic `state.json`, lazy thumbnails, `409` ownership guards, `API-04b` multi-upload, and `API-18` pages.
- **Dependencies:** Explicit user authorization + **D10 `ENV-P7-01` entry gate PASSED**.
- **Files:**
  - *Create:* `backend/app/api/pages.py`, `backend/tests/test_pages_api.py`, `backend/tests/test_batch_upload.py`
  - *Modify:* `backend/app/core/config.py`, `backend/app/services/session_manager.py`, `backend/app/scanner/homography.py` (expose `rotate_orthogonal`), `backend/app/models/schemas.py`, `backend/app/api/sessions.py` (`images/batch`, `thumbnail`), `backend/app/api/scanning.py` (`409` lock checks only), `backend/app/api/router.py`
- **Public Interfaces:** `POST .../images/batch`, `GET .../images/{iid}?variant=thumbnail&rot=`, `GET/PUT .../pages`, `rotate_orthogonal()`.
- **Sequence:** (1) Verify `ENV-P7-01`; (2) add config bounds (§5.6); (3) introduce `state_lock` & move I/O off `_lock`; (4) add `PageRecord`, `BatchRecord`, `BatchItemRecord`, extended `StoredImageRecord`/`StoredExportRecord`, atomic `state.json` writer; (5) add `409` checks & `delete_image` page-unlink; (6) implement `API-18` & `rotate_orthogonal` & lazy `thumbnail`; (7) implement `API-04b` sequential multi-upload.
- **Unit & Integration Tests:** Lock-order/no-global-I/O test (`SessionManager._lock` unblocked during simulated slow artifact write), all 5 `PUT /pages` actions, `state.json` rollback on write failure, `409` guard via simulated `active_batch_id`, `thumbnail` lazy gen + `rot`, `API-04b` partial validation & caps, full `164` backend regression.
- **Failure Scenarios:** Disk-full on `state.json` (in-memory rolled back), corrupt file in `images/batch` (isolated), cross-session `page_id`/`image_id` (`404`), `101st` page (`422`), `delete_image` while locked (`409`).
- **Security:** `JPEG`/`PNG`/`WEBP` magic checks (D6), streaming byte caps, owner-ACL confinement, log redaction.
- **Acceptance & Exit Conditions:** All Stage 1 + `164` existing backend tests, `ruff check`, `ruff format --check`, and `ENV-P7-01` check pass with zero new deps.
- **Stage 1 Formal Closure Status (`2026-12-27`):** **`CLOSED`** — Final Verdict: **`PASS WITH MINOR FINDINGS`** *(reconciled during formal Phase 8 closure on `2026-12-28` from established session provenance; no separate Stage 1 report file exists under `Documentation/Phase8/`).*
  - **Entry Gate (`ENV-P7-01`):** Verified `PASS` on isolated `backend\.venv\Scripts\python.exe -I` (`Python 3.13.15`, `numpy==2.2.6`, `opencv-python-headless==5.0.0.93`, synthetic CV smoke test PASS, `pip check` clean).
  - **Independent Review Corrections Resolved:** Initial review (`REQUIRES CORRECTIONS`) identified three findings — Finding 1 (Medium: async cancellation releasing `state_lock` during `asyncio.to_thread()` persistence), Finding 2 (Medium: thumbnail invalidation ordering & stale `commit_thumbnail_artifact() == False` responses), and Finding 3 (Low: batch-upload timeout test coverage) — all corrected and verified prior to closure.
  - **Prior Verification Evidence *(recorded prior to Stage 2; not rerun during docs-only closure)*:** Targeted `test_pages_api.py` + `test_batch_upload.py` `25 passed, 1 warning`; full backend `189 passed, 1 warning`; `ruff check` PASS; `ruff format --check` `46 files already formatted`; `pip check` clean.
  - **Retained Minor/Informational Notes:** Timed-out `atomic_write_bytes` in `upload_images_batch` leaves no `StoredImageRecord` and cleans up on session deletion; pre-existing UTF-8 BOM in `backend/requirements.txt`; pre-existing `StarletteDeprecationWarning`.
  - **Closure Confirmation:** Explicitly closed by the project owner prior to Stage 2 authorization (`2026-12-27`, verdict `PASS WITH MINOR FINDINGS`).

### Stage 2 — Batch Service & `API-15–17` (`JobManager` Integration)
- **Objective:** Implement fault-isolated, cancellable, retryable batch scanning on top of existing `JobManager`.
- **Dependencies:** Stage 1 complete.
- **Files:**
  - *Create:* `backend/app/services/batch_service.py`, `backend/app/api/batches.py`, `backend/tests/test_batch_api.py`
  - *Modify:* `backend/app/api/scanning.py` (extract pure helper `process_single_image_pipeline` shared with `batch_service.py`, zero behavior change to `API-07–10`), `backend/app/api/sessions.py` (add `CallableCompletionToken` and gate `_release_after_thread()` strictly on `token.exited.is_set()`, per §5.7), `backend/app/main.py` (track `active_export_coordinators` & `incomplete_shutdown`; replace unbounded `detached_thread_tasks` gather with `asyncio.wait(..., timeout=settings.worker_shutdown_grace_seconds)` per §5.7), `backend/app/models/schemas.py`, `backend/app/api/router.py`
- **Public Interfaces:** `API-15` (`POST .../batches`), `API-16` (`GET .../batches`, `/{bid}`), `API-17` (`POST .../cancel`), `API-15b` (`POST .../retry`).
- **Sequence:** (1) Extract `process_single_image_pipeline` (reusing unchanged `detection/` & `enhancement/pipeline.py` per D7); (2) implement `batch_service.py` with `JobManager.submit_job(..., timeout_seconds=settings.batch_job_timeout_seconds)`, sequential item loop, per-item `30 s` timeout + `CallableCompletionToken.exited`-guarded detached holder cleanup (§5.7), `del` buffer release, `needs_review` classification, `add_to_pages` append; (3) harden `_release_after_thread()` with `CallableCompletionToken` and `main.py` shutdown drain with `asyncio.wait(..., timeout=worker_shutdown_grace_seconds)` + `incomplete_shutdown` state; (4) wire `api/batches.py` + `router.py`.
- **Unit & Integration Tests:** 10-item mixed-orientation/preset batch, 9 valid + 1 corrupt (`completed_with_errors`), cancel queued & cancel mid-run (ownership held until callable signals `token.exited`), retry failed-only vs `422` on completed, `409` edit/delete during active batch, `429` queue/session caps, `DELETE /sessions/{sid}` drains active batch cleanly, cancelling asyncio wrapper `thread_task` while native callable stays blocked does NOT release `active_ops` until `token.exited.is_set()`, bounded shutdown drain via `asyncio.wait` records `incomplete_shutdown` and skips active session dir on grace overrun (§5.7).
- **Failure Scenarios:** Per-item decode/homography/timeout error, mid-batch session deletion, simulated `JobManager` timeout while thread is busy, duplicate submit claim race.
- **Security:** Session ownership on every `/batches` route, sanitized error strings only, `is_provisional=True` preserved.
- **Stage 2 Formal Closure Status (`2026-12-27`):** **`CLOSED`** — *(reconciled during formal Phase 8 closure on `2026-12-28` from established closure evidence: explicitly confirmed closed by the project owner in Stage 3 authorization on `2026-12-27` and consistently recorded as closed in Stages 3–6 closure entries. Note: no separate standalone Stage 2 closure prompt/verdict string was issued outside the implementation report's proposed `PASS WITH MINOR FINDINGS` and the Stage 3 authorization confirmation; no separate Stage 2 report file exists under `Documentation/Phase8/`.)* Stage 2 verification on `backend\.venv\Scripts\python.exe` (`3.13.15`, *prior-run evidence, not rerun during docs-only closure*): `test_batch_api.py` `15 passed, 1 warning` (post-format), full backend regression `204 passed, 1 warning` (exit `0`, executed prior to formatting-only import/wrap edits in `batch_service.py` and `test_batch_api.py`), `ruff check .` passed (exit `0`), `ruff format --check .` `49 files already formatted` (exit `0`), `pip check` clean (exit `0`), OpenAPI verified `5` batch ops & `4` unchanged `/jobs` ops (`23` total paths), live `uvicorn` `/api/v1/ready` returned `engines.classical_cv.state == "operational"`. Retained minor/informational notes: `main.py` inspects `session_manager._sessions` directly (outside Stage 2 scope), `app.state.active_export_coordinators` was pre-initialized for Stage 3 (subsequently consumed by Stage 3), and pre-existing `StarletteDeprecationWarning` / `requirements.txt` UTF-8 BOM.
- **Acceptance & Exit Conditions:** All Stage 2 + Stage 1 + Phase 4–7 backend tests, `ruff check`, `ruff format --check` pass.

### Stage 3 — Streaming PDF/ZIP Export & `API-19` Extension
- **Objective:** Deliver zero-dependency incremental PDF 1.4 & ZIP export with full PNG normalization, DPI/fit/no-raster-upsampling semantics (§4.6), snapshot isolation, timeout safety (§4.5), and V1 compatibility.
- **Dependencies:** Stage 1 complete (independent of Stage 2; `batch_id` resolution reads `BatchRecord` cleanly once Stage 2 lands).
- **Files:**
  - *Create:* `backend/app/export/pdf_writer.py`, `backend/app/export/zip_writer.py`, `backend/tests/test_multipage_export.py`
  - *Modify:* `backend/app/export/encoder.py` (`.zip` strip + shared `resolve_quality_tier` / `compute_export_dimensions`), `backend/app/export/__init__.py`, `backend/app/api/scanning.py` (extended `API-19`, `active_export_refs` claim/release, `ExportOutcomeCoordinator` synchronized cancel/publish state machine), `backend/app/models/schemas.py`
- **Public Interfaces:** Extended `POST .../export` (`API-19` Modes A & B), `write_multipage_pdf(...)`, `write_bulk_zip(...)`, `ExportOutcomeCoordinator`.
- **Sequence:** (1) Add `.zip` stripping & DPI/fit/no-raster-upsampling helpers; (2) implement `pdf_writer.py` (PNG normalization matrix, `DCTDecode`/`FlateDecode`, `MediaBox`, `cm` placement & `cover` clip, effective DPI calculation, `xref` 20-byte entries, `.tmp_*` finalize gated by `ExportOutcomeCoordinator.begin_publish()`); (3) implement `zip_writer.py` (`ZIP_STORED` for JPEG, `ZIP_DEFLATED` for PNG/PDF, `001_<stem>.<ext>` dedupe); (4) wire mutually exclusive `API-19` validation, `422 ocr_not_available`, `active_export_refs` guard, `ExportOutcomeCoordinator` (`PUBLISHING` / `FS_PUBLISHED` / `COMMITTED` / `ROLLING_BACK` / `ROLLED_BACK` / `CANCELLED` / `FAILED` + `app.state.active_export_coordinators` shutdown hook), `CallableCompletionToken.exited`-guarded holder task (§4.5, §5.7), and `ExportSnapshot` immutability.
- **Unit & Integration Tests:** Independent PDF 1.4 byte-offset `xref`/stream parser validation across RGB, Grayscale `L`, binary `1`, `RGBA`/`LA` (white composite), palette `P` + `tRNS`, `16-bit` PNG, mixed portrait/landscape, `a4`/`letter`/`id_card`/`auto`/`original`, `150/200/300` DPI, `contain`/`cover`/`stretch`, no-raster-upsampling + effective DPI check (`L-03` fixed on V3 path, placement scaling verified distinct from raster upsampling); ZIP extraction & collision dedupe; `searchable_pdf` `422`; `409 export_in_progress`; export survives subsequent source `DELETE`; deterministic `ExportOutcomeCoordinator` race tests (`cancel_accepted` → no `os.replace`/`register_export` + `CANCELLED`/`504`; `publication_in_progress` during timeout resolves to `COMMITTED`/`201` or `ROLLED_BACK`/`FAILED`/`500`; registration failure after `FS_PUBLISHED` rolls back to `ROLLED_BACK` with zero orphan or stale success; post-`COMMITTED` uncertain delivery retains registered export under session lifecycle); `active_export_refs` held until `token.exited.is_set()`; interrupted-write `.tmp_*` cleanup; unchanged `test_export.py`.
- **Failure Scenarios:** Disk-full/exception mid-PDF/ZIP, corrupt source PNG, `max_export_bytes` exceeded (`413`), unsafe naming pattern injection (`422`), zero completed items (`422`).
- **Security:** EXIF stripped, zero Zip-Slip, CRLF/reserved-name sanitization, strict naming-pattern allowlist, path confinement.
- **Stage 3 Formal Closure Status (2026-12-27):** **`CLOSED`** — Final Verdict: **`PASS WITH MINOR FINDINGS`** (Stages 1, 2, and 3 formally closed; **Stage 4 NOT started** and requires separate explicit authorization).
  - **Independent Review Scope:** Completed against the corrected source ZIP. Independently inspected source findings and implementation-reported verification results are distinguished explicitly below:
    - **`M-S3-01` — Publication lifecycle (Medium):** Corrected and independently verified (`ExportOutcomeCoordinator` latches `_handed_off`, atomically transitions via `hand_off_if_still_publishing()` / `try_claim_rollback()` / `release_outcome_wait()`, prevents shutdown `request_cancel()` from re-arming `_handler_awaiting_outcome`, and retains `active_export_refs` / `active_ops` until `CallableCompletionToken.exited`).
    - **`L-S3-02` — Windows reserved filenames (Low):** Corrected and independently verified (`sanitize_export_stem()` checks the component before the first dot, with trailing spaces trimmed, against `_WINDOWS_RESERVED_NAMES`).
    - **`L-S3-03` — Missing direct regression coverage for disconnect-check failure (Low — Test Coverage):** *Documented residual.* The `request.is_disconnected()` exception-handling path in `backend/app/api/scanning.py` releases handler ownership and attempts rollback when publication has reached `FS_PUBLISHED`. Independent source review found the implementation consistent with the intended ownership and rollback lifecycle; however, the supplied regression tests do not include a dedicated test where `request.is_disconnected()` itself raises after publication reaches `FS_PUBLISHED`. **Disposition:** Retained as a documented residual; no additional implementation required; do not reopen Stage 3 or introduce another correction cycle solely for this observation.
  - **Implementation-Reported Verification Results *(not independently rerun)*:**

    | Verification | Result |
    |---|---|
    | Targeted tests (`test_multipage_export.py` + `test_export.py`) | 26 passed, 1 warning |
    | Full backend regression suite | 219 passed, 1 warning |
    | Ruff check | Passed |
    | Ruff format check | 52 files already formatted |
    | `pip check` | No broken requirements |
    | OpenAPI | 23 paths |
    | Live readiness | HTTP 200; classical CV operational |

  - **Protected Boundaries Preserved:** `BLK-P6-01 = OPEN`, `M2 = UNVERIFIED`, `is_provisional = True`, `F130–F132` excluded, zero new dependencies, Phase 7 detection and enhancement pipeline frozen, SRS v1.3 authoritative.
- **Acceptance & Exit Conditions:** All Stage 3 + `test_export.py` + backend regressions pass; independent PDF validator confirms zero structural defects.

### Stage 4 — Frontend Multi-Upload, Camera Capture & Batch Queue
- **Objective:** Build `/batch` entry shell, `MultiPageContext`, multi-file upload, camera capture, and adaptive polling queue.
- **Dependencies:** Stages 1 & 2 complete.
- **Files:**
  - *Create:* `frontend/src/contexts/MultiPageContext.tsx`, `frontend/src/utils/batchValidation.ts`, `frontend/src/hooks/useCameraCapture.ts`, `frontend/src/components/batch/CameraCaptureModal.tsx`, `frontend/src/components/batch/BatchDropZone.tsx`, `frontend/src/components/batch/BatchQueuePanel.tsx`, `frontend/src/pages/BatchPage.tsx`, corresponding `*.test.ts(x)`
  - *Modify:* `frontend/src/types/api.ts`, `frontend/src/services/api.ts`, `frontend/src/utils/errorMessages.ts`, `frontend/src/App.tsx`, `frontend/src/components/layout/Header.tsx`
- **Tests:** Vitest for `validateBatchSelection`, `MultiPageContext` epoch clearing, `BatchDropZone` partial rejection, `useCameraCapture` mocked stream/permissions/switch/track-cleanup, `BatchQueuePanel` polling stop & `Retry-After` backoff & cancel/retry, error mapping.
- **Failure Scenarios:** Camera denied/absent/insecure HTTP, `429` throttling, network drop mid-poll, expired session mid-upload.
- **Security:** Client pre-validation mirrors `JPEG`/`PNG`/`WEBP` + `25 MiB`; camera tracks stopped immediately on unmount/close; no localStorage persistence of images.
- **Stage 4 Formal Closure Status (2026-12-27):** **`CLOSED`** — Final Verdict: **`PASS WITH MINOR FINDINGS`** (Stages 1, 2, 3, and 4 formally closed; **Stages 5 and 6 NOT started** — Stage 5 requires separate explicit authorization).
  - **Independent Source Review:** Completed against `phase8_stage4_final_review.zip`. No further correction cycle is authorized or required.

    | Finding | Description | Final Status |
    |---|---|---|
    | `M1` | Existing pages and batches restoration | `RESOLVED` |
    | `M2` | Camera upload after cancellation | `RESOLVED` |
    | `L-S4-COR-01` | External modal closure does not reset upload state | `RESOLVED` |
    | `L-S4-COR-02` | Late Promise rejection is not independently tested | `OPEN — ACCEPTED LOW RESIDUAL` |

    - **`L-S4-COR-02` Disposition:** Retained as a documented Low-severity test-coverage residual; do not reopen or initiate another correction cycle.
  - **Implementation-Reported Verification Results *(not independently rerun)*:**

    | Verification | Result |
    |---|---|
    | TypeScript (`tsc --noEmit`) | PASS |
    | ESLint (`eslint .`) | PASS |
    | Vitest (`vitest run`) | 125/125 PASS (24 test files) |
    | Vite build (`vite build`) | PASS |

  - **Unverified Items:** Physical webcam/mobile hardware testing and live browser QA (`375px`–`1440px`, Light/Dark) remain unverified.
  - **Protected Boundaries Preserved:** `BLK-P6-01 = OPEN`, `M2 = UNVERIFIED`, `is_provisional = True`, `F130–F132` excluded, zero new dependencies, Phase 7 detection and enhancement pipeline frozen, SRS v1.3 authoritative.
- **Acceptance & Exit Conditions:** `tsc --noEmit`, `eslint .`, `vitest run` (`91` existing + new), `vite build` pass.

### Stage 5 — Frontend Organizer, Dashboard, `F61` Handoff & Export
- **Objective:** Deliver complete multi-page manipulation, dashboard summary, single-item editing round-trip, `Next/Prev Page` shortcuts, and V3 export UI.
- **Dependencies:** Stages 2, 3 & 4 complete.
- **Files:**
  - *Create:* `frontend/src/components/batch/PageOrganizer.tsx`, `frontend/src/components/batch/ProcessingDashboard.tsx`, `frontend/src/components/batch/MultiPageExportPanel.tsx`, corresponding `*.test.tsx`
  - *Modify:* `frontend/src/pages/BatchPage.tsx`, `frontend/src/components/workspace/ScannerWorkspace.tsx`, `frontend/src/components/workspace/ShortcutGuideModal.tsx`
- **Tests:** Vitest for strip/grid toggle + lazy thumbnails, drag/drop + accessible Up/Down reorder + rollback, multi-select rotate, add/insert/replace/remove + undo, `ProcessingDashboard` (no fake Phase 9 badges), `MultiPageExportPanel` tiers/DPI/layout/fit/compression/naming/skipped warning, `F61` round-trip hydration & thumbnail `rev` bump, `F89` `Next/Prev` inert inside inputs.
- **Security & A11y:** Keyboard focus rings, `aria-label`, `aria-live` batch progress, live sanitized filename preview, `is_provisional=True` honesty notice.
- **Stage 5 Formal Closure Status (2026-12-28):** **`CLOSED`** — Final Verdict: **`PASS WITH MINOR FINDINGS`** (Stages 1, 2, 3, 4, and 5 formally closed; **Stage 6 remains NOT AUTHORIZED** and requires separate explicit authorization). No separate Phase 8 Stage 5 implementation report file exists under `Documentation/Phase8/`; closure is recorded here to preserve the existing documentation structure without creating extra files.
  - **Approved Delivered Scope:** `PageOrganizer`, `ProcessingDashboard`, `MultiPageExportPanel`, multi-page PDF/ZIP export, `F61` batch-to-scanner handoff, `F89` keyboard shortcuts, batch page operations and frontend integration, plus the approved expanded scope: `frontend/src/types/api.ts`, `frontend/src/services/api.ts`, `frontend/src/utils/errorMessages.ts`, and `frontend/src/contexts/MultiPageContext.tsx` (and corresponding `*.test.ts(x)` files).
  - **Independent Review Finding Register:** Complete; no further Stage 5 correction cycle is authorized or required.

    | Finding | Final Status |
    |---|---|
    | `S5-R01` | `RESOLVED` |
    | `S5-R02` | `RESOLVED` |
    | `S5-R03` | `RESOLVED` |
    | `S5-R04` | `RESOLVED` |
    | `S5-R04-R` | `RESOLVED` |
    | `S5-R05` | `RESOLVED` |
    | `S5-R06` | `RESOLVED` |
    | `S5-R07` | `RESOLVED` — no encoding defect identified |
    | `S5-R08` | `RESOLVED` — regression test passed |

  - **Key Corrections Recorded:**
    - Mutation sequence guards and stale-response protection across page mutations (including `addUploadedImagesToPages()`).
    - FIFO serialization of intra-tab page operations (`enqueuePageOp`) and `lastCommittedPagesRef` rollback baseline tracking.
    - Authoritative completed-batch export eligibility (`completed_count + needs_review_count > 0`).
    - Export invalidation, `AbortController` cancellation (`useLayoutEffect` on `[exportConfigKey, sessionId]`), and stale-response/loading isolation on configuration, session, or unmount transitions.
    - Strict 1-based integer insert-position validation rejecting partial, decimal, whitespace-only, and out-of-range inputs.
    - Deterministic deferred-promise concurrency, failure, and invalidation regression tests.
    - Verified rollback to originally hydrated pages when the very first page mutation rejects.
  - **Supplied Verification Evidence *(not rerun during this documentation-only closure task)*:**

    | Verification | Result |
    |---|---|
    | Targeted `MultiPageContext` tests | 17/17 passed |
    | Full frontend test suite | 27 files, 151 tests passed |
    | TypeScript | Passed |
    | ESLint | Passed, 0 errors and 0 warnings |
    | Production build | Passed, 66 modules transformed |
    | Live browser QA | Passed, as reported |
    | UTF-8 byte audit | Passed, as reported |

  - **Retained Minor Findings, Runtime Observations & Limitations *(not classified as resolved)*:**
    - **`API-18` — Low architectural limitation:** The frontend FIFO queue serializes operations only within the current frontend context. It does not provide global server-side serialization across multiple tabs, external API clients, or background batch workers. The backend API does not currently provide an ETag or expected `state_revision` precondition contract for global concurrency control; this remains outside Stage 5 scope.
    - **Transient thumbnail conflicts (observed runtime behavior):** Two transient HTTP `409` thumbnail responses occurred while the background batch worker held an image lock; thumbnails recovered after batch processing completed. Recorded as observed runtime behavior, not a confirmed persistent defect.
    - **Previously accepted residuals & unverified items:** `L-S4-COR-02` (accepted Low residual), `L-S3-03` (accepted Low residual), physical webcam QA remains unverified, `BLK-P6-01 = OPEN`, `M2 = UNVERIFIED`, and `is_provisional = True` unchanged.
  - **Protected Boundaries Preserved:** Approved SRS v1.3 sole authoritative baseline, `F130–F132` excluded, zero new dependencies, Phase 7 detection and enhancement pipeline frozen, no production detector approval, no Phase 9/10 implementation, and no Git operations performed.
- **Acceptance & Exit Conditions:** `tsc --noEmit`, `eslint .`, `vitest run`, `vite build`, and live browser responsive QA (`375px`–`1440px`, Light/Dark, zero overflow, zero console errors) pass.

### Stage 6 — Integration, Concurrency, Stress & Regression QA
- **Objective:** Execute full end-to-end verification, concurrency/RSS stress checks, independent PDF viewer verification, webcam verification matrix, and draft closure report.
- **Dependencies:** Stages 1–5 complete.
- **Files:**
  - *Create:* `tests/integration/test_phase8_batch_multipage.py`, `tests/performance/test_phase8_batch_stress.py`, `Documentation/Phase8/PHASE8_CLOSURE_REPORT.md`
- **Acceptance & Exit Conditions:** All §9 scenarios and §13 closure criteria satisfied with exact command outputs archived; zero regressions across Phase 4–7 suites (`backend`, `Stage 4 regression/benchmark`, `evaluation`, `frontend`).
- **Stage 6 Formal Closure Status (2026-12-28):** **`CLOSED`** — Final Verdict: **`PASS WITH MINOR FINDINGS`** *(explicit project-owner authorization granted; **Phase 8 as a whole remains NOT formally closed**, and **Phase 9 remains NOT AUTHORIZED**).*
  - **Closure Reference:** `Documentation/Phase8/PHASE8_CLOSURE_REPORT.md` (independent review and final read-only documentation verification `PASS`).
  - **Delivered Stage 6 Artifacts:** `backend/tests/integration/test_phase8_batch_multipage.py` (`13` tests), `backend/tests/performance/test_phase8_batch_stress.py` (`3` tests), and `Documentation/Phase8/PHASE8_CLOSURE_REPORT.md` *(authorized path deviation from plan shorthand `tests/...` documented in the closure report)*.
  - **Verification Summary *(exact baseline & Round-2 provenance detailed in `PHASE8_CLOSURE_REPORT.md`)*:** Stage 6 integration (`13 passed, 1 warning`), Stage 6 stress (`3 passed, 1 warning`), full backend (`235 passed, 1 warning`), Phase 7 Stage 4 regression/benchmark (`7 passed`), evaluation (`102 passed`), Ruff check & format (`54 files already formatted`), `pip check` clean, and frontend (`151 passed`, `27` files, `tsc`/`eslint`/`vite build` passed prior to docs-only pass). Pre-existing `StarletteDeprecationWarning` (`httpx` / `starlette.testclient`) retained with zero dependency changes.
  - **Retained Residual Findings & Limitations *(not converted to resolved without evidence)*:** `S6-R07` (`TestClient` upload-memory isolation not independently proven), process-wide RSS peak scope, point-in-time current-sample stage RSS, cumulative baseline Python peak *(per-cycle `tracemalloc.reset_peak()` added on disk in Round 2)*, inferred/estimated native delta, `item_total_ms_max: null`, baseline 20-page export timeout assertion gap *(explicit `assert dt < 120.0` added on disk in Round 2)*, physical webcam Level 3 (`F04`) `UNVERIFIED`, `API-18` cross-tab/worker concurrency limitation, `I-S4-01` not exercised in Suite B (`enhance_config=None`), `L-S3-03`, `L-S4-COR-02`, transient HTTP `409` thumbnails runtime note, headless Chromium PDFium limitation *(mitigated via `Windows.Data.Pdf.PdfDocument`)*, and Stage 5 browser QA not re-run in Stage 6.
  - **Mandatory Invariants & Exclusions Preserved:** `BLK-P6-01 = OPEN`, `M2 = UNVERIFIED`, `is_provisional = True`, SRS v1.3 sole authoritative baseline, SRS v1.4 unapproved, Phase 7 frozen files (`backend/app/detection/*`, `backend/app/enhancement/pipeline.py`) untouched, `F130–F132` excluded, Phase 9 and OCR excluded and **NOT AUTHORIZED**, zero new dependencies, and no Git operations performed.

---

## 9. Performance, Concurrency, and Stress Testing Plan

*(Planned only — **DO NOT execute** during this planning task.)*

### 9.1 Required Stress & Concurrency Test Matrix (14 Scenarios)

| # | Scenario | Method / Load | Pass Criteria |
| :---: | :--- | :--- | :--- |
| 1 | Multiple concurrent sessions | `5` independent sessions uploading/scanning/reordering concurrently | Zero cross-session leakage; `GET /health < 50 ms`; `SessionManager._lock` unblocked during disk I/O. |
| 2 | Multiple batches in one session | Submit `3` batches (`max_active_batches_per_session=2`) | First `2` accepted (`202`); `3rd` returns `429 batch_capacity_exceeded`. |
| 3 | Concurrent batch workers | `2` active 10-page batches + concurrent `GET /batches/{id}` | Active CV worker threads `<= worker_concurrency (2)`; zero deadlocks; clean completion. |
| 4 | Large image uploads | `20` files × `~7 MiB` (`140 MiB`) & `> 150 MiB` overflow test | Under cap succeeds cleanly with bounded 1-file RAM; over cap isolates/rejects `413` cleanly. |
| 5 | Thumbnail generation | `25`–`50` concurrent/lazy `variant=thumbnail` requests (cold & warm) | Cold generates `<= 320 px` JPEG once; warm serves cleanly without `503` storm under lazy client queue. |
| 6 | Frequent polling | Active batch polled at `1 s` across `60 s` + simulated `429` burst | Stays under `120 req / 60 s` (D2); client honors `Retry-After` and stops on terminal state. |
| 7 | Cancellation during processing | Cancel queued batch + cancel running batch mid-warp | Queued stops instantly; running finishes current item, halts remaining, clears `active_batch_id` after thread exit only. |
| 8 | Session deletion during active ops | `DELETE /sessions/{sid}` while batch + thumbnail + export run | Returns `409 session_cleanup_pending` or drains cleanly; removes session dir only when `active_ops == 0` & `jobs_drained`. |
| 9 | Export while image state changes | Concurrent `PUT /corners`, `POST /scan`, `DELETE /images/{id}` during PDF export | Mutating calls return `409 export_in_progress`; exported PDF matches exact initial snapshot; finalized export survives later `DELETE`. |
| 10 | Large multi-page PDF generation | `20`-page mixed portrait/landscape/colorspace/alpha/16-bit PDF (+ bounded `50`/`100`-page characterization runs) | Passes independent PDF 1.4 structural validator (page count, `MediaBox`, orientation, no raster upsampling, placement & effective DPI). Record actual elapsed duration vs. `export_timeout_seconds=120.0` to characterize practical sync export size; `50`/`100`-page runs are characterization scenarios only, not guaranteed synchronous production workloads (D4). |
| 11 | ZIP generation | `20`-page batch → ZIP (`jpeg` `STORED`, `png` `DEFLATED`) with colliding names | Exact `20` entries, collision-free `001_<stem>.<ext>`, zero traversal, exact byte integrity. |
| 12 | Temp-file cleanup & shutdown | Fault injection mid-upload, mid-batch, mid-PDF, mid-ZIP, cancel/publish/register race (§4.5), timed-out export + TTL reap + shutdown with pending holder / blocked callable (§5.7) | Zero leftover `.tmp_*` files on clean drain; `active_ops == 0`; session dir deleted only after `token.exited.is_set()`. `cancel_accepted` → `CANCELLED` (no final file/`StoredExportRecord`); `publication_in_progress` resolves accurately (`COMMITTED`→`201`, registration failure→`ROLLED_BACK` with zero orphan, `os.replace`/unlink failure→`FAILED`); post-`COMMITTED` uncertain delivery retains registered export under TTL. Cancelling asyncio wrapper or hitting `5.0 s` grace overrun keeps leases held, skips session deletion, sets `incomplete_shutdown=True`, and reports no false cleanup success. |
| 13 | Memory pressure (D8 RSS gate) | Protocol in §9.2 below | Peak RSS `<= 1.5 GB` (`1,610,612,736` bytes), zero monotonic leak across 2 cycles. |
| 14 | Queue saturation | Fill `worker_queue_max_size (32)` + submit extra batch | Returns `429 job_queue_full` with `Retry-After`; queue drains cleanly afterward. |

### 9.2 Mandatory 20-Page PDF & Batch Memory Acceptance Protocol (D8)
- **Test fixtures:**
  - *Suite A (standard):* `20` synthetic pages at `1440×1080` (aligned with Phase 7 Stage 4 baseline).
  - *Suite B (worst-case RSS gate):* `20` synthetic pages at `4000×3000` (`12 MP`), mixed orientations (`12` portrait, `8` landscape), mixed formats (`8` JPEG, `4` RGB PNG, `2` Grayscale `L` PNG, `2` RGBA alpha PNG, `2` 16-bit PNG, `2` WEBP).
- **DPI tested:** `150`, `200`, and `300` DPI (`DCTDecode` `balanced` and `FlateDecode` spot-check on `Suite A`).
- **Separate memory telemetry recorded:**
  1. **Python heap peak:** stdlib `tracemalloc.get_traced_memory()` *(Python objects only — excludes native allocations)*.
  2. **Native CV/image allocations (inferred delta):** `process_rss_bytes - tracemalloc_current_bytes`.
  3. **Total process RSS (`current` & `peak`):** reused `_read_process_rss_bytes()` helper from `scripts/benchmark/stage_benchmark.py:L243–308` (64-bit Windows `K32GetProcessMemoryInfo` / POSIX `ru_maxrss`).
  4. **Temporary disk usage:** total bytes in `<session_dir>` before, during peak export, and after `DELETE /sessions/{sid}`.
- **Duration & leak check:** Execute `2` consecutive full cycles (`upload → batch scan → PDF export → ZIP export → DELETE session`) in a single process, recording RSS after `gc.collect()` at Cycle 0 (idle), Cycle 1 peak & post-delete, and Cycle 2 peak & post-delete.
- **Pass/Fail Criteria:**
  - Peak process RSS on 20-page `12 MP` scenario `<= 1.5 GB` (`1,610,612,736` bytes). *(If `I-S4-01` binary despeckling causes latency spikes during Suite B, record exact timing separately per D7 without altering `pipeline.py`.)*
  - Cycle 2 post-delete RSS does not grow monotonically beyond allocator retention tolerance (`<= +64 MiB` vs Cycle 1 post-delete baseline).
  - Peak temp disk stays strictly bounded and drops to `0` bytes after session deletion.

*(No benchmark or memory numbers are reported or claimed during this planning revision.)*

---

## 10. Risks, Mitigations, and Phase 7 Protection

| ID | Risk | Sev. | Mitigation / Rule |
| :--- | :--- | :---: | :--- |
| **R-P8-01** | Global `SessionManager._lock` I/O stalls | High | Two-level locking (`_lock` in-memory only; per-session `state_lock` for state & I/O) — §5.1. |
| **R-P8-02** | `I-S4-01` binary despeckling loop (`enhancement/pipeline.py:L284–286`) slows binary batches | High | **D7:** Do NOT modify Phase 7 `pipeline.py`. Track latency risk during Stage 6; document findings and request separate post-Phase 8 approval only if measured impact violates usability/targets. |
| **R-P8-03** | PDF writer bugs (xref offsets, PNG raw bytes, alpha, 16-bit depth, mixed `MediaBox`) | High | Strict PNG normalization table (§4.6), exact 20-byte `xref` entries, independent structural parser test + viewer check (D8). |
| **R-P8-04** | Peak RSS exceeded on 20-page `12 MP` batch/PDF | High | Sequential per-worker processing, explicit `del` buffer release, disk-backed `O(1)`-page PDF/ZIP streaming (D8). |
| **R-P8-05** | `120 / 60s` rate limit / `32` concurrency gate saturation | Med | **D2:** Preserved unchanged. Mitigated via `POST .../images/batch` (1 req vs 20), lazy `320 px` thumbnails, and adaptive `1–2 s` polling honoring `Retry-After`. |
| **R-P8-06** | Mid-batch / mid-export edit, delete, cancel/publish/register race, or shutdown race | High | Server-side `active_batch_id` & `active_export_refs` `409` guards; `ExportOutcomeCoordinator` separating `PUBLISHING`, `FS_PUBLISHED`, `COMMITTED`, `ROLLING_BACK`→`ROLLED_BACK`, `CANCELLED`, and `FAILED` (§4.5); `CallableCompletionToken.exited`-guarded detached holders + `asyncio.wait` fail-closed shutdown accounting for default-executor teardown (§5.7). |
| **R-P8-07** | Provisional detector errors silently propagated in batches (`BLK-P6-01 = OPEN`) | Med | Always propagate `is_provisional=True`, `is_clipped`, and `needs_manual_review`; show review-needed summary before export. |
| **R-P8-08** | `ENV-P7-01` (`backend/.venv` missing NumPy & OpenCV) | High | **D10:** Hard Stage 1 entry gate; no silent global `site-packages` fallback. |
| **R-P8-09** | Camera API unavailable on plain HTTP LAN origins or leaked webcam LED | Med | `isSecureContext` guard, fallback to file upload, unconditional track `.stop()` cleanup. |
| **R-P8-10** | Large synchronous export exceeds `export_timeout_seconds=120.0` | Med | Practical sync export page count is **unmeasured** until Stage 6 characterization (§9.1); `100`-page export is a bounded characterization scenario, not a guaranteed sync production workload. `ExportOutcomeCoordinator` resolves timeout accurately (`cancel_accepted` → `CANCELLED`/`504`; `publication_in_progress` → `COMMITTED`/`201` or `ROLLED_BACK`/`FAILED`/`500`; uncertain delivery after `COMMITTED` retains valid registered export under session lifecycle — §4.5). Async `JobManager` export `> 20` pages requires separate approval (D4). |

**Existing-functionality protection summary:** No Phase 7 pipeline/detector modifications, no detector weight changes, no production detector approval, `BLK-P6-01` remains `OPEN`, `M2` remains `UNVERIFIED`, no archive/SRS v1.3/Phase 4–7 report changes, no dependency additions, no `F130–F132`, no Phase 9, no Phase 10 OCR code added (existing Phase 4 readiness probe preserved; `searchable_pdf` returns `422 ocr_not_available`).

---

## 11. Three-Level Webcam Verification Strategy (`F04`)

Because real webcam hardware availability is **not confirmed**:

1. **Automated (CI / Vitest — mandatory):** Mock `navigator.mediaDevices.getUserMedia`, `enumerateDevices`, `MediaStreamTrack.stop()`, `HTMLCanvasElement.toBlob`, and `window.isSecureContext` covering: granted permission + capture, camera switching, denied permission, missing hardware, device in use, insecure HTTP origin fallback, and unconditional track `.stop()` on modal close/unmount.
2. **Integration (automated — mandatory):** Pass synthetic JPEG/PNG capture blobs through `CameraCaptureModal` snapshot handler → `validateImageFile()` → `POST /api/v1/sessions/{sid}/images` (`API-04`) → `detect` → `scan` → `PUT /pages` (`add`).
3. **Manual (real hardware — conditional):** When a compatible webcam or mobile device is available, verify live viewfinder, switching front/rear or USB cameras, shutter capture focus/exposure, upload, and LED turn-off on close. If hardware is unavailable, **record the limitation explicitly**, do **not** claim real-device testing, retain the manual verification item in the closure report, and proceed with remaining automated/integration verification without blocking unrelated stages.

---

## 12. Explicit Exclusions

- Optional SRS v1.3 Category 15: **`F130` (Scan History)**, **`F131` (Document Comparison)**, **`F132` (Processing Configuration Profiles)** (D9).
- Phase 9: Quality Assessment (`F111–F116`, `API-11`), Classification (`F117–F122`, `API-12`), classification naming tokens.
- Phase 10: OCR (`F123–F129`, `API-13`/`API-14`), Tesseract execution, `searchable_pdf`, TXT export.
- Phase 11–12: Release certification, Docker/packaging/CI/CD changes.
- SRS v1.4 draft: DL/ML models, CUDA, Model Lab, database persistence, user accounts, cloud sync.
- `BMP`/`TIFF` decoding or TIFF export/compression (D6).
- Modifications to `backend/app/enhancement/pipeline.py` (`I-S4-01`, D7) or `backend/app/detection/*`.
- Async `JobManager`-backed export for `> 20` pages (requires separate approval, D4).
- Third-party dependencies (`pypdf`, `reportlab`, `fpdf2`, `psutil`, `scipy`, `scikit-image`, drag-and-drop or state libraries).

---

## 13. Definition of Done

Phase 8 may enter formal closure review only when:
1. `ENV-P7-01` is resolved and verified on `backend\.venv\Scripts\python.exe` (D10).
2. Stages 1–6 exit conditions pass with exact archived command outputs (zero weakened assertions).
3. Independent PDF 1.4 structural validation passes across all PNG color/alpha/bit-depth modes, mixed orientations, paper sizes, DPIs, fit modes, no-raster-upsampling, and effective DPI calculations (D8, §4.6).
4. 20-page `12 MP` RSS stress test confirms `<= 1.5 GB` peak RSS and zero monotonic leak across 2 cycles (§9.2), empirical sync export timing vs. `export_timeout_seconds=120.0` is recorded (§9.1), and temp/partial cleanup + bounded shutdown fail-closed behavior (§5.7) are verified.
5. Full regression passes: backend (`164+`), Phase 7 Stage 4 regression/benchmark (`7+`), evaluation (`102`), frontend (`91+`), `ruff check`, `ruff format --check`, `tsc --noEmit`, `eslint .`, `vite build`, and responsive browser QA (`375px`–`1440px`, Light/Dark).
6. Webcam verification follows §11 (honest hardware-availability recording).
7. `Documentation/Phase8/PHASE8_CLOSURE_REPORT.md` confirms `BLK-P6-01 = OPEN`, `M2 = UNVERIFIED`, `is_provisional=True`, zero new deps, zero `pipeline.py`/detector edits, and exclusion of `F130–F132`, Phase 9, Phase 10 OCR, and SRS v1.4.

---

## 14. Final Approval Checklist

*(Sole authoritative Phase 8 approval checklist — consolidated inside this document.)*

### Architectural Decisions
- [x] **D1–D10 incorporated** into Sections 1–13 (reconciled against live repository code).
- [x] **No unresolved architectural alternatives remain** *(async export `> 20` pages is documented solely as a deferred future option requiring separate approval; D4 specifies sync streaming)*.
- [x] **SessionManager lock policy defined** (global `_lock` strictly in-memory, per-session `state_lock` for state & I/O, deadlock-free order — §5.1).
- [x] **JobManager integration defined** (single worker pool, `batch_job_timeout_seconds=600.0` justified separately from unchanged `worker_job_timeout_seconds=120.0` — §5.5).
- [x] **Batch ownership & shutdown defined** (`active_batch_id`, `active_export_refs`, `409` guards, `CallableCompletionToken.exited`-guarded detached holders, `asyncio.wait` fail-closed shutdown & default-executor handling — §5.4, §5.7).
- [x] **PDF writer architecture defined** (stdlib PDF 1.4 incremental writer, PNG color/alpha/bit-depth normalization, raster non-upsampling vs. placement scaling & effective DPI, `xref`/trailer/cleanup, independent validation — §4.6).
- [x] **Export snapshot, publication & delivery semantics defined** (immutable `COMMITTED` snapshots, `active_export_refs` sole read-protection mechanism, `ExportOutcomeCoordinator` separating `PUBLISHING` / `FS_PUBLISHED` / `COMMITTED` / `ROLLING_BACK`→`ROLLED_BACK` / `CANCELLED` / `FAILED`, realistic post-handoff retention — §4.5).
- [x] **API backward compatibility defined** (`POST .../images`, `API-19` Mode A, `test_export.py`, `/jobs` preserved — §2.3, §7).

### Technical Completeness
- [x] **Data models specified** (`PageRecord`, `BatchItemRecord`, `BatchRecord`, extended `StoredImageRecord` & `StoredExportRecord` with authoritative vs. derived separation — §5.2).
- [x] **API schemas specified** (`API-04b`, `API-05` thumbnail, `API-15–19`, `API-15b`, examples, 11 attributes, `400/404/409/413/422/429/500`, `422 ocr_not_available` — §7).
- [x] **Error handling specified** (partial upload isolation, per-item batch isolation, cancellation, retry, `state.json` rollback, temp cleanup — §4, §5, §7).
- [x] **Frontend responsibilities specified** (`MultiPageContext`, `BatchDropZone`, `CameraCaptureModal`, `BatchQueuePanel`, `PageOrganizer`, `ProcessingDashboard`, `MultiPageExportPanel`, `F61` handoff, `F89` shortcuts — §6).
- [x] **File-level changes specified** (Stages 1–6 exact create/modify lists — §8).
- [x] **Dependencies verified against existing packages** (zero new dependencies — §1.4).
- [x] **Environment entry gate defined** (`ENV-P7-01` verified missing `numpy` & `cv2` in `backend/.venv`; mandatory Stage 1 gate — §1.4).
- [x] **Performance criteria measurable** (14 stress scenarios + 20-page `12 MP` `<= 1.5 GB` RSS protocol — §9).
- [x] **Security requirements preserved** (`SEC-01`–`SEC-13`, confinement, magic bytes, EXIF strip, Zip-Slip/CRLF/pattern allowlist, log redaction — §2.1, §4, §7, §8).

### Phase Boundaries
- [x] **SRS v1.3 remains authoritative** (`F01–F129` preserved; SRS v1.4 ignored).
- [x] **`BLK-P6-01` remains `OPEN`** (`M2 = UNVERIFIED`; `is_provisional=True`).
- [x] **Phase 7 remains unchanged** (`enhancement/pipeline.py` & `detection/*` frozen; `I-S4-01` risk only).
- [x] **`F130–F132` excluded** (D9).
- [x] **No Phase 9 implementation** (and Phase 10 OCR accurately noted as not yet implemented).
- [x] **No unnecessary dependencies**.
- [x] **No archive modifications**.

### Implementation Authorization Gate
- [x] **Independent user review of finalized plan completed** *(completed prior to Stage 1 authorization, `2026-12-27`)*.
- [x] **`ENV-P7-01` remediation authorized & verified on `backend\.venv\Scripts\python.exe`** *(Python `3.13.15 -I`, `numpy==2.2.6`, `opencv-python-headless==5.0.0.93`, `pip check` clean, CV smoke test PASS)*.
- [x] **Explicit user authorization granted for Stage 1 implementation** *(Stages 1–6 subsequently authorized, implemented, reviewed, and formally closed)*.

### Phase 8 Formal Closure
- [x] **All six stages (Stages 1–6) implemented and formally closed** *(entries reconciled in §8 above; see `Documentation/Phase8/PHASE8_CLOSURE_REPORT.md`)*.
- [x] **Independent read-only final consolidation review completed** *(verdict recommendation: `APPROVED FOR FORMAL PHASE 8 CLOSURE WITH MINOR FINDINGS`)*.
- [x] **Explicit project-owner authorization granted for formal Phase 8 closure** *(`2026-12-28`, verdict: `APPROVED FOR FORMAL PHASE 8 CLOSURE WITH MINOR FINDINGS`)*.
- [x] **All Low residuals, measurement/hardware limitations, and mandatory invariants retained intact** *(`BLK-P6-01 = OPEN`, `M2 = UNVERIFIED`, `is_provisional = True`, SRS v1.3 authoritative, SRS v1.4 unapproved, `F130–F132` excluded, frozen Phase 7 files untouched, zero new dependencies, no Git operations)*.
- [ ] **Phase 9 implementation authorized** *(Phase 9 planning is the next intended milestone; Phase 9 implementation and Phase 10 OCR remain **NOT AUTHORIZED**)*.

---

**`FINAL STATUS: CLOSED — APPROVED FOR FORMAL PHASE 8 CLOSURE WITH MINOR FINDINGS (2026-12-28) | PHASE 9 IMPLEMENTATION NOT AUTHORIZED`**
