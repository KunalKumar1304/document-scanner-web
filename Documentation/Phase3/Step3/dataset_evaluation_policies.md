# Phase 3 — Step 3: Dataset-Specific Evaluation Policies

- **Project:** Document Scanner App V2
- **Mode:** Planning only (no dataset files modified, moved, or benchmarked)
- **Authoritative Source Counts:** `datasets/audit/phase3_step2/dataset_inventory.json` and `datasets/audit/midv500/`

---

## 1. MIDV-500 (`midv500`) — Primary ID-Card Geometric Evaluation

### Authoritative Population & Strata
| Stratum ID | Description | Frame Count | In Frame-Level Denominator? |
| :--- | :--- | ---: | :---: |
| `complete_population` | All matched, geometrically valid video frames | `15,000` | Yes (Stratum 1) |
| `in_bounds` | Frames with all 4 GT corners inside `[0, W) × [0, H)` | `9,737` | Yes (Stratum 2) |
| `out_of_bounds` | Frames with ≥ 1 GT corner outside `[0, W) × [0, H)` | `5,263` | Yes (Stratum 3) |
| `template_excluded` | Template TIFFs (`images/<cat>.tif`) and category metadata JSONs (`ground_truth/<cat>.json`) | `50` pairs | **No** (`EXCLUDED_BY_PROTOCOL`) |

### Mandatory Policy Rules
1. **Report all three strata independently:** Every benchmark report must show metrics for `15,000` (complete), `9,737` (in-bounds), and `5,263` (out-of-bounds). Never report only the `9,737` subset as the sole MIDV-500 headline score.
2. **Exclude templates explicitly:** The `50` template pairs are cataloged in the manifest with `exclusion_reason = "template_excluded"`.
3. **RGB and RGBA support:** `12` TIFF files use `RGBA` mode (`15,038` use `RGB`). The image loader must decode both cleanly; any pipeline-level alpha handling must be documented in `preprocessing_policy`.
4. **No clamping or silent dropping:** Out-of-bounds coordinates (`9,424` corner points total) are preserved verbatim. Primary IoU and NCE are computed in continuous un-clamped coordinates.
5. **No unverified clipping claims:** Out-of-bounds annotation coordinates **do not, by themselves, prove physical document clipping**. Treat them strictly as `out_of_bounds` geometry.
6. **Corner ordering:** All `15,000` annotations are clockwise (CW) in image coordinates, but `quad[0]` is **not guaranteed to be top-left**. Cyclic correspondence is mandatory.
7. **Cluster-aware diagnostics:** Preserve `category` and `clip_id` (e.g., `CA01`, `CS01`) in `dataset_metadata` so bootstrap uncertainty intervals account for 30-frame clip autocorrelation.
8. **Licensing restriction:** Dataset-level licensing remains **PENDING VERIFICATION**. Local read-only benchmarking only; no redistribution or bundling.

### Required Diagnostic Breakdowns (MIDV-500)
- Predictions extending outside `[0, W) × [0, H)` (`OUT_OF_BOUNDS_PREDICTION`).
- Viewport-clipped IoU (`IoU(G ∩ B, P ∩ B)`) as a **diagnostic** metric alongside primary un-clamped IoU on the `5,263` out-of-bounds stratum.
- Separate breakdown for boundary-touching / near-edge frames (e.g., GT corner within a documented margin of canvas edges) vs. extrapolated GT corners (`x < 0`, `x >= W`, `y < 0`, `y >= H`).
- Note that "partially visible" or "potentially clipped" subsets require explicit visual/evidence-based labeling — never infer physical clipping solely from coordinate sign.

---

## 2. Mendeley Document Corner (`mendeley_x3nm4cxr83_3`) — Primary Smartphone Geometric Evaluation

### Authoritative Population & Provenance
| Cohort | Count | Initial Protocol Status |
| :--- | ---: | :--- |
| Initial archive raw counts | `1,440` images / `1,456` CSV files | Legacy orientation audit reference |
| Unique paired candidates | `1,094` | Step 2/3 paired candidate pool |
| **Step 3 verified** (`verified_individual`: `96`, `verified_stratum_inferred`: `430`) | **`526`** | **INCLUDE (initial evaluation pool)** |
| Quarantined unresolved-space | `538` | **EXCLUDE** (`EXCLUDED_BY_PROTOCOL`: `quarantined_unresolved_space`) |
| Excluded invalid geometry | `29` | **EXCLUDE** (`INVALID_ANNOTATION`) |
| Excluded visual mismatch | `1` | **EXCLUDE** (`EXCLUDED_BY_PROTOCOL`: `excluded_visual_mismatch`) |

*(Remaining unmatched/nonstandard/duplicate raw records require explicit reconciliation against the `1,440` / `1,456` archive counts before expanding beyond the 526 verified pairs.)*

### Mandatory Policy Rules
1. **Verified subset only:** Only the **`526` Step 3 verified pairs** enter the initial Phase 3 evaluation manifest.
2. **Quarantine preservation:** Keep the `538` unresolved-space pairs, `29` invalid-geometry records, and `1` visual mismatch listed separately in manifest audit metadata — **never silently merge them into the benchmark pool**.
3. **EXIF & coordinate-space provenance:** Retain the exact Step 3 verified coordinate-space decisions (`corrected_direct`, `missing_exif_visual_identity`, `raw_transformed`). Apply EXIF transform (`1, 3, 6, 8`) exactly once and guard via `exif_applied`.
4. **Duplicate accounting:** Preserve intra-archive duplicate cluster IDs (`19` clusters reported in legacy audit) and known cross-archive linkage (`11` clusters; global cross-archive index truncated) so correlated samples are traceable and independent sample counts are reported transparently.
5. **Licensing status:** `CC BY 4.0` reported; verification on the current Mendeley release page remains pending.

---

## 3. SmartDoc 2015 — Challenge 1 (`smartdoc_2015_c1`) — Reserved Primary A4 Evaluation

### Current Status
- **Acquisition status:** **NOT CONFIRMED**.
- **Audit status:** Not audited.
- **Licensing:** `CC BY 4.0` reported verified for the original Challenge 1 release (must confirm inside acquired archive).

### Future Dataset Adapter Contract (No Schema Assumed)
When SmartDoc 2015 — Challenge 1 acquisition is approved and completed, integration must proceed through a dedicated read-only adapter implementing this contract **without inventing its schema beforehand**:

1. **Discovery & read-only inventory:** Recursively inspect files, sizes, extensions, and directory layout without modifying the archive or extracted directory.
2. **Automated integrity audit:** Verify every image decodes cleanly, validate every annotation file syntax/schema as actually observed, check 1-to-1 correspondence, coordinate bounds, convexity, self-intersection, and corner ordering.
3. **Manifest emission:** Emit a versioned, SHA-256-anchored manifest conforming to the common normalized evaluation record defined in `PHASE3_STEP3_EVALUATION_PROTOCOL.md`.
4. **Explicit strata definition:** Define strata based strictly on observed audit findings (e.g., background/video-sequence splits, in-bounds vs. out-of-bounds if present).
5. **Licensing verification:** Confirm included license text matches `CC BY 4.0` before marking the dataset approved for benchmark execution.

**Hard gate:** SmartDoc 2015 must remain `pending_acquisition_and_audit` until steps 1–5 are completed and reviewed.

---

## 4. Cross-Dataset Licensing Gate

No dataset is authorized for redistribution or public bundling by this plan. Before benchmark execution beyond local read-only inspection, record a dataset-specific evidence file containing the exact release/version, source URL, license text or terms, access date, permitted research/commercial use, attribution obligations, redistribution restrictions, and reviewer decision. MIDV-500 remains pending verification; Mendeley CC BY 4.0 remains pending confirmation against the current release; SmartDoc 2015 remains pending acquisition and in-archive license verification. A reported license label is not equivalent to clearance.

## 5. Non-Primary / Deferred Datasets (Reference Only)
- **SmartDoc-QA (`smartdoc_qa`):** Supplementary non-geometric quality evaluation only (no 4-corner GT; research-use restriction).
- **UVDoc (`uvdoc`):** Deferred due to severe reported archive integrity issues and upstream third-party licensing uncertainty.
- **DocReal (`docreal`), DocUNet original (`docunet_original`), DIR300 (`dir300`):** Deferred qualitative inspection only (0 verified 4-corner GT annotations).
