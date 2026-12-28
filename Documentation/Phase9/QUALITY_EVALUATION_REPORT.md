# Document Scanner App V2 — Phase 9 Quality Evaluation Report

**Document:** `Documentation/Phase9/QUALITY_EVALUATION_REPORT.md`  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Stage:** 5 — Evaluation, Regression, Security & Phase Closure  
**Date:** 2026-12-28  
**Authoritative Requirements Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` (`SRS v1.4` unapproved and non-authoritative)  
**Requirements Evaluated:** `F111` (blur/sharpness), `F112` (brightness/illumination), `F113` (overexposure/glare), `F114` (contrast), `F115` (composite score), `F116` (recommendations)  
**Status:** **`READY FOR INDEPENDENT REVIEW — CALIBRATION OPEN (`provisional_uncalibrated`)`**

> **Calibration notice:** No lawful human-rated document quality reference dataset is available in this workspace. All metrics in Section 4 reflect **deterministic synthetic degradation probes** only and **do not** establish real-world calibration, human agreement, or production accuracy. All thresholds, weights, and score caps remain **`is_provisional = True`**, **`is_calibrated = False`**, and **`calibration_status = "provisional_uncalibrated"`**.

---

## 1. Dataset and Provenance Audit

### 1.1 Workspace locations inspected (read-only)

| Location | Contents Observed | Licensing / Provenance Status | Phase 9 Quality Evaluation Use |
|---|---|---|---|
| `datasets/annotations/` | Empty (`0` files) | N/A | None |
| `datasets/evaluation/` | Empty (`0` files) | N/A | None |
| `datasets/input/` | Empty (`0` files) | N/A | None |
| `datasets/acquisition/midv500/` | `50` ID-category folders (metadata only; images not enumerated or opened in Stage 5) | `PENDING VERIFICATION` (`M2 = UNVERIFIED`; see `datasets/audit/phase3_step2/dataset_licensing_register.csv`) | **EXCLUDED** (licensing unresolved) |
| `results/evaluation/synthetic_fixtures/` | `6` synthetic PNG images + `manifest.json` (`dataset_id = "synthetic_phase7_stage4"`, `synthetic_only = true`, `seed = 42`, `detector_is_provisional = true`) | Project-generated synthetic geometry fixtures (no external assets) | **Diagnostic smoke check only** (no human quality ratings) |
| Legacy archives cited in `datasets/audit/phase3_step2/PHASE3_STEP2_DATASET_INVENTORY.md` | `smartdoc_qa` (research-use only; no human ratings), `mendeley_x3nm4cxr83_3` (4-corner GT only), `uvdoc` (integrity/license issues), `docreal`, `docunet_original`, `dir300` (0 annotations, restricted/unclear licenses) | Restricted, unresolved, or non-quality task (`dataset_licensing_register.csv`) | **NOT USED** |
| In-memory Stage 5 synthetic generator (`scratch/run_stage5_eval.py`) | Deterministic `1200×1600` BGR synthetic paper document (`seed = 42`, dark text bars, border, ±2 noise) + `1200×900` blank white page | Self-generated synthetic pixels; no private documents or external assets | **Controlled degradation & determinism probe only** |

*Note:* Sibling host folder `Mobile photo` outside the repository was **not** inspected or used (potentially private images without licensing/provenance). No dataset files were modified, extracted, copied, or redistributed.

### 1.2 Hash-verified existing synthetic fixtures (`results/evaluation/synthetic_fixtures/`)

All 6 files matched their recorded SHA-256 digests in `manifest.json` (`sha256_match = True`). They are synthetic Phase 7 boundary-detection fixtures and carry **no** human quality ratings:

| Sample ID | Stratum | Dimensions | SHA-256 (verified vs. manifest) | Quality Score | Tier | Provisional Metadata |
|---|---|---:|---|---:|---|---|
| `syn_p7_boundary_vertex_touch` | `boundary_touch` | `1000×800` | `83093247D65D864D9ED76CFA7F619B56692FDFB69F5BECFE0168C9E14E47BE20` | `81.167` | `Good` | `provisional_uncalibrated` |
| `syn_p7_irregular_notched` | `irregular_notched` | `1000×1000` | `D12B4B34A302D65A1BA09E422D19E4D2C9CCEAE499874E61318D269AD1B8F1E2` | `81.852` | `Good` | `provisional_uncalibrated` |
| `syn_p7_landscape_off_centre` | `off_centre_landscape` | `1280×960` | `5A00F436EE75A42CE8711A8C3A8116449EC568673634DCEE1F230EBAD77F8792` | `84.291` | `Good` | `provisional_uncalibrated` |
| `syn_p7_oblique_rotated_28deg` | `rotated_oblique` | `1100×1100` | `C11C1AD2527AAC5A85A4066AFD13E46D27436F074A8644EDC51451D37C654D3F` | `84.606` | `Good` | `provisional_uncalibrated` |
| `syn_p7_portrait_clean` | `in_bounds_portrait` | `960×1280` | `A803CF9249B7E1F1056B2136EF0B006C84B7C63AE65A4858A8D15B1943F09063` | `85.601` | `Excellent` | `provisional_uncalibrated` |
| `syn_p7_shadowed_skewed_text` | `shadowed_skewed` | `960×1200` | `657FE94CF498AB3054063D842B956DC5EE326B7ED77B92ECCAE70272C3858429` | `88.066` | `Excellent` | `provisional_uncalibrated` |

*MIDV-500 exclusion:* `MIDV-500` was **not** accessed, hashed, evaluated, or used in any quality or calibration check (`M2 = UNVERIFIED`).

---

## 2. Human-Rating Evidence Audit

| Required Element | Present in Repository? | Status |
|---|---|---|
| Annotation rubric | No | **UNAVAILABLE** |
| Rater instructions | No | **UNAVAILABLE** |
| Blur / sharpness human ratings | No | **UNAVAILABLE** |
| Brightness / illumination human ratings | No | **UNAVAILABLE** |
| Glare / clipping human ratings | No | **UNAVAILABLE** |
| Contrast / readability human ratings | No | **UNAVAILABLE** |
| Overall quality human ratings | No | **UNAVAILABLE** |
| Rater disagreement / adjudication records | No | **UNAVAILABLE** |
| Grouped calibration & held-out splits | No | **UNAVAILABLE** |

No ratings, annotations, or adjudication records were fabricated.

---

## 3. Human-Agreement Quality Metrics

Because no lawful human-rated reference dataset exists, **all real-world calibration/agreement metrics are `UNAVAILABLE`**:

- Rank correlation (Spearman / Kendall) vs. human overall ratings: **`UNAVAILABLE`**
- Quality-tier agreement (accuracy / weighted kappa): **`UNAVAILABLE`**
- Per-dimension human agreement (blur, brightness, glare, contrast): **`UNAVAILABLE`**
- Real-world per-condition error analysis & confidence intervals: **`UNAVAILABLE`**
- Real-world false-positive / false-negative examples: **`UNAVAILABLE`**

---

## 4. Controlled Synthetic Degradation Evaluation

Executed read-only via `backend/app/quality/service.py::assess_document_quality` (`scratch/run_stage5_eval.py`, output archived in `stage5_eval_results.json`) on Python `3.13.15`, NumPy `2.2.6`, OpenCV `5.0.0.93`.

- **Determinism (`r1 == r2`):** `True`
- **Input non-mutation (SHA-256 of raw buffer before/after):** `True`
- **Versions & provisional metadata:** `algorithm_version = "quality-primitives-v1"`, `scoring_config_version = "quality-scoring-v1"`, `recommendations_version = "quality-recommendations-v1"`, `is_provisional = True`, `is_calibrated = False`, `calibration_status = "provisional_uncalibrated"`

### 4.1 Blur / Sharpness Sweep (`GaussianBlur`, σ = `0.0 → 8.0`)

| Sigma | Blur Score | Composite Score | Tier | Assessment |
|---:|---:|---:|---|---|
| `0.0` | `1.0000` | `97.187` | `Excellent` | Sharp baseline |
| `0.5` | `1.0000` | `97.185` | `Excellent` | Saturated top of provisional curve |
| `1.0` | `1.0000` | `97.182` | `Excellent` | Saturated top of provisional curve |
| `1.5` | `1.0000` | `97.180` | `Excellent` | Saturated top of provisional curve |
| `2.0` | `1.0000` | `97.180` | `Excellent` | Monotonic non-increasing |
| `3.0` | `1.0000` | `96.280` | `Excellent` | Slight drop via contrast/edge softening |
| `5.0` | `0.8217` | `86.908` | `Excellent` | Blur score drops sharply |
| `8.0` | `0.3271` | `45.000` | `Poor` | Severe blur drops to `Poor` |

**Observation:** Strictly non-increasing across `σ ∈ [0.0, 8.0]` (`97.187 → 45.000`). Because synthetic sharp text bars have very high initial Laplacian variance, blur score stays saturated at `1.0` until `σ > 3.0`. Real-camera optical/motion blur requires human-rated calibration.

### 4.2 Overexposure & Localized Glare Sweep (`(255,255,255)` patch at `(600,700)` overlapping text)

| Patch Radius (px) | Localized Glare | Text Region Clipped | Overexposure Score | Applied Caps |
|---:|:---:|:---:|---:|---|
| `0` | `False` | `False` | `1.0000` | `[]` |
| `30` | `False` | `False` | `0.9940` | `[]` |
| `60` | `True` | `True` | `0.4500` | `['critical_text_region_glare']` |
| `100` | `True` | `True` | `0.4500` | `['critical_text_region_glare']` |
| `160` | `True` | `True` | `0.4500` | `['critical_text_region_glare']` |
| `240` | `True` | `True` | `0.4500` | `['critical_text_region_glare']` |

Additional edge probes:
- **Margin glare patch off text (`r=28 px` at `(40, 800)` on bright paper `242..245`):** `has_localized_glare = False`, `text_region_clipped = False`, `overexposure_score = 0.9996`, `applied_caps = []`, `rec_ids = []` (low surrounding contrast against white paper).
- **Blank pure-white page (`1200×900`, all `255`):** `likely_white_background = False`, `has_localized_glare = False`, `text_region_clipped = False`, `overexposure_score = 0.0`, `applied_caps = []`, `tier = "Indeterminate"`, `composite_score = None`.
- **Strongly brightened doc (`base * 1.45 + 75.0`):** `saturated_pct = 81.277%`, `is_widespread_overexposure = False`, `text_region_clipped = False`, `applied_caps = []`, `composite_score = 87.256`, `tier = "Excellent"`. (Text bars shifted from ~28 to ~115 remained unclipped; consistent with Stage 2 non-capping policy when text is not clipped, but documented under **`P9-S5-R04`** for future human-rating review.)

### 4.3 Contrast Reduction Sweep (`alpha * base + (1 - alpha) * 180`)

| Alpha | RMS Contrast | Dynamic Range | Text/BG Delta | Contrast Score | Class | Composite Score | Tier |
|---:|---:|---:|---:|---:|---|---:|---|
| `1.00` | `78.767` | `217.0` | `212.528` | `1.0000` | `Acceptable` | `97.187` | `Excellent` |
| `0.75` | `59.260` | `164.0` | `159.889` | `0.9362` | `Acceptable` | `96.289` | `Excellent` |
| `0.50` | `39.525` | `109.0` | `106.640` | `0.7169` | `Acceptable` | `91.511` | `Excellent` |
| `0.30` | `23.702` | `65.0` | `63.945` | `0.5411` | `Acceptable` | `87.681` | `Excellent` |
| `0.15` | `11.849` | `32.0` | `31.972` | `0.2962` | `Low` | `81.982` | `Good` |
| `0.05` | `4.048` | `11.0` | `10.924` | `0.1012` | `Low` | `58.474` | `Fair` |
| `0.00` | `0.000` | `0.0` | `None` | `None` | `Blank or Uniform` | `None` | `Indeterminate` |

**Observation:** Strictly monotonic across `alpha ∈ [1.00, 0.05]`, cleanly transitioning to `Indeterminate` at `alpha = 0.00` without dividing by zero or silently renormalizing weights.

### 4.4 Brightness Shift & Uneven Illumination Sweeps

Brightness scaling (`base * factor`):

| Factor | Mean Luminance | Brightness Score | Classification | `is_too_dark` | `is_too_bright` | Composite Score | Tier |
|---:|---:|---:|---|:---:|:---:|---:|---|
| `0.15` | `30.754` | `0.1809` | `Underexposed` | `True` | `False` | `66.024` | `Fair` |
| `0.30` | `61.908` | `0.3642` | `Underexposed` | `True` | `False` | `75.812` | `Good` |
| `0.50` | `103.703` | `0.8741` | `Dim` | `False` | `False` | `90.405` | `Excellent` |
| `0.75` | `155.966` | `0.8942` | `Optimal` | `False` | `False` | `96.289` | `Excellent` |
| `1.00` | `208.129` | `0.8593` | `Optimal` | `False` | `False` | `97.187` | `Excellent` |
| `1.15` | `218.820` | `0.8538` | `Bright` | `False` | `False` | `97.075` | `Excellent` |
| `1.30` | `219.547` | `0.8562` | `Bright` | `False` | `False` | `97.124` | `Excellent` |

Horizontal illumination gradient drop (`0 → 160` levels across width):

| Drop (levels) | Local Range | Local Mean Std | `is_uneven` | Brightness Score | Composite Score |
|---:|---:|---:|:---:|---:|---:|
| `0` | `38.743` | `12.309` | `False` | `0.8593` | `97.187` |
| `40` | `47.067` | `13.302` | `False` | `0.8480` | `96.960` |
| `80` | `61.384` | `19.856` | `False` | `0.7731` | `95.462` |
| `120` | `83.254` | `28.413` | `False` | `0.6753` | `93.506` |
| `160` | `109.062` | `37.652` | `True` | `0.5646` | `87.522` |

**Observation:** Uneven illumination is strictly monotonic (`0.8593 → 0.5646`). Brightness peaked near `Optimal` (`factor = 0.75`) and dropped cleanly when dark; at `factor = 1.15 → 1.30` brightness score ticked up slightly (`0.8538 → 0.8562`), recorded in **`P9-S5-R04`**.

---

## 5. Calibration Decision & Findings

- **No thresholds, weights, or caps were tuned or modified in Stage 5.**
- **Preserved invariants:** `is_provisional = True`, `is_calibrated = False`, `calibration_status = "provisional_uncalibrated"`.
- **SRS human-rated calibration acceptance criterion:** **`OPEN`**.
- **Related Stage 5 findings:**
  - **`P9-S5-R03` (High — Data Gate, `OPEN`):** No lawful human-rated quality reference dataset exists in the repository; `MIDV-500` remains excluded (`M2 = UNVERIFIED`).
  - **`P9-S5-R04` (Low — Calibration Note, `OPEN`):** Synthetic boundary observations recorded in §§4.2 and 4.4 (`overexposure_score=0.0` / `Indeterminate` on blank `255` page; `81.28%` background saturation with unclipped dark text yielding `Excellent 87.26`; `0.45` floor across radii `60–240 px`; `0.0024` non-monotonic uptick at `factor 1.15→1.30`; low-contrast margin patch `r=28 px` undetected). No code modified in Stage 5; revisit during future human-rated calibration.

---

**Report verdict:** Controlled synthetic quality diagnostics (`F111–F116`) are deterministic, non-mutating, and broadly monotonic under degradation, **but real-world quality calibration remains unestablished (`OPEN`)** pending lawful human-rated reference data.
