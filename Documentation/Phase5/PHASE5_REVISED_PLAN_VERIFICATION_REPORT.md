# Document Scanner App V2 — Independent Verification Report: Revised Phase 5 Frontend Implementation Plan

**Task Type:** Independent Plan Verification Only — **NO IMPLEMENTATION / NO PLAN EDITS**  
**Document Verified:** [PHASE5_IMPLEMENTATION_PLAN.md](PHASE5_IMPLEMENTATION_PLAN.md) (538 lines; 70,432 bytes; dated `2026-12-25`, *Revised — Consolidated Planning Corrections*)  
**Governing Baseline:** [Document_Scanner_App_V2_SRS_v1.3.docx](../Document_Scanner_App_V2_SRS_v1.3.docx)  
**Project Root:** `D:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2`  
**Verification Date:** 2026-12-25  
**Overall Verdict:** **`FAIL`** *(zero critical scope violations, but mandatory corrections `C-01`, `C-03`, `C-04`, `C-05` are missing or contradictory, `C-02`, `C-06`, `C-07` are incomplete, and technical refinements `#1`–`#4` are missing or incomplete)*

---

## 1. Verification Objective and Scope

This report independently verifies whether the revised Phase 5 frontend implementation plan ([PHASE5_IMPLEMENTATION_PLAN.md](PHASE5_IMPLEMENTATION_PLAN.md)) accurately, completely, and consistently incorporates:

- All **seven mandatory corrections (`C-01` through `C-07`)**.
- All **six additional technical refinements**.
- Preservation of the **four-stage implementation structure**.
- Cross-section **consistency** (implementation stages, acceptance criteria, risk register, testing strategy, approval checklist, SRS traceability, privacy/security documentation).
- Governing constraints (SRS v1.3 baseline, Phase 4 Stage 5 closed / overall `PARTIAL`, zero new dependencies, zero backend changes, JPEG/PNG/WEBP formats, no deferred features, no Git operations).

This verification does **not** approve Phase 5, modify the plan, or authorize implementation.

---

## 2. Documents Inspected

| Document / File | Role in Verification | Read Status |
|---|---|---|
| [PHASE5_IMPLEMENTATION_PLAN.md](PHASE5_IMPLEMENTATION_PLAN.md) | Primary verification target (all 538 lines) | Fully read line-by-line + automated keyword scan |
| `Documentation/Phase5/` directory listing | Confirm no extraneous Phase 5 files exist | Verified (`PHASE5_IMPLEMENTATION_PLAN.md` only) |
| [PHASE4_FINAL_COMPLETION_ASSESSMENT.md](../Phase4/PHASE4_FINAL_COMPLETION_ASSESSMENT.md) | Cross-check Phase 4 status (`PARTIAL`, Stage 5 `CLOSED`) | Cross-checked (previously read in session) |
| `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` *(extracted reference)* | Verify `F01`, `NFR-08`, Section 22, API numbering, 12-phase roadmap | Cross-checked (previously read in session) |
| `frontend/src/App.tsx`, `frontend/src/services/api.ts`, `frontend/package.json` | Confirm current frontend baseline and zero-change constraints | Cross-checked (previously read in session) |
| `backend/app/core/config.py`, `security.py`, `errors.py`, `services/session_manager.py`, `services/readiness.py`, `api/sessions.py`, `api/health.py` | Confirm backend contract facts cited by the plan | Cross-checked (previously read in session) |

---

## 3. Verification Methodology

1. Read the entire revised `PHASE5_IMPLEMENTATION_PLAN.md` from line 1 to line 538 without relying on summary claims.
2. Executed a targeted Python string scan across all 538 lines checking for required concepts, contradictions (`mandatory` vs `optional`), and missing specifications (`single-flight`, `concurrent`, `orphan`, `server-side`, `TTL`, `clearTimeout`, `finally`, `Outlet`, `getRandomValues`, `Math.random`, `encodeURIComponent`, `downstream`, `deployment CSP`, `nested`, `full F01`, `partial`, etc.).
3. Verified each checklist item (`C-01`–`C-07`, refinements `#1`–`#6`, stage structure, cross-section consistency) against exact section numbers and line references.
4. Classified every finding by severity (`Critical`, `High`, `Medium`, `Low`) and issued an overall verdict with concrete, minimal correction recommendations (without modifying the plan).

---

## 4. Mandatory Corrections Verification Results (`C-01` through `C-07`)

### Summary Table

| ID | Correction | Verdict | Severity if Unresolved | Primary Sections Inspected |
|---|---|---|---|---|
| **C-01** | Multi-image verification (mandatory live smoke test) | **FAIL** *(contradictory + incomplete)* | **High** | Sec. 5.3 (L309), Sec. 7.2 (L439), Sec. 9 `R-13` (L471), Sec. 10 (L484–490), Sec. 11 Stage 4 (L516), Sec. 12 (L531) |
| **C-02** | Accurate privacy wording (downstream deployment caveat) | **PARTIAL** *(missing downstream caveat)* | **Medium** | Sec. 2.1 (L91), Sec. 3.2 (L146, L152), Sec. 5.5 (L341–349), Sec. 7.1 (L429), Sec. 10 (L490) |
| **C-03** | Upload cancellation/timeout & orphaned session images | **FAIL** *(missing)* | **High** | Sec. 3.2 (L138), Sec. 5.3 (L311–319), Sec. 5.4 (L337), Sec. 7.1 (L428), Sec. 9, Sec. 10 (L488) |
| **C-04** | Single-flight `ensureSession()` & concurrency test | **FAIL** *(missing)* | **High** | Sec. 3.2 (L136), Sec. 5.1 (L233), Sec. 7.1 (L427), Sec. 10 |
| **C-05** | Timeout, external `AbortSignal`, timer cleanup & cancel vs timeout | **FAIL** *(incomplete)* | **High** | Sec. 3.2 (L133), Sec. 5.2 (L298–299), Sec. 5.3 (L315), Sec. 5.4 (L337), Sec. 7.1 (L426) |
| **C-06** | SRS `F01` traceability & BMP/TIFF non-completion | **PARTIAL** *(status wording too broad)* | **Medium** | Sec. 1.3 (L53), Sec. 2.1 (L76), Sec. 7.1 (L425), Sec. 9 `R-01` (L459), Sec. 10 (L485–486), Sec. 12 (L527) |
| **C-07** | Deployment CSP verification & hash/nonce strategy | **PARTIAL** *(missing deployment check)* | **Medium** | Sec. 1.1 (L27), Sec. 6.3 (L411–413), Sec. 9 `R-05` (L463), Sec. 10 (L498), Sec. 12 (L530) |

---

### Detailed Item-by-Item Evaluation

#### C-01 — Multi-image verification — **`FAIL`**
- **Locations:**
  - `Section 5.3` (*Verified Atomic Image Replacement Strategy*, L309): *"should be executed during Stage 4 integration verification"*.
  - `Section 7.2` (*Verification Commands*, L439): *"**optionally** smoke-check live integration against Phase 4 Uvicorn (`GET /health` `200`, `GET /ready` `503 not_ready` graceful display, `POST /sessions` → upload 2 images to confirm multi-image session behavior → `GET /images` → `DELETE /images` → `DELETE /sessions`)."*
  - `Section 9` (`R-13`, L471): *"**Execute** a live smoke check during Stage 4"*.
  - `Section 10` (*Verification & Acceptance Criteria*, L484–490): **No mention** of the mandatory two-image single-session live smoke test.
  - `Section 11` (*Stage 4*, L516): *"**optional** live smoke check (including 2 images in 1 session)"*.
  - `Section 12` (*Approval Checklist*, L531): *"multi-image replacement **is verified live in Stage 4**"*.
- **Satisfied:** Existing active image preservation on failed replacement is clearly stated in Sec. 5.3 (L313–315), Sec. 7.1 (L428–429), and Sec. 10 (L488).
- **Defects found:**
  1. **Direct contradiction:** Described as **`optional`** in Sec. 7.2 (L439) and Sec. 11 (L516), **`should`** in Sec. 5.3 (L309), and **expected/verified** in Sec. 9 `R-13` (L471) and Sec. 12 (L531).
  2. **Missing from Acceptance Criteria:** Sec. 10 does not require the live two-image single-session smoke test as a completion gate.
  3. **Incomplete live smoke coverage:** L439 does not explicitly require verifying (a) **replacement** (first image remains readable while second is uploaded), (b) **selective deletion** (deleting first image leaves second readable with HTTP `200`), and (c) **failed replacement** (invalid/rejected second upload leaves the existing active image intact and accessible).

#### C-02 — Privacy wording — **`PARTIAL`**
- **Locations:** `Section 5.5` (*Image-Processing Privacy Statement*, L341–349), `Section 7.1` (L429), `Section 10` item 2 (L490).
- **Quoted wording (L345):**
  > *"Images are sent to the configured Document Scanner backend for processing. Phase 5 does not initiate external AI or third-party processing."*
- **Satisfied:** Does not claim browser-only processing or guaranteed local-only execution; clearly states the frontend cannot guarantee whether the backend is on the same host (L348).
- **Gaps found:**
  1. Omits the required caveat that **any downstream processing depends on the backend deployment and configuration** (L348 mentions *host placement* only, not downstream processing).
  2. Uses *"Phase 5 does not initiate..."* instead of explicitly scoping the frontend claim (*"The Phase 5 frontend does not directly call external AI or third-party services"*).
  3. Sec. 10 (L490) likewise omits the downstream-processing caveat.

#### C-03 — Upload cancellation and timeout — **`FAIL`**
- **Locations:** `Section 3.2` (`useDocumentUpload.ts`, L138), `Section 5.3` (L311–319), `Section 5.4` item 6 (L337), `Section 7.1` (L428), `Section 9` (L455–472), `Section 10` (L484–495).
- **Automated scan evidence:** `0` hits for `orphan`, `0` hits for `server-side`, `0` hits for `ttl cleanup`. Only `1` hit for `TTL` (L339, describing session expiry recovery only).
- **Satisfied:** Previous active image is **not** deleted prematurely — replacement is upload-first and only deletes `previousImage` after `201 Created` (Sec. 5.3 L316–318).
- **Missing entirely:**
  1. No explicit statement that **browser-side abort or timeout does not imply server-side rollback**.
  2. No handling note for **uploads committed by the backend whose responses never reach the browser** (network drop, timeout, or post-send abort).
  3. No documentation of resulting **orphaned session images**.
  4. No explicit acceptance of **session TTL cleanup / session deletion** as the residual-risk mitigation (nor risk-register entry in Sec. 9).

#### C-04 — Single-flight session creation — **`FAIL`**
- **Locations:** `Section 3.2` (`SessionContext.tsx`, L136), `Section 5.1` (L233), `Section 7.1` (`SessionContext.test.tsx`, L427), `Section 10` (L484–495).
- **Automated scan evidence:** `0` hits for `single-flight`, `0` hits for `concurrent`, `0` hits for `share one`.
- **Missing entirely:**
  1. `SessionContext.tsx` (L136) states only *"lazy `ensureSession()` creation on first upload"*. It does **not** specify that concurrent `ensureSession()` calls must **share a single in-flight creation promise** (single-flight guard) and clear it on completion/error.
  2. `SessionContext.test.tsx` (L427) does **not** require an **automated concurrency test** verifying multiple simultaneous `ensureSession()` calls emit exactly one `POST /api/v1/sessions` request.

#### C-05 — Timeout and cancellation — **`FAIL`**
- **Locations:** `Section 3.2` (`api.ts`, L133), `Section 5.2` (L298–299), `Section 5.3` (L315), `Section 5.4` item 6 (L337), `Section 7.1` (`api.test.ts`, L426).
- **Automated scan evidence:** `0` hits for `clearTimeout`, `0` hits for `finally`, `0` hits for `user cancellation`.
- **Satisfied:** Mentions merging an optional `AbortSignal` with per-request timeouts (`15s` JSON / `45s` upload, L133 & L337) and skipping error flash/toast on abort in `useHealthStatus` (L299) and replacement upload (L315).
- **Defects found:**
  1. **No timer cleanup requirement:** Does not require clearing timeout timers in `finally` (`clearTimeout(...)`) and detaching external `abort` event listeners to prevent timer/listener leaks.
  2. **Incomplete signal-merge semantics:** Does not explicitly define behavior when the caller passes an **already-aborted** `AbortSignal`.
  3. **Incomplete distinction between user cancellation and timeout:** Sec. 5.4 item 6 (L337) does not formally distinguish `isAborted` (caller/user cancel — suppressed, never rendered as an API failure) from `isTimeout` (deadline exceeded — actionable retryable error).
  4. **Incomplete test requirement:** `api.test.ts` (L426) does not list assertions verifying timer cleanup in `finally`, pre-aborted external signal handling, or distinct timeout vs. user-abort error flags.

#### C-06 — SRS F01 traceability — **`PARTIAL`**
- **Locations:** `Section 1.3` (L53), `Section 2.1` (`F01`, L76), `Section 7.1` (L425), `Section 9` (`R-01`, L459), `Section 10` item 2 (L485–486), `Section 12` (L527).
- **Satisfied:**
  - `JPEG`, `PNG`, and `WEBP` alignment with the live Phase 4 backend is documented consistently across Sec. 1.3, 2.1, 7.1, 9, 10, and 12.
  - `R-01` (L459) explicitly documents the BMP/TIFF discrepancy and defers reconciliation to Phase 6+ / future baseline update.
- **Gap found:**
  - `Section 2.1` (`F01`, L76) classifies status as **`Ready (live Phase 4 backend); BMP/TIFF discrepancy noted in Section 1.3`** rather than explicitly stating **`PARTIAL` (JPEG/PNG/WEBP only; BMP/TIFF unresolved/deferred — full SRS v1.3 `F01` completion is NOT claimed in Phase 5)**.
  - `Section 10` (L485–486) should reiterate that Phase 5 does not claim full `F01` completion while BMP/TIFF remain unresolved.

#### C-07 — Content Security Policy — **`PARTIAL`**
- **Locations:** `Section 1.1` (L27), `Section 6.3` item 3 (L411–413), `Section 9` (`R-05`, L463), `Section 10` (L498), `Section 12` (L530).
- **Satisfied:**
  - Existing repository (`frontend/` and `backend/`) was inspected and confirmed to have no CSP meta tag or header today.
  - Requires authorizing the inline pre-paint script via **SHA-256 `'hash'` or per-response `'nonce'`** if strict CSP is introduced later.
  - Explicitly **rejects** `'unsafe-inline'` (L413, L463, L530).
- **Gap found:**
  - Does **not** explicitly require **verifying deployment / reverse-proxy / hosting CSP headers** outside the repository before production or remote release (Sec. 6.3, Sec. 10, Sec. 11 Stage 4).
  - Sec. 10 item 4 (L498) does not reference CSP verification or hash/nonce readiness as an acceptance/release criterion.

---

## 5. Additional Technical Refinements Results

| # | Requirement | Verdict | Evidence & Exact Finding |
|---|---|---|---|
| **1** | React Router application shell renders `<Outlet />` for nested routes | **FAIL** *(missing)* | `0` hits for `Outlet` or `nested route`. Sec. 3.1 (L120), Sec. 3.2 `AppShell` (L146), and Sec. 4.1 `App.tsx` (L169) call `AppShell` a *"layout route"* wrapping routes, **but never specify `<Outlet />`**, nested `<Route element={<AppShell />}>` syntax, or explicit child rendering for `/` and `*`. |
| **2** | Accessibility notification strategy avoids conflicting or unnecessarily nested live regions and alert roles | **PARTIAL** *(incomplete)* | Sec. 3.2 `ToastContainer` (L144) mixes `aria-live="polite"` and `role="alert"` inside one container description; Sec. 6.2 item 5 (L390–391) specifies both `role="status"` + `aria-live="polite"` and `role="alert"` + `aria-live="assertive"`. **Missing:** explicit rule prohibiting nested live regions (e.g., never placing `role="alert"` inside an `aria-live="polite"` wrapper) and avoiding redundant `aria-live` overrides on native `role="status"`/`role="alert"` elements. |
| **3** | UUID fallback uses `crypto.getRandomValues`, not `Math.random()` | **FAIL** *(missing)* | `0` hits for `getRandomValues` or `Math.random`. Sec. 5.4 item 3 (L328) states only *"`crypto.randomUUID()` with safe fallback"* — must explicitly require `crypto.getRandomValues` (RFC 4122 v4 byte formatting) and forbid `Math.random()`. |
| **4** | Session and image identifiers are URL-encoded in API paths | **FAIL** *(missing)* | `0` hits for `encodeURIComponent` or `URL-encod`. Sec. 5.1 (L234–237) and Sec. 3.2 `api.ts` (L133) omit any requirement to encode `sessionId` and `imageId` via `encodeURIComponent()` when constructing REST URLs (and omit corresponding unit test in `api.test.ts`). |
| **5** | Replacement follows upload-first semantics | **PASS** | Clearly and consistently documented in Sec. 2.1 (L80), Sec. 3.2 (L138), Sec. 5.3 (L311–319), Sec. 7.1 (L428), Sec. 10 (L488), and Sec. 11 Stage 3 (L515). |
| **6** | Failed old-image cleanup does not invalidate the new active image | **PASS** | Explicitly documented in Sec. 5.3 (L318–319: keeps `newImage` active and emits non-blocking warning without rolling back), Sec. 3.2 (L138), Sec. 7.1 (L428), and Sec. 10 (L488). |

---

## 6. Four-Stage Structure & Placement Consistency Review

`Section 11` (L507–516) **preserves the exact four-stage structure** with accurate file-count arithmetic:

| Stage | Scope & File Count | Consistency Assessment |
|---|---|---|
| **Stage 1 — Core Types, Configuration, API Client & Contexts** | **13 files** (4 edits, 9 new) — matches Sec. 4.1 (`index.html`, `tsconfig.app.json`, `index.css`, `services/api.ts`) + Sec. 4.2 (1 type, 3 utils, 3 contexts, 2 hooks). | **Needs updates:** Must explicitly carry `C-04` (single-flight `SessionContext`), `C-05` (`api.ts` timer cleanup in `finally`, pre-abort, cancel vs timeout), Refinement `#3` (`crypto.getRandomValues` UUID fallback), and Refinement `#4` (`encodeURIComponent` path encoding). |
| **Stage 2 — Application Shell, Theme & Reusable UI Primitives** | **12 files** (2 edits, 10 new) — matches Sec. 4.1 (`App.tsx`, `NotFoundPage.tsx`) + Sec. 4.2 (7 UI + 3 layout). | **Needs updates:** Must explicitly carry Refinement `#1` (`<Outlet />` in `AppShell` + nested routes in `App.tsx`), Refinement `#2` (non-nested live regions in `ToastContainer`), and `C-02` (updated downstream-processing privacy wording in footer). |
| **Stage 3 — Upload, Drag-and-Drop, Preview & Workspace** | **5 files** (1 edit, 4 new) — matches Sec. 4.1 (`HomePage.tsx`) + Sec. 4.2 (1 upload + 3 workspace). | **Needs updates:** Must explicitly note `C-03` (abort/timeout does not roll back committed server uploads; possible orphaned images; TTL mitigation) and `C-06` (`F01` JPEG/PNG/WEBP scope only). |
| **Stage 4 — Vitest Suite, Accessibility & Final Verification** | **13 test files** (1 edit `App.test.tsx`, 12 new) + completion report — matches Sec. 4.1 (L173) + Sec. 4.3 (L201–214). | **Needs updates:** Must change the two-image single-session live smoke test from **optional** to **mandatory** (`C-01`) and include automated tests for `C-04`, `C-05`, Refinement `#1`, `#2`, `#3`, `#4`, plus deployment CSP verification (`C-07`). |

- **No extra stages were created.** Grand totals reconcile accurately: `4+2+1+1 = 8` modified existing files, `9+10+4 = 23` new source files, `12` new test files.

---

## 7. Acceptance Criteria, Risk Register & Scope Consistency Review

| Check | Status | Notes |
|---|---|---|
| **Mandatory vs. optional consistency** | **FAIL** | `C-01` smoke test is labeled **`optional`** in Sec. 7.2 (L439) and Sec. 11 (L516), **`should`** in Sec. 5.3 (L309), and **expected/verified** in `R-13` (L471) & Sec. 12 (L531), while omitted from Sec. 10. |
| **Risk register completeness** | **INCOMPLETE** | Missing explicit risk/mitigation entry for `C-03` (orphaned session images after client abort/timeout; TTL cleanup residual mitigation) and missing deployment-CSP verification action in `R-05` (L463). `R-01` (L459) covers BMP/TIFF well. |
| **Acceptance criteria completeness** | **INCOMPLETE** | Sec. 10 lacks: mandatory 2-image smoke test (`C-01`), downstream caveat in privacy wording (`C-02`), abort/timeout orphan-image behavior (`C-03`), single-flight `ensureSession()` (`C-04`), timer cleanup & timeout-vs-abort distinction (`C-05`), explicit non-claim of full `F01` completion (`C-06`), deployment CSP header verification (`C-07`), and Refinements `#1`–`#4`. |
| **SRS v1.3 governing baseline** | **PASS** | Consistently identifies **SRS v1.3** as governing baseline; SRS v1.4 is explicitly labeled unapproved draft reference only; `NFR-08` correctly mapped to Security & Privacy and Accessibility mapped to Section 22. |
| **Phase 4 boundary preservation** | **PASS** | Correctly states Phase 4 Stage 5 is closed, overall Phase 4 remains `PARTIAL`, and zero backend files are modified. |
| **No new dependencies** | **PASS** | Zero packages added; `package.json` / `package-lock.json` explicitly protected. |
| **No deferred features / unsupported APIs** | **PASS** | `useJobPolling`, job endpoints (`API-25/26`), `API-07–API-20`, `/lab`, and draft v1.4-only features (`F133–F176`) are cleanly excluded. |

---

## 8. Remaining Findings Classified by Severity

### Critical (0)
None. The plan respects all hard project boundaries (SRS v1.3 baseline, Phase 4 untouched, zero new dependencies, zero backend changes, no deferred feature implementation, no Git operations).

### High (4)
1. **`H-01` (`C-01`):** Multi-image single-session live smoke test is contradicted across sections (`optional` vs `should` vs `verified`), omitted from Acceptance Criteria (Sec. 10), and omits live verification of replacement, failed replacement, and selective deletion keeping the second image intact.
2. **`H-02` (`C-03`):** Plan omits server-side upload commit race behavior on browser abort/timeout, orphaned session image possibility, and session TTL cleanup as the accepted residual-risk mitigation.
3. **`H-03` (`C-04`):** Plan omits single-flight promise sharing for concurrent `ensureSession()` calls and lacks the required automated concurrency test in `SessionContext.test.tsx`.
4. **`H-04` (`C-05`):** Plan omits explicit `clearTimeout` timer cleanup in `finally` (and listener cleanup), pre-aborted external signal behavior, and explicit timeout-vs-user-cancellation test coverage across `api.ts` and `api.test.ts`.

### Medium (5)
5. **`M-01` (`C-02`):** Privacy wording in Sec. 5.5 (L345) and Sec. 10 (L490) omits the caveat that *any downstream processing depends on the backend deployment and configuration*, and should scope the guarantee explicitly to *"The Phase 5 frontend does not directly call external AI or third-party services"*.
6. **`M-02` (`C-06`):** `Section 2.1` (`F01`, L76) labels status as `Ready` instead of `PARTIAL` (JPEG/PNG/WEBP only; BMP/TIFF unresolved/deferred pending baseline reconciliation), and Sec. 10 does not explicitly disclaim full `F01` completion.
7. **`M-03` (`C-07`):** Plan lacks an explicit requirement to verify actual deployment / reverse-proxy CSP headers outside the repository and ensure the inline pre-paint theme script is authorized via SHA-256 hash or nonce (never `'unsafe-inline'`).
8. **`M-04` (Refinement `#1`):** `AppShell` and `App.tsx` specifications omit `<Outlet />` and explicit nested `<Route element={<AppShell />}>` semantics.
9. **`M-05` (Refinement `#2`):** Accessibility live-region strategy omits explicit prohibition of nested live regions / conflicting roles and redundant `aria-live` attributes on `role="status"` / `role="alert"`.

### Low (2)
10. **`L-01` (Refinement `#3`):** `X-Request-ID` UUID fallback at Sec. 5.4 item 3 (L328) does not mandate `crypto.getRandomValues` or explicitly prohibit `Math.random()`.
11. **`L-02` (Refinement `#4`):** API client specification (Sec. 5.1 / Sec. 3.2) does not mandate `encodeURIComponent()` for `sessionId` and `imageId` path parameters (nor corresponding test assertion).

---

## 9. Overall Verdict

### **`FAIL`**

**Basis:** Although the revised plan has strong architectural discipline, accurate SRS v1.3 governance, zero scope/dependency violations, and satisfies Refinements `#5` and `#6`, it fails verification because **four mandatory corrections (`C-01`, `C-03`, `C-04`, `C-05`) are missing or contradictory**, **three mandatory corrections (`C-02`, `C-06`, `C-07`) are incomplete**, and **four additional technical refinements (`#1`–`#4`) are missing or incomplete**.

---

## 10. Precise Correction Recommendations (Do NOT Implement Here)

Apply the following targeted edits to `Documentation/Phase5/PHASE5_IMPLEMENTATION_PLAN.md` in a separate authorized documentation revision, keeping the exact 4-stage structure intact:

1. **Fix `C-01` (`H-01`):** Make the two-image, single-session live smoke test **explicitly mandatory** in Sec. 5.3, Sec. 7.2, Sec. 9 `R-13`, Sec. 10 (new acceptance criterion), Sec. 11 Stage 4, and Sec. 12. Remove the words `"optional"` / `"optionally"` wherever referring to this check, and specify steps verifying: (a) upload image 1 → upload image 2 into the same session while image 1 remains readable (`200`), (b) failed/invalid replacement upload keeps image 1 intact (`200`), (c) selective deletion of image 1 keeps image 2 readable (`200`), and (d) final session cleanup (`DELETE /sessions/{sid}`).
2. **Fix `C-02` (`M-01`):** Standardize Sec. 5.5 (L345), Sec. 7.1 (L429), and Sec. 10 (L490) on: *"Images are sent to the configured Document Scanner backend for processing. The Phase 5 frontend does not directly call external AI or third-party services. Any downstream processing depends on the backend deployment and configuration."*
3. **Fix `C-03` (`H-02`):** Add explicit abort/timeout upload semantics to Sec. 5.3, Sec. 5.4, Sec. 9 (new risk entry, e.g., `R-15`), Sec. 10, and Sec. 11 Stage 3: browser-side abort/timeout does **not** roll back a backend upload already committed; dropped/aborted responses may leave an orphaned image in the session; `previousImage` is never deleted prematurely; **session TTL expiration / session deletion** is the accepted residual-risk mitigation.
4. **Fix `C-04` (`H-03`):** Update Sec. 3.2 `SessionContext.tsx`, Sec. 5.1, Sec. 7.1 `SessionContext.test.tsx`, Sec. 10, and Sec. 11 Stage 1 to require single-flight promise sharing across concurrent `ensureSession()` calls (clearing the ref in `finally`), plus an automated Vitest concurrency test confirming exactly one `POST /api/v1/sessions` call.
5. **Fix `C-05` (`H-04`):** Update Sec. 3.2 `api.ts`, Sec. 5.4 item 6, Sec. 7.1 `api.test.ts`, Sec. 10, and Sec. 11 Stage 1 to specify: (a) pre-aborted external `AbortSignal` short-circuits immediately as user cancellation (`isAborted: true`), (b) `clearTimeout` and `removeEventListener('abort', ...)` execute in `finally`, (c) explicit separation between `isAborted` (suppressed; never displayed as API failure) and `isTimeout` (retryable error), and (d) unit tests covering all three.
6. **Fix `C-06` (`M-02`):** Update Sec. 2.1 `F01` (L76) status from `Ready` to **`PARTIAL (JPEG, PNG, WEBP only — BMP/TIFF unresolved/deferred pending baseline reconciliation; full F01 completion is not claimed in Phase 5)`**, and align Sec. 10 item 2 accordingly.
7. **Fix `C-07` (`M-03`):** Update Sec. 6.3 item 3, Sec. 9 `R-05`, Sec. 10 item 4, and Sec. 11 Stage 4 to explicitly require **verifying deployment / reverse-proxy CSP headers** outside the repository and confirming the inline pre-paint script is allowed via SHA-256 hash or nonce — never `'unsafe-inline'`.
8. **Fix Refinement `#1` (`M-04`):** Explicitly specify `<Outlet />` inside `AppShell.tsx` and nested `<Route element={<AppShell />}>` routing in `App.tsx` (Sec. 3.1, Sec. 3.2, Sec. 4.1, Sec. 11 Stage 2, `AppShell.test.tsx`).
9. **Fix Refinement `#2` (`M-05`):** Update Sec. 3.2 `ToastContainer` and Sec. 6.2 item 5 to prohibit nested live regions, avoid placing `role="alert"` inside an `aria-live="polite"` region, and use separate sibling regions (polite status region vs. assertive alert region) without redundant `aria-live` overrides.
10. **Fix Refinement `#3` (`L-01`):** Update Sec. 5.4 item 3 (L328) and `api.test.ts` to require `crypto.getRandomValues` for the RFC 4122 UUIDv4 fallback when `crypto.randomUUID` is unavailable, explicitly forbidding `Math.random()`.
11. **Fix Refinement `#4` (`L-02`):** Update Sec. 3.2 `api.ts`, Sec. 5.1, Sec. 10, and `api.test.ts` to require `encodeURIComponent(sessionId)` and `encodeURIComponent(imageId)` in all constructed API paths (with unit test coverage).

---

## 11. Scope Integrity Confirmation

- **Only file created:** `Documentation/Phase5/PHASE5_REVISED_PLAN_VERIFICATION_REPORT.md`
- **Revised implementation plan modified?** **No** (`PHASE5_IMPLEMENTATION_PLAN.md` untouched).
- **Frontend/backend source code, tests, or configuration modified?** **No.**
- **Dependencies installed or modified?** **No.**
- **Phase 4 deliverables or historical evidence modified?** **No.**
- **SRS documents modified?** **No.**
- **Git operations performed?** **No.**
- **Implementation approval issued?** **No** (awaiting user decision after corrections).
