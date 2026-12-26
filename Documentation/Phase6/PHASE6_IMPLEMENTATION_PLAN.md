# Document Scanner App V2 — Phase 6 Implementation Plan

**Phase:** 6 — Core Document Detection and Scanning (V1)
**Repository:** `D:\MCA\3rd\Projects\Project1_CV\document-scanner-web-git`
**Stage:** Planning Only — **NO IMPLEMENTATION AUTHORIZED**
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` *(approved baseline; SRS v1.4 remains unapproved and excluded)*
**Status:** Draft for User Review & Gate Resolution *(blocked on Phase 3 detector-selection evidence — see §5)*
**Date:** `2026-12-26`

---

## 1. Executive Summary and Current Baseline

Phase 6 implements the **V1 core document-scanning pipeline** on top of the completed Phase 3 evaluation framework, the partially complete Phase 4 backend foundation (Stage 5 formally closed), and the closed Phase 5 React frontend foundation. Specifically, it delivers:

1. **Classical, CPU-first document boundary detection** (`F10, F13–F15, F21–F22`) with deterministic four-corner extraction and `[TL, TR, BR, BL]` ordering, portrait/landscape parity, overlay visualization, and safe no-document fallback.
2. **Full-resolution perspective correction and scanning** (`F23–F25, F28, F30–F31`) using `float64` four-point homography on immutable EXIF-normalized source pixels, scan preview, and lossless non-destructive rescan.
3. **Basic V1 image enhancement** (`F32–F34, F36–F38, F42`): Original, Colour, Grayscale, Otsu threshold, Brightness, Contrast, and Sharpening.
4. **Single-page export and download** (`F72–F74, F80`): JPEG, PNG, and single-page PDF with format validation, EXIF stripping, and session-confined artifact download.
5. **Frontend workflow integration** into the existing Phase 5 `ScannerWorkspace` using existing contexts, hooks, API client, `ImagePreview.overlaySlot`, and design primitives.

> [!IMPORTANT]
> **Critical Gate — Detector Selection Blocked on Phase 3 Evidence (§5):**
> Repository inspection confirms that **zero real classical CV detection pipelines (Group A–D) have been implemented or benchmarked** to date. The only provider in `scripts/benchmark/run_benchmark.py` is `_SyntheticDryRunProvider` (a hardcoded 4-entry coordinate stub for harness testing), no `results/` benchmark output exists, MIDV-500 licensing remains **`UNVERIFIED`** (`M2`), and real-dataset execution is hard-disabled (`REAL_DATASET_RUNNER_NOT_AUTHORIZED`). **Per SRS v1.3 §17.6 & §28 and Phase 6 instructions, no production detector is locked in this plan.** §5 specifies a compliant resolution path before detector lock-in.

### Current Project Baseline (Verified Read-Only)

| Area | Status | Key Facts & Accepted Residuals Retained |
| :--- | :--- | :--- |
| **Governing SRS** | SRS v1.3 | 12-phase roadmap (§28), `F01–F129`, `ARCH-01–ARCH-06`, `API-01–API-20`. SRS v1.4 remains unapproved draft. |
| **Phase 3 (Step 3)** | `PASS WITH NON-BLOCKING ISSUES` | Evaluation framework complete (`102/102` tests passing, CLI dry-run `0.492s`, `20/20` synthetic fixtures intact). **M2 open:** MIDV-500 licensing `UNVERIFIED`. Real-dataset runner hard-disabled. SmartDoc 2015 deferred (`D6`). |
| **Phase 4** | `PHASE 4 PARTIAL` (Stage 5 `CLOSED`) | FastAPI modular monolith hardened (`71/71` backend tests, Ruff clean, `pip check` clean, Windows NTFS ACLs & Job Object subprocess isolation verified live). Retained residuals: `GET /api/v1/ready` returns `503 not_ready` (`missing:cv2,numpy` in `backend/.venv`), `SEC-17`/`F4-20` Python CVE scan `NOT VERIFIED`, live POSIX `0700/0600` & `os.killpg` `NOT VERIFIED`, single-token-per-principal static pools, non-durable in-memory state, 4 low-severity housekeeping notes, residual `%TEMP%` locked probe dir, pre-existing `StarletteDeprecationWarning`. |
| **Phase 5** | `CLOSED` (`PASS WITH MINOR FINDINGS`) | React 19 + TS 6 + Vite 8 + Tailwind v4 foundation closed (`13/13` Vitest files, `72/72` tests, strict `tsc`, ESLint, `vite build`, 8-step live `Plan R-13` smoke test). Retained residuals: manual browser responsive/visual & computed-pixel WCAG AA QA pending, production/reverse-proxy CSP (`sha256-...`) unverified, `F01` `PARTIAL` (JPEG/PNG/WEBP only; BMP/TIFF rejected `415`), `Plan R-15` abort/timeout orphan risk, 3 Stage 2 low-severity UI observations, `correlation_id` vs `request_id` envelope mapping. |
| **Legacy Streamlit App** | Protected | Not modified and out of scope. |

---

## 2. Phase 6 Objectives and Boundaries

### Objectives
- Transition `backend/.venv` readiness (`GET /api/v1/ready`) honestly from `503 not_ready` to `200 ready` by installing a single verified, Python 3.13-compatible OpenCV wheel (`opencv-python-headless`) and `numpy` (exact version justification in §9).
- Implement clean, modular, CPU-first classical CV packages under the existing empty scaffold directories in `backend/app/` (`detection/`, `scanner/`, `enhancement/`, `export/`), respecting `ARCH-01–ARCH-06`.
- Expose session-isolated, validated REST endpoints matching SRS v1.3 `API-07`, `API-08`, `API-09`, `API-19`, `API-20` (and extending `API-05` `variant` retrieval for previews).
- Integrate detection overlay, scan preview/rescan, basic V1 enhancement controls, and JPEG/PNG/PDF download cleanly into the closed Phase 5 React workspace without redesigning the shell.
- Connect the classical detector module to the Phase 3 `evaluation.pipelines.PredictionProvider` interface so candidate pipelines can be evaluated reproducibly without duplicating geometry or metric math.

### Boundaries
- **In Scope:** Single-image V1 end-to-end flow: Upload (existing) → Detect → Preview/Overlay → Scan (full-res 4-point warp) → Basic V1 Enhance → Preview/Rescan → Export & Download (JPEG/PNG/PDF).
- **Out of Scope:** Deep learning/PyTorch, OCR/Tesseract, Phase 7 advanced detection/enhancement/manual corner dragging, Phase 8 batch/multi-page, Phase 9 quality/classification, optional `F130–F132`, unapproved SRS v1.4 features, authentication/deployment redesign, and real-dataset benchmark execution without licensing clearance. Full exclusions list in §15.

---

## 3. SRS v1.3 Requirement Traceability Matrix

All requirement definitions below come verbatim from `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx`.

### 3.1 Core In-Scope Requirements (23 V1 Requirements)

| SRS ID | Feature Name | Release | Priority | Phase 6 Deliverable | API / Module | Verification Method |
| :--- | :--- | :---: | :---: | :--- | :--- | :--- |
| **F10** | Automatic Detection | V1 | High | Classical CPU-first primary boundary detection (no Sobel/Canny primary detectors, no DL) on working frame, mapped to full resolution; returns `corners`, `confidence`, `auto_detected`, `is_clipped`. | `API-07` / `app/detection/` | Pytest + Benchmark *(gated on §5)* |
| **F13** | Portrait Detection | V1 | High | Accurately detect portrait documents (`height > width`) without aspect-ratio truncation. | `API-07` / `app/detection/` | Pytest + Synthetic/Eval Fixtures |
| **F14** | Landscape Detection | V1 | High | Accurately detect landscape documents (`width > height`) with parity vs. portrait. | `API-07` / `app/detection/` | Pytest + Synthetic/Eval Fixtures |
| **F15** | Four-Corner Detection | V1 | High | Extract 4 vertices ordered deterministically `[TL, TR, BR, BL]` clockwise; convex, non-self-intersecting, invariant across all 24 permutations. | `API-07` / `app/detection/geometry.py` | Pytest Unit (24-permutation check) |
| **F21** | Detection Visualization | V1 | High | Responsive SVG overlay inside `ImagePreview.overlaySlot` showing detected polygon, numbered corners (`1: TL .. 4: BL`), confidence, and fallback warning. | `DetectionOverlay.tsx` | Vitest + Visual Check |
| **F22** | Detection Failure Handling | V1 | High | On blank/noise/low-confidence inputs, return safe inset/full-frame fallback quad with `auto_detected: false`, never raising unhandled OpenCV exceptions; surface clear UI notice. | `API-07` / `app/detection/` + UI `Alert` | Pytest Edge-Case Suite + Vitest |
| **F23** | Automatic Cropping | V1 | High | Isolate detected document interior discarding surrounding background; optional clamped 1–5 px perimeter margin trim. | `API-08` / `app/scanner/` | Pytest + Integration |
| **F24** | Perspective Transformation | V1 | High | Rectify tilted/skewed/keystone photos to orthogonal rectangles using `INTER_CUBIC` / `INTER_LANCZOS4`; guard singular matrices and max target dims. | `API-08` / `app/scanner/` | Pytest Unit + Integration |
| **F25** | Four-Point Homography | V1 | High | Compute `float64` 3×3 homography (`cv2.getPerspectiveTransform`), validate determinant/condition number, apply `cv2.warpPerspective`; `< 2 px` reprojection error on synthetic quads. | `API-08` / `app/scanner/` | Pytest Unit |
| **F28** | Resolution Preservation | V1 | High | Inverse-map working-res corners back to full-res `originals/` buffer (`ARCH-03`) and warp full-res pixels (never capping at working res, bounded by max-pixel cap). | `API-08` / `app/scanner/` | Pytest Integration (12 MP test) |
| **F30** | Scan Preview | V1 | High | Encode fast screen-sized preview of warped/enhanced scan (`GET .../images/{id}?variant=warped\|enhanced`); display in frontend preview pane before download. | `API-05`, `API-08`, `API-09` + UI | Vitest + Pytest API |
| **F31** | Rescan | V1 | High | Re-run warp and enhancement non-destructively from immutable EXIF-normalized source (`ARCH-06`) with zero compounding resampling/compression loss. | `API-08`, `API-09` + UI | Pytest Integration (5× rescan test) |
| **F32** | Original Mode | V1 | High | Passthrough returning rectified pixel buffer unmodified (zero unintended color/brightness shift). | `API-09` / `app/enhancement/` | Pytest Unit (exact array equality) |
| **F33** | Colour Mode | V1 | High | Color-preserving enhancement in LAB `L*` / HSV `V` brightening paper & improving legibility while preserving colored ink/stamps; handles grayscale inputs safely. | `API-09` / `app/enhancement/` | Pytest Unit + Visual Check |
| **F34** | Grayscale Mode | V1 | High | Perceptual luminance conversion returning contiguous 2D `uint8` image; safe on already-grayscale inputs. | `API-09` / `app/enhancement/` | Pytest Unit |
| **F36** | Otsu Threshold | V1 | High | Global Otsu binarization (`cv2.THRESH_OTSU`) producing `{0, 255}` binary output; handles flat/constant blank images safely. | `API-09` / `app/enhancement/` | Pytest Unit |
| **F37** | Brightness Adjustment | V1 | High | Bounded intensity shift clipped to `[0, 255]` (`uint8`, zero wraparound); Pydantic rejects out-of-range values (`422`). | `API-09` / `app/enhancement/` + UI | Pytest Unit + Vitest |
| **F38** | Contrast Adjustment | V1 | High | Bounded linear/midpoint contrast scaling (`alpha` gain) clipped to `[0, 255]`; Pydantic validates positive bounded `alpha` (`422`). | `API-09` / `app/enhancement/` + UI | Pytest Unit + Vitest |
| **F42** | Sharpening | V1 | Medium | Controlled unsharp masking on luminance with bounded strength (`422` if invalid) to prevent dark ringing halos. | `API-09` / `app/enhancement/` + UI | Pytest Unit |
| **F72** | JPEG Export | V1 | High | Export scan as `.jpg` (`FF D8 FF`) with default quality `90` (configurable within valid bounds), white-composited alpha, EXIF privacy stripped. | `API-19` / `app/export/` | Pytest Unit + Integration |
| **F73** | PNG Export | V1 | High | Export scan as lossless `.png` (`89 50 4E 47`) stripping private metadata chunks while preserving exact pixels. | `API-19` / `app/export/` | Pytest Unit + Integration |
| **F74** | PDF Export | V1 | High | Single-page standards-compliant `%PDF-` document sized to aspect ratio or `A4`/`Letter`/`Auto`; verified page count `1`. | `API-19` / `app/export/` | Pytest Unit + Integration |
| **F80** | Individual Download | V1 | High | Generate export via `POST .../export` and stream via `GET .../exports/{export_id}` with MIME type, `Content-Disposition: attachment`, session confinement, and sanitized filename. | `API-19`, `API-20` + UI | Pytest API + Vitest |

### 3.2 SRS v1.3 Cross-Reference Conflicts & Boundary Notes (Reconciled)

| Item | Conflict / Ambiguity Identified | Phase 6 Handling |
| :--- | :--- | :--- |
| **`F26` (Orientation Correction)** | Prompt §3B mentions *"Orientation correction"*, while SRS v1.3 marks **`F26` as Release `V2` (Phase 7)**. Only `F23–F25, F28, F30–F31` are V1/Phase 6. | **Phase 6 does NOT implement `F26`** (orientation policy selector or lossless 90°/180°/270° rotation controls). Phase 6 relies on existing EXIF orientation normalization at upload (`upload_validator.py`) and preserves portrait/landscape corner ordering (`F13–F15`). |
| **`F20` (Confidence Scoring)** | Prompt §3A mentions *"Detection confidence"*, while SRS v1.3 marks full calibrated **`F20` as Release `V2` (Phase 7)**, even though V1 `F10` outputs `confidence` and `F22` thresholds it. | Phase 6 returns a **minimal, bounded `[0.0, 1.0]` heuristic scalar `confidence`** strictly to satisfy `F10`/`F21`/`F22` contracts. Full multi-cue calibration and `needs_manual_review` calibration audits remain in Phase 7. |
| **`F55` (Manual Detection Fallback)** | SRS v1.3 marks `F55` as Release `V1` and references it inside `F22`, **but** manual corner dragging (`F45–F54`) is assigned to Phase 7. | Phase 6 implements the **non-drag fallback part** of `F22`/`F55`: returning a safe inset/full-frame fallback quad with `auto_detected: false`, displaying a clear warning (`"Automatic boundary uncertain"`), and allowing the user to proceed with a full-page scan/export rather than blocking. Interactive corner dragging stays in Phase 7. |
| **`F01` (BMP/TIFF Upload)** | SRS v1.3 lists JPEG, PNG, BMP, TIFF, WebP; live Phase 4 backend supports `JPEG`/`PNG`/`WEBP` only (`config.py:153,220`). | Retained as accepted Phase 5 residual (`F01: PARTIAL`). Do not expand upload formats in Phase 6 without separate security/validation approval. |
| **API ID Numbering** | SRS v1.3 uses `API-01–API-20`; Phase 4 comments use draft v1.4 IDs (`API-01–API-27`). | Identify routes by **HTTP method + path** and **SRS v1.3 ID** (`API-05`, `API-07`, `API-08`, `API-09`, `API-19`, `API-20`). |
| **Error Envelope Correlation Field** | SRS v1.3 §25 says `error.request_id`; live Phase 4 backend emits `error.correlation_id` (+ `X-Request-ID` header). | Reuse existing Phase 4 `ErrorDetail` (`correlation_id`) and Phase 5 `errorMessages.ts` fallback handling without breaking existing contracts. |
| **`F17` (Clipped Document Flag)** | `F10` output schema includes `is_clipped`, while full clipped-document detection (`F17`) is Release `V2` (Phase 7). | Phase 6 schema includes `is_clipped: bool = False` for wire-contract stability, without implementing Phase 7 clipped-safety heuristics. |

---

## 4. Existing Implementation and Dependency Assessment

### 4.1 Backend Infrastructure (Verified On Disk)
- **Existing empty scaffold directories** ready for Phase 6 modules: `backend/app/detection/`, `backend/app/scanner/`, `backend/app/enhancement/`, `backend/app/export/` (currently empty; no code to migrate or overwrite).
- **Existing routers (`backend/app/api/router.py`):** Mounts `health_router`, `sessions_router`, `jobs_router` under `/api/v1`. Ready to add a focused `scanning_router` (or extend `sessions_router` cleanly) for `API-07`, `API-08`, `API-09`, `API-19`, `API-20`.
- **Existing session & lease safety (`sessions.py`, `session_manager.py`):**
  - `_run_thread_holding_lease()` executes blocking CPU work in `asyncio.to_thread()` with timeout shielding and safe lease transfer on cancel/timeout. **Reuse directly** for detection, warping, enhancement, and export.
  - `_LeaseReleasingFileResponse` guarantees idempotent lease release on all response termination paths with `Cache-Control: no-store`. **Reuse directly** for preview variants and export downloads.
  - `resolve_confined_path()` and `atomic_write_bytes()` enforce path confinement and atomic writes inside session temp dirs.
  - `session_manager.py` owns session ACLs (Windows NTFS verified live), idle/max TTLs, ownership isolation, and cleanup.
- **Existing readiness probe (`readiness.py:62-112`):**
  - `_default_classical_cv_probe()` checks `("cv2", "numpy", "PIL")`, imports each module, and runs `cv2.GaussianBlur(np.zeros((4, 4), np.uint8), (3, 3), 0)`.
  - Currently returns `503 not_ready` (`reason: "missing:cv2,numpy"`). Installing `cv2` + `numpy` transitions `GET /api/v1/ready` to **`200 ready`** with **zero changes to `readiness.py`**!
- **Existing config limits (`config.py:141-162`):**
  - `max_upload_bytes = 25 MiB`, `max_image_width = 12000`, `max_image_height = 12000`, `max_image_pixels = 40_000_000` (40 MP), `request_timeout_seconds = 30.0`, `allowed_image_formats = ("JPEG", "PNG", "WEBP")`.
- **Existing Python environment (Verified Read-Only):**
  - Both global Python and `backend/.venv` run **Python `3.13.15`** (Windows).
  - **`backend/.venv` packages:** `pillow==12.3.0` present; `opencv-*`, `numpy`, `scipy`, `scikit-image` **NOT INSTALLED**.
  - **Global Python packages (do NOT copy blindly):** has **dual conflicting OpenCV wheels** (`opencv-python==5.0.0.93` + `opencv-contrib-python==5.0.0.93`), `numpy==2.2.6`, `pillow==12.3.0`, `scipy==1.15.3`, `scikit-image==0.26.0`.

### 4.2 Frontend Foundation (Verified On Disk)
- **Existing workspace (`ScannerWorkspace.tsx`):** Clean 2-column responsive layout (`lg:grid-cols-[minmax(0,1fr)_320px]`) with `<ImagePreview />`, `<ImageActionsBar />`, and right `<aside>` slot.
- **Reserved extension point (`ImagePreview.tsx:12,93`):** Already accepts `overlaySlot?: ReactNode` positioned inside the exact `relative flex max-w-full items-center justify-center` wrapper around the `<img>`! Ideal for a responsive SVG `DetectionOverlay`.
- **Existing actions note (`ImageActionsBar.tsx:90-93`):** Displays placeholder note *"Document scanning, corner detection, and processing controls are scheduled for Phase 6+."* — replace with real Scan/Detect actions.
- **Existing API client & utilities (`api.ts`, `types/api.ts`, `errorMessages.ts`):** Uses `VITE_API_BASE_URL ?? ''`, `encodeURIComponent()`, `X-Request-ID`, `AbortSignal` + timeout, `ApiClientError`, and `as const` union types (`erasableSyntaxOnly: true`, `"strict": true`). Extend cleanly; keep existing zero-arg `getHealth()` and upload/replace/remove contracts intact.

### 4.3 Evaluation Framework (`evaluation/`)
- **Clean provider boundary (`evaluation/pipelines/provider.py`):** `PredictionProvider` ABC takes `EvaluationSample` and returns `DetectionPrediction | ProviderResponse`.
- **Deterministic orchestrator (`evaluation/pipelines/runner.py`):** Reuses Stage 1–4 contracts, geometry validation (`validate_quadrilateral`), IoU (`compute_quadrilateral_iou`), cyclic normalized corner error (`compute_corner_error`), and dataset aggregation.
- **Hard licensing gate (`evaluation/benchmarks/licensing.py`, `scripts/benchmark/run_benchmark.py`):** Enforces structured D7 evidence and keeps real-dataset execution disabled (`REAL_DATASET_RUNNER_NOT_AUTHORIZED`).

---

## 5. Phase 3 Evidence Review and Detector-Selection Decision

### 5.1 Repository Evidence Audit

| Question | Verified Finding |
| :--- | :--- |
| **Which candidate CV pipelines (Group A–D) have been implemented?** | **NONE.** Zero Group A–D classical detector implementations exist in `backend/`, `evaluation/`, or `scripts/`. |
| **Which candidate pipelines have been benchmarked?** | **NONE.** `scripts/benchmark/run_benchmark.py` contains only `_SyntheticDryRunProvider` (a hardcoded 4-ID dictionary `_QUAD_MAP` testing harness plumbing). |
| **Do any `results/benchmarks/` outputs exist?** | **NO.** There is no `results/` directory in the repository. |
| **Synthetic vs. real-dataset results?** | **Synthetic harness verification only** (`102/102` unit tests, `0.492s` CLI dry-run validating JSON/CSV reporting, licensing gate, and metrics math). **Zero real-dataset detection accuracy, IoU, corner-error, or latency numbers exist.** |
| **MIDV-500 licensing status (`M2`)?** | **`UNVERIFIED`.** `documents.pdf` is not present locally; `datasets/audit/phase3_step2/dataset_licensing_register.csv` marks it *"Pending dataset-level licensing verification"*. |
| **Mendeley (`x3nm4cxr83-3`) licensing status?** | Reported `CC BY 4.0` in `dataset_licensing_register.csv`, but release-page confirmation for all images/CSV annotations remains listed as an unresolved question; **not cleared** for automated real-dataset runner execution (`REAL_DATASET_RUNNER_NOT_AUTHORIZED`). |
| **SmartDoc 2015 status (`D6`)?** | **Deferred** (local acquisition not confirmed). |
| **Sufficient evidence to lock a production detector?** | **NO.** Declaring any detector "benchmark-selected winner" would violate §4 of the planning mandate and SRS v1.3 §17.6/§28. |

### 5.2 Blocker & Compliant Resolution Path

**Blocker ID: `BLK-P6-01` — Unmet Phase 3 Detector-Selection Gate**
Because no real classical CV candidate pipeline has been benchmarked on a licensed dataset, **Phase 6 cannot lock a final production detector today**.

**Compliant Resolution (Two-Option Gate for User Approval):**

- **Option A — Recommended (Decoupled Development + Provisional Baseline, Lock-In Gated):**
  1. Design `backend/app/detection/` around a clean, pluggable **`BaseDocumentDetector` protocol** matching `ARCH-01` (strictly non-Sobel/Canny primary detectors, zero DL) and `ARCH-02` (pluggable stage composition: preprocessing → segmentation/edge-line extraction → contour/quad scoring → corner ordering).
  2. Implement Phase 6 infrastructure (`opencv-python-headless` + `numpy`, `scanner/`, `enhancement/`, `export/`, API routes, frontend integration, synthetic tests) plus a **clearly labelled `PROVISIONAL / NON-LOCKED` classical V1 detector baseline** (e.g., adaptive/Otsu illumination-normalized segmentation + morphological closing + convex hull + `approxPolyDP` quad extraction — zero Sobel/Canny primary edge detectors) so the end-to-end V1 pipeline is testable against synthetic fixtures.
  3. Wrap candidate detectors behind a thin `evaluation/pipelines/provider.py` adapter (`PredictionProvider`) so **as soon as licensing is cleared** (or on user-authorized local synthetic stress benchmarks), at least 2–3 complete Group A–C classical pipelines (e.g., Segmentation+Contour, Morphological+Line/LSD intersection, Combined Fallback) can be compared quantitatively using the exact Phase 3 harness.
  4. **Phase 6 closure remains explicitly gated on `BLK-P6-01`**: final production detector lock-in requires either (a) licensed real-dataset benchmark evidence clearing `M2`/D7, or (b) an explicit user-signed governance waiver authorizing a provisional synthetic-verified V1 detector pending future dataset clearance.
- **Option B — Strict Hold Before Any Detection Code:**
  - Pause all Phase 6 implementation until MIDV-500 licensing (`documents.pdf`) and/or Mendeley release-page verification are formally cleared, `REAL_DATASET_RUNNER_NOT_AUTHORIZED` is lifted under separate authorization, and Phase 3 candidate benchmarks complete and write `results/benchmarks/`.

> [!WARNING]
> **Explicit Compliance Note:** Under Option A, documentation and code MUST label any V1 classical detector as **`provisional` / `pending_phase3_evidence`** — never as a benchmark-selected winner. No real-dataset benchmark execution or bypass of `REAL_DATASET_RUNNER_NOT_AUTHORIZED` is authorized by this plan.

---

## 6. Proposed Architecture and Data Flow

### 6.1 Modular-Monolith Backend Extensions

Keep the existing FastAPI modular monolith (`backend/app/`) with zero microservices, databases, Redis, or Celery:

```mermaid
flowchart LR
    UI["React Workspace (Phase 5 + Phase 6 Controls)"]
    API["FastAPI Router (/api/v1/sessions/{sid}/...)"]
    SM["SessionManager + Operation Leases (Phase 4)"]
    DET["app/detection/ (ARCH-01/02, F10, F13-F15, F22)"]
    SCN["app/scanner/ (ARCH-03/06, F23-F25, F28, F30-F31)"]
    ENH["app/enhancement/ (F32-F34, F36-F38, F42)"]
    EXP["app/export/ (F72-F74, F80)"]
    DISK["Session Temp Dir: originals/ | cache/ | exports/"]
    EVAL["evaluation/pipelines/ (PredictionProvider Adapter)"]

    UI <--> API
    API --> SM
    API --> DET
    API --> SCN
    API --> ENH
    API --> EXP
    DET --> DISK
    SCN --> DISK
    ENH --> DISK
    EXP --> DISK
    DET -.adapter.-> EVAL
```

### 6.2 Session Storage Layout (Extending Existing Confined Directory)

Per SRS v1.3 §21.2, each existing `<temp_root>/sessions/<session_id>/` directory gains scoped subdirectories created lazily via `resolve_confined_path()` + `atomic_write_bytes()` (inheriting existing Windows NTFS ACLs / POSIX permissions and automatic TTL/delete cleanup):

- `originals/<image_id>.<ext>` — **Immutable** EXIF-normalized upload (existing). Never overwritten during rescan (`ARCH-06`, `F31`).
- `cache/<image_id>/warped.png` — Cached lossless full-res perspective-corrected buffer (invalidated when corners change on rescan; reused by enhancement sliders for fast `F37/F38/F42` updates).
- `cache/<image_id>/warped_preview.jpg` — Bounded screen-sized preview (max long edge `1600 px`, quality `85`) for fast `F30` UI rendering.
- `cache/<image_id>/enhanced.png` — Latest full-res enhanced buffer matching active enhancement config.
- `cache/<image_id>/enhanced_preview.jpg` — Screen-sized preview of enhanced buffer.
- `exports/<export_id>.<jpg|png|pdf>` — Generated downloadable artifact (`F72–F74, F80`), tracked in-memory per session record with original sanitized filename and MIME type.

All artifacts are automatically removed when:
- `DELETE /api/v1/sessions/{sid}/images/{iid}` deletes an image (removes `originals/<image_id>.*`, `cache/<image_id>/`, and any `exports/` bound to that `image_id`).
- `DELETE /api/v1/sessions/{sid}` or TTL reaper deletes the entire session directory.

### 6.3 End-to-End Request Flow

1. **Upload (existing Phase 4/5):** `POST /api/v1/sessions/{sid}/images` → stores immutable EXIF-normalized image.
2. **Detect (`API-07`):** `POST /api/v1/sessions/{sid}/images/{iid}/detect` → loads image, downscales aspect-preserving working copy (max long edge `1024 px`), runs pluggable classical detector (`ARCH-01/02`), maps corners back to full-res continuous/clamped image coords (`[TL, TR, BR, BL]`), validates convexity/non-self-intersection (`F15`), falls back to safe inset quad (`auto_detected: false`) on failure (`F22`).
3. **Scan / Warp (`API-08`):** `POST /api/v1/sessions/{sid}/images/{iid}/scan` → validates 4 corners (`F15`/non-degenerate/bounded), computes `float64` 3×3 homography (`F25`) on **full-res** `originals/` (`F28`), optionally trims 1–5 px margin (`F23`), warps with `INTER_CUBIC` (`F24`), guards max output pixels, writes `warped.png` + `warped_preview.jpg`, clears stale `enhanced.*`.
4. **Enhance (`API-09`):** `POST /api/v1/sessions/{sid}/images/{iid}/enhance` → loads cached `warped.png` (`ARCH-06`), applies mode (`original|colour|grayscale|otsu`), `brightness`, `contrast`, `sharpen` (`F32–F34, F36–F38, F42`), writes `enhanced.png` + `enhanced_preview.jpg`. (Can run repeatedly without re-warping.)
5. **Preview (`API-05` extended):** `GET /api/v1/sessions/{sid}/images/{iid}?variant=original|warped|warped_preview|enhanced|enhanced_preview` → streams via `_LeaseReleasingFileResponse` with `Cache-Control: no-store`. Default omitted `variant` keeps existing `original` behavior verbatim.
6. **Export (`API-19` & `API-20`):**
   - `POST /api/v1/sessions/{sid}/export` → encodes latest `enhanced.png` (falling back to `warped.png`) into JPEG (`F72`), PNG (`F73`), or single-page PDF (`F74`), strips EXIF/private metadata, sanitizes filename, writes `exports/<export_id>.<ext>`, returns `201 { export_id, download_url, size_bytes, filename, format }`.
   - `GET /api/v1/sessions/{sid}/exports/{export_id}` → streams file via `_LeaseReleasingFileResponse` with `Content-Type`, `Content-Disposition: attachment; filename="..."`, and `Cache-Control: no-store`.

---

## 7. Backend Implementation Scope

### 7.1 New Backend Modules

| Package / File | Responsibilities |
| :--- | :--- |
| `app/detection/geometry.py` | Pure-NumPy/OpenCV geometry helpers: cyclic permutation-invariant `[TL, TR, BR, BL]` corner ordering (`F15`, 24-permutation verified), signed area, convexity check, self-intersection check, coordinate scaling (working → full res), safe inset fallback quad builder (`F22`). |
| `app/detection/base.py` | `DetectionResult` dataclass and `BaseDocumentDetector` protocol (`ARCH-01/02`) with explicit `pipeline_id`, `pipeline_version`, and `is_provisional` metadata. |
| `app/detection/classical.py` | Provisional CPU-first classical V1 detector(s) (strictly **no** Sobel/Canny primary edge detectors and **no** DL): illumination normalization, adaptive/Otsu binarization, morphological close/open, contour extraction, convex hull + `approxPolyDP` quad extraction, aspect/orientation-neutral portrait & landscape scoring (`F13–F14`), minimal `[0.0, 1.0]` scalar confidence, safe failure fallback (`F22`). |
| `app/detection/__init__.py` | Public exports and factory (`get_active_detector()`). |
| `app/scanner/homography.py` | Full-res `float64` 3×3 homography solver (`cv2.getPerspectiveTransform`), determinant & condition-number guard (`F25`), target rectangle dimension estimator (aspect-preserving, max-pixel capped), optional 1–5 px margin trim (`F23`), `cv2.warpPerspective` with `INTER_CUBIC` (`F24`, `F28`). |
| `app/scanner/service.py` | Orchestrates loading immutable `originals/`, running warp, generating `warped.png` + `warped_preview.jpg`, and supporting lossless repeated rescan (`F31`). |
| `app/scanner/__init__.py` | Public exports. |
| `app/enhancement/pipeline.py` | Pure V1 enhancements (`F32–F34, F36–F38, F42`): `original`, `colour` (LAB `L*` preserving chroma; handles grayscale input), `grayscale` (contiguous 2D `uint8`), `otsu` (`{0, 255}` safe on flat images), `brightness` (`[-100, 100]` clipped `uint8`), `contrast` (`[0.5, 2.5]` bounded `alpha`), `sharpen` (`[0.0, 2.0]` unsharp mask). Zero Phase 7 filters (`adaptive`, `clahe`, `shadow`, `denoise`). |
| `app/enhancement/__init__.py` | Public exports. |
| `app/export/encoder.py` | JPEG (`F72`, RGB/L conversion, alpha→white composite, quality `90` default, EXIF strip), PNG (`F73`, lossless, metadata strip), single-page PDF (`F74`, Pillow PDF writer, `A4`/`Letter`/`Auto` page sizing, valid `%PDF-` 1-page check), filename sanitization (no traversal/CRLF/reserved names). |
| `app/export/__init__.py` | Public exports. |
| `app/api/scanning.py` | REST router for `API-07` (`/detect`), `API-08` (`/scan`), `API-09` (`/enhance`), `API-19` (`/export`), `API-20` (`/exports/{export_id}`), reusing `_run_thread_holding_lease()`, `_LeaseReleasingFileResponse`, `PrincipalDep`, and structured `ErrorResponse`. |

### 7.2 Targeted Updates to Existing Backend Files
- `app/api/router.py`: Register `scanning_router`.
- `app/api/sessions.py`: Add optional validated `variant` query parameter to `GET /api/v1/sessions/{sid}/images/{iid}` (`API-05`) serving `original` (default), `warped`, `warped_preview`, `enhanced`, `enhanced_preview`; ensure `DELETE .../images/{iid}` also cleans `cache/<image_id>/` and bound exports.
- `app/models/schemas.py`: Add strict Pydantic v2 (`extra="forbid"`) DTOs for detect, scan, enhance, and export requests/responses (including strict bounds checking returning HTTP `422`).
- `app/services/session_manager.py`: Track lightweight per-image scan/cache metadata and per-session `exports` map (confined paths, owner-isolated, cleaned on delete/expiry).
- `app/core/config.py`: Add bounded CV processing settings (`detection_working_max_dim = 1024`, `preview_max_dim = 1600`, `default_jpeg_quality = 90`, `max_warp_pixels = 40_000_000`).

### 7.3 Evaluation Adapter (Phase 3 Integration)
- Add `evaluation/pipelines/backend_adapter.py` implementing `PredictionProvider` around `app/detection/base.py` so any candidate classical detector can run against the Phase 3 synthetic harness (`evaluation/pipelines/runner.py`) without altering any historical Phase 3 files or disabling D7 licensing gates.

### 7.4 CPU Performance & Memory Considerations
- Always run OpenCV work in `asyncio.to_thread()` via `_run_thread_holding_lease()` to avoid blocking the FastAPI event loop.
- Cap working-resolution detection buffer at `1024 px` max side (`ARCH-03`) for low latency and predictable RAM.
- Cap warped output dimensions against `max_image_pixels` (40 MP) and reject extreme degenerate aspect ratios (`HTTP 422`).
- Release intermediate NumPy arrays promptly after writing atomic cache files; keep only compressed files on disk (never hold decoded 12–40 MP arrays inside `SessionManager` memory).
- Use `cv2.setNumThreads` cleanly or document single/multi-thread behavior for deterministic Phase 3 benchmarking.
- **Note on cooperative cancellation (`F4-14`):** Retain existing Phase 4 residual documentation that asyncio cannot instantaneously preempt in-process C/OpenCV calls mid-execution; bounded working-res and pixel caps bound worst-case execution time well within `request_timeout_seconds`.

---

## 8. Frontend Implementation Scope

Reuse the closed Phase 5 React 19 + TypeScript 6 + Tailwind v4 architecture without rewriting `AppShell`, `ThemeContext`, `NotificationContext`, `SessionContext`, `DropZone`, or `useDocumentUpload`.

### 8.1 New Frontend Modules
- `src/hooks/useDocumentScanner.ts`: Orchestrates Phase 6 single-image scanning workflow (`detect`, `scan`, `enhance`, `rescan`, `exportDocument`) with `AbortController` cancellation, loading/busy states, error mapping via existing `errorMessages.ts`, session-expiry handling, and reset on image replace/remove/session reset.
- `src/components/workspace/DetectionOverlay.tsx`: Responsive SVG vector overlay mounted inside `ImagePreview.overlaySlot`. Scales `[TL, TR, BR, BL]` coordinates to rendered image `viewBox`, draws crisp polygon border and numbered `1..4` corner badges, and uses non-color-only styling (dashed border + label for `auto_detected: false` fallback).
- `src/components/workspace/ScanControlsPanel.tsx`: Right-sidebar card housing V1 controls:
  - Mode selector (`Original`, `Colour`, `Grayscale`, `Otsu`) (`F32–F34, F36`).
  - Accessible range sliders (`Brightness` `-100..100`, `Contrast` `0.5..2.5`, `Sharpening` `0.0..2.0`) (`F37, F38, F42`) with numeric readouts, debounced apply (e.g., `200 ms`) or explicit Apply/Reset buttons.
  - Export controls: format (`JPEG`, `PNG`, `PDF`), PDF page size (`Auto`, `A4`, `Letter`), JPEG quality (`90` default), optional filename input, and Download button (`F72–F74, F80`).
  - Accessible `min-h-11` targets, `focus-visible` rings, Light/Dark contrast parity.

### 8.2 Targeted Updates to Existing Frontend Files
- `src/types/api.ts`: Add Phase 6 DTOs (`CornerPoint`, `DetectResponse`, `ScanRequest`, `ScanResponse`, `EnhanceMode`, `EnhanceRequest`, `EnhanceResponse`, `ExportFormat`, `PdfPageSize`, `ExportRequest`, `ExportResponse`) using `as const` arrays + string unions (no TS `enum`).
- `src/services/api.ts`: Add `detectDocument()`, `scanDocument()`, `enhanceDocument()`, `exportDocument()`, `buildVariantImageUrl()`, and `downloadExport()` reusing existing `requestJson`, `encodeURIComponent`, `X-Request-ID`, timeout, and `ApiClientError` helpers.
- `src/components/workspace/ImageActionsBar.tsx`: Replace the Phase 5 placeholder note with real `Detect & Scan` / `Rescan` primary action button, view toggle (`Original` / `Scanned` when a scan exists), while keeping `Replace image` and `Remove image` intact.
- `src/components/workspace/ScannerWorkspace.tsx`: Wire `useDocumentScanner` for the active image, render `DetectionOverlay` via `ImagePreview.overlaySlot` when viewing the original image with detection corners, swap preview to `enhanced_preview` / `warped_preview` when viewing the scanned result (`F30`), surface `F22`/`F55` fallback warning banner when `auto_detected: false`, and mount `ScanControlsPanel` in the right `<aside>`. Reset scan state cleanly when image is replaced/removed or session resets.
- `src/utils/errorMessages.ts`: Add plain-language mappings for new backend error codes (`invalid_quad`, `singular_homography`, `detection_failed`, `export_failed`, `cv_not_ready`).

---

## 9. Dependency Changes and Compatibility Justification

### 9.1 Proposed Backend Dependencies (`backend/requirements.txt`)

| Package | Action | Recommended Spec | Python 3.13 Compatibility & Justification |
| :--- | :---: | :--- | :--- |
| **`opencv-python-headless`** | **ADD** | Compatible pinned release verified on `cp313-win_amd64` (e.g., evaluate `4.11.x` / `4.12.x` vs. `5.0.0.93` during Stage 1 install gate — **do NOT assume `5.0.0.93` until checked against PyPI/ABI**) | **Single OpenCV wheel only.** Headless avoids unnecessary GUI/Qt/X11 native dependencies in a FastAPI server. **Never install both `opencv-python` and `opencv-contrib-python`** (unlike the global Python environment, which currently has both!). Provides `cv2.GaussianBlur`, `threshold`/`THRESH_OTSU`, `morphologyEx`, `findContours`, `convexHull`, `approxPolyDP`, `getPerspectiveTransform`, `warpPerspective`, `cvtColor`. |
| **`numpy`** | **ADD** | Compatible pinned release matching chosen OpenCV wheel (e.g., `2.2.x` — global Python already runs `numpy==2.2.6` on Python 3.13.15) | Required runtime dependency of OpenCV; provides `float64` homography math, geometry checks, and image array ops. |
| `pillow` | KEEP | `==12.3.0` (already installed) | Already handles upload decoding, EXIF stripping, JPEG/PNG encoding, and single-page PDF export (`Image.save(..., format="PDF")`). **No separate PDF library (`reportlab`/`fpdf`/`pymupdf`) needed for V1 single-page PDF (`F74`).** |
| `scipy` / `scikit-image` | **DO NOT ADD** | — | Not needed for V1 core scanning (needed only if Phase 7/Group D Active Contours or Graph Segmentation require them). Keeps wheel footprint minimal. |
| `torch` / `pytesseract` | **DO NOT ADD** | — | Explicitly excluded from Phase 6 (DL / OCR). |

> [!NOTE]
> **Wheel Selection Check (Stage 1 Prerequisite):** During Stage 1 (only after user approval), verify exact PyPI `cp313-win_amd64` wheel availability for a single `opencv-python-headless` + `numpy` pair, confirm zero dependency conflicts with `python -m pip check`, and verify `GET /api/v1/ready` returns `HTTP 200` (`status: "ready"`, `classical_cv.state: "operational"`).

### 9.2 Frontend Dependencies (`frontend/package.json`)
- **Zero new dependencies required.** SVG overlays, range sliders, view toggles, and Blob downloads use native React 19, HTML5, Tailwind CSS v4, and browser APIs.

---

## 10. Exact Proposed Files to Create or Modify

### 10.1 Backend — Create (12 source + 5 test + 1 adapter = 18 files)
**Source:**
- `backend/app/detection/__init__.py`
- `backend/app/detection/base.py`
- `backend/app/detection/geometry.py`
- `backend/app/detection/classical.py`
- `backend/app/scanner/__init__.py`
- `backend/app/scanner/homography.py`
- `backend/app/scanner/service.py`
- `backend/app/enhancement/__init__.py`
- `backend/app/enhancement/pipeline.py`
- `backend/app/export/__init__.py`
- `backend/app/export/encoder.py`
- `backend/app/api/scanning.py`

**Evaluation Adapter:**
- `evaluation/pipelines/backend_adapter.py`

**Tests:**
- `backend/tests/test_detection.py`
- `backend/tests/test_scanner.py`
- `backend/tests/test_enhancement.py`
- `backend/tests/test_export.py`
- `backend/tests/test_scanning_api.py`

### 10.2 Backend — Modify (6 files)
- `backend/requirements.txt` *(add pinned `opencv-python-headless` + `numpy` only)*
- `backend/app/core/config.py` *(add bounded CV/preview/export settings)*
- `backend/app/models/schemas.py` *(add Phase 6 request/response DTOs)*
- `backend/app/services/session_manager.py` *(add cache/export tracking & cleanup)*
- `backend/app/api/sessions.py` *(add `variant` query param on `API-05` + cache/export cleanup on `DELETE`)*
- `backend/app/api/router.py` *(mount `scanning_router`)*

*(Note: `backend/app/services/readiness.py` requires **no** edits.)*

### 10.3 Frontend — Create (3 source + 3 test = 6 files)
**Source:**
- `frontend/src/hooks/useDocumentScanner.ts`
- `frontend/src/components/workspace/DetectionOverlay.tsx`
- `frontend/src/components/workspace/ScanControlsPanel.tsx`

**Tests:**
- `frontend/src/hooks/useDocumentScanner.test.tsx`
- `frontend/src/components/workspace/DetectionOverlay.test.tsx`
- `frontend/src/components/workspace/ScanControlsPanel.test.tsx`

### 10.4 Frontend — Modify (5 existing source + 2 existing test = 7 files)
- `frontend/src/types/api.ts`
- `frontend/src/services/api.ts`
- `frontend/src/utils/errorMessages.ts`
- `frontend/src/components/workspace/ImageActionsBar.tsx`
- `frontend/src/components/workspace/ScannerWorkspace.tsx`
- `frontend/src/services/api.test.ts` *(add tests for new endpoints)*
- `frontend/src/components/workspace/ScannerWorkspace.test.tsx` *(add Phase 6 workflow integration tests)*

---

## 11. Implementation Stages (4 Substantial Stages)

| Stage | Name | Scope | Exit Gate |
| :---: | :--- | :--- | :--- |
| **Stage 1** | **CV Environment & Core CV Modules** | Install single `opencv-python-headless` + `numpy` into `backend/.venv`; verify `pip check` & `/api/v1/ready` `200 ready`. Implement `app/detection/` (pluggable protocol, geometry, provisional classical V1 detector pending `BLK-P6-01`), `app/scanner/` (full-res homography + warp), `app/enhancement/` (V1 modes + sliders), and `app/export/` (JPEG/PNG/PDF + filename sanitization). Add unit test suites (`test_detection`, `test_scanner`, `test_enhancement`, `test_export`). | All new CV unit tests pass; existing `71` backend tests stay green; `200 /ready`; Ruff clean. |
| **Stage 2** | **REST API Integration & Evaluation Adapter** | Add Pydantic schemas, config settings, session cache/export tracking & cleanup, `app/api/scanning.py` (`API-07, 08, 09, 19, 20`), `API-05` `variant` param, and `evaluation/pipelines/backend_adapter.py`. Add `test_scanning_api.py` covering full lifecycle, ownership isolation, `422` validation, `404` missing, and cleanup. | All backend tests green; API smoke check via Uvicorn passes (upload → detect → scan → enhance → preview → export → download → delete). |
| **Stage 3** | **Frontend Scanning Workflow Integration** | Extend `types/api.ts`, `services/api.ts`, `errorMessages.ts`. Build `useDocumentScanner`, `DetectionOverlay` (`overlaySlot`), and `ScanControlsPanel`. Integrate into `ImageActionsBar` & `ScannerWorkspace`. Add/update Vitest suites. | `tsc --noEmit`, `npm run lint`, `npm test`, and `npm run build` all pass with zero errors/warnings. |
| **Stage 4** | **End-to-End Verification & Phase 6 Closure Review** | Run full backend (`pytest`, `ruff`, `pip check`), frontend (`tsc`, `eslint`, `vitest`, `build`), evaluation harness synthetic check (`backend_adapter` + `evaluation/tests`), and live end-to-end Uvicorn + API/download verification (JPEG/PNG/PDF magic bytes, 12 MP full-res warp check, 5× rescan invariance, EXIF strip check). Reconcile `BLK-P6-01` detector-selection status and produce Phase 6 closure report. | All automated & live checks pass; `BLK-P6-01` formally resolved or explicitly waived; user approves closure. |

---

## 12. Testing and Verification Strategy

### 12.1 Synthetic Fixtures (Deterministic, Generated In-Memory)
No external or copyrighted images added to the repository. Pytest fixtures generate deterministic NumPy/Pillow images:
- **Portrait document** (e.g., 1600×2200 dark background, tilted bright A4-ratio page with crisp corner markers & text bars).
- **Landscape document** (e.g., 2200×1600 dark background, tilted wide card/sheet).
- **12 MP high-resolution document** (e.g., 4000×3000) to verify `F28` full-res warp is not capped at working res.
- **Colour document** with red/blue ink stamps & logos to verify `F33` chroma preservation.
- **Edge/failure cases:** all-black, all-white, flat gray, pure random noise, tiny image (`8×8`), RGBA transparent image (for JPEG white compositing).
- **Degenerate quads:** collinear points, bowtie/self-intersecting quad, out-of-bounds coordinates, zero-area quad.

### 12.2 Test Matrix
- **Detection (`test_detection.py`):** 24-permutation corner-ordering invariance (`F15`), portrait & landscape parity (`F13–F14`), fallback `auto_detected: false` on blank/noise (`F22`), no Sobel/Canny primary detector check (`ARCH-01`).
- **Scanner (`test_scanner.py`):** `float64` homography reprojection error `< 2 px` on synthetic quads (`F25`), singular/collinear guard (`F24`), full-res 12 MP output preservation (`F28`), 5× repeated rescan pixel-identical to single pass (`F31`), margin trim clamping (`F23`).
- **Enhancement (`test_enhancement.py`):** `original` exact array equality (`F32`), `colour` preserves chroma & handles grayscale input (`F33`), `grayscale` 2D `uint8` (`F34`), `otsu` `{0,255}` & flat-image safety (`F36`), `brightness`/`contrast` clipping without wraparound (`F37–F38`), `sharpen` bounds (`F42`).
- **Export (`test_export.py`):** JPEG magic `FF D8 FF`, alpha compositing, EXIF stripped (`F72`); PNG magic `89 50 4E 47`, lossless round-trip (`F73`); PDF `%PDF-` valid 1-page output for `Auto`/`A4`/`Letter` (`F74`); path-traversal / CRLF filename sanitization (`F80`).
- **API & Security (`test_scanning_api.py`):** Full upload → detect → scan → enhance → variant preview → export → download flow; `422` on out-of-range params & bad quads; `404` cross-session/wrong-owner isolation; `Cache-Control: no-store` on previews/exports; cache & export purge on image/session delete; `200 /ready`.
- **Frontend (Vitest):** `DetectionOverlay` SVG scaling & fallback banner (`F21–F22`), `ScanControlsPanel` sliders/modes/export (`F32–F42, F72–F80`), `useDocumentScanner` abort/reset/error handling, `ScannerWorkspace` end-to-end mocked workflow & a11y (`role="status"`/`role="alert"`, `min-h-11`, keyboard operability).
- **Evaluation Integration:** Run `evaluation/tests` (existing `102/102`) + synthetic check invoking `backend_adapter.py` through `run_evaluation_pipeline()`.

---

## 13. Measurable Acceptance Criteria

1. **Readiness:** `GET /api/v1/ready` returns **`HTTP 200`** with `ready: true`, `status: "ready"`, and `engines.classical_cv.state == "operational"` inside `backend/.venv`, with **one** OpenCV wheel (`opencv-python-headless`) and `pip check` clean.
2. **Corner Ordering (`F15`):** `100%` pass across all `24` input vertex permutations on synthetic quads; strictly convex, clockwise `[TL, TR, BR, BL]`.
3. **Homography Accuracy (`F25`):** Reprojection error **`< 2.0 px`** on synthetic perspective-warped rectangles.
4. **Full-Res Preservation (`F28`):** Warping a `4000×3000` (12 MP) synthetic image produces output dimensions reflecting native document pixel span (not capped at `1024 px` working res).
5. **Non-Destructive Rescan (`F31`):** 5 consecutive rescans from the same `image_id` produce **byte/pixel-identical** output to a single-pass scan.
6. **Enhancement Integrity (`F32–F34, F36–F38, F42`):** `original` matches rectified buffer identically; `otsu` outputs strictly `{0, 255}`; no `uint8` wraparound on extreme brightness/contrast; out-of-range params return `422`.
7. **Export Validity (`F72–F74, F80`):** JPEG (`FF D8 FF`, zero camera/GPS EXIF), PNG (`89 50 4E 47`, lossless), PDF (`%PDF-`, exactly 1 page); traversal filenames sanitized; `GET .../exports/{id}` enforces session isolation.
8. **Failure Safety (`F22`):** Blank/all-black/all-white/noise images never raise unhandled exceptions and return valid fallback quad with `auto_detected: false`.
9. **Regression Integrity:** All pre-existing backend (`71`), frontend (`72`), and evaluation (`102`) tests continue to pass alongside new Phase 6 suites; Ruff, ESLint, strict `tsc`, and `vite build` exit `0`.
10. **Detector Gate (`BLK-P6-01`):** Production detector is **not** marked "benchmark-selected winner" without cleared Phase 3 real-dataset evidence or explicit user waiver.

---

## 14. Risks, Blockers, Assumptions, and Mitigations

| ID | Type | Description | Severity | Mitigation |
| :--- | :---: | :--- | :---: | :--- |
| **`BLK-P6-01`** | **Blocker** | No Group A–D classical detector has been implemented or benchmarked on real datasets; MIDV-500 licensing `UNVERIFIED` (`M2`) and real-dataset runner hard-disabled. | **High** | Use pluggable `BaseDocumentDetector` (Option A) with provisional label pending Phase 3 evidence, or hold implementation (Option B). |
| **`R-P6-01`** | Risk | OpenCV wheel mismatch on Python `3.13.15` or dual-wheel conflict (like global Python). | High | Install **only** `opencv-python-headless` inside `backend/.venv`; verify wheel tag, `pip check`, and `GET /api/v1/ready` `200` before coding CV pipelines. |
| **`R-P6-02`** | Risk | Non-Sobel/Canny classical V1 detector underperforms on low-contrast or cluttered real photos (`SRS §29`). | Medium | Combine illumination normalization + adaptive/Otsu thresholding + morphology + contour/hull scoring behind pluggable protocol; guarantee safe `F22` fallback so users are never blocked. |
| **`R-P6-03`** | Risk | Memory spikes on 12–40 MP images during full-res warp + enhancement. | Medium | Cap `max_image_pixels` (40 MP), detect on `1024 px` working frame, store intermediates on disk (atomic cache), release NumPy buffers promptly. |
| **`R-P6-04`** | Risk | Blocking C/OpenCV calls cannot be instantaneously cancelled by asyncio (`F4-14`). | Low | Bound working-res/output pixel caps and run inside `_run_thread_holding_lease()` with timeout shielding. |
| **`R-P6-05`** | Risk | Scope creep into Phase 7 (`F26` orientation, `F35/F39–F41` advanced filters, `F45–F54` corner drag). | Medium | Enforce strict §15 exclusion list in code review and tests. |
| **Assumption** | — | Users run backend locally on Windows/POSIX with `backend/.venv`; single-process in-memory session/export metadata suffices for V1. | — | Preserve Phase 4 session/lease architecture and documented restart non-durability. |

---

## 15. Explicit Exclusions

The following are **explicitly excluded** from Phase 6:
- Deep-learning detection models, PyTorch, CUDA, or ONNX runtime.
- OCR / Tesseract integration (`F123–F129`, Phase 10).
- Phase 7 advanced detection: off-centre (`F11`), arbitrary rotation (`F12`), boundary-touch (`F16`), clipped safety (`F17`), multi-document (`F18`), irregular/active-contour (`F19`), calibrated confidence (`F20`).
- Phase 7 scanning/editing: full orientation policy & 90° rotation (`F26`), perspective aspect-ratio fitting (`F27`), auto-deskew (`F29`), interactive manual corner drag / loupe / zoom / pan (`F45–F54`).
- Phase 7 advanced enhancement: Adaptive threshold (`F35`), CLAHE (`F39`), Shadow correction (`F40`), Noise reduction (`F41`), side-by-side comparison (`F43–F44`).
- Phase 8 batch upload, camera capture, multi-page PDF, ZIP export, quality/DPI/compression tiers (`F75–F78, F81`).
- Phase 9 quality assessment & 7-class document classification (`F111–F122`).
- Optional SRS v1.3 requirements `F130–F132`.
- All unapproved SRS v1.4 draft requirements (`F133–F176`, Model Registry, `/lab`, etc.).
- Authentication/JWT/IdP/reverse-proxy CSP deployment redesign.
- Real-dataset benchmark execution without licensing clearance.
- Modifications to historical Phase 3/4/5 reports, datasets, evaluation manifests, or the legacy Streamlit project.

---

## 16. Phase 6 Completion and Closure Criteria

Phase 6 may be closed only when **all** of the following are satisfied:
1. `GET /api/v1/ready` returns `HTTP 200 ready` with `opencv-python-headless` + `numpy` pinned in `backend/requirements.txt` and `pip check` clean.
2. All 23 V1 requirements in §3.1 (`F10, F13–F15, F21–F25, F28, F30–F34, F36–F38, F42, F72–F74, F80`) are implemented, traced, and verified against §13 acceptance criteria.
3. Backend (`pytest`, `ruff check`, `ruff format --check`), frontend (`tsc --noEmit`, `eslint`, `vitest`, `vite build`), and evaluation (`unittest` 102+ tests) all pass.
4. Live end-to-end verification (upload → detect → scan → enhance → preview → export JPEG/PNG/PDF → download → cleanup) passes against the real Uvicorn backend.
5. `BLK-P6-01` (Phase 3 detector-selection gate) is explicitly resolved via cleared benchmark evidence **or** documented user governance waiver — with zero fabricated benchmark claims.
6. Zero regressions to Phase 3/4/5 artifacts, retained residuals preserved, and user grants formal Phase 6 closure approval.
