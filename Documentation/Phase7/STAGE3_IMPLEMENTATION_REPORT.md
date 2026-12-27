# Phase 7 — Stage 3 Implementation Report

**Stage:** Stage 3 — Frontend Manual Adjustment, Enhancement Comparison & Workspace UX  
**Status:** **`CLOSED` (Formal Closure Authorized `2026-12-27`)**  
**Date:** `2026-12-27`  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx`  
**Plan Reference:** `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md`  
**Final Verdict:** **`PASS`** *(Formally closed `PASS`. All independent review findings `R-S3-01`, `R-S3-01B`, `R-S3-01C`, `R-S3-02`, `R-S3-03`, and `L-S3-REV-01` are resolved and verified — see Section 8.)*

---

## 1. Implementation Summary

Implemented all Stage 3 work packages directly against the current working tree using existing React/TypeScript/Tailwind/Vitest and FastAPI/OpenCV patterns with **zero new dependencies**:

- **Work Package A (Manual Adjustment):** Editable corner handles (`DetectionOverlay`), numeric X/Y editor + `1/5/20 px` nudges (`CornerInspector`), client-side `F102` convexity/bounds/area validation (`utils/geometry.ts`), undo/redo history (30-step stack), Reset to Auto / Full-Frame / 10% Inset, and `PUT /corners` persistence (`API-10`).
- **Work Package B (Viewport Controls):** Zoom (`100%–400%`), Fit-to-screen, clamped drag-to-pan with `Ctrl/Meta+wheel` guard (`ZoomPanViewport`), `2x–4x` (default `3x`) offset canvas magnifier loupe (`MagnifierLoupe`), lossless `±90°/180°/0°` + fine `[-45°, +45°]` rotation (`[-180°, 180)` CW-positive), `auto_align` deskew toggle, `aspect_mode` (`auto`/`a4`/`letter`), and SVG `getScreenCTM().inverse()` coordinate transformation across zoom levels and responsive layouts.
- **Work Package C (Enhancement Workspace):** `Adaptive` (`adaptive_threshold`) mode with optional odd block size & Offset `C`, `Shadow fix`, `CLAHE` + `clipLimit` slider, `Denoise` slider, quick presets (`Clean doc`, `Receipt`, `Shadow fix`), Single / Side-by-Side / Split-Slider before/after comparison (`ComparisonView`), strictly reusing cached `warped.png` (`F95`).
- **Work Package D (Integration & Reliability):** `150 ms` debounced live perspective preview (`preview_only=true`), dedicated `AbortController` + monotonic sequence guard, unmount cleanup, duplicate-signature suppression, accessible keyboard shortcuts + guide dialog (`ShortcutGuideModal`, paused in editable inputs), and provisional/clipped warning alerts.

---

## 2. Critical Integration Risk Mitigations

| Risk | Resolution |
| :--- | :--- |
| **Risk A — API contract mismatch** | Aligned `frontend/src/types/api.ts` and `frontend/src/services/api.ts` with Stage 1 backend `API-08`, `API-09`, and `API-10` (`updateCorners`, `ASPECT_MODES`, `adaptive_threshold`, `warped_preview_live`, optional `timings_ms`). Preserved full backward compatibility. |
| **Risk B — Stale async previews** | Separated live-preview lifecycle (`previewAbortRef`, `previewSeqRef`, `previewTimerRef`, `lastPreviewSigRef`) from action requests in `useDocumentScanner.ts`. Older responses are discarded even if they resolve after newer ones; verified via Vitest out-of-order test. |
| **Risk C — Shared preview artifact concurrency** | Isolated `preview_only=True` writes to a dedicated `warped_preview_live.jpg` artifact (added to `ImageVariant` and `_VARIANT_FILES`) guarded by monotonic `preview_seq` / `committed_preview_seq` under `session_manager._lock`. Committed `warped_preview.jpg` and `warped.png` are never overwritten by live previews, and older `seq` values cannot overwrite newer commits. |

---

## 3. Files Created or Modified

### Backend (Risk C / R-S3-01 / R-S3-01B / R-S3-01C concurrency fixes + tests)
- `backend/app/services/session_manager.py` (`preview_seq`, `committed_preview_seq`, `state_revision`, `next_preview_seq`, `capture_scan_context`, `reserve_live_preview_context`, `commit_live_preview_artifact`, `invalidate_and_update_image_state` with `expected_state_revision` & `bump_state_revision`, `invalidate_live_preview_seq`, `try_commit_preview_seq`)
- `backend/app/models/schemas.py` (`"warped_preview_live"` in `ImageVariant`)
- `backend/app/api/sessions.py` (`"warped_preview_live"` in `_VARIANT_FILES`)
- `backend/app/api/scanning.py` (isolated live preview write, `capture_scan_context`, atomic `invalidate_and_update_image_state` with `expected_state_revision` guard & `bump_state_revision=True` on `PUT /corners` and committed `POST /scan`)
- `backend/tests/test_scanning_api.py` (+4 regression tests: `test_api08_live_preview_isolated_and_monotonic_seq`, `test_r_s3_01_live_preview_atomic_commit_blocks_interleaved_overwrite`, `test_r_s3_01b_atomic_invalidation_and_state_update_blocks_stale_metadata`, `test_r_s3_01c_committed_scan_rejected_after_corner_update_and_competing_scan`)

### Frontend (new files)
- `frontend/src/utils/geometry.ts`
- `frontend/src/components/workspace/MagnifierLoupe.tsx`
- `frontend/src/components/workspace/ZoomPanViewport.tsx`
- `frontend/src/components/workspace/CornerInspector.tsx`
- `frontend/src/components/workspace/ComparisonView.tsx`
- `frontend/src/components/workspace/ShortcutGuideModal.tsx`
- `frontend/src/components/workspace/Stage3Workspace.test.tsx` (+8 tests)

### Frontend (modified files)
- `frontend/src/types/api.ts`
- `frontend/src/services/api.ts`
- `frontend/src/hooks/useDocumentScanner.ts`
- `frontend/src/components/workspace/DetectionOverlay.tsx`
- `frontend/src/components/workspace/ImagePreview.tsx`
- `frontend/src/components/workspace/ScanControlsPanel.tsx`
- `frontend/src/components/workspace/ScannerWorkspace.tsx`
- `frontend/src/components/workspace/ScannerWorkspace.test.tsx` (+1 `F89` shortcut test)

---

## 4. Requirements Addressed (SRS v1.3 Stage 3 Scope)

| Req ID | Status | Notes |
| :--- | :---: | :--- |
| **F43** Enhancement Comparison | Done | Presets + Side-by-Side / Split-Slider reusing cached `warped_preview` (`F95`). |
| **F44** Custom Enhancement (UI) | Done | Mode, shadow, CLAHE + clipLimit, denoise, brightness, contrast, sharpen, adaptive block/C. |
| **F45** Manual Corner Adjustment | Done | Dedicated `Adjust corners` mode with editable polygon & `F102` prevention. |
| **F46** Drag-and-Drop Corners | Done | Pointer/touch drag (`setPointerCapture`) + `2x–4x` (default `3x`) `MagnifierLoupe`; red invalid highlight. |
| **F47** Numerical Coordinates | Done | Bidirectional X/Y inputs + `1/5/20 px` nudges synced with drag handles. |
| **F48** Zoom In | Done | Up to `400%` preserving `getScreenCTM().inverse()` source-pixel mapping. |
| **F49** Zoom Out | Done | Zoom out and `Fit` to `100%`. |
| **F50** Pan | Done | Clamped background drag-to-pan when zoomed `> 100%`. |
| **F51** Reset Corners | Done | Reset to Auto / Full-Frame / 10% Inset pushing prior state onto undo stack. |
| **F52** Rotate Image (UI) | Done | `−90°`, `0°`, `180°`, `+90°` + `[-45°, +45°]` fine slider (`[-180°, 180)` CW-positive). |
| **F53** Real-Time Preview | Done | `150 ms` debounce, `AbortController`, monotonic sequence guard, reduced-res live strip. |
| **F54** Recalculate Perspective (UI) | Done | `Save corners` (`PUT /corners`) chained with full-res `POST /scan`; `Apply geometry` button. |
| **F87** Before/After Comparison | Done | Single / Side-by-Side / Split-Slider with keyboard-accessible range input. |
| **F89** Keyboard Shortcuts | Done | `+`/`-`/`0`/`R`/`Shift+R`/`Ctrl+Z`/`Ctrl+Shift+Z`/`Arrows`/`?`/`Esc` + guide; paused in inputs. *(Multi-page `Next/Prev Page` deferred to Phase 8+.)* |

---

## 5. Exact Automated Verification Results

### Frontend (`frontend/` — verified after final frontend edits; unchanged in `R-S3-01B` / `R-S3-01C`)
| Command | Exit Code | Exact Result |
| :--- | :---: | :--- |
| `npx tsc -p tsconfig.app.json --noEmit` | `0` | Passed (zero errors, strict mode) |
| `npx eslint .` | `0` | Passed (zero errors, zero warnings) |
| `npx vitest run` | `0` | **`17/17` test files passed, `91/91` tests passed** (`3.45s`) |
| `npm run build` | `0` | **`✓ 56 modules transformed`, built in `191ms`** (`dist/assets/index-D05D8zkX.js 383.16 kB`) |

### Backend (`backend/` — verified after `R-S3-01C` final edits)
| Command | Exit Code | Exact Result |
| :--- | :---: | :--- |
| `.\.venv\Scripts\python.exe -m ruff check .` | `0` | `All checks passed!` |
| `.\.venv\Scripts\python.exe -m ruff format --check app tests` | `0` | `43 files already formatted` |
| `.\.venv\Scripts\python.exe -m pytest -q` *(with temporary `PYTHONPATH` to matching Python 3.13 `site-packages`)* | `0` | **`135 passed, 1 warning in 10.92s`** *(130 Stage 1 + 5 Stage 3 concurrency/live-preview tests; pre-existing `StarletteDeprecationWarning`)* |

---

## 6. Historical Findings, Remaining Limitations & Governance

- **Historical Stage 3 Findings (All Resolved):**
  - `R-S3-01` (live-preview write race under `SessionManager._lock`): **RESOLVED**.
  - `R-S3-01B` (atomic invalidation-to-state-update & context reservation under `SessionManager._lock`): **RESOLVED**.
  - `R-S3-01C` (image `state_revision` guard rejecting stale committed scans with `HTTP 409` `stale_scan_revision` before writes/mutations): **RESOLVED**.
  - `R-S3-02` (`F89` `Reset` `X` & `Apply` `Ctrl/Cmd + Enter` shortcuts, inert inside inputs): **RESOLVED**.
  - `R-S3-03` / `L-S3-LIVE` (live rendered browser QA across `375px`–`1440px` Light & Dark themes): **RESOLVED** (`PASS` across all 4 viewports × 2 themes; Section 8).
  - `L-S3-REV-01` (removal of thread-scheduling assumption in `R-S3-01C` competing-scan test; `10/10` deterministic passes): **RESOLVED**.
- **Remaining Limitations:**
  - **`F89` Multi-page shortcut:** `Next/Prev Page` remains intentionally unimplemented until multi-page/batch arrives in Phase 8+.
  - **`ENV-P7-01` (pre-existing):** `backend/.venv` in this workspace lacks `numpy==2.2.6` and `opencv-python-headless==5.0.0.93` (already pinned in `requirements.txt`); tests used temporary `PYTHONPATH` to the matching Python 3.13 `site-packages` without modifying environments or dependencies.
- **Governance:** **`BLK-P6-01` remains OPEN**, **`M2` remains `UNVERIFIED`**, `provisional_classical_seg_contour_v1` remains `is_provisional=True`, **zero new dependencies**, **no SciPy/scikit-image**, **no Stage 2 or Stage 4 work**, **no SRS v1.4 adoption**, and **no Git operations** performed.

---

## 7. Formal Stage 3 Closure Verdict

**Status:** **`FORMALLY CLOSED`** (`2026-12-27`)  
**Final Verdict:** **`PASS`**  
*(Stage 3 implementation, all 6 independent review findings `R-S3-01`, `R-S3-01B`, `R-S3-01C`, `R-S3-02`, `R-S3-03`, and `L-S3-REV-01`, backend regression suite `135/135`, targeted concurrency test `10/10`, Ruff lint & format checks, frontend `91/91` Vitest tests, TypeScript, ESLint, Vite production build, and live rendered browser QA across `375–1440 px` Light/Dark themes all pass. Stage 3 is formally closed. Stopping here — awaiting separate explicit authorization for Stage 4 or Stage 2.)*

---

## 8. Independent Review Corrections Log (`2026-12-26` – `2026-12-27`)

| Finding ID | Severity | Status | Resolution & Evidence |
| :--- | :---: | :---: | :--- |
| **`R-S3-01`** | Medium | **RESOLVED** | Added `commit_live_preview_artifact` and `invalidate_live_preview_seq` in `backend/app/services/session_manager.py`, holding `self._lock` across BOTH sequence validation and `warped_preview_live.jpg` disk write. Added deterministic interleaving concurrency test `test_r_s3_01_live_preview_atomic_commit_blocks_interleaved_overwrite`. Updated `test_api08_live_preview_isolated_and_monotonic_seq` to assert strict monotonicity post-invalidation. |
| **`R-S3-01B`** | Medium | **RESOLVED** | Eliminated the lock-release gap between `invalidate_live_preview_seq` and `update_image_scan_state` in `PUT /corners` and committed `POST /scan` (`preview_only=False`) by introducing atomic `invalidate_and_update_image_state` and `reserve_live_preview_context` under a single `SessionManager._lock` hold in `backend/app/services/session_manager.py` and wiring both in `backend/app/api/scanning.py`. Added `test_r_s3_01b_atomic_invalidation_and_state_update_blocks_stale_metadata` proving a preview cannot reserve stale metadata during transition or commit after invalidation. |
| **`R-S3-01C`** | Medium | **RESOLVED** | Added `state_revision: int = 0` to `StoredImageRecord`, `capture_scan_context` (atomic snapshot of corners, `scan_id`, `state_revision`, and `live_seq`), and `expected_state_revision` / `bump_state_revision` guards inside `invalidate_and_update_image_state` in `backend/app/services/session_manager.py` and `backend/app/api/scanning.py`. Stale committed scans whose `captured_state_revision != image.state_revision` are rejected with `HTTP 409` (`stale_scan_revision`) **before** any artifact writes or metadata mutations, while releasing the operation lease cleanly (`active_ops == 0`). Verified via end-to-end ASGI concurrency test `test_r_s3_01c_committed_scan_rejected_after_corner_update_and_competing_scan` (Scenarios A & B). |
| **`L-S3-REV-01`** | Low | **RESOLVED** | Removed the `call_index` thread-scheduling assumption in `test_r_s3_01c_committed_scan_rejected_after_corner_update_and_competing_scan` (`backend/tests/test_scanning_api.py`). Identified competing requests deterministically by `rotation_deg` (`0.0` vs. `90.0`) using explicit per-request `threading.Event`s (`entered_a`/`entered_b`/`release_a`/`release_b`) with `try ... finally` event release on all exit paths. Verified `10/10` consecutive targeted passes; production code untouched. |
| **`R-S3-02`** | Low | **RESOLVED** | Added `X` (**Reset corners to auto boundary**) and `Ctrl/Cmd + Enter` (**Apply changes: save corners / scan**) shortcuts in `ScannerWorkspace.tsx` (paused inside `<input>`, `<textarea>`, `<select>`, and `contentEditable`) and documented both in `ShortcutGuideModal.tsx`. No multi-page shortcuts added. Verified in `ScannerWorkspace.test.tsx` and `Stage3Workspace.test.tsx`. |
| **`R-S3-03`** | Low | **RESOLVED** | Executed live rendered browser QA against running Uvicorn (`127.0.0.1:8000`) + Vite (`127.0.0.1:5173`, host-verified origin `http://127.0.0.1:5173`, `blocked_origins: none`). Servers terminated cleanly after QA. |

### Latest Post-Correction Automated Verification Summary
- **Backend (`backend/`, post-`L-S3-REV-01`):** `ruff check .` (`All checks passed!`), `ruff format --check app tests` (`43 files already formatted`), targeted `R-S3-01C` test **`10/10` consecutive passes**, full `pytest -q` (**`135 passed, 1 warning in 10.92s`**).
- **Frontend (`frontend/`, post-`R-S3-02`, no changes in `R-S3-01B` / `R-S3-01C` / `L-S3-REV-01`):** `tsc --noEmit` (`0` errors), `eslint .` (`0` errors/warnings), `vitest run` (**`17/17` files, `91/91` tests passed in `3.45s`**), `npm run build` (**`✓ 56 modules transformed`, `191ms`**).

### Live Rendered Browser QA Summary (`R-S3-03`)
- **Workflows Verified (`PASS`):** Initial load (`Connected · Ready`), upload `sample_doc.png` (`900×1200 px`, `PNG`), `Detect boundary` (`100% conf.`, provisional baseline), `Adjust corners` (`CornerInspector` inputs + `Nudge right` `130→135`), Zoom `200%` / `Fit` `100%`, pointer drag + **`3×` `MagnifierLoupe` raster rendering** (`3× · (147, 122)`), `Shortcuts (?)` dialog (`X` Reset & `Ctrl/Cmd + Enter` Apply), `Save corners` → warped scan (`661×929 px`), `Shadow fix` + `CLAHE` + `Colour` enhancement, `Side-by-Side` & `Split` comparison views (slider `50→75→74%`).
- **Responsive & Theme Matrix (`wheelShiftX = 0`, all right edges `<= viewport.width`):**
  - `375×812` Light & Dark: **PASS** (`360 <= 375`, 1-col stacked)
  - `768×1024` Light & Dark: **PASS** (`752.8 <= 768`, 1-col stacked)
  - `1024×768` Light & Dark: **PASS** (`1008.8 <= 1024`, 2-col layout)
  - `1440×900` Light & Dark: **PASS** (`1424.8 <= 1440`, 2-col layout)
- **Console Notes:** **0 console errors** across all core functional workflows (Steps 1–8). Two benign React StrictMode initial-mount `net::ERR_ABORTED` on `/health` and `/ready` succeeded immediately afterward. During automated post-`slider.fill('75')` selection + wheel/Home checks, two transient `Range.setEnd` `IndexSizeError` entries were logged by the browser test harness.
