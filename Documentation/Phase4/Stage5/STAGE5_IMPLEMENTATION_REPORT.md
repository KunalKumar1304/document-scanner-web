# Document Scanner App V2 — Phase 4 Stage 5 Implementation Report

**Phase / Stage:** Phase 4 — Stage 5: Backend Security, Reliability & Compliance Corrections (Stage B + Post-Review Corrections)  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.4.docx` (unchanged)  
**Authoritative Plans:** `Documentation/Phase4/Stage5/STAGE5_CORRECTION_PLAN.md` (Stage B, approved 2026-12-25) and `Documentation/Phase4/Stage5/STAGE5_REVIEW_CORRECTION_PLAN.md` (post-review corrections, approved 2026-12-25)  
**Prior Audit Report:** `Documentation/Phase4/Stage5/STAGE5_INDEPENDENT_REVIEW_REPORT.md` (`RETURN FOR CORRECTIONS`, preserved unmodified)  
**Date:** 2026-12-25  
**Implementation Status:** `CLOSED — Approved by Formal Closure Review (2026-12-25)` *(See `Documentation/Phase4/Stage5/STAGE5_CLOSURE_REVIEW_REPORT.md`.)*

---

## 1. Executive Summary

All approved corrections across **Groups A–F** of `STAGE5_REVIEW_CORRECTION_PLAN.md` (addressing every `FAIL`, `PARTIAL`, and additional finding from `STAGE5_INDEPENDENT_REVIEW_REPORT.md`) have been implemented inside the existing FastAPI modular-monolith architecture (`backend/app/services/job_manager.py` remains in place). Zero dependencies were installed, upgraded, or removed. No datasets, archives, frontend files, or Git state were modified.

**Key verification headline (post-review corrective pass):**
- Backend `python -m pytest -v`: **71 passed, 0 failed, 0 skipped** (`9.08s`, 1 pre-existing `StarletteDeprecationWarning` from Phase 2 `httpx` fallback).
- `ruff check .`: **All checks passed!** (`0` errors).
- `ruff format --check app tests`: **26 files already formatted**.
- `python -m pip check`: **No broken requirements found.**
- **LIVE VERIFIED** Windows Job Object process-tree termination:
  - Grandchild timeout (`timeout_seconds=0.5`): `504 subprocess_timeout`, elapsed **`0.515s`** (previously ~39s), grandchild PID `27300` terminated (`gc_alive_after=False`).
  - Grandchild output overflow (`max_output_bytes=65536`): `502 subprocess_output_limit_exceeded`, elapsed **`0.096s`**, grandchild PID `24704` terminated (`gc_alive_after=False`).
- **LIVE VERIFIED** Windows NTFS ACL hardening (no `/reset` window): pre-polluted directory (`Users` Allow + `Guests` Deny, `before_protected=False`, `before_ace_count=5`) hardened to `protected=True`, Allow-only (`ace_type=0`), exact 3 SIDs, `FILE_ALL_ACCESS` (`0x1f01ff`), and `(OI)(CI)` (`0x3`).
- **LIVE VERIFIED** Uvicorn HTTP regression: `/` `200`, `/api/v1/health` `200`, `/api/v1/ready` `503` (accurate — Tier 2 `cv2`/`numpy` absent), bad `Host` `400` + `nosniff` + `X-Request-ID`, bad `Origin` `403`, session `201` (live DACL verified with `0x3` and `0x1f01ff`), upload `201`, get `200` (`Cache-Control: no-store`), delete image `200`, delete session `200` (`deleted=True`, `dir_exists=False`).

---

## 2. Files Created, Modified, and Deleted

### Post-Review Corrective Pass — Modified Source Files (7)
- `backend/app/api/sessions.py` *(Groups A, B — `_LeaseReleasingFileResponse`, `_run_thread_holding_lease`)*
- `backend/app/core/subprocess_runner.py` *(Groups C, D — 7-step Win32 Job Object suspended creation via stdlib `ctypes`, `_WindowsContainedProcess`, `_validate_icacls_args` `/remove:g` & `/remove:d`)*
- `backend/app/core/storage.py` *(Group D — `inspect_windows_dacl_detailed`, `ace_type` guard before SID conversion, `ACCESS_MASK` & `(OI)(CI)` verification, removed `/reset` exposure window)*
- `backend/app/services/session_manager.py` *(Group E1 — ACL/I/O moved outside `self._lock` via `asyncio.to_thread`, non-blocking `remove_tree_safe` in `acquire_operation`, `get_session`, `finalize_session_delete`, `reap_expired`, `cleanup_all`)*
- `backend/app/services/job_manager.py` *(Group E1 — explicit `submit_job()` docstring contract requiring `SessionManager.use_session()`)*
- `backend/app/core/security.py` *(Groups E2, E3 — reject Bearer auth in `auth_mode="cookie"`, right-to-left IP-validated `X-Forwarded-For` parsing for `trusted_proxies`)*
- `backend/app/core/logging.py` *(Group E4 — added `app|srv` to `_POSIX_SENSITIVE_PATH_RE`)*

### Post-Review Corrective Pass — Modified Test Files (5)
- `backend/tests/test_concurrency_and_isolation.py` *(Groups A, B, E1, E2)*
- `backend/tests/test_subprocess_runner.py` *(Groups C, D)*
- `backend/tests/test_sessions_and_storage.py` *(Group D)*
- `backend/tests/test_uploads_and_security.py` *(Group E3)*
- `backend/tests/test_config_and_errors.py` *(Group E4)*

*(Combined with Stage B, 14 source files were modified, 2 test files were created, and 4 pre-existing test files were modified. Full Stage B file inventory remains preserved in historical audit artifacts.)*

### Updated Deliverables (3)
- `Documentation/Phase4/Stage5/STAGE5_IMPLEMENTATION_REPORT.md` *(this file)*
- `Documentation/Phase4/Stage5/STAGE5_REQUIREMENT_TRACEABILITY.csv`
- `Documentation/Phase4/Stage5/STAGE5_TEST_EVIDENCE.md`

### Preserved Historical Artifacts (Unmodified)
- `Documentation/Phase4/Stage5/STAGE5_CORRECTION_PLAN.md`
- `Documentation/Phase4/Stage5/STAGE5_INDEPENDENT_REVIEW_REPORT.md`
- `Documentation/Phase4/Stage5/STAGE5_REVIEW_CORRECTION_PLAN.md`

### Unchanged & Protected
- `backend/requirements.txt`, `backend/requirements-dev.txt`, `backend/pyproject.toml`, `backend/pytest.ini`
- All frontend files, datasets, evaluation code, archives, SRS v1.4, and Git state.
- **Deleted files:** None.

---

## 3. Finding-by-Finding Implementation Summary (`F4-01`–`F4-20`)

| ID | Summary of Correction | Verification Label | Status | Remaining Limitation / Note |
|---|---|---|---|---|
| **F4-01** | Replaced `proc.communicate()` with bounded `16 KB` daemon reader threads + stdin writer thread (`502 subprocess_output_limit_exceeded`, `504 subprocess_timeout`, `503 subprocess_start_failed`). **Post-review fix (Group C):** On Windows, replaced `subprocess.Popen` with stdlib `ctypes` **7-step Job Object suspended creation**: `CreateJobObjectW` → `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` → `CreateProcessW(CREATE_SUSPENDED)` → `AssignProcessToJobObject` → `ResumeThread` → `TerminateJobObject` (locked once before close) → `CloseHandle` across all success/failure paths. Assignment/resume failures terminate suspended process and fail closed without resuming. | `LIVE VERIFIED` + `AUTOMATED TEST VERIFIED` + `MOCK VERIFIED` *(fault injection)* | `PASS` | Modern Windows 8+ supports nested jobs by default; restricted hosts disallowing assignment fail closed explicitly. POSIX `killpg` path not executed on Windows. `<= max_output_bytes + 32 KB` chunk-read overshoot note retained. |
| **F4-02** | `ExecutableSpec` + strict canonical resolution (`Path.resolve(strict=True)`) + per-executable validators (`whoami.exe`, `icacls.exe` only; `shell=False`; spaces supported). **Post-review fix (Group D):** Extended `_validate_icacls_args()` to permit `/remove:g *<SID>` and `/remove:d *<SID>` strictly with SID validation. | `LIVE VERIFIED` + `AUTOMATED TEST VERIFIED` | `PASS` | OCR `tesseract` intentionally omitted until OCR integration begins. |
| **F4-03** | Explicit `allowed_workspace` on `JobContext`; `_validate_artifact_in_workspace()` rejects missing workspace, symlinks, `..` traversal, root, and directories; `_cleanup_artifacts()` re-validates before unlinking and logs error type only. | `AUTOMATED TEST VERIFIED` | `PASS` | Symlink escape check executes only when OS permissions allow creating symlinks. |
| **F4-04** | Atomic `state=closing`, `active_ops`, `ops_drained` lifecycle; `409 session_cleanup_pending` never deletes prematurely. **Post-review fixes (Groups A, B, E1):** (1) Replaced `FileResponse(..., background=...)` with `_LeaseReleasingFileResponse` guaranteeing idempotent lease release inside `try/finally` on success, disconnect, send failure, outer cancellation, and background-task failure; (2) Extracted shared `_run_thread_holding_lease()` shielding **both** `validate_and_normalize_image` and `atomic_write_bytes` across `TimeoutError` and `CancelledError`; (3) Moved workspace provisioning/ACL calls and `remove_tree_safe()` outside `SessionManager._lock` via `asyncio.to_thread()` and documented `JobManager.submit_job()` lease contract. | `LIVE VERIFIED` *(HTTP GET/DELETE)* + `AUTOMATED TEST VERIFIED` *(ASGI disconnect, cancel, concurrent create)* | `PASS` | Grace timeout leaves session in `closing` until active operations exit and caller retries (by design). |
| **F4-05** | Deterministic Windows NTFS ACL hardening via `whoami.exe` + `icacls.exe` (`{USER_SID, S-1-5-18, S-1-5-32-544}`), fail-closed `503 StoragePermissionError`. **Post-review fix (Group D):** (1) Eliminated `/reset` exposure window by running `/inheritance:r /grant:r ...` first and explicitly removing unexpected Allow/Deny SIDs via `/remove:g` / `/remove:d`; (2) Added `inspect_windows_dacl_detailed()` validating `header.AceType in (0, 1)` **before** reading Mask/SID offsets; (3) Verified `FILE_ALL_ACCESS` (`0x1F01FF`) on files/dirs and `(OI)(CI)` (`0x03`) flags on directories. | `LIVE VERIFIED` *(pre-polluted dir + file + live Uvicorn session dir)* + `MOCK VERIFIED` *(POSIX, exotic ACE, mask/flag checks)* | `PASS` | POSIX `chmod 0700/0600` remains mock-only on this Windows host (`NOT VERIFIED` on live POSIX). |
| **F4-06** | Bounded `rate_limit_max_buckets` + separate single shared `_overflow_bucket` (`total <= max_buckets + 1`) with conservative limit. **Post-review fix (Group E3):** `_resolve_client_key()` now walks `X-Forwarded-For` right-to-left skipping trusted hops and validating entries via `ipaddress.ip_address()`. | `AUTOMATED TEST VERIFIED` | `PASS` | Per-process in-memory limiter (not distributed across multiple server instances). |
| **F4-07** | Recursive `_sanitize_value()` (depth limit `8`, cycle guard, sets/tuples/lists/bytes/memoryview, `[REDACTED_OBJECT:<Type>]`, expanded sensitive keys). | `AUTOMATED TEST VERIFIED` | `PASS` | None for tested container types. |
| **F4-08** | `allow_remote_docs: bool = False`, `enable_docs: bool | None = None`; localhost defaults `True`, remote defaults `False`, unapproved remote opt-in fails startup. | `AUTOMATED TEST VERIFIED` + `LIVE VERIFIED` *(localhost default)* | `PASS` | None. |
| **F4-09** | No blanket `asyncio.wait_for(call_next)` in `SecurityMiddleware`. Independent deadlines: `run_with_deadline()` on `GET /ready`, `upload_read_timeout_seconds`, `_run_thread_holding_lease()` keeping session lease alive on both `504` validation timeout and `CancelledError` mid-write. *(Correction to prior Stage B wording: slow validation thread test is `AUTOMATED TEST VERIFIED` via `TestClient` + monkeypatch, not live Uvicorn.)* | `AUTOMATED TEST VERIFIED` | `PASS` | Slowloris socket-level timeouts remain ASGI/reverse-proxy responsibility. |
| **F4-10** | `ALLOWED_EXTRA_ENV_KEYS` allowlist + value sanitization + numeric thread-limit validation; `SCANNER_*` secrets never forwarded. | `AUTOMATED TEST VERIFIED` | `PASS` | None. |
| **F4-11 / F4-12** | `CapabilityState` (`installed`, `importable`, `operational`, `uninitialized`, `unavailable`, `failed`), minimal in-memory CV sanity check, `torch=installed`, `cuda=uninitialized`, `tesseract=installed`, isolated probe exceptions. | `AUTOMATED TEST VERIFIED` + `LIVE VERIFIED` *(`/ready` returns `503` accurately)* | `PARTIAL` | Tier 2 `cv2`/`numpy` remain absent from `backend\.venv`; no GPU/CUDA/PyTorch/Tesseract runtime verification. |
| **F4-13** | Periodic `_reaper_loop` inside `JobManager` pruning expired terminal jobs only. | `AUTOMATED TEST VERIFIED` | `PASS` | In-memory queue lost on process restart (documented). |
| **F4-14** | Cooperative asyncio cancellation limit explicitly documented; external binaries use killable subprocess isolation; no speculative `ProcessPoolExecutor`. | `AUTOMATED TEST VERIFIED` *(subprocess)* | `PARTIAL` | Blocking in-process C/CV/CUDA calls cannot be instantaneously cancelled via asyncio. |
| **F4-15** | Full 64-char SHA-256 subject digest for list tokens + explicit `api_principal_tokens` / `cookie_principal_tokens` + duplicate cross-role token rejection at startup. | `AUTOMATED TEST VERIFIED` | `PASS` | `api_principal_tokens` maps one token per principal (no dual-token zero-downtime rotation list). |
| **F4-16** | Concurrent lifecycle tests covering active op blocking delete, upload thread timeout & cancel during write, concurrent idempotent close, concurrent session create capacity outside lock, and concurrent rate-limit overflow. | `AUTOMATED TEST VERIFIED` | `PASS` | None for tested race paths. |
| **F4-17** | Removed global `Image.MAX_IMAGE_PIXELS` overwrites; per-app header pixel check before `img.load()`. | `AUTOMATED TEST VERIFIED` | `PASS` | None. |
| **F4-18** | Sanitized `AppError.details`/messages, scrubbed `RequestValidationError`, generic 5xx responses, security headers on errors. **Post-review fix (Group E4):** Added `app|srv` to `_POSIX_SENSITIVE_PATH_RE` (preserving `/api/v1/...`). | `AUTOMATED TEST VERIFIED` | `PASS` | None. |
| **F4-19** | Separated cookie vs bearer pools, remote cookie startup validation (`Secure`, `HttpOnly`, non-empty creds), CSRF checks, cookie option builders. **Post-review fix (Group E2):** `resolve_principal()` now ignores `Authorization: Bearer` completely when `auth_mode="cookie"`. | `AUTOMATED TEST VERIFIED` | `PASS` | Future login endpoint must consume `build_auth_cookie_options`/`build_csrf_cookie_options`. |
| **F4-20** | Documented 6 direct + 3 dev pinned deps vs 23 transitive deps; `pip check` clean; Stage A read-only frontend `npm audit --json` = `0` vulnerabilities. | `NOT VERIFIED` *(Python CVE scan)* | `NOT VERIFIED` | `pip-audit`/`safety` are not installed; installation prohibited without approval. |

---

## 4. Deviations & Unresolved Limitations

1. **`F4-20` (`NOT VERIFIED`):** `pip-audit`/`safety` are not installed in `backend\.venv`; Python CVE scanning remains unverified.
2. **`F4-11` / `F4-12` (`PARTIAL`):** Tier 2 `cv2`/`numpy` remain absent from `backend\.venv`, so live `GET /api/v1/ready` honestly returns `503` `not_ready` (`classical_cv.state="unavailable"`). `storage` retains boolean `storage_ok` / `checks.storage` for SRS API-02 compatibility. No GPU/CUDA/PyTorch/Tesseract runtime verification.
3. **`F4-14` (`PARTIAL`):** Cooperative asyncio cancellation cannot instantaneously preempt blocking in-process C/CV/CUDA extensions.
4. **POSIX permissions & `killpg` (`NOT VERIFIED` live):** Host OS is Windows; POSIX `chmod 0700/0600` and `os.killpg` remain unverified on live POSIX.
5. **Windows Job Object host restriction note:** Modern Windows 8+ supports nested Job Objects by default; if run on an older/restricted host disallowing `AssignProcessToJobObject`, the implementation terminates the suspended process and fails closed with `503 subprocess_job_assign_failed` rather than resuming uncontained.
6. **`F4-15` operational note:** `api_principal_tokens` stores one token per principal (no zero-downtime dual-token rotation).
7. **Pre-existing `StarletteDeprecationWarning`:** Retained from Phase 2 (`starlette==1.10.0` + pinned `httpx==0.29.0`).
8. **In-memory single-process state:** Sessions, jobs, rate-limit buckets, and concurrency counters are non-durable across restarts.
9. **No Stage 4 report file on disk:** `Documentation/Phase4/` contains only `Stage3/` and `Stage5/`.

---

## 5. Dependency Changes

**None.** No packages were installed, upgraded, or removed. `backend/requirements.txt` and `backend/requirements-dev.txt` are unchanged. `python -m pip check` returned `No broken requirements found.`

---

## 6. Verification Summary

| Check | Label | Result |
|---|---|---|
| `ruff check .` | `AUTOMATED TEST VERIFIED` | `PASS` (`All checks passed!`) |
| `ruff format --check app tests` | `AUTOMATED TEST VERIFIED` | `PASS` (`26 files already formatted`) |
| `python -m pytest -v` | `AUTOMATED TEST VERIFIED` | `PASS` (**71 passed, 0 failed, 0 skipped**, 1 pre-existing warning, `9.08s`) |
| `python -m pip check` | `AUTOMATED TEST VERIFIED` | `PASS` (`No broken requirements found.`) |
| Windows grandchild timeout probe (`0.5s`) | `LIVE VERIFIED` | `PASS` (`504 subprocess_timeout`, `0.515s`, PID `27300` dead) |
| Windows grandchild output-overflow probe (`64 KB`) | `LIVE VERIFIED` | `PASS` (`502 subprocess_output_limit_exceeded`, `0.096s`, PID `24704` dead) |
| Windows Job Object fault-injection (Steps 1–5) | `MOCK VERIFIED` | `PASS` (4/4 parametrized cases fail closed, no `ResumeThread` on assign failure, handles closed) |
| Windows ACL hardening (pre-polluted Allow + Deny, no `/reset`) | `LIVE VERIFIED` | `PASS` (`protected=True`, `ace_type=0`, exact 3 SIDs, `0x1f01ff`, `0x3`) |
| Uvicorn HTTP regression (ephemeral localhost port) | `LIVE VERIFIED` | `PASS` (`/` `200`, `/health` `200`, `/ready` `503`, bad Host `400`+`nosniff`, bad Origin `403`, session DACL verified, upload/get/delete `200/201`, `dir_exists=False`) |
| Python CVE scan (`F4-20`) | `NOT VERIFIED` | `pip-audit`/`safety` not installed |
| Frontend `npm audit --json` (read-only, Stage A) | `AUTOMATED TEST VERIFIED` | `PASS` (`0` vulnerabilities) |

**Phase 4 Stage 5 is formally `CLOSED` (`APPROVED — STAGE 5 CLOSED`).** See [STAGE5_CLOSURE_REVIEW_REPORT.md](file:///d:/MCA/3rd/Projects/Project1_CV/Document%20Scanner%20App%20V2/Documentation/Phase4/Stage5/STAGE5_CLOSURE_REVIEW_REPORT.md) for the complete closure record, four accepted low-severity residual observations, residual `%TEMP%` follow-up, and retained environmental limitations.
