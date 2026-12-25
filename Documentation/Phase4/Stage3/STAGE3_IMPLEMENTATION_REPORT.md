# Document Scanner App V2 — Phase 4 Stage 3 Implementation Report

**Stage:** Phase 4 — Stage 3: Backend Foundation Implementation  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.4.docx` (supersedes v1.3; treated as approved)  
**Project Root:** `D:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2`  
**Date:** 2026-12-25  
**Overall Stage 3 Status:** `PARTIAL` *(All Phase 4 backend foundation code, security controls, worker infrastructure, tests, and live HTTP verification PASS; live `/api/v1/ready` inside `backend/.venv` honestly reports `503` because Tier 2 `cv2`/`numpy` wheels remain deferred per Phase 2 and the no-extra-OpenCV restriction; Windows NTFS ACL hardening is not enforced per-file and is documented.)*

---

## 1. Implementation Summary

Implemented the Phase 4 backend foundation as a cohesive FastAPI modular monolith without introducing Redis, Celery, microservices, databases, PyTorch, CUDA, or additional OpenCV distributions:

- **Backend Core (`app/core/`, `app/models/`, `app/main.py`):** Immutable `pydantic-settings` configuration with fail-fast startup validation, centralized `/api/v1` routing, strict Pydantic v2 UUIDv4 request/response schemas, standardized JSON error envelope with `X-Request-ID` correlation IDs, structured JSON logging with sensitive-field redaction, secure temporary storage with path confinement and atomic writes, and ephemeral UUIDv4 session management with sliding idle TTL (30 min default) and hard max lifetime (4 hr default).
- **Security & Upload Infrastructure (`app/core/security.py`, `app/core/subprocess_runner.py`, `app/services/upload_validator.py`):** Host-header/DNS-rebinding protection, Origin/Referer validation on browser state-changing requests, double-submit CSRF verification for cookie auth mode, explicit CORS allowlisting, fail-closed auth/authorization boundary for remote and operator routes, sliding-window rate limiting (`429`), bounded concurrency gate (`503`), fail-closed external AI/OCR privacy guard (`F175`/`SEC-16`), streaming upload-size enforcement (25 MB default, `413`), magic-byte signature validation (`415`), extension/signature cross-check (`415`), Pillow decompression-bomb and pixel/dimension limits (`413`/`422`), full pixel decode (`422`), EXIF orientation normalization with metadata stripping, UUIDv4 generated filenames, and reusable `shell=False` subprocess execution with strict argument allowlisting and hard timeout/termination.
- **Operational Infrastructure (`app/api/health.py`, `app/api/jobs.py`, `app/services/readiness.py`, `app/services/job_manager.py`):** Lightweight liveness probe (`GET /api/v1/health`), capability readiness probe (`GET /api/v1/ready`) distinguishing mandatory core (`storage`, `classical_cv`, `cpu`) from optional (`deep_learning`, `ocr`, `cuda`), bounded in-memory background worker queue (`F172`) with strict lifecycle (`queued → running → cancelling → completed | failed | cancelled | timed_out`), immediate queued cancellation, cooperative running cancellation, timeout/failure artifact cleanup, partial-result withholding, session-scoped API-25/API-26 routes, and fail-closed operator-scoped job routes.
- **Consolidated Verification:** Added 32 new unit/integration/security tests alongside the 3 existing Phase 2 regression tests (35 total, all passing), verified Ruff lint/format clean, `pip check` clean, frontend Vitest regression passing (2/2), and live Uvicorn HTTP endpoint smoke verification.

---

## 2. Initial Project-State Findings

Inspected prior to any edits:

1. **Backend structure (`backend/`):** Minimal Phase 2 scaffold containing `app/main.py` (`GET /`, `GET /api/v1/health`), empty `app/api/__init__.py` and `app/core/__init__.py`, empty domain directories (`classification`, `detection`, `enhancement`, `export`, `models`, `ocr`, `processing`, `quality`, `scanner`, `services`), `pyproject.toml` (Ruff config: line-length 88, py313, rules `E,F,I,UP,B`), `pytest.ini`, `requirements.txt`, `requirements-dev.txt`, and `tests/test_health.py`.
2. **Frontend integration (`frontend/`):** `src/services/api.ts` calls `GET ${API_BASE_URL}/api/v1/health` and expects `{status, service, version}`. `vite.config.ts` proxies `/api` to `http://127.0.0.1:8000` with `changeOrigin: true`. No frontend changes were required.
3. **Python environments:**
   - **Isolated backend venv (`backend\.venv`):** Python 3.13.15 with `fastapi==0.168.1`, `uvicorn==0.58.0`, `pydantic==2.14.4`, `starlette==1.10.0`, `httpx==0.29.0`, `pytest==9.2.0`, `ruff==0.17.8`, `anyio==4.16.0`. **Missing from `.venv`:** `pydantic-settings`, `python-multipart`, `pillow`, and Tier 2 CV packages (`opencv-*`, `numpy`, `scipy`, `scikit-image`).
   - **Global Python (`C:\Users\kunal\AppData\Local\Programs\Python\Python313\python.exe`):** Python 3.13.15 with **both** `opencv-contrib-python==5.0.0.93` and `opencv-python==5.0.0.93` *(note: SRS Section 26.1 specifies single wheel only; global environment was NOT modified)*, `numpy==2.2.6`, `pillow==12.3.0`, `scipy==1.15.3`, `scikit-image==0.26.0`, `python-multipart==0.0.32`, `uvicorn==0.53.0`, `httpx==0.28.1`, `starlette==1.7.0`, `pytest==9.2.0`.
   - **Node:** `v24.15.0` / `npm 11.12.1`.
4. **Baseline test & lint results (before changes):**
   - `backend\.venv\Scripts\pytest.exe` (direct): failed collection (`ModuleNotFoundError: No module named 'app'`) because CWD is not on `sys.path` unless invoked via `python -m pytest`.
   - `backend\.venv\Scripts\python.exe -m pytest`: `3 passed, 1 warning in 0.27s` (pre-existing `StarletteDeprecationWarning` for `httpx` fallback).
   - `backend\.venv\Scripts\ruff.exe check .`: `All checks passed!`
5. **SRS v1.4 inspection:** Extracted and read Section 22 (`API-01`–`API-27`, Section 22.2), Section 25 (`SEC-01`–`SEC-18`), Section 26.1 (6-tier dependency table), and `F172`–`F176` from `Documentation/Document_Scanner_App_V2_SRS_v1.4.docx`.
6. **Note on unrelated workspace directories:** `evaluation/`, `datasets/`, `results/`, `scripts/`, `Documentation/Final_*`, `Documentation/Independent_*`, and archives were preserved untouched.

---

## 3. Final Architecture and Directory Structure

```text
backend/
├── app/
│   ├── __init__.py
│   ├── main.py                       # App factory create_app(), lifespan, middleware, root GET /
│   ├── api/
│   │   ├── __init__.py
│   │   ├── router.py                 # Centralized /api/v1 router
│   │   ├── health.py                 # API-01 /health & API-02 /ready
│   │   ├── sessions.py               # API-03..07 session & image upload/get/delete
│   │   └── jobs.py                   # API-25..26 session-scoped & fail-closed operator routes
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py                 # Immutable pydantic-settings Settings & invariants (F176)
│   │   ├── errors.py                 # AppError hierarchy & standardized JSON handlers
│   │   ├── logging.py                # Structured JSON formatter, X-Request-ID, redaction (SEC-11)
│   │   ├── security.py               # Host/Origin/Referer/CSRF/CORS/rate/concurrency/auth/privacy
│   │   ├── storage.py                # Confined paths, atomic writes, perms, safe delete, probe
│   │   └── subprocess_runner.py      # shell=False, token allowlist, sanitized env, hard timeout
│   ├── models/
│   │   └── schemas.py                # Pydantic v2 UUIDv4 request/response & error models
│   └── services/
│       ├── session_manager.py        # Ephemeral UUIDv4 sessions, TTLs, isolation, reaper
│       ├── upload_validator.py       # Streaming cap, magic bytes, decode, bomb guard, EXIF strip
│       ├── job_manager.py            # Bounded in-memory async worker queue (F172)
│       └── readiness.py              # Injectable capability probes (mandatory vs optional)
├── tests/
│   ├── test_health.py                # Preserved Phase 2 regression tests (base_url updated)
│   ├── test_config_and_errors.py     # Config, privacy guard, errors, logging, subprocess tests
│   ├── test_sessions_and_storage.py  # Storage, sessions, TTL, capacity, remote ownership tests
│   ├── test_uploads_and_security.py  # Upload security, Host/Origin/CSRF/CORS/rate/503/log tests
│   └── test_jobs_and_readiness.py    # Readiness, worker lifecycle, cancel/timeout/fail, operator
├── pyproject.toml                    # Unchanged
├── pytest.ini                        # Unchanged
├── requirements.txt                  # Updated with 3 pinned Tier-1/image packages
└── requirements-dev.txt              # Unchanged
```

Existing empty domain directories (`classification/`, `detection/`, `enhancement/`, `export/`, `ocr/`, `processing/`, `quality/`, `scanner/`) were left untouched without adding placeholder modules.

---

## 4. Files Created, Modified, and Deleted

### Created
- `backend/app/core/config.py`
- `backend/app/core/logging.py`
- `backend/app/core/errors.py`
- `backend/app/core/storage.py`
- `backend/app/core/subprocess_runner.py`
- `backend/app/core/security.py`
- `backend/app/models/schemas.py`
- `backend/app/services/session_manager.py`
- `backend/app/services/upload_validator.py`
- `backend/app/services/job_manager.py`
- `backend/app/services/readiness.py`
- `backend/app/api/router.py`
- `backend/app/api/health.py`
- `backend/app/api/sessions.py`
- `backend/app/api/jobs.py`
- `backend/tests/test_config_and_errors.py`
- `backend/tests/test_sessions_and_storage.py`
- `backend/tests/test_uploads_and_security.py`
- `backend/tests/test_jobs_and_readiness.py`
- `Documentation/Phase4/Stage3/STAGE3_IMPLEMENTATION_REPORT.md`

### Modified
- `backend/app/main.py` — Converted to `create_app()` factory with lifespan management, SecurityMiddleware outermost (blocking spoofed Host even on OPTIONS), CORS, centralized exception handlers, `/api/v1` router, preserving exact `GET /` response.
- `backend/requirements.txt` — Added `pydantic-settings==2.16.4`, `python-multipart==0.0.32`, `pillow==12.3.0`.
- `backend/tests/test_health.py` — Updated `TestClient(app, base_url="http://127.0.0.1")` because production default `allowed_hosts` strictly omits `testserver` (all assertions unchanged).

### Deleted
- None. *(Frontend, archives, datasets, evaluation code, and historical reports were NOT modified.)*

---

## 5. Dependency Changes and Reasons

Installed into `backend\.venv` only (global Python untouched):

| Package | Version Pinned | Transitive Added | Reason & Compatibility Verification |
|---|---|---|---|
| `pydantic-settings` | `2.16.4` | `python-dotenv==1.2.4` | Required by SRS `F176` for typed, immutable environment configuration. Compatible with `pydantic==2.14.4` and Python 3.13.15. |
| `python-multipart` | `0.0.32` | None | Required by FastAPI `UploadFile` for streaming multipart uploads (`API-05`). Matches version already verified in global Python. |
| `pillow` | `12.3.0` | None | Required for actual image decoding, decompression-bomb protection (`MAX_IMAGE_PIXELS`), and EXIF orientation normalization (`SEC-04`, `F05`–`F08`). Matches established environment version (`12.3.0`); avoided unnecessary major bump to `13.0.0`. |

Not installed (per explicit restrictions): `opencv-python`, `opencv-contrib-python`, `numpy`, `scipy`, `scikit-image`, `torch`, CUDA packages, Redis, Celery, or database drivers.  
`pip check` output: `No broken requirements found.`

---

## 6. SRS Requirement Traceability

| Requirement / Control | Scope in Stage 3 | Status | Evidence |
|---|---|---|---|
| `API-01` Health | `GET /api/v1/health` | `PASS` | `test_health.py`; live Uvicorn returned `200` in `3.24 ms`. |
| `API-02` Readiness | `GET /api/v1/ready` | `PARTIAL` | Endpoint & contract implemented and tested for both `200` (all mandatory OK, optional missing) and `503` (mandatory failing). In live `backend\.venv`, accurately returns `503` because Tier 2 `cv2`/`numpy` are not installed in `.venv`. |
| `API-03` Session Create | `POST /api/v1/sessions` | `PASS` | `test_sessions_and_storage.py`; live `201` UUIDv4. |
| `API-04` Session Cleanup | `DELETE /api/v1/sessions/{session_id}` | `PASS` | Cancels session jobs, purges directory, returns `files_removed`. Live `200`, `files_removed: 2`. |
| `API-05` Image Upload | `POST /api/v1/sessions/{session_id}/images` | `PASS` | Single-file streaming multipart upload with magic bytes, decode, bomb cap, EXIF strip. Multi-file batch upload (`1 or N`) not yet enabled in this handler. |
| `API-06` Image Retrieval | `GET /api/v1/sessions/{session_id}/images/{image_id}` | `PASS` | Path-confined retrieval with `Cache-Control: no-store`. `variant` query parameter deferred to scan/enhancement phases. |
| `API-07` Image Deletion | `DELETE /api/v1/sessions/{session_id}/images/{image_id}` | `PASS` | Tested in `test_valid_image_uploads_and_cross_session_isolation`. |
| `API-25` Job Status | `GET /api/v1/sessions/{session_id}/jobs/{job_id}` & operator `GET /api/v1/jobs/{job_id}` | `PASS` | Includes `job_id, scope, session_id, kind, status, progress_pct, result_ref, error, timestamps`; `result_ref` strictly `null` until `completed`; operator route fail-closed. |
| `API-26` Job Cancel | `POST /api/v1/sessions/{session_id}/jobs/{job_id}/cancel` & operator `POST /api/v1/jobs/{job_id}/cancel` | `PASS` | Queued cancels immediately; running receives cooperative signal (`cancelling -> cancelled`); terminal returns `409`. |
| `API-27` Model Replace/Rollback | Explicitly excluded from Stage 3 | `NOT IMPLEMENTED` | Out of Stage 3 scope. |
| `F172` Background Worker Queue | In-memory bounded async queue & lifecycle | `PASS` | Core queue, limits (`429`), progress, cancel, timeout, cleanup, and withholding verified. Non-durable across restart (documented). |
| `F173` Health/Readiness | Liveness + readiness probes | `PARTIAL` | Liveness and capability readiness implemented; DL registry status and OCR language pack inspection deferred to later phases. |
| `F174` Graceful Shutdown | Lifespan stop/drain/cleanup foundation | `PARTIAL` | Lifespan cancels queued jobs, signals running jobs with bounded grace timeout, purges sessions. Full `F174` closure (OCR child drain, GPU unload, versioned rollback) deferred to Phase 14. |
| `F175` External AI Privacy Guard | Fail-closed config + guard helper | `PARTIAL` | `ALLOW_EXTERNAL_AI_SERVICES=false` default + consent gate enforced in `config.py` and `ensure_external_ai_allowed()`; full UI consent workflow deferred to Phase 10/14. |
| `F176` Deployment Config | Immutable `pydantic-settings` + startup checks | `PARTIAL` | Full typed settings & security invariants implemented and tested; production deployment manifests/env templates deferred to Phase 14. |
| `SEC-01` CORS Restrictions | Explicit origin/method/header allowlist | `PASS` | Wildcard + credentials and remote wildcard rejected at startup; verified in `test_host_origin_referer_dns_rebinding_and_cors`. |
| `SEC-02` Localhost Binding | `127.0.0.1` default; fails fast on `0.0.0.0` in localhost mode | `PASS` | Tested in `test_localhost_rejects_public_binding`. |
| `SEC-03` Temp Storage Perms | Path confinement + POSIX `0700`/`0600` | `PARTIAL` | Strict path confinement & atomic writes enforced and tested; POSIX mode bits applied on POSIX. Windows NTFS ACL hardening via `icacls` is **not** enforced (returns `os_default_non_posix`). |
| `SEC-04` Upload Validation | 25 MB streaming cap, magic bytes, pixel/dim caps, EXIF | `PASS` | Verified in `test_uploads_and_security.py`. |
| `SEC-05` Concurrency & Rate Limits | Rate limiter (`429`), concurrency cap (`503`), max sessions (`429`), max queue (`429`) | `PASS` | All four limits enforced and unit-tested. In-memory only (per-process). |
| `SEC-06` CPU & Resource Bounds | Pixel caps, job timeouts, per-request timeout setting | `PARTIAL` | Pixel/dimension caps & job timeouts enforced. `request_timeout_seconds` is configured but not yet enforced as a global HTTP middleware deadline; working-resolution resizing belongs to CV phases. |
| `SEC-07` Subprocess Timeouts | Hard timeout + terminate/kill helper | `PASS` | `run_safe_subprocess()` tested with hanging child process returning `GatewayTimeoutError`. |
| `SEC-08` Safe Subprocess (`shell=False`) | `shell=False`, allowlist tokens, sanitized env | `PASS` | `validate_safe_arg_token()` rejects shell metacharacters; `shell=False` always set. |
| `SEC-09` Session & Artifact Expiration | Sliding 30 min idle / 4 hr max TTL + reaper | `PASS` | Implemented and tested via deterministic expiration + reaper. |
| `SEC-10` Secure Cleanup | Delete on session delete, image delete, expiry, cancel/fail/timeout, shutdown | `PASS` | Verified across session, upload, and job tests. |
| `SEC-11` Log Redaction | Structured JSON logs, `X-Request-ID`, redaction | `PASS` | Verified both unit-level (`sanitize_mapping`, `StructuredJsonFormatter`) and via live captured HTTP upload logs (`test_concurrency_limit_and_sensitive_filename_not_logged`). |
| `SEC-12` Remote Auth & Ownership | `AuthPrincipal`, bearer/cookie boundary, `401`/`403` | `PARTIAL` | Fail-fast remote config invariants and static-token bearer/cookie ownership boundary implemented and tested. Production IdP/JWT/OAuth, TLS termination, and reverse-proxy hardening remain deployment-phase work. |
| `SEC-13` Host/Origin/CSRF/DNS-Rebinding | Outermost `SecurityMiddleware` | `PASS` | Spoofed Host (`400`), disallowed/null Origin (`403`), bad Referer (`403`), double-submit CSRF for cookie auth (`403`) all enforced and tested. |
| `SEC-14` Model Integrity | Out of Stage 3 scope | `NOT IMPLEMENTED` | Model registry/loading deferred. |
| `SEC-15` GPU Memory Protection | Out of Stage 3 scope | `NOT IMPLEMENTED` | No PyTorch/CUDA in Phase 4. |
| `SEC-16` External AI Privacy | Default `false`, fail-closed helper | `PASS` | Enforced in `Settings` and `ensure_external_ai_allowed()`. |
| `SEC-17` Dependency Verification | `pip check` & exact pins | `PASS` | `backend/requirements.txt` pinned; `pip check` clean. No CVE scanner (`pip-audit`) run in this environment. |
| `SEC-18` Model Lab Isolation | `enable_model_lab: bool = False`, no Lab/training routes | `PASS` | No Lab or training routes exist. |

---

## 7. Security Controls Implemented

1. **Centralized Fail-Fast Config (`app/core/config.py`):** All environment settings use `SCANNER_` prefix, `frozen=True`. Rejects public binding in localhost mode, wildcard CORS with credentials, remote mode without auth, remote bearer mode without tokens, non-HTTPS remote origins, idle TTL > max lifetime, and external AI enabled without consent gate.
2. **Host / Origin / Referer / CSRF (`app/core/security.py`):** Runs **outermost** ahead of CORS so spoofed `Host` headers are rejected even on `OPTIONS` preflight. Rejects `null` or disallowed `Origin`/`Referer` on `POST`/`PUT`/`PATCH`/`DELETE` (`403`). Enforces constant-time double-submit CSRF (`hmac.compare_digest`) when `auth_mode="cookie"`. Defensively sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Server-Timing`, and `X-Request-ID`.
3. **Auth & Ownership Boundary:** UUIDv4 is never treated as authentication in remote mode. Operator routes fail closed in both localhost and remote modes (`403 operator_access_disabled` if unconfigured, `401` if unauthenticated, `403` if non-operator).
4. **Upload Security (`app/services/upload_validator.py`):** Rejects oversized `Content-Length` early and enforces exact chunked streaming byte cap (`413`). Checks leading magic bytes for JPEG/PNG/WEBP (`415`), cross-checks declared extension against magic bytes (`415`), enforces `Image.MAX_IMAGE_PIXELS` + explicit pre-decode `width * height` check (`413`) and `width`/`height` caps (`422`), performs full `img.load()` decode (`422`), runs `ImageOps.exif_transpose()`, re-encodes stripping EXIF/GPS metadata, and stores strictly under generated UUIDv4 filenames inside confined session `uploads/` directories.
5. **Log Redaction (`app/core/logging.py`):** Structured JSON output redacts sensitive keys (`image_bytes`, `raw_bytes`, `payload`, `base64`, `ocr_text`, `extracted_text`, `filename`, `authorization`, `cookie`, `token`, `secret`, `password`, `api_key`), data URIs, bearer tokens, and long base64-like strings. Upload validation logs only `file_hint` produced by `redact_filename()`. Note: during testing we caught and fixed a Python `LogRecord` reserved-key collision on `"filename"`.
6. **Subprocess Safety (`app/core/subprocess_runner.py`):** Always uses `shell=False`, explicit argument lists, minimal sanitized environment, strict alphanumeric token validator, process group creation, and hard wall-clock timeout with SIGTERM/terminate followed by SIGKILL/kill escalation.

---

## 8. API Endpoints Implemented

| ID | Method | Path | Success | Errors | Notes |
|---|---|---|---|---|---|
| — | `GET` | `/` | `200` | `400/429/503` | Preserved Phase 2 root response |
| `API-01` | `GET` | `/api/v1/health` | `200` | `400/429/503` | Lightweight liveness (`3.24 ms` observed) |
| `API-02` | `GET` | `/api/v1/ready` | `200` | `503` | Mandatory: `storage`, `classical_cv`, `cpu`; Optional: `deep_learning`, `ocr`, `cuda` |
| `API-03` | `POST` | `/api/v1/sessions` | `201` | `401/403/422/429` | UUIDv4 session, optional `ttl_seconds <= max_lifetime` |
| `API-04` | `DELETE` | `/api/v1/sessions/{session_id}` | `200` | `401/403/404/422` | Cancels session jobs & purges temp dir |
| `API-05` | `POST` | `/api/v1/sessions/{session_id}/images` | `201` | `401/403/404/413/415/422` | Single multipart `file`; returns `{image_id, width, height, format, preview_url}` |
| `API-06` | `GET` | `/api/v1/sessions/{session_id}/images/{image_id}` | `200` | `401/403/404/422` | Confined binary response, `Cache-Control: no-store` |
| `API-07` | `DELETE` | `/api/v1/sessions/{session_id}/images/{image_id}` | `200` | `401/403/404/422` | Deletes image & metadata entry |
| `API-25` | `GET` | `/api/v1/sessions/{session_id}/jobs/{job_id}` | `200` | `401/403/404/422` | Session-scoped job status; `result_ref` withheld until `completed` |
| `API-26` | `POST` | `/api/v1/sessions/{session_id}/jobs/{job_id}/cancel` | `200` | `401/403/404/409/422` | Cancels queued immediately or signals running cooperatively |
| `API-25` (op) | `GET` | `/api/v1/jobs/{job_id}` | `200` | `401/403/404/422` | Fail-closed operator route |
| `API-26` (op) | `POST` | `/api/v1/jobs/{job_id}/cancel` | `200` | `401/403/404/409/422` | Fail-closed operator route |

`API-08`–`API-24` and `API-27` are intentionally **not implemented** in Stage 3.

---

## 9. Background Worker Design and Limitations

- **Architecture:** Modular monolith bounded in-memory `asyncio.Queue` (`worker_queue_max_size`, default 32) drained by `worker_concurrency` (default 2) async worker tasks (`app/services/job_manager.py`).
- **Lifecycle:** `queued → running → cancelling → completed | failed | cancelled | timed_out` (with `queued → cancelled` immediate short-circuit).
- **Guarantees:** UUIDv4 job IDs, explicit ownership & scope (`session` vs `operator`), `429` when queue full, clamped progress `0.0–100.0`, `result_ref` strictly `None` unless `completed`, generic error text (no internal trace leaks), deterministic temp artifact cleanup on cancel/fail/timeout, bounded graceful drain on lifespan shutdown.
- **Documented Limitations:**
  1. **Non-durable queue:** All queued and running jobs reside in memory and are lost on process restart (explicitly tested in `test_in_memory_queue_not_durable_across_restart`).
  2. **Cooperative cancellation:** Signalling `CancellationToken` cancels asyncio awaits cleanly, but cannot instantaneously interrupt blocking native CV, CUDA, or OCR calls running inside threads/C extensions.
  3. **No public arbitrary job submission endpoint:** `JobManager.submit_job()` is an internal service API ready for future Phase 6–11 endpoints (`API-08/13/14/16/20`).

---

## 10. Test Commands Executed

1. `Push-Location backend; .\.venv\Scripts\ruff.exe format app tests`
2. `Push-Location backend; .\.venv\Scripts\ruff.exe check .`
3. `Push-Location backend; .\.venv\Scripts\ruff.exe format --check app tests`
4. `Push-Location backend; .\.venv\Scripts\python.exe -m pytest -v`
5. `Push-Location backend; .\.venv\Scripts\python.exe -m pip check`
6. `Push-Location frontend; npm test`
7. Live Uvicorn server (`127.0.0.1:8000`) + Python `httpx` smoke test suite covering all implemented endpoints and negative security cases.

---

## 11. Test Results

| Suite | Passed | Failed | Skipped | Warnings | Duration |
|---|---:|---:|---:|---:|---|
| Backend (`python -m pytest -v`) | **35** | **0** | **0** | **1** *(pre-existing `StarletteDeprecationWarning`)* | `1.75s` |
| Frontend regression (`npm test`) | **2** | **0** | **0** | **0** | `1.30s` |

Breakdown of backend test files:
- `tests/test_health.py`: 3 passed (Phase 2 regression)
- `tests/test_config_and_errors.py`: 9 passed
- `tests/test_sessions_and_storage.py`: 6 passed
- `tests/test_uploads_and_security.py`: 9 passed
- `tests/test_jobs_and_readiness.py`: 8 passed

*(Initial run caught a real `KeyError: "Attempt to overwrite 'filename' in LogRecord"` bug in `upload_validator.py` plus 26 Ruff formatting/B008/B017 issues; all were resolved cleanly before the final 35/35 pass.)*

---

## 12. Ruff and Dependency Verification Results

- `ruff check .`: **All checks passed!** (`exit 0`, 0 errors)
- `ruff format --check app tests`: **24 files already formatted** (`exit 0`)
- `pip check` (in `backend\.venv`): **No broken requirements found.** (`exit 0`)

---

## 13. HTTP Endpoint Verification Results (Live Uvicorn `127.0.0.1:8000`)

| Check | Status Code | Observed Result |
|---|---:|---|
| `GET /` | `200` | `{'message': 'Document Scanner App V2 API', 'version': '0.1.0', 'status': 'running'}` |
| `GET /api/v1/health` | `200` | `3.24 ms`, `{'status': 'healthy', 'service': 'document-scanner-api', 'version': '0.1.0'}`, `X-Request-ID` set |
| `GET /api/v1/ready` | `503` | `storage_ok: true`, `cpu.available: true`, `classical_cv.available: false` (`missing:cv2,numpy`), `deep_learning: not_installed`, `ocr: not_installed`, `cuda: not_installed`, `external_ai_enabled: false` (no internal path leakage) |
| `GET /api/v1/health` (`Host: evil.example`) | `400` | `error.code = invalid_host` |
| `POST /api/v1/sessions` (`Origin: https://evil.example`) | `403` | `error.code = invalid_origin` |
| `GET /api/v1/jobs/{uuid}` (no operator token configured) | `403` | `error.code = operator_access_disabled` |
| `POST /api/v1/sessions` | `201` | UUIDv4 generated |
| `POST /api/v1/sessions/{sid}/images` (valid PNG) | `201` | `format: PNG`, `width: 32`, `height: 20`, `preview_url` returned |
| `POST /api/v1/sessions/{sid}/images` (`MZ...` disguised EXE) | `415` | `error.code = invalid_image_signature` |
| `GET /api/v1/sessions/{sid}/images/{img_id}` | `200` | `image/png`, `102 bytes` |
| `GET /api/v1/sessions/{sid}/jobs/{missing}` | `404` | `error.code = job_not_found` |
| `DELETE /api/v1/sessions/{sid}` | `200` | `deleted: true`, `files_removed: 2` |

Live Uvicorn process was cleanly terminated after verification.

---

## 14. Known Limitations

1. **Classical CV libs absent in `backend\.venv`:** `cv2` and `numpy` are not installed in `backend\.venv` (Tier 2 deferred). `/api/v1/ready` honestly returns `503` in `.venv` until a single verified OpenCV wheel + NumPy are installed in `.venv` during the Classical CV integration phase.
2. **Global Python dual OpenCV wheels:** Global Python has both `opencv-python==5.0.0.93` and `opencv-contrib-python==5.0.0.93`, conflicting with SRS Section 26.1's single-wheel rule. Left untouched per instructions.
3. **Windows NTFS ACLs:** `apply_owner_only_permissions()` enforces `0700`/`0600` on POSIX, while on Windows it returns `os_default_non_posix` rather than running `icacls` per file.
4. **In-memory state:** Sessions, jobs, rate-limit buckets, and concurrency counters are single-process and non-durable across restarts.
5. **Pre-existing `StarletteDeprecationWarning`:** Retained from Phase 2 (`starlette==1.10.0` with pinned `httpx==0.29.0`).
6. **Direct `pytest` invocation:** Running `backend\.venv\Scripts\pytest.exe` without `python -m pytest` fails collection because `pytest.ini` does not set `pythonpath = .` (unchanged from Phase 2).
7. **HTTP request timeout middleware:** `request_timeout_seconds` is validated in `Settings` but not yet wired as a global request timeout wrapper (job timeouts are fully enforced).
8. **Static token auth boundary:** Remote mode uses constant-time comparison against configured `SecretStr` tokens; production IdP/JWT/OAuth/TLS termination remains deployment work.
9. **Vulnerability scanner:** `pip-audit` / `npm audit` were not executed in this stage.

---

## 15. Unimplemented Requirements and Reasons

Explicitly excluded from Phase 4 Stage 3:

- Document detection algorithms (`API-08`, Classical/DL/Hybrid engines)
- Perspective warp, scanning, enhancement, manual corners (`API-09`–`API-11`)
- Quality assessment, document classification, OCR integration (`API-12`–`API-15`)
- Batch submission/status/cancel, page management, export/download (`API-16`–`API-21`)
- Model registry, system devices endpoint, Model Laboratory (`API-22`–`API-24`)
- Model activation and rollback (`API-27`)
- Deep-learning/PyTorch/CUDA dependencies (`SEC-14`, `SEC-15`)
- Training workflows, dataset benchmarking, full production deployment hardening
- Full closure of `F174`, `F175`, and `F176` (only Phase 4 foundation controls implemented)

---

## 16. Evidence Supporting Each Completion Claim

- **Backend core & config:** `backend/app/core/config.py`, `errors.py`, `logging.py`, `storage.py`, `models/schemas.py`, verified by 15 tests across `test_config_and_errors.py` and `test_sessions_and_storage.py`.
- **Upload & application security:** `backend/app/core/security.py`, `subprocess_runner.py`, `services/upload_validator.py`, verified by 9 tests in `test_uploads_and_security.py` plus live HTTP checks (`400 invalid_host`, `403 invalid_origin`, `415 invalid_image_signature`).
- **Health, readiness & background workers:** `backend/app/api/health.py`, `jobs.py`, `services/readiness.py`, `job_manager.py`, verified by 8 tests in `test_jobs_and_readiness.py`, 3 tests in `test_health.py`, and live HTTP checks (`200 /health` in `3.24 ms`, `503 /ready`, `403 operator_access_disabled`).
- **Code quality & dependency consistency:** `ruff check .` (0 errors), `ruff format --check app tests` (24/24 formatted), `pip check` (0 broken requirements), frontend `npm test` (2/2 passed).

---

## 17. Final Phase 4 Readiness Assessment

| Area | Status | Summary |
|---|---|---|
| Core API, Config, Error Handling & Storage | `PASS` | Modular, typed, tested, zero bloat. |
| Ephemeral Sessions & Ownership Boundary | `PASS` | UUIDv4, sliding/hard TTL, isolation, remote 401/403 verified. |
| Upload Validation & App Security Controls | `PASS` | Streaming cap, magic bytes, bomb cap, EXIF strip, Host/Origin/CSRF/CORS/rate/log redaction verified. |
| Windows NTFS ACL Hardening (`SEC-03`) | `PARTIAL` | POSIX `0700`/`0600` enforced; Windows uses OS default ACLs pending deployment hardening. |
| Background Worker Queue (`F172`, `API-25/26`) | `PASS` | Bounded in-memory queue, lifecycle, cancel, timeout, cleanup, fail-closed operator routes verified. |
| Readiness Probe (`API-02`, `F173`) | `PARTIAL` | Probe logic verified for both `200` and `503`; live `.venv` returns `503` until Tier 2 `cv2`/`numpy` are installed in `.venv`. |
| Regression & Lint Verification | `PASS` | 35/35 backend tests, 2/2 frontend tests, Ruff clean, `pip check` clean. |

**Recommendation:** Phase 4 Stage 3 backend foundation is **ready to serve as the platform for Phase 5+ (Frontend Integration) and Phase 6+ (Classical CV / Domain API implementation)**, with the explicit prerequisite that Tier 2 CV packages (single verified OpenCV wheel + NumPy) be installed into `backend\.venv` before expecting `GET /api/v1/ready` to return `200`, and that `SEC-03` Windows ACLs, `SEC-12` production IdP/TLS, and `F174`/`F175`/`F176` deployment hardening be completed prior to any non-localhost exposure.
