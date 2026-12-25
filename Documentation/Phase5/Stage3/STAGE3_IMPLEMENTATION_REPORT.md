# Phase 5 — Stage 3 Implementation Report
## Upload, Drag-and-Drop, Preview & Workspace

- **Status:** **`CLOSED`** *(formally approved and closed on 2026-12-25; Stage 4 not started)*
- **Independent Review Verdict:** **`PASS WITH MINOR FINDINGS`**
- **Governing SRS Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` (SRS v1.3; SRS v1.4 remains an unapproved pending draft)
- **Approved Plan:** `Documentation/Phase5/PHASE5_IMPLEMENTATION_PLAN.md` (§3.2, §4, §5.3, §5.5, §6.1, §6.2, §10, §11 Stage 3)
- **Stage 1 Status:** Formally `CLOSED` (`PASS WITH MINOR FINDINGS`)
- **Stage 2 Status:** Formally `CLOSED` (`PASS WITH MINOR FINDINGS`)
- **Phase 4 Status:** `PARTIAL` (Stage 5 formally closed; unchanged by this stage)
- **Date:** 2026-12-25 (Stage 3 formally closed after independent re-review)

---

## 1. Implementation Summary

Phase 5 Stage 3 implemented the single-image upload, drag-and-drop, preview, actions bar, and document workspace strictly per the approved Stage 3 inventory, reusing the closed Stage 1 hooks/contexts/utilities and Stage 2 UI primitives/shell.

*(Path note: The task prompt referenced `frontend/src/components/HomePage.tsx`; the actual existing route component per `PHASE5_IMPLEMENTATION_PLAN.md` §4.1 #6 is `frontend/src/pages/HomePage.tsx`, which was updated in place. No file was created under `components/HomePage.tsx`.)*

---

## 2. Files Created and Modified

### Created Source Files (4)

| File | Purpose |
| :--- | :--- |
| `frontend/src/components/upload/DropZone.tsx` | Keyboard-operable file picker (`Select image` button + hidden `<input type="file">`) with drag-enter/leave depth counter, non-file drag ignore, `IMAGE_ACCEPT_ATTRIBUTE` (`JPEG`, `PNG`, `WEBP` only), `25 MB` max-size guidance, explicit **SRS v1.3 `F01`: `PARTIAL`** note (BMP/TIFF unsupported on backend), non-color-only active drag highlight, and inline warning/error `Alert` display. |
| `frontend/src/components/workspace/ImagePreview.tsx` | Displays the uploaded document inside a Light/Dark matte surround (`bg-slate-100 border-slate-300 dark:bg-slate-800 dark:border-slate-700`), dynamic accessible `alt` text, centered loading spinner, non-alert broken-image placeholder (keyed by `image.imageId`; `role="alert"` owned solely by `ScannerWorkspace`), replacing overlay while preserving the current image, `overlaySlot?: ReactNode` for future phases, and metadata `<dl>` (`File name`, `Dimensions`, `Format`, `File size (client)`). |
| `frontend/src/components/workspace/ImageActionsBar.tsx` | `Replace image` (hidden file input + button), conditional `Cancel` button while replacing, `Remove image` (`danger` button), and clear non-interactive notice that scanning, corner detection, and processing controls belong to Phase 6+ (zero fake scan buttons). |
| `frontend/src/components/workspace/ScannerWorkspace.tsx` | Integrates `useDocumentUpload()`, `useSession()`, and `NotificationContext` (via `useDocumentUpload`). Covers `empty`, `uploading` (with Cancel + `Plan R-15` abort/timeout orphan note), `loaded`, `replacing` (upload-first atomic swap keeping previous image active), `removing`, session expiry / HTTP `404` recovery (`Start new session`), sidebar session metadata, upload notes (`F01` `PARTIAL` + `Plan R-15`), and exact §5.5 privacy wording. |

### Modified Source Files (1)

| File | Change Summary |
| :--- | :--- |
| `frontend/src/pages/HomePage.tsx` | Replaced standalone baseline health card with `<ScannerWorkspace />`. Removed nested `<main>`, inner `<header>`, duplicate `getHealth()` request, light-only colors, and redundant `aria-live="polite"`. Relies on closed Stage 2 `AppShell` and its single `useHealthStatus()` probe / `SystemStatusPanel`. |

### Minimal Test Compatibility Update (1)

| File | Change Summary |
| :--- | :--- |
| `frontend/src/App.test.tsx` | Updated route `/` assertions from baseline `Document Scanner App` heading to `Document Workspace`, and **tightened** landmark/probe assertions to verify single `banner`, single `main`, and `expect(getHealthMock).toHaveBeenCalledTimes(1)` (with abort-on-unmount check preserved). Zero existing tests weakened. |

### Report Created (1)

- `Documentation/Phase5/Stage3/STAGE3_IMPLEMENTATION_REPORT.md`

---

## 2A. Focused Independent Review Corrections Applied (3/3)

| # | Severity | Issue | File(s) Modified | Change Applied |
| :--- | :--- | :--- | :--- | :--- |
| **1** | **Medium** | `Start new session` deleted the backend session while leaving stale `activeImage` / `localPreviewUrl` visible | `frontend/src/components/workspace/ScannerWorkspace.tsx` | Wrapped inner content in `ScannerWorkspaceContent` keyed by `workspaceGeneration`. Calling `Start new session` invokes `void session.resetSession()` (invalidating the epoch and issuing best-effort `DELETE`) and increments `workspaceGeneration`, remounting `useDocumentUpload` so its unmount cleanup aborts pending work, revokes any local blob URL, clears `activeImage`, and returns immediately to `DropZone` — with zero changes to closed Stage 1 files. |
| **2** | **Medium** | Duplicate `Preview unavailable` `role="alert"` banners on image load failure | `ImagePreview.tsx`, `ScannerWorkspace.tsx` | Established `ScannerWorkspace` as the **sole** `role="alert"` owner for preview-load failures (via `handlePreviewLoadError()`). Replaced the duplicate `<Alert>` inside `ImagePreview` with a non-alert visual placeholder (`role="alert"` absent); dismissing the workspace alert leaves zero duplicate alerts visible. |
| **3** | **Low** | Loading spinner sat beside `opacity-0` `<img>` instead of centered | `frontend/src/components/workspace/ImagePreview.tsx` | Positioned the loading spinner overlay with `absolute inset-0 flex flex-col items-center justify-center` inside the `relative` Light/Dark matte container while keeping `<img>` hidden (`opacity-0`) until `onLoad`. |

---

## 3. Verification Results

All checks were executed inside `frontend/` after the final Stage 3 correction edits:

| Command | Exit Code | Result Summary |
| :--- | :---: | :--- |
| `npx tsc -p tsconfig.app.json --noEmit` | `0` | Passed (`"strict": true`, zero errors). |
| `npm run lint` | `0` | `eslint .` passed (zero errors, zero warnings). |
| `npm test` | `0` | `vitest run` — **9/9 test files passed, 53/53 tests passed** (`Duration: 1.74s`). |
| `npm run build` | `0` | `tsc -b && vite build` — `47 modules transformed`; `dist/index.html` `0.78 kB`, `dist/assets/index-D615f0Ht.css` `36.12 kB`, `dist/assets/index-gXyC7JWz.js` `327.22 kB` (`built in 168ms`). |

**Test suite breakdown (53 passed):**
- `src/services/api.test.ts` (12)
- `src/utils/validation.test.ts` (7)
- `src/contexts/SessionContext.test.tsx` (7)
- `src/utils/errorMessages.test.ts` (5)
- `src/contexts/NotificationContext.test.tsx` (5)
- `src/hooks/useDocumentUpload.test.tsx` (5)
- `src/hooks/useHealthStatus.test.tsx` (5)
- `src/contexts/ThemeContext.test.tsx` (4)
- `src/App.test.tsx` (3)

---

## 4. Known Limitations & Remaining Stage 4 Responsibilities

1. **Stage 4 test files not yet created (`Plan P-01`/`P-02`):** The **4 remaining new** colocated test files (`DropZone.test.tsx`, `ImagePreview.test.tsx`, `ScannerWorkspace.test.tsx`, `AppShell.test.tsx`) are intentionally deferred to Stage 4.
2. **Backend `preview_url` verification (retained Stage 4 item):** `ImagePreview` renders `localPreviewUrl ?? image.previewUrl`, so when a local `blob:` URL exists the browser skips fetching backend `preview_url`. Stage 4 live verification should explicitly exercise direct backend `<img src={preview_url}>` retrieval.
3. **Live browser QA & mandatory smoke test pending Stage 4:** Responsive inspection (`375px`–`1440px`), Light/Dark reload-flash and WCAG AA contrast checks, deployment/reverse-proxy CSP verification (`Stage 1 Review R-03`), and the mandatory 8-step two-image single-session live smoke test (`Plan R-13`) remain scheduled for Stage 4.
4. **Carried-forward residuals preserved unchanged:**
   - **F01 remains `PARTIAL`:** Live backend accepts `JPEG`/`PNG`/`WEBP` (`<= 25 MiB`); BMP/TIFF remain rejected (`415`).
   - **Actual backend readiness:** Remains `not_ready` (`cv2`/`numpy` absent in `backend\.venv`).
   - **Upload abort/timeout orphan risk (`Plan R-15`):** Browser cancellation/timeout does not roll back server-committed uploads; session TTL cleanup mitigates orphans.
   - **Stage 1 review residuals:** `Stage 1 Review R-01`–`R-03`.
   - **Stage 2 retained Low observations:** Hardcoded HTTP `503` badge label in `SystemStatusPanel.tsx:34-35`, persistent `ToastContainer` alert-region announcement behavior, `Button` `md`/`lg` `min-w-11` for icon-only callers, and `R-02` namespace qualification.
5. **Stage 3 note:** `HomePage.tsx` now delegates diagnostics strictly to `AppShell`'s `SystemStatusPanel` (single probe on `/`), avoiding duplicate `/api/v1/health` and `/api/v1/ready` calls.

---

## 5. Scope-Boundary Confirmation

- **SRS v1.3 governing baseline:** Preserved.
- **Dependencies:** Zero changes to `frontend/package.json` or `frontend/package-lock.json`.
- **Backend & Phase 4:** Untouched.
- **Closed Stage 1 & Stage 2 implementation/evidence:** Untouched.
- **Stage 4 test files & Phase 6+ features:** Not started (zero scanning, detection, warp, enhancement, OCR, export, or manual editing implemented).
- **Git/GitHub operations:** None performed.

---

## 6. Formal Closure Status

### **`CLOSED` — Independent Review Verdict: `PASS WITH MINOR FINDINGS`**

Formally approved and closed by the user on `2026-12-25`:

- **Resolved review findings (§2A):** Both previous **Medium** findings (`Start new session` stale image after session reset; duplicate `Preview unavailable` `role="alert"` banners) and the **Low** spinner-alignment finding are **resolved and independently verified**. The outdated §2 wording for `ImagePreview.tsx` has also been corrected.
- **Retained limitations & residuals (§4):** Backend `preview_url` direct `<img src={preview_url}>` retrieval verification (deferred to Stage 4), `F01` `PARTIAL` (BMP/TIFF rejected `415`), actual backend readiness `not_ready` (`cv2`/`numpy` absent), `Plan R-15` upload abort/timeout orphan risk, Stage 1 independent review residuals (`Stage 1 Review R-01`–`R-03`), Stage 2 retained Low observations, and Stage 4 responsibilities (4 remaining new test files, responsive `375px`–`1440px` & Light/Dark WCAG AA contrast QA, deployment CSP verification, and mandatory 8-step two-image single-session live smoke test `Plan R-13`).
- **Verification evidence (§3):** Unchanged from the passing runs prior to independent re-review (`npx tsc -p tsconfig.app.json --noEmit` exit `0`, `npm run lint` exit `0`, `npm test` `9/9` files / `53/53` tests exit `0`, `npm run build` exit `0`). No source edits or additional tests were performed during closure.

**Stopped after formal Stage 3 closure.** Do **not** begin Stage 4 without explicit user authorization.
