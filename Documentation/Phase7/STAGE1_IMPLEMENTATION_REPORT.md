# Phase 7 — Stage 1 Implementation Report

**Stage:** Stage 1 — Backend Geometry, Advanced Enhancement, Timing & API Extensions  
**Date:** `2026-12-26`  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` *(sole authoritative requirements baseline)*  
**Plan Reference:** `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md`  
**Status:** **`COMPLETE` — Awaiting independent review & explicit authorization for Stage 2 or Stage 3**

---

## 1. Approved Technical Decisions Incorporated

Updated `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md` prior to implementation with:
1. Single `rotation_deg` field normalized to **`[-180.0, 180.0)`** (`HTTP 422` outside range, rejects `bool`/`NaN`/`Inf`).
2. Explicit **clockwise-positive** rotation convention (`+90°` = CW, `-90°` = CCW, `-180°` = 180° flip).
3. **Lossless orthogonal rotation fast path** via `cv2.rotate` for exact multiples of `90°` (`0`, `±90`, `-180`, within `1e-6` tolerance); fine residuals in `[-45°, +45°]` use `cv2.warpAffine` (`cv2.INTER_CUBIC`, clean white border fill).
4. Optional `preview_only: bool` flag (default `false`) on `API-08`:
   - `true`: reduced-resolution interactive preview warp (`max_dim=preview_max_dim`) writing only `warped_preview.jpg` without overwriting full-res `warped.png` or invalidating committed `scan_id`/`enhanced.*`.
   - `false`: full-resolution confirmation processing (`F28`), invalidating stale `enhanced.*` before overwriting `warped.png` (`L-S2-02` preserved).
5. **Default `3x` loupe magnification** (`2x–4x` configurable) recorded for Stage 3 (`F46`).

All decisions verified compatible with SRS v1.3 and backward compatible with Phase 6 API contracts.

---

## 2. Requirements Implemented (Stage 1 Scope Only)

| Req / API | Status | Summary |
| :--- | :---: | :--- |
| **F26** Orientation Correction | Done | Lossless `0/90/-90/-180°` CW-positive `cv2.rotate` fast path preserving exact pixels and swapping dims for `±90°`. |
| **F27** Aspect Ratio Preservation | Done | `aspect_mode` (`auto`, `a4`, `letter`) in `estimate_target_dimensions`, preserving portrait/landscape orientation and guarding bounds. |
| **F29** Automatic Alignment | Done | `estimate_residual_skew_deg` horizontal projection-profile variance sweep (`±5°`, `0.5°` coarse / `0.1°` fine) with blank/confidence guard (`conf >= 0.35`). |
| **F35** Adaptive Threshold | Done | `apply_adaptive_threshold` (`cv2.ADAPTIVE_THRESH_MEAN_C`, odd resolution-scaled `block_size` `min(H,W)/12` clamped `[11, 71]`, flat-image guard). |
| **F39** CLAHE Enhancement | Done | `apply_clahe` on LAB `L*` (colour-preserving) or grayscale with bounded `clip_limit` in `[1.0, 4.0]`. |
| **F40** Shadow Correction | Done | `apply_shadow_correction` via large-kernel morphological closing + median blur background division with `eps=1.0` guard. |
| **F41** Noise Reduction | Done | `apply_noise_reduction` with bounded bilateral filtering (tonal) or connected-component 1–2 px speckle removal (binary `{0, 255}`). |
| **F44** Custom Enhancement (backend) | Done | Deterministic canonical order in `enhance_document`: `shadow → clahe → mode → brightness/contrast → denoise → sharpen`. |
| **F52** Rotate Image (backend) | Done | Single `rotation_deg` `[-180, 180)` CW-positive with orthogonal fast path and fine-angle affine expansion. |
| **F54** Recalculate Perspective (backend) | Done | `API-10` persists validated manual corners; `API-08` consumes them when `corners` omitted; stale `enhanced.*` invalidated. |
| **F95** Pipeline Optimization | Done | `API-09` strictly reuses cached `warped.png`; verified via mock test confirming detector and warp are not called. |
| **F97** Processing Time Measurement | Done | `time.perf_counter()` per-stage ms timings returned in `ScanResponse.timings_ms` and `EnhanceResponse.timings_ms` (and logged on `detect`). |
| **API-08** `POST /scan` (extended) | Done | Adds optional `rotation_deg`, `auto_align`, `aspect_mode`, `preview_only`; returns `applied_rotation_deg`, `deskew_angle_deg`, `aspect_mode`, `preview_only`, `timings_ms`. |
| **API-09** `POST /enhance` (extended) | Done | Adds `adaptive_threshold` mode, `clahe`, `clahe_clip_limit`, `shadow`, `denoise`, `adaptive_block_size`, `adaptive_c`, `timings_ms`. |
| **API-10** `PUT /corners` (new) | Done | Validates bounds `[0..W-1, 0..H-1]`, non-degenerate convexity (`F102`), non-bool finite coords; enforces session ownership (`404`/`422`); invalidates stale `enhanced.*`. |

---

## 3. Files Modified

- `Documentation/Phase7/PHASE7_IMPLEMENTATION_PLAN.md` (approved technical decisions)
- `backend/app/scanner/homography.py` (`aspect_mode`, `validate_rotation_deg`, `apply_rotation`, `estimate_residual_skew_deg`)
- `backend/app/scanner/service.py` (`preview_only` working-copy scaling, `rotation_deg`, `auto_align`, `aspect_mode`)
- `backend/app/scanner/__init__.py` (exports)
- `backend/app/enhancement/pipeline.py` (`adaptive_threshold`, `resolve_adaptive_block_size`, `apply_clahe`, `apply_shadow_correction`, `apply_noise_reduction`, canonical `enhance_document`)
- `backend/app/enhancement/__init__.py` (exports)
- `backend/app/services/session_manager.py` (`manual_corners` field on `StoredImageRecord` and `update_image_scan_state`)
- `backend/app/models/schemas.py` (`AspectModeSchema`, `adaptive_threshold`, extended `ScanRequest`/`ScanResponse`/`EnhanceRequest`/`EnhanceResponse`, `CornersUpdateRequest`/`CornersUpdateResponse`)
- `backend/app/api/scanning.py` (`API-10` endpoint, extended `API-08`/`API-09`, `F97` timings)
- `backend/tests/test_scanner.py` (+5 tests)
- `backend/tests/test_enhancement.py` (+5 tests; updated invalid-mode literal check from `"clahe"` to `"invalid_mode"`)
- `backend/tests/test_scanning_api.py` (+3 tests including `F95` mock assertion and `active_ops == 0`)

---

## 4. Verification Results (`backend/`)

| Command | Exit Code | Exact Result |
| :--- | :---: | :--- |
| `.\.venv\Scripts\python.exe -m pip check` | `0` | `No broken requirements found.` |
| `.\.venv\Scripts\python.exe -m ruff check .` | `0` | `All checks passed!` |
| `.\.venv\Scripts\python.exe -m ruff format --check app tests` | `0` | `43 files already formatted` |
| `.\.venv\Scripts\python.exe -m pytest -q` *(with `PYTHONPATH` to matching Python 3.13 `site-packages`)* | `0` | **`130 passed, 1 warning in 10.43s`** *(117 existing + 13 new Stage 1 tests; pre-existing `StarletteDeprecationWarning`)* |

**Fix Applied During Verification:**
- Initial `test_adaptive_threshold_shadow_and_flat_safety` showed `ADAPTIVE_THRESH_GAUSSIAN_C` hollowed the interior of a 12 px thick solid dark bar (`out[66, 60] == 255`). Updated `resolve_adaptive_block_size` to `min(H, W) / 12.0` (clamped `[11, 71]`) and switched to `cv2.ADAPTIVE_THRESH_MEAN_C`, keeping both thin strokes and thicker headings solid black (`130/130` passed).

---

## 5. Findings, Environment Notes & Governance

- **Environment Note (`ENV-P7-01` — pre-existing, unchanged):** In this workspace folder, `backend/.venv` does not have `numpy==2.2.6` and `opencv-python-headless==5.0.0.93` installed even though they are pinned in `backend/requirements.txt`; both are present in the matching global Python 3.13 `site-packages`. Tests were run via temporary `PYTHONPATH` without modifying `.venv`, global Python, or any requirements file.
- **No new dependencies added.** SciPy and scikit-image remain **DEFERRED**.
- **Production detector unchanged:** `provisional_classical_seg_contour_v1` / `is_provisional=True`.
- **`BLK-P6-01` remains OPEN**; **`M2` (MIDV-500 licensing) remains `UNVERIFIED`**.
- **No real-dataset benchmarking**, **no frontend changes**, **no Stage 2–4 work**, and **no Git operations** performed.

---

**Stage 1 is complete. Stopping here and awaiting independent review and explicit authorization before starting Stage 2 or Stage 3.**
