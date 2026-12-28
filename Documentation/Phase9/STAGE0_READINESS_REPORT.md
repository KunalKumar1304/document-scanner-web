# Phase 9 — Stage 0 Readiness Report

**Project:** Document Scanner App V2  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Stage:** 0 — Baseline, Source-Tree & Dataset Readiness Audit  
**Audit basis:** `Phase9_Stage0_Audit_Input_v2.zip` supplied by the project owner  
**Audit date:** 2026-12-28  
**Governing requirements:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx`  
**Verdict:** **READY WITH LIMITATIONS**  
**Implementation authorization:** **NOT GRANTED by this report**

---

## 1. Executive Summary

The supplied archive contains a coherent backend, frontend, tests, evaluation package, Phase 3–8 documentation, the Phase 9 plan, and the approved SRS v1.3. The inspected architecture provides suitable integration points for Phase 9 without requiring changes to the frozen Phase 7 detector or enhancement pipeline.

No existing implementation of document-quality assessment (F111–F116), seven-class document classification (F117–F122), API-11, or API-12 was found in the supplied backend/frontend source tree. Existing uses of the word `quality` relate to JPEG/PDF export quality settings and are not F111–F116.

The principal limitation is data readiness. The archive does not contain a human-rated quality reference set or a labeled seven-class document-classification evaluation set, nor does it contain a Phase 9-specific annotation protocol/manifest for such sets. The Phase 3 evaluation infrastructure is substantial but is designed primarily for document-boundary geometry and detection evaluation; it does not, by itself, establish Phase 9 quality calibration or classification performance.

Accordingly, the project appears technically ready to proceed to a carefully bounded provisional implementation, but **calibrated quality claims and validated classification-performance claims are not currently supported by the evidence supplied**. Any Stage 1–4 implementation authorization should explicitly preserve that distinction. Stage 5 acceptance evidence must not claim calibrated quality or benchmark-compliant classification without suitable lawful reference data.

## 2. Archive and Audit Scope

### 2.1 Archive contents observed

The archive contains 303 entries and preserves the project-relative directory structure. It includes:

- `backend/` FastAPI application and backend tests;
- `frontend/` React/TypeScript application and Vitest tests;
- `evaluation/` adapters, contracts, geometry, metrics, pipelines, reporting, taxonomy, and tests;
- `Documentation/` including the SRS v1.3, Phase 3–8 reports, and Phase 9 plan;
- `results/` existing evaluation and benchmark summaries;
- `scripts/` benchmark utilities and root regression tests.

The archive excludes the full `datasets/` tree, `.git`, virtual environments, `node_modules`, and `archives/`. Therefore, this report does not claim direct inspection of those omitted locations or the full underlying datasets.

### 2.2 Evidence limitations

This is a static, read-only review of the supplied snapshot. No commands were run against the user's live Windows project, and no test suite, benchmark, application server, or package installation was executed. Runtime environment versions, actual dataset contents, licensing documents not included in the archive, and current working-tree state cannot be independently confirmed from this ZIP.

## 3. Requirements and Invariant Reconciliation

### 3.1 Governing baseline and Phase 9 scope

The supplied plan identifies SRS v1.3 as the sole governing baseline. Its Phase 9 scope maps to:

- F111–F116: blur, brightness, overexposure/glare, contrast, composite quality score, and recommendations;
- F117–F122: seven-class document type classification, class-specific structural/layout cues, heuristic confidence, and uncertainty handling;
- API-11: `POST /api/v1/sessions/{session_id}/images/{image_id}/quality`;
- API-12: `POST /api/v1/sessions/{session_id}/images/{image_id}/classify`.

The SRS defines the seven labels as `Identity Cards`, `Receipts`, `Invoices`, `Forms`, `Certificates`, `Letters`, and `General Documents`. The quality metrics use canonical 8-bit perceptual luminance Y on `[0,255]`. Proposed numeric thresholds and weights remain provisional until calibrated using human-rated reference evidence.

The SRS API summary specifies API-11 request `{target?: 'warped'|'original'}` and response fields `{blur, brightness, overexposure, contrast, score, tier, recommendations}`. API-12 request `{use_ocr_cues?: bool}` and response fields `{label, classification_score, confidence_estimate, is_uncertain, top_k}`. Phase 9 must keep OCR cues disabled/not used under the current scope; OCR is Phase 10 and not authorized.

### 3.2 Mandatory invariants

The Phase 8 closure report and Phase 9 plan consistently record these required boundaries:

| Invariant | Required handling |
|---|---|
| SRS baseline | SRS v1.3 only; v1.4 material in the archive is non-authoritative |
| `BLK-P6-01` | Remains `OPEN` |
| `M2` | Remains `UNVERIFIED`; MIDV-500 is not cleared for Phase 9 evaluation |
| `is_provisional` | Preserve `True`; quality/classification must not imply detector approval |
| Phase 7 detector | `backend/app/detection/*` frozen |
| Phase 7 enhancement | `backend/app/enhancement/pipeline.py` frozen |
| Phase 8 | Closed; do not reopen or edit its closure documentation |
| F130–F132 | Excluded |
| Phase 10 OCR | Excluded and not authorized |
| Archives / datasets / dependencies | No modification or installation without separate authorization |
| Git | Project owner performs all Git operations |

The archive contains multiple SRS v1.4 working artifacts. They are noted as non-authoritative and were not used to replace or amend SRS v1.3.

## 4. Backend Source-Tree Findings

### 4.1 Existing architecture

The backend is a modular FastAPI application. The observed structure includes:

- `backend/app/api/`: health, sessions, pages, batches, scanning, jobs, and central router;
- `backend/app/core/`: configuration, errors, logging, security, storage, and subprocess handling;
- `backend/app/models/schemas.py`: shared Pydantic schemas;
- `backend/app/services/`: batch, job, readiness, session, and upload-validation services;
- `backend/app/scanner/`: homography and scanning service;
- `backend/app/detection/` and `backend/app/enhancement/`: existing Phase 7 implementation boundaries;
- `backend/app/export/`: encoding and PDF/ZIP writers.

The central API router currently includes health, sessions, pages, batches, scanning, and jobs routers. No quality or classification router is registered in the supplied snapshot.

### 4.2 Existing image/session integration opportunities

The session manager owns session/page/image lifecycle and the backend already has secure storage/path-confinement utilities. Scanning and session routes contain the existing image access and ownership patterns that a future API implementation should follow. The Phase 9 services should remain stateless with respect to session lifecycle, should not mutate source/warped images, and should not trigger detection or scanning as a side effect.

The supplied snapshot does not establish the exact final image-loading helper to reuse for both original and warped targets. This must be confirmed during the authorized implementation design before writing code; do not duplicate storage resolution logic or bypass session ownership/operation-lease controls.

### 4.3 Existing Phase 9 functionality

A source search found no Phase 9 quality-assessment or document-classification modules, schemas, endpoints, frontend panels, or corresponding tests. Existing export `quality` settings (JPEG/PDF compression) are unrelated to image-quality assessment and must not be mistaken for F111–F116.

## 5. Frontend Findings

The frontend uses React, TypeScript, Vite, React Router, and Vitest. Existing organization includes:

- `src/services/api.ts` and `src/types/api.ts` for API transport and shared types;
- `src/contexts/` for session and multi-page state;
- `src/hooks/` for upload, scan, camera, and health workflows;
- `src/components/workspace/` for single-image scanner workspace;
- `src/components/batch/` for batch queue, page organizer, dashboard, and export workflows;
- `src/pages/` for application pages.

No quality-assessment or classification UI component, result type, API method, or dedicated test was found in the supplied snapshot. The Phase 9 plan's proposed panels and page-level integration are plausible, but the exact placement should be selected after confirming how existing page/image state is represented. Avoid introducing a new state owner or modifying unrelated Phase 8 batch behavior.

## 6. Dependency and Environment Readiness

### 6.1 Declared backend dependencies

`backend/requirements.txt` declares pinned versions of FastAPI, Uvicorn, Pydantic, pydantic-settings, python-multipart, Pillow, NumPy, and `opencv-python-headless`. `backend/pyproject.toml` configures Ruff for Python 3.13. The supplied frontend package manifest declares React/React DOM, React Router, TypeScript, Vite, Vitest, ESLint, and related test/build tooling.

### 6.2 Phase 9 implications

The declared backend stack includes the core primitives needed for a classical-CV implementation: OpenCV, NumPy, and Pillow. No new dependency is obviously required for the proposed blur, luminance, histogram, connected-component, geometry, and layout-rule features. This is a source-manifest assessment only; installed package availability and runtime compatibility were not executed or verified in this audit.

No dependency change is recommended at Stage 0. Any later proposal to add a dependency requires separate justification and approval under the project boundary.

## 7. Evaluation Infrastructure Findings

The `evaluation/` package includes reusable contracts, manifest/annotation adapters, geometry validation, IoU/corner metrics, aggregation, benchmark samplers, worker isolation, reporting, and a broad test suite. Existing `results/evaluation/` and `results/benchmarks/` provide historical detection/evaluation and performance artifacts.

The Phase 3 Step 3 documentation describes a detection-focused protocol, including geometry, annotation integrity, dataset adapters, and detection metrics. This is useful precedent for reproducibility and reporting, but it does not establish:

- human quality labels for blur, brightness, glare, contrast, or overall scan quality;
- a Phase 9 quality rubric, rater agreement/adjudication, or calibration/held-out split;
- a seven-class document-type labeled dataset;
- per-class precision/recall, Macro-F1, 7×7 confusion matrix, or classification uncertainty/fallback evaluation.

The existing evaluation framework may be extended or reused through separate Phase 9 adapters and metrics. Do not reinterpret existing geometry benchmark results as quality or classification evidence.

## 8. Dataset and Licensing Readiness

| Dataset/evidence | What the supplied snapshot supports | Phase 9 disposition |
|---|---|---|
| Human-rated quality reference dataset | No quality-labeled reference dataset, annotation rubric, rater protocol, or calibration manifest found in the supplied archive | **Not evidenced / unavailable in snapshot**; calibrated quality scoring cannot currently be claimed |
| Seven-class classification dataset | No labeled seven-class document dataset or class-balanced evaluation manifest found in the supplied archive | **Not evidenced / unavailable in snapshot**; classification benchmark claims cannot currently be made |
| MIDV-500 | Existing Phase 3 documentation records `M2 = UNVERIFIED`, with unresolved dataset/template licensing terms | **Blocked for Phase 9 evaluation** until independently resolved and explicitly cleared; do not use the small included fixtures as permission to use the full dataset |
| Mendeley document-corner dataset | Phase 3 licensing register records CC BY 4.0 evidence for the cited release, but its annotations/task are document-corner localization, not seven-class document-type labels | Not an established Phase 9 classification dataset; may be considered only after separate suitability, provenance, and rights review |
| Synthetic fixtures | Small geometry/detection fixtures are present | Useful for deterministic unit tests and edge cases, but not substitutes for representative human-rated quality or seven-class benchmark data |

The full `datasets/` directory was intentionally excluded from the upload. No dataset file, manifest under that omitted directory, checksum, or license file was inspected directly. The table therefore reports evidence available in the archive, not a definitive inventory of every file on the user's machine.

### 8.1 Required data gate before calibrated claims

Before claiming calibrated quality scores, obtain a lawful human-rated quality set with stable IDs/checksums, a documented rubric, rater instructions, adjudication/disagreement records, and grouped calibration/held-out splits that prevent source-document leakage.

Before claiming classification benchmark performance, obtain a lawful, independently labeled seven-class dataset with documented class definitions, provenance, checksums, representative variation, and grouped train/calibration/held-out or evaluation splits. Report per-class precision/recall, Macro-F1, accuracy, the full 7×7 confusion matrix, confidence-estimate distributions, and uncertain-fallback rate as required by the SRS.

A provisional implementation may be considered separately if the project owner explicitly authorizes it, but its outputs and reports must clearly state that thresholds/weights and confidence behavior are uncalibrated and that benchmark performance is not established.

## 9. Proposed File-Change Matrix for Later Stages

This is a planning recommendation only. It is not implementation permission.

| Area | Likely future files | Stage / constraint |
|---|---|---|
| Quality backend | New `backend/app/quality/` package (schemas, luminance, blur, brightness, overexposure, contrast, scoring, recommendations, service) | Stages 1–2; new files only unless approved plan identifies necessary integration |
| Classification backend | New `backend/app/classification/` package (schemas, features, geometry/layout rules, confidence, service) | Stages 3–4; training-free classical CV only |
| API integration | New quality/classification routers and minimal edits to `backend/app/api/router.py`; reuse existing session/image access patterns | Stage 4; no hidden scan/detection side effects |
| Backend schemas/tests | Add domain schemas and focused unit/API tests in `backend/tests/` | Relevant stages; do not alter frozen Phase 7 files |
| Frontend API/types | Minimal additions to `frontend/src/services/api.ts` and `frontend/src/types/api.ts` | Stage 4; preserve existing API conventions |
| Frontend UI/tests | New quality/classification components and targeted workspace/page integration | Stage 4; preserve Phase 8 batch/page behavior |
| Evaluation | Phase 9-specific adapters, fixtures, protocols, metrics, and reports under a separately approved location | Stage 5; lawful data gate required for external performance claims |
| Documentation | Phase 9 stage reports, evaluation protocol, data provenance/licensing register, and closure report | Each authorized stage; Phase 8 docs remain untouched |

**Frozen / excluded from the matrix:** `backend/app/detection/*`, `backend/app/enhancement/pipeline.py`, Phase 8 closure records, SRS v1.3, archives, datasets, and dependency manifests unless a separate change is approved.

## 10. Risks and Open Questions

1. **Reference-data gap — High:** no human-rated quality calibration set evidenced.
2. **Classification-data gap — High:** no labeled seven-class dataset evidenced.
3. **MIDV-500 licensing — Gate:** M2 remains UNVERIFIED; no Phase 9 evaluation use.
4. **Heuristic ambiguity — Medium:** invoices, forms, certificates, letters, and general documents can share layout features; uncertainty/fallback behavior must be evaluated rather than inferred from unit tests.
5. **Text-region evidence without OCR — Medium:** Phase 9 excludes OCR. Any text-like region/line cues must be classical CV only and must not extract or expose OCR text.
6. **Image target lifecycle — Medium:** original/warped target selection must respect current session ownership and image lifecycle, including missing-warp behavior.
7. **Provisional detector dependency — Medium:** warped-image assessment must preserve target provenance and `is_provisional = True` semantics.
8. **Archive snapshot limitation — Medium:** the uploaded ZIP omits full datasets and runtime environment; findings may need metadata-only confirmation from the user's local project before any evaluation plan is finalized.

## 11. Stage 0 Readiness Verdict

### Verdict: **READY WITH LIMITATIONS**

**Ready:** The supplied source snapshot has a suitable modular backend/frontend architecture, existing secure session/storage infrastructure, established API conventions, core classical-CV dependencies declared, and reusable evaluation/reporting foundations.

**Limitations:** Phase 9 modules and APIs do not yet exist; no human-rated quality calibration dataset or labeled seven-class classification benchmark dataset is evidenced; MIDV-500 remains licensing-gated; installed runtime dependencies and full local dataset metadata were not independently inspected.

**Permitted conclusion:** The project can be considered for a separately authorized provisional implementation that explicitly labels metrics/thresholds as uncalibrated and does not make unsupported benchmark claims.

**Not supported:** A claim that calibrated quality scoring is ready, that seven-class classification performance has been demonstrated, that MIDV-500 is cleared, or that the Phase 9 implementation is complete.

## 12. Recommendations Before Stage 1 Authorization

1. Preserve the readiness verdict and all mandatory invariants.
2. Decide whether to pursue reference-data acquisition/annotation before implementation or authorize a provisional implementation with explicit uncalibrated status.
3. Keep MIDV-500 excluded from Phase 9 evaluation unless M2 is separately resolved and explicitly cleared.
4. Confirm local dataset metadata through a read-only inventory/manifests-only review if a complete dataset inventory is required; do not upload the large image/video collections.
5. If Stage 1 is authorized, limit it to F111–F114 quality primitives and their deterministic unit tests, with no scoring calibration claim and no changes to frozen Phase 7/8 artifacts.

## 13. Audit Activity and Non-Activity Record

- Read-only archive listing and extraction into the audit working area: performed.
- Static review of supplied SRS v1.3, Phase 9 plan, Phase 8 closure report, backend/frontend source, dependency manifests, Phase 3 evaluation documentation, and licensing evidence register: performed.
- Source-code modifications in the project archive: none.
- Dataset modifications: none.
- Dependency installation/upgrades: none.
- Project tests/benchmarks: not run.
- Git operations: none.
- Phase 7/8 reopening or closure-document changes: none.
- Phase 9 implementation: not performed.

---

**Stage 0 disposition:** Readiness report prepared. The project owner must review this report and separately authorize the next stage. This report does not authorize Stage 1 or any implementation work.
