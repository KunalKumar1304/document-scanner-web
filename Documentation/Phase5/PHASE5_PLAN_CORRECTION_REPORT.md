# Document Scanner App V2 — Phase 5 Plan Correction Report

**Date:** 2026-12-25  
**Source Findings Report:** [PHASE5_REVISED_PLAN_VERIFICATION_REPORT.md](PHASE5_REVISED_PLAN_VERIFICATION_REPORT.md) *(overall verdict: `FAIL`, 11 findings: 0 Critical, 4 High, 5 Medium, 2 Low)*  
**Corrected Target Document:** [PHASE5_IMPLEMENTATION_PLAN.md](PHASE5_IMPLEMENTATION_PLAN.md) *(567 lines; updated from 538 lines)*  
**Governing Baseline:** [Document_Scanner_App_V2_SRS_v1.3.docx](../Document_Scanner_App_V2_SRS_v1.3.docx) *(unchanged)*  
**Status:** **`READY FOR INDEPENDENT RE-VERIFICATION`** *(does **not** claim independent verification pass or Phase 5 approval)*

---

## 1. Summary of Applied Corrections (All 11 Findings)

### High Severity (4)

| Finding | Ref | Correction Applied | Sections Updated in `PHASE5_IMPLEMENTATION_PLAN.md` |
|---|---|---|---|
| **`H-01`** | **`C-01`** | Removed all `"optionally"` / `"should be executed"` contradictions around the two-image single-session live smoke test. Made the test **explicitly mandatory** with an 8-step execution procedure and expected results covering: `/health` (`200`), `/ready` (`503 not_ready` while liveness stays `Connected`), `POST /sessions` (`201`), initial upload (`201`/`200`), second upload into same session with both images readable (`200`/`200`), failed/invalid replacement leaving active image intact (`415`/`422` + `200`), selective delete of Image 1 leaving Image 2 readable (`404`/`200`), and final cleanup (`200`/`200`). | Sec. 2.1 (`F08`), Sec. 5.3, Sec. 7.2 (8-step table/list), Sec. 9 (`R-13`), Sec. 10 (item 2), Sec. 11 (Stage 4), Sec. 12 |
| **`H-02`** | **`C-03`** | Explicitly documented that browser-side `AbortController` cancellation or client timeout **does not guarantee server-side cancellation or rollback**; explained the response-loss race after backend commit, resulting possibility of **orphaned session images**, preservation of `previousImage` (never deleted prematurely before `201 Created`), and **session TTL expiration (30 min idle / 4 hr max) / explicit session deletion** as the accepted residual-risk mitigation. Added risk entry **`R-15`**. | Sec. 2.1 (`F08`), Sec. 3.2 (`useDocumentUpload.ts`), Sec. 5.3 (*Upload Abort / Timeout Server-Commit Race*), Sec. 7.1 (`useDocumentUpload.test.tsx`), Sec. 9 (`R-15`), Sec. 10 (item 2), Sec. 11 (Stage 3), Sec. 12 |
| **`H-03`** | **`C-04`** | Required `SessionContext.ensureSession()` to use a **single-flight** in-flight `Promise<string>` ref so concurrent callers share exactly one `POST /api/v1/sessions` request (resolving all waiters to the same `sessionId` on success; propagating error and clearing the ref in `finally` on failure so retries succeed). Added explicit automated concurrency test requirement to `SessionContext.test.tsx`. | Sec. 3.1 (diagram), Sec. 3.2 (`SessionContext.tsx`), Sec. 5.1, Sec. 5.4 (item 6), Sec. 7.1 (`SessionContext.test.tsx`), Sec. 10 (item 2), Sec. 11 (Stage 1) |
| **`H-04`** | **`C-05`** | Specified complete timeout and cancellation semantics in `api.ts`: (a) pre-aborted external `AbortSignal` short-circuits before `fetch()` with `isAborted: true, isTimeout: false`; (b) exclusive error classification distinguishing caller cancellation (`isAborted: true`, suppressed in UI — never reported as ordinary API failure) from client timeout (`isTimeout: true`, retryable error); (c) mandatory `clearTimeout(timeoutId)` and `signal.removeEventListener('abort', ...)` inside `finally`. Added explicit test coverage in `api.test.ts` and `useDocumentUpload.test.tsx`. | Sec. 3.2 (`src/services/api.ts`), Sec. 5.4 (item 6), Sec. 7.1 (`api.test.ts`, `useDocumentUpload.test.tsx`), Sec. 10 (item 3), Sec. 11 (Stage 1) |

### Medium Severity (5)

| Finding | Ref | Correction Applied | Sections Updated in `PHASE5_IMPLEMENTATION_PLAN.md` |
|---|---|---|---|
| **`M-01`** | **`C-02`** | Standardized privacy statement verbatim across specification, test matrix, and acceptance criteria: *"Images are sent to the configured Document Scanner backend for processing. The Phase 5 frontend does not directly call external AI or third-party services. Any downstream processing depends on the backend deployment and configuration."* Explicitly noted the frontend cannot control backend host placement or downstream processing. | Sec. 3.2 (`AppShell.tsx`), Sec. 5.5, Sec. 7.1 (`ScannerWorkspace.test.tsx`), Sec. 10 (item 2), Sec. 11 (Stage 2) |
| **`M-02`** | **`C-06`** | Changed SRS v1.3 `F01` status from `Ready` to **`PARTIAL`** (live Phase 4 backend supports `JPEG`/`PNG`/`WEBP` only; BMP/TIFF are unavailable and remain unresolved/deferred pending baseline reconciliation). Explicitly stated **full SRS v1.3 `F01` completion is not claimed in Phase 5**. | Sec. 2.1 (`F01`), Sec. 9 (`R-01`), Sec. 10 (item 2), Sec. 11 (Stage 3), Sec. 12 |
| **`M-03`** | **`C-07`** | Added mandatory **deployment and reverse-proxy CSP header verification** before release to any environment injecting headers outside the repository; retained SHA-256 `'hash'` or per-response `'nonce'` authorization for the minimal inline pre-paint theme script; explicitly rejected `'unsafe-inline'`. | Sec. 6.3 (item 3), Sec. 7.2, Sec. 9 (`R-05`), Sec. 10 (item 4), Sec. 11 (Stage 4), Sec. 12 |
| **`M-04`** | **Refinement `#1`** | Explicitly required `AppShell` to render React Router **`<Outlet />`** inside `<main id="main-content" tabIndex={-1}>` and required `App.tsx` to use nested **`<Route element={<AppShell />}>`** routing for `/` and `*`. Added assertion to `AppShell.test.tsx`. | Sec. 3.1 (diagram), Sec. 3.2 (`AppShell.tsx`), Sec. 4.1 (`App.tsx`), Sec. 7.1 (`AppShell.test.tsx`), Sec. 10 (item 4), Sec. 11 (Stage 2) |
| **`M-05`** | **Refinement `#2`** | Explicitly prohibited nested live regions and conflicting/redundant `aria-live` overrides on native `role="status"` / `role="alert"` elements. Split `ToastContainer` into **two separate sibling non-nested containers**: polite `role="status"` region (info/success/loading) and assertive `role="alert"` region (warnings/errors). Added assertion to `AppShell.test.tsx`. | Sec. 3.1 (diagram), Sec. 3.2 (`Alert.tsx`, `ToastContainer.tsx`), Sec. 6.2 (item 5), Sec. 7.1 (`AppShell.test.tsx`), Sec. 10 (item 4), Sec. 11 (Stage 2) |

### Low Severity (2)

| Finding | Ref | Correction Applied | Sections Updated in `PHASE5_IMPLEMENTATION_PLAN.md` |
|---|---|---|---|
| **`L-01`** | **Refinement `#3`** | Required `crypto.getRandomValues` (`Uint8Array(16)` RFC 4122 v4 bit masking) as the fallback when `crypto.randomUUID` is unavailable, explicitly forbidding `Math.random()`. Added unit test requirement in `api.test.ts`. | Sec. 3.2 (`src/services/api.ts`), Sec. 5.4 (item 3), Sec. 7.1 (`api.test.ts`), Sec. 10 (item 3), Sec. 11 (Stage 1) |
| **`L-02`** | **Refinement `#4`** | Required `encodeURIComponent()` for every `sessionId` and `imageId` inserted into API URL paths (`deleteSession`, `uploadImage`, `buildImageUrl`, `deleteImage`). Added unit test requirement in `api.test.ts`. | Sec. 3.2 (`src/services/api.ts`), Sec. 5.1, Sec. 5.4 (item 3), Sec. 7.1 (`api.test.ts`), Sec. 10 (item 3), Sec. 11 (Stage 1) |

*(Header date line and Section 13 verdict updated to `READY FOR INDEPENDENT RE-VERIFICATION`.)*

---

## 2. Consistency & Boundary Checks Performed

After editing, the complete 567-line `PHASE5_IMPLEMENTATION_PLAN.md` was re-read and scanned with Python pattern checks:

- **Zero contradictory smoke-test wording:** `optionally` = `0` hits; `should be executed` = `0` hits; all `12` remaining `optional` hits refer strictly to legitimate optional API parameters (`signal?`, `variant?`, `body?`), optional UI props (`overlaySlot?`, recovery button), optional SRS features (`F130–F132`), or deferred package candidates.
- **All 11 correction markers present and aligned across sections:** `mandatory` (`10`), `orphan` (`7`), `ttl` (`7`), `rollback` (`3`), `single-flight` (`9`), `concurrency` (`5`), `clearTimeout` (`5`), `removeEventListener` (`3`), `pre-aborted` (`3`), `isTimeout` (`7`), `isAborted` (`7`), `downstream processing` (`3`), `does not directly call` (`2`), `local-only` (`0`), `unsafe-inline` (`5`, all banning it), `reverse-proxy CSP` (`6`), `<Outlet />` (`7`), `non-nested` (`8`), `getRandomValues` (`7`), `Math.random` (`4`, all banning it), `encodeURIComponent` (`9`).
- **Four-stage structure & file counts preserved unchanged:** Stage 1 (`13` files: `4` edits, `9` new), Stage 2 (`12` files: `2` edits, `10` new), Stage 3 (`5` files: `1` edit, `4` new), Stage 4 (`13` test files: `1` edit, `12` new + completion report).
- **Verdict line:** Single occurrence — `READY FOR INDEPENDENT RE-VERIFICATION` (L567).

---

## 3. Remaining Open / Unresolved Items (Intentionally Not Closed Here)

These items remain open by design and require future phase execution or separate user decisions:

1. **BMP / TIFF support (`R-01`, `F01` `PARTIAL`):** Deferred for Phase 6+ reconciliation (either expand backend allowed formats or amend SRS `F01`).
2. **SRS v1.3 vs draft v1.4 governance note (`R-14`):** User confirmation of SRS v1.3 as governing baseline in Section 12 checklist.
3. **Explicit `"strict": true` in `frontend/tsconfig.app.json` (`R-07`):** Pending user approval before editing config in Stage 1.
4. **Remote `auth_mode="cookie"` cookie/CSRF issuance (`R-12`):** Separate authorized backend decision before remote cookie auth deployment.
5. **Production/reverse-proxy CSP header verification (`R-05`, `C-07`):** Must be executed against actual deployment headers when deploying behind a proxy/CDN.
6. **Live 2-image single-session smoke test (`R-13`, `C-01`):** Scheduled as a mandatory Stage 4 execution gate during implementation.
7. **Independent re-verification:** Required prior to requesting final user implementation approval.

---

## 4. Files Modified / Created & Scope Confirmation

- **Modified:** `Documentation/Phase5/PHASE5_IMPLEMENTATION_PLAN.md`
- **Created:** `Documentation/Phase5/PHASE5_PLAN_CORRECTION_REPORT.md`
- **No implementation started:** Zero changes were made to `frontend/`, `backend/`, tests, configs, `package.json`, `package-lock.json`, Phase 4 evidence, SRS documents, datasets, archives, or Git state.
- **Verification claim boundary:** This report documents applied corrections only; it does **not** claim the plan has passed independent re-verification.
