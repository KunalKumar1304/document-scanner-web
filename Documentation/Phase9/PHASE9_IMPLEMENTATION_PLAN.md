# Document Scanner App V2 — Phase 9 Implementation Plan

**Document:** `Documentation/Phase9/PHASE9_IMPLEMENTATION_PLAN.md`  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Plan Version:** `0.1 — Initial Planning Draft`  
**Prepared:** 2026-12-28  
**Repository:** `KunalKumar1304/document-scanner-web` (`main`, reference only)  
**Governing Requirements Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx`  
**Phase 8 Status:** CLOSED — `APPROVED FOR FORMAL PHASE 8 CLOSURE WITH MINOR FINDINGS` (2026-12-28)  
**Plan Status:** `CLOSED — APPROVED WITH DOCUMENTED RESIDUAL FINDINGS AND DEFERRED DATA/CALIBRATION GATE (2026-12-28)`  
**Implementation Status:** `PHASE 9 STAGES 0–5 CLOSED (2026-12-28) — DEFERRED DATA/CALIBRATION GATE OPEN — PHASE 10 OCR NOT AUTHORIZED`

> Stage 0 was approved for closure (`READY WITH LIMITATIONS`), Phase 9 Stage 1 (quality assessment primitives F111–F114) was formally closed on **2026-12-28** with verdict **`PASS — FORMALLY CLOSED`** (independent verification of `P9-S1-R01`–`P9-S1-R06`; final archive `Phase9_Stage1_Final_Review.zip`, SHA-256 `6F220741979AA60FB9E8F0A2F8DBB1A266738319ACEA29B6CFC5BC6061EBF0C9`; focused test result `68 passed`), Phase 9 Stage 2 (composite quality score F115, evidence-linked recommendations F116, and stateless orchestrator) was **FORMALLY CLOSED** on **2026-12-28** with verdict **`PASS WITH MINOR FINDINGS — P9-S2-R01 RESOLVED`** (`P9-S2-R01` Low: **`RESOLVED — INDEPENDENTLY CONFIRMED`**; `78 passed` focused Stage 1 + Stage 2; `313 passed, 1 warning` full backend regression; Stage 2 review archive `Phase9_Stage2_Implementation_Review_Corrected.zip`, `132,577` bytes, `33` entries, SHA-256 `E08D81993AD7B5317B77D9E9F55CDFAE8DF2908AEEBAE641707AAD2EDF201CD0`), Phase 9 Stage 3 (seven-class classical feature extraction & heuristic classification `F117–F121`) was **FORMALLY CLOSED** on **2026-12-28** with verdict **`PASS — APPROVED FOR FORMAL PHASE 9 STAGE 3 CLOSURE`** (`P9-S3-R01` Low: **`RESOLVED`**; `26 passed` Stage 3 unit tests; `171 passed` relevant regression; Ruff lint/format clean; `py_compile` clean; final archive `Phase9_Stage3_Final_Independent_Review.zip`, `54,733` bytes, `10` entries, SHA-256 `AF25AB8379481DB4FAE1ACBC05F3EC4DFF40EA2E830AF758119938C9AD719401`), Phase 9 Stage 4 (`F122` confidence & uncertainty, `API-11`, `API-12`, and frontend integration) was **FORMALLY CLOSED** on **2026-12-28** with verdict **`PASS WITH ONE LOW-SEVERITY FINDING`** (independent review recommendation: approved for formal closure; user closure approval dated `2026-12-28`; residual finding **`P9-S4-R01`** Low retained without correction as **`OPEN — ACCEPTED RESIDUAL`**; previously documented verification preserved: `234 passed, 1 warning` backend suite, Ruff clean across `81` files, ESLint clean, `29/29` Vitest files / `164 passed`, Vite build `251ms`, live Browser QA `PASS`; review archive `Phase9_Stage4_Independent_Review.zip`, `89,603` bytes, `21` entries, SHA-256 `FA7EC955E321721537858E98177D7C19AFC65DF33E3E84188981673F9C7650FD`), and **Phase 9 Stage 5 and Phase 9 overall** were **FORMALLY CLOSED** on **2026-12-28** by explicit user authorization with final verdict **`CLOSED — APPROVED WITH DOCUMENTED RESIDUAL FINDINGS AND DEFERRED DATA/CALIBRATION GATE`** (`P9-S5-R01`: **`INDEPENDENTLY VERIFIED — CORRECTION COMPLETE`**, independently reproduced `348 passed, 1 warning` / `73.80s` / exit `0`, Ruff clean across `81` files; `P9-S5-R03` High data/calibration gate, `P9-S5-R02`, `P9-S5-R04`–`R06`, and `P9-S4-R01` remain **`OPEN`** as accepted residuals/deferred limitations; `P9-S5-R07` **`INFORMATIONAL — DOCUMENTED`**). All quality thresholds/weights/scores and classification heuristics/confidence gates remain provisional/uncalibrated (`is_provisional = True`, `is_calibrated = False`, `calibration_status = "provisional_uncalibrated"`), human-rated quality calibration acceptance remains **OPEN**, and the real-world seven-class benchmark remains **`UNAVAILABLE`**. SRS v1.3 remains authoritative (`SRS v1.4` non-authoritative), `BLK-P6-01 = OPEN`, `M2 = UNVERIFIED`, `MIDV-500` excluded, `F130–F132` excluded, and Phase 10 OCR remains **`NOT AUTHORIZED`**.

---

## 1. Purpose and Phase Objective

Phase 9 implements the SRS v1.3 V3 capabilities for:

1. **Document Quality Assessment — F111–F116**
   - Blur / sharpness
   - Brightness and illumination uniformity
   - Overexposure and destructive glare
   - Global/local contrast and text-to-background separation
   - Composite image-quality score and tier
   - Deterministic recommendations

2. **Automatic Document Classification — F117–F122**
   - Seven-class, training-free classical CV classification
   - ID-card, paper-document, receipt, and form-specific evidence
   - Per-class heuristic scores and top-K ranking
   - Uncertainty handling and confidence-estimate reporting

3. **API and frontend integration**
   - API-11: per-image quality assessment
   - API-12: per-image classification
   - Explainable quality and classification results in the existing React application

The phase must deliver these capabilities without changing the completed Phase 7 detector or Phase 8 batch/multi-page implementation.

### 1.1 Governing principle

SRS v1.3 is the sole authoritative requirements baseline. Its numeric thresholds, score weights, and class heuristics are explicitly proposed and must remain visibly provisional until evaluated against appropriate reference data. A passing unit-test suite alone does not justify declaring a threshold, score, or confidence estimate calibrated.

### 1.2 Phase 9 success definition

Phase 9 is complete only when:
- F111–F116 and F117–F122 have traceable implementation and verification evidence.
- API-11 and API-12 meet their documented contracts.
- Quality-score calibration is supported by human-rated reference evidence.
- Classification evaluation reports all mandatory metrics on a suitably labeled, independently evaluated seven-class dataset.
- Uncertain classifications are surfaced honestly; heuristic confidence is never mislabeled as probability.
- Existing scanning, enhancement, batch, multi-page, and export behavior remains regression-safe.
- All unresolved limitations are documented rather than hidden or converted into unsupported PASS claims.

---

## 2. Scope and Traceability

### 2.1 Included requirements

| Requirement | SRS v1.3 meaning | Planned deliverable |
|---|---|---|
| F111 | Blur detection | Resolution-controlled sharpness metric, normalized sub-score, blur tier/warning |
| F112 | Brightness assessment | Mean/percentile luminance, 4×4 local illumination statistics, brightness classification |
| F113 | Overexposure detection | Saturation ratio, localized glare clusters, text-region clipping evidence |
| F114 | Contrast assessment | Global/local contrast and foreground/background separation; safe blank-page behavior |
| F115 | Image quality score | Deterministic 0–100 score, tier, sub-score breakdown, calibration status |
| F116 | Quality recommendations | Ordered, evidence-linked capture advice and supported enhancement actions |
| F117 | Document type identification | Seven-class rule-based classifier and per-class scores |
| F118 | ID card detection | Card geometry, photo-box and field-band evidence |
| F119 | Paper document detection | Invoice/certificate/letter/general-page distinctions |
| F120 | Receipt detection | Elongation, narrow text-column and item/price layout evidence |
| F121 | Form detection | Boxes, checkboxes, underlines and ruled-grid evidence |
| F122 | Classification confidence | Top-K scores, heuristic confidence estimate, margin, uncertainty flag |

### 2.2 Seven mandatory classes

The classifier must return one of the exact SRS v1.3 labels:

1. `Identity Cards`
2. `Receipts`
3. `Invoices`
4. `Forms`
5. `Certificates`
6. `Letters`
7. `General Documents`

`General Documents` is the catch-all class when no specific class clears the acceptance/uncertainty rules. It must not be used to conceal a broken feature extractor or silently convert every ambiguous sample into a confident result.

### 2.3 API scope

| API | Method and route | Purpose |
|---|---|---|
| API-11 | `POST /api/v1/sessions/{session_id}/images/{image_id}/quality` | Quality assessment for `target: original \| warped` |
| API-12 | `POST /api/v1/sessions/{session_id}/images/{image_id}/classify` | Seven-class classification; optional OCR cues are not used in Phase 9 |

The endpoint paths and response structures remain aligned with SRS v1.3 §21.1. No new batch-level API is assumed by this plan. The frontend may request per-image results for pages already managed by Phase 8, subject to bounded request behavior and existing session ownership rules.

### 2.4 Explicitly excluded

- Phase 10 OCR: F123–F129, API-13/API-14, Tesseract installation/execution, OCR text cues, searchable PDF, TXT export, clipboard OCR.
- Optional F130–F132.
- Any deep-learning, neural-network, pretrained, learned embedding, model-training, or GPU/CUDA classification or quality model.
- Changes to `backend/app/detection/*` or the Phase 7 frozen `backend/app/enhancement/pipeline.py`.
- Changes to detector weights, detector approval, `BLK-P6-01`, `M2`, or `is_provisional`.
- Reopening or modifying Phase 7 or Phase 8 closure records.
- Database, accounts, cloud sync, telemetry upload, or external image-processing services.
- New dependencies unless separately justified and explicitly approved. The default plan uses already approved/current project dependencies only.
- Unrequested changes to batch orchestration, page ordering, PDF/ZIP export, session lifecycle, or unrelated UI.

---

## 3. Mandatory Project Invariants and Boundaries

The following are hard constraints throughout Phase 9:

| Invariant | Required state |
|---|---|
| Governing SRS | v1.3 only; v1.4 remains unapproved and is not a requirements source |
| `BLK-P6-01` | `OPEN` |
| `M2` dataset licensing | `UNVERIFIED` |
| Detector output | `is_provisional = True` remains preserved and visible |
| Phase 7 detector files | `backend/app/detection/*` frozen |
| Phase 7 enhancement pipeline | `backend/app/enhancement/pipeline.py` frozen |
| Phase 8 | CLOSED; no reopening or retroactive edits |
| F130–F132 | Excluded |
| Phase 10 OCR | Not authorized; no OCR engine, text extraction, or OCR-derived features |
| Phase 11–12 | Not in scope |
| Archives | Read-only; no extraction, renaming, deletion, replacement, or modification |
| Git | User performs all staging, commits, branches, and pushes |
| Legacy Streamlit app | Separate and untouched |

### 3.1 MIDV-500 licensing restriction

`M2 = UNVERIFIED` means MIDV-500 must not be treated as an approved evaluation dataset or redistributed/modified for Phase 9 until its licensing status is independently resolved and explicitly cleared. The dataset inventory may be inspected read-only to understand available material, but no Phase 9 evaluation may rely on it while this gate remains unresolved.

### 3.2 Provisional detector handling

The quality and classification modules must not promote, approve, or reinterpret the detector. If assessment depends on a warped document, the result must retain provenance identifying the selected image target and must not imply that a provisional detection result has become production-approved.

---

## 4. Architecture and Design Principles

### 4.1 Proposed module boundaries

Subject to Stage 0 source-tree verification:

```text
backend/app/
  quality/
    __init__.py
    schemas.py
    luminance.py
    blur.py
    brightness.py
    overexposure.py
    contrast.py
    scoring.py
    recommendations.py
    service.py
  classification/
    __init__.py
    schemas.py
    features.py
    geometry.py
    layout.py
    rules.py
    confidence.py
    service.py
  api/
    quality.py          # or existing router module, if already present
    classification.py   # or existing router module, if already present
```

Frontend additions/changes, subject to the existing component organization:

```text
frontend/src/
  types/
    api.ts
  services/
    api.ts
  components/
    quality/
      QualityAssessmentPanel.tsx
      QualityScoreBadge.tsx
      QualityRecommendations.tsx
    classification/
      ClassificationPanel.tsx
      ClassificationCandidates.tsx
  pages/ or components/batch/
    integrate per-page results into the existing workspace / organizer
```

These are proposed logical boundaries, not permission to create files immediately. Stage 0 must inspect the actual current tree and reuse existing modules/router conventions rather than duplicate or overwrite them.

### 4.2 Service contracts

- Quality and classification are independent services with typed input/output schemas.
- Both operate on a validated in-memory image representation or a safely resolved existing session image.
- Neither service owns session storage, image upload, scanning, enhancement, or export lifecycle.
- API routers perform request validation, session/image ownership checks, target selection, and structured error translation.
- Services must not mutate source images, stored originals, warped images, page records, or batch state.
- Assessment must be deterministic for the same image bytes, configuration, and algorithm version.
- All metrics and evidence should be inspectable; avoid opaque aggregate-only responses.

### 4.3 Image target semantics

- `target="original"` assesses the normalized uploaded image.
- `target="warped"` assesses the existing warped/rectified result.
- If the requested warped image does not exist, return the SRS-consistent structured error; do not silently substitute the original.
- No endpoint may trigger detection or scanning as a hidden side effect.
- The response must identify the target actually assessed and relevant dimensions.
- Classification accepts a rectified or standalone image and remains independent of boundary detection. The API may use the stored image associated with the request, but must not require a successful detector result.

### 4.4 Canonical luminance

All quality metrics use canonical 8-bit perceptual luminance `Y` in `[0,255]`, aligned with SRS v1.3 §18. Conversion must be centralized and tested. Do not let individual metrics independently choose inconsistent BGR/RGB/grayscale conversions.

For blur assessment, use a standardized working resolution (SRS proposes a 1000-pixel longest edge) or a validated scale-normalized alternative. Preserve the original image dimensions in metadata and do not modify stored image pixels.

---

## 5. Data Readiness and Calibration Gates

Data readiness is the first substantive gate, not an implementation afterthought.

### 5.1 Quality reference data

F111/F115 require reference calibration and human-rated quality evidence. Before implementation is allowed to claim calibrated status, establish:
- A lawful, documented source for each reference image.
- Stable image IDs and immutable source checksums.
- Human annotations for sharpness/blur, illumination, glare/clipping, contrast/readability, and an overall quality rating.
- Annotation rubric, rater instructions, adjudication procedure, and disagreement recording.
- Capture diversity: resolution, orientation, paper type, lighting, blur type, glare, faded ink, blank pages, and mixed conditions.
- Grouped train/calibration/held-out evaluation split where multiple images originate from the same physical document or capture session.
- No leakage of transformed variants of one source document across calibration and held-out sets.

Synthetic controlled degradations may supplement unit and monotonicity tests, but they do not replace human-rated reference images for production calibration.

### 5.2 Classification evaluation data

SRS v1.3 §19.2 gives a proposed initial collection target of 30–50 samples per class (210–350 total) and explicitly says this is not a statistically validated minimum. The plan must:
- Inventory all currently available candidate datasets and their licenses/permissions.
- Verify label mapping to the exact seven SRS classes.
- Record source provenance, checksums, document-level grouping, image dimensions, and class counts.
- Include varied lighting, layouts, aspect ratios, scan/camera capture conditions, and an ambiguous/hybrid stress subset.
- Separate development/calibration samples from the final held-out evaluation set by source document/person/issuer/session as applicable.
- Report class imbalance and sample-size limitations.
- Exclude MIDV-500 while `M2 = UNVERIFIED`.
- Never silently relabel a dataset category to fit the seven-class taxonomy.

If adequate lawful evaluation data is unavailable, the plan must report the gap and keep performance claims provisional. A smaller convenience set must not be represented as a validated benchmark.

### 5.3 Data-readiness exit gate

Stage 0 must produce a data-readiness matrix with one of:
- `READY`: lawful, sufficiently annotated data is available for the required calibration/evaluation.
- `READY WITH LIMITATIONS`: usable evidence exists, but named class/condition gaps remain and claims are restricted.
- `BLOCKED`: mandatory calibration/evaluation cannot be performed lawfully or meaningfully.

A `BLOCKED` gate prevents implementation from being authorized as a production-calibrated feature. The user may separately authorize a bounded provisional implementation, but it must not claim the unmet SRS calibration acceptance criteria.

---

## 6. Stage Plan

The proposed stage sequence is deliberately consolidated to avoid repeated review cycles. Each stage should have one implementation report/evidence bundle, one independent review, and one explicit closure decision. Stage authorization is separate; approval of this plan alone does not authorize implementation.

### Stage 0 — Baseline, Source-Tree & Dataset Readiness Audit

**Objective:** Establish exact integration points, current dependencies, current API/frontend conventions, and lawful evaluation-data readiness before design is locked.

**Mode:** Read-only inspection and documentation only.

**Tasks:**
1. Confirm Phase 8 closure report and current mandatory invariants.
2. Inspect existing backend routers, schemas, services, session/image storage records, and error handling.
3. Inspect frontend API types/services, scanner workspace, batch page/organizer, and current loading/error patterns.
4. Inspect existing test/evaluation conventions and the Phase 3 dataset inventory/protocol.
5. Inventory available quality reference images and seven-class classification data; inspect licensing evidence without modifying datasets.
6. Confirm installed dependency versions from the project environment without installing or upgrading anything.
7. Identify any existing partial quality/classification code to reuse or explicitly avoid duplicating.
8. Produce an exact proposed file-change matrix and data-readiness verdict.

**Deliverables:**
- `Documentation/Phase9/STAGE0_READINESS_REPORT.md`
- Updated Phase 9 plan only if Stage 0 finds material architecture or scope changes.

**Exit criteria:**
- Exact source-tree integration points documented.
- No protected file modification.
- Data-readiness verdict and evidence documented.
- No dependency addition assumed.
- No implementation or tests executed.

### Stage 1 — Quality Assessment Primitives (F111–F114)

**Objective:** Implement deterministic, independently testable quality diagnostics.

**Backend capabilities:**
- Shared canonical luminance conversion `Y ∈ [0,255]`.
- Blur/sharpness metric with standardized working resolution.
- Brightness mean, P5/P50/P95, and 4×4 local tile illumination statistics.
- Overexposure percentage and localized connected glare evidence, distinguishing blank white margins from clipped text-bearing regions.
- Global/local contrast, dynamic range, RMS contrast, and foreground/background separation.
- Safe behavior for blank, near-blank, uniform, tiny, low-resolution, grayscale, alpha, and malformed images.

**Tests:**
- Known sharp vs. controlled blur ordering.
- Resolution/resampling sensitivity checks.
- Underexposure, over-brightness, uneven illumination.
- Clean white page vs. glare over text.
- Faded thermal receipt and low-contrast samples.
- Blank-page behavior with no crash or fabricated text foreground.
- Color/grayscale/alpha input normalization.
- Determinism and non-mutation of source arrays.

**Exit criteria:**
- F111–F114 service schemas and outputs are deterministic.
- Raw metrics, normalized scores, and warnings are traceable.
- Proposed thresholds remain marked provisional until Stage 2 calibration.
- No source image or Phase 7/8 state mutation.

### Stage 2 — Composite Quality Score & Recommendations (F115–F116)

**Objective:** Compose diagnostic outputs into an explainable score and actionable recommendations.

**Quality score:**
- Produce a deterministic 0–100 score and `Excellent`, `Good`, `Fair`, or `Poor` tier.
- Return all four sub-scores and the score configuration/version.
- Implement the SRS formula `Q = 100 × Σ(wᵢ × sᵢ)`, with weights summing to 1.
- Treat SRS weights (Blur 0.35, Contrast 0.25, Brightness 0.20, Overexposure 0.20), tier boundaries (85/70/50), and critical caps (e.g. severe blur/heavy text glare `Q ≤ 45`) as PROPOSED until calibration evidence justifies them.
- Do not silently retune thresholds on the held-out evaluation set.
- Expose calibration state, e.g. `is_calibrated`, and retain provisional status until the human-rated calibration gate passes.

**Recommendations:**
- Deterministic, ordered, and directly linked to triggered diagnostic evidence.
- Each flagged deficiency must produce at least one specific action.
- Capture advice and enhancement actions must be distinguished.
- Only recommend enhancement presets/actions that already exist and are supported by the current application.
- Never claim that an enhancement will recover irreversibly clipped or blurred information.
- No auto-apply behavior; user retains control.

**Calibration/evaluation:**
- Compare score/tier against human ratings using rank correlation and classification agreement as described by SRS.
- Report per-condition and aggregate behavior, rater disagreement, confidence intervals where feasible, and failure examples.
- Verify monotonicity under controlled blur/glare/contrast degradation and exact reproducibility.

**Exit criteria:**
- F115/F116 domain-level unit and integration tests pass. *(API-11 contract and frontend integration tests belong to Stage 4 and are not required for Stage 2; this clarification aligns the exit criterion with approved Stage 2 scope, leaves existing implementation and verification evidence unchanged, and does not authorize Stage 4 work.)*
- Every warning has an evidence-linked recommendation.
- Calibration report explicitly supports or rejects production thresholds.
- If reference data is insufficient, score remains explicitly uncalibrated and the unmet acceptance criterion remains open.

### Stage 3 — Seven-Class Feature Extraction & Heuristic Classification (F117–F121)

**Objective:** Implement explainable classical feature extraction and class-specific scoring without OCR or learned models.

**Feature families:**
- Geometric: aspect ratio, orientation, page proportions, region occupancy, border/frame geometry.
- Structural: horizontal/vertical line density, morphology-derived intersections, box/checkbox contours, grid regularity.
- Layout: text-like region density and spatial distribution using image morphology/projection features only; no OCR text recognition.
- Class-specific cues:
  - Identity Cards: compact card ratio, framed geometry, photo-box-like region, sparse aligned field bands.
  - Receipts: elongated strip ratio, narrow column, item/price line distribution.
  - Invoices: standard page geometry, table grid, aligned amount columns, footer totals region.
  - Forms: field boxes, checkboxes, underlines, repeated label/field structure.
  - Certificates: decorative border, centered symmetric layout, seal/emblem-like region, signature area.
  - Letters: prose-like line groups, salutation/signature spacing, low table-grid density.
  - General Documents: catch-all when specific class evidence is weak or conflicting.

**Scoring design:**
- Explicit, deterministic, interpretable rule contributions.
- Per-class raw heuristic score and evidence breakdown.
- No feature may rely on OCR availability or OCR-derived text.
- No feature may depend on the provisional detector being accepted as production.
- Avoid brittle single-threshold rules; evaluate sensitivity across resolution, skew, crop, and layout variation.
- Ensure class-specific cues are not double-counted as independent evidence when derived from the same underlying feature.

**Tests:**
- Positive and hard-negative fixtures for every class.
- ID card vs. decorative certificate.
- Invoice vs. form.
- Receipt vs. narrow letter/document.
- Letter vs. general document.
- Hybrid/ambiguous layouts.
- Rotation/orientation and mild perspective variation.
- Blank, low-information, and corrupt inputs.
- Determinism and feature-extraction non-mutation.

**Exit criteria:**
- Seven exact class labels and per-class scores always returned for valid inputs.
- Classifier runs with OCR absent and does not import/call OCR modules.
- Feature evidence is exposed for diagnostics.
- No deep learning, model weights, training, or GPU dependency.

### Stage 4 — Confidence, Uncertainty, API-11/API-12 & Frontend Integration (F122)

**Objective:** Expose quality and classification services through stable APIs and integrate understandable results into the existing UI.

**Classification confidence:**
- Distinguish raw `classification_score`, normalized heuristic `confidence_estimate`, and calibrated probability.
- Derive confidence estimate from top-1 score strength and top-1/top-2 margin.
- Apply SRS proposed uncertainty gates (`confidence < 0.55` or top-two margin `< 0.12`) only after calibration/evaluation; otherwise label them provisional.
- Return top-K ranked candidates and `is_uncertain`.
- Never serialize heuristic confidence as `probability`.
- `General Documents` may be the fallback label, but uncertainty must remain explicit.

**API-11 response proposal:**
- `target`, image dimensions, algorithm/config version.
- `blur`, `brightness`, `overexposure`, `contrast` diagnostic objects.
- `score`, `tier`, all sub-scores, calibration state.
- Ordered `recommendations` with evidence keys and supported action identifiers.

**API-12 response proposal:**
- `label`, `classification_score`, `confidence_estimate`, `is_uncertain`.
- `top_k` ranked class/score/evidence entries.
- Feature/algorithm version and image target metadata.
- Explicit statement that scores/confidence are heuristic and not calibrated probabilities.

**OCR exclusion:**
- API-12 must operate with OCR disabled.
- Do not implement or activate `use_ocr_cues=true` in Phase 9. Keep the request field absent or reject unsupported activation with a structured validation response; do not fabricate OCR cues.
- Do not add OCR readiness dependencies.

**Frontend:**
- Add per-page quality summary, tier, sub-score breakdown, and actionable recommendations.
- Add classification label, uncertainty indicator, and top candidate evidence.
- Clearly display provisional/uncalibrated state.
- Loading, empty, unsupported target, validation, expired session, and server-error states must be explicit.
- Do not display fabricated Phase 10/OCR status.
- Keep existing Phase 8 organizer, queue, export, and F61 handoff behavior unchanged.

**Exit criteria:**
- API-11/API-12 contract and integration tests pass.
- Frontend type-check, lint, component tests, and production build pass.
- Browser QA verifies desktop/mobile layouts and accessibility.
- API calls do not mutate stored images, page order, batch state, or exports.

### Stage 5 — Evaluation, Regression, Security & Phase Closure

**Objective:** Verify the complete Phase 9 feature set and preserve all earlier phase behavior.

**Required evidence:**
- Quality evaluation report: dataset provenance, human-rating rubric, calibration split, thresholds/weights, rank correlation, tier agreement, controlled degradation monotonicity, limitations.
- Classification evaluation report: per-class Precision/Recall, Macro-F1, full 7×7 confusion matrix, accuracy, confidence-estimate distributions, uncertain/fallback rate, class counts, and ambiguous/hybrid subset results.
- API-11/API-12 contract and integration test results.
- Full backend regression, frontend regression, Phase 7 regression/evaluation, Phase 8 batch/multi-page regression, lint/format/type-check/build results.
- Security checks: session ownership, path confinement, malformed image handling, no unintended filesystem writes, no data leakage between sessions, safe structured errors, no OCR subprocess or external service.
- Performance checks: representative image sizes and batch-page UI behavior; no unbounded parallel quality/classification requests; record latency and memory without weakening existing limits.
- Manual UI QA for result visibility, uncertainty, loading/error states, and responsive layouts.

**Exit criteria:**
- All Phase 9 acceptance criteria pass or are explicitly retained as open limitations with evidence.
- No Critical/High/Medium unresolved Phase 9 defect is waived silently.
- Mandatory invariants remain unchanged.
- Closure report records exact test provenance, commands, results, calibration status, dataset limitations, and residual risks.
- Formal Phase 9 closure requires separate explicit user authorization.

---

## 7. Proposed File Change Matrix

Exact paths must be reconciled against the live tree during Stage 0. The table is a proposal, not an authorization.

| Area | Proposed action | Constraints |
|---|---|---|
| `backend/app/quality/` | Create modular quality service if absent | Canonical luminance, typed schemas, deterministic classical metrics |
| `backend/app/classification/` | Create modular classifier if absent | Training-free, explainable seven-class heuristics |
| `backend/app/api/` | Add or extend API-11/API-12 routers | Reuse current router registration and session access patterns |
| `backend/app/schemas/` or existing schema location | Add response/request models | No duplicate schema definitions |
| `backend/tests/unit/` | Add quality/classification unit tests | Exact existing test layout to be confirmed |
| `backend/tests/integration/` | Add API-11/API-12 integration tests | Preserve session ownership and error semantics |
| `backend/tests/evaluation/` or existing evaluation path | Add deterministic evaluation runners | Reuse Phase 3 conventions; no hidden network/data downloads |
| `frontend/src/types/api.ts` | Extend typed API contracts | Backward-compatible additions |
| `frontend/src/services/api.ts` | Add quality/classification calls | Reuse shared API/error handling |
| `frontend/src/components/quality/` | Add quality UI components | Only if no existing equivalents |
| `frontend/src/components/classification/` | Add classification UI components | Only if no existing equivalents |
| Existing scanner/batch page | Integrate per-image result panels | Do not refactor unrelated Phase 8 flows |
| `Documentation/Phase9/` | Create plan, stage reports, evaluation reports, closure report | Documentation only unless stage-specific authorization permits report creation |

No Phase 7/8 files, archives, datasets, dependency manifests, SRS documents, or legacy app files are authorized for modification by this plan.

---

## 8. API Contract and Error Handling Requirements

### 8.1 API-11 — Quality

**Request**
```json
{
  "target": "warped"
}
```

**Response shape (illustrative; exact schema to be finalized in Stage 0/Stage 1):**
```json
{
  "target": "warped",
  "width": 2480,
  "height": 3508,
  "algorithm_version": "quality-classical-v1",
  "calibration_status": "uncalibrated",
  "blur": {
    "raw_metric": 0.0,
    "score": 0.0,
    "tier": "Blurry",
    "warning": true
  },
  "brightness": {
    "mean": 0.0,
    "p5": 0.0,
    "p50": 0.0,
    "p95": 0.0,
    "local_variation": 0.0,
    "score": 0.0,
    "classification": "Underexposed"
  },
  "overexposure": {
    "saturated_percent": 0.0,
    "glare_cluster_count": 0,
    "text_region_clipped": false,
    "score": 0.0,
    "warning": false
  },
  "contrast": {
    "rms": 0.0,
    "dynamic_range": 0.0,
    "text_background_delta": null,
    "score": 0.0,
    "warning": false
  },
  "score": 0.0,
  "tier": "Poor",
  "sub_scores": {
    "blur": 0.0,
    "brightness": 0.0,
    "overexposure": 0.0,
    "contrast": 0.0
  },
  "recommendations": []
}
```

Values above are placeholders to define shape only; they are not expected measurements or proposed thresholds.

### 8.2 API-12 — Classification

**Request**
```json
{}
```

**Response shape (illustrative):**
```json
{
  "label": "General Documents",
  "classification_score": 0.0,
  "confidence_estimate": 0.0,
  "is_uncertain": true,
  "confidence_kind": "heuristic_estimate",
  "top_k": [],
  "feature_version": "classical-layout-v1"
}
```

### 8.3 Errors

Preserve SRS API-11/API-12 error semantics:
- `404`: session or image not found / inaccessible.
- `422`: invalid request, invalid target, unsupported image state, or invalid image input.
- Use existing structured error envelopes; do not invent a parallel error format.
- No `503` OCR error is relevant to these endpoints; Phase 9 quality/classification must not depend on OCR.
- Do not reveal absolute filesystem paths or internal exception details.

---

## 9. Testing and Evaluation Strategy

### 9.1 Unit tests

- Canonical luminance conversion and input normalization.
- Metric edge cases and deterministic outputs.
- Blank/near-blank image behavior.
- Recommendation-to-evidence mapping.
- Score normalization, weight sum, critical caps, monotonicity.
- Feature extraction and each class-specific rule.
- Score ranking, top-K tie-breaking, uncertainty boundaries.
- No source image mutation.
- No OCR imports, OCR subprocess, network, or model-loading side effects.

### 9.2 Integration tests

- API-11 original and warped targets.
- Missing session/image/warped result.
- API-12 classification with OCR unavailable.
- Structured validation and error envelopes.
- Repeated calls deterministic for unchanged image bytes.
- Calls do not alter stored image bytes, scan state, page stack, batch state, or export artifacts.
- Session deletion/expiry behavior remains consistent with existing lifecycle rules.

### 9.3 Frontend tests

- Quality panel rendering, score/tier and calibration badge.
- Each diagnostic warning and recommendation.
- Classification label, top-K ordering, uncertainty display.
- API loading, retry, empty, and error states.
- No stale result displayed after image/session changes.
- Accessibility labels, keyboard navigation, responsive layout.
- Phase 8 organizer/export flows remain unchanged.

### 9.4 Mandatory classification metrics

Publish:
- Per-class Precision
- Per-class Recall
- Macro-F1
- Full 7×7 confusion matrix
- Overall accuracy
- Confidence-estimate distributions
- Uncertain/fallback rate
- Per-class support and dataset split counts

A heuristic confidence estimate is not a calibrated probability. If probability calibration is not separately performed and verified using reliability diagrams/Brier score on held-out data, do not claim calibrated probabilities.

### 9.5 Quality calibration metrics

At minimum publish:
- Rank correlation between computed quality score and human overall ratings.
- Agreement between predicted and human quality tiers.
- Per-dimension agreement for blur, brightness, glare, and contrast.
- Controlled degradation monotonicity.
- Per-condition error analysis and representative false-positive/false-negative cases.
- Rater agreement and annotation limitations.
- Held-out evaluation results separate from calibration results.

### 9.6 Regression suites

Run existing project commands and suites as actually configured at implementation time. The final report must record exact commands, environment, counts, warnings, and exit codes. Do not substitute historical Phase 7/8 test counts for current Phase 9 regression results.

---

## 10. Performance, Reliability, and Security

- Use bounded processing and avoid duplicating full-resolution image buffers unnecessarily.
- No unbounded concurrent per-page quality/classification fan-out from the frontend.
- Do not perform quality/classification work during unrelated health/readiness probes.
- Do not mutate or overwrite source images.
- Keep API calls isolated to the requested session/image.
- Reuse existing path confinement and session ownership controls.
- Reject malformed/unsupported images through existing validation.
- Avoid logging document pixels, extracted image content, or sensitive user document data.
- No network requests, cloud processing, external telemetry, or subprocess execution.
- No OCR invocation or OCR-derived features.
- Preserve existing CPU-first behavior and dependency constraints.
- Measure performance on representative image dimensions and record p50/p95 latency and peak memory where the harness supports reliable measurement.
- Performance targets must be based on the existing SRS/project budgets or an explicitly approved Phase 9 decision; do not invent a passing threshold after seeing results.

---

## 11. Risks and Mitigations

| Risk ID | Risk | Severity | Mitigation |
|---|---|---:|---|
| P9-R01 | Human-rated quality reference set is missing or insufficient | High | Stage 0 data gate; keep score uncalibrated and acceptance open if evidence is unavailable |
| P9-R02 | Seven-class lawful labeled data is insufficient | High | Inventory sources and licenses; exclude MIDV-500 while M2 is unverified; report per-class support |
| P9-R03 | Proposed SRS thresholds overfit calibration data | High | Freeze held-out split before tuning; report held-out metrics and limitations |
| P9-R04 | Blank white margins trigger false glare | High | Text-bearing-region overlap and blank/clean-page negative fixtures |
| P9-R05 | Resolution/resampling changes blur score | Medium | Standardized working resolution and scale-sensitivity tests |
| P9-R06 | Similar layouts confuse invoices/forms/certificates | Medium | Explicit hard-negative fixtures, per-class metrics, uncertainty fallback |
| P9-R07 | Heuristic score is misrepresented as probability | High | Separate field names and API semantics; prohibit probability terminology absent calibration |
| P9-R08 | OCR scope leaks into classification | High | No OCR dependency/import; reject unsupported OCR-cue activation |
| P9-R09 | Assessment mutates stored image or Phase 8 page state | High | Pure service contract, immutable input tests, integration snapshot checks |
| P9-R10 | New dependency or version change destabilizes environment | Medium | Existing-dependency-only default; separate approval for any addition |
| P9-R11 | Provisional detection is presented as production-approved | High | Preserve `is_provisional=True` and `BLK-P6-01=OPEN` in relevant UI/report context |
| P9-R12 | Dataset licensing is unclear | High | Provenance/license gate; no use or redistribution until resolved |

---

## 12. Definition of Done

Phase 9 may enter formal closure review only when all applicable conditions are evidenced:

1. F111–F114 metrics and edge-case behavior meet SRS v1.3 acceptance criteria.
2. F115 score, tiers, calibration status, monotonicity, and deterministic reproducibility are verified.
3. F116 every flagged deficiency has at least one specific, evidence-linked recommendation.
4. F117 seven-class CPU-only training-free classification is implemented and evaluated.
5. F118–F121 class-specific evidence is tested with positive and hard-negative examples.
6. F122 top-K, heuristic confidence, margin, uncertainty, and terminology are verified.
7. API-11/API-12 contracts, error handling, session ownership, and non-mutation guarantees pass.
8. Frontend integration is accessible, responsive, and regression-safe.
9. Quality calibration report includes human-rated reference evidence and held-out results, or the feature remains explicitly uncalibrated with the corresponding acceptance criterion open.
10. Classification evaluation includes all mandatory metrics and a documented dataset/provenance audit.
11. Full backend/frontend regression and Phase 7/8 regression suites pass, with exact outputs archived.
12. No Critical/High/Medium Phase 9 defect is hidden or silently waived.
13. Mandatory project invariants and protected boundaries remain unchanged.
14. `Documentation/Phase9/PHASE9_CLOSURE_REPORT.md` records verdict, residuals, provenance, test evidence, dataset limits, calibration status, and explicit scope exclusions.
15. Formal Phase 9 closure is separately authorized by the user.

---

## 13. Authorization Gates

### 13.1 Plan review gate

- [ ] User has independently reviewed this Phase 9 plan.
- [ ] User has approved the Phase 9 scope and stage sequence.
- [ ] Stage 0 read-only readiness audit is explicitly authorized.

### 13.2 Stage authorization gates

- [x] Stage 0 closed with a documented data-readiness verdict (`READY WITH LIMITATIONS`; `Documentation/Phase9/STAGE0_READINESS_REPORT.md`).
- [x] Stage 1 implementation explicitly authorized and formally closed (`PASS — FORMALLY CLOSED`, independent verification of P9-S1-R01–P9-S1-R06, user approval dated `2026-12-28`, archive SHA-256 `6F220741979AA60FB9E8F0A2F8DBB1A266738319ACEA29B6CFC5BC6061EBF0C9`).
- [x] Stage 2 implementation explicitly authorized and formally closed (`PASS WITH MINOR FINDINGS — P9-S2-R01 RESOLVED`; `P9-S2-R01` Low `RESOLVED — INDEPENDENTLY CONFIRMED`; formal closure authorized `2026-12-28`; SRS human-rated calibration acceptance remains OPEN; API-11/frontend remain deferred to Stage 4).
- [x] Stage 3 implementation explicitly authorized and formally closed (`F117–F121`; `PASS — APPROVED FOR FORMAL PHASE 9 STAGE 3 CLOSURE`; `P9-S3-R01` Low `RESOLVED`; user approval dated `2026-12-28`; archive `Phase9_Stage3_Final_Independent_Review.zip`, SHA-256 `AF25AB8379481DB4FAE1ACBC05F3EC4DFF40EA2E830AF758119938C9AD719401`).
- [x] Stage 4 implementation explicitly authorized and formally closed (`F122`, `API-11`, `API-12`, frontend integration; `PASS WITH ONE LOW-SEVERITY FINDING — APPROVED FOR FORMAL PHASE 9 STAGE 4 CLOSURE`; user approval dated `2026-12-28`; `P9-S4-R01` Low retained as `OPEN — ACCEPTED RESIDUAL`; archive `Phase9_Stage4_Independent_Review.zip`, SHA-256 `FA7EC955E321721537858E98177D7C19AFC65DF33E3E84188981673F9C7650FD`).
- [x] Stage 5 verification explicitly authorized and formally closed (`2026-12-28`; `P9-S5-R01`: `INDEPENDENTLY VERIFIED — CORRECTION COMPLETE`; accepted residuals & deferred `P9-S5-R03` data/calibration gate preserved as `OPEN`).
- [x] Phase 9 formal closure explicitly authorized (`2026-12-28`; **`CLOSED — APPROVED WITH DOCUMENTED RESIDUAL FINDINGS AND DEFERRED DATA/CALIBRATION GATE`**).

**Plan approval does not authorize all stages automatically.** No implementation, tests, benchmarks, dependency changes, or dataset modifications may begin without the corresponding explicit authorization.

---

## 14. Current Status and Next Action

**Current status:** `PHASE 9 (STAGES 0–5): CLOSED (2026-12-28) — CLOSED — APPROVED WITH DOCUMENTED RESIDUAL FINDINGS AND DEFERRED DATA/CALIBRATION GATE; PHASE 10 OCR NOT AUTHORIZED`

### Stage Progress Log

| Stage | Status | Deliverable | Notes |
|---|---|---|---|
| Stage 0 | Approved for closure (`READY WITH LIMITATIONS`) | `Documentation/Phase9/STAGE0_READINESS_REPORT.md` | Data-readiness gap remains open; `M2 = UNVERIFIED` |
| Stage 1 | **`PASS — FORMALLY CLOSED`** (user approval `2026-12-28`) | `backend/app/quality/*`, `backend/tests/test_quality_primitives.py`, `backend/pytest.ini`, `backend/requirements.txt`, `Documentation/Phase9/STAGE1_IMPLEMENTATION_REPORT.md`, `Documentation/Phase9/STAGE1_CORRECTION_VERIFICATION_REPORT.md`, `D:\MCA\3rd\Projects\Project1_CV\Phase9_Stage1_Final_Review.zip` | Independent verification passed for `P9-S1-R01`–`P9-S1-R06`; final focused tests `68 passed` (`17.41s`); final archive `100,282` bytes / `27` entries / SHA-256 `6F220741979AA60FB9E8F0A2F8DBB1A266738319ACEA29B6CFC5BC6061EBF0C9`. Residual limitations preserved (see `STAGE1_IMPLEMENTATION_REPORT.md` §10). |
| Stage 2 | **`CLOSED — PASS WITH MINOR FINDINGS — P9-S2-R01 RESOLVED`** (user approval `2026-12-28`) | `backend/app/quality/{thresholds,schemas,__init__,scoring,recommendations,service}.py`, `backend/tests/test_quality_scoring.py`, `Documentation/Phase9/STAGE2_IMPLEMENTATION_REPORT.md`, `D:\MCA\3rd\Projects\Project1_CV\Phase9_Stage2_Implementation_Review_Corrected.zip` | Focused Stage 1 + Stage 2 tests `78 passed` (`3.65s`); full backend regression `313 passed, 1 warning` (`72.26s`, exit `0`); Ruff lint/format clean (`13 files already formatted`); `py_compile` clean; protected-file SHA-256 verified unchanged; tests not rerun during doc-only resolution/closure. Review archive `132,577` bytes / `33` entries / SHA-256 `E08D81993AD7B5317B77D9E9F55CDFAE8DF2908AEEBAE641707AAD2EDF201CD0` (pre-`P9-S2-R01` doc snapshot; not rebuilt during doc-only closure). Prior external Stage 2 artifacts (`77`/`312`, prior Ruff findings) were unavailable locally and in `Phase9_Stage2_Implementation_Source.zip`, so Stage 2 was implemented cleanly from SRS v1.3 and Stage 1 contracts. **`P9-S2-R01` (Low): `RESOLVED — INDEPENDENTLY CONFIRMED`** (2026-12-28): §6 Stage 2 exit criterion clarified to domain-level unit/integration tests only, with API-11 contract and frontend integration tests confirmed as Stage 4 scope (no code/test/scope change; Stage 4 not authorized). Human-rated calibration acceptance remains **OPEN**; API-11/frontend deferred to Stage 4. No additional Stage 2 work is authorized. |
| Stage 3 | **`CLOSED — PASS — APPROVED FOR FORMAL PHASE 9 STAGE 3 CLOSURE`** (user approval `2026-12-28`) | `backend/app/classification/{__init__,schemas,geometry,layout,features,rules,service}.py`, `backend/tests/test_classification.py`, `Documentation/Phase9/STAGE3_IMPLEMENTATION_REPORT.md`, `C:\Users\kunal\OneDrive\Desktop\Phase9_Stage3_Final_Independent_Review.zip` | Focused Stage 3 tests `26 passed` (`0.98s`); relevant regression `171 passed` (`5.79s`, exit `0`); Ruff lint/format clean (`8 files already formatted`); `py_compile` clean; zero OCR/ML/DL/GPU/FastAPI/Pydantic imports; `F122` excluded; archive `54,733` bytes / `10` entries / SHA-256 `AF25AB8379481DB4FAE1ACBC05F3EC4DFF40EA2E830AF758119938C9AD719401`. **`P9-S3-R01` (Low): `RESOLVED`**. Residual synthetic heuristic limitations recorded in `STAGE3_IMPLEMENTATION_REPORT.md` §5. |
| Stage 4 | **`CLOSED — PASS WITH ONE LOW-SEVERITY FINDING`** (user approval `2026-12-28`) | `backend/app/services/classification_confidence.py`, `backend/app/api/{quality,classification,router}.py`, `backend/tests/{test_confidence,test_quality_api,test_classification_api}.py`, `frontend/src/{types/api.ts,services/api.ts,utils/errorMessages.ts}`, `frontend/src/components/{quality,classification}/*`, `frontend/src/components/workspace/ScannerWorkspace.tsx`, `Documentation/Phase9/STAGE4_IMPLEMENTATION_REPORT.md`, `C:\Users\kunal\Desktop\Phase9_Stage4_Independent_Review.zip` | Independent review verdict: `PASS WITH ONE LOW-SEVERITY FINDING — APPROVED FOR FORMAL PHASE 9 STAGE 4 CLOSURE`; user approved formal closure on `2026-12-28` (doc-only closure; no tests, builds, or QA rerun). Previously documented verification preserved: Backend `234 passed, 1 warning` (`19.01s`), `ruff check`/`format --check app tests` clean (`81` files), `py_compile` clean; Frontend ESLint clean, `29/29` Vitest files / `164 passed` (`5.91s`), `npx vite build` `251ms`, `0` TS errors in Stage 4 files (`12` pre-existing errors in untouched Phase 8 tests); live Browser QA `PASS` (upload, API-11 original + 422 warped-missing, API-12 + rule contributions, mobile `390×844`, `/batch` preserved). `F122` placed in `app/services/` to preserve frozen Stage 3 `app/classification/` (`7` files) and `test_classification.py`. Archive `89,603` bytes / `21` entries / SHA-256 `FA7EC955E321721537858E98177D7C19AFC65DF33E3E84188981673F9C7650FD`. **`P9-S4-R01` (Low — frontend runtime API validation): `OPEN — ACCEPTED RESIDUAL`** (no correction authorized; does not prevent formal closure). |
| Stage 5 | **`CLOSED`** (user approval `2026-12-28`; **`CLOSED — APPROVED WITH DOCUMENTED RESIDUAL FINDINGS AND DEFERRED DATA/CALIBRATION GATE`**) | Corrected working files: `Documentation/Phase9/{QUALITY_EVALUATION_REPORT,CLASSIFICATION_EVALUATION_REPORT,STAGE5_IMPLEMENTATION_REPORT,PHASE9_CLOSURE_REPORT}.md`, `backend/tests/integration/test_phase8_batch_multipage.py` (single separately authorized `P9-S5-R01` test-only exception). Original pre-correction archive (historical initial Stage 5 snapshot; untouched; does NOT contain the `P9-S5-R01` correction or updated docs): `C:\Users\kunal\Desktop\Phase9_Stage5_Independent_Review.zip` | Initial Stage 5 run: `347 passed, 1 failed, 1 warning` (`74.02s`). Post-`P9-S5-R01` independent re-verification (`PASS WITH MINOR FINDINGS`, source SHA-256 `9721A2D1337B46A083833D1CE8AA7FDF355D3EF43EE98714BD1B594008FB5C16` matched): F04 `1/1` (`0.78s`), module `13/13` (`5.13s`), stress `3/3` (`36.51s`), Phase 9 APIs `4/4` (`1.17s`), full backend **`348 passed, 1 warning`** (`73.80s`, exit `0`), Ruff lint/format clean (`81` files), `176/176` protected files unchanged. Frontend (from initial Stage 5 run): ESLint clean, Vitest `29/29` / `164 passed`, `tsc -p tsconfig.app.json` & `npm run build` exit `2` (`12` pre-existing Phase 8 test errors, `P9-S5-R05`), `npx vite build` `212ms`. Security AST `21` files / `0` violations; snapshot non-mutation & 6-worker concurrency clean; live Browser QA `PASS` (`024ec917-4dc2-42d1-a345-bfa9d132a356`, `final_step_24.png`). Final dispositions: `P9-S5-R01` **`INDEPENDENTLY VERIFIED — CORRECTION COMPLETE`**; `P9-S5-R03` **`OPEN — ACCEPTED DEFERRED DATA/CALIBRATION GATE`** (High); `P9-S5-R02` **`OPEN — ACCEPTED PROVISIONAL CLASSIFICATION LIMITATION`**; `P9-S5-R04` **`OPEN — ACCEPTED CALIBRATION NOTE`**; `P9-S5-R05` **`OPEN — ACCEPTED PRE-EXISTING FRONTEND TYPE-CHECK FINDING`**; `P9-S5-R06` **`OPEN — ACCEPTED ACCESSIBILITY FINDING`**; `P9-S5-R07` **`INFORMATIONAL — DOCUMENTED`**; `P9-S4-R01` **`OPEN — ACCEPTED RESIDUAL`**. |

**Remaining Stage 1–5 limitations & preserved invariants:** All quality thresholds/weights/caps and classification heuristic weights/thresholds/`F122` gates remain provisional and uncalibrated (`is_provisional=True`, `is_calibrated=False`, `calibration_status="provisional_uncalibrated"`); human-rated quality calibration acceptance remains **OPEN**; real-world seven-class benchmark remains **`UNAVAILABLE`** (`P9-S5-R03` High explicitly accepted as a deferred data/calibration gate on `2026-12-28`, not technically resolved); `P9-S5-R01` (Medium) is **`INDEPENDENTLY VERIFIED — CORRECTION COMPLETE`** (independently reproduced backend result: `348 passed, 1 warning`, `73.80s`, exit `0`); `P9-S5-R02` (`OPEN — ACCEPTED PROVISIONAL CLASSIFICATION LIMITATION`, mild-skew sensitivity), `P9-S5-R04`–`R06` (accepted `OPEN` residuals), `P9-S5-R07` (`INFORMATIONAL — DOCUMENTED`), and `P9-S4-R01` (`OPEN — ACCEPTED RESIDUAL`) are preserved without claiming resolution. Live Linux runtime execution unavailable on this Windows host (WSL has no installed distributions); pre-existing `StarletteDeprecationWarning` (`httpx`), `backend/requirements-dev.txt` UTF-8 BOM, and `12` pre-existing TS errors in untouched Phase 8 tests remain untouched. Phase 7 implementation and tests remain untouched; Phase 8 production implementation remains closed and untouched, with the single separately authorized test-only exception `backend/tests/integration/test_phase8_batch_multipage.py` specifically for `P9-S5-R01` (no other Phase 8 files were modified). SRS v1.3 remains sole governing baseline (`SRS v1.4` non-authoritative), `BLK-P6-01 = OPEN`, `M2 = UNVERIFIED` (MIDV-500 excluded), `F130–F132` excluded.

**Closure disposition:** Phase 9 is formally **`CLOSED`** (`2026-12-28`). No additional Phase 9 tasks are authorized; future calibration work and Phase 10 planning/implementation require separate future authorization.

**Phase 9 Stage 5:** `CLOSED` (`2026-12-28`)  
**Phase 9 Formal Closure:** `CLOSED` (`2026-12-28` — `CLOSED — APPROVED WITH DOCUMENTED RESIDUAL FINDINGS AND DEFERRED DATA/CALIBRATION GATE`)  
**Phase 10 OCR:** `NOT AUTHORIZED`  
**Git operations:** None performed during Stage 1–5 work or Phase 9 closure.
