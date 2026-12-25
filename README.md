# Document Scanner App V2

A web-based document scanner project built with **React, TypeScript, FastAPI, and Python**, with a focus on secure document handling, modular architecture, classical computer vision, and a structured AI/ML evaluation workflow.

> **Project status:** Active development  
> **Current milestone:** Phase 5 completed; Phase 4 backend foundation remains partially complete.  
> **Requirements baseline:** Approved SRS v1.3.

---

## Overview

Document Scanner App V2 is a ground-up development of a modern document-scanning application.

The project is designed around a modular frontend/backend architecture, with separate responsibilities for document upload, session management, image handling, processing, evaluation, and future AI/ML capabilities.

The current implementation establishes the frontend experience, backend infrastructure, security foundations, and evaluation framework. The complete document-detection and image-processing pipeline remains under development.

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

The completed frontend foundation includes:

- Responsive application shell and navigation.
- Document image upload interface.
- Drag-and-drop upload interaction.
- Image preview and metadata display.
- Session lifecycle management.
- Image removal.
- Upload validation and error handling.
- Backend health-status integration.
- System diagnostics interface.
- Light and dark themes.
- Accessible interaction patterns and keyboard navigation.

### Backend

The FastAPI backend provides an initial modular-monolith architecture.

Implemented infrastructure includes:

- Application factory and lifecycle management.
- Centralized API routing.
- Health and readiness endpoints.
- Session creation and deletion.
- Image upload, retrieval, and deletion.
- Upload validation and file-size restrictions.
- Session isolation and ownership controls.
- Background job management.
- Job status and cancellation endpoints.
- Structured error handling and logging.
- Security middleware and CORS configuration.
- Temporary file storage and cleanup.
- Subprocess execution safeguards.

### Evaluation Infrastructure

A dedicated evaluation framework has been established, including:

- Evaluation contracts and metadata schemas.
- Dataset adapters.
- Geometry validation utilities.
- Intersection-over-Union and corner-error metrics.
- Evaluation pipelines.
- Benchmark sampling utilities.
- Reporting infrastructure.
- Dataset inventory and licensing evidence.

The framework provides a foundation for systematic evaluation of future document-detection and image-processing implementations.

---

## Architecture

The project follows a modular architecture:

```text
Document Scanner App V2/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── classification/
│   │   ├── core/
│   │   ├── detection/
│   │   ├── enhancement/
│   │   ├── export/
│   │   ├── models/
│   │   ├── ocr/
│   │   ├── processing/
│   │   ├── quality/
│   │   ├── scanner/
│   │   └── services/
│   └── tests/
│
├── frontend/
│   ├── public/
│   └── src/
│       ├── components/
│       ├── contexts/
│       ├── hooks/
│       ├── pages/
│       ├── services/
│       ├── test/
│       ├── types/
│       └── utils/
│
├── evaluation/
│   ├── adapters/
│   ├── benchmarks/
│   ├── contracts/
│   ├── geometry/
│   ├── metrics/
│   ├── pipelines/
│   ├── reporting/
│   ├── taxonomy/
│   └── tests/
│
├── datasets/
│   └── audit/
│
├── Documentation/
│   ├── Phase3/
│   ├── Phase4/
│   ├── Phase5/
│   └── Document_Scanner_App_V2_SRS_v1.3.docx
│
└── scripts/
    └── benchmark/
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

The implemented backend foundation currently includes the following endpoint groups:

| Endpoint | Purpose |
|---|---|
| `GET /` | Application information |
| `GET /api/v1/health` | Application liveness |
| `GET /api/v1/ready` | Operational readiness checks |
| `POST /api/v1/sessions` | Create a session |
| `DELETE /api/v1/sessions/{session_id}` | Delete a session |
| `POST /api/v1/sessions/{session_id}/images` | Upload an image |
| `GET /api/v1/sessions/{session_id}/images/{image_id}` | Retrieve an image |
| `DELETE /api/v1/sessions/{session_id}/images/{image_id}` | Delete an image |
| Session job endpoints | Retrieve job status and cancel jobs |
| Operator job endpoints | Retrieve and cancel authorized jobs |

**Important:** Document detection, perspective correction, enhancement, OCR, and other advanced processing endpoints are not yet implemented.

---

## Testing

### Frontend

Run these commands from `frontend/`:

```powershell
npm run lint
npm test
npm run build
```

Latest documented Phase 5 verification:

| Verification | Result |
|---|---|
| TypeScript strict checking | Passed |
| ESLint | Passed |
| Vitest test files | 13/13 passed |
| Vitest tests | 72/72 passed |
| Production build | Passed |

### Backend

Run these commands from `backend/`:

```powershell
python -m pytest
python -m ruff check .
python -m ruff format --check .
```

The Phase 4 Stage 5 closure evidence records 71 passing backend tests and successful linting and formatting checks.

The results above describe documented verification at the respective phase milestones; they are not a claim that every environment has been independently tested after cloning.

---

## Development Roadmap

The project is being developed incrementally.

| Area | Current status |
|---|---|
| Dataset inventory and evaluation methodology | Established |
| Evaluation framework foundation | Implemented |
| Backend infrastructure and security | Partially completed |
| Frontend foundation and user experience | Completed |
| Document detection | Planned |
| Perspective correction and scanning pipeline | Planned |
| Image enhancement and quality assessment | Planned |
| AI/ML model integration | Planned |
| OCR integration | Planned |
| Advanced evaluation and benchmarking | Planned |
| Production deployment | Planned |

---

## Current Limitations

This repository represents an actively developed project, not a finished production application.

Known limitations include:

- The complete document-scanning and computer-vision pipeline is not yet available.
- Backend readiness may return `503 not_ready` when required classical computer-vision dependencies are unavailable.
- Background jobs currently use an in-memory queue and are not durable across application restarts.
- Production identity-provider integration and deployment infrastructure remain future work.
- Manual browser-based responsive visual verification remains pending.
- Production/reverse-proxy Content Security Policy verification remains a pre-release requirement.
- Several advanced API capabilities are intentionally deferred to later development phases.

The readiness endpoint should be used to determine whether the current backend environment has the capabilities required for operation.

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

MCA — Artificial Intelligence and Machine Learning

- GitHub: https://github.com/KunalKumar1304

---

## License

A repository-wide open-source license has not yet been established.

Third-party datasets, assets, and dependencies remain subject to their respective licensing terms. Do not assume that the absence of a repository license grants permission to reuse its contents.