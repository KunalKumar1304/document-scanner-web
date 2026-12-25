# Document Scanner App V2 — Phase 4 Stage 5 Correction Plan (Revised Stage A)

**Status:** `APPROVED — Stage B Implementation Authorized`  
**Phase / Stage:** Phase 4 — Stage 5: Backend Security, Reliability & Compliance Corrections  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.4.docx` (unchanged)  
**Project Root:** `D:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2`  
**Date:** 2026-12-25  
**Scope Gate:** No source code, tests, configuration, or dependency files have been modified during Stage A.

---

## 1. Stage 4 Baseline Note & Tooling Findings

- **Stage 4 artifacts on disk:** `Documentation/Phase4/` currently contains only `Stage3/STAGE3_IMPLEMENTATION_REPORT.md`; no separate Stage 4 audit report file is present in the workspace. Every finding (`F4-01`–`F4-20`) was independently verified directly against the actual backend source code and runtime environment.
- **Installed backend environment (`backend\.venv`):** 29 pinned packages (`fastapi==0.168.1`, `uvicorn==0.58.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.4`, `python-multipart==0.0.32`, `pillow==12.3.0`, `starlette==1.10.0`, `httpx==0.29.0`, `pytest==9.2.0`, `ruff==0.17.8`, etc.).
- **Audit / OS tooling (read-only check):**
  - `icacls.exe`: Available (`C:\Windows\system32\icacls.exe`).
  - `whoami /user /fo csv /nh`: Available and returns locale-independent Windows user SID.
  - `pip-audit`, `safety`, `bandit`: **Not installed** in `backend\.venv` or PATH (no packages installed).
  - Frontend `npm audit --json` (read-only): `{"info": 0, "low": 0, "moderate": 0, "high": 0, "critical": 0, "total": 0}`.
- **Architecture preservation:** Keep `backend/app/services/job_manager.py` in its current location. No `app/workers/` migration, no Redis/Celery/RabbitMQ, no database, no PyTorch/CUDA, no extra OpenCV distribution, no Git operations.

---

## 2. Final Approved Technical Decisions (Incorporating All Review Adjustments)

| Decision Area | Final Technical Decision |
|---|---|
| **`F4-01` Output-limit error** | Return HTTP **`502 Bad Gateway`** with `code="subprocess_output_limit_exceeded"` (distinct from `504` timeout). |
| **`F4-05` Windows ACLs** | Use native `C:\Windows\System32\whoami.exe` (SID resolution) and `C:\Windows\System32\icacls.exe` (SID-based ACLs: current user, `SYSTEM`, `Administrators`), **verify** resulting ACLs explicitly, and **fail closed** (`503 StoragePermissionError`) if hardening fails. |
| **`F4-06` Rate limiter overflow** | Strict memory bound (`rate_limit_max_buckets`, default `10_000`). Tracked clients keep dedicated buckets. When full after pruning expired entries, new untracked clients route into a single **bounded shared overflow bucket** (`__overflow__`) with a conservative limit (`rate_limit_overflow_requests`, defaulting to `max(1, rate_limit_requests // 4)`). Never trust forwarded IP headers without explicit `trusted_proxies`. |
| **`F4-08` Remote API docs** | Disable `/docs`, `/redoc`, and `/openapi.json` by default when `deployment_mode="remote"`. Require explicit `allow_remote_docs=True` **and** `enable_docs=True` to opt in. Keep localhost convenient (`enable_docs=True` default in localhost mode). |
| **`F4-09` Request timeouts** | **Do NOT** wrap `call_next(request)` in a blanket `asyncio.wait_for()` inside `SecurityMiddleware`. Keep **HTTP handler deadlines**, **streaming upload limits/read deadlines**, **background worker job timeouts**, and **subprocess timeouts** strictly independent. A client disconnect or HTTP timeout must **never** cancel an already accepted (`202`) background job. |
| **`F4-11`/`F4-12` Capability states** | Explicitly distinguish all 6 states: `installed`, `importable`, `operational`, `uninitialized`, `unavailable`, `failed`. |
| **`F4-15` Distinct user identities** | Support explicit credential-to-principal mappings (`api_principal_tokens` / `cookie_principal_tokens`) for stable user IDs across token rotation, AND use the **full 64-character SHA-256 hex digest** (no truncation) for unmapped list tokens. Reject duplicate tokens shared across different principals or roles at startup. |
| **`F4-17` Pillow bomb guard** | Never weaken Pillow's decompression-bomb protections or mutate global `Image.MAX_IMAGE_PIXELS` across competing app instances unnecessarily. Keep Pillow's default safe ceiling unless lowering strictly, and enforce exact per-app `width * height <= settings.max_image_pixels` on lazy header inspection before `img.load()`. |
| **`F4-19` Cookie auth config** | Separate cookie credentials (`cookie_auth_tokens`, `cookie_principal_tokens`, `cookie_operator_tokens`) from bearer tokens (`api_bearer_tokens`, `api_principal_tokens`, `operator_tokens`). Remote cookie mode **fails fast** at startup if no valid cookie credentials are configured or if `cookie_secure=False` / `cookie_httponly=False`. Enforce `Secure`, `HttpOnly` (auth cookie), `SameSite`, CSRF, ownership, and operator auth. |
| **Module layout** | Retain `backend/app/services/job_manager.py` in place. |

---

## 3. Verified Findings & Detailed Correction Plan

### Group A — Subprocess Security & Execution Reliability

#### `F4-01`: Subprocess output is not genuinely memory-bounded *(High — Actual Defect)*
- **Affected file:** `backend/app/core/subprocess_runner.py`
- **SRS mapping:** `SEC-06`, `SEC-07`, `F174`
- **Root cause:** `proc.communicate()` buffers full stdout/stderr in memory before slicing `[:max_output_bytes]`.
- **Correction:**
  - Replace `communicate()` with daemon reader threads draining `stdout` and `stderr` in fixed chunks (`16 KB`) against a shared lock-protected `total_bytes <= max_output_bytes` budget.
  - Use a bounded stdin writer thread (closing stdin cleanly) so simultaneous stdout/stderr/stdin cannot deadlock.
  - On overflow: immediately terminate/kill process group, join readers briefly, and raise `OutputLimitExceededError` (HTTP **`502`**, `code="subprocess_output_limit_exceeded"`).
  - Add `run_safe_subprocess_async()` via `asyncio.to_thread()` to avoid blocking the FastAPI event loop.
  - Map `Popen` startup `OSError` to `ServiceUnavailableError(code="subprocess_start_failed")` without leaking host paths.
  - Preserve exact non-zero exit codes.
- **API impact:** Internal helper signature + new `OutputLimitExceededError` (`502`); no existing HTTP contract broken.
- **Tests:** Normal output, large stdout, large stderr, simultaneous stdout+stderr, output-limit termination vs timeout termination, child-process cleanup, startup failure, non-zero exit code.

#### `F4-02`: Executable allowlisting not enforced at execution boundary *(High — Actual Defect)*
- **Affected file:** `backend/app/core/subprocess_runner.py`
- **SRS mapping:** `SEC-08`
- **Root cause:** `run_safe_subprocess()` accepts any `args[0]` without checking an approved executable allowlist or enforcing executable-specific argument contracts.
- **Approved executable inventory (actual current project requirements only):**
  - **Windows ACL hardening (`app/core/storage.py`, `F4-05`):**
    - `whoami.exe` (`<SystemRoot>\System32\whoami.exe`) — **Permitted options:** exact fixed sequence `["/user", "/fo", "csv", "/nh"]` only; no positional args; no extra flags.
    - `icacls.exe` (`<SystemRoot>\System32\icacls.exe`) — **Permitted forms:** exact validated positional target path (confined directory/file, no leading `-`/`/`, no null bytes) followed only by approved option patterns (`/inheritance:r`, `/reset`, `/grant:r *<SID>:(OI)(CI)F`, `/grant:r *<SID>:F`, `/grant:r *S-1-5-18:...`, `/grant:r *S-1-5-32-544:...`, or read-only query with no flags); no extra/unexpected flags.
  - **No hypothetical future executables added:** OCR (`tesseract`) is not integrated in Stage 5 and is therefore **not** registered in the active approved executable allowlist. Future OCR phases must explicitly register a dedicated `ExecutableSpec` before invoking it.
  - **Test execution:** Unit tests inject a temporary test-only `ExecutableSpec` registry (never modifying production defaults).
- **Correction:**
  - Define an explicit `ExecutableSpec` dataclass (`name`, `canonical_path`, `allowed_flags`, `positional_validator`, `allow_extra_flags=False`, `allowed_env_keys`, `require_cwd_exists`) separating executable validation from argument validation.
  - Resolve executable paths canonically (`Path.resolve(strict=True)`) and match strictly against the spec's approved canonical path.
  - Reject unapproved executables, relative executable paths, traversal segments, and null bytes.
  - Keep `shell=False` and safely support executable paths containing spaces (raw argv list).
  - Distinguish explicitly permitted options from validated positional arguments; reject unexpected flags and option injection (do not rely solely on blocking leading `-`).
  - Validate `cwd` is an existing directory without null bytes (and optionally confined to an approved root).
  - Keep environment overrides restricted to the approved allowlist (`F4-10`).
- **Tests:** Approved executable succeeds, unapproved executable rejected, relative executable path rejected, traversal rejected, null bytes rejected, executable path containing spaces works, permitted options work, unexpected options rejected, positional argument validation works, invalid working directory rejected, environment allowlist remains enforced.

#### `F4-10`: Subprocess environment overrides are unrestricted *(Medium — Actual Defect)*
- **Affected file:** `backend/app/core/subprocess_runner.py`
- **SRS mapping:** `SEC-08`, `SEC-11`
- **Root cause:** `build_minimal_env()` performs unconditional `env.update(extra)`.
- **Correction:**
  - Restrict overrides to explicit `_ALLOWED_EXTRA_ENV_KEYS = frozenset({"TESSDATA_PREFIX", "OMP_THREAD_LIMIT", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "LC_NUMERIC"})`.
  - Reject unknown keys with `BadRequestError(code="disallowed_env_var")`.
  - Validate values (no null bytes/newlines, length cap, numeric-only for thread limits).
  - Document env requirements for future OCR binaries; never forward `SCANNER_*` or auth tokens.
- **Tests:** Allowed override succeeds; disallowed key (`LD_PRELOAD`, `SCANNER_OPERATOR_TOKENS`, `PATH`, custom secret) rejected; invalid value rejected.

---

### Group B — Session, Job & Artifact Safety

#### `F4-03`: Job artifact cleanup lacks path confinement *(High — Actual Defect)*
- **Affected file:** `backend/app/services/job_manager.py`
- **SRS mapping:** `SEC-03`, `SEC-10`, `F172`
- **Root cause:** `JobContext.register_temp_artifact()` and `_cleanup_artifacts()` accept and unlink arbitrary `Path` values with no workspace boundary or symlink check.
- **Correction:**
  - Bind explicit `allowed_workspace: Path` to each `JobContext` (session jobs → `session.work_dir` or `session.session_dir`; operator jobs → dedicated operator scratch dir under `temp_storage_root`).
  - On registration: reject if no workspace is set, reject symlinks along the path up to workspace root, resolve strictly and require `resolved.relative_to(resolved_workspace)`, reject workspace root itself and directories.
  - Re-verify confinement, `not is_symlink()`, and `is_file()` during cleanup; handle missing files cleanly; log only error type (no full paths).
- **Tests:** Valid workspace artifact, outside-workspace path, `..` traversal, symlink escape, already-deleted file, directory rejected, multiple artifacts, cleanup after success/failure/cancellation/timeout.

#### `F4-04`: Session deletion does not coordinate with running jobs or file reads *(High — Actual Defect)*
- **Affected files:** `backend/app/api/sessions.py`, `backend/app/services/session_manager.py`, `backend/app/services/job_manager.py`
- **SRS mapping:** `API-04`, `API-05`, `API-06`, `API-07`, `SEC-10`, `F172`, `F174`
- **Root cause:** `delete_session()` calls `cancel_session_jobs()` and immediately deletes the directory without blocking new uploads/reads/jobs or waiting for active file operations and running jobs to exit.
- **Complete session operation lifecycle mechanism:**
  - Add `state: Literal["active", "closing"]`, `active_ops: int = 0`, and `ops_drained: asyncio.Event` (set when `active_ops == 0`) to `SessionRecord`.
  - Provide an async context manager `SessionManager.use_session(session_id, ...)` that:
    1. Under `self._lock`, validates session existence, expiry, ownership, and `state == "active"`. If `state == "closing"`, rejects with `409 Conflict` (`code="session_closing"`).
    2. Atomically increments `active_ops += 1` and clears `ops_drained` before releasing the lock and returning the session record.
    3. In `finally` (covering normal exit, exceptions, HTTP timeouts, and asyncio cancellation), acquires `self._lock`, decrements `active_ops = max(0, active_ops - 1)` (asserting never negative via guarded decrement), and sets `ops_drained` when `active_ops == 0`.
  - Use `use_session()` to wrap **every** operation touching session resources: image uploads (`POST .../images`, including streaming read, thread-based validation, and disk write), image retrieval (`GET .../images/{id}`, holding the operation lease until `FileResponse` finishes reading/sending the file via a background completion callback or safe stream wrapper), image deletion (`DELETE .../images/{id}`), and job submission (`submit_job()`).
  - **Synchronization safety (no deadlocks):** Never hold `self._lock` while awaiting I/O, thread operations, `ops_drained.wait()`, or `JobManager` locks. Acquire locks strictly in leaf scope (`SessionManager._lock` and `JobManager._lock` never nested).
  - **Coordinated `delete_session()` lifecycle (idempotent & concurrent-safe):**
    1. Atomically transition session to `state = "closing"` (if already `"closing"`, proceed to await drain rather than racing; if already purged, return `404`).
    2. Reject all new uploads, image retrievals, image deletions, and job submissions with `409 Conflict` (`code="session_closing"`).
    3. Request cancellation of queued and running jobs via `JobManager.cancel_session_jobs()`.
    4. Wait concurrently (within `session_cleanup_grace_seconds`, default `5.0s`) for both `ops_drained.wait()` (all registered file/thread operations exited) and `JobManager.wait_for_session_jobs()`.
    5. **Never delete a workspace merely because its grace period expired:** if any registered operation or job is still active at the deadline, keep the session in `"closing"` state (still rejecting new work), leave the workspace intact, and return `409 Conflict` (`code="session_cleanup_pending"`) for safe retry.
    6. Only once `active_ops == 0` and zero active jobs remain: clean registered job artifacts, delete session directory via `remove_tree_safe()`, remove session record, and return `200`.
- **API impact:** `DELETE /api/v1/sessions/{session_id}` may return `409` (`session_cleanup_pending`) while active ops/jobs drain; new uploads, reads, deletes, and job submissions on a closing session return `409` (`session_closing`).
- **Tests:** Session deletion while image retrieval is active, while upload is active, while job is running; new image retrieval rejected after closing begins; new upload and job submission rejected after closing begins; `active_ops` counters released cleanly after exceptions and cancellation (never negative or leaked); workspace remains intact while any registered operation is active (including after grace expiry); successful cleanup after all operations drain; retry after `session_cleanup_pending`; idempotent concurrent delete requests.

#### `F4-13`: Terminal-job retention cleanup only runs on submit *(Low-Med — Actual Defect + Test Gap)*
- **Affected file:** `backend/app/services/job_manager.py`
- **SRS mapping:** `SEC-09`, `F172`
- **Correction:** Add a periodic background `_reaper_loop` inside `JobManager` (`job_reaper_interval_seconds`, default `60.0s`) started/stopped in lifespan. Never remove `queued`, `running`, or `cancelling` jobs.
- **Tests:** Terminal job expires automatically without new submissions; active/long-running job is never pruned prematurely.

#### `F4-14`: Blocking native operations *(Medium — Architectural Limit)*
- **Affected file:** `backend/app/services/job_manager.py`
- **SRS mapping:** `SEC-06`, `SEC-07`, `F172`, `F174`
- **Correction:** Keep asyncio cooperative cancellation explicitly documented (cannot interrupt blocking C/CV/CUDA/OCR extensions). For external binaries (OCR), use killable subprocess isolation via `run_safe_subprocess_async()`. Do not introduce speculative `ProcessPoolExecutor` infrastructure in Stage 5.

---

### Group C — Storage & Windows ACL Hardening

#### `F4-05`: Windows storage permissions are not hardened *(High — Actual Defect)*
- **Affected file:** `backend/app/core/storage.py` (plus `enforce_windows_acl: bool = True` in `config.py`)
- **SRS mapping:** `SEC-03`
- **Correction:**
  - **POSIX:** `os.chmod(path, 0o700)` / `0o600`, returning `"posix_0700"` / `"posix_0600"`.
  - **Windows (`os.name == "nt"`):** Keep `enforce_windows_acl: bool = True` default and execute a **deterministic reset, hardening, and SID-based verification sequence**:
    1. Resolve the current application user's SID once via `C:\Windows\System32\whoami.exe /user /fo csv /nh` (`shell=False`, hard timeout, cached, approved `ExecutableSpec`).
    2. Validate the target Windows path canonically (no null bytes, absolute path, safe handling of spaces).
    3. Disable inheritance and reset/strip **all** inherited and pre-existing explicit ACEs (including unexpected Allow and Deny ACEs) using `icacls.exe <path> /inheritance:r` followed by `/reset` or explicit removal of unexpected ACEs prior to granting (ensuring no pre-existing explicit grant or deny survives; handle `/inheritance:r` ordering deterministically so the target never momentarily inherits broader rights).
    4. Grant full control **only** to the three approved SIDs via `icacls.exe`:
       - Current user SID (`*<USER_SID>`)
       - Local System (`*S-1-5-18`)
       - Built-in Administrators (`*S-1-5-32-544`)
       - Directories use `(OI)(CI)F`; files use `F` (no inheritance flags).
    5. **Verify the actual resulting DACL** using SID-based security descriptor inspection (querying the descriptor via SID translation — e.g., PowerShell `(Get-Acl -LiteralPath <path>).Access` translating `IdentityReference` to `SecurityIdentifier.Value`, or equivalent native Win32 SID inspection — **never** relying solely on `icacls.exe` exit codes or localized display names). Assert:
       - Inheritance is protected/disabled (`AreAccessRulesProtected == True`).
       - Every ACE SID is strictly within `{USER_SID, S-1-5-18, S-1-5-32-544}`.
       - Zero Deny ACEs remain.
       - Broad groups (`S-1-1-0` Everyone, `S-1-5-32-545` Users, `S-1-5-11` Authenticated Users) are completely absent.
    6. **Fail closed:** raise `StoragePermissionError` (HTTP `503`) if command execution, ACL application, or DACL verification fails while `enforce_windows_acl=True`.
    7. Return distinct statuses: `"posix_0700"`, `"posix_0600"`, `"windows_acl_verified"`, `"windows_acl_failed"`, `"unsupported_platform"`.
  - Harden `temp_storage_root`, `sessions/`, and each `session_dir` (files inside inherit owner-only ACLs, avoiding per-upload subprocess storms while maintaining strict isolation).
- **Tests:** Live Windows ACL verification confirming DACL SIDs strictly match `{USER_SID, S-1-5-18, S-1-5-32-544}`, existing unexpected explicit ACE removal (allow & deny), inheritance removal verification, broad group absence verification, ACL command failure fails closed, ACL verification failure fails closed, POSIX permission behavior unchanged.

---

### Group D — Middleware & Request Security

#### `F4-06`: Rate limiter lacks strict cap & overflow strategy *(Medium — Actual Defect)*
- **Affected files:** `backend/app/core/security.py`, `backend/app/core/config.py`
- **SRS mapping:** `SEC-05`, `F176`
- **Root cause:** After pruning at `>= 10_000`, `allow()` inserts new keys unconditionally; cap is hardcoded.
- **Explicit capacity rules:**
  - `rate_limit_max_buckets` (default `10_000`, `ge=1, le=1_000_000`) strictly limits **dedicated tracked-client buckets** (`self._buckets`).
  - Exactly **one** shared overflow bucket (`self._overflow_bucket`) is kept **separate** from `self._buckets` — it **never** consumes a tracked-client slot.
  - Maximum total buckets in memory: **`rate_limit_max_buckets + 1`**.
  - Existing tracked clients **always** continue using their dedicated bucket (an abusive tracked client cannot evade or bypass its dedicated limit by generating new client identifiers or manipulating request headers).
  - Untracked clients arriving when `len(self._buckets) >= rate_limit_max_buckets`:
    1. First prune expired tracked buckets (`dq[-1] <= cutoff`).
    2. If still at capacity, route the untracked client to `self._overflow_bucket` governed by a conservative limit (`rate_limit_overflow_requests`, defaulting to `max(1, rate_limit_requests // 4)`).
    3. All bucket lookups, pruning, insertions, and overflow accounting run inside a single `asyncio.Lock` so concurrent requests cannot create duplicate buckets or exceed `rate_limit_max_buckets + 1`.
  - Keep `Retry-After` headers accurate on `429`.
  - Do **not** trust `X-Forwarded-For` / `Forwarded` unless an explicit `trusted_proxies` setting is configured (defaults to empty / disabled).
- **Tests:** Fill tracked-client capacity, activate overflow bucket, verify tracked bucket count never exceeds `rate_limit_max_buckets`, verify exactly one overflow bucket exists, verify total bucket count never exceeds `rate_limit_max_buckets + 1`, verify overflow requests are conservatively throttled, verify tracked clients retain their dedicated limits, verify concurrent requests do not exceed capacity, verify expired bucket pruning, verify `Retry-After`.

#### `F4-08`: API documentation exposed in remote deployments *(Medium — Actual Defect)*
- **Affected files:** `backend/app/core/config.py`, `backend/app/main.py`
- **SRS mapping:** `SEC-12`, `F176`
- **Correction:**
  - Add `allow_remote_docs: bool = False` and change `enable_docs: bool | None = None` (resolves to `True` in `localhost`, `False` in `remote`).
  - Fail fast at startup if `deployment_mode="remote"` and `enable_docs=True` without `allow_remote_docs=True`.
  - Disable `/docs`, `/redoc`, and `/openapi.json` whenever resolved docs setting is `False`.
- **API impact:** Remote deployments no longer expose Swagger/ReDoc/OpenAPI accidentally (`404`); localhost unchanged.
- **Tests:** Localhost docs `200`, remote default docs `404`, remote `enable_docs=True` without `allow_remote_docs` fails startup, remote with both `True` serves docs `200`.

#### `F4-09`: Request timeout strategy *(Medium — Actual Defect)*
- **Affected files:** `backend/app/core/config.py`, `backend/app/core/security.py`, `backend/app/api/health.py`, `backend/app/api/sessions.py`, `backend/app/services/session_manager.py`
- **SRS mapping:** `SEC-06`, `F172`, `F176`
- **Evaluation of blanket `asyncio.wait_for(call_next(request))`:** **Rejected.** Wrapping `call_next(request)` in `BaseHTTPMiddleware` interacts poorly with Starlette's inner task group, can leave orphaned tasks, corrupt streaming request/response bodies, interfere with `BackgroundTasks`, and risks confusing HTTP disconnects with accepted job cancellation.
- **Explicit distinction across four execution/cancellation levels:**
  1. **HTTP request cancellation:** Client stops waiting or disconnects; must **not** cancel already accepted (`202`) background jobs.
  2. **Asyncio task cancellation:** Cancels awaiting coroutines at cooperative `await` points; does **not** terminate blocking C extensions or OS threads.
  3. **Worker-thread operation termination (`asyncio.to_thread()`):** Cancelling the caller's awaitable **does NOT** stop the underlying OS worker thread! The thread continues executing until completion. Therefore, any resource accessed by that thread (session dir, temp file, active-op lease) **must remain valid until the thread actually exits**.
  4. **Subprocess termination:** Truly enforceable hard deadline via `subprocess_runner.py` killing the child process group (`SIGTERM`/`SIGKILL` or `terminate`/`kill`).
- **Safe execution strategy (independent deadline domains):**
  1. **Handler-level HTTP deadline (`request_timeout_seconds`):** Provide `run_with_deadline(awaitable, timeout_seconds=...)` returning `GatewayTimeoutError(code="request_timeout")` (`504`) **before** response bytes begin streaming. Never claim a thread-based operation was terminated merely because the HTTP wait timed out.
  2. **Thread-based image validation (`POST .../images`):** Keep image decoding/EXIF normalization thread-based (no speculative `ProcessPoolExecutor` infrastructure), operating strictly on in-memory `raw_bytes` already bounded by `max_upload_bytes`. Register the operation under `SessionManager.use_session()` using a thread-exit lifecycle wrapper: if the HTTP wait hits `request_timeout_seconds`, return `504` (`code="request_timeout"`), **while holding the session `active_ops` lease inside a detached completion task/callback until the worker thread actually returns**, ensuring session cleanup never deletes files or directories out from under the running thread.
  3. **Upload streaming limits (`max_upload_bytes`, `upload_chunk_bytes`, `upload_read_timeout_seconds` default `30.0s`):** Per-chunk read timeouts fail slow-trickle uploads cleanly with `504` (`code="upload_timeout"`) without corrupting state.
  4. **Worker job timeout (`worker_job_timeout_seconds`):** Strictly independent; client disconnect or HTTP timeout **never** cancels an already accepted (`202`) job.
  5. **Subprocess timeout (`subprocess_timeout_seconds`):** Independent genuinely enforceable hard killable deadline in `subprocess_runner.py`.
  6. **Socket/keep-alive timeouts:** Documented as ASGI server / reverse-proxy responsibility (`Uvicorn --timeout-keep-alive`, Nginx/Caddy `proxy_read_timeout`).
- **Tests:** HTTP timeout while a thread-based validation operation is still running; underlying thread operation finishes safely without premature resource deletion; session cleanup waits for the actual thread operation to exit; client disconnect does not cancel an accepted background job; subprocess hard timeout actually terminates the child process; independent timeout configs verified.

#### Additional Verified Middleware Hardening
- **Affected file:** `backend/app/core/security.py`
- Reject URLs containing `username`/`password` in `_extract_origin()`.
- Normalize default ports (`:80` for `http`, `:443` for `https`) in `_extract_origin()`.
- Handle trailing-dot hostnames consistently (reject `localhost.` mismatch against `localhost` or normalize cleanly — **decision:** reject non-exact trailing-dot hostnames unless explicitly configured, avoiding ambiguous cache/host confusion).
- Validate IPv6 host literals with `ipaddress.IPv6Address`.
- Attach `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: same-origin` on **error responses returned directly by `SecurityMiddleware`**.
- Remove dead `if ...: pass` block in `config.py`.

---

### Group E — Logging, Privacy & Error Handling

#### `F4-07`: Logging redaction incomplete for nested structures *(Medium — Actual Defect)*
- **Affected file:** `backend/app/core/logging.py`
- **SRS mapping:** `SEC-11`, `NFR-11`
- **Correction:**
  - Replace partial recursion with `_sanitize_value(value, *, depth=0, max_depth=8, seen=None)` handling mappings, `list`, `tuple`, `set`/`frozenset`, `bytes`/`bytearray`/`memoryview`, `str`, and scalar primitives (`int`/`float`/`bool`/`None`).
  - Guard cyclic references (`[CYCLE]`) and depth bounds (`[TRUNCATED_DEPTH]`).
  - Replace arbitrary unknown objects with `f"[REDACTED_OBJECT:{type(value).__name__}]"` instead of calling `json.dumps(..., default=str)` (which could invoke `__str__` exposing secrets).
  - Expand sensitive key substrings (`session_token`, `csrf`, `credential`, `private_key`, `exif`, `gps`, `file_path`, `filepath`).
- **Tests:** Dict→list→dict, list→list, sensitive keys 4+ levels deep, Bearer token inside string, base64 payload, nested bytes/memoryview, sets, cyclic dicts, custom object with secret `__str__`.

#### `F4-18`: Error details can expose sensitive information *(Medium — Actual Defect)*
- **Affected file:** `backend/app/core/errors.py`
- **SRS mapping:** `SEC-11`
- **Correction:**
  - Sanitize `AppError.details` inside `build_error_response()` via recursive redaction plus filesystem-path scrubbing (Windows `C:\...` / UNC `\\...`, POSIX `/tmp/...`, `/home/...`, `/var/...`, etc.).
  - In `handle_http_exception()`, never echo arbitrary raw `str(exc.detail)` for 5xx responses or strings containing filesystem paths/tokens; return safe standardized messages while keeping standard 4xx HTTP status phrases (`Not Found`, `Method Not Allowed`, etc.).
  - Keep `RequestValidationError` restricted to `loc`, sanitized `msg`, and `type` (never `input`).
- **Tests:** Filesystem paths, bearer tokens, sensitive keys in `AppError.details`, 5xx `HTTPException` with secret detail, validation error omitting raw input.

---

### Group F — Readiness & Capability Verification

#### `F4-11` & `F4-12`: Readiness probes conflate presence with operational readiness *(Medium — Actual Defect)*
- **Affected files:** `backend/app/services/readiness.py`, `backend/app/models/schemas.py`
- **SRS mapping:** `API-02`, `F173`, `NFR-10`
- **Exact capability-state semantics (`CapabilityState(StrEnum)`):**

  | State | Precise Meaning |
  |---|---|
  | `installed` | The package or executable is detected as present (not yet imported or executed). |
  | `importable` | The required Python module(s) import successfully (functionality not yet verified). |
  | `operational` | A minimal real functionality check succeeds. |
  | `uninitialized` | The capability exists but requires explicit initialization before use. |
  | `unavailable` | The required component is missing or unsupported. |
  | `failed` | A probe, import, or functionality check encounters an error. |

- **Correction:**
  - Add `state: CapabilityState` field to `CapabilityStatus` (additive; existing `available`, `mandatory`, `reason` preserved for backward compatibility).
  - Apply the 6 states consistently across every capability:
    - **`classical_cv` (mandatory):** Missing required dependency → `unavailable` (`available=False`); spec present but import raises → `failed` (`available=False`); `cv2`, `numpy`, and `PIL` import cleanly → `importable` (only advances to `operational` with `available=True` once a minimal in-memory CV operation succeeds, e.g., creating/transforming a tiny NumPy/OpenCV array without disk I/O).
    - **`storage` (mandatory):** Safe atomic write/read/delete probe succeeds → `operational` (`available=True`); probe fails → `failed` (`available=False`).
    - **`cpu` (mandatory):** Meaningful system capability check (`os.cpu_count() >= 1` plus basic check) → `operational` (`available=True`) vs `unavailable` (`available=False`).
    - **`deep_learning` (optional):** `torch` package detected → `installed` (`available=False`; **never** claims model readiness merely because PyTorch is installed) vs `unavailable`.
    - **`cuda` (optional):** `torch`/CUDA packages detected → `uninitialized` (`available=False`; **never** initializes CUDA drivers during readiness checks and never falsely reports operational) vs `unavailable`.
    - **`ocr` (optional):** `tesseract` executable detected on `PATH` → `installed` (`available=False`; **never** spawns the binary or claims OCR is operational without a meaningful verified execution check) vs `unavailable`.
  - Wrap **every** probe call in `try/except Exception` → `available=False, state="failed", reason="probe_error"` (no tracebacks, absolute paths, or secrets leaked).
  - Optional capability absence (`unavailable` / `installed` / `uninitialized`) never forces HTTP `503`; mandatory capability not `operational` forces HTTP `503`.
- **API impact:** Additive `state` field on each capability object in `GET /api/v1/ready`.
- **Tests:** Each of the six states, successful import (`importable`) vs successful operation (`operational`), Classical CV operational probe, PyTorch installed without model initialized, CUDA not falsely reported operational, Tesseract present without OCR verified, probe exception isolation, missing optional dependency returns `200`, missing/failing mandatory dependency returns `503`.

---

### Group G — Isolation, Concurrency, Pillow & Dependency Audit

#### `F4-15`: Same-role user isolation defect *(High — Actual Defect)*
- **Affected files:** `backend/app/core/security.py`, `backend/app/core/config.py`
- **SRS mapping:** `SEC-12`, `API-03`–`API-07`, `API-25`, `API-26`
- **Root cause:** `resolve_principal()` maps every regular bearer token to literal `"api_user"` and every cookie token to `"cookie_user"`, allowing cross-user access between two distinct authenticated regular users.
- **Correction:**
  - Add optional explicit credential-to-principal mappings in `Settings`:
    - `api_principal_tokens: dict[str, SecretStr] = Field(default_factory=dict)` (stable user IDs across token rotation, e.g. `{"alice": SecretStr(...)}`)
    - `cookie_principal_tokens: dict[str, SecretStr] = Field(default_factory=dict)`
  - For tokens in `api_bearer_tokens`, `cookie_auth_tokens`, `operator_tokens`, and `cookie_operator_tokens`, compute the **full 64-character SHA-256 hex digest** (`f"user:{digest}"` / `f"operator:{digest}"`) — **no truncation**.
  - Validate at startup that no token value is reused across different roles or principals (fail fast on ambiguity/privilege confusion).
  - Preserve strict `role="user"` vs `role="operator"` separation.
- **Tests:** Two separate authenticated users (both via list tokens using full SHA-256 and via explicit principal mapping): User A cannot read/delete User B's session, retrieve/delete User B's image, or read/cancel User B's job; operator token retains operator access; token rotation preserving `principal_id` retains ownership; duplicate cross-role token rejected at startup.

#### `F4-16`: Concurrent lifecycle verification *(Medium — Test Gap)*
- **Affected files:** `backend/tests/test_concurrency_and_isolation.py` (new)
- **Tests:** Concurrent session deletion + upload, deletion + job submission, deletion + running job execution, job cancellation + completion race, multiple concurrent requests hitting the same session.

#### `F4-17`: Global Pillow `Image.MAX_IMAGE_PIXELS` mutation *(Low-Med — Actual Defect / Risk)*
- **Affected files:** `backend/app/main.py`, `backend/app/services/upload_validator.py`
- **SRS mapping:** `SEC-04`
- **Correction:**
  - Remove repeated global `Image.MAX_IMAGE_PIXELS = ...` overwrites from `create_app()` and `validate_and_normalize_image()`.
  - Keep Pillow's built-in safe global default untouched (never raise it globally; only apply exact per-app `width * height <= settings.max_image_pixels` on lazy header metadata **before** `img.load()`), plus catch `Image.DecompressionBombError` / `Image.DecompressionBombWarning`.
  - If an app configures a `max_image_pixels` value **stricter** than Pillow's default, header checking rejects it deterministically per-instance without mutating globals for other instances.
- **Tests:** Two app instances with different `max_image_pixels` limits operating concurrently without interfering with each other; bomb rejected cleanly in both.

#### `F4-19`: Separated cookie authentication configuration & verification *(Medium — Actual Defect + Test Gap)*
- **Affected files:** `backend/app/core/config.py`, `backend/app/core/security.py`
- **SRS mapping:** `SEC-12`, `SEC-13`, `F176`
- **Root cause:** Remote cookie mode currently allows empty credentials and shares `api_bearer_tokens` with bearer auth.
- **Correction:**
  - Add dedicated cookie settings: `cookie_auth_tokens`, `cookie_principal_tokens`, `cookie_operator_tokens`, `cookie_secure: bool | None = None` (defaults `True` in `remote`, `False` in `localhost`), `cookie_httponly: bool = True`, `cookie_samesite: Literal["lax", "strict"] = "lax"`.
  - Startup validation:
    - `deployment_mode="remote"` + `auth_mode="cookie"` fails fast if both `cookie_auth_tokens` and `cookie_principal_tokens` are empty.
    - `deployment_mode="remote"` + `auth_mode="cookie"` fails fast if `cookie_secure=False` or `cookie_httponly=False`.
    - `deployment_mode="remote"` + `auth_mode="bearer"` fails fast if both `api_bearer_tokens` and `api_principal_tokens` are empty.
    - Reject bearer tokens accepted as cookie auth and vice versa (strict credential separation).
  - Add centralized cookie-attribute builder helpers (`build_auth_cookie_options()`, `build_csrf_cookie_options()`) enforcing `Secure`, `HttpOnly` (auth cookie `True`, CSRF double-submit cookie `False` for JS echo), `SameSite`, and `Path=/`.
- **Tests:** Valid/invalid/missing cookie, bearer token rejected when presented in cookie, missing/mismatched/valid CSRF, cookie attributes (`Secure`, `HttpOnly`, `SameSite`), same-role user isolation via cookie, operator cookie authorization, remote cookie startup validation failures.

#### `F4-20`: Dependency security auditing *(Low-Med — Verification Gap)*
- **Affected files:** Documentation deliverables only (no package changes).
- **SRS mapping:** `SEC-17`
- **Planned documentation:**
  - Inventory of 6 pinned direct dependencies in `requirements.txt` + 3 in `requirements-dev.txt` vs 23 transitive dependencies currently unpinned in a lockfile.
  - Record read-only frontend `npm audit` result (`0` vulnerabilities).
  - Explicitly mark Python CVE scanning as `NOT VERIFIED` (`pip-audit`/`safety` not installed; no tool installed without approval).
  - Provide reproducible lockfile recommendation for user consideration without modifying dependencies.

---

## 4. API & Behavior Compatibility Implications

| Change | Compatibility Impact |
|---|---|
| `GET /api/v1/ready` adds `state` field per capability | Additive (backward compatible). |
| `DELETE /api/v1/sessions/{id}` may return `409` while jobs drain | New protective conflict state for active concurrent jobs. |
| Remote mode defaults `enable_docs=False` (`404` on `/docs`, `/redoc`, `/openapi.json`) | Intended security change; explicit `allow_remote_docs=True` opts back in. |
| `cookie_auth_tokens` separated from `api_bearer_tokens` | Config change for cookie auth deployments (remote cookie mode now fails fast without dedicated cookie credentials). |
| Distinct token identities (`F4-15`) | Two different user tokens can no longer access each other's sessions/images/jobs (`403` instead of unintended shared `"api_user"`). |
| `OutputLimitExceededError` (`F4-01`) | Internal subprocess helper raises HTTP `502` / `subprocess_output_limit_exceeded`. |
| `F4-05` Windows ACL failure | Fails closed with `503 StoragePermissionError` when hardening fails. |

No existing endpoint paths or happy-path localhost payloads are removed or broken.

---

## 5. Planned Stage B File Changes & Deliverables

**Source files to modify:**
- `backend/app/core/config.py`
- `backend/app/core/errors.py`
- `backend/app/core/logging.py`
- `backend/app/core/security.py`
- `backend/app/core/storage.py`
- `backend/app/core/subprocess_runner.py`
- `backend/app/models/schemas.py`
- `backend/app/services/job_manager.py`
- `backend/app/services/readiness.py`
- `backend/app/services/session_manager.py`
- `backend/app/services/upload_validator.py`
- `backend/app/api/health.py`
- `backend/app/api/sessions.py`
- `backend/app/main.py`

**Test files to create / update:**
- `backend/tests/test_subprocess_runner.py` *(new — F4-01, F4-02, F4-10)*
- `backend/tests/test_concurrency_and_isolation.py` *(new — F4-03, F4-04, F4-13, F4-15, F4-16, F4-17, F4-19)*
- Existing test files updated for new checks (`test_config_and_errors.py`, `test_sessions_and_storage.py`, `test_uploads_and_security.py`, `test_jobs_and_readiness.py`)

**Stage 5 documentation deliverables:**
- `Documentation/Phase4/Stage5/STAGE5_CORRECTION_PLAN.md` *(this file — updated in Stage A)*
- `Documentation/Phase4/Stage5/STAGE5_IMPLEMENTATION_REPORT.md` *(Stage B)*
- `Documentation/Phase4/Stage5/STAGE5_REQUIREMENT_TRACEABILITY.csv` *(Stage B)*
- `Documentation/Phase4/Stage5/STAGE5_TEST_EVIDENCE.md` *(Stage B)*

---

## 6. SRS v1.4 Traceability Map (Planned)

| SRS ID | Related Findings |
|---|---|
| `API-01`, `API-02` | `F4-09`, `F4-11`, `F4-12` |
| `API-03`–`API-07` | `F4-04`, `F4-09`, `F4-15`, `F4-16`, `F4-17`, `F4-19` |
| `API-25`, `API-26` | `F4-03`, `F4-04`, `F4-13`, `F4-14`, `F4-15` |
| `F172` | `F4-03`, `F4-04`, `F4-09`, `F4-13`, `F4-14`, `F4-16` |
| `F173` | `F4-11`, `F4-12` |
| `F174` | `F4-01`, `F4-04`, `F4-14` |
| `F175`, `SEC-16` | Verified preserved (no change) |
| `F176` | `F4-06`, `F4-08`, `F4-09`, `F4-15`, `F4-19` |
| `SEC-01`, `SEC-02` | Verified preserved (no change) |
| `SEC-03` | `F4-03`, `F4-05` |
| `SEC-04` | `F4-09`, `F4-17` |
| `SEC-05` | `F4-06` |
| `SEC-06` | `F4-01`, `F4-09`, `F4-14` |
| `SEC-07`, `SEC-08` | `F4-01`, `F4-02`, `F4-10`, `F4-14` |
| `SEC-09`, `SEC-10` | `F4-03`, `F4-04`, `F4-13` |
| `SEC-11`, `NFR-11` | `F4-07`, `F4-18` |
| `SEC-12` | `F4-08`, `F4-15`, `F4-19` |
| `SEC-13` | `F4-06`, `F4-19`, middleware edge-case hardening |
| `SEC-17` | `F4-20` |
| `NFR-10` | `F4-11`, `F4-12` |

---

## 7. Final Stage A Review Adjustments

The following six final technical clarifications have been incorporated into this plan without changing the approved architecture, SRS v1.4 baseline, dependency restrictions, or previously approved decisions:

1. **`F4-04` (Session operation lifecycle):** Added atomic `active_ops` + `ops_drained` tracking covering image uploads, image retrievals/file reads, image deletions, job submissions, and any session-file access, with deadlock-free lock ordering, `finally`-guaranteed release, non-deletion after grace expiry (`409 session_cleanup_pending`), and idempotent concurrent deletion.
2. **`F4-09` (Awaitable vs thread vs subprocess termination):** Explicitly separated HTTP disconnect, asyncio task cancellation, worker-thread exit, and killable subprocess termination. Thread-based image validation retains its session `active_ops` lease until the worker thread actually exits (never prematurely deleting resources on HTTP `504` timeout).
3. **`F4-05` (Deterministic Windows ACL sequence):** Defined full SID-based reset/inheritance-removal/explicit-ACE-clearing sequence for `{USER_SID, S-1-5-18, S-1-5-32-544}` plus SID-based DACL verification (no reliance on `icacls.exe` exit code or localized names alone), zero Deny ACEs, broad group absence checks, and fail-closed `503 StoragePermissionError` with `enforce_windows_acl=True`.
4. **`F4-06` (Unambiguous bucket capacity):** Clarified that `rate_limit_max_buckets` bounds dedicated tracked-client buckets only, exactly one shared overflow bucket is kept separate (total max `rate_limit_max_buckets + 1`), tracked clients keep dedicated limits against header/ID evasion, and overflow throttling is conservative under lock.
5. **`F4-11`/`F4-12` (Precise 6-state semantics):** Defined `installed`, `importable`, `operational`, `uninitialized`, `unavailable`, and `failed` unambiguously (distinguishing `importable` from minimal in-memory `operational` for Classical CV, keeping `torch` as `installed`, CUDA as `uninitialized`, and `tesseract` on `PATH` as `installed`).
6. **`F4-02` (Executable-specific argument contract):** Replaced hypothetical allowlists with the actual current project inventory (`whoami.exe` and `icacls.exe` for Windows `F4-05` only; OCR omitted until integrated) and defined `ExecutableSpec` distinguishing validated positional args from explicitly permitted options.

### Known Unresolved Technical Note
- **Stage 4 audit report file:** No separate Stage 4 audit report document exists under `Documentation/Phase4/` (only `Stage3/STAGE3_IMPLEMENTATION_REPORT.md` is present). All findings were verified directly against source code.
- **Python CVE scanner:** `pip-audit` / `safety` are not installed in `backend\.venv`; Python CVE scanning remains `NOT VERIFIED` pending user decision.

## 8. Approval Gate

- **Stage A Status:** Complete.
- **Stage B Authorization:** Explicitly approved by the user on **2026-12-25**.
- **Authorized Scope:** Groups A–G and all approved corrections recorded in this document are authorized for implementation.
- **Execution Constraints:** Stage B must follow the existing technical decisions, implementation boundaries, SRS v1.4 baseline, dependency restrictions, Git ownership rules, verification requirements, and required deliverables defined in this plan.
- **Next Action:** No additional approval gate is required before starting Stage B implementation.
