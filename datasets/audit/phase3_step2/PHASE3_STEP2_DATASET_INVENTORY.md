# Phase 3 — Step 2: Consolidated Evaluation Dataset Inventory

- **Project:** Document Scanner App V2
- **Phase:** 3 — Classical Computer Vision Algorithm Benchmarking
- **Step:** 2 — Evaluation Dataset Establishment
- **Consolidated Timestamp (UTC):** `2026-12-19T08:26:00Z`
- **Status Basis:** Strictly read-only consolidation of existing V2 MIDV-500 automated audit (`datasets/audit/midv500/`) and legacy archive audits (`Document Scanner App/results/dataset_audit_report.md`, `Document Scanner App/results/external_annotation_verification_report.md`, and `Document Scanner App/archives/` summary logs). No datasets were downloaded, extracted, modified, or benchmarked.

---

## 1. Consolidated Dataset Summary Table

| Dataset ID | Dataset Name | Acquisition Status | Audit Status | Intended Evaluation Role | 4-Corner Geometric GT | Licensing Status | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `midv500` | MIDV-500 | Acquired locally (`datasets/acquisition/midv500`) | Audited (`PASS WITH CAVEATS`) | Primary ID-card geometric evaluation | **Yes** (`15,000` frame quads; `50` templates excluded) | `PENDING VERIFICATION` | **INCLUDE** (frame strata; keep licensing separate) |
| `mendeley_x3nm4cxr83_3` | Mendeley Document Corner (`x3nm4cxr83-3`) | Existing legacy archive (`archives/x3nm4cxr83-3.zip`) | Prior audit & Step 3 verification available | Primary smartphone geometric evaluation | **Yes** (partial verified subset; CSV 8/9-col, EXIF caveats) | `CC BY 4.0 (reported; retain prior verification status)` | **INCLUDE (Verified Subset Only)** |
| `smartdoc_2015_c1` | SmartDoc 2015 — Challenge 1 | **NOT CONFIRMED** | Not audited (not acquired) | Primary A4 geometric evaluation | **Expected** (pending acquisition & verification) | `CC BY 4.0 (reported verified for original Challenge 1 release)` | **PENDING ACQUISITION & AUDIT** |
| `smartdoc_qa` | SmartDoc-QA | Existing legacy archive (`archives/Dataset SmartDoc-QA.zip`) | Prior archive audit available | Supplementary quality evaluation | **No** (no 4-corner boundary GT verified) | `Research-use restriction reported; no redistribution` | **SUPPLEMENTARY ONLY** (non-geometric) |
| `uvdoc` | UVDoc (`UVDoc_final.zip`) | Existing legacy archive (`archives/UVDoc_final.zip`) | Prior archive audit (integrity issues reported) | Deferred supplementary evaluation | **No verified 4-corner GT** (invalid/corrupt members reported) | `Upstream third-party asset licensing uncertainty` | **DEFER** (integrity & license issues) |
| `docreal` | DocReal (`DocReal.zip`) | Existing legacy archive (`archives/DocReal.zip`) | Prior archive audit available | Deferred qualitative evaluation | **No** (0 annotations in audit) | `Image-dataset licensing unclear` | **DEFER** (qualitative only) |
| `docunet_original` | DocUNet original (`original`) | Existing legacy archive | Prior archive audit available | Deferred qualitative evaluation | **No** (0 annotations in audit) | `Academic/non-commercial restrictions reported` | **DEFER** (qualitative only) |
| `dir300` | DIR300 (`DIR300_part1`, `DIR300_part2`) | Existing legacy archives | Prior archive audit available | Deferred qualitative evaluation | **No** (0 annotations in audit) | `Academic/non-commercial restrictions reported` | **DEFER** (qualitative only) |

---

## 2. Detailed Dataset Profiles

### 2.1 MIDV-500 (`midv500`)
- **Location:** `datasets/acquisition/midv500/` (strictly read-only)
- **Authoritative Audit Source:** `datasets/audit/midv500/MIDV500_AUDIT_REPORT.md`, `dataset_inventory.json`, `image_integrity.json`, `annotation_validation.json`, `category_summary.csv`, `invalid_records.csv`
- **Acquisition & Audit Status:** Acquired locally and fully audited (`PASS WITH CAVEATS`).
- **Intended Role:** Primary ID-card geometric evaluation.
- **Verified Counts & Findings:**
  - `50` document-category directories processed (`0` unexpected top-level entries).
  - `30,600` total files (`50,616,616,781` bytes): `15,050` TIFF, `15,050` JSON, `250` MP4, `250` MOV.
  - `15,000` frame images (`1080 × 1920`) matched 1-to-1 with `15,000` image-level annotation JSON files (`quad` top-level key).
  - `50` template TIFF / category-metadata JSON pairs co-located in `images/` and `ground_truth/` — **excluded from frame-level evaluation**.
  - All `15,050` TIFF files decoded cleanly with zero decode failures, zero zero-byte files, and zero format mismatches.
  - Color modes: `15,038` RGB and `12` RGBA — **the evaluation loader must support both RGB and RGBA**.
  - All `15,000` frame annotations passed geometric validation (convex, non-self-intersecting, non-degenerate, finite numeric coordinates, no duplicate corners).
  - Consistent **clockwise (CW)** winding in image coordinates (`+X right, +Y down`) across all `15,000` annotations.
  - The first corner (`quad[0]`) is **not guaranteed to be top-left** (`14,983` `top_left`, `12` `bottom_left`, `5` `top_right` relative to centroid; `14,993` match `min(x+y)` at index 0, `7` at index 3).
  - Out-of-bounds corner point count: `9,424` points (`x < 0`: `6,321`; `x >= W`: `2,875`; `y < 0`: `45`; `y >= H`: `378`; global range `x ∈ [-1455.0, 2190.0]`, `y ∈ [-512.0, 2579.0]`).
- **Required Evaluation Strata (do not clamp, modify, or discard out-of-bounds coordinates):**
  1. **Complete frame population:** `15,000` frames
  2. **Fully in-bounds subset (`0 <= x < W`, `0 <= y < H`):** `9,737` frames (`64.91%`)
  3. **Out-of-bounds subset (≥ 1 corner outside `[0, W) × [0, H)`):** `5,263` frames (`35.09%`)
- **Known Limitations:**
  - Out-of-bounds coordinates **do not, by themselves, prove that a document is physically clipped**. Do not label every out-of-bounds annotation as a genuinely clipped document without further evidence.
  - Frames derive from 10 short video clips per category (30 frames each), introducing strong intra-clip correlation.
  - Each category represents a single document specimen.
- **Licensing Status:** `PENDING VERIFICATION` (redistribution rights unresolved; technical pass does not confer legal approval).
- **Inclusion Recommendation:** **INCLUDE** for primary ID-card geometric evaluation using the three preserved evaluation strata and excluding the 50 template pairs.

### 2.2 Mendeley Document Corner (`mendeley_x3nm4cxr83_3`)
- **Location:** Legacy archive `Document Scanner App/archives/x3nm4cxr83-3.zip` (read-only; not moved or extracted into V2).
- **Audit Sources:** Legacy `results/dataset_audit_report.md` (Phase 11 Step 2), `results/external_annotation_verification_report.md` (Phase 11 Step 3), `archives/orientation_audit_summary.txt`.
- **Acquisition & Audit Status:** Existing legacy archive; prior read-only audit and Step 3 two-stage annotation verification available.
- **Intended Role:** Primary smartphone geometric evaluation.
- **Verified Legacy Audit Findings:**
  - Phase 11 Step 2 archive audit: `2,896` archive members; `1,094` processed images (`2,202` total ok incl. annotations; `694` unsupported format), `1,108` annotation records. Classified `4_corner_flat_eval`.
  - Phase 11 Step 3 verification (`1,094` paired candidates, `708` unmatched or nonstandard):
    - Observed CSV schemas: `8` columns (`23` files, no header) and `9` columns (`1,071` files, no header).
    - EXIF Orientation tag 274 strata: `missing_exif: 548`, `orientation_1: 232`, `orientation_3: 28`, `orientation_6: 269`, `orientation_8: 17`.
    - Machine bounds diagnostics: `both: 817`, `corrected_only: 243`, `neither: 29`, `raw_only: 5`.
    - Machine validation: `excluded_invalid_geometry: 29`, `valid_geometry_unresolved_space: 1,065`.
    - Final eligibility counts: `verified_individual: 96`, `verified_stratum_inferred: 430` (`526` verified total), `quarantined_unresolved_space: 538`, `excluded_invalid_geometry: 29`, `excluded_visual_mismatch: 1`.
    - Duplicate linkage: `19` intra-archive duplicate clusters; `11` cross-archive clusters involving `x3nm4cxr83-3` (global cross-archive index incomplete because Step 2 pairs output was truncated).
  - Orientation audit log (`archives/orientation_audit_summary.txt`): `1,440` image files (`1,094` unique IDs), `1,456` CSV files (`1,108` unique IDs), `1,439` exact matched pairs, `32` pairing issues.
- **Known Limitations:**
  - EXIF orientation ambiguity (`missing_exif` stratum remains largely unresolved/quarantined).
  - Duplicate files (`19` intra-archive clusters), unmatched annotations/images, invalid geometry records (`29`), and visual mismatch (`1`).
  - Note: Legacy orientation audit (`1,440` image files / `1,456` CSVs) and Step 2/3 archive audit (`1,094` unique paired candidates) report raw vs. unique-ID counts separately; reconcile explicitly before building a V2 manifest.
- **Licensing Status:** `CC BY 4.0` reported; retain verification status from the prior audit (verify directly against Mendeley release page before redistribution).
- **Inclusion Recommendation:** **INCLUDE (Verified Subset Only)** — restrict geometric benchmarking to the verified subset (`verified_individual` + `verified_stratum_inferred`, accounting for EXIF transforms and duplicate clusters). Exclude invalid geometry, visual mismatch, unmatched, and unresolved quarantined records.

### 2.3 SmartDoc 2015 — Challenge 1 (`smartdoc_2015_c1`)
- **Location:** Not locally confirmed (`null`).
- **Audit Source:** None (not yet acquired or audited).
- **Acquisition Status:** **NOT CONFIRMED** (acquisition not approved/executed in this step).
- **Intended Role:** Primary A4 geometric evaluation.
- **Ground-Truth Availability:** Expected four-corner document-boundary ground truth for Challenge 1 (must be verified upon acquisition; schema and counts are currently `null`).
- **Known Limitations:**
  - Official release resources were previously identified, but local presence and integrity are not confirmed.
  - Annotation schema, image counts, decoding integrity, coordinate bounds, and duplicate status must all be verified via an automated read-only audit before acceptance.
- **Licensing Status:** `CC BY 4.0` reported verified for the original Challenge 1 release.
- **Inclusion Recommendation:** **PENDING ACQUISITION & AUDIT** — do not include in benchmarking until acquisition is confirmed and automated integrity/annotation audit passes.

### 2.4 SmartDoc-QA (`smartdoc_qa`)
- **Location:** Legacy archive `Document Scanner App/archives/Dataset SmartDoc-QA.zip` (read-only).
- **Audit Sources:** Legacy `results/dataset_audit_report.md`, `archives/smartdoc_qa_image_analysis_report.txt`, `archives/smartdoc_qa_variant_audit.txt`.
- **Acquisition & Audit Status:** Existing legacy archive; prior read-only audit available (`enhancement_stress_only`).
- **Intended Role:** Supplementary quality evaluation (blur, lighting, capture condition stress testing).
- **Verified Legacy Audit Findings:**
  - Archive audit: `29,884` archive members (`29,873` processed ok, `11` unsupported format), `4,280` images (`4,270` `.jpg`, `10` `.tif`), `25,590` annotation/metadata files.
  - Image analysis: `4,280` inspected, `0` unreadable; devices: Nokia (`2,130`), Samsung (`2,130`), Unknown (`20`); EXIF orientation `1: Normal` for all `4,280`.
  - Variant structure: `1,220` unique base image groups (`960` multi-variant), covering original, motion-blur (`Mb`), and out-of-focus (`Ob`) variants.
- **Ground-Truth Availability:** **No four-corner document-boundary ground truth** verified in the existing audit.
- **Known Limitations:** Unsuitable for geometric four-corner evaluation metrics (IoU, corner error). Contains paired/derived image variants requiring group-aware handling.
- **Licensing Status:** Research-use restriction reported; no redistribution.
- **Inclusion Recommendation:** **SUPPLEMENTARY ONLY** — exclude from geometric corner-detection benchmarking; retain as an optional quality/stress-test resource.

### 2.5 UVDoc (`uvdoc`)
- **Location:** Legacy archive `Document Scanner App/archives/UVDoc_final.zip` (read-only).
- **Audit Source:** Legacy `results/dataset_audit_report.md` (Phase 11 Step 2).
- **Acquisition & Audit Status:** Existing legacy archive; prior audit reported **significant integrity issues** (`enhancement_stress_only`).
- **Intended Role:** Deferred supplementary evaluation.
- **Verified Legacy Audit Findings:**
  - `182,480` archive members; processing breakdown: `processed: 70,915`, `invalid_image: 46,883`, `invalid_annotation: 24,033`, `header_only: 23,854`, `corrupt_member: 9,072`, `unsupported_format: 7,723`.
  - Classified `enhancement_stress_only`.
- **Ground-Truth Availability:** No verified four-corner document-boundary ground truth established; high volume of invalid/corrupt annotation and image members reported.
- **Known Limitations:** Severe archive/member integrity failures (`9,072` corrupt members, `46,883` invalid images, `24,033` invalid annotations). Do not assume all samples are usable.
- **Licensing Status:** Upstream third-party asset licensing uncertainty.
- **Inclusion Recommendation:** **DEFER** — exclude from Phase 3 geometric benchmarking pending integrity triage and upstream licensing clarification.

### 2.6 DocReal (`docreal`)
- **Location:** Legacy archive `Document Scanner App/archives/DocReal.zip` (read-only).
- **Audit Source:** Legacy `results/dataset_audit_report.md` (Phase 11 Step 2).
- **Acquisition & Audit Status:** Existing legacy archive; prior read-only audit available (`enhancement_stress_only`).
- **Intended Role:** Deferred qualitative evaluation.
- **Verified Legacy Audit Findings:**
  - `251` archive members; `250` images (`249` processed ok, `1` skipped pixel limit, `1` unsupported format), `0` annotations.
  - `8` images exceed `20 MiB`.
- **Ground-Truth Availability:** **No** (`0` geometric annotations in existing audit).
- **Known Limitations:** No four-corner GT; contains oversized images exceeding a `20 MiB` cap (`2` probed scanned images required raised limit).
- **Licensing Status:** Image-dataset licensing unclear.
- **Inclusion Recommendation:** **DEFER** — exclude from quantitative geometric benchmarking; retain for optional qualitative inspection only.

### 2.7 DocUNet Original (`docunet_original`)
- **Location:** Legacy archive `original` (referenced in legacy `results/dataset_audit_report.md`; read-only).
- **Audit Source:** Legacy `results/dataset_audit_report.md` (Phase 11 Step 2).
- **Acquisition & Audit Status:** Existing legacy archive; prior read-only audit available (`enhancement_stress_only`).
- **Intended Role:** Deferred qualitative evaluation.
- **Verified Legacy Audit Findings:**
  - `130` archive members; `130` images processed ok; `0` annotations.
  - EXIF orientation: `100` orientation `1`, `30` orientation `6`.
- **Ground-Truth Availability:** **No** (`0` geometric annotations in existing audit).
- **Known Limitations:** No four-corner GT; EXIF orientation `6` present on `30` images.
- **Licensing Status:** Academic/non-commercial restrictions reported.
- **Inclusion Recommendation:** **DEFER** — exclude from quantitative geometric benchmarking; retain for optional qualitative inspection only.

### 2.8 DIR300 (`dir300`)
- **Location:** Legacy archives `DIR300_part1` and `DIR300_part2` under `Document Scanner App/archives/DIR300` (read-only).
- **Audit Source:** Legacy `results/dataset_audit_report.md` (Phase 11 Step 2).
- **Acquisition & Audit Status:** Existing legacy archives; prior read-only audit available (`enhancement_stress_only`).
- **Intended Role:** Deferred qualitative evaluation.
- **Verified Legacy Audit Findings:**
  - `DIR300_part1`: `150` archive members, `150` images processed ok, `0` annotations.
  - `DIR300_part2`: `150` archive members, `150` images processed ok, `0` annotations (`1` image `>20 MiB`).
  - Combined: `300` images, `0` annotations.
- **Ground-Truth Availability:** **No** (`0` geometric annotations in existing audit).
- **Known Limitations:** No four-corner GT; split across two archives; `1` oversized image `>20 MiB`.
- **Licensing Status:** Academic/non-commercial restrictions reported.
- **Inclusion Recommendation:** **DEFER** — exclude from quantitative geometric benchmarking; retain for optional qualitative inspection only.

---

## 3. Cross-Cutting Rules for Downstream Benchmarking

1. **No silent modification of ground truth:** Do not clamp, normalize, reorder, or discard out-of-bounds coordinates in MIDV-500 or Mendeley.
2. **Explicit evaluation strata:** Preserve and report MIDV-500 metrics across all three strata (`15,000` complete, `9,737` fully in-bounds, `5,263` out-of-bounds).
3. **Color mode & EXIF handling:** Loaders must support both `RGB` and `RGBA` (MIDV-500) and explicitly honor/track EXIF orientation strata (Mendeley, DocUNet original).
4. **Template exclusion:** Exclude the `50` MIDV-500 template TIFF / category-metadata JSON pairs from frame-level evaluation.
5. **Licensing separation:** Technical suitability does not constitute legal or redistribution approval. Do not bundle or redistribute datasets with pending or restricted licensing.
