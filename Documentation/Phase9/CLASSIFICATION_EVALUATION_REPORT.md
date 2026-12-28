# Document Scanner App V2 — Phase 9 Classification Evaluation Report

**Document:** `Documentation/Phase9/CLASSIFICATION_EVALUATION_REPORT.md`  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Stage:** 5 — Evaluation, Regression, Security & Phase Closure  
**Date:** 2026-12-28  
**Authoritative Requirements Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` (`SRS v1.4` unapproved and non-authoritative)  
**Requirements Evaluated:** `F117–F121` (seven-class classical CV heuristic classification), `F122` (heuristic confidence estimate, top-K ranking, uncertainty)  
**Status:** **`READY FOR INDEPENDENT REVIEW — REAL-WORLD BENCHMARK UNAVAILABLE`**

> **Benchmark notice:** No lawful, independently labeled seven-class real-world document classification dataset exists in this workspace. Real-world classification metrics (Precision, Recall, Macro-F1, Accuracy, 7×7 confusion matrix) are **explicitly `UNAVAILABLE`**. Section 3 reports a **synthetic diagnostic probe only** (based on the project's existing unit-test generators and deterministic perturbations) and **must not** be cited as real-world benchmark accuracy.

---

## 1. Exact Seven SRS v1.3 Labels Verified

Runtime check against `backend/app/classification::DOCUMENT_CLASSES` confirmed an exact ordered match (`labels_exact_match = True`):

1. `Identity Cards`
2. `Receipts`
3. `Invoices`
4. `Forms`
5. `Certificates`
6. `Letters`
7. `General Documents`

---

## 2. Dataset & Licensing Audit

| Source Inspected | Image Count | 7-Class Labels? | Provenance / Licensing | Phase 9 Classification Use |
|---|---:|:---:|---|---|
| `datasets/annotations/`, `evaluation/`, `input/` | `0` | No | Empty | None |
| `datasets/acquisition/midv500/` | `15,000` frames (`50` ID categories; metadata only, not opened) | No (IDs only; no Receipts/Invoices/Forms/Certificates/Letters/General) | `PENDING VERIFICATION` (`M2 = UNVERIFIED`) | **EXCLUDED** |
| Legacy archives in `PHASE3_STEP2_DATASET_INVENTORY.md` | See Phase 3 inventory | No 7-class document-type annotations verified | Restricted/unresolved (`smartdoc_qa`, `uvdoc`, `docreal`, `docunet_original`, `dir300`) or corner-localization task (`mendeley_x3nm4cxr83_3`) | **NOT USED** |
| `results/evaluation/synthetic_fixtures/` | `6` PNGs (`seed = 42`) | No (geometry strata only) | Project synthetic fixtures (all 6 SHA-256 verified vs `manifest.json`) | **Diagnostic output check only** (§3.3) |
| Stage 3 test fixture generators (`backend/tests/test_classification.py`, read-only import) | `7` canonical synthetic images + `5` synthetic perturbations each (`42` total) + `4` edge fixtures | Synthetic design labels only | Project-owned classical synthetic drawing functions; no OCR text, no external/private assets | **Synthetic diagnostic probe only** (§3) |

**SRS collection-target check:** The SRS v1.3 proposed target of `30–50` samples per class (not itself a statistically validated minimum) is **`0 / 30–50` real independently labeled samples per class** across all 7 classes. No relabeling of non-classification datasets was performed.

---

## 3. Evaluation Metrics

### 3.1 Real-world independently labeled benchmark metrics — **`UNAVAILABLE`**

| Class | Support (real) | Precision | Recall | F1 |
|---|---:|:---:|:---:|:---:|
| `Identity Cards` | `0` | `UNAVAILABLE` | `UNAVAILABLE` | `UNAVAILABLE` |
| `Receipts` | `0` | `UNAVAILABLE` | `UNAVAILABLE` | `UNAVAILABLE` |
| `Invoices` | `0` | `UNAVAILABLE` | `UNAVAILABLE` | `UNAVAILABLE` |
| `Forms` | `0` | `UNAVAILABLE` | `UNAVAILABLE` | `UNAVAILABLE` |
| `Certificates` | `0` | `UNAVAILABLE` | `UNAVAILABLE` | `UNAVAILABLE` |
| `Letters` | `0` | `UNAVAILABLE` | `UNAVAILABLE` | `UNAVAILABLE` |
| `General Documents` | `0` | `UNAVAILABLE` | `UNAVAILABLE` | `UNAVAILABLE` |
| **Aggregate (Macro-F1 / Accuracy / 7×7 CM / Uncertainty & Fallback rates)** | **`0`** | **`UNAVAILABLE`** | **`UNAVAILABLE`** | **`UNAVAILABLE`** |

No real-world metrics were fabricated or inferred from synthetic fixtures.

### 3.2 Synthetic diagnostic probe (42 perturbed unit-test images — **NOT a real-world benchmark**)

Six deterministic variants per canonical Stage 3 synthetic fixture (`canonical`, `scale_0.75x`, `scale_1.50x`, `rot_+3deg`, `rot_-5deg`, `dim_0.65x`), executed read-only via `classify_document` + `evaluate_classification_confidence`:

- **Canonical fixtures matched:** `7 / 7` (`100%` of the Stage 3 design templates; expected baseline check, **not** generalization evidence)
- **Scale & brightness variants (`0.75x`, `1.50x`, `dim_0.65x`):** `21 / 21` matched expected class
- **All 42 synthetic variants matched:** `35 / 42` (`7` misses — **all 7 occurred on rotated `±3°/±5°` inputs!**)
- **Uncertain classifications (`is_uncertain = True`):** `6 / 42`
- **Fallback predictions (`General Documents`):** `4 / 42`
- **Non-mutation (raw input SHA-256 unchanged):** `42 / 42` (`True`)
- **Any `probability` / `calibrated_probability` key present:** **`False`** (`[]`)

Synthetic 7×7 probe matrix (rows = fixture source template, columns = predicted label; **diagnostic only, NOT benchmark accuracy**):

| Template \ Predicted | ID | Receipts | Invoices | Forms | Certs | Letters | General |
|---|---:|---:|---:|---:|---:|---:|---:|
| `Identity Cards` | `6` | `0` | `0` | `0` | `0` | `0` | `0` |
| `Receipts` | `0` | `6` | `0` | `0` | `0` | `0` | `0` |
| `Invoices` | `0` | `0` | `4` | `0` | `0` | **`2`** | `0` |
| `Forms` | `0` | `0` | `0` | `5` | `0` | **`1`** | `0` |
| `Certificates` | `0` | `0` | `0` | `0` | `4` | **`2`** | `0` |
| `Letters` | `0` | `0` | `0` | `0` | `0` | `6` | `0` |
| `General Documents` | `0` | `0` | `0` | `0` | `0` | **`2`** | `4` |

**Exact synthetic misses observed (all rotation-induced — Finding `P9-S5-R02`):**

| Fixture | Variant | Predicted | Raw Score | `confidence_estimate` | Margin | `is_uncertain` | Uncertainty Reasons |
|---|---|---|---:|---:|---:|:---:|---|
| `Invoices` | `rot_+3deg` | `Letters` | `0.7137` | `0.6748` | `0.2410` | **`False`** | `[]` |
| `Invoices` | `rot_-5deg` | `Letters` | `0.7360` | `0.8284` | `0.4894` | **`False`** | `[]` |
| `Forms` | `rot_-5deg` | `Letters` | `0.6989` | `0.8043` | `0.4439` | **`False`** | `[]` |
| `Certificates` | `rot_+3deg` | `Letters` | `0.6760` | `0.6796` | `0.2745` | **`False`** | `[]` |
| `Certificates` | `rot_-5deg` | `Letters` | `0.6255` | `0.6182` | `0.2419` | **`False`** | `[]` |
| `General Documents` | `rot_+3deg` | `Letters` | `0.4725` | `0.4645` | `0.1799` | `True` | `['low_confidence_estimate']` |
| `General Documents` | `rot_-5deg` | `Letters` | `0.4539` | `0.4536` | `0.1812` | `True` | `['low_confidence_estimate']` |

**Root cause (static code behavior):** Axis-aligned morphological horizontal/vertical line detectors lose table-grid, checkbox, and border responses rapidly under even `3°–5°` page skew, collapsing `Invoices`/`Forms`/`Certificates` evidence while prose-line cues remain strong enough to yield confident **`Letters`** predictions (`is_uncertain = False`). No fix was implemented in Stage 5.

### 3.3 Edge cases & Phase 7 synthetic fixtures (diagnostic only)

| Fixture | Predicted | Raw Score | `confidence_estimate` | Margin | `is_uncertain` | `fallback_reason` / Top-3 |
|---|---|---:|---:|---:|:---:|---|
| Narrow letter (hard neg for Receipt) | `General Documents` | `0.4686` | `0.3153` | `0.0105` | `True` | Top-3: `Letters (0.4708)`, `General Documents (0.4686)`, `Receipts (0.4603)` |
| Blank white page (`800×600`) | `General Documents` | — | `0.0000` | — | `True` | `blank_or_low_information` |
| Tiny image (`24×24`) | `General Documents` | — | `0.0000` | — | `True` | `too_small_for_layout` |
| Hybrid invoice + form boxes | `Invoices` | — | `0.7007` | `0.3351` | `False` | Top-3: `Invoices (0.6269)`, `Forms (0.2917)`, `Certificates (0.1506)` |
| `syn_p7_boundary_vertex_touch` | `Letters` | `0.5848` | `0.6074` | `0.2597` | `False` | `None` |
| `syn_p7_irregular_notched` | `General Documents` | `0.3736` | `0.3491` | `0.1828` | `True` | `weak_specific_evidence` |
| `syn_p7_landscape_off_centre` | `General Documents` | `0.5676` | `0.2450` | `0.0586` | `True` | `weak_specific_evidence` |
| `syn_p7_oblique_rotated_28deg` | `General Documents` | `0.2400` | `0.3870` | `0.1600` | `True` | `weak_specific_evidence` |
| `syn_p7_portrait_clean` | `General Documents` | `0.5829` | `0.2409` | `0.0541` | `True` | `weak_specific_evidence` |
| `syn_p7_shadowed_skewed_text` | `General Documents` | `0.5835` | `0.2408` | `0.0539` | `True` | `weak_specific_evidence` |

---

## 4. `F122` Confidence & Uncertainty Verification

Verified via `tests/test_confidence.py` (`5/5 passed`), `tests/test_classification_api.py` (`2/2 passed`), and the Stage 5 probe:

- **Deterministic top-K ordering:** Sorted by `(-raw_score, label)`.
- **Terminology invariant:** `confidence_kind = "heuristic_estimate"`; **zero** `probability` or `calibrated_probability` fields exist in dataclass dumps or JSON API payloads (`prob_keys = []`).
- **Uncertainty gates (provisional, uncalibrated):** `confidence_estimate < 0.55` (`low_confidence_estimate`) or `margin < 0.12` (`small_top_two_margin`), plus `blank_or_low_information`, `too_small_for_layout`, `single_candidate_no_margin`, `no_candidates_available`.
- **Fallback behavior:** `General Documents` fallback caps `confidence_estimate` at `0.49` and flags `is_uncertain = True` (`weak_specific_evidence` / `blank_or_low_information` / `too_small_for_layout`).
- **Provisional metadata:** `is_provisional = True`, `is_calibrated = False`, `calibration_status = "provisional_uncalibrated"` across all evaluated outputs.
- **No OCR / ML / GPU:** Verified by static AST scan (`21` files, `0` violations).

---

## 5. Open Findings Affecting Classification

- **`P9-S5-R02` (Medium — `OPEN`, not corrected in Stage 5):** Axis-aligned morphological features are sensitive to mild `±3°/±5°` skew on un-deskewed inputs, misclassifying `Invoices`, `Forms`, and `Certificates` as `Letters` with `is_uncertain = False` (`confidence_estimate` `0.62–0.83`). Recommendation: in a separately authorized future cycle, evaluate deskew-prioritized routing (preferring `warped` / deskewed input), user guidance when un-warped, or skew-robust features against labeled real data.
- **`P9-S5-R03` (High — Data Gate, `OPEN`):** No lawful independently labeled seven-class dataset exists locally; `MIDV-500` remains excluded (`M2 = UNVERIFIED`). Real-world benchmark performance remains unestablished.

---

**Report verdict:** Seven-class heuristic mechanics, `F122` uncertainty/fallback semantics, determinism, and non-mutation are verified on synthetic fixtures, **but real-world classification benchmark performance remains unestablished (`UNAVAILABLE`)**, and mild-skew sensitivity (`P9-S5-R02`) requires attention in future work.
