# Document Scanner App V2 — Phase 4 Stage 5 Formal Closure Review Report

**Review Type:** Final Formal Closure Review (Read-Only)  
**Project Root:** `D:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2`  
**Governing Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.4.docx` (unchanged)  
**Date:** 2026-12-25  
**Source / Test / Dependency Modifications:** None  
**Closure Decision:** **`APPROVED — STAGE 5 CLOSED`**

---

## 1. Closure Review Scope and Methodology

Reviewed the complete contents of all seven authoritative Stage 5 documents:

1. `Documentation/Phase4/Stage5/STAGE5_CORRECTION_PLAN.md` *(Stage B plan, approved 2026-12-25)*
2. `Documentation/Phase4/Stage5/STAGE5_REVIEW_CORRECTION_PLAN.md` *(post-review correction plan, approved 2026-12-25)*
3. `Documentation/Phase4/Stage5/STAGE5_INDEPENDENT_REVIEW_REPORT.md` *(first review: `RETURN FOR CORRECTIONS`)*
4. `Documentation/Phase4/Stage5/STAGE5_IMPLEMENTATION_REPORT.md`
5. `Documentation/Phase4/Stage5/STAGE5_REQUIREMENT_TRACEABILITY.csv`
6. `Documentation/Phase4/Stage5/STAGE5_TEST_EVIDENCE.md`
7. `Documentation/Phase4/Stage5/STAGE5_SECOND_INDEPENDENT_REVIEW_REPORT.md` *(second review: `APPROVE FOR STAGE 5 CLOSURE REVIEW`)*

Also performed a read-only presence check of the residual `%TEMP%` directory created during the second independent review's live `Everyone` Deny probe. No source code, tests, dependencies, datasets, archives, frontend files, ACLs, or Git state were modified.

---

## 2. Review of Original Stage 4 Findings (`F4-01`–`F4-20`)

*Baseline note:* As documented since Stage A, `Documentation/Phase4/` contains no separate Stage 4 audit report file (only `Stage3/` and `Stage5/`). All twenty findings (`F4-01`–`F4-20`) were verified directly against actual backend source code across Stage A, Stage B, and both independent reviews.

| Finding Group | IDs | Final Status | Closure Basis |
|---|---|---|---|
| **Subprocess security & bounded I/O** | `F4-01`, `F4-02`, `F4-10` | `PASS` | Bounded `16 KB` chunk readers, `502`/`504`/`503` separation, strict canonical allowlist (`whoami.exe`, `icacls.exe` only), SID-validated `/remove:g` & `/remove:d`, `ALLOWED_EXTRA_ENV_KEYS`, and mandatory 7-step Win32 Job Object suspended creation verified live. |
| **Artifact & job retention safety** | `F4-03`, `F4-13` | `PASS` | Explicit `allowed_workspace`, symlink/traversal/root/dir rejection, re-validation on cleanup, periodic terminal-only job reaper. |
| **Session lease & concurrency lifecycle** | `F4-04`, `F4-09`, `F4-16` | `PASS` | `_LeaseReleasingFileResponse` guarantees idempotent release across success/disconnect/send error/cancel/background failure; `_run_thread_holding_lease()` shields both image validation and `atomic_write_bytes`; off-lock provisioning & removal via `asyncio.to_thread()`; `submit_job()` contract documented; independent timeout domains preserved. |
| **Windows NTFS ACL hardening** | `F4-05` | `PASS` *(Windows)* / `NOT VERIFIED` *(live POSIX)* | `/reset` window eliminated; `AceType in (0, 1)` checked before mask/SID offsets; `FILE_ALL_ACCESS` (`0x1F01FF`) and directory `(OI)(CI)` (`0x03`) verified live on pre-polluted dir, inherited child file, and live Uvicorn session dir; `Everyone` Deny fails closed (`503`). |
| **Rate limiting, docs & middleware** | `F4-06`, `F4-08` | `PASS` | Bounded `rate_limit_max_buckets + 1` with single separate shared overflow bucket, right-to-left IP-validated `X-Forwarded-For` for `trusted_proxies`, remote docs off by default (`allow_remote_docs=True` opt-in). |
| **Logging & error privacy** | `F4-07`, `F4-18` | `PASS` | Recursive redaction (depth 8, cycles, bytes/memoryview, custom objects), `/app/` & `/srv/` scrubbing preserving `/api/v1/health`, generic 5xx responses, security headers on error responses. |
| **User isolation & cookie auth** | `F4-15`, `F4-19` | `PASS` | Full 64-char SHA-256 subject digests, explicit principal mappings, duplicate cross-role token rejection, separated cookie vs bearer pools, `auth_mode="cookie"` strictly ignores Bearer auth (`401`), CSRF & `Secure`/`HttpOnly`/`SameSite` enforced. |
| **Pillow bomb guard** | `F4-17` | `PASS` | No global `Image.MAX_IMAGE_PIXELS` mutation; per-app header pixel limit before `img.load()`. |
| **Readiness & capability states** | `F4-11`, `F4-12` | `PARTIAL` *(environmental)* | 6-state model and exception isolation verified; live `.venv` omits Tier 2 `cv2`/`numpy` (`503 not_ready`) and GPU/CUDA/PyTorch/Tesseract are excluded from Phase 4. |
| **Blocking native cancellation** | `F4-14` | `PARTIAL` *(architectural)* | Cooperative asyncio cancellation limit accurately documented; external binaries use killable subprocess isolation. |
| **Python dependency CVE scan** | `F4-20` | `NOT VERIFIED` | `pip-audit`/`safety` not installed; installation prohibited without approval. Stage A read-only frontend `npm audit` = `0` vulnerabilities. |

---

## 3. Assessment of Approved Corrections & Both Independent Reviews

- **Stage B corrections (`STAGE5_CORRECTION_PLAN.md`):** Implemented across 14 source files, 2 new test files, and 4 updated test files with zero dependency additions.
- **First independent review (`STAGE5_INDEPENDENT_REVIEW_REPORT.md`):** Issued `RETURN FOR CORRECTIONS`, identifying concrete defects in `F4-04` (`FileResponse` `BackgroundTask` lease leak; unshielded `atomic_write_bytes` thread), `F4-01` (Windows grandchild survival), `F4-05` (`ace_type` guard order, missing mask/`(OI)(CI)` checks, `/reset` window), plus `E1`–`E4` and Group `F` wording accuracy.
- **Post-review corrections (`STAGE5_REVIEW_CORRECTION_PLAN.md`):** Implemented across 7 source files, 5 test files, and 3 updated docs, strictly following all approved decisions including the mandatory 7-step Win32 Job Object suspended process-creation sequence.
- **Second independent review (`STAGE5_SECOND_INDEPENDENT_REVIEW_REPORT.md`):** Independently verified source code, Win64 `ctypes` struct sizes, live grandchild timeout (`0.525s`) & overflow (`0.093s`), live ACLs + inherited child file + `Everyone` Deny fail-closed (`503`), live Uvicorn HTTP regression, Ruff, `pip check`, and `71/71` pytest tests. Found **zero High, Medium, or blocking defects** and issued **`APPROVE FOR STAGE 5 CLOSURE REVIEW`**.

---

## 4. Verification Evidence Assessment

| Check | Label | Result |
|---|---|---|
| `ruff check .` | `AUTOMATED TEST VERIFIED` | `PASS` (`All checks passed!`) |
| `ruff format --check app tests` | `AUTOMATED TEST VERIFIED` | `PASS` (`26 files already formatted`) |
| `python -m pip check` | `AUTOMATED TEST VERIFIED` | `PASS` (`No broken requirements found.`) |
| `python -m pytest -q` (second review) | `AUTOMATED TEST VERIFIED` | `PASS` (`71 passed, 0 failed, 0 skipped, 1 warning in 8.93s`) |
| Win64 `ctypes.sizeof()` ABI check | `LIVE VERIFIED` | `PASS` (`144 / 24 / 104 / 24` bytes) |
| Windows grandchild timeout (`0.5s`) | `LIVE VERIFIED` | `PASS` (`504 subprocess_timeout`, `0.525s`, PID `14704` dead) |
| Windows grandchild overflow (`64 KB`) | `LIVE VERIFIED` | `PASS` (`502 subprocess_output_limit_exceeded`, `0.093s`, PID `16856` dead) |
| Job Object Steps 1–5 fault injection | `MOCK VERIFIED` | `PASS` (`4/4` fail closed; no `ResumeThread` on assignment failure) |
| Windows ACL (pre-polluted Allow+Deny + child file) | `LIVE VERIFIED` | `PASS` (`protected=True`, `ace_type=0`, exact 3 SIDs, `0x3`, `0x1f01ff`; child inherited `0x10`, `0x1f01ff`, exact 3 SIDs) |
| Windows `Everyone` Deny fail-closed | `LIVE VERIFIED` | `PASS` (`503 storage_permission_error`) |
| Live Uvicorn HTTP regression | `LIVE VERIFIED` | `PASS` (`/` `200`, `/health` `200`, `/ready` `503`, bad Host `400`+`nosniff`, bad Origin `403`, session dir DACL verified, upload/get/delete OK, `dir_exists=False`) |
| Python CVE scan (`F4-20`) | `NOT VERIFIED` | `pip-audit`/`safety` not installed |
| Live POSIX permissions / `killpg` | `NOT VERIFIED` | Windows host OS |
| Live CUDA / PyTorch / Tesseract | `NOT VERIFIED` | Out of Phase 4 scope |

Verification labels are consistent across `STAGE5_IMPLEMENTATION_REPORT.md`, `STAGE5_REQUIREMENT_TRACEABILITY.csv`, `STAGE5_TEST_EVIDENCE.md`, and `STAGE5_SECOND_INDEPENDENT_REVIEW_REPORT.md`. The prior Stage B `"Verified live"` inaccuracy for `F4-09` has been corrected.

---

## 5. Disposition of the Four Low-Severity Observations

| # | Observation | Location | Disposition | Rationale |
|---|---|---|---|---|
| 1 | Unused `raw_handles_to_close: list[int] = []` | `subprocess_runner.py:602` | **Acceptable documented residual issue** | Zero runtime or security impact (empty list unpacked into cleanup tuple). Clean up during future maintenance. |
| 2 | Rare `os.fdopen` descriptor leak after `msvcrt.open_osfhandle` | `subprocess_runner.py:811-822` | **Acceptable documented residual issue** | Reachable only if `os.fdopen()` fails immediately after `open_osfhandle()` succeeds (e.g., extreme OOM/EMFILE). Zero normal-path or security-boundary impact; add inner `try/except os.close(fd)` in a future refactor. |
| 3 | Unused `/reset` branch in `_validate_icacls_args()` | `subprocess_runner.py:171-172` | **Acceptable documented residual issue** | Accepts only exact `[target, "/reset"]` for already-validated absolute non-traversal paths; `storage.py` no longer calls `/reset`. Remove dead allowlist branch in a future hardening pass. |
| 4 | Synchronous `start()` ACL check & error-handler `exists()` check | `session_manager.py:123, 242` | **Acceptable documented residual issue** | `start()` runs once at startup outside any lock; `session_dir.exists()` executes only on provisioning error outside any lock. Neither impacts runtime request concurrency. |

**Zero** observations constitute closure blockers or require code changes prior to closing Stage 5.

---

## 6. Residual Temporary Directory Disposition

- **Path:** `C:\Users\kunal\AppData\Local\Temp\stage5_rev2_http_0tkenxjz\locked`
- **Read-only status check:** `parent_exists=True`, `locked_exists=True` (not modified or deleted during closure review).
- **Origin & contents:** Empty temp directory created by the second independent review's live `Everyone:(OI)(CI)F` Deny fail-closed probe. Contains zero project, user, image, or secret data and sits outside the project repository in `%TEMP%`.
- **Safe cleanup assessment:** Non-elevated removal failed because the explicit `Everyone` Deny ACE blocks `WRITE_DAC` / deletion. Per scope rules, its ACL was **not** weakened.
- **Disposition:** **Operational follow-up for the user (non-blocking).** When convenient, the user may remove it from an elevated Administrator terminal after restoring owner access, without affecting the project workspace.

---

## 7. Retained Residual Risks and Limitations

These items remain explicitly open and are **NOT** converted to `PASS`:

1. **`F4-20` (`NOT VERIFIED`):** Python dependency CVE scan (`pip-audit`/`safety` not installed).
2. **`F4-11` / `F4-12` (`PARTIAL` / `NOT VERIFIED`):** Tier 2 `cv2`/`numpy` absent from `backend\.venv` (live `/api/v1/ready` returns `503 not_ready`); CUDA/PyTorch/Tesseract runtime verification not performed in Phase 4.
3. **`F4-14` (`PARTIAL`):** Cooperative asyncio cancellation cannot instantaneously preempt blocking in-process C/CV/CUDA extensions.
4. **Live POSIX permissions & `os.killpg` (`NOT VERIFIED`):** Host OS is Windows; POSIX branches verified via mock/code inspection only.
5. **Windows nested-job restricted host:** Handled fail-closed (`503 subprocess_job_assign_failed`).
6. **`F4-15` operational note:** `api_principal_tokens` maps one token per principal (no zero-downtime dual-token rotation).
7. **Pre-existing `StarletteDeprecationWarning`:** Retained from Phase 2 pinned `starlette==1.10.0` + `httpx==0.29.0`.
8. **Single-process in-memory state:** Sessions, jobs, and rate-limit buckets are non-durable across restarts.

---

## 8. Requirement Traceability & Scope Compliance

- **SRS v1.4 compliance:** All Phase 4 Stage 5 security, isolation, session, job, subprocess, ACL, logging, error-handling, and readiness requirements (`API-01`–`API-07`, `API-25`/`26`, `F172`–`F176`, `SEC-01`–`SEC-13`, `SEC-16`, `SEC-17`, `NFR-10`, `NFR-11`) are accounted for accurately in `STAGE5_REQUIREMENT_TRACEABILITY.csv` with honest `PASS`, `PARTIAL`, and `NOT VERIFIED` statuses.
- **Dependencies:** `backend/requirements.txt` (6 direct pinned) and `backend/requirements-dev.txt` (3 direct pinned) unchanged; `pip check` clean; zero installs or upgrades.
- **Architecture & protected assets:** FastAPI modular monolith preserved (`backend/app/services/job_manager.py` remains in place); no frontend, dataset, archive, SRS v1.4, or Git modifications occurred.

---

## 9. Final Closure Recommendation

**`APPROVED — STAGE 5 CLOSED`**

All mandatory Stage 5 closure criteria are satisfied, both independent review cycles are complete, all verified defects are resolved and independently reproduced (`71/71` passing, Ruff green, `pip check` clean, live Windows Job Object & ACL & Uvicorn HTTP checks passing), zero blocking defects remain, and all residual risks, low-severity observations, environmental limitations, and the `%TEMP%` follow-up item are transparently documented.

Phase 4 Stage 5 is formally **CLOSED**. Carry the documented residual limitations (`F4-20` CVE scan, Tier 2 `cv2`/`numpy` integration, live POSIX check, and future low-severity housekeeping items) into subsequent phases.
