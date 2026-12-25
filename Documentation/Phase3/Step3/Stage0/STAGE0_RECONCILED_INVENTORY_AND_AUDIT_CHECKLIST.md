# Stage 0 — Reconciled Inventory and Audit Checklist

- **Project:** Document Scanner App V2
- **Phase / Step / Stage:** Phase 3 — Step 3 — **Stage 0 (Source & Audit Reconciliation)**
- **Verification Timestamp (UTC):** `2026-12-25`

---

## 1. Cross-Document Reconciliation

| Source / Artifact | Verified Status | Notes / Reconciled Findings |
| :--- | :--- | :--- |
| **SRS v1.4** (`Document_Scanner_App_V2_SRS_v1.4.docx`) | Preserved untouched | Used as current baseline per user instruction. On-disk `SRS_v1.4_FINAL_AUDIT_REPORT.md` & `SRS_v1.4_APPROVAL_CHECKLIST.md` still carry `Revised Draft — Pending User Approval` text; all **13 open decisions** remain `OPEN`. |
| **Phase 3 Step 2 Inventory** (`datasets/audit/phase3_step2/`) | Reconciled | All 8 candidate datasets accounted for; MIDV-500 (`PASS WITH CAVEATS`), Mendeley (`526` verified), SmartDoc 2015 (`NOT CONFIRMED`, deferred per **D6**). |
| **Step 3 Evaluation Protocol** (`Documentation/Phase3/Step3/PHASE3_STEP3_EVALUATION_PROTOCOL.md`) | Reconciled | Aligned to SRS v1.4; continuous image-boundary coordinates (`[0, W] × [0, H]`); convex-only primary IoU; killable worker process for timeout; exact **10 test categories** in §11. |
| **Consolidated Decision Register & Revised Plan** (`Phase3_Step3_Consolidated_Review/`) | Reconciled | All **7 approved decisions (D1–D7)** intact; **D5** corrected to two actual frame strata (`in_bounds`, `out_of_bounds`) with `complete` (`15,000`) as overall population and `50` templates excluded. |

---

## 2. Exact Mapping of All 10 Source-Protocol Test Categories (§11)

Verified verbatim against `Documentation/Phase3/Step3/PHASE3_STEP3_EVALUATION_PROTOCOL.md` §11 (lines 202–211):

1. EXIF orientations `1, 3, 6, 8` corner & dimension transformations (including inverse/round-trip checks and double-correction guard).
2. Coordinate normalization preserving original values and refusing silent clamping.
3. Cyclic corner-order invariance across all 4 shifts and CW/CCW reversals.
4. Rejection of twisted/bowtie permutations and self-intersecting polygons.
5. Polygon IoU accuracy on exact-match (`1.0`), disjoint (`0.0`), partial-overlap, and out-of-bounds quads.
6. Unified failure scoring (`NO_DETECTION`, `INVALID_GEOMETRY`, `PROCESSING_ERROR`, `TIMEOUT` → `IoU = 0.0` in denominator).
7. RGB and RGBA image loading without crashes.
8. Manifest integrity checks (SHA-256 verification, duplicate detection, template exclusion).
9. Reproducible aggregation and comparability-guard rejection of mismatched manifest hashes.
10. Timing instrumentation sanity (stage sums vs. total latency, warm-up exclusion).

*Status:* `10 / 10` verified exact match. Target location for future implementation: **`evaluation/tests/`** (**D1**).

---

## 3. MIDV-500 RGB / RGBA Frame vs. Template Reconciliation (**RESOLVED**)

Direct read-only header inspection of all `50` template TIFF files (`<cat>/images/<cat>.tif`) reconciled against `datasets/audit/midv500/image_integrity.json`:

| TIFF Population | Total Count | `RGB` | `RGBA` |
| :--- | ---: | ---: | ---: |
| Audited TIFF collection (total) | `15,050` | `15,038` | `12` |
| Template TIFFs (excluded from frame eval) | `50` | `38` | **`12`** |
| **Frame TIFFs (`complete` population)** | **`15,000`** | **`15,000`** | **`0`** |

**All `12` RGBA TIFFs are template images:**
`03_aut_id_old` `(599×369)`, `09_chn_id` `(1005×632)`, `19_esp_drvlic` `(672×419)`, `20_esp_id_new` `(588×369)`, `21_esp_id_old` `(1592×992)`, `28_hun_passport` `(594×418)`, `29_irn_drvlic` `(1008×633)`, `31_jpn_drvlic` `(3264×2049)`, `36_pol_drvlic` `(776×489)`, `40_srb_id` `(358×224)`, `46_ury_passport` `(1040×733)`, `49_usa_ssn82` `(618×393)`.

*Note:* **D4** RGBA handling policy remains mandatory in the loader contract for template/future/non-MIDV images.

---

## 4. Mendeley (`x3nm4cxr83-3`) Raw vs. Unique Candidate Reconciliation

Reconciled across legacy `results/dataset_audit_report.md` (Phase 11 Step 2), `results/external_annotation_verification_report.md` (Phase 11 Step 3), and `archives/orientation_audit_summary.txt`:

| Legacy Audit Source | Metric | Count | Reconciliation Explanation |
| :--- | :--- | ---: | :--- |
| Phase 11 Step 2 archive audit | Archive members total | `2,896` | `1,440` images + `1,456` CSV files = `2,896` exact! |
| Phase 11 Step 2 / Orientation audit | Raw image files vs. unique image IDs | `1,440` raw / `1,094` unique | `346` duplicate/multi-copy image files across directories (`1,440 - 1,094 = 346`). |
| Phase 11 Step 2 / Orientation audit | Raw CSV files vs. unique CSV IDs | `1,456` raw / `1,108` unique | `348` duplicate/multi-copy CSV files (`1,456 - 1,108 = 348`). |
| Orientation audit | Exact matched raw pairs / pairing issues | `1,439` / `32` | Raw-file-level pairing prior to unique-ID deduplication. |
| Phase 11 Step 3 verification | Unique paired candidates | `1,094` | Matches unique image IDs (`1,094`). |
| Phase 11 Step 3 verification | Unmatched or nonstandard records | `708` | Unmatched/non-paired items outside the `1,094` paired pool. |
| **Step 3 Final Eligibility (sum = `1,094`)** | `verified_individual` | `96` | Included in initial `526` verified evaluation pool. |
| | `verified_stratum_inferred` | `430` | Included in initial `526` verified evaluation pool. |
| | `quarantined_unresolved_space` | `538` | Excluded (`EXCLUDED_BY_PROTOCOL`). |
| | `excluded_invalid_geometry` | `29` | Excluded (`INVALID_ANNOTATION`). |
| | `excluded_visual_mismatch` | `1` | Excluded (`EXCLUDED_BY_PROTOCOL`). |

**Arithmetic check:** `96 + 430 + 538 + 29 + 1 = 1,094` exact match; `1,440 + 1,456 = 2,896` exact match.

---

## 5. Stage 0 Checklist Summary
- [x] Active Python (`3.13.15`) & OpenCV (`5.0.0`) verified without installing packages.
- [x] `cv2.intersectConvexConvex` confirmed available and probed.
- [x] All `10` exact test categories verified against protocol §11.
- [x] MIDV-500 frame vs. template RGB/RGBA distribution reconciled (`15,000` frames = `100% RGB`; all `12` RGBA are templates).
- [x] D5 feasibility verified (see `STAGE0_D5_SAMPLING_FEASIBILITY_REPORT.md`).
- [x] Mendeley raw vs. unique candidate counts reconciled (`1,440 + 1,456 = 2,896`; `96 + 430 + 538 + 29 + 1 = 1,094`).
- [~] **D7 Licensing:** Mendeley `CC BY 4.0` verified via Mendeley Data record; **MIDV-500 remains unverified for blanket dataset-level/redistribution/commercial rights** (`documents.pdf` not present locally).
