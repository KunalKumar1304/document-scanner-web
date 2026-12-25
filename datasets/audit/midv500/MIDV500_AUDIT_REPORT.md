# MIDV-500 Automated Dataset Audit Report

- **Audit Timestamp (UTC):** `2026-12-19T08:09:38+00:00`
- **Dataset Root:** `D:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2\datasets\acquisition\midv500`
- **Python Version:** `3.13.15`
- **Pillow Version:** `12.3.0`
- **Audit Duration (seconds):** `249.95`
- **Technical Classification:** **PASS WITH CAVEATS**
- **Licensing Status:** **PENDING VERIFICATION** (redistribution rights unresolved)

## 1. Executive Summary

A complete, read-only automated audit was executed over all **50** discovered document-category directories in the locally acquired MIDV-500 dataset. Every discovered TIFF image (**15,050**), JSON file (**15,050**), and video file (**500**) was accounted for and verified without modifying any source files.

| Metric | Count |
|---|---:|
| Categories discovered | 50 |
| Total TIFF files (frame + template) | 15,050 |
| Frame TIFF images | 15,000 |
| Template TIFF images | 50 |
| TIFF decode successes | 15,050 |
| TIFF decode failures | 0 |
| Total JSON files (image + category metadata) | 15,050 |
| Image-level annotation JSONs | 15,000 |
| Category-level metadata JSONs | 50 |
| Valid matched frame pairs | 15,000 |
| Geometrically valid annotations | 15,000 |
| Geometrically invalid annotations | 0 |
| In-bounds annotations (`0 <= x < W`, `0 <= y < H`) | 9,737 |
| Out-of-bounds annotations | 5,263 |
| Total logged records in `invalid_records.csv` | 5,263 |

## 2. Dataset Inventory

| File Type | Count | Total Size (Bytes) | Total Size (GiB) |
|---|---:|---:|---:|
| TIFF (`.tif`/`.tiff`) | 15,050 | 45,258,187,300 | 42.150 |
| JSON (`.json`) | 15,050 | 966,095 | 0.001 |
| MP4 video (`.mp4`) | 250 | 2,982,925,478 | 2.778 |
| MOV video (`.mov`) | 250 | 2,374,537,908 | 2.211 |
| Unexpected extensions | 0 | 0 | 0.000 |
| **Total** | 30,600 | 50,616,616,781 | 47.140 |

No unexpected top-level files or directories were found under the dataset root.

## 3. Directory Structure

- Categories with `images/`, `ground_truth/`, and `videos/`: **50 / 50**
- Categories missing any expected subdir: **0**
- Categories with unexpected top-level entries: **0**
- Categories with identifiable category-level metadata JSON: **50 / 50**
- Categories with matching template TIFF (`images/<category>.tif`): **50 / 50**
- Unexpected file extensions across dataset: `{}`

**Important structural finding:** Each category contains one template image (`images/<category>.tif`) and one category-level metadata file (`ground_truth/<category>.json`) alongside the per-frame subdirectories (`CA`, `CS`, `HA`, `HS`, `KA`, `KS`, `PA`, `PS`, `TA`, `TS`). These 50 template pairs account for the difference between 15,050 total TIFF/JSON files and 15,000 video-frame image/annotation pairs.

## 4. Image Integrity Results

- Total TIFF files checked: **15,050**
- Successfully decoded (full pixel load): **15,050**
- Zero-byte TIFF files: **0**
- Decoding failures: **0**
- Format mismatches (not TIFF): **0**

### Formats & Color Modes

- Detected formats: `{'TIFF': 15050}`
- Color modes: `{'RGB': 15038, 'RGBA': 12}`

### Frame Image Dimension Distribution (Top 10)

| Dimensions (W × H) | Count |
|---|---:|
| `1080x1920` | 15,000 |

- Distinct frame image dimensions: **1**
- Distinct template image dimensions: **49**

## 5. JSON Integrity Results

- Total JSON files parsed: **15,050**
- Valid JSON syntax: **15,050**
- Invalid JSON syntax: **0**
- Image-level annotation JSONs: **15,000**
- Category-level metadata JSONs: **50**
- Unexpectedly located JSONs: **0**

## 6. Annotation Schema Analysis

### Image-Level Annotation Top-Level Key Signatures

| Key Signature | Count |
|---|---:|
| `quad` | 15,000 |

### Category-Level Metadata Validation

- Total category metadata JSONs: **50**
- Valid metadata structure: **50**
- Invalid metadata structure: **0**
- Field count per category: min **2.0**, median **12.0**, max **21.0**

## 7. Image/Annotation Matching Results

| Correspondence Class | Count |
|---|---:|
| Valid matched frame pairs | 15,000 |
| Frame images without annotation | 0 |
| Frame annotations without image | 0 |
| Duplicate frame image identifiers | 0 |
| Duplicate annotation identifiers | 0 |
| Ambiguous matches | 0 |
| Template pairs (matched) | 50 |
| Template images without metadata JSON | 0 |
| Category metadata JSONs without template image | 0 |

## 8. Coordinate Validation Results

Bounds check performed strictly as `0 <= x < W` and `0 <= y < H` without clamping or modifying coordinates.

| Metric | Count / Value |
|---|---:|
| Matched pairs evaluated for bounds | 15,000 |
| Fully in-bounds annotations | 9,737 (64.91%) |
| Out-of-bounds annotations | 5,263 (35.09%) |
| Total out-of-bounds corner points | 9,424 |
| Points with `x < 0` | 6,321 |
| Points with `x >= W` | 2,875 |
| Points with `y < 0` | 45 |
| Points with `y >= H` | 378 |
| Global min X | -1455.0 |
| Global max X | 2190.0 |
| Global min Y | -512.0 |
| Global max Y | 2579.0 |

> **Note:** Out-of-bounds corners in MIDV-500 typically reflect video frames where the physical document extends partially outside the camera viewport, while the ground-truth homography projects all four corners of the document template. These annotations remain geometrically valid projective quads, and downstream evaluators must explicitly decide whether to include partial-visibility frames or filter to fully visible frames.

## 9. Geometric Validation Results

### Annotation Classification Breakdown

| Classification | Count |
|---|---:|
| `VALID` | 15,000 |

### Multi-Label Failure Flag Counts

Zero geometric validation failure flags were raised across all image-level annotations.

### Polygon Geometry Distributions

- Convexity distribution: `{'convex': 15000}`
- Self-intersecting count: **0**
- Duplicate-vertex count: **0**
- Degenerate-edge count: **0**

| Metric | Min | P01 | P05 | Median | Mean | P95 | P99 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Polygon area (px²) | 1.709e+05 | 2.775e+05 | 3.364e+05 | 5.411e+05 | 5.577e+05 | 8.151e+05 | 1.028e+06 | 1.912e+06 |
| Bounding-box area (px²) | 1.802e+05 | 3.152e+05 | 4.108e+05 | 6.452e+05 | 6.67e+05 | 1.003e+06 | 1.347e+06 | 2.289e+06 |
| Polygon / bbox area ratio | 0.471 | 0.5348 | 0.6082 | 0.89 | 0.8467 | 0.9679 | 0.9818 | 0.9973 |
| Polygon / image area fraction | 0.0824 | 0.1338 | 0.1622 | 0.261 | 0.269 | 0.3931 | 0.4956 | 0.9221 |

## 10. Corner Ordering Analysis

Winding direction is computed via the shoelace signed area in image coordinates (+X right, +Y down), where positive signed area indicates **clockwise (CW)** order visually on screen and negative signed area indicates **counterclockwise (CCW)** order.

- Winding direction counts: `{'clockwise_cw': 15000}`
- First-point (`quad[0]`) quadrant relative to centroid: `{'bottom_left': 12, 'top_left': 14983, 'top_right': 5}`
- First-point vs `min(x+y)` extremum index: `{'index_0': 14993, 'index_3': 7}`
- Categories with mixed winding direction: **0**

## 11. Per-Category Statistics

| Category | TIFFs | JSONs | Img Ann | Meta | Valid Pairs | Miss Ann | Miss Img | Inv JSON | Inv Quad | OOB | TIFF Fail |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `01_alb_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 83 | 0 |
| `02_aut_drvlic_new` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 91 | 0 |
| `03_aut_id_old` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 71 | 0 |
| `04_aut_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 77 | 0 |
| `05_aze_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 147 | 0 |
| `06_bra_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 140 | 0 |
| `07_chl_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 62 | 0 |
| `08_chn_homereturn` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 118 | 0 |
| `09_chn_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 97 | 0 |
| `10_cze_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 95 | 0 |
| `11_cze_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 141 | 0 |
| `12_deu_drvlic_new` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 78 | 0 |
| `13_deu_drvlic_old` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 75 | 0 |
| `14_deu_id_new` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 69 | 0 |
| `15_deu_id_old` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 98 | 0 |
| `16_deu_passport_new` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 127 | 0 |
| `17_deu_passport_old` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 131 | 0 |
| `18_dza_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 148 | 0 |
| `19_esp_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 119 | 0 |
| `20_esp_id_new` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 103 | 0 |
| `21_esp_id_old` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 119 | 0 |
| `22_est_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 84 | 0 |
| `23_fin_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 75 | 0 |
| `24_fin_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 93 | 0 |
| `25_grc_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 131 | 0 |
| `26_hrv_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 88 | 0 |
| `27_hrv_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 158 | 0 |
| `28_hun_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 131 | 0 |
| `29_irn_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 95 | 0 |
| `30_ita_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 101 | 0 |
| `31_jpn_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 76 | 0 |
| `32_lva_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 121 | 0 |
| `33_mac_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 101 | 0 |
| `34_mda_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 119 | 0 |
| `35_nor_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 120 | 0 |
| `36_pol_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 96 | 0 |
| `37_prt_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 96 | 0 |
| `38_rou_drvlic` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 83 | 0 |
| `39_rus_internalpassport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 171 | 0 |
| `40_srb_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 131 | 0 |
| `41_srb_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 99 | 0 |
| `42_svk_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 118 | 0 |
| `43_tur_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 77 | 0 |
| `44_ukr_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 84 | 0 |
| `45_ukr_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 126 | 0 |
| `46_ury_passport` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 135 | 0 |
| `47_usa_bordercrossing` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 93 | 0 |
| `48_usa_passportcard` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 113 | 0 |
| `49_usa_ssn82` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 61 | 0 |
| `50_xpo_id` | 301 | 301 | 300 | 1 | 300 | 0 | 0 | 0 | 0 | 98 | 0 |

## 12. Invalid and Quarantined Record Summary

- Total entries written to `invalid_records.csv`: **5,263**
- Breakdown by classification: `{'OUT_OF_BOUNDS': 5263}`

## 13. Dataset Limitations

- **Out-of-bounds corners (partial document visibility):** 5,263 frame annotations (35.09%) contain at least one corner projected outside `[0, W) × [0, H)`. Any benchmark measuring corner error or IoU must explicitly document whether it evaluates on the full set (15,000 frames) or the fully-visible subset.
- **Template vs. frame distinction:** Each category folder includes 1 template TIFF and 1 category-level field-annotation JSON inside the same `images/` and `ground_truth/` trees. Evaluation loaders must exclude template files from frame evaluation.
- **Consistent video-derived frames:** Frames originate from 10 short video clips per document category (30 frames each), so adjacent frames share high visual correlation. Splits or summary metrics should account for clip-level grouping.
- **Synthetic/single-specimen categories:** Each category represents a single specimen of an ID/passport/driver-license type (not multiple distinct card holders per category).

## 14. Final Suitability Assessment

**Technical Classification: PASS WITH CAVEATS**

- All 15,050 TIFF images decoded cleanly with zero failures.
- All 15,050 JSON files parsed validly with zero syntax errors.
- All 15,000 image-level quadrilaterals are geometrically valid (non-degenerate, non-self-intersecting, convex, no duplicate vertices).
- Caveat: 5,263 / 15,000 (35.09%) frame annotations contain at least one corner projected outside image bounds [0, W) × [0, H) due to partial document visibility.
- Caveat: 50 template images and 50 category metadata JSONs coexist inside images/ and ground_truth/ and must be excluded from frame-level evaluation.

**Note:** This technical suitability assessment is strictly separate from legal/licensing approval. Do not treat a technical pass as permission to redistribute dataset assets.

## 15. Licensing Limitations

- **Licensing Status:** `PENDING VERIFICATION`
- Dataset-level redistribution rights for MIDV-500 remain unresolved.
- Do **not** redistribute dataset images, annotations, or videos.
- Do **not** commit or publish dataset assets inside public releases.
- Do **not** assume any downloader package license (e.g., MIT) applies to the underlying MIDV-500 dataset.

## 16. Recommended Next Steps

1. Review `invalid_records.csv` and `annotation_validation.json` to confirm handling of any out-of-bounds (partially visible) frames before finalizing the Phase 3 evaluation protocol.
2. Define two explicit evaluation slices in the benchmark harness: (a) all geometrically valid matched frame pairs, and (b) fully in-bounds (`0 <= x < W`, `0 <= y < H`) frame pairs.
3. Exclude the 50 template TIFFs (`images/<category>.tif`) and 50 category metadata JSONs (`ground_truth/<category>.json`) from frame-level document-boundary benchmarking.
4. Verify MIDV-500 licensing terms independently before any public release or redistribution.
5. Proceed to benchmarking classical CV detectors against the locked, read-only evaluation manifest.
