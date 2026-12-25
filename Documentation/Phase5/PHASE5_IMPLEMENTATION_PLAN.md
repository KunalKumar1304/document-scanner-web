# Document Scanner App V2 — Phase 5 Implementation Plan

**Mode:** Strict Audit and Planning Only — **NO IMPLEMENTATION**  
**Phase:** Phase 5 — React Frontend Foundation and User Experience  
**Governing Baseline:** [Document_Scanner_App_V2_SRS_v1.3.docx](../Document_Scanner_App_V2_SRS_v1.3.docx) *(governing baseline — note: the DOCX control table still carries draft status text from 2026-12-17; see Section 1.4)*  
**Draft Reference (Not Approved):** [Document_Scanner_App_V2_SRS_v1.4.docx](../Document_Scanner_App_V2_SRS_v1.4.docx) *(pending revised draft — does **not** override SRS v1.3)*  
**Dependency Context:** Phase 2 (`COMPLETED`), Phase 3 (`Benchmarking — independent`), Phase 4 (`PARTIAL` — foundation closed at Stage 5; **do not modify or reopen**)  
**Project Root:** `D:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2`  
**Date:** 2026-12-25 (Revised — Post-Verification Corrections)  
**Source / Config / Dependency Modifications:** None (this planning document and its correction report are the sole modified/created files)

---

## 1. Existing Frontend Audit

The existing `frontend/` workspace is a clean, minimal Phase 2 scaffold built with React 19, TypeScript 6, Vite 8, Tailwind CSS v4, React Router v7, Vitest 5, and ESLint 10. It has **zero** third-party UI frameworks, icon libraries, state managers, or HTTP wrappers.

### 1.1 Architecture & Tooling Audit

| Area | Current State (Verified on Disk) | Observations & Phase 5 Implications |
|---|---|---|
| **Runtime & Package Manager** | Node `v24.15.0`, npm `11.12.1`, lockfile `lockfileVersion: 3` (`frontend/package-lock.json`) | Lockfile present and clean; **no installs or upgrades needed**. |
| **React & Routing** | `react` `^19.3.1`, `react-dom` `^19.3.1`, `react-router` `^7.18.8`. [main.tsx](../../frontend/src/main.tsx) wraps `<App />` in `<StrictMode>` + `<BrowserRouter>`. [App.tsx](../../frontend/src/App.tsx) defines `/` → `HomePage` and `*` → `NotFoundPage`. | Unified React Router v7 import (`react-router`, no `react-router-dom`). Clean to extend with a shared layout route (`AppShell`). |
| **TypeScript Configuration** | `typescript` `~6.0.3`; project references in [tsconfig.json](../../frontend/tsconfig.json) → [tsconfig.app.json](../../frontend/tsconfig.app.json) and [tsconfig.node.json](../../frontend/tsconfig.node.json). `target: "es2023"`, `lib: ["ES2023", "DOM"]`, `moduleResolution: "bundler"`, `verbatimModuleSyntax: true`, `erasableSyntaxOnly: true`, `noUnusedLocals`, `noUnusedParameters`, `noFallthroughCasesInSwitch`. | **Gap 1:** `"strict": true` is **not explicitly declared** in `tsconfig.app.json` (and does not appear in `npx tsc -p tsconfig.app.json --showConfig`). Recommend adding `"strict": true` explicitly upon approval. **Note:** `verbatimModuleSyntax: true` requires `import type` for types; `erasableSyntaxOnly: true` prohibits TypeScript `enum` / parameter properties — use `as const` objects and string union types. |
| **Vite & Dev Proxy** | `vite` `^8.4.3`, `@vitejs/plugin-react` `^6.3.1`, [vite.config.ts](../../frontend/vite.config.ts) proxies `/api` → `http://127.0.0.1:8000` with `changeOrigin: true`. | Works directly with Phase 4 backend's default `allowed_hosts = ("127.0.0.1", "localhost", "::1")` and `allowed_origins = ("http://127.0.0.1:5173", "http://localhost:5173")`. **Caveat:** If Vite falls back to port `5174` when `5173` is occupied, backend `SecurityMiddleware` rejects state-changing `POST`/`DELETE` requests with `403 invalid_origin`. Keep `5173` documented. |
| **Tailwind CSS Integration** | `tailwindcss` `^4.3.5` + `@tailwindcss/vite` `^4.3.5`. [index.css](../../frontend/src/index.css) contains only `@import "tailwindcss";`. | **Gap 2 (Dark Mode):** Tailwind v4 defaults `dark:` variants to `prefers-color-scheme: dark`. To support a user-controlled Light/Dark toggle persisted in `localStorage` (`F84`, `F85`), `index.css` must add `@custom-variant dark (&:where(.dark, .dark *));`. |
| **Application Shell, HTML & CSP** | [index.html](../../frontend/index.html) sets `lang="en"`, responsive viewport meta tag, `/favicon.svg`, and placeholder **`<title>frontend</title>`**. No shared header, navigation, footer, or skip-to-content link exists. No `Content-Security-Policy` meta tag or header exists in `frontend/` (`index.html`, `vite.config.ts`, `eslint.config.js`) or `backend/` (`security.py`, `errors.py`). | Update `<title>` to `Document Scanner App V2`, add the finalized minimal inline theme pre-paint script (Section 6.3), and introduce a reusable `AppShell` layout component wrapping all routes. |
| **Existing Components & Pages** | [HomePage.tsx](../../frontend/src/pages/HomePage.tsx) (88 lines: header + System Status card polling `getHealth()`), [NotFoundPage.tsx](../../frontend/src/pages/NotFoundPage.tsx) (28 lines: 404 message + `Return Home` `<Link>`). Empty scaffold directories exist: `src/assets/`, `src/components/`, `src/contexts/`, `src/hooks/`, `src/utils/`. | Preserve `src/` directory layout and reuse the existing slate/blue palette aesthetic (`bg-slate-50`, `bg-white`, `border-slate-200`, `text-slate-900`, `blue-600`). Do **not** restructure directories unnecessarily. |
| **API Client** | [api.ts](../../frontend/src/services/api.ts) (17 lines): `API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? ''`, `HealthResponse`, and `getHealth()` (zero arguments). | Minimal single-function stub. Lacks optional `AbortSignal`, timeout handling, structured error envelope parsing, and typed DTOs for implemented backend session/image/readiness routes. **Preserve zero-argument `getHealth()` backward compatibility.** |
| **Testing & Vitest Config** | `vitest` `^5.1.2`, `@testing-library/react` `^16.3.3`, `@testing-library/jest-dom` `^8.0.0`, `@testing-library/user-event` `^14.6.15`, `jsdom` `^31.3.0`. [vite.config.ts](../../frontend/vite.config.ts) sets `environment: 'jsdom'`, `setupFiles: './src/test/setup.ts'`, `globals: false`, `clearMocks: true`. [App.test.tsx](../../frontend/src/App.test.tsx) has 2 tests mocking `./services/api`. | **Verified live (read-only earlier in Phase 5 audit):** `npm test` passed (`1 file, 2 tests, 1.14s`). Keep `globals: false` (explicit imports from `'vitest'`). **Note:** Root-level `tests/frontend/` exists as an empty folder referenced by SRS v1.3 `F106` / Section 26; preserve existing colocation in `frontend/src/` rather than relocating configs/tests (see Risk R-06). |
| **ESLint Configuration** | `eslint` `^10.17.0`, `@eslint/js`, `typescript-eslint` `^8.75.0`, `eslint-plugin-react-hooks` `^7.1.1`, `eslint-plugin-react-refresh` `^0.5.8` in [eslint.config.js](../../frontend/eslint.config.js). Ignores `dist/`. | **Verified live (read-only earlier in Phase 5 audit):** `npm run lint` passed cleanly (0 errors, 0 warnings). Compatible with React 19 and flat config. |
| **Existing Build Output** | `frontend/dist/` exists from Phase 2 baseline. | Not regenerated during this strict planning task; will be verified during implementation Stage 4. |
| **Accessibility (Current)** | `HomePage.tsx` uses `<main>`, `<header>`, `<section aria-labelledby>`, decorative status dot (`aria-hidden="true"`), and `<span role="status" aria-live="polite">`. Colors (`text-blue-600`, `text-slate-600`, `text-slate-900` on `bg-slate-50`/`bg-white`) meet WCAG AA contrast (`4.94:1` to `17.85:1`). | **Gaps:** No skip-to-content link; no `<nav>` landmark; no `focus-visible` outline utility classes on interactive links/buttons (e.g., `NotFoundPage.tsx` `Return Home` link); no dark-mode contrast tokens; no error alert (`role="alert"`) or toast region. |
| **Responsive Behavior (Current)** | Single centered `max-w-5xl` column with `px-6 py-16`. | Fits `375px`–`1440px` simply because there is only one card; lacks responsive workspace grid, mobile header/nav collapse, touch-target enforcement (`>= 44×44px`), and horizontal-overflow guardrails for image previews. |
| **Dependency Health** | 3 runtime deps (`react`, `react-dom`, `react-router`), 19 dev deps. | Zero extraneous libraries. Per [PHASE4_FINAL_COMPLETION_ASSESSMENT.md](../Phase4/PHASE4_FINAL_COMPLETION_ASSESSMENT.md), Stage A `npm audit` reported `0` vulnerabilities (not re-run online during this read-only planning task). |

### 1.2 Reusable Baseline Assets (Keep Unchanged in Intent)
- `frontend/vite.config.ts` (proxy + Vitest jsdom setup — no changes required).
- `frontend/eslint.config.js` (flat ESLint config — no changes required).
- `frontend/src/main.tsx` (`StrictMode` + `BrowserRouter` bootstrap).
- `frontend/src/test/setup.ts` (`@testing-library/jest-dom/vitest`).
- `frontend/public/favicon.svg`, `frontend/public/icons.svg`.
- Existing visual identity (Slate neutral canvas + Blue primary accent + crisp card elevation).
- Existing `getHealth()` zero-argument export contract in `src/services/api.ts` (extended only with an optional `signal?: AbortSignal` parameter; full backward compatibility preserved).

### 1.3 Verified Backend Contract Differences vs. SRS v1.3

These concrete discrepancies were verified directly by reading `backend/app/models/schemas.py`, `backend/app/core/config.py`, `backend/app/core/errors.py`, `backend/app/core/security.py`, `backend/app/services/readiness.py`, `backend/app/services/session_manager.py`, `backend/app/services/upload_validator.py`, and `backend/app/api/*.py` (strictly read-only):

| Item | SRS v1.3 Text (Governing Baseline) | Live Phase 4 Backend Contract | Required Phase 5 Frontend Handling |
|---|---|---|---|
| **API Spec ID Numbering** | Section 21.1 (`API-01`–`API-20`): `API-01` = `/health` + `/ready`, `API-02` = create session, `API-03` = delete session, `API-04` = upload image, `API-05` = get image, `API-06` = delete image. | Phase 4 code comments use draft v1.4 IDs (`API-01` `/health`, `API-02` `/ready`, `API-03` create session, `API-04` delete session, `API-05` upload, `API-06` get, `API-07` delete, `API-25/26` jobs). | Identify endpoints primarily by **exact HTTP method + path** and **SRS v1.3 API ID**. List Phase 4 / draft v1.4 IDs only as cross-references in parentheses. |
| **Supported Image Formats** | `F01`: JPEG, PNG, BMP, TIFF, WebP | `config.py:153,220` & `upload_validator.py:28-39`: **`JPEG`, `PNG`, `WEBP` only** (BMP/TIFF return `415`) | Client pre-validation **must match the live backend** (`image/jpeg`, `image/png`, `image/webp`; `.jpg`, `.jpeg`, `.png`, `.webp`) while keeping the allowed-formats constant centralized for future expansion if BMP/TIFF are later approved. |
| **Error Envelope Correlation Field** | Section 25: `error.request_id` | `schemas.py:24` & `errors.py:257`: **`error.correlation_id`** (plus HTTP header `X-Request-ID`) | Typed `ApiErrorDetail` reads `correlation_id`, with safe fallback to `request_id` or `response.headers.get('X-Request-ID')`. |
| **Upload Response `size_bytes`** | `F05`: `width`, `height`, `format`, `size_bytes` | `schemas.py:114-121`: `{ image_id, width, height, format, preview_url }` (**no `size_bytes`**) | Retain `sizeBytes: number` from the client `File.size` in workspace state alongside backend `width`, `height`, `format`, and `preview_url`. |
| **Readiness Response Shape & Live `503`** | Section 21.1 `API-01`: `{status, opencv_version, ocr_available}` | `schemas.py:42-80` & `readiness.py:247-260`: richer schema (`ready`, `status`, `storage_ok`, `engines`, `devices`, `ocr_available`, `external_ai_enabled`, `checks`); live `backend\.venv` returns **HTTP `503`** (`status: "not_ready"`, `missing:cv2,numpy`). | Parse the **actual implemented backend schema** using the single canonical `ReadinessCheckResult` contract (Section 5.2). Treat `503` with a valid `ReadinessResponse` body as a normal `not_ready` capability report, **not** as an unavailable backend. |
| **Vitest Test Directory** | `F106` / Section 26: `tests/frontend/` | Phase 2 colocates tests in `frontend/src/` (`vite.config.ts` root is `frontend/`) | Keep tests colocated in `frontend/src/` (see Risk R-06); do **not** move files outside `frontend/` without approval. |
| **Image Retrieval `variant` Query Param** | Section 21.1 `API-05`: optional `?variant=` query param | `sessions.py:332-367`: no `variant` param implemented (deferred to CV phases) | Fetch `preview_url` verbatim from `POST /api/v1/sessions/{sid}/images`; do not send `variant` query parameters in Phase 5. |
| **Cookie Auth / CSRF Issuance** | `SEC-13`: CSRF protection where cookie-based ambient credentials are used | `build_csrf_cookie_options()` sets `httponly: False` (JS-readable), **but no backend route currently calls `response.set_cookie()`** to issue `scanner_auth` or `scanner_csrf`. Default localhost mode is `auth_mode="none"`. | Document verified cookie attributes and backend issuance gap (Section 5.4 & Risk R-12). Do not imply cookie-auth login/CSRF issuance exists today. |

### 1.4 Baseline Governance & Draft v1.4 Note

- **Approved Governing Baseline:** **SRS v1.3** (`Documentation/Document_Scanner_App_V2_SRS_v1.3.docx`) governs this Phase 5 plan, including its 12-phase roadmap (Section 28), `F01–F129` core requirements, `API-01–API-20` proposed endpoint table, `NFR-01–NFR-08`, `SEC-01–SEC-13`, and Section 22 UI/accessibility requirements.
- **Unapproved Draft Notice:** **SRS v1.4** (`Documentation/Document_Scanner_App_V2_SRS_v1.4.docx`) is a **pending revised draft** that has **not** received formal user approval and **does not override SRS v1.3**. Items introduced exclusively in draft v1.4 (e.g., `F133–F176`, Deep-Learning/Hybrid engines, Model Registry, `/lab` Model Laboratory, `API-21–API-27`) are **not** treated as approved requirements in this plan.
- **Status Metadata Note:** SRS v1.3's internal Document Control table still carries `Final Revised Draft — Pending User Approval` dated `2026-12-17`. Formal baseline tracking rests on project governance designating v1.3 as the governing baseline pending any future formal sign-off on v1.4.
- **Draft v1.4 Dependency Flag:** The live Phase 4 backend already exposes `external_ai_enabled` on `GET /api/v1/ready` and session-scoped job routes (`GET/POST /api/v1/sessions/{sid}/jobs/{jid}[/cancel]`, derived from draft v1.4 `F172`/`F175`). In Phase 5, the frontend reads `external_ai_enabled` strictly because it is part of the live `GET /api/v1/ready` JSON payload — **without** treating draft v1.4 requirements (`F172`–`F176`) as approved scope — and **defers** job-polling hooks/UI (Section 5.1).

---

## 2. SRS v1.3 Requirement Mapping

### 2.1 In-Scope Phase 5 Requirements (Traceable to SRS v1.3)

| SRS v1.3 ID | Requirement Name | Phase 5 Scope & Deliverable | Status / Dependency |
|---|---|---|---|
| **F01** | Single Image Upload | Accessible file picker inside `DropZone`, client pre-checks (`JPEG`, `PNG`, `WEBP` only), multipart upload to `POST /api/v1/sessions/{sid}/images` (v1.3 `API-04`). | **`PARTIAL`** — live Phase 4 backend supports `JPEG`/`PNG`/`WEBP` only; BMP/TIFF are unavailable and remain unresolved/deferred pending baseline reconciliation (`R-01`). **Full SRS v1.3 `F01` completion is not claimed in Phase 5.** |
| **F03** | Drag & Drop | Visual drag-over state, capture dropped `File` objects, ignore non-file drops safely, prevent browser navigation, inline rejection notices. | **Ready (independent + live upload endpoint)**. |
| **F05** | Image Preview | Upright responsive preview rendering `preview_url` (or transient preview while uploading), metadata display (`width`, `height`, `format`, client `size_bytes`), object URL revocation on unmount/change, graceful `404` handling. | **Ready (live Phase 4 backend)**. |
| **F06** | Image Validation *(client layer)* | Client-side pre-validation (allowed extensions/MIME, non-empty, `<= 25 MB`, single-file guard) + full mapping of server `413/415/422` validation errors. | **Ready (client + live Phase 4 backend)**. |
| **F08** | Image Replacement | Cancel in-flight upload/fetch via `AbortController`, upload replacement image **before** deleting the prior image (verified in source, Section 5.3), swap active record atomically **only on success**, preserve prior active image if replacement fails, revoke stale object URLs, best-effort delete old `image_id`. Browser abort/timeout does not roll back committed server uploads (mitigated via session TTL cleanup, `R-15`). | **Ready pending mandatory Stage 4 live 2-image smoke test** (Section 7.2, `R-13`). |
| **F09** | Image Removal | Invoke `DELETE /api/v1/sessions/{sid}/images/{image_id}` (v1.3 `API-06`), revoke preview object URL, clear client state, handle `404`/`409` cleanly, return workspace to empty state. | **Ready (live Phase 4 backend)**. |
| **F82** | Modern Dashboard | Clean React + Tailwind CSS layout organizing navigation, workspace, system status, and clear primary upload/action hierarchy. Future Scan/Batch/Export panels remain cleanly unimplemented (no fake buttons calling missing endpoints). | **Foundation ready**. Full 3-click upload→scan→export flow (`NFR-06`, `F82`) completes in SRS v1.3 Phase 6+ when detection/scan/export endpoints exist. |
| **F83** | Responsive Interface | Clean reflow at `375px`, `768px`, `1024px`, `1440px+` with zero horizontal overflow, responsive workspace split/stack, touch-friendly `>= 44×44px` interactive targets. | **Ready (independent)**. |
| **F84** | Dark Mode | Tailwind v4 `@custom-variant dark` class-based dark theme toggle persisted in `localStorage` with finalized inline pre-paint init script (Section 6.3) and WCAG AA contrast across all surfaces and white-document canvas surround. | **Ready (independent)**. |
| **F85** | Light Mode | Accessible default Light Mode with crisp neutral slate surfaces and tinted canvas surround so white documents stand out clearly. | **Ready (independent)**. |
| **F88** | Interactive Workspace *(foundation)* | Central workspace container coordinating loaded image preview, action toolbar, status/readiness sidebar, semantic ARIA labels, keyboard focus states, and explicit extension slot for Phase 6/7 overlay canvas. | **Foundation only**. Boundary overlays, corner dragging, zoom/pan, and live scan previews are **deferred** to SRS v1.3 Phase 6 / Phase 7. |
| **F90** | Notifications | Non-blocking loading spinners/progress notices (immediate visual state within 100 ms), dismissible accessible toast stack (`role="status"` / `role="alert"`), auto-dismiss for success/info, persistent until acknowledged for warnings/errors. | **Ready (independent)**. |
| **F91** | Error Messages | Structured mapper translating Phase 4 `error.code`, HTTP status (`400`–`504`), and network/abort errors into plain-language actionable messages with recovery buttons (e.g., Retry, Choose Another File, Start New Session) and optional `correlation_id` reference. Never displays stack traces or `[object Object]`. | **Ready (live Phase 4 error envelope)**. |
| **F106** | Frontend Tests | Standalone Vitest + React Testing Library suite covering utilities, typed API client (mocked `fetch`), contexts, hooks, upload/drag-drop, preview, workspace, notifications, errors, theme toggle, and accessibility assertions. | **Ready (independent)**. |
| **Sec. 22 (A11y)** | Accessibility (WCAG 2.1 AA) | Semantic HTML landmarks, skip link, keyboard-operable controls, visible `focus-visible` indicators, `>= 4.5:1` normal / `>= 3:1` large & UI contrast in Light & Dark modes, `prefers-reduced-motion`, ARIA live regions. *(Note: SRS v1.3 defines Accessibility in Section 22; `NFR-08` in v1.3 covers Security & Privacy.)* | **Ready (independent)**. |
| **NFR-08 / SEC-01, 02, 04, 11, 13** | Security & Privacy (Frontend alignment) | Explicit same-origin `/api` proxy usage, client upload pre-validation aligned with `SEC-04`, zero raw image/filename telemetry or external tracking, accurate backend-processing privacy notice (Section 5.5), `X-Request-ID` propagation, CSRF helper contract aligned with verified backend behavior (Section 5.4). | **Ready (localhost default)**; remote cookie issuance noted as separate gate (R-12). |

### 2.2 Explicit Non-Goals (Deferred per SRS v1.3 Roadmap — NOT Implemented in Phase 5)

| SRS v1.3 IDs | Capability | SRS v1.3 Phase | Handling in Phase 5 |
|---|---|---|---|
| `F10, F13–F15, F21–F25, F28, F30–F34, F36–F38, F42, F55, F72–F74, F80` | Core document detection, 4-corner overlays, homography warp, basic V1 enhancement, PNG/JPEG/PDF export | Phase 6 | Extension slot reserved inside `ScannerWorkspace`; **no** detection/scan/enhance/export endpoint calls or CV logic. |
| `F11–F12, F16–F20, F35, F39–F41, F43–F54, F87, F89` | Advanced detection, advanced enhancement, manual corner drag/loupe/zoom/pan, before/after comparison, keyboard shortcuts | Phase 7 | **No** corner-drag/zoom math, **no** fake sliders, **no** comparison/shortcuts UI. |
| `F02, F04, F56–F71, F75–F78, F81, F86, F99` | Multi-file upload, camera capture, batch queue & job polling, multi-page organizer, bulk ZIP, processing dashboard | Phase 8 | **Deferred** (including job polling — see Section 5.1). |
| `F111–F122` | Document quality assessment & 7-class classification | Phase 9 | **No** quality/classification API calls or UI. |
| `F123–F129` | OCR extraction, preview, searchable PDF, clipboard copy, TXT export, language selector | Phase 10 | **No** OCR API calls or UI. |
| `F130–F132` | Scan History, Document Comparison, Processing Configuration Profiles | OPTIONAL / PROPOSED | Explicitly excluded. |
| *Draft v1.4-only items (`F133–F176`, `API-21–API-27`)* | DL/Hybrid engines, Model Registry, `/lab` Model Lab, generic job-queue framework, model rollback | **Not approved in v1.3** | Explicitly excluded from Phase 5 (pending any future approval of SRS v1.4). |

---

## 3. Proposed Component Architecture

Keep the architecture minimal, flat, and cohesive using native React 19 primitives (Context + `useReducer`/`useState` + custom hooks). No Redux, Zustand, TanStack Query, or UI component library is introduced.

### 3.1 Provider & Route Hierarchy

```mermaid
flowchart TD
    Root["main.tsx (StrictMode + BrowserRouter)"]
    Root --> Theme["ThemeProvider (F84 / F85, synced w/ pre-paint script)"]
    Theme --> Notify["NotificationProvider (F90, non-nested live regions)"]
    Notify --> Session["SessionProvider (single-flight POST/DELETE /api/v1/sessions)"]
    Session --> App["App.tsx (Routes)"]
    App --> LayoutRoute["Route element=<AppShell /> (renders <Outlet />)"]
    LayoutRoute --> Home["Nested Route '/': HomePage -> ScannerWorkspace + SystemStatusPanel"]
    LayoutRoute --> NotFound["Nested Route '*': NotFoundPage"]
```

### 3.2 Component & Module Responsibilities

| Layer | Module | Responsibility |
|---|---|---|
| **Types** | `src/types/api.ts` | Exact TypeScript mirror of **Phase 5-used** Phase 4 Pydantic schemas (`HealthResponse`, `CapabilityState`, `CapabilityStatus`, `DeviceStatus`, `ReadinessResponse`, `ReadinessCheckResult`, `SessionCreateRequest`, `SessionCreateResponse`, `SessionDeleteResponse`, `ImageUploadResponse`, `ImageDeleteResponse`, `ApiErrorDetail`, `ApiErrorEnvelope`). String union / `as const` objects (no TS `enum` due to `erasableSyntaxOnly`). **Job-polling types are intentionally deferred** (Section 5.1). |
| **Utilities** | `src/utils/cn.ts` | Tiny conditional class-name joiner (replaces `clsx`). |
| | `src/utils/validation.ts` | Client-side file pre-validation rules aligned with live Phase 4 backend (`JPEG`, `PNG`, `WEBP`; non-empty; `<= 25 MB`; extension vs MIME check; human-readable byte/dimension formatters). Centralized constants for future format updates. |
| | `src/utils/errorMessages.ts` | Maps `ApiClientError` (`code`, `status`, `isNetworkError`, `isTimeout`, `isAborted`, `correlationId`) → `{ title, message, recoveryHint, retryable, actionType }` for `F91`. Guarantees raw tracebacks or `[object Object]` never surface. |
| **Service Layer** | `src/services/api.ts` | Native `fetch` HTTP client with `API_BASE_URL` (`VITE_API_BASE_URL ?? ''`), `encodeURIComponent()` on all `sessionId`/`imageId` path parameters, `crypto.randomUUID()` with `crypto.getRandomValues` RFC 4122 v4 fallback (never `Math.random()`) for `X-Request-ID`, combined external `AbortSignal` + per-request timeout with pre-abort short-circuit, `clearTimeout` and listener cleanup in `finally`, distinct `isAborted` vs `isTimeout` classification, `credentials: 'same-origin'` default, `X-CSRF-Token` helper aligned with verified backend behavior (Section 5.4), uniform `ApiClientError` class, runtime type guard for `ReadinessResponse`, and typed functions strictly for **Phase 5-used live endpoints** (`getHealth(signal?)`, `getReadiness(signal?)`, `createSession(body?, signal?)`, `deleteSession(sessionId, signal?)`, `uploadImage(sessionId, file, signal?)`, `buildImageUrl(sessionId, imageId)`, `deleteImage(sessionId, imageId, signal?)`). |
| **Contexts** | `src/contexts/ThemeContext.tsx` | Manages `'light' | 'dark'` theme (`'light'` default per `F85`), synchronized with the `index.html` pre-paint script (key: `'doc-scanner-theme'`), persists preference safely in `localStorage`, keeps `.dark` class on `document.documentElement` aligned. |
| | `src/contexts/NotificationContext.tsx` | Queue of toast notifications (`info | success | warning | error`), bounded stack (e.g., max 4 visible), auto-dismiss for `success`/`info` (e.g., 5 s, paused on hover/focus), persistent until dismissed for `warning`/`error` (`F90`), deduplication key option. |
| | `src/contexts/SessionContext.tsx` | Manages ephemeral `sessionId`, `createdAt`, `expiresAt`, status (`idle | creating | active | closing | expired | error`), lazy **single-flight** `ensureSession()` creation on first upload (concurrent calls share one in-flight `Promise<string>`, cleared in `finally` on both success and failure), `resetSession()`, and `closeSession()` (`DELETE /api/v1/sessions/{sid}` handling `409 session_cleanup_pending` cleanly). |
| **Hooks** | `src/hooks/useHealthStatus.ts` | Fetches/refreshes `GET /api/v1/health` and `GET /api/v1/ready` via `getHealth()` and `getReadiness()` (canonical `ReadinessCheckResult`) with `AbortController` cleanup, exposing liveness independently from readiness so HTTP `503` `not_ready` displays as degraded capability status rather than backend unavailability. |
| | `src/hooks/useDocumentUpload.ts` | Orchestrates single-image upload (`F01`/`F03`), upload-first atomic replacement (`F08` — preserves previous image active on failure; best-effort cleanup delete after swap), removal (`F09`), in-flight cancellation (`AbortController`; notes browser abort/timeout does not roll back committed server uploads, mitigated by session TTL cleanup per `R-15`), object URL lifecycle cleanup, validation errors, and `404` session-expiry recovery. |
| **UI Primitives** | `src/components/ui/Button.tsx` | Accessible button with `primary | secondary | danger | ghost` variants, `min-h-11` (`44px`) touch target option, `isLoading` state with spinner & `aria-busy`, consistent `focus-visible` ring. |
| | `src/components/ui/Card.tsx` | Consistent Light/Dark surface card (`rounded-xl border shadow-sm`). |
| | `src/components/ui/StatusBadge.tsx` | Non-color-only status pill (icon/dot + explicit text label) for `connected`, `not_ready`, `unavailable`, `checking`, and capability states. |
| | `src/components/ui/Alert.tsx` | Inline accessible alert banner (`role="alert"` for errors/warnings, `role="status"` for info/success — no redundant `aria-live` overrides or nested live regions) with optional recovery action button and collapsible technical `correlation_id` reference. |
| | `src/components/ui/Spinner.tsx` | Accessible CSS-only loading spinner (`motion-safe:animate-spin`, screen-reader label). |
| | `src/components/ui/ToastContainer.tsx` | Fixed non-blocking toast stack using **two separate sibling non-nested regions**: a polite status region (`role="status"`) for info/success toasts and an assertive alert region (`role="alert"`) for warning/error toasts (never nesting `role="alert"` inside `aria-live="polite"`). Responsive width (`max-w-[calc(100vw-2rem)] sm:max-w-sm`), keyboard-dismissible close buttons (`>= 44×44px`). |
| | `src/components/ui/ThemeToggle.tsx` | Accessible switch/button toggling Light/Dark mode (`aria-label`, `aria-pressed`, inline SVG sun/moon icons). |
| **Layout** | `src/components/layout/AppShell.tsx` | Shared layout-route shell rendering React Router **`<Outlet />`** inside `<main id="main-content" tabIndex={-1}>`: skip-to-content link, `<header>`, responsive `<nav>` landmark, `<main>`, concise `<footer>` (using exact privacy statement from Section 5.5), `<ToastContainer />`. |
| | `src/components/layout/Header.tsx` | Brand wordmark, clean primary nav links (Single Scan active; zero fake links to unbuilt/deferred routes), `ThemeToggle`, and compact backend liveness/readiness indicator. |
| | `src/components/layout/SystemStatusPanel.tsx` | Expandable/compact panel showing liveness (`GET /api/v1/health`) and canonical readiness breakdown (`GET /api/v1/ready`: `httpStatus`, `data.status`, `storage_ok`, `engines`, `devices.cpu/cuda`, `ocr_available`, `external_ai_enabled`, `checks`) with explicit `Retry` button. |
| **Upload & Workspace** | `src/components/upload/DropZone.tsx` | Drag-and-drop zone + hidden `<input type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp">` triggered by an accessible `Button`. Handles drag enter/leave counter cleanly (prevents flicker over child elements), ignores non-file drags, validates pre-upload, shows inline error alert + format/size guidance. |
| | `src/components/workspace/ImagePreview.tsx` | Renders uploaded image inside a neutral matte canvas surround (so white pages stand out in both Light & Dark modes), displays dimensions (`W × H px`), format, client file size, loading/error states (e.g., `404` expired/deleted), and optional `overlaySlot?: ReactNode` prop reserved for Phase 6/7 overlays. |
| | `src/components/workspace/ImageActionsBar.tsx` | Primary action bar for an active image: `Replace Image` (hidden file input + button, `F08`), `Remove Image` (button calling `DELETE /api/v1/sessions/{sid}/images/{iid}`, `F09`), and clear non-interactive status note that scanning/detection is scheduled for Phase 6. No fake/broken scan buttons. |
| | `src/components/workspace/ScannerWorkspace.tsx` | Composes `DropZone` (empty state), uploading/progress state (with Cancel button), `ImagePreview` + `ImageActionsBar` (loaded state), inline `Alert` for workspace-level recovery errors, and reserved side-panel slot (session & privacy metadata now; future enhancement/quality/export panels in later phases). |
| **Pages** | `src/pages/HomePage.tsx` | Composes `ScannerWorkspace` and compact `SystemStatusPanel`. |
| | `src/pages/NotFoundPage.tsx` | Updated to match Light/Dark theme tokens and accessible `focus-visible` styling using `Button`/link styling inside `AppShell`. |

*(Note: `useJobPolling.ts` and `useJobPolling.test.tsx` have been intentionally deferred — see Section 5.1.)*

---

## 4. File-Level Implementation Scope

**No backend, dataset, archive, or non-Phase-5 files are touched.**

### 4.1 Files to Modify (Existing — 8 files)

1. `frontend/index.html` — Update `<title>` to `Document Scanner App V2` and add the minimal validated inline pre-paint theme initialization script (Section 6.3).
2. `frontend/tsconfig.app.json` — Explicitly declare `"strict": true` (upon user approval; see Section 12).
3. `frontend/src/index.css` — Add Tailwind v4 `@custom-variant dark (&:where(.dark, .dark *));`, base focus-visible outline styling, and `prefers-reduced-motion` safety.
4. `frontend/src/App.tsx` — Wrap nested routes (`<Route element={<AppShell />}>` with child `/` and `*` routes) in `ThemeProvider`, `NotificationProvider`, and `SessionProvider`.
5. `frontend/src/services/api.ts` — Expand with typed client for Phase 5-used live endpoints (`health`, `ready`, `sessions`, `images`) while keeping zero-argument `getHealth()` backward compatible.
6. `frontend/src/pages/HomePage.tsx` — Compose `ScannerWorkspace` and `SystemStatusPanel`.
7. `frontend/src/pages/NotFoundPage.tsx` — Align with theme tokens, `AppShell`, and `focus-visible` styles.
8. `frontend/src/App.test.tsx` — Update mocks/providers as needed and expand route/shell integration assertions.

### 4.2 New Source Files to Create (23 files)

- `frontend/src/types/api.ts`
- `frontend/src/utils/cn.ts`
- `frontend/src/utils/validation.ts`
- `frontend/src/utils/errorMessages.ts`
- `frontend/src/contexts/ThemeContext.tsx`
- `frontend/src/contexts/NotificationContext.tsx`
- `frontend/src/contexts/SessionContext.tsx`
- `frontend/src/hooks/useHealthStatus.ts`
- `frontend/src/hooks/useDocumentUpload.ts`
- `frontend/src/components/ui/Button.tsx`
- `frontend/src/components/ui/Card.tsx`
- `frontend/src/components/ui/StatusBadge.tsx`
- `frontend/src/components/ui/Alert.tsx`
- `frontend/src/components/ui/Spinner.tsx`
- `frontend/src/components/ui/ToastContainer.tsx`
- `frontend/src/components/ui/ThemeToggle.tsx`
- `frontend/src/components/layout/AppShell.tsx`
- `frontend/src/components/layout/Header.tsx`
- `frontend/src/components/layout/SystemStatusPanel.tsx`
- `frontend/src/components/upload/DropZone.tsx`
- `frontend/src/components/workspace/ImagePreview.tsx`
- `frontend/src/components/workspace/ImageActionsBar.tsx`
- `frontend/src/components/workspace/ScannerWorkspace.tsx`

### 4.3 Planned New Test Files (12 Total — Colocated per Phase 2 Convention)

*(Reconciliation `P-01` / `P-02`: Eight of the twelve planned new test files were **created early during Stage 1**, alongside updates to the single pre-existing `frontend/src/App.test.tsx`, giving **9 Stage 1 test files on disk** and leaving **4 new component/shell test files remaining for Stage 4**. Total across Phase 5 without double-counting: **8 (new, Stage 1 early) + 4 (new, Stage 4 remaining) + 1 (updated existing `App.test.tsx`) = 13 test files**.)*

**Created early in Stage 1 (8 of 12 new files, plus updated existing `App.test.tsx` = 9 test files on disk):**
- `frontend/src/utils/validation.test.ts`
- `frontend/src/utils/errorMessages.test.ts`
- `frontend/src/services/api.test.ts`
- `frontend/src/contexts/ThemeContext.test.tsx`
- `frontend/src/contexts/NotificationContext.test.tsx`
- `frontend/src/contexts/SessionContext.test.tsx`
- `frontend/src/hooks/useHealthStatus.test.tsx`
- `frontend/src/hooks/useDocumentUpload.test.tsx`

**Remaining new test files for Stage 4 (4 of 12 new files):**
- `frontend/src/components/upload/DropZone.test.tsx`
- `frontend/src/components/workspace/ImagePreview.test.tsx`
- `frontend/src/components/workspace/ScannerWorkspace.test.tsx`
- `frontend/src/components/layout/AppShell.test.tsx`

### 4.4 Protected / Out-of-Scope Files (Explicitly Untouched)

- Entire `backend/` tree (Phase 4 remains `PARTIAL` and untouched).
- `frontend/package.json`, `frontend/package-lock.json` (zero dependency changes).
- `frontend/vite.config.ts`, `frontend/eslint.config.js`, `frontend/tsconfig.json`, `frontend/tsconfig.node.json`.
- `datasets/`, `evaluation/`, `scripts/`, `results/`, root `tests/`, `.gitignore`, `README.md`, all zip archives, SRS documents (`v1.3` and `v1.4`), and Phase 3/Phase 4 documentation.

---

## 5. API Integration Strategy

### 5.1 Live Endpoints Integrated vs. Deferred Endpoints

| Method & Path | SRS v1.3 ID *(Phase 4 / draft v1.4 ID)* | Phase 4 Status | Phase 5 Integration |
|---|---|---|---|
| `GET /api/v1/health` | `API-01` *(`API-01`)* | **PASS** | `getHealth(signal?: AbortSignal): Promise<HealthResponse>` — zero-arg calls preserved (`getHealth()`). |
| `GET /api/v1/ready` | `API-01` *(`API-02`)* | **PARTIAL** (`503` in `.venv`) | `getReadiness(signal?: AbortSignal): Promise<ReadinessCheckResult>` — canonical contract in Section 5.2. |
| `POST /api/v1/sessions` | `API-02` *(`API-03`)* | **PASS** | `createSession(body?: SessionCreateRequest, signal?: AbortSignal)` — lazy **single-flight** creation via `ensureSession()` (concurrent calls share one in-flight promise, cleared in `finally` on success or failure). |
| `DELETE /api/v1/sessions/{sid}` | `API-03` *(`API-04`)* | **PASS** | `deleteSession(sessionId, signal?)` — URL-encodes `sessionId` via `encodeURIComponent()`; explicit session reset; handles `409 session_cleanup_pending` non-destructively. |
| `POST /api/v1/sessions/{sid}/images` | `API-04` *(`API-05`)* | **PASS** (single-file) | `uploadImage(sessionId, file, signal?)` — URL-encodes `sessionId` via `encodeURIComponent()`; sends `FormData` with field name `file` (browser sets multipart boundary). |
| `GET /api/v1/sessions/{sid}/images/{iid}` | `API-05` *(`API-06`)* | **PASS** (no `variant`) | `buildImageUrl(sessionId, imageId)` (encoding both IDs via `encodeURIComponent()`) / `preview_url` verbatim from upload response. Respects `Cache-Control: no-store`. |
| `DELETE /api/v1/sessions/{sid}/images/{iid}` | `API-06` *(`API-07`)* | **PASS** | `deleteImage(sessionId, imageId, signal?)` — encodes both IDs via `encodeURIComponent()`; removes active uploaded image (`F09`) and performs best-effort cleanup of superseded image after atomic replacement (`F08`). |
| `GET/POST /api/v1/sessions/{sid}/jobs/{jid}[/cancel]` | *Not in v1.3* *(`API-25/26`)* | **PASS** | **DEFERRED from Phase 5.** Reassessment: Phase 5 has no async job UI, scanning workflow, batch queue, or consumer for job polling. Adding `useJobPolling` and job DTOs now would introduce dead abstractions without an immediate use case. Add typed client functions and polling hook in the first phase that actually consumes async jobs (e.g., Batch/OCR in SRS v1.3 Phase 8 / Phase 10, or an approved v1.4 async scan phase). |
| `GET/POST /api/v1/jobs/{jid}[/cancel]` | *Not in v1.3* *(`API-25/26` operator)* | **PASS** | **Excluded** (operator-only fail-closed routes). |
| `API-07`–`API-20` (Detect, Scan, Enhance, Corners, Quality, Classify, OCR, Languages, Batch, Pages, Export, Download) | `API-07`–`API-20` *(`API-08`–`API-21`)* | **DEFERRED** | **NOT implemented, NOT called, NOT mocked as active UI.** |
| Registry / Devices / Lab / Model Rollback | *Not in v1.3* *(`API-22`–`API-24`, `API-27`)* | **DEFERRED** | **NOT implemented, NOT called, NOT approved in v1.3.** |

### 5.2 Canonical Readiness API Contract (`GET /api/v1/ready`)

Verified directly against `backend/app/api/health.py:29-54`, `backend/app/services/readiness.py:191-260`, and `backend/app/models/schemas.py:42-80`:

```ts
export const CAPABILITY_STATES = [
  'installed',
  'importable',
  'operational',
  'uninitialized',
  'unavailable',
  'failed',
] as const

export type CapabilityState = (typeof CAPABILITY_STATES)[number]

export interface CapabilityStatus {
  available: boolean
  mandatory: boolean
  state: CapabilityState
  reason: string | null
}

export interface DeviceStatus {
  cpu: CapabilityStatus
  cuda: CapabilityStatus
}

export interface ReadinessResponse {
  ready: boolean
  status: string // Backend returns "ready" | "not_ready"
  storage_ok: boolean
  engines: Record<string, CapabilityStatus> // "classical_cv" | "deep_learning" | "ocr"
  devices: DeviceStatus
  ocr_available: boolean
  external_ai_enabled: boolean
  checks: Record<string, boolean> // "storage" | "classical_cv" | "cpu"
}

export interface ReadinessCheckResult {
  httpStatus: 200 | 503
  data: ReadinessResponse
}

export function getReadiness(signal?: AbortSignal): Promise<ReadinessCheckResult>
```

**Single Canonical Behavior Across Client, Hooks, UI, Errors, and Tests:**

| Response Scenario | `getReadiness()` Outcome | `useHealthStatus` State | UI Representation (`Header` / `SystemStatusPanel`) |
|---|---|---|---|
| **HTTP `200` + valid `ReadinessResponse`** | **Resolves** `{ httpStatus: 200, data }` | `readinessStatus: 'ready'`, `readiness: result` | `Ready` badge + capability rows. |
| **HTTP `503` + valid `ReadinessResponse`** *(current live `backend\.venv`: `missing:cv2,numpy`)* | **Resolves** `{ httpStatus: 503, data }` *(does **NOT** throw!)* | `readinessStatus: 'not_ready'`, `readiness: result` | `Not Ready` badge showing specific missing/unavailable capabilities (e.g., `classical_cv: unavailable — missing:cv2,numpy`). **Backend liveness remains `Connected` if `/health` succeeded — NEVER labeled "Backend Unavailable" solely due to `503 /ready`.** |
| **HTTP `503` with `ErrorResponse` body** *(e.g., `server_busy` concurrency cap at `security.py:438-446`)* | **Throws `ApiClientError`** (`status: 503`, `code: 'server_busy'`) | `readinessStatus: 'error'`, `readinessError` | Alert banner with recovery action (`Retry`) and optional `correlation_id`. |
| **Unexpected HTTP status (`500`/`502`/`504`, etc.) or non-JSON / malformed payload** | **Throws `ApiClientError`** | `readinessStatus: 'error'`, `readinessError` | Alert banner explaining readiness check failed (distinct from `not_ready` and distinct from `/health` liveness failure). |
| **Network error (`TypeError`) or timeout** | **Throws `ApiClientError`** (`isNetworkError` / `isTimeout`) | `readinessStatus: 'error'`, `readinessError` | Retryable connection/timeout error alert. |
| **Aborted (`AbortSignal`)** | **Propagates abort error** (`isAborted: true`) | Ignored cleanly on unmount / superseded fetch | No toast or error flash. |

> **Client Handling vs. Actual Operational Readiness (`P-03`):** A **successfully handled HTTP `503` readiness response** means `getReadiness()` parsed a valid `ReadinessResponse` (`{ httpStatus: 503, data }`), kept backend liveness distinct (`Connected` when `/health` succeeds), and surfaced missing-capability diagnostics without throwing or mislabeling the backend as unavailable. It does **not** mean the backend is operationally ready for document scanning or CV processing — actual backend operational readiness remains **`not_ready`** (`ready: false`, e.g., `cv2`/`numpy` absent in `backend\.venv`) until `GET /api/v1/ready` returns HTTP `200` with `ready: true`.

### 5.3 Verified Atomic Image Replacement Strategy (`F08`)

**Backend Inspection Evidence (Read-Only):**
- `backend/app/services/session_manager.py:74` — `SessionRecord.images` is `dict[UUID, StoredImageRecord] = field(default_factory=dict)`, keyed by unique `image_id`.
- `backend/app/services/session_manager.py:519-539` — `register_image()` assigns `record.images[image_record.image_id] = image_record` without overwriting, evicting, or capping prior images.
- `backend/app/core/config.py` — **No per-session image-count cap exists** (only `max_active_sessions = 100` globally, `max_upload_bytes = 25 MB`, `max_image_pixels = 40 MP`, `max_image_width/height = 12000`).
- `backend/app/api/sessions.py:221-329` — `upload_image()` generates a fresh `image_id = uuid.uuid4()` and fresh UUID-based `safe_filename`, writes atomically to `session.uploads_dir`, and calls `register_image()`.
- `backend/app/services/session_manager.py:574-592` — `delete_image()` pops and unlinks only the specified `image_id` and its confined file path.
- **Test-Coverage Gap Identified:** `backend/tests/test_uploads_and_security.py:37-76` verifies only a single image per session (`s1` vs `s2` isolation). **No existing automated backend test exercises 2+ simultaneous images in one session.** Code inspection establishes multi-image support, and a **mandatory** two-image, single-session live smoke test **must** be executed during Stage 4 integration verification (exact steps and expected results in Section 7.2, `R-13`).

**Finalized Replacement Sequence (Upload-First Atomic Swap):**
1. Cancel any pending upload/replacement request via `AbortController`.
2. Pre-validate the replacement `File` client-side (`F06`). If invalid → abort immediately, emit inline error alert, **keep `previousImage` active and usable**.
3. Call `POST /api/v1/sessions/{sid}/images` with the replacement file while keeping `previousImage` visible (with a non-destructive replacing/loading indicator and Cancel button).
4. If the replacement upload fails (`4xx`/`5xx`/network/timeout/abort) → **keep `previousImage` active and usable**, clear the replacing indicator, and show an actionable error alert (`F91`, suppressed on intentional user abort).
5. Only after `201 Created`:
   - Atomically swap `activeImage = newImage` in state (and revoke any superseded client object URL).
   - Call `DELETE /api/v1/sessions/{sid}/images/{previousImage.image_id}` as a **best-effort cleanup**.
   - If cleanup delete fails (e.g., `404` already removed or transient error), **keep `newImage` active** and log a non-blocking warning notification rather than rolling back or breaking the active workspace.

**Upload Abort / Timeout Server-Commit Race (`C-03`):**
- Browser-side `AbortController` cancellation or client timeout **does not guarantee server-side cancellation or rollback** of an upload request already received by FastAPI.
- If the backend finishes validating and commits a newly uploaded image while the browser aborts, times out, or loses the connection before receiving the `201 Created` response, the client will not receive the new `image_id` — leaving a possible **orphaned image** inside the active session directory.
- `previousImage` is **never** deleted prematurely (deletion occurs only after a received `201 Created`).
- **Accepted Residual-Risk Mitigation (`R-15`):** Session TTL expiration (sliding 30 min idle / 4 hr hard max lifetime) and explicit `DELETE /api/v1/sessions/{sid}` purge any orphaned session images automatically without requiring backend changes in Phase 5.

### 5.4 Transport, Security & Verified CSRF Cookie Contract

1. **Base URL & Proxy:** Uses `import.meta.env.VITE_API_BASE_URL ?? ''`, routing relative `/api/v1/...` requests through Vite's `/api` proxy in dev and the unified reverse-proxy origin in production.
2. **Backward-Compatible `getHealth()`:**
   - Signature: `export async function getHealth(signal?: AbortSignal): Promise<HealthResponse>`
   - Calling `getHealth()` with **no arguments** remains 100% compatible with existing callers and mocks (`App.test.tsx`).
   - Passing an `AbortSignal` merges it with the default request timeout controller so unmount/refresh cancels cleanly.
3. **Correlation IDs (`X-Request-ID`) & Path Encoding:**
   - Generate a safe correlation ID per outgoing request using `crypto.randomUUID()`. When `crypto.randomUUID` is unavailable, generate an RFC 4122 UUIDv4 strictly using **`crypto.getRandomValues`** (`Uint8Array(16)` with version/variant bit masking). **`Math.random()` is explicitly prohibited for UUID generation.** Read the echoed `X-Request-ID` header / `error.correlation_id` JSON body (fallback `error.request_id`) for support display in error alerts (`F91`, `SEC-11`).
   - Encode every `sessionId` and `imageId` inserted into API URL paths with `encodeURIComponent()` (never raw string interpolation).
4. **Verified Cookie Attributes & CSRF Contract (`SEC-13`):**
   - Inspected `backend/app/core/config.py:103-110, 324-337`, `backend/app/core/security.py:157-176, 396-419`, and `backend/tests/test_concurrency_and_isolation.py:455-462`:
     - Auth cookie (`scanner_auth`): `httponly: settings.cookie_httponly` (default `True`; required `True` in remote cookie mode), `secure: settings.effective_cookie_secure` (`False` on localhost, `True` on remote), `samesite: "lax"`, `path: "/"`. **Not JS-readable.**
     - CSRF cookie (`scanner_csrf`): `build_csrf_cookie_options()` explicitly sets **`httponly: False`** (**JS-readable**), `secure: settings.effective_cookie_secure`, `samesite: settings.cookie_samesite` (`"lax"`), `path: "/"`, host-only domain.
     - Validation (`security.py:396-419`): enforced **only** when `auth_mode == "cookie"` on `POST`, `PUT`, `PATCH`, `DELETE`. Requires matching `scanner_csrf` cookie and `X-CSRF-Token` header (`hmac.compare_digest`), plus allowed `Origin`/`Referer` (`403 missing_origin` if both absent).
     - **Verified Backend Gap:** No backend route currently calls `response.set_cookie(...)` to issue `scanner_auth` or `scanner_csrf` (tests inject cookies via `client.cookies.set()`). Default localhost runs with `auth_mode="none"`, so CSRF validation is inactive on localhost today.
   - **Frontend Behavior:** Use `credentials: 'same-origin'`. On state-changing requests (`POST`/`PUT`/`PATCH`/`DELETE`), safely parse `document.cookie` for `scanner_csrf` (`decodeURIComponent`) and, **only when present**, attach `X-CSRF-Token`. Zero login UI or token storage is implemented in Phase 5. Remote `auth_mode="cookie"` deployment requires a separate authorized backend decision to issue cookies (Risk R-12).
5. **Image Preview URL Auth Note:** Standard `<img src={preview_url}>` works seamlessly in `none` and same-origin `cookie` auth modes. If a future remote deployment enables `bearer` auth mode, `<img>` cannot attach `Authorization` headers and will require a `fetch` → `URL.createObjectURL(blob)` adapter.
6. **Timeouts & Cancellation (`C-05`):**
   - Every API helper accepts an optional external `AbortSignal` merged with a configurable timeout controller (default `15s` for JSON metadata calls, `45s` for image upload to accommodate the backend `30s` validation deadline).
   - **Pre-aborted external signal:** If `signal?.aborted` is already `true` before `fetch()` is invoked, short-circuit immediately without issuing a network request and reject with an `ApiClientError` flagged `isAborted: true` (`isTimeout: false`).
   - **Caller cancellation vs. timeout distinction:** Track two separate internal causes so the error classifier sets **exclusively** `isAborted: true` (caller/user cancel) **or** `isTimeout: true` (client deadline expired). Intentional caller/user cancellation is suppressed in UI/hooks and **must never be reported as an ordinary API failure**; timeouts surface as actionable, retryable timeout errors (`F91`).
   - **Mandatory cleanup in `finally`:** Always call `clearTimeout(timeoutId)` and detach the external `abort` event listener (`signal.removeEventListener('abort', onExternalAbort)`) inside a `finally` block so neither timers nor listeners leak on resolve, reject, abort, or timeout.
   - **Single-flight session creation (`C-04`):** `SessionContext.ensureSession()` holds a ref to any in-flight `Promise<string>`. Concurrent callers await that same promise (emitting exactly one `POST /api/v1/sessions`). On success, `sessionId` is stored and returned to all waiters; on failure, the error propagates to all waiters and the in-flight ref is cleared in `finally` so a subsequent retry creates a new request.
7. **Uniform `ApiClientError`:** Parses `{ error: { code, message, correlation_id, details } }` defensively (also falling back to `request_id` or `X-Request-ID`), handles non-JSON / proxy HTML `502`s, network `TypeError`, and `AbortError`, and never displays raw objects or tracebacks to users.
8. **Session Expiry Recovery (`404`):** Because Phase 4 sessions are in-memory with sliding 30 min idle / 4 hr hard max TTL (and cleared on backend restart), if upload/delete returns `404` with a session-missing code, the UI presents a clear explanation and a one-click `Start New Session` recovery action.

### 5.5 Image-Processing Privacy Statement (Accurate Baseline Wording)

To avoid misleading users into thinking image processing occurs entirely inside the browser or guaranteeing the physical host of the backend, all privacy notices in `AppShell` footer, `ScannerWorkspace` side panel, and documentation will use consistent, accurate wording based on:

> **"Images are sent to the configured Document Scanner backend for processing. The Phase 5 frontend does not directly call external AI or third-party services. Any downstream processing depends on the backend deployment and configuration."**

- The browser uploads images over HTTP(S) to the configured API origin (`/api/v1/...`, proxied to the configured backend).
- The frontend **cannot** independently guarantee whether that backend runs on the same physical machine or a remote server, nor control downstream processing performed by the backend; both depend on deployment and configuration.
- Phase 5 frontend assets reference **zero** external CDNs, font APIs, analytics trackers, or third-party AI/OCR endpoints.

---

## 6. Accessibility & Responsive Design Strategy

### 6.1 Responsive Breakpoints (`F83`: `375px` → `1440px+`)

| Viewport Tier | Width | Layout Strategy |
|---|---|---|
| **Mobile (Small)** | `375px` – `639px` | Single-column vertical stack; compact header with wrapped/minimal actions (no overflow); `DropZone` fills width (`min-h-56`); `ImageActionsBar` stacks or wraps buttons full-width (`min-h-11`); `SystemStatusPanel` collapsed by default; toast stack pinned bottom full-width minus `1rem` margins. |
| **Tablet** | `640px` – `1023px` (`sm`/`md`) | Single-column workspace with wider breathing room (`px-6`), horizontal action bar buttons, side-by-side metadata grid inside `ImagePreview`, expandable 2-column capability cards in `SystemStatusPanel`. |
| **Laptop / Desktop** | `1024px` – `1279px` (`lg`) | Two-column workspace grid (`lg:grid-cols-[minmax(0,1fr)_320px]`): primary interactive workspace on the left, compact session/info & readiness sidebar on the right. |
| **Widescreen Desktop** | `1280px` – `1440px+` (`xl`/`2xl`) | Centered container (`max-w-7xl mx-auto`), generous matte canvas surround around `ImagePreview` (`min-h-[420px]`), `max-h-[70vh] object-contain` preserving aspect ratio with zero horizontal scrollbar. |

- **Touch Targets (`F83`):** Every button, link button, theme toggle, dismiss icon button, and upload trigger enforces `min-h-11 min-w-11` (`44×44px`) on touch/mobile viewports.
- **Zero Overflow:** Apply `min-w-0` on grid/flex children, `break-words` / `truncate` on long filenames, and avoid hiding genuine overflow bugs.

### 6.2 WCAG 2.1 AA Accessibility Plan (SRS v1.3 Section 22, `F84`, `F85`)

1. **Color Palette & Exact Computed Contrast Ratios (sRGB Relative Luminance):**
   - **Light Mode (Default — `F85`):**
     - Page surface: `bg-slate-50` (`#f8fafc`), Card surface: `bg-white` (`#ffffff`), Canvas surround: `bg-slate-100` (`#f1f5f9`) with `border-slate-300` so white document pages have crisp visible edges.
     - Primary text: `text-slate-900` (`#0f172a` — `17.06:1` on `#f8fafc`, `17.85:1` on `#ffffff`).
     - Secondary text: `text-slate-600` (`#475569` — `7.24:1` on `#f8fafc`, `7.58:1` on `#ffffff`).
     - Accent text / buttons: `text-blue-600` (`4.94:1` on `#f8fafc`), `text-blue-700` (`6.70:1` on `#ffffff`), `white` on `bg-blue-600` (`5.17:1`).
     - Status text colors: darker shades (`text-emerald-800`, `text-amber-900`, `text-red-800`) on tinted badges (`bg-emerald-50`, `bg-amber-50`, `bg-red-50`) for `>= 4.5:1` contrast.
   - **Dark Mode (`F84` via `@custom-variant dark`):**
     - Page surface: `dark:bg-slate-950` (`#020617`), Card surface: `dark:bg-slate-900` (`#0f172a`), Canvas surround: `dark:bg-slate-800` (`#1e293b`) with `dark:border-slate-700` (strong edge framing for white document pages).
     - Primary text: `dark:text-slate-100` (`#f1f5f9` — `16.30:1` on `#0f172a`).
     - Secondary text: `dark:text-slate-300` (`#cbd5e1` — `12.02:1` on `#0f172a`).
     - Accent text: `dark:text-blue-400` (`#60a5fa` — `7.02:1` on `#0f172a`); Primary button: `dark:bg-blue-600 dark:hover:bg-blue-500` with white text.
     - Status text colors: `dark:text-emerald-300`, `dark:text-amber-300`, `dark:text-red-300` on dark translucent surfaces (`>= 4.5:1`).
   - Exact contrast ratios for final badge pairings will be verified in Stage 4 QA against the rendered classes.
2. **No Color-Only Signifiers:** Every status badge, drag-over highlight, and error state pairs color with explicit text and/or icon shape + border style change.
3. **Semantic HTML & Landmarks:** Skip-to-content link (`<a href="#main-content">Skip to main content</a>`), `<header>`, `<nav aria-label="Primary navigation">`, `<main id="main-content" tabIndex={-1}>`, `<footer>`, single `<h1>` per page with logical `<h2>`/`<h3>` hierarchy.
4. **Keyboard Navigation & Focus Management:**
   - Visible `focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:focus-visible:outline-blue-400` on all interactive controls.
   - `DropZone` file trigger is a native `<button>` (Enter/Space operable).
   - Toasts expose keyboard-reachable dismiss buttons; closing a toast does not trap or lose focus.
5. **Screen-Reader Announcements & Non-Nested Live Regions:**
   - **Prohibit nested live regions and conflicting roles:** Never nest an element with `role="alert"` inside an `aria-live="polite"` (or `role="status"`) container, and never apply redundant/conflicting `aria-live` attributes on elements that already carry implicit live-region semantics (`role="status"` is implicitly `polite`; `role="alert"` is implicitly `assertive`).
   - `ToastContainer` renders **two separate sibling containers**: one `role="status"` region for non-critical info/success/loading updates, and one `role="alert"` region for validation errors, API failures, and warning alerts.
   - Inline `Alert` components use `role="status"` (info/success) or `role="alert"` (warning/error) without wrapping them in another live region.
   - Decorative inline SVGs carry `aria-hidden="true" focusable="false"`.
   - Uploaded preview `<img>` uses meaningful dynamic `alt` text (e.g., `Preview of uploaded document image (1200 × 1600 pixels, PNG)`).
6. **Reduced Motion:** Use Tailwind `motion-safe:` / `motion-reduce:` utilities so spinners and transitions respect `prefers-reduced-motion: reduce`.

### 6.3 Finalized Dark-Mode Initialization Strategy

**Single Chosen Strategy (no unresolved competing option):**

1. **Inline Pre-Paint Script in `frontend/index.html` `<head>`** (prevents avoidable Light-to-Dark flash before React mounts):
   - Reads `window.localStorage.getItem('doc-scanner-theme')`.
   - Strictly validates that the value is exactly `'dark'` or `'light'`.
   - Wrapped in `try { ... } catch {}` so blocked/unavailable storage fails safely.
   - Default when missing, invalid, or unavailable: `'light'` (SRS v1.3 `F85`) — does **not** add `.dark`.
   - Adds `dark` class to `document.documentElement.classList` **only** when stored value is `'dark'`.
   - Strictly limited to theme class initialization (no remote calls, no DOM writes beyond `classList`, no eval).
2. **React Synchronization (`ThemeContext.tsx`):**
   - Uses the exact same storage key (`'doc-scanner-theme'`) and `'light' | 'dark'` validation helper.
   - Initializes React state by reading the validated stored preference (falling back to checking whether `document.documentElement.classList.contains('dark')`, defaulting to `'light'`).
   - On every toggle, updates React state, updates `document.documentElement.classList` (`.dark`), and persists safely to `localStorage` inside `try/catch`.
3. **CSP Verification & Hash/Nonce Strategy (`C-07`):**
   - No `Content-Security-Policy` header or meta policy currently exists inside the repository (`frontend/index.html`, `frontend/vite.config.ts`, `frontend/eslint.config.js`, `backend/app/core/security.py`, `backend/app/core/errors.py`).
   - **Mandatory deployment verification:** Because reverse proxies, CDNs, or hosting platforms can inject CSP headers outside the repository, **actual production/deployment and reverse-proxy CSP headers must be verified** before releasing to any environment serving CSP.
   - When CSP restricts inline scripts, authorize this exact minimal pre-paint `<script>` via a computed **SHA-256 `'hash'`** or per-response **`'nonce'`** directive in `script-src` — **never** recommend or enable `'unsafe-inline'`.

---

## 7. Testing Strategy

All automated tests run standalone via **Vitest 5 + React Testing Library 16 + jsdom** using **mocked `fetch` / mocked API service responses** (zero dependency on a live backend or CV packages).

### 7.1 Test Matrix (13 Total: 8 New Created Early in Stage 1 + 4 Remaining New in Stage 4 + 1 Updated Existing `App.test.tsx`)

*(Reconciliation `P-01` / `P-02`: Do not sum `9` existing Stage 1 files with `12` planned new files. The `8` new Stage 1 module test files are a subset of the `12` planned new files, and `App.test.tsx` is counted once as the updated existing file: `8 + 4 + 1 = 13` total.)*

| Suite | File(s) | Key Cases Covered |
|---|---|---|
| **Utilities** | `validation.test.ts`, `errorMessages.test.ts` | Valid JPEG/PNG/WEBP accepted; BMP/TIFF/PDF/TXT rejected cleanly with backend-aligned messaging; empty file (`0` bytes) rejected; `> 25 MB` rejected; extension/MIME mismatch warning; byte formatting; error mapping for `400/401/403/404/409/413/415/422/429/500/502/503/504`, network failure, timeout, abort, `correlation_id` vs `request_id` fallback, no `[object Object]` leakage. |
| **API Client** | `api.test.ts` | Zero-argument `getHealth()` call **and** `getHealth(signal)` cancellation; exact URLs, HTTP methods, `encodeURIComponent()` escaping of `sessionId`/`imageId` path params, `FormData` field name `file`, `X-Request-ID` header including `crypto.getRandomValues` RFC 4122 UUIDv4 fallback when `crypto.randomUUID` is absent (confirming `Math.random()` is never called), `scanner_csrf` cookie → `X-CSRF-Token` header on state-changing requests only (when cookie present, decoded safely), `credentials: 'same-origin'`; **`getReadiness()` canonical `ReadinessCheckResult` contract:** resolves `{ httpStatus: 200, data }` on `200`, resolves `{ httpStatus: 503, data }` on `503` with valid `ReadinessResponse`, throws `ApiClientError` on `503` `ErrorResponse` (`server_busy`), unexpected status, malformed/non-JSON body, or network error; **timeout & cancellation (`C-05`):** pre-aborted external signal short-circuits without calling `fetch` (`isAborted: true`), caller cancellation (`isAborted: true, isTimeout: false`) vs client timeout (`isTimeout: true, isAborted: false`), `clearTimeout` and `removeEventListener('abort', ...)` executed in `finally` on both success and failure. |
| **Contexts** | `ThemeContext.test.tsx`, `NotificationContext.test.tsx`, `SessionContext.test.tsx` | Default Light mode (`F85`), sync with pre-applied `.dark` class, toggle to Dark mode (`F84`), `.dark` class on `<html>`, `localStorage` persistence & invalid/unavailable-storage fallback; toast add/dismiss/auto-dismiss timers (fake timers), persistent error/warning alerts, max stack cap; lazy session creation, reuse, **single-flight concurrency test (`C-04`)** proving multiple simultaneous `ensureSession()` calls trigger exactly **one** `POST /api/v1/sessions` (both resolving to the same `sessionId` on success and clearing the in-flight promise on failure so a subsequent retry fires a fresh request), `409` cleanup-pending handling, session reset & expiry state. |
| **Hooks** | `useHealthStatus.test.tsx`, `useDocumentUpload.test.tsx` | Separate liveness (`connected`) vs readiness (`not_ready` on `{ httpStatus: 503, data }` vs `error` on thrown `ApiClientError`), unmount abort; upload success/error, upload-first atomic replacement preserving prior image on failure (`F08`), best-effort cleanup delete after swap (non-blocking warning on cleanup failure), removal (`F09`), in-flight caller cancellation suppressed (never surfaced as ordinary API failure) while preserving `previousImage` and noting server-commit orphan residual risk (`C-03`), timeout surfaced as retryable error, object URL revocation. |
| **Upload & Workspace** | `DropZone.test.tsx`, `ImagePreview.test.tsx`, `ScannerWorkspace.test.tsx` | File picker selection (`userEvent.upload`), drag-over highlight & nested drag-enter/leave stability, drop valid file, ignore non-file drop, reject invalid dropped file with inline error; upright image render + metadata (`width`, `height`, `format`, client `size_bytes`), `404` broken preview recovery; empty → uploading (with Cancel) → loaded → replace (fail keeps old / succeed swaps) → remove → empty; exact privacy statement from Section 5.5 (including downstream backend deployment/configuration caveat); Phase 6 placeholder note without fake active endpoints. |
| **Shell & Routing** | `AppShell.test.tsx`, `App.test.tsx` | Nested `<Route element={<AppShell />}>` + `<Outlet />` rendering for `/` and `*`; skip link target `#main-content`, landmark queries (`banner`, `navigation`, `main`, `contentinfo`), theme toggle accessibility (`aria-pressed`), **non-nested live regions** (verifying no `role="alert"` is nested inside `aria-live="polite"` / `role="status"` and no conflicting/redundant `aria-live` overrides); `SystemStatusPanel` rendering `200 ready`, `503 not_ready` (while liveness stays `Connected`), and readiness request error; `NotFoundPage` rendering & `Return Home` link. |

*(Note: `useJobPolling.test.tsx` is deferred alongside `useJobPolling.ts` — see Section 5.1.)*

### 7.2 Verification Commands (Executed During Implementation Stage 4)

- `npm run build` (`tsc -b && vite build`) — confirms zero TypeScript errors and clean production bundle.
- `npm run lint` (`eslint .`) — confirms zero lint errors or React Hook rule warnings.
- `npm test` (`vitest run`) — confirms 100% passing unit, hook, component, and integration tests.
- Manual QA checklist: inspect rendered app at `375×812`, `768×1024`, `1024×768`, and `1440×900` in both Light and Dark modes; verify keyboard-only navigation, focus ring visibility, and Dark Mode reload without flash; verify actual deployment / reverse-proxy CSP headers (`C-07`, confirming hash/nonce authorization if CSP is active — never `'unsafe-inline'`).
- **Mandatory Stage 4 Two-Image Single-Session Live Smoke Test (`C-01`, `R-13`):** Execute against the live Phase 4 Uvicorn backend (read-only backend, no modifications) and record every result in the Phase 5 completion report:
  1. `GET /api/v1/health` → expect HTTP `200` (`Connected`).
  2. `GET /api/v1/ready` → expect HTTP `503` with valid `ReadinessResponse` (`status: "not_ready"`, `missing:cv2,numpy`); confirm UI keeps liveness as `Connected`.
  3. `POST /api/v1/sessions` → expect HTTP `201` with UUIDv4 `session_id`.
  4. **Initial upload:** `POST /api/v1/sessions/{sid}/images` (valid Image 1) → expect HTTP `201` (`image_id_1`); `GET` Image 1 → expect HTTP `200`.
  5. **Replacement upload (upload-first, coexisting images):** `POST /api/v1/sessions/{sid}/images` (valid Image 2) into the **same session** → expect HTTP `201` (`image_id_2`, distinct from `image_id_1`); confirm **both** `GET` Image 1 → HTTP `200` and `GET` Image 2 → HTTP `200` before cleanup.
  6. **Failed replacement:** Attempt uploading an invalid/unsupported file (e.g., `.txt` or spoofed bytes) into the same session → expect HTTP `415`/`422`; confirm active Image 2 remains intact and `GET` Image 2 → HTTP `200`.
  7. **Selective deletion:** `DELETE /api/v1/sessions/{sid}/images/{image_id_1}` → expect HTTP `200`; confirm `GET` Image 1 → HTTP `404` while `GET` Image 2 **still returns HTTP `200`**.
  8. **Final cleanup:** `DELETE /api/v1/sessions/{sid}/images/{image_id_2}` → HTTP `200`, then `DELETE /api/v1/sessions/{sid}` → HTTP `200` (`deleted: true`).

---

## 8. Dependency Assessment

| Category | Status | Decision |
|---|---|---|
| **Existing Runtime Deps** (`react`, `react-dom`, `react-router`) | Installed & locked | **Retain as-is.** Covers rendering, state/context, and SPA routing. |
| **Existing Dev Deps** (Vite 8, Tailwind v4, Vitest 5, RTL 16, ESLint 10, TS 6) | Installed & locked | **Retain as-is.** Covers bundling, styling, linting, typechecking, and unit/component testing. |
| **Proposed New Dependencies** | **None (`0` packages)** | Zero new packages required. Native `fetch`, `AbortController`, React Context, inline SVGs, Tailwind v4 utilities, and plain TS validators suffice cleanly. |
| **Optional Future Candidates (Not Requested)** | `lucide-react`, `vitest-axe` / `axe-core` | Explicitly **deferred**; do not install unless user separately approves. |
| **Security Audit (`npm audit`)** | Stage A `npm audit`: `0` vulns (per Phase 4 assessment) | Do not modify lockfile in Phase 5. Re-run `npm audit` after any future dependency change. |

---

## 9. Risks & Unresolved Decisions

| ID | Risk / Open Decision | Severity | Mitigation / Required Decision |
|---|---|---|---|
| **R-01** | **BMP / TIFF format discrepancy (`F01` is `PARTIAL`).** (`SRS v1.3 F01` lists BMP & TIFF; live Phase 4 backend allows only `JPEG`, `PNG`, `WEBP`.) | Medium | Phase 5 validates strictly against live backend (`JPEG`, `PNG`, `WEBP`) so users never see misleading acceptance followed by `415`. **Full SRS v1.3 `F01` completion is not claimed in Phase 5.** Reconcile in Phase 6+ by either expanding backend `allowed_image_formats` or amending `F01`. |
| **R-02** | **Error envelope field mismatch** (`SRS v1.3 Sec 25`: `request_id` vs live backend: `correlation_id`). | Low | Frontend parses `correlation_id` with fallback to `request_id` / `X-Request-ID`. Zero backend change needed. |
| **R-03** | **Missing `size_bytes` in upload response** (`F05`). | Low | Display client `File.size` cleanly; note server does not return normalized re-encoded size. |
| **R-04** | **Vite dev port drift (`5173` → `5174`) triggering backend `403 invalid_origin`.** | Medium | Document running Vite strictly on `http://localhost:5173` or `http://127.0.0.1:5173`; display clear `403 invalid_origin` guidance via `errorMessages.ts`. |
| **R-05** | **Deployment / reverse-proxy CSP vs. inline Dark Mode pre-paint script (`C-07`).** | Medium | No CSP exists inside the repo today, **but deployment/reverse-proxy CSP headers must be verified before release**. Authorize the minimal inline script via SHA-256 `'hash'` or per-response `'nonce'` in `script-src` — never `'unsafe-inline'`. |
| **R-06** | **Colocated tests (`frontend/src/`) vs SRS v1.3 `F106` (`tests/frontend/`).** | Low | Preserve Phase 2 colocation (`frontend/src/**/*.test.{ts,tsx}`) to avoid restructuring Vite/TS configs. Document decision for SRS traceability consistency. |
| **R-07** | **Explicit `"strict": true` in `tsconfig.app.json`.** | Low | Currently absent from `tsconfig.app.json` and `npx tsc --showConfig`. Recommend adding `"strict": true` in Stage 1 (minimal 1-line edit; needs explicit approval). |
| **R-08** | **Backend `503 /ready` during live dev (`cv2`/`numpy` absent in Phase 4 `.venv`).** | Low | Successfully handling HTTP `503` via canonical `ReadinessCheckResult` (`{ httpStatus: 503, data }`) keeps liveness `Connected` while displaying missing capabilities honestly; **it does not indicate actual backend operational readiness** (`P-03`), which remains `not_ready` until `GET /api/v1/ready` returns HTTP `200` (`ready: true`). |
| **R-09** | **Future `bearer` auth mode & `<img src={preview_url}>`.** | Low (Future) | Safe in localhost `none` and same-origin `cookie` modes. Flagged for future remote-deployment planning if bearer-only auth is selected. |
| **R-10** | **No persistent storage / in-memory backend sessions.** | Medium | Backend restart invalidates active `session_id` (`404`). Frontend handles cleanly via `Start New Session` recovery banner without crashing. |
| **R-11** | **Phase 5 scope creep into Phase 6–10 / unapproved draft v1.4 features.** | Medium | Strictly prohibit adding detection/warp/enhance/OCR/batch/job-polling/Model Lab API calls, fake processing buttons, or corner-drag logic during Phase 5. |
| **R-12** | **Remote `auth_mode="cookie"` lacks backend cookie/CSRF issuance endpoint.** | Medium (Remote Gate) | `build_csrf_cookie_options()` is JS-readable (`httponly: False`), but no backend route currently calls `response.set_cookie()`. Non-blocking on localhost (`auth_mode="none"`). Before enabling remote cookie auth, a separate authorized backend decision must add cookie/CSRF issuance. |
| **R-13** | **No automated backend test yet for 2+ simultaneous images in one session (`C-01`).** | Medium | Source inspection (`session_manager.py:74,519-539`) confirms multi-image support. **Mandatory** Stage 4 live smoke test (Section 7.2) verifies upload, replacement, failed replacement, selective deletion, and session cleanup against live Uvicorn. |
| **R-14** | **SRS v1.3 vs draft v1.4 governance ambiguity.** | Low | SRS v1.3 internal header reads draft text from `2026-12-17`, and live Phase 4 backend partially reflects draft v1.4 (`API` numbering, `external_ai_enabled`, job routes). Plan treats **SRS v1.3 as governing baseline** and flags draft v1.4 items explicitly. |
| **R-15** | **Orphaned session images after client-side upload abort/timeout (`C-03`).** | Low | Browser abort/timeout does not roll back a backend upload committed before disconnect; response loss leaves the new `image_id` unknown to the browser. `previousImage` is never deleted prematurely. Accepted residual-risk mitigation: session TTL expiration (30 min idle / 4 hr max) and explicit session deletion purge orphans automatically. |

---

## 10. Verification & Acceptance Criteria

Phase 5 is complete and ready to hand off to Phase 6+ when **all** criteria below pass:

1. **Architecture & Boundaries:**
   - React 19 + TypeScript + Vite + Tailwind CSS v4 preserved; **zero** new dependencies installed (`package.json` / `package-lock.json` unchanged).
   - **Zero** backend files, datasets, archives, or non-Phase-5 docs modified.
   - **Zero** deferred endpoints or job-polling hooks called or implemented (`API-07`–`API-20`, job routes, draft v1.4-only routes).
2. **Core Workspace & Upload Flows (`F01` [`PARTIAL`], `F03`, `F05`, `F06`, `F08`, `F09`, `F82`, `F88`):**
   - File picker and drag-and-drop upload valid `JPEG`/`PNG`/`WEBP` (`<= 25 MB`) images cleanly via `POST /api/v1/sessions/{sid}/images` using lazy **single-flight** ephemeral session creation (`POST /api/v1/sessions` — concurrent `ensureSession()` calls share one in-flight promise, cleared in `finally` on both success and failure).
   - Invalid files (unsupported extension/MIME including BMP/TIFF per backend contract, empty, `> 25 MB`, non-file drops) are rejected with clear inline errors without altering the active workspace. **Full SRS v1.3 `F01` completion is not claimed in Phase 5** while BMP/TIFF remain unavailable/unresolved (`R-01`).
   - Uploaded preview displays upright image + `width`, `height`, `format`, and client `size_bytes`; object URLs are revoked on replace/remove/unmount.
   - Replacing an image cancels pending requests (`AbortController`), uploads the replacement first, **preserves the previous image** if upload fails, swaps atomically on success, and performs best-effort cleanup deletion of the superseded image (without invalidating `newImage` if cleanup fails). Client abort/timeout does not roll back server-committed uploads; orphaned session images are mitigated by session TTL cleanup (`R-15`).
   - Removing an image calls `DELETE /api/v1/sessions/{sid}/images/{iid}`, clears client state, and returns cleanly to the empty upload state.
   - **Mandatory live multi-image smoke test (`C-01`, `R-13`):** Section 7.2's 8-step live smoke test against Phase 4 Uvicorn passes (upload image 1, upload image 2 in same session with both readable, failed replacement keeps image 2 intact, selective delete of image 1 keeps image 2 readable, final cleanup succeeds).
   - Privacy notice states verbatim (or equivalently): *"Images are sent to the configured Document Scanner backend for processing. The Phase 5 frontend does not directly call external AI or third-party services. Any downstream processing depends on the backend deployment and configuration."*
3. **API Client, Notifications & Errors (`F90`, `F91`):**
   - Zero-argument `getHealth()` remains compatible alongside optional `getHealth(signal)`.
   - `getReadiness(signal?)` implements the single canonical `ReadinessCheckResult` contract (`{ httpStatus: 200 | 503, data }`), keeping backend liveness distinct from `not_ready` and throwing `ApiClientError` on non-readiness errors / malformed responses / network failures. **Handling HTTP `503` cleanly does not certify actual backend operational readiness (`P-03`).**
   - Typed `fetch` client handles `encodeURIComponent()` on `sessionId`/`imageId` path params, `crypto.randomUUID()` with `crypto.getRandomValues` RFC 4122 UUIDv4 fallback (never `Math.random()`) for `X-Request-ID`, conditional JS-readable `scanner_csrf` → `X-CSRF-Token` forwarding, and `error.correlation_id` (fallback `request_id`).
   - Timeout and cancellation (`C-05`): pre-aborted external signal short-circuits as `isAborted: true`; caller cancellation (`isAborted: true`) is distinguished from timeout (`isTimeout: true`) and never reported as an ordinary API failure; `clearTimeout` and `removeEventListener('abort', ...)` execute in `finally`.
   - Loading feedback appears immediately on async actions; success toasts auto-dismiss; warning/error alerts stay visible until dismissed; raw tracebacks / `[object Object]` never render.
4. **Responsive, Routing, CSP & Accessibility (`F83`, `F84`, `F85`, SRS v1.3 Section 22):**
   - `AppShell` renders React Router `<Outlet />` inside `<Route element={<AppShell />}>` for `/` and `*`.
   - Clean layout with zero horizontal overflow at `375px`, `768px`, `1024px`, and `1440px`.
   - Light Mode default and Dark Mode toggle initialized via the finalized inline pre-paint script in `index.html`, persisted in `localStorage`, and kept synchronized with React state, both meeting WCAG 2.1 AA contrast (`>= 4.5:1` normal text, `>= 3:1` large text/UI components) including distinct edge framing around white documents.
   - Actual deployment / reverse-proxy CSP headers are verified before release (`C-07`), with SHA-256 hash or nonce authorization if CSP restricts inline scripts (**never** `'unsafe-inline'`).
   - Skip link, semantic landmarks, `>= 44×44px` interactive targets, visible `focus-visible` indicators, keyboard-operable drop zone, **non-nested sibling live regions** (no `role="alert"` inside `aria-live="polite"` / `role="status"` and no conflicting/redundant `aria-live` overrides), and `prefers-reduced-motion` support verified.
5. **Automated Checks (`F106`):**
   - `npm run build` passes with 0 errors.
   - `npm run lint` passes with 0 errors and 0 warnings.
   - `npm test` passes 100% of unit, hook, component, and integration tests using mocked API responses (including `SessionContext` single-flight concurrency, `api.ts` timeout/cancel/cleanup/encoding/`getRandomValues` fallback, `<Outlet />` routing, and non-nested live regions).

---

## 11. Implementation Sequence (4 Logical Stages)

Retains the four substantial implementation stages:

| Stage | Scope | File Count | Gate / Check |
|---|---|---|---|
| **Stage 1 — Core Types, Configuration, API Client & Contexts** | `index.html` (title + inline pre-paint theme script), `index.css` (`@custom-variant dark`, focus/motion), optional `"strict": true` in `tsconfig.app.json`, `types/api.ts`, `utils/{cn,validation,errorMessages}.ts`, expanded `services/api.ts` (compat `getHealth(signal?)`, canonical `getReadiness()`, sessions, images, `encodeURIComponent()` path params, `crypto.getRandomValues` UUIDv4 fallback, pre-abort/timeout/cancel distinction, `clearTimeout` + listener cleanup in `finally`; **no job polling**), `contexts/{Theme,Notification,Session}Context.tsx` (single-flight `ensureSession()`), `hooks/{useHealthStatus,useDocumentUpload}.ts`. *Test reconciliation (`P-01`/`P-02`): **9** test files exist post-Stage 1 (**8** planned new module test files created early + **1** updated existing `App.test.tsx`).* | **13 source files** (4 edits, 9 new) + **8 new Stage 1 tests created early** *(and 1 updated `App.test.tsx`)* | `npm run build` + `npm run lint` pass before UI assembly. *(Stage 1 formally `CLOSED` on 2026-12-25 with verdict `PASS WITH MINOR FINDINGS`.)* |
| **Stage 2 — Application Shell, Theme & Reusable UI Primitives** | `components/ui/{Button,Card,StatusBadge,Alert,Spinner,ToastContainer,ThemeToggle}.tsx` (non-nested sibling live regions), `components/layout/{AppShell,Header,SystemStatusPanel}.tsx` (`AppShell` renders `<Outlet />` + exact Section 5.5 privacy footer), update `App.tsx` (nested `<Route element={<AppShell />}>`) and `NotFoundPage.tsx`. | **12 files** (2 edits, 10 new) | Clean layout shell renders `/` and `*` via `<Outlet />` with working Light/Dark toggle, pre-paint sync, skip link, non-nested toasts, accurate privacy footer, and `200`/`503` system status diagnostics. |
| **Stage 3 — Upload, Drag-and-Drop, Preview & Workspace** | `components/upload/DropZone.tsx` (`JPEG`/`PNG`/`WEBP` only; `F01` `PARTIAL`), `components/workspace/{ImagePreview,ImageActionsBar,ScannerWorkspace}.tsx`, update `HomePage.tsx`. Documents abort/timeout orphan residual risk (`C-03`, `R-15`). | **5 files** (1 edit, 4 new) | Full single-image upload → preview → upload-first atomic replace (abort-safe) → remove flow wired to Phase 4 backend with zero deferred endpoint calls. |
| **Stage 4 — Vitest Suite, Accessibility & Final Verification** | **4 remaining new** colocated component/shell test files (`DropZone`, `ImagePreview`, `ScannerWorkspace`, `AppShell`) + re-running the **9 already-present Stage 1 test files** (`8` created early + updated `App.test.tsx`) = **13 total test files without double-counting (`P-01`/`P-02`)**; full `npm run build`, `npm run lint`, `npm test`, manual responsive (`375px`–`1440px`) + WCAG AA contrast/keyboard/reload-flash checklist, deployment/reverse-proxy CSP header verification (`C-07`), **mandatory** 8-step two-image single-session live smoke test (`C-01`, `R-13`), and Phase 5 completion report. | **4 remaining new test files** *(9 already present post-Stage 1; **13 total Phase 5 test files**)* + completion report | All acceptance criteria (Section 10) verified; zero backend/dependency changes confirmed. |

---

## 12. Explicit Approval Checklist

Please review and confirm the following items before any frontend file is modified:

- [ ] **Governing Baseline Confirmation (`R-14`):** Confirm proceeding under **SRS v1.3** as the governing baseline (with draft v1.4 treated strictly as unapproved reference).
- [ ] **Plan Approval:** Approve the 4-stage Phase 5 implementation sequence and file-level scope in Section 4 & Section 11 (including deferral of `useJobPolling` / job endpoints per Section 5.1).
- [ ] **Zero New Dependencies:** Confirm keeping current `package.json` / `package-lock.json` unchanged (native `fetch`, inline SVGs, React Context, Tailwind v4 utilities).
- [ ] **Format Alignment & `F01` `PARTIAL` Status (`R-01`, `C-06`):** Confirm aligning Phase 5 client upload validation strictly to the live Phase 4 backend (`JPEG`, `PNG`, `WEBP`, `<= 25 MB`), acknowledging BMP/TIFF are unavailable/unresolved and full SRS v1.3 `F01` completion is **not** claimed in Phase 5.
- [ ] **TypeScript Strictness (`R-07`):** Confirm adding explicit `"strict": true` to `frontend/tsconfig.app.json`.
- [ ] **Test Colocation (`R-06`):** Confirm keeping Vitest tests colocated under `frontend/src/` (matching Phase 2 and `vite.config.ts`) rather than moving them into root `tests/frontend/`.
- [ ] **Dark Mode Pre-Paint Script & CSP Verification (`R-05`, `C-07`):** Confirm the finalized minimal inline `<script>` in `frontend/index.html` (Section 6.3), verifying actual deployment/reverse-proxy CSP headers before release and using SHA-256 hash or nonce if CSP restricts inline scripts (**never** `'unsafe-inline'`).
- [ ] **Phase 4 Boundary Preservation, Mandatory Live Smoke Test & Residual Risks (`R-12`, `R-13`, `R-15`):** Confirm Phase 4 remains `PARTIAL` and untouched, `503 /ready` displays honestly via canonical `ReadinessCheckResult`, the **mandatory** Stage 4 two-image single-session live smoke test (`C-01`) passes, session TTL cleanup is accepted as residual-risk mitigation for orphaned images on upload abort/timeout (`C-03`), and remote `cookie` auth issuance remains deferred to a separate authorized backend decision.
- [ ] **No Deferred Feature Implementation:** Confirm no scanning/detection/enhancement/OCR/batch/job-polling/Model Lab endpoints or UI controls are implemented in Phase 5.

---

## 13. Planning Review Verdict

**READY FOR INDEPENDENT RE-VERIFICATION**
