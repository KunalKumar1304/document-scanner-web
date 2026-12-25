# Document Scanner App V2 — Phase 4 Stage 5 Test Evidence

**Date:** 2026-12-25  
**Environment:** Windows (win32), Python `3.13.15` (`backend\.venv\Scripts\python.exe`), `pytest 9.2.0`, `ruff 0.17.8`, `fastapi 0.168.1`, `uvicorn 0.58.0`, `pydantic 2.14.4`, `pydantic-settings 2.16.4`, `pillow 12.3.0`, `python-multipart 0.0.32`, `starlette 1.10.0`, `httpx 0.29.0`.  
**Node / Frontend:** `v24.15.0` / `npm 11.12.1` *(Stage A read-only audit only; frontend not modified)*.

---

## 1. Post-Review Corrective Pass — Verification Commands & Outcomes

### 1.1 Initial Post-Review Run (Caught Test Fixture & Lint Items)
Command:
```powershell
Set-Location "d:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2\backend"
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check app tests
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -v
```
Observed results:
- `ruff check .`: 6 minor items (4× `E501`, 1× `I001`, 1× unused `F401`).
- `ruff format --check app tests`: 1 file would be reformatted (`app/core/subprocess_runner.py`).
- `pip check`: `No broken requirements found.` (`exit 0`).
- `pytest -v` (Run 1): hung in `test_file_response_releases_lease_on_send_failure_and_cancel[RuntimeError]` because test fixture `_receive()` returned immediately in a loop instead of awaiting disconnect (Starlette's `anyio` task group loops on `receive()`). Task killed cleanly.
- `pytest -v` (Run 2, after fixing `_receive()` and Ruff items): **70 passed, 1 failed, 0 skipped, 1 warning in 9.23s**.
  - Single failure: `test_file_response_releases_lease_on_send_failure_and_cancel[CancelledError]` (`DID NOT RAISE CancelledError`) because Starlette's `anyio.create_task_group()` absorbs `CancelledError` raised by a child task inside `send()`. Test updated to assert `releases == 1` on inner `send()` cancellation **and** add an outer `task.cancel()` assertion verifying `CancelledError` propagates and `releases_outer == 1`.

### 1.2 Final Post-Review Run (All Green)
Command:
```powershell
Set-Location "d:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2\backend"
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check app tests
.\.venv\Scripts\python.exe -m pytest -v
```
Observed results (`exit 0`):
- `ruff check .`: **`All checks passed!`** (`0` errors).
- `ruff format --check app tests`: **`26 files already formatted`**.
- `pytest -v`: **`71 passed, 0 failed, 0 skipped, 1 warning in 9.08s`**.
  - Pre-existing warning: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.` (retained from Phase 2 pinned deps).
- `python -m pip check`: **`No broken requirements found.`** (`exit 0`, verified cleanly with zero dependency edits).

---

## 2. Test Suite Breakdown (71 / 71 Passed)

| Test File | Passed | Key Coverage & Verification Label |
|---|---:|---|
| `tests/test_health.py` | 3 | Phase 2 regression (`/`, `/api/v1/health`, `/openapi.json`) — `AUTOMATED TEST VERIFIED` |
| `tests/test_config_and_errors.py` | 9 | Remote defaults & docs off (`F4-08`), origin/userinfo rejection, privacy guard, sanitized errors (`F4-18`), recursive/cycle/object redaction + `/app/` & `/srv/` scrub preserving `/api/v1/health` (`F4-07`, `F4-18` E4) — `AUTOMATED TEST VERIFIED` |
| `tests/test_sessions_and_storage.py` | 9 | Path confinement, atomic write, **live Windows NTFS ACL hardening removing Users Allow + Guests Deny without `/reset`, checking `FILE_ALL_ACCESS` (`0x1f01ff`) and `(OI)(CI)` (`0x3`), plus individual file (`is_dir=False`)** (`LIVE VERIFIED`), exotic ACE/mask/flags/no-`/reset` unit tests (`MOCK VERIFIED`), POSIX/failure/unsupported (`MOCK VERIFIED`), session lifecycle/TTL/capacity/remote ownership (`AUTOMATED TEST VERIFIED`) |
| `tests/test_subprocess_runner.py` | 16 | Normal/non-zero exit, simultaneous large stdout/stderr, output-limit `502` vs timeout `504`, async wrapper & stdin, allowlist/traversal/null/spaces, startup `503` (Windows `CreateProcessW`), **live Windows grandchild timeout & output-limit kill** (`LIVE VERIFIED`), **4× Job Object fault injection (`CreateJobObjectW`, `SetInformationJobObject`, `AssignProcessToJobObject`, `ResumeThread`)** (`MOCK VERIFIED`), simultaneous timeout+overflow race, `/remove:g` & `/remove:d` SID validation, env allowlist |
| `tests/test_uploads_and_security.py` | 11 | Valid uploads, EXIF normalize & strip, disguised signatures, malformed/traversal filename, byte/dim/bomb limits, Host/IPv6/trailing-dot/Origin/Referer/CSRF + headers on errors, strict rate-limiter cap + shared overflow bucket (`F4-06`), untrusted XFF ignored, **trusted-proxy right-to-left `X-Forwarded-For` + multi-hop + invalid IP fallback (E3)**, concurrency `503` & log redaction — `AUTOMATED TEST VERIFIED` |
| `tests/test_jobs_and_readiness.py` | 9 | 6 capability states & `importable != operational`, probe exception isolation, `torch`/`cuda`/`tesseract` non-false-positive, job lifecycle, result withholding, cancel/timeout/fail/cleanup, fail-closed operator routes, restart-loss — `AUTOMATED TEST VERIFIED` |
| `tests/test_concurrency_and_isolation.py` | 14 | Artifact confinement, coordinated session close & active op blocking, slow validation thread HTTP `504` retaining lease (`TestClient` + monkeypatch — `AUTOMATED TEST VERIFIED`), terminal job pruning, same-role SHA-256 & principal isolation, no global Pillow mutation, separated remote cookie auth, concurrent idempotent close, **`_LeaseReleasingFileResponse` send error / inner & outer cancel / background error / disconnect-then-delete (Group A)**, **upload cancel during `atomic_write_bytes` holding lease until exit (Group B)**, **concurrent `create_session` respecting capacity outside lock (Group E1)**, **cookie mode rejecting Bearer-only header (Group E2)** |

---

## 3. Live Windows Probes (`LIVE VERIFIED`, Zero Mocks)

Executed directly via `backend\.venv\Scripts\python.exe` inside a `tempfile.TemporaryDirectory` (cleaned automatically on exit):

| Probe | Observed Output | Result |
|---|---|---|
| Grandchild timeout (`timeout_seconds=0.5`, grandchild `sleep(30)`) | `error=(504, 'subprocess_timeout'), elapsed_s=0.515, gc_pid=27300, gc_alive_after=False` (checked via `tasklist /FI "PID eq 27300" /NH`) | `PASS` |
| Grandchild output overflow (`max_output_bytes=65536`, grandchild stdout flood) | `error=(502, 'subprocess_output_limit_exceeded'), elapsed_s=0.096, gc_pid=24704, gc_alive_after=False` | `PASS` |
| Pre-polluted Windows ACL dir (`Users:(OI)(CI)R` Allow + `Guests:(OI)(CI)W` Deny, no `/reset`) | `before_protected=False, before_ace_count=5` → `mode='windows_acl_verified', after_protected=True, verified=True, exact_match=True, all_full_access=True, all_oi_ci=True, after_aces=[(0,'0x3','0x1f01ff','S-1-5-32-544'), (0,'0x3','0x1f01ff','S-1-5-18'), (0,'0x3','0x1f01ff','S-1-5-21-2942924234-3687021163-100442857-1001')]` | `PASS` |

---

## 4. Live Uvicorn HTTP Regression (`LIVE VERIFIED`)

Started `python -m uvicorn app.main:app --host 127.0.0.1 --port <ephemeral>` with isolated `SCANNER_TEMP_STORAGE_ROOT` and exercised via `httpx`:

| Check | HTTP Status | Observed Output |
|---|---:|---|
| `GET /` | `200` | Root response OK |
| `GET /api/v1/health` | `200` | Liveness OK |
| `GET /api/v1/ready` | `503` | `not_ready` (accurate: Tier 2 `cv2`/`numpy` absent) |
| `GET /api/v1/health` (`Host: evil.example.com`) | `400` | `X-Request-ID` present, `X-Content-Type-Options: nosniff` |
| `POST /api/v1/sessions` (`Origin: https://evil.example.com`) | `403` | Rejected |
| `POST /api/v1/sessions` | `201` | Live dir DACL: `protected=True, verified=True, aces=[(0,'0x3','0x1f01ff','S-1-5-32-544'), (0,'0x3','0x1f01ff','S-1-5-18'), (0,'0x3','0x1f01ff','S-1-5-21-2942924234-3687021163-100442857-1001')]` |
| `POST /api/v1/sessions/{sid}/images` (valid PNG) | `201` | Uploaded |
| `GET /api/v1/sessions/{sid}/images/{iid}` | `200` | `Cache-Control: no-store` |
| `DELETE /api/v1/sessions/{sid}/images/{iid}` | `200` | Deleted |
| `DELETE /api/v1/sessions/{sid}` | `200` | `deleted=True`, `dir_exists=False` |

Uvicorn terminated cleanly and temporary directory purged.

---

## 5. Historical Stage B Run Note

Prior to the post-review corrective pass, Stage B passed `56/56` tests (`ruff check .`, `ruff format --check app tests`, and `pip check` green). Note: the Stage B report previously described `F4-09`'s slow monkeypatched validation thread test as *"verified live"*; it is accurately classified here as `AUTOMATED TEST VERIFIED` (`TestClient` + monkeypatch).

---

## 6. Tests / Audits Not Performed and Reasons

| Check | Label | Reason |
|---|---|---|
| Python CVE vulnerability scan (`pip-audit` / `safety`) | `NOT VERIFIED` | Tools are not installed in `backend\.venv`; installation prohibited without approval. |
| Frontend `npm audit --json` (read-only, Stage A) | `AUTOMATED TEST VERIFIED` | `0` vulnerabilities across all severities; frontend not modified. |
| Live POSIX `chmod 0700/0600` & `os.killpg` execution | `NOT VERIFIED` | Host OS is Windows; POSIX branches verified via mock/code inspection only. |
| Live CUDA / PyTorch / Tesseract probes | `NOT VERIFIED` | Out of scope for Phase 4; packages intentionally not installed. |
| Live Classical CV `operational` probe in `backend\.venv` | `NOT VERIFIED` | Tier 2 `cv2`/`numpy` absent from `backend\.venv`. |
| Windows nested-job disallowed host scenario | `MOCK VERIFIED` | Tested via `_FaultyK32` fault injection (`AssignProcessToJobObject` returning `0`); modern Windows 8+ permits nested jobs. |
