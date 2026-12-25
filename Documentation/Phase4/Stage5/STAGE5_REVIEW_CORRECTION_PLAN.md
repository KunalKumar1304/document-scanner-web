# Document Scanner App V2 — Phase 4 Stage 5 Independent Review Correction Plan

**Status:** `PLAN ONLY — Awaiting User Approval Before Implementation`  
**Phase / Stage:** Phase 4 — Stage 5: Post-Review Corrective Pass  
**Primary Review Report:** `Documentation/Phase4/Stage5/STAGE5_INDEPENDENT_REVIEW_REPORT.md` (`RETURN FOR CORRECTIONS`)  
**Existing Approved Plan:** `Documentation/Phase4/Stage5/STAGE5_CORRECTION_PLAN.md`  
**Governing Requirements:** `Documentation/Document_Scanner_App_V2_SRS_v1.4.docx` (unchanged)  
**Date:** 2026-12-25  
**Scope Gate:** No source code, tests, dependencies, configuration, frontend files, datasets, archives, or Git state have been modified during this planning activity.

---

## 1. Objective & Scope Summary

Address every `FAIL`, `PARTIAL`, and additional low-severity finding raised in `STAGE5_INDEPENDENT_REVIEW_REPORT.md` while preserving:
- The existing FastAPI modular-monolith architecture (`backend/app/services/job_manager.py` remains in place).
- Existing approved decisions (`F4-01` HTTP `502`, `F4-05` native `whoami.exe` + `icacls.exe` SID-based fail-closed ACLs, `F4-06` bounded tracked + single overflow bucket, `F4-08` remote docs off, `F4-09` no blanket `wait_for`, `F4-15` full SHA-256 + principal map, `F4-17` no global Pillow mutation, `F4-19` separated cookie/bearer creds).
- Zero new dependencies (no installs or upgrades).
- Zero Git/GitHub operations.

### Summary Table of Planned Corrections

| Workstream | Finding IDs | Severity | Target File(s) |
|---|---|---|---|
| **A** | `F4-04` (Defect 1) | High-Medium | `backend/app/api/sessions.py` |
| **B** | `F4-04` / `F4-09` (Defect 2) | Medium | `backend/app/api/sessions.py` |
| **C** | `F4-01` (Defect 3) | Medium | `backend/app/core/subprocess_runner.py` |
| **D** | `F4-05` (Defect 4) | Low-Medium | `backend/app/core/storage.py`, `backend/app/core/subprocess_runner.py` |
| **E1** | `F4-04` (Defect 5) | Low | `backend/app/services/session_manager.py`, `backend/app/services/job_manager.py` |
| **E2** | `F4-19` (Defect 6a) | Low-Medium | `backend/app/core/security.py` |
| **E3** | `F4-06` (Defect 6b) | Low | `backend/app/core/security.py` |
| **E4** | `F4-18` (Defect 6c) | Low | `backend/app/core/logging.py` |
| **F** | Docs & Traceability | Low | `STAGE5_IMPLEMENTATION_REPORT.md`, `STAGE5_REQUIREMENT_TRACEABILITY.csv`, `STAGE5_TEST_EVIDENCE.md` |

*(Environmental / out-of-scope items retained honestly as `PARTIAL` / `NOT VERIFIED` are tracked in Section 4.)*

---

## 2. Detailed Correction Specifications

### A. `F4-04` — `FileResponse` Session Operation Lease Leak

1. **Finding ID & Severity:** `F4-04` (`FAIL`, High-Medium) — Defect 1.
2. **Root Cause:** `get_image()` passes `background=BackgroundTask(manager.release_operation, session_id)` to Starlette's `FileResponse`. Direct inspection of `starlette==1.10.0` `FileResponse.__call__` confirms `await send_file()` is **not** wrapped in `try/finally` before `await self.background()`. Any client disconnect, `OSError`, or `asyncio.CancelledError` during streaming skips `background()`, permanently leaking `active_ops >= 1` and causing `DELETE /api/v1/sessions/{id}` to return `409 session_cleanup_pending` forever.
3. **Affected Files & Functions:**
   - `backend/app/api/sessions.py` — `get_image()` and new local helper class `_LeaseReleasingFileResponse(FileResponse)`.
4. **Proposed Correction:**
   - Introduce `_LeaseReleasingFileResponse(FileResponse)` passing `background=None` (or running optional user `background` safely before release) and overriding `async def __call__(self, scope, receive, send)`:
     - Track an idempotent `self._released: bool = False` flag.
     - Wrap `await super().__call__(scope, receive, send)` in `try ... finally:`.
     - Inside `finally`, if not yet released, mark `self._released = True` and invoke `release_cb()` inside a cancellation-safe wrapper:
       - Attempt `await release_cb()` directly; if `asyncio.CancelledError` interrupts release, schedule a detached cleanup task stored in `app.state.detached_thread_tasks` (with `add_done_callback(discard)`) so release completes even under task cancellation.
     - Ensure any exception thrown by an inner background task cannot skip lease release.
   - Retain the existing `try/finally` in `get_image()` for failures raised *before* returning the response object.
5. **Security & Compatibility Implications:**
   - Preserves identical HTTP `200` headers, media type, `Cache-Control: no-store`, range request support, and streaming semantics of `FileResponse`.
   - Eliminates a permanent DoS / retention leak where disconnected downloads prevented session cleanup (`SEC-10`).
6. **Required Tests:**
   - Simulate `ClientDisconnect` / `RuntimeError` / `asyncio.CancelledError` raised inside `send()` during `_LeaseReleasingFileResponse.__call__`; assert `active_ops == 0` afterward and `DELETE /api/v1/sessions/{id}` returns `200`.
   - Simulate failure inside a supplied `BackgroundTask`; assert lease is still released once and never goes negative.
   - Verify normal successful image retrieval releases the lease exactly once.
7. **Required Live Verification:**
   - Live Uvicorn check: fetch image, verify `GET` returns `200` and subsequent `DELETE` returns `200` (`dir_exists=False`). Optionally open and abort a client socket mid-read if feasible cleanly, or rely on direct ASGI send-failure test clearly labeled as automated verification.
8. **Acceptance Criteria:**
   - Lease is guaranteed released exactly once on success, disconnect, send failure, `CancelledError`, and background-task failure.
   - `active_ops` never leaks (`>= 1`) or drops below `0`.
   - `DELETE /api/v1/sessions/{id}` succeeds after aborted download.
9. **Dependencies / Limitations:** Zero new dependencies; relies strictly on `starlette==1.10.0` `FileResponse.__call__` contract.

---

### B. `F4-04` / `F4-09` — Upload `atomic_write_bytes` Thread Lease Leak

1. **Finding ID & Severity:** `F4-04` / `F4-09` (`FAIL`, Medium) — Defect 2.
2. **Root Cause:** In `upload_image()`, `asyncio.to_thread(validate_and_normalize_image, ...)` transfers the session op lease to a detached holder on timeout, but the subsequent `await asyncio.to_thread(atomic_write_bytes, ...)` is unshielded. If the request coroutine is cancelled mid-write, the `finally` block immediately releases `active_ops` while the disk-write thread is still running.
3. **Affected Files & Functions:**
   - `backend/app/api/sessions.py` — `upload_image()` and new small helper `_run_thread_holding_lease(...)`.
4. **Proposed Correction:**
   - Extract `_run_thread_holding_lease(fn, *, manager, session_id, detached_tasks, timeout_seconds=None)` used for **both** `validate_and_normalize_image` and `atomic_write_bytes`:
     - Wraps `asyncio.to_thread(fn, ...)` in a created task (`thread_task`).
     - Awaits `asyncio.shield(thread_task)` (with `timeout_seconds` when supplied).
     - On **either** `TimeoutError` **or** `asyncio.CancelledError`: transfers the lease to a detached completion task stored in `detached_tasks` (preventing GC) that awaits `thread_task` (suppressing errors) and calls `await manager.release_operation(session_id)` in `finally`.
     - On `TimeoutError`, raises `GatewayTimeoutError(code="request_timeout")` (`504`).
     - On `CancelledError`, re-raises `CancelledError` cleanly (preserving cancellation semantics while protecting the workspace!).
     - Only skips transferring the lease on normal completion or synchronous-awaited exception from `thread_task` itself.
5. **Security & Compatibility Implications:**
   - Eliminates race between cancelled upload write thread and `DELETE /api/v1/sessions/{id}`.
   - Preserves HTTP `504` timeout behavior and Starlette cancellation propagation.
6. **Required Tests:**
   - Cancel `upload_image()` coroutine while `atomic_write_bytes` is blocked on a `threading.Event`; assert `active_ops` stays `1` and `DELETE /api/v1/sessions/{id}` returns `409 session_cleanup_pending` leaving workspace intact.
   - Release event allowing write thread to exit; assert `active_ops` drops to `0` and retry `DELETE` succeeds (`200`).
   - Repeat existing validation-thread `504` timeout test through the shared helper.
7. **Required Live Verification:** Automated concurrency/cancellation test (not claimed as live Uvicorn unless explicitly executed against Uvicorn).
8. **Acceptance Criteria:**
   - Neither HTTP timeout nor coroutine cancellation can release `active_ops` before either worker thread exits.
   - No duplicate release (counter remains `0`, never negative).
   - No detached task garbage-collection warning or unhandled exception.
9. **Dependencies / Limitations:** Zero new dependencies; `asyncio.to_thread` remains thread-based (cannot preempt blocked OS disk syscalls, which is safely handled by holding the lease until exit).

---

### C. `F4-01` — Windows Subprocess Process-Tree Termination

1. **Finding ID & Severity:** `F4-01` (`PARTIAL`, Medium) — Defect 3.
2. **Root Cause:** On Windows, `_terminate_process()` calls `proc.terminate()` / `proc.kill()`, which terminate only the direct child PID. Descendant (grandchild) processes survive and keep inherited stdout/stderr pipes open (empirically observed ~39s total runtime on `timeout_seconds=0.5` with a `sleep(30)` grandchild).
3. **Affected Files & Functions:**
   - `backend/app/core/subprocess_runner.py` — `_terminate_process()`, `run_safe_subprocess()`, new Windows-only helper `_WinJobObject` and suspended-creation helper `_spawn_windows_contained_process()` (via stdlib `ctypes` `kernel32`).
4. **Proposed Correction:**
   - **Mandatory Win32 Job Object + suspended process-creation sequence (via stdlib `ctypes`, no `subprocess.Popen` race window):**
     - *Why not `subprocess.Popen` + post-spawn assignment:* `subprocess.Popen` starts the primary thread immediately and does not expose the primary thread handle (`hThread`), leaving a race window where the child can spawn descendants before `AssignProcessToJobObject` executes.
     - Execute these seven steps strictly in order:
       1. **Create the Windows Job Object** via `CreateJobObjectW(None, None)` (anonymous handle). Fail immediately if a null handle is returned.
       2. **Configure `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`** (`0x2000`) via `SetInformationJobObject` with `JOBOBJECT_EXTENDED_LIMIT_INFORMATION` (`JobObjectExtendedLimitInformation = 9`) so closing the Job Object handle automatically terminates any remaining contained processes.
       3. **Create the subprocess in a suspended state** via `kernel32.CreateProcessW` with `CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP` (and `CREATE_NO_WINDOW` if appropriate), using:
          - `lpApplicationName` set to the canonical allowlisted executable path and `lpCommandLine` built safely with `subprocess.list2cmdline(args)` (strictly `shell=False` — no command interpreter).
          - Explicit `lpCurrentDirectory` (`cwd`) and sanitized Unicode environment block built strictly from the approved `env` dictionary.
          - Explicit inheritable anonymous pipe handles for `stdin`, `stdout`, and `stderr` via `STARTUPINFOW` (`STARTF_USESTDHANDLES`) with `bInheritHandles=True` (marking *only* the child-side pipe ends inheritable and parent-side ends non-inheritable via `SetHandleInformation` / `os.set_handle_inheritable`), closing the child-side copies in the parent immediately after process creation so EOF is delivered reliably when contained processes exit.
          - `PROCESS_INFORMATION` capturing `hProcess`, `hThread`, and `dwProcessId`.
       4. **Assign the process to the Job Object before allowing execution** via `AssignProcessToJobObject(job_handle, hProcess)`.
       5. **Resume the primary thread only after successful assignment** via `ResumeThread(hThread)` (verifying return value is not `(DWORD)-1`).
       6. **Terminate the Job Object on timeout or output overflow** via `TerminateJobObject(job_handle, exit_code)` (ensuring the parent, grandchildren, and any descendants spawned after resume are terminated together and their inherited pipe handles close immediately).
       7. **Close all process, thread, and Job Object handles reliably across success and failure paths** via `CloseHandle` in guarded `try ... finally` blocks (each handle cleared to `None` immediately after closing to prevent double-close).
   - **Failure handling & ownership guarantees:**
     - **Process creation or setup failure (Steps 1–3):** If `CreateJobObjectW`, `SetInformationJobObject`, pipe setup, or `CreateProcessW` fails, close every handle created so far (including both ends of any allocated pipes) and raise a structured subprocess execution error without leaking handles or starting any process.
     - **Assignment or resume failure (Steps 4–5):** Never resume an unassigned process silently. If `AssignProcessToJobObject` fails (e.g., restricted nested-job host policy or kernel error) or `ResumeThread` fails, immediately call `TerminateProcess(hProcess, 1)` on the still-suspended process, wait briefly for exit, close `hThread`, `hProcess`, `job_handle`, and all pipe handles, log the Windows error code cleanly (without sensitive arguments/paths), and fail closed with a structured error. Do **not** silently fall back to uncontained execution and claim process-tree termination.
     - **Handle ownership & cleanup:** Encapsulate `job_handle`, `hProcess`, `hThread`, and pipe handles in a single owner object with explicit `close()` / context-manager semantics; the parent must keep `hProcess` and `job_handle` open until both `TerminateJobObject` (if triggered) and process wait complete, and close `hThread` promptly after `ResumeThread` (or in failure cleanup).
     - **Timeout and output-overflow races:** Coordinate termination under a per-invocation `threading.Lock` and a single `_terminated` / `_closing` state guard shared by the timeout path, stdout/stderr reader threads (output-limit overflow), and normal-exit cleanup. `TerminateJobObject` executes at most once and strictly *before* `job_handle` / `hProcess` are closed; once a natural exit is observed and handles begin closing, late overflow triggers become safe no-ops rather than operating on closed or recycled handles. Bound reader/writer thread joins so cleanup cannot hang indefinitely.
     - **Descendant process termination:** Because assignment happens while the primary thread is suspended, every descendant process spawned after `ResumeThread` automatically inherits Job Object membership (unless explicitly created with breakaway flags, which are not granted because `JOB_OBJECT_LIMIT_BREAKAWAY_OK` / `JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK` remain unset).
     - **Interface compatibility:** Keep `run_safe_subprocess()` and `run_safe_subprocess_async()` signatures, `SubprocessResult`, bounded `stdin` writing, `max_output_bytes` enforcement (`<= max_output_bytes + 32 KB` chunk-overshoot note retained), `GatewayTimeoutError` (`504`), `OutputLimitExceededError` (`502`), `cwd`, sanitized `env`, and executable-allowlist contracts unchanged. Internally adapt stdout/stderr/stdin pipe I/O to wrapped file descriptors or Python file objects (`msvcrt.open_osfhandle` with explicit single-owner close semantics) so existing reader/writer thread logic stays minimal and consistent.
   - **Rejected alternatives:**
     - `subprocess.Popen` followed by `AssignProcessToJobObject` (leaves a pre-assignment spawn race and lacks `hThread`).
     - `taskkill.exe /T /F` (adds a 3rd allowlisted executable, slower, suffers PID-reuse/parent-exit race).
   - Preserve POSIX `start_new_session=True` + `os.killpg(..., SIGTERM/SIGKILL)`.
5. **Security & Compatibility Implications:**
   - Zero new executables added to `get_default_executable_registry()` (stays strictly `whoami.exe`, `icacls.exe`).
   - Zero new dependencies (uses Python stdlib `ctypes` and `msvcrt`).
   - Eliminates the pre-assignment spawn race, guarantees descendant processes cannot linger or hold inherited pipes open after timeout (`504`) or output overflow (`502`), and prevents uncontained silent fallback.
6. **Required Tests:**
   - Live Windows grandchild timeout test: parent spawns `sleep(30)` grandchild, `timeout_seconds=0.5`; assert `GatewayTimeoutError` raised, wall-clock completion `< 3.0s` (not ~39s!), and grandchild PID is **no longer alive**.
   - Live Windows grandchild output-limit test: grandchild floods stdout past `max_output_bytes`; assert `OutputLimitExceededError` (`502`), fast termination `< 3.0s`, and grandchild PID terminated.
   - Simultaneous timeout + output-overflow race test: verify `TerminateJobObject` runs cleanly without invalid-handle errors or hangs.
   - Unit/mocked fault-injection tests for Step 1–5 failures:
     - `CreateJobObjectW` / `SetInformationJobObject` failure cleans up handles and fails closed.
     - `AssignProcessToJobObject` failure terminates the suspended process, does **not** call `ResumeThread`, closes all handles, and fails closed.
     - `ResumeThread` failure terminates the suspended process, closes all handles, and fails closed.
     - Normal exit closes `hThread`, `hProcess`, `job_handle`, and pipe handles cleanly (zero double-close / invalid-handle warnings).
   - Existing `whoami.exe`, `icacls.exe`, `F4-02`, and `F4-10` tests remain passing.
7. **Required Live Verification:** Re-run the exact live Windows grandchild timeout probe **and** a live Windows grandchild output-limit probe; record actual elapsed seconds, `tasklist` check confirming grandchild termination, and clean normal-exit execution for `whoami.exe` / `icacls.exe`.
8. **Acceptance Criteria:**
   - Windows process creation strictly follows the 7-step Job Object suspended-creation sequence via stdlib `ctypes`.
   - No pre-assignment execution race window and no uncontained silent fallback when assignment fails.
   - All process, thread, Job Object, and pipe handles are closed reliably across success and failure paths without timeout/overflow race errors.
   - Both timeout and output-limit overflow terminate the entire Windows process tree promptly (`< 3.0s` in probes) and close inherited pipes cleanly.
   - Existing `run_safe_subprocess` / `run_safe_subprocess_async` interface and `F4-02`/`F4-10` tests remain passing.
9. **Dependencies / Limitations:** Windows-specific `kernel32` Job Objects via stdlib `ctypes` (`msvcrt` for pipe-handle wrapping). Modern Windows 8+ supports nested Job Objects by default; if executed inside an older or unusually restricted host environment where `AssignProcessToJobObject` is disallowed (or if a child were somehow unable to be reliably contained), the implementation fails closed and documents that limitation explicitly rather than claiming complete process-tree termination. Also note that `CreateProcessW` uses explicit Win32 handle management, which must be carefully verified under Python 3.13 on Windows (and POSIX behavior remains mock-only on this host).

---

### D. `F4-05` — Windows ACL Verification & Deterministic Hardening Order

1. **Finding ID & Severity:** `F4-05` (`PARTIAL`, Low-Medium) — Defect 4.
2. **Root Cause:**
   - `inspect_windows_dacl()` reads `sid_offset` and calls `ConvertSidToStringSidW` *before* verifying `header.AceType in (0, 1)`.
   - `verify_windows_dacl()` verifies `is_protected`, `ace_type == 0`, and allowed SID set, but does **not** check `ACCESS_MASK` or `(OI)(CI)` `AceFlags` on directories.
   - `_apply_and_verify_windows_acl()` runs `icacls /reset` *before* `/inheritance:r /grant:r`, briefly re-exposing inherited parent ACEs on pre-existing directories.
3. **Affected Files & Functions:**
   - `backend/app/core/storage.py` — `inspect_windows_dacl()`, new `inspect_windows_dacl_detailed()`, `verify_windows_dacl()`, `_apply_and_verify_windows_acl()`.
   - `backend/app/core/subprocess_runner.py` — `_validate_icacls_args()` (allow `/remove:g *<SID>` and `/remove:d *<SID>` strictly with validated SIDs).
4. **Proposed Correction:**
   - **Preserve approved `whoami.exe` + `icacls.exe` decision:**
     1. In `inspect_windows_dacl_detailed(path)`, return `(is_protected, [(ace_type, ace_flags, ace_mask, sid_str), ...])`. Check `if header.AceType not in (0, 1):` **before** computing `p_sid` or calling `ConvertSidToStringSidW` — immediately record non-standard ACE types so verification rejects them safely. (Keep `inspect_windows_dacl()` returning `(is_protected, [(ace_type, sid_str), ...])` as a thin wrapper for backward compatibility.)
     2. In `verify_windows_dacl(path, allowed_sids, *, is_dir: bool = True)`:
        - Require `is_protected == True`.
        - Require every ACE has `ace_type == 0` (no Deny or non-standard ACEs).
        - Require every SID is in `allowed_sids` and not in `_BROAD_GROUP_SIDS`, and `allowed_sids == found_sids`.
        - Require full-control access mask: `(ace_mask & 0x1F01FF) == 0x1F01FF` (`FILE_ALL_ACCESS` — note: check `GENERIC_ALL` `0x10000000` is mapped to `0x1F01FF` on NTFS DACLs).
        - When `is_dir=True`, require `(ace_flags & 0x03) == 0x03` (`OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE`, i.e., `(OI)(CI)`).
     3. **Eliminate the `/reset` inheritance window:**
        - Step 1: Run `icacls.exe <path> /inheritance:r /grant:r *<USER_SID>:<inh>F /grant:r *S-1-5-18:<inh>F /grant:r *S-1-5-32-544:<inh>F` **first** (disables inheritance immediately without ever re-enabling broad inherited ACEs!).
        - Step 2: Inspect the DACL; for any remaining unexpected explicit Allow (`ace_type == 0`) or Deny (`ace_type == 1`) SID not in `allowed_sids`, remove it explicitly with `icacls.exe <path> /remove:g *<BAD_SID>` or `/remove:d *<BAD_SID>` (strictly SID-validated in `_validate_icacls_args`).
        - Step 3: Call `verify_windows_dacl(resolved, allowed_sids, is_dir=is_dir)`; fail closed with `StoragePermissionError` (`503`) if anything fails.
   - Alternative noted (not selected to preserve approved `icacls.exe` decision): atomic Win32 `SetNamedSecurityInfoW` + `SetEntriesInAclW`.
5. **Security & Compatibility Implications:**
   - Removes the brief `/reset` inheritance exposure window on pre-existing directories.
   - Prevents wrong-offset parsing on exotic ACE types.
   - Confirms not just *who* has access, but *what rights* and *inheritance flags* are actually set.
   - Preserves fail-closed behavior and exact 3-SID allowlist.
6. **Required Tests:**
   - Live Windows ACL test on directory pre-polluted with explicit `Users` Allow + `Guests` Deny: verify both removed, `protected=True`, `ace_type == 0`, exact 3 SIDs, `FILE_ALL_ACCESS` mask, and `(OI)(CI)` flags.
   - Live Windows ACL test on an individual file (`is_dir=False`) verifying `FILE_ALL_ACCESS` mask without requiring `(OI)(CI)`.
   - Unit test simulating non-standard `ace_type` (e.g., `9` callback ACE) rejected before SID conversion.
   - Unit test simulating insufficient `ACCESS_MASK` (e.g., read-only `0x120089`) and missing `(OI)(CI)` flags failing verification.
   - Unit test confirming `/validate_icacls_args` rejects invalid `/remove` flags (non-SID targets).
   - Existing `Everyone` Deny fail-closed test preserved.
7. **Required Live Verification:** Live Windows probe verifying pre-polluted dir (Allow + Deny) and live Uvicorn session directory DACL including mask and `(OI)(CI)` flags.
8. **Acceptance Criteria:**
   - No `/reset` call in `_apply_and_verify_windows_acl()`.
   - Non-standard ACEs rejected before `ConvertSidToStringSidW`.
   - Mask and directory inheritance flags verified live.
   - Failure paths raise `503 StoragePermissionError`.
9. **Dependencies / Limitations:** Zero new dependencies; POSIX `chmod 0700/0600` remains mock-verified on Windows host.

---

### E. Additional Security and Reliability Findings

#### E1. `F4-04` (Defect 5, Low) — Session lock held during sync ACL calls & lazy cleanup; `submit_job` note
1. **Finding ID & Severity:** `F4-04` (Low).
2. **Root Cause:** `SessionManager.create_session()` executes synchronous `ensure_secure_directory()` (spawning `whoami.exe`/`icacls.exe`) while holding `self._lock`; lazy expiry runs `remove_tree_safe()` synchronously on the event loop; `JobManager.submit_job()` relies on callers to hold a session lease.
3. **Affected Files & Functions:**
   - `backend/app/services/session_manager.py` — `create_session()`, `acquire_operation()`, `get_session()`.
   - `backend/app/services/job_manager.py` — `submit_job()` docstring/contract note (do not couple `JobManager` tightly to `SessionManager` unnecessarily, avoiding lock/circular coupling).
4. **Proposed Correction:**
   - In `create_session()`: check capacity under `self._lock`, generate UUIDv4 and prepare paths, **release lock**, run `ensure_secure_directory()` + `mkdir()` + `atomic_write_json()` via `asyncio.to_thread()`, then re-acquire `self._lock` to re-check capacity (cleaning up the new dir if capacity filled concurrently) and register the session.
   - In `acquire_operation()` / `get_session()`: run `remove_tree_safe()` via `asyncio.to_thread()` (outside `self._lock`).
   - Document explicitly on `JobManager.submit_job()` that future session-job API endpoints **must** invoke `submit_job()` inside `SessionManager.use_session()`.
5. **Security & Compatibility Implications:** Prevents event-loop blocking and lock contention during concurrent Windows session creation; no API change.
6. **Required Tests:** Concurrent session creation + capacity enforcement test (`max_active_sessions` respected even when ACL creation runs concurrently).
7. **Required Live Verification:** Basic concurrent `POST /sessions` responsiveness check.
8. **Acceptance Criteria:** No synchronous subprocess or recursive `rmtree()` executes while holding `SessionManager._lock` or blocking the event loop.
9. **Dependencies / Limitations:** Zero new dependencies.

#### E2. `F4-19` (Defect 6a, Low-Medium) — Bearer credentials accepted when `auth_mode="cookie"`
1. **Finding ID & Severity:** `F4-19` (Low-Medium).
2. **Root Cause:** `resolve_principal()` (`security.py:481-505`) checks `Authorization: Bearer` unconditionally before checking `if settings.auth_mode == "cookie":`, allowing bearer tokens even in strict cookie-only mode if bearer pools are populated.
3. **Affected Files & Functions:**
   - `backend/app/core/security.py` — `resolve_principal()`.
4. **Proposed Correction:**
   - Only evaluate `Authorization: Bearer` when `settings.auth_mode != "cookie"`. In `auth_mode="cookie"`, authenticate strictly via cookie credentials (rejecting requests lacking a valid auth cookie even if a Bearer header is supplied, preserving strict credential separation).
   - Keep `auth_mode="none"` (localhost) able to accept explicit operator Bearer tokens for privileged operator routes (`GET/POST /api/v1/jobs/{id}`).
5. **Security & Compatibility Implications:** Tightens strict `cookie` mode separation; no impact on localhost or `bearer` mode deployments.
6. **Required Tests:** In `auth_mode="cookie"` with both `cookie_auth_tokens` and `api_bearer_tokens` configured, assert sending `Authorization: Bearer <valid_bearer_tok>` without a valid auth cookie returns `401`.
7. **Required Live Verification:** Covered by automated TestClient test.
8. **Acceptance Criteria:** Cookie mode rejects bearer-only authentication with `401`; localhost operator bearer auth continues passing.
9. **Dependencies / Limitations:** Zero new dependencies. Also note `api_principal_tokens` single-token-per-principal limitation (zero-downtime dual-token rotation remains out of Stage 5 scope).

#### E3. `F4-06` (Defect 6b, Low) — `X-Forwarded-For` leftmost IP parsing when `trusted_proxies` is set
1. **Finding ID & Severity:** `F4-06` (Low).
2. **Root Cause:** `_resolve_client_key()` returns `forwarded.split(",", 1)[0].strip()` when `peer_host in trusted_proxies`. Behind a single trusted reverse proxy, the leftmost entry can be spoofed by the client.
3. **Affected Files & Functions:**
   - `backend/app/core/security.py` — `_resolve_client_key()`.
4. **Proposed Correction:**
   - Walk `X-Forwarded-For` from **right to left** and return the first valid IP that is **not** in `trusted_proxies` (falling back to `peer_host` if all entries are trusted or malformed).
   - Validate candidate IP with `ipaddress.ip_address()` so spoofed garbage headers cannot pollute rate-limit buckets.
5. **Security & Compatibility Implications:** Zero change when `trusted_proxies=()` (default). Prevents IP spoofing when `trusted_proxies` is enabled in future reverse-proxy deployments.
6. **Required Tests:** Unit tests with `trusted_proxies=("10.0.0.1",)`: spoofed `X-Forwarded-For: 1.2.3.4, 203.0.113.9` resolves to `203.0.113.9`; multi-hop trusted chain skips all trusted hops; invalid IP falls back to `peer_host`; untrusted peer ignores header entirely.
7. **Required Live Verification:** Unit tested (no reverse proxy in local dev).
8. **Acceptance Criteria:** Rightmost untrusted valid IP returned; invalid entries ignored; untrusted peers cannot spoof keys.
9. **Dependencies / Limitations:** Zero new dependencies.

#### E4. `F4-18` (Defect 6c, Low) — Missing `/app/` prefix in `_POSIX_SENSITIVE_PATH_RE`
1. **Finding ID & Severity:** `F4-18` (Low).
2. **Root Cause:** `_POSIX_SENSITIVE_PATH_RE` matches `tmp|var|home|Users|etc|proc|opt|root` but omits `/app/` (common container deployment path).
3. **Affected Files & Functions:**
   - `backend/app/core/logging.py` — `_POSIX_SENSITIVE_PATH_RE`.
4. **Proposed Correction:**
   - Add `app|srv` to `_POSIX_SENSITIVE_PATH_RE` (`/(?:tmp|var|home|Users|etc|proc|opt|root|app|srv)/[^\s\"')},;]*`).
5. **Security & Compatibility Implications:** Scrubs container app paths from error details without altering valid API endpoint URLs (`/api/v1/...` is unaffected).
6. **Required Tests:** Assert `/app/backend/secret.txt` is scrubbed to `[REDACTED_PATH]` while `/api/v1/health` is untouched.
7. **Required Live Verification:** Unit tested.
8. **Acceptance Criteria:** `/app/...` and `/srv/...` scrubbed; `/api/v1/...` preserved.
9. **Dependencies / Limitations:** Zero new dependencies.

---

### F. Documentation & Traceability Corrections

1. **Finding ID & Severity:** Documentation accuracy (Low).
2. **Root Cause:**
   - `STAGE5_IMPLEMENTATION_REPORT.md` line 80 (`F4-09`) inaccurately reads *"Verified live with slow monkeypatched validation thread returning `504`"* (it was an automated `TestClient` + monkeypatch test, not live Uvicorn).
   - `STAGE5_IMPLEMENTATION_REPORT.md` and `STAGE5_REQUIREMENT_TRACEABILITY.csv` statuses for `F4-01`, `F4-04`, `F4-05`, `F4-06`, and `F4-19` must reflect the post-correction verification state and clearly distinguish **Live verified**, **Automated/TestClient verified**, **Mock verified**, and **Not verified**.
3. **Affected Files:**
   - `Documentation/Phase4/Stage5/STAGE5_IMPLEMENTATION_REPORT.md`
   - `Documentation/Phase4/Stage5/STAGE5_REQUIREMENT_TRACEABILITY.csv`
   - `Documentation/Phase4/Stage5/STAGE5_TEST_EVIDENCE.md`
4. **Proposed Correction:** Update all three deliverables *after* corrections are implemented and re-verified, keeping clear labels (`LIVE VERIFIED`, `AUTOMATED TEST VERIFIED`, `MOCK VERIFIED`, `NOT VERIFIED`). Preserve `STAGE5_INDEPENDENT_REVIEW_REPORT.md` unmodified as historical audit evidence.
5. **Acceptance Criteria:** Zero inflated verification claims; every CSV row matches exact test names and observed outcomes.

---

## 3. Files Expected to Change (After Approval)

**Source files (7):**
- `backend/app/api/sessions.py` *(A, B)*
- `backend/app/core/subprocess_runner.py` *(C, D)*
- `backend/app/core/storage.py` *(D)*
- `backend/app/services/session_manager.py` *(E1)*
- `backend/app/services/job_manager.py` *(E1 docstring note only)*
- `backend/app/core/security.py` *(E2, E3)*
- `backend/app/core/logging.py` *(E4)*

**Test files (5):**
- `backend/tests/test_concurrency_and_isolation.py` *(A, B, E1, E2)*
- `backend/tests/test_subprocess_runner.py` *(C, D)*
- `backend/tests/test_sessions_and_storage.py` *(D)*
- `backend/tests/test_uploads_and_security.py` *(E3)*
- `backend/tests/test_config_and_errors.py` *(E4)*

**Documentation files updated post-implementation (3):**
- `Documentation/Phase4/Stage5/STAGE5_IMPLEMENTATION_REPORT.md`
- `Documentation/Phase4/Stage5/STAGE5_REQUIREMENT_TRACEABILITY.csv`
- `Documentation/Phase4/Stage5/STAGE5_TEST_EVIDENCE.md`

*(7 source files, 5 test files, 3 documentation updates; 0 dependency files, 0 frontend/dataset/archive files.)*

---

## 4. Retained Unresolved Risks & Environmental Limitations

- **`F4-20` (`NOT VERIFIED`):** `pip-audit`/`safety` are not installed in `backend\.venv`; Python CVE scanning remains unverified unless separately approved.
- **`F4-11` / `F4-12` (`PARTIAL`):** Tier 2 `cv2`/`numpy` remain absent from `backend\.venv`, so live `GET /api/v1/ready` continues returning `503` `unavailable` honestly. `storage` remains boolean `storage_ok` / `checks.storage` for SRS API-02 compatibility. No GPU/CUDA/PyTorch/Tesseract runtime verification.
- **`F4-14` (`PARTIAL`):** Cooperative asyncio cancellation cannot instantaneously preempt blocking in-process C/CV/CUDA extensions.
- **POSIX `0700`/`0600`:** Remains mock-only on this Windows host (`NOT VERIFIED` on live POSIX).
- **`F4-15` operational note:** `api_principal_tokens` maps one token per principal (no dual-token zero-downtime rotation list).
- **Pre-existing `StarletteDeprecationWarning`:** Retained from Phase 2 (`starlette==1.10.0` + pinned `httpx==0.29.0`).

---

## 5. Verification Plan (Post-Implementation)

1. `ruff check .` (0 errors) and `ruff format --check app tests` (all formatted).
2. Complete backend `python -m pytest -v` (all existing 56 + new corrective tests passing, 0 failed, 0 skipped without documented OS reason).
3. `python -m pip check` (`No broken requirements found.`).
4. Live Windows grandchild timeout **and** output-limit probes (`< 3.0s` exit, grandchild PID dead), plus fault-injection verification of suspended Job Object creation/assignment/resume failure cleanup.
5. Live Windows ACL probe (pre-polluted Allow + Deny + mask + `(OI)(CI)` flags + live Uvicorn session dir).
6. Live Uvicorn HTTP smoke suite (preserving exact `GET /`, `/health`, `/ready` `503`, session/upload/get/delete, security rejections).
7. Re-audit readiness for a subsequent independent Stage 5 closure review.

---

## 6. Approval Gate

This correction plan addresses all findings from `STAGE5_INDEPENDENT_REVIEW_REPORT.md` with no source code, test, dependency, or unrelated file modifications. **Awaiting explicit user approval before implementing these corrections.**
