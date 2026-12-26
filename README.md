# Document Scanner App V2

A web-based document scanner project built with **React, TypeScript, FastAPI, and Python**, with a focus on secure document handling, modular architecture, classical computer vision, and a structured AI/ML evaluation workflow.

> **Project status:** Active development  
> **Current milestone:** **Phase 6 â€” Software Integration: COMPLETED** (`26 December 2026`, verdict: `PASS WITH MINOR FINDINGS`)
> **Requirements baseline:** Approved SRS v1.3 (`BLK-P6-01` production detector gate remains open; see [Detector Governance](#detector-governance-blk-p6-01)).

---

## Overview

Document Scanner App V2 is a ground-up development of a modern document-scanning application.

The project is designed around a modular frontend/backend architecture, with separate responsibilities for document upload, session management, image handling, processing, evaluation, and future AI/ML capabilities.

The current implementation completes the **Phase 6 V1 core document-scanning workflow** across the React frontend, FastAPI backend, classical computer-vision pipeline, and evaluation adapter. The production detector remains provisional and unlocked pending cleared real-dataset evaluation evidence (`BLK-P6-01`).

## Technology Stack

### Frontend
- React
- TypeScript
- Vite
- React Router
- Tailwind CSS
- Vitest
- ESLint

### Backend
- Python
- FastAPI
- Pydantic
- Uvicorn
- Pytest
- Ruff

### Computer Vision and Evaluation
- OpenCV
- NumPy
- Pillow
- Custom evaluation and benchmarking infrastructure

---

## Implemented Functionality

### Frontend

The completed frontend (Phases 5 and 6) includes:

- Responsive application shell and navigation.
- Document image upload interface with drag-and-drop interaction.
- Image preview and metadata display with accurate variant alternative text.
- Automatic document boundary detection trigger and responsive SVG quadrilateral overlay (solid vs. fallback styling, numbered corner markers).
- Full-resolution scan and non-destructive rescan controls.
- Basic V1 enhancement mode controls (`Original`, `Colour`, `Grayscale`, `Otsu`) with bounded `Brightness`, `Contrast`, and `Sharpening` sliders and local `Reset`.
- Preview variant switcher (`Original`, `Warped`, `Enhanced`).
- Single-page `JPEG`, `PNG`, and `PDF` export and download controls.
- Session lifecycle management and image removal.
- Upload validation, duplicate-request guards, stale-result prevention, and error handling.
- Backend health-status integration and system diagnostics interface.
- Light and dark themes.
- Accessible interaction patterns and keyboard navigation.

### Backend

The FastAPI backend uses a modular-monolith architecture.

Implemented infrastructure and V1 scanning capabilities include:

- Application factory and lifecycle management.
- Centralized API routing.
- Health and readiness endpoints (`GET /api/v1/ready` returns `200 ready` with `opencv-python-headless` and `numpy` installed in `backend/.venv`).
- Session creation and deletion with isolated temporary storage, ownership controls, and cleanup.
- Image upload, variant retrieval, and deletion with validation and file-size restrictions.
- Pluggable classical CV detection architecture (`BaseDocumentDetector`) with a **provisional** V1 baseline (`provisional_classical_seg_contour_v1`, `0.1.0-provisional`, `is_provisional=True`).
- Full-resolution `float64` four-point homography perspective correction (Hartley-normalized stability check) and non-destructive rescanning.
- Basic V1 image enhancement (`Original`, `Colour`, `Grayscale`, `Otsu`, `Brightness`, `Contrast`, `Sharpening`).
- Single-page `JPEG`, `PNG`, and `PDF` export with EXIF/metadata stripping and filename sanitization.
- Background job management, status, and cancellation endpoints.
- Structured error handling, logging, security middleware, CORS configuration, and subprocess execution safeguards.

### Evaluation Infrastructure

A dedicated evaluation framework has been established, including:

- Evaluation contracts and metadata schemas.
- Dataset adapters.
- Geometry validation utilities.
- Intersection-over-Union and corner-error metrics.
- Evaluation pipelines and `BackendDetectorProvider` adapter (`evaluation/pipelines/backend_adapter.py`) with EXIF transpose and D4 RGBA handling.
- Benchmark sampling utilities.
- Reporting infrastructure.
- Dataset inventory and licensing evidence.

The framework provides a foundation for systematic evaluation of future document-detection and image-processing implementations.

---

## Architecture

The project follows a modular architecture:

```text
Document Scanner App V2/
â”‚
â”œâ”€â”€ backend/
â”‚   â”œâ”€â”€ app/
â”‚   â”‚   â”œâ”€â”€ api/
â”‚   â”‚   â”œâ”€â”€ classification/
â”‚   â”‚   â”œâ”€â”€ core/
â”‚   â”‚   â”œâ”€â”€ detection/
â”‚   â”‚   â”œâ”€â”€ enhancement/
â”‚   â”‚   â”œâ”€â”€ export/
â”‚   â”‚   â”œâ”€â”€ models/
â”‚   â”‚   â”œâ”€â”€ ocr/
â”‚   â”‚   â”œâ”€â”€ processing/
â”‚   â”‚   â”œâ”€â”€ quality/
â”‚   â”‚   â”œâ”€â”€ scanner/
â”‚   â”‚   â””â”€â”€ services/
â”‚   â””â”€â”€ tests/
â”‚
â”œâ”€â”€ frontend/
â”‚   â”œâ”€â”€ public/
â”‚   â””â”€â”€ src/
â”‚       â”œâ”€â”€ components/
â”‚       â”œâ”€â”€ contexts/
â”‚       â”œâ”€â”€ hooks/
â”‚       â”œâ”€â”€ pages/
â”‚       â”œâ”€â”€ services/
â”‚       â”œâ”€â”€ test/
â”‚       â”œâ”€â”€ types/
â”‚       â””â”€â”€ utils/
â”‚
â”œâ”€â”€ evaluation/
â”‚   â”œâ”€â”€ adapters/
â”‚   â”œâ”€â”€ benchmarks/
â”‚   â”œâ”€â”€ contracts/
â”‚   â”œâ”€â”€ geometry/
â”‚   â”œâ”€â”€ metrics/
â”‚   â”œâ”€â”€ pipelines/
â”‚   â”œâ”€â”€ reporting/
â”‚   â”œâ”€â”€ taxonomy/
â”‚   â””â”€â”€ tests/
â”‚
â”œâ”€â”€ datasets/
â”‚   â””â”€â”€ audit/
â”‚
â”œâ”€â”€ Documentation/
â”‚   â”œâ”€â”€ Phase3/
â”‚   â”œâ”€â”€ Phase4/
â”‚   â”œâ”€â”€ Phase5/
â”‚   â”œâ”€â”€ Phase6/
â”‚   â””â”€â”€ Document_Scanner_App_V2_SRS_v1.3.docx
â”‚
â””â”€â”€ scripts/
    â””â”€â”€ benchmark/
```

---

## Getting Started

### Prerequisites

- Python 3.13 or compatible version.
- Node.js and npm.
- Git.

### 1. Clone the repository

```bash
git clone https://github.com/KunalKumar1304/document-scanner-web.git
cd document-scanner-web
```

### 2. Set up the backend

Open a terminal in the repository root:

```powershell
cd backend

python -m venv .venv

.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip

pip install -r requirements-dev.txt
```

Start the API:

```powershell
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The backend will be available at:

```text
http://127.0.0.1:8000
```

API documentation, when enabled:

```text
http://127.0.0.1:8000/docs
```

### 3. Set up the frontend

Open another terminal:

```powershell
cd frontend

npm ci

npm run dev
```

Vite will display the local frontend address in the terminal.

---

## API Endpoints

The implemented backend currently includes the following endpoint groups:

| Endpoint | Purpose |
|---|---|
| `GET /` | Application information |
| `GET /api/v1/health` | Application liveness |
| `GET /api/v1/ready` | Operational readiness checks |
| `POST /api/v1/sessions` | Create a session |
| `DELETE /api/v1/sessions/{session_id}` | Delete a session and clean up artifacts |
| `POST /api/v1/sessions/{session_id}/images` | Upload an image |
| `GET /api/v1/sessions/{session_id}/images/{image_id}` | Retrieve original image or `?variant=warped\|warped_preview\|enhanced\|enhanced_preview` |
| `DELETE /api/v1/sessions/{session_id}/images/{image_id}` | Delete an image, its cache, and bound exports |
| `POST /api/v1/sessions/{session_id}/images/{image_id}/detect` | Run provisional classical V1 boundary detection (`API-07`) |
| `POST /api/v1/sessions/{session_id}/images/{image_id}/scan` | Full-resolution four-point perspective warp / rescan (`API-08`) |
| `POST /api/v1/sessions/{session_id}/images/{image_id}/enhance` | Apply basic V1 enhancement to cached scan (`API-09`) |
| `POST /api/v1/sessions/{session_id}/export` | Generate single-page `JPEG`, `PNG`, or `PDF` export (`API-19`) |
| `GET /api/v1/sessions/{session_id}/exports/{export_id}` | Download generated export artifact (`API-20`) |
| Session job endpoints | Retrieve job status and cancel jobs |
| Operator job endpoints | Retrieve and cancel authorized jobs |

**Note:** OCR, deep-learning models, batch/multi-page processing, quality assessment, classification, and Phase 7 features are not implemented.

---

## Phase 6 Closure & Verification Results

**Phase 6 â€” Software Integration: COMPLETED** (`26 December 2026`, final verdict: **`PASS WITH MINOR FINDINGS`**)

All six outstanding Low-severity findings from the Phase 6 reviews (`L-S2-01`â€“`L-S2-04`, `L-S3-01`, `L-S4-01`) were corrected and independently verified.

Completed Phase 6 work covers:
- Classical computer-vision backend integration (`opencv-python-headless==5.0.0.93`, `numpy==2.2.6`).
- REST API integration (`API-05` variants, `API-07`, `API-08`, `API-09`, `API-19`, `API-20`).
- Frontend scanning workflow integration (`useDocumentScanner`, `DetectionOverlay`, `ScanControlsPanel`).
- Basic V1 image enhancement and preview workflow (`Original`, `Warped`, `Enhanced`).
- Single-page `JPEG`, `PNG`, and `PDF` export and download with EXIF/metadata stripping.
- End-to-end integration verification (including EXIF orientation, 12 MP full-res warp, 5Ã— rescan determinism, and session cleanup).

### Final Verification Summary

| Verification | Result |
|---|---|
| Backend Pytest | 117 passed, 1 pre-existing warning |
| Backend Ruff | Passed |
| Frontend TypeScript | Passed |
| Frontend ESLint | Passed |
| Frontend Vitest | 82/82 passed |
| Frontend production build | Passed |
| Live Uvicorn E2E | Passed |
| Evaluation suite | 71/74 passed |

> **Evaluation suite note:** The three evaluation suite failures (`test_stage4_adapters`, `test_stage5_pipelines`, and `test_cli_synthetic_dry_run_and_d7_gate`) are caused exclusively by missing gitignored `evaluation/tests/fixtures/midv500` fixtures in this repository clone. The evaluation suite is **not** claimed to be fully passing.

Full closure evidence: [Documentation/Phase6/PHASE6_CLOSURE_REPORT.md](Documentation/Phase6/PHASE6_CLOSURE_REPORT.md)

### Detector Governance (`BLK-P6-01`)

> **Important:** Phase 6 software integration completion does **not** constitute production detector approval.

- **Blocker:** `BLK-P6-01` (**OPEN**)
- **Active detector:** `provisional_classical_seg_contour_v1`
- **Version:** `0.1.0-provisional`
- **Status:** `is_provisional=True` (production detector remains **unlocked**)
- **Dataset licensing:** MIDV-500 licensing remains **UNVERIFIED**
- **Real-dataset evaluation:** Remains **hard-disabled** (`REAL_DATASET_RUNNER_NOT_AUTHORIZED`)

---

## Testing

### Frontend

Run these commands from `frontend/`:

```powershell
npm run lint
npm test
npm run build
```

### Backend

Run these commands from `backend/`:

```powershell
python -m pytest
python -m ruff check .
python -m ruff format --check .
```

The results above describe documented verification at the Phase 6 closure milestone; they are not a claim that every environment has been independently tested after cloning.

---

## Development Roadmap

The project is being developed incrementally under the approved SRS v1.3 roadmap.

| Area / Phase | Current status |
|---|---|
| Dataset inventory and evaluation methodology (Phase 3) | Established *(licensing gate `M2` open)* |
| Evaluation framework foundation (Phase 3 Step 3) | Implemented |
| Backend infrastructure and security (Phase 4) | Partially completed *(Stage 5 closed)* |
| Frontend foundation and user experience (Phase 5) | Completed |
| **Core document detection and scanning â€” V1 (Phase 6)** | **Completed (software integration; `BLK-P6-01` open)** |
| **Phase 7** | **Not started â€” awaiting separate planning and authorization** |
| Batch processing and multi-page management | Planned |
| Quality assessment and classification | Planned |
| OCR integration | Planned |
| Production deployment | Planned |

---

## Current Limitations

This repository represents an actively developed project, not a finished production application.

Known limitations include:

- **`BLK-P6-01` (OPEN):** The active classical V1 detector (`provisional_classical_seg_contour_v1`, `0.1.0-provisional`) is provisional and unlocked; MIDV-500 licensing remains `UNVERIFIED`, and real-dataset evaluation is hard-disabled.
- **`L-03`:** Single-page PDF export with `a4`/`letter` page sizing scales very small images up to fit the 150 DPI canvas.
- The evaluation test suite reports `71/74` passing in this clone because `evaluation/tests/fixtures/midv500` is gitignored and absent.
- Background jobs and sessions currently use in-memory state and are not durable across application restarts.
- Production identity-provider integration and deployment infrastructure remain future work.
- Production/reverse-proxy Content Security Policy verification remains a pre-release requirement.
- Pre-existing `StarletteDeprecationWarning` remains from pinned `starlette`/`httpx`.
- Upload format support currently covers `JPEG`, `PNG`, and `WEBP` only (`F01: PARTIAL`).

The readiness endpoint (`GET /api/v1/ready`) should be used to determine whether the current backend environment has the capabilities required for operation.

---

## Dataset and Licensing Notice

Dataset inventory and audit evidence are included for transparency and reproducibility.

**Raw datasets and third-party evaluation fixtures are not included in this repository.**

Dataset access, licensing conditions, redistribution restrictions, and attribution requirements must be verified against the respective original sources before use.

In particular, the repository does not redistribute the MIDV-500 dataset.

---

## Project Documentation

The `Documentation/` directory contains the approved SRS v1.3 requirements baseline and phase-level implementation, verification, and completion reports.

These documents provide traceability between requirements, implementation decisions, testing evidence, and remaining limitations.

---

## Author

**Kunal Kumar**

MCA â€” Artificial Intelligence and Machine Learning

- GitHub: https://github.com/KunalKumar1304

---

## License

A repository-wide open-source license has not yet been established.

Third-party datasets, assets, and dependencies remain subject to their respective licensing terms. Do not assume that the absence of a repository license grants permission to reuse its contents.
