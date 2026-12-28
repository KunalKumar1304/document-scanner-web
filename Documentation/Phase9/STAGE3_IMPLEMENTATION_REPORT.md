# Document Scanner App V2 — Phase 9 Stage 3 Implementation Report

**Document:** `Documentation/Phase9/STAGE3_IMPLEMENTATION_REPORT.md`  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Stage:** 3 — Seven-Class Feature Extraction & Heuristic Classification (`F117–F121`)  
**Date:** 2026-12-28  
**Authoritative Requirements Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` (`SRS v1.4` remains unapproved and non-authoritative)  
**Stage 3 Status:** **`CLOSED — PASS — APPROVED FOR FORMAL PHASE 9 STAGE 3 CLOSURE`** (user approval `2026-12-28`)

> **Phase 9 Stage 3 is FORMALLY CLOSED (2026-12-28).** Independent review verdict: **`PASS — APPROVED FOR FORMAL PHASE 9 STAGE 3 CLOSURE`** (`P9-S3-R01`, Low: **`RESOLVED`**; final archive `Phase9_Stage3_Final_Independent_Review.zip`, `54,733` bytes, `10` entries, SHA-256 `AF25AB8379481DB4FAE1ACBC05F3EC4DFF40EA2E830AF758119938C9AD719401`). Stage 3 source code, tests, and existing review archives remain frozen and unmodified. Stage 4 was separately authorized on `2026-12-28`; Stage 5 and Phase 10 OCR remain **`NOT AUTHORIZED`**.

---

## 1. Scope & Requirement Traceability (`F117–F121`)

All capabilities are classical computer vision only, CPU-first, training-free, deterministic, explainable, and independent of document boundary detection and OCR.

| Requirement | Capability Implemented | Primary Modules |
|---|---|---|
| `F117` Document Type Identification | Exact seven SRS v1.3 labels (`Identity Cards`, `Receipts`, `Invoices`, `Forms`, `Certificates`, `Letters`, `General Documents`), per-class raw heuristic scores (`score_kind="heuristic_rule_score"`), rule-contribution evidence, weak/conflict fallback to `General Documents`, blank/tiny guards | `schemas.py`, `features.py`, `rules.py`, `service.py` |
| `F118` ID Card Detection | Compact card ratio (ISO ~1.46–1.68 using `long_short_ratio` for rotation resilience), plain outer frame (discounted for ornate double borders), off-center portrait/photo-box cue, sparse short field bands, certificate/grid/prose conflict guards | `geometry.py`, `layout.py`, `rules.py` |
| `F119` Paper Document Detection | Standard page ratio (~1.24–1.46), `Invoices` (interior multi-row/column table grid, right-aligned amount column, footer totals block), `Certificates` (decorative/double border, centered symmetric layout, centered seal cue, signature area), `Letters` (single-column left-aligned wide prose without center column gutter, letterhead margin, salutation/signature spacing, low structure) | `geometry.py`, `features.py`, `layout.py`, `rules.py` |
| `F120` Receipt Detection | Elongated strip ratio (portrait `H/W >= 1.8` full credit; rotated landscape `W/H >= 1.70` re-projects rotated 90° CW), narrow single-column occupancy, stacked left-item/gap/right-price row distribution, low grid/border cue | `geometry.py`, `features.py`, `layout.py`, `rules.py` |
| `F121` Form Detection | Standalone hollow rectangular entry boxes (shared-wall table cells filtered against `grid_cells`), hollow square checkbox contours, standalone underlines (excluding entry-box horizontal walls), repeated label/field alternation, invoice-dominance guard | `features.py`, `layout.py`, `rules.py` |

**Explicit Stage 3 exclusions honored:**
- **No F122:** `confidence_estimate`, `is_uncertain`, `top_k` uncertainty gating, and calibrated probability claims are absent (verified by unit test).
- **No API-12 / frontend / F111–F116 changes / calibration / benchmarks / OCR / ML / DL / GPU / new dependencies / Git operations.**
- Canonical luminance conversion and area downscaling reuse `app.quality.luminance` (`ColorOrder`, `resize_to_max_edge`, `to_luminance_uint8`) rather than duplicating image validation or BT.601 conversion.

---

## 2. Architecture & Scoring Design

### 2.1 Module Structure (`backend/app/classification/`)

- `schemas.py` — Exact `DOCUMENT_CLASSES` tuple, immutable dataclasses (`GeometricFeatures`, `StructuralFeatures`, `LayoutFeatures`, `DocumentFeatures`, `RuleContribution`, `ClassScore`, `ClassificationConfig`, `DocumentClassificationResult`), provisional metadata locks (`is_provisional=True`, `is_calibrated=False`, `calibration_status="provisional_uncalibrated"`), `feature_version="classical-layout-v1"`, `score_kind="heuristic_rule_score"`.
- `geometry.py` — Smooth trapezoidal ratio cues, margins/occupancy, outer frame detection, and double/ornate decorative border scoring (using `long_short_ratio` for orientation tolerance).
- `layout.py` — OCR-free projection/connected-component analysis on line-suppressed `text_mask`: horizontal bands (single-column prose filtering multi-column gutters `> 0.075 * w`), centering symmetry, sparse field bands, letterhead/salutation/signature cues, item/price rows, aligned amount columns, footer totals, off-center photo boxes, centered seal/emblem blobs, label/field alternation, and narrow column width.
- `features.py` — Preprocessing (reuses `app.quality.luminance`), adaptive Gaussian + gated Otsu binarization, blank/low-info/tiny guards, skew-tolerant morphological H/V lines (`3×3` dilation prior to directional opening), interior intersections, enclosed `grid_cells`, checkboxes, standalone `field_box_count` (excluding multi-neighbor table cells), `underline_count` (excluding vertical intersections and standalone box top/bottom walls), and 90° CW receipt projection check when `aspect_ratio_wh >= 1.70`.
- `rules.py` — Per-class orthogonal weighted rule groups summing to `1.0` plus explicit negative conflict penalties (anti-double-counting and brittle-cliff avoidance). Fallback to `General Documents` when blank/too small (`raw_score=0.0`), when best specific raw score `< 0.42` (`weak_specific_evidence`), or when top-two specific scores differ by `< 0.06` (`conflicting_specific_evidence` — Stage 3 fallback only, not F122 `is_uncertain`).
- `service.py` — Stateless `classify_document(image, *, color_order="BGR", config=DEFAULT_CLASSIFICATION_CONFIG)`.
- `__init__.py` — Public package exports.

### 2.2 Import Isolation

- AST test in `backend/tests/test_classification.py` verifies all 7 modules under `backend/app/classification/` contain zero direct imports of `fastapi`, `pydantic`, `starlette`, OCR libraries (`pytesseract`, `easyocr`, `paddleocr`), ML/DL/GPU libraries (`torch`, `tensorflow`, `keras`, `sklearn`, `onnxruntime`, `cupy`), `app.ocr`, `app.api`, `app.detection`, `app.enhancement`, `app.scanner`, `app.models`, `app.services`, or `app.quality.{scoring,recommendations,service}`.

---

## 3. Files Created and Modified

### Created (Stage 3 implementation & tests)

1. `backend/app/classification/__init__.py`
2. `backend/app/classification/schemas.py`
3. `backend/app/classification/geometry.py`
4. `backend/app/classification/layout.py`
5. `backend/app/classification/features.py`
6. `backend/app/classification/rules.py`
7. `backend/app/classification/service.py`
8. `backend/tests/test_classification.py`
9. `Documentation/Phase9/STAGE3_IMPLEMENTATION_REPORT.md` (this report)

### Modified (progress tracking only)

10. `Documentation/Phase9/PHASE9_IMPLEMENTATION_PLAN.md` — Stage 3 status, §13.2 authorization checkbox, and §14 Stage Progress Log updated (Stage 3 NOT marked formally closed; Stages 4–5 remain unchecked / `NOT AUTHORIZED`).

No existing source code, tests, dependencies, configs, SRS documents, Phase 7/8 files, Stage 0–2 reports, datasets, or archives were modified.

---

## 4. Verification Commands and Actual Results

**Environment:** Windows `11-10.0.26300-SP0`, `backend\.venv\Scripts\python.exe` — Python `3.13.15`, OpenCV `5.0.0`, NumPy `2.2.6`, pytest `9.2.0`, Ruff `0.17.8`.

| Check | Exact Command (from `backend/`) | Actual Result | Exit |
|---|---|---|---:|
| Ruff lint | `.\.venv\Scripts\ruff.exe check app\classification tests\test_classification.py` | `All checks passed!` | `0` |
| Ruff format check | `.\.venv\Scripts\ruff.exe format --check app\classification tests\test_classification.py` | `8 files already formatted` | `0` |
| Bytecode compile | `.\.venv\Scripts\python.exe -m py_compile app\classification\__init__.py app\classification\schemas.py app\classification\geometry.py app\classification\layout.py app\classification\features.py app\classification\rules.py app\classification\service.py tests\test_classification.py` | Clean compilation | `0` |
| Stage 3 focused suite | `.\.venv\Scripts\python.exe -m pytest tests/test_classification.py -v` | **`26 passed in 0.98s`** (prior initial run: `4 failed, 21 passed`; initial Stage 3 run: `25 passed`; post-`P9-S3-R01`: `26 passed`) | `0` |
| Relevant regression suite | `.\.venv\Scripts\python.exe -m pytest tests/test_classification.py tests/test_quality_primitives.py tests/test_quality_scoring.py tests/test_detection.py tests/test_scanner.py tests/test_enhancement.py -v` | **`171 passed in 5.79s`** (collected `171`, failed `0`, skipped `0`, warnings `0`) | `0` |

### 4.1 Initial Failures Found & Root-Cause Fixes Applied

The first test run reported `4 failed, 21 passed in 0.79s`, exposing real classical-CV defects that were fixed at the root cause:
1. **`_make_general_mixed_doc` misclassified as `Letters` (`0.607`):** Horizontal projection merged two columns across a wide center gutter into a single wide band. Fixed in `layout.py` by requiring `max_gap <= 0.075 * w` for single-column prose bands.
2. **`id_card` / `id_rot90` plain border scored `decorative_border_score = 0.77`:** Corner ornament region (`16%`) swallowed card text/photo edges. Fixed in `geometry.py` by narrowing corner inspection to `11%` and gating ornate/thickness cues on `double_sides >= 2`, and added ID photo-box conflict guard to `Letters` in `rules.py`.
3. **`form` overcounted `ul=9`, `invoice` reported `fb=2`:** Entry-box walls were counted as underlines, and wide table cells only checked neighbors among wide boxes. Fixed in `features.py` by checking cell neighbors against all `grid_cells` and excluding standalone-box top/bottom walls from `underline_count`.
4. **`hybrid_inv_form` scored `Forms=0.959` vs `Invoices=0.624`:** `invoice_dom` was multiplied by `(1 - 0.85 * checkbox_score)`, suppressing real table dominance. Removed that suppression in `rules.py`.

### 4.2 Finding Correction — `P9-S3-R01` (Low): `RESOLVED`

- **Original issue:** `ClassificationConfig` accepted arbitrary caller-supplied `feature_version` strings without validation; `features.py` always stamped `DocumentFeatures.feature_version` with `CLASSIFICATION_FEATURE_VERSION` (`"classical-layout-v1"`); and `service.py` propagated `config.feature_version`, allowing the classification result and its embedded `DocumentFeatures` to disagree silently.
- **Root cause:** Missing implementation-version validation on `ClassificationConfig` and `extract_document_features`, plus copying `config.feature_version` instead of `features.feature_version` in `classify_document`.
- **Exact correction:**
  1. `backend/app/classification/schemas.py` (`ClassificationConfig.__post_init__`): Reject non-string or unsupported `feature_version != CLASSIFICATION_FEATURE_VERSION` with `ValueError`.
  2. `backend/app/classification/features.py` (`extract_document_features`): Guard against bypassed/mutated `config.feature_version != CLASSIFICATION_FEATURE_VERSION` with `ValueError` before extraction.
  3. `backend/app/classification/service.py` (`classify_document`): Return `feature_version=features.feature_version` directly from the extractor output that actually ran.
- **Regression test added:** `test_feature_version_contract_and_rejection` in `backend/tests/test_classification.py` covering default/explicit supported version agreement across `config`, `DocumentFeatures`, and `DocumentClassificationResult`; blank/uniform/tiny inputs; `ValueError` rejection for unsupported versions (`"classical-layout-v2"`, `""`, `"   "`, `None`, `123`) via constructor and `dataclasses.replace()`; bypassed-config rejection via `object.__setattr__`; and unchanged classification output equality.
- **Disposition:** **`P9-S3-R01 — RESOLVED`** (verified locally by `26 passed in 0.98s`, `171 passed in 5.79s`, Ruff lint/format clean, `py_compile` clean; awaiting final independent review).

### 4.3 Observed Synthetic Fixture Scores & Feature Diagnostics

| Fixture | Output Label | Fallback | Top-2 Raw Heuristic Scores | Key Cues (`deco`, `photo`, `seal`, `grid`, `cb`, `fb_box`, `ul`) |
|---|---|---|---|---|
| `id_card` | `Identity Cards` | `None` | `Identity Cards: 0.804`, `Letters: 0.284` | `0.56, 0.95, 0.00, 0.00, 0, 0, 0` |
| `receipt` | `Receipts` | `None` | `Receipts: 0.620`, `Forms: 0.331` | `0.00, 0.00, 0.00, 0.00, 0, 0, 37` |
| `invoice` | `Invoices` | `None` | `Invoices: 0.828`, `Receipts: 0.364` | `0.00, 0.00, 0.00, 0.94, 0, 0, 0` |
| `form` | `Forms` | `None` | `Forms: 1.000`, `Identity Cards: 0.252` | `0.00, 0.00, 0.00, 0.00, 6, 3, 3` |
| `certificate` | `Certificates` | `None` | `Certificates: 0.685`, `Identity Cards: 0.440` | `0.95, 0.00, 0.00, 0.00, 0, 0, 2` |
| `letter` | `Letters` | `None` | `Letters: 0.937`, `Invoices: 0.160` | `0.00, 0.00, 0.00, 0.00, 0, 0, 0` |
| `general_mixed` | `General Documents` | `weak_specific_evidence` | `Letters: 0.409`, `Certificates: 0.319` | `0.00, 0.00, 0.00, 0.00, 0, 0, 0` |
| `narrow_letter` | `General Documents` | `conflicting_specific_evidence` | `Letters: 0.471`, `General Documents: 0.469` | `0.00, 0.00, 0.00, 0.00, 0, 0, 100` |
| `hybrid_inv_form` | `Invoices` | `None` | `Invoices: 0.624`, `Forms: 0.507` | `0.00, 0.00, 0.00, 0.92, 3, 3, 0` |
| `id_rot90` | `Identity Cards` | `None` | `Identity Cards: 0.709`, `Letters: 0.244` | `0.56, 0.95, 0.00, 0.00, 0, 0, 0` |
| `receipt_rot90` | `Receipts` | `None` | `Receipts: 0.646`, `Letters: 0.394` | `0.00, 0.00, 0.00, 0.00, 0, 0, 0` |
| `invoice_persp` | `Invoices` | `None` | `Invoices: 0.826`, `Receipts: 0.345` | `0.00, 0.00, 0.00, 0.94, 0, 0, 0` |

*Note: All numbers above are uncalibrated provisional heuristic rule scores on synthetic fixtures only — not real-world accuracy, precision/recall, Macro-F1, or calibrated probabilities.*

---

## 5. Known Limitations & Unresolved Issues

1. **Synthetic-only verification / uncalibrated heuristics (High):** All rule weights and thresholds (`min_specific_score=0.42`, `min_conflict_margin=0.06`, ratio plateaus, feature scales) remain strictly `provisional_uncalibrated`. No lawful seven-class labeled evaluation dataset exists yet (`M2 = UNVERIFIED`; MIDV-500 unused). Formal classification evaluation (Precision/Recall, Macro-F1, 7×7 confusion matrix) belongs to Stage 5.
2. **Narrow thick text bars bridged into underlines (`ul=37` on `receipt`, `ul=100` on `narrow_letter`):** The `3×3` skew-tolerance dilation bridges dense thick synthetic word bars at narrow `~300 px` widths into continuous horizontal runs detected as underlines, inflating the secondary `Forms` score on `receipt` (`0.331`) and causing `narrow_letter` to fall back via conflict rather than cleanly classifying as `Letters`. Recorded honestly for future evaluation against real scans (where character strokes are thinner).
3. **Decorative border score on synthetic `id_card` (`deco=0.56`):** Adjacent dark content/photo boundaries inside the outer `12%` band can still register as a secondary line run along two sides. `Identity Cards` still separates cleanly (`0.804` vs `0.284`), and `Certificates` scores `0.95`.
4. **Circular seal cue returned `0.00` on synthetic `certificate`:** Morphological closing/circularity filtering did not fire on the drawn ring-and-disc seal in `_make_certificate`; `Certificates` still classified via `deco=0.95`, centered symmetry, and signature underlines (`0.685` vs `0.440`). Tracked for refinement only if real labeled samples confirm missed seals.
5. **Checks not run in Stage 3:** Full backend batch/API/stress suite (not required for isolated Stage 3 domain code; `171` relevant CV/quality/detection/scanner/enhancement tests ran cleanly) and live Linux execution (Windows 11 host without installed WSL distributions).
6. **Pre-existing environment items untouched:** `backend/requirements-dev.txt` UTF-8 BOM and `StarletteDeprecationWarning` (`httpx`) remain untouched.

---

## 6. Mandatory Invariants & Scope Compliance

| Invariant | Verified State |
|---|---|
| Governing SRS | `SRS v1.3` only (`SRS v1.4` unapproved / non-authoritative) |
| `BLK-P6-01` | `OPEN` |
| `M2` dataset licensing | `UNVERIFIED` (MIDV-500 unused) |
| Provisional / calibration metadata | `is_provisional=True`, `is_calibrated=False`, `calibration_status="provisional_uncalibrated"` |
| `F130–F132` | Excluded |
| Phase 7 & Phase 8 | `CLOSED` / unchanged (protected SHA-256 verified) |
| Phase 9 Stages 0, 1, 2 | `CLOSED` / unchanged (protected SHA-256 verified) |
| F122 / API-12 / frontend / calibration / benchmark | Not implemented (deferred to Stages 4–5) |
| Phase 10 OCR & ML/GPU | `NOT AUTHORIZED` / absent |
| Git operations | None performed |

- **Stage 3 verdict:** **`PASS — APPROVED FOR FORMAL PHASE 9 STAGE 3 CLOSURE`** (`CLOSED` `2026-12-28`; `P9-S3-R01 — RESOLVED`)
- **Stage 4:** Separately authorized `2026-12-28`. **Stage 5 and Phase 10 OCR:** **`NOT AUTHORIZED`**.
