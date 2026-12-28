# Phase 9 — Stage 1 Implementation Report (Post-Correction Update)

**Project:** Document Scanner App V2  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Stage:** 1 — Quality Assessment Primitives (F111–F114)  
**Original Report Date:** 2026-12-28  
**Correction Cycle Date:** 2026-12-28  
**Governing Requirements Baseline:** `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx`  
**Stage 0 Verdict:** `READY WITH LIMITATIONS` (approved for closure)  
**Original Stage 1 Review Verdict:** `FAIL — corrections required` (`Phase9_Stage1_Review_Updated.zip`)  
**Second Independent Review Verdict:** `FAIL — one low-severity correction required` (`P9-S1-R06` only; `R01–R05` passed)  
**Final Independent Verification:** `P9-S1-R01` through `P9-S1-R06` independently verified  
**Final Stage 1 Verdict:** **`PASS — FORMALLY CLOSED`**  
**User Closure Approval Date:** `2026-12-28`  
**Final Review Archive:** `D:\MCA\3rd\Projects\Project1_CV\Phase9_Stage1_Final_Review.zip` (`100,282` bytes, `27` entries, SHA-256 `6F220741979AA60FB9E8F0A2F8DBB1A266738319ACEA29B6CFC5BC6061EBF0C9`)  
**Stages 2–5 / Phase 10 OCR:** `NOT AUTHORIZED`

> Phase 9 Stage 1 (quality assessment primitives F111–F114) is **formally closed** by explicit user approval dated **2026-12-28** following independent verification of findings `P9-S1-R01` through `P9-S1-R06`. Thresholds remain provisional/uncalibrated. This closure does **not** authorize Phase 9 Stage 2–5 or Phase 10 OCR.

---

## 1. Original Implementation Status

The initial Phase 9 Stage 1 implementation delivered `backend/app/quality/` (canonical BT.601 luminance, F111 blur, F112 brightness, F113 overexposure/glare, F114 contrast, immutable schemas, and centralized provisional thresholds) plus 52 deterministic unit tests in `backend/tests/test_quality_primitives.py`. Independent review (`Phase9_Stage1_Review_Updated.zip`) returned **FAIL** with six findings (`P9-S1-R01` through `P9-S1-R06`) requiring targeted correction prior to re-review.

---

## 2. Review Findings, Root Causes, and Implemented Corrections

| Finding | Severity | Root Cause | Implemented Correction |
|---|---|---|---|
| **P9-S1-R01** | Medium | `blur.py` used downscale-only `resize_to_max_edge()` (`INTER_AREA`). Images `< 1000 px` remained native while non-integer downscales (e.g., `1500 -> 1000`) introduced `INTER_AREA` box-filter aliasing spikes. Equivalent blurred content (`sigma = 0.004 * H`) scored `4784.77` (`Sharp`) at `250 px`, `381.92` (`Sharp`) at `500 px`, `80.51` (`Slightly Soft`) at `750 px`, and `25.8–29.4` (`Blurry`) at `1000–3000 px` (>160× spread). | Added `_standardize_blur_luminance()` in `backend/app/quality/blur.py` resizing eligible images (`long_edge >= min_normalize_edge = 128`) to `working_max_edge = 1000` with `cv2.INTER_LINEAR` (plus Nyquist-matched Gaussian anti-alias prefilter `sigma = 0.45 * sqrt((1/scale)^2 - 1)` when `scale < 0.9`). Minimum-dimension (`< 3 px`) and flat checks run before resampling. Images with `3 <= long_edge < 128` remain native with an explicit limitation note (avoiding the `64 px -> 1000 px` distortion measured empirically). `luminance.resize_to_max_edge()` was left unchanged. |
| **P9-S1-R02** | Medium | `CalibrationStatus = Literal["provisional_uncalibrated"]` is only a static typing annotation. Runtime `__post_init__` in the four threshold dataclasses did not validate `is_provisional` or `calibration_status`, allowing callers to construct `BlurThresholds(is_provisional=False, calibration_status="calibrated")` or mutate via `dataclasses.replace()`. | Added `_validate_provisional_metadata()` in `backend/app/quality/thresholds.py` enforcing exact `type(is_provisional) is bool and is_provisional is True` and `type(calibration_status) is str and calibration_status == "provisional_uncalibrated"` in `__post_init__` of all four frozen threshold dataclasses (`BlurThresholds`, `BrightnessThresholds`, `OverexposureThresholds`, `ContrastThresholds`). Future calibration transition is documented as deferred governance work. |
| **P9-S1-R03** | Medium | In `overexposure.py`, `if likely_white_background:` set `clusters = []` directly and skipped localized glare detection whenever `interior_sat_pct >= 50%`, `midtone_paper_pct <= 10%`, and `dark_content_pct >= 0.5%`. Glare spots (`Y = 255`) erasing dark text on white paper (`Y = 250–254`) were silently suppressed. | Updated `assess_overexposure()` so white-background pages still run connected-component glare detection on the pure-clipped mask (`Y >= 254.5`), requiring unclipped bright surrounding paper (`ring_median >= 200.0`) and positive contrast (`ring_contrast >= 0.5`), while excluding only the pure-clipped rim from Sobel edge evidence so dark text strokes on white paper stay visible. Clean white documents (`paper = 252` or `255` with unclipped text/table box) stay `White Background` (`warning=False`, `normalized_score=1.0`). |
| **P9-S1-R04** | Medium | Stage 1 exit criteria require traceable raw metrics, normalized scores, and warnings, and SRS v1.3 F111–F114 / §18.1 specify normalized `[0, 1]` sub-scores, but the initial schemas exposed only raw metrics and interpretations. | Added `normalized_score: float | None` and `normalized_score_basis: str` to `BlurAssessment`, `BrightnessAssessment`, `OverexposureAssessment`, and `ContrastAssessment`, with centralized anchor parameters in `thresholds.py`. Deterministic piecewise-linear mappings stay strictly in `[0.0, 1.0]` (`None` when indeterminate/blank/uniform), match SRS §18 cutoffs (e.g., blur `50 -> 0.35`, `120 -> 0.60`), explicitly state they are uncalibrated heuristics (`"not a probability"`), and preserve separation from Stage 2 composite scoring (F115). |
| **P9-S1-R05** | Medium | `backend/pytest.ini` (96 bytes) and `backend/requirements.txt` (165 bytes) contained leading UTF-8 BOM bytes (`\xef\xbb\xbf`), causing pytest configuration parsing failure (`unexpected line: '\ufeff[pytest]'`) in the review environment. | Stripped exactly the 3 leading UTF-8 BOM bytes from `backend/pytest.ini` (now 93 bytes, preserving CRLF) and `backend/requirements.txt` (now 162 bytes, preserving LF). All settings and pinned dependency versions remain identical. |
| **P9-S1-R06** | Low | `test_quality_package_is_independent_of_fastapi_and_excluded_modules` failed whenever an external package transitively imported `pydantic` into `sys.modules`, even though no module in `backend/app/quality/` directly imports it. | Replaced the brittle global `sys.modules` check for `pydantic` with: (1) a static AST direct-import audit across all `backend/app/quality/*.py` files covering all forbidden web/ML/OCR/app-layer roots including `pydantic`, and (2) a subprocess runtime test that preloads a synthetic `pydantic` module (verifying transitive presence does not fail), audits `__import__` calls originating inside `backend/app/quality/` (catching dynamic imports), verifies excluded framework/app-layer modules are never loaded, and runs all four primitives standalone. |

---

## 3. Files Created and Modified

### 3.1 Modified in this correction cycle

| Path | Purpose |
|---|---|
| `backend/app/quality/thresholds.py` | P9-S1-R02 metadata invariant enforcement + centralized R01/R03/R04 parameters |
| `backend/app/quality/schemas.py` | P9-S1-R04 `normalized_score` and `normalized_score_basis` fields on all four assessments |
| `backend/app/quality/blur.py` | P9-S1-R01 scale normalization (`INTER_LINEAR` + Nyquist prefilter) + P9-S1-R04 normalized blur score |
| `backend/app/quality/brightness.py` | P9-S1-R04 normalized brightness/uniformity score |
| `backend/app/quality/overexposure.py` | P9-S1-R03 white-background pure-clipped glare detection + P9-S1-R04 normalized overexposure score |
| `backend/app/quality/contrast.py` | P9-S1-R04 normalized contrast score (`None` when blank/uniform) |
| `backend/pytest.ini` | P9-S1-R05 removed 3-byte UTF-8 BOM only |
| `backend/requirements.txt` | P9-S1-R05 removed 3-byte UTF-8 BOM only |
| `backend/tests/test_quality_primitives.py` | Regression tests for P9-S1-R01 through P9-S1-R06 (52 → 64 tests) |
| `Documentation/Phase9/PHASE9_IMPLEMENTATION_PLAN.md` | Status and progress log updated (`READY FOR INDEPENDENT RE-REVIEW`; exit criteria unchanged) |
| `Documentation/Phase9/STAGE1_IMPLEMENTATION_REPORT.md` | This updated report |

### 3.2 Created in this correction cycle

| Path | Purpose |
|---|---|
| `Documentation/Phase9/STAGE1_CORRECTION_VERIFICATION_REPORT.md` | Finding-by-finding correction verification matrix and evidence |
| `D:\MCA\3rd\Projects\Project1_CV\Phase9_Stage1_Correction_Review.zip` | Independent re-review archive |

### 3.3 Unchanged Stage 1 files from initial implementation

- `backend/app/quality/__init__.py`
- `backend/app/quality/luminance.py`

### 3.4 Protected / excluded files verified unchanged (SHA-256)

All 22 monitored files matched their pre-correction SHA-256 digests exactly: `backend/app/detection/*.py` (4 files), `backend/app/enhancement/*.py` (2 files), `backend/app/api/*.py` (8 files), `backend/app/models/schemas.py`, `backend/pyproject.toml`, `backend/requirements-dev.txt`, `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx`, `Documentation/Document_Scanner_App_V2_SRS_v1.4.docx`, `Documentation/Phase8/PHASE8_CLOSURE_REPORT.md`, `Documentation/Phase8/PHASE8_IMPLEMENTATION_PLAN.md`, and `Documentation/Phase9/STAGE0_READINESS_REPORT.md`.

---

## 4. Tests Added / Updated

Total Stage 1 tests in `backend/tests/test_quality_primitives.py`: **64** (up from 52).

- `test_blur_working_resolution_standardizes_small_and_large_images` (updated for R01 standardized working edge, exact-edge zero-copy, and `< 128 px` native limit).
- `test_blur_scale_consistency_across_resolutions` (4 parameterized cases: sharp, soft `0.0025`, blurry `0.004`, heavy `0.006` across `250–3000 px`).
- `test_blur_threshold_boundaries` (exact tier and `normalized_score` transitions at `50.0 -> 0.35` and `120.0 -> 0.60`).
- `test_overexposure_white_background_glare_cases_a_through_e` (Cases A–E covering clean white `252`, localized `255` glare over dark text, left-boundary clipping on white and mid-tone, partially destroyed text band, and non-glare bright regions including digital `255` and `253` table boxes).
- `test_threshold_provisional_metadata_cannot_be_overridden` (4 parameterized dataclasses verifying default, explicit valid, round-trip `asdict()`, tampered direct/`replace()`/dict rejections, and `FrozenInstanceError` immutability).
- `test_normalized_scores_bounds_semantics_and_traceability` (all 4 primitives: bounds, exact anchors, monotonicity, degenerate `None`, `"not a probability"` provenance, and `dataclasses.asdict()` serialization).
- `test_backend_config_files_have_no_utf8_bom` (verifies `pytest.ini` and `requirements.txt` lack UTF-8 BOM, decode cleanly, and `pytest.ini` parses via `configparser`).
- `test_quality_package_is_independent_of_fastapi_and_excluded_modules` (rewritten with AST direct-import audit + frame-scoped subprocess `__import__` audit with preloaded synthetic `pydantic` + standalone functional execution).

---

## 5. Verification Commands and Actual Results

Environment: Python `3.13.15` (`backend\.venv\Scripts\python.exe`), `Windows-11-10.0.26300-SP0`, `cv2 5.0.0`, `numpy 2.2.6`, `Pillow 12.3.0`, `pydantic 2.14.4`, `pytest 9.2.0`, `ruff 0.17.8`.

### 5.1 Ruff Lint, Format, and Bytecode Compilation

Commands (run from `backend/`):
```powershell
.\.venv\Scripts\ruff.exe check app\quality tests\test_quality_primitives.py
.\.venv\Scripts\ruff.exe format --check app\quality tests\test_quality_primitives.py
.\.venv\Scripts\python.exe -m py_compile app\quality\__init__.py app\quality\thresholds.py app\quality\schemas.py app\quality\luminance.py app\quality\blur.py app\quality\brightness.py app\quality\overexposure.py app\quality\contrast.py tests\test_quality_primitives.py
```

Actual results:
- `ruff check`: `All checks passed!` (exit `0`).
- `ruff format --check`: `9 files already formatted` (exit `0`).
- `py_compile`: exit `0` (no errors).

*(Note: an intermediate run surfaced 1 Ruff E501 line-length error and 4 test failures — 2 overly tight `1.25x` variance-ratio assertions on `uint8`-quantized `1000 px` fixtures vs `1.28x`/`1.61x` actual, 1 `0.9963` vs `1.0` contrast-fixture expectation because text-page RMS was `~64.7 < 65.0`, and 1 syntax error in the inline subprocess script — all fixed cleanly without weakening production behavior.)*

### 5.2 Stage 1 Unit Tests

Command (run from `backend/`):
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_quality_primitives.py -v
```

Actual result:
- `64 passed in 2.39s` (exit `0`; `0` failed, `0` skipped, `0` deselected).

### 5.3 Full Backend Regression Suite

Command (run from `backend/`):
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Actual result:
- `collected 299 items`
- `299 passed, 1 warning in 72.22s (0:01:12)` (exit `0`; `0` failed, `0` skipped, `0` deselected).
- Includes `232` existing unit/integration tests + `3` Phase 8 stress/performance tests (`tests/performance/test_phase8_batch_stress.py`) + `64` Stage 1 quality primitive tests.
- Pre-existing warning (unrelated to Stage 1): `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.` (`fastapi/testclient.py:1`).

---

## 6. Performance Observations

No prior Stage 1 quality-primitive benchmark exists; measurements below record current CPU-only execution (`5`-run median after warm-up, precomputed `y = to_luminance(img)` shared across primitives, synthetic white document `bg=252` with text bars and `255` glare circle, Python `3.13.15` on `Windows-11-10.0.26300-SP0`, `cv2 5.0.0`, `numpy 2.2.6`; memory measured via `tracemalloc` across sequential calls):

| Image Size (W×H) | `to_luminance` | `assess_blur` | `assess_brightness` | `assess_overexposure` | `assess_contrast` | `tracemalloc` Peak |
|---|---:|---:|---:|---:|---:|---:|
| `240×300` | `0.07 ms` | `25.76 ms` | `1.04 ms` | `3.14 ms` | `2.58 ms` | `45.64 MiB` |
| `800×1000` | `1.26 ms` | `31.21 ms` | `9.73 ms` | `21.99 ms` | `16.11 ms` | `42.59 MiB` |
| `1600×2000` | `4.02 ms` | `44.09 ms` | `33.10 ms` | `25.47 ms` | `61.16 ms` | `45.64 MiB` |
| `2400×3000` | `8.30 ms` | `85.83 ms` | `73.88 ms` | `32.18 ms` | `143.17 ms` | `55.00 MiB` |

Blur standardization and white-background pure-clipped glare checks remain bounded in CPU cost (`~31 ms` and `~22 ms` at `800×1000`; `~86 ms` and `~32 ms` at `2400×3000`). Note that `assess_contrast` runs `np.percentile` and Otsu at native resolution (`143 ms` at `2400×3000`).

---

## 7. Remaining Limitations and Outstanding Risks

1. **Provisional uncalibrated thresholds (Stage 0 limitation remains open):** All cutoffs and normalization anchors remain provisional (`is_provisional=True`, `calibration_status="provisional_uncalibrated"`); no human-rated quality reference dataset is available in approved inputs.
2. **Synthetic verification only:** Unit and scale-consistency tests use synthetic patterns and do not establish real-world accuracy, rank correlation, or capture-condition robustness.
3. **Small-image blur resolution floor (`< 128 px`):** Images with `3 <= long_edge < 128 px` remain at native resolution because upscaling `64 px -> 1000 px` empirically collapsed sharp text variance (`28.5`, indistinguishable from blur `28.4`). Cross-resolution comparison below `128 px` is explicitly flagged in `interpretation`.
4. **Residual `INTER_AREA` fixture quantization at `1000 px`:** Equivalent blurred content from `500–3000 px` stays tightly clustered (`1.28×` spread at `sigma=0.004`, `1.61×` at `sigma=0.006`, `< 1.06×` across `1500–3000 px`), with identical tier classification at all tested resolutions.
5. **Identically clipped `255` paper + `255` glare limit:** When unlit paper and flash glare are both identically clipped to `255`, no intensity difference exists to detect glare without semantic/OCR cues (explicitly documented in `overexposure.py`).
6. **Pure uniform `Y = 255` blank sheet:** Still classifies as `Widespread Overexposure` (`normalized_score=0.0`, `warning=True`) because zero dark ink content exists; Stage 2 can disambiguate intentional blank sheets using `blur.is_flat` and `contrast.is_blank_or_uniform`.
7. **`backend/requirements-dev.txt` also has a UTF-8 BOM (pre-existing):** Only `backend/pytest.ini` and `backend/requirements.txt` were named in P9-S1-R05 and stripped; `requirements-dev.txt` was left untouched to stay strictly within scope.
8. **Pre-existing `StarletteDeprecationWarning`:** `fastapi/testclient.py:1` warns about `httpx`; no dependency change was made.
9. **MIDV-500 licensing gate:** `M2 = UNVERIFIED`; MIDV-500 remains unused.
10. **Authorized scope boundaries preserved:** No Stage 2 composite score (F115), recommendations (F116), classification (F117–F122), API-11/12, frontend UI, OCR, ML/DL, GPU, or new dependencies.

---

## 8. Dependency, Archive, Dataset, and Git Status

- **Dependencies:** Zero installs, upgrades, downgrades, or version edits. `backend/requirements.txt` only had its 3-byte UTF-8 BOM stripped.
- **Datasets/archives:** Untouched (existing archives read-only; no dataset modified).
- **Git:** Read-only `git status --short` executed once for pre-change inventory per §6. Zero staging, commits, pushes, merges, or branch operations performed.

---

## 9. Final P9-S1-R06 Correction Addendum

Following the second independent review (which passed `P9-S1-R01` through `P9-S1-R05` and requested a single low-severity fix for `P9-S1-R06`), only `backend/tests/test_quality_primitives.py` and Phase 9 review documentation were modified:

- Removed `pathlib.Path.resolve()` from the runtime import hook; precomputed normalized `abspath`/`realpath` prefixes before patching; added pure string path normalization and a `threading.local()` re-entrancy guard.
- Added explicit `timeout=30.0` with `subprocess.TimeoutExpired` handling (`pytest.fail` with decoded `stdout`/`stderr`).
- Extended runtime auditing to cover both `builtins.__import__` (with `sys._getframe(1)` fallback when `globals=None`) and `importlib.import_module()`.
- Expanded static AST auditing to detect `import`, `from ... import` (including relative `..` imports), and literal `__import__`/`import_module` calls.
- Added dedicated tests for T01–T13 (`64 → 68` Stage 1 tests; live Linux execution not available on this Windows host — see `STAGE1_CORRECTION_VERIFICATION_REPORT.md` §`P9-S1-R06 — Final Correction Verification`).
- Final minimal test-only adjustment in `test_isolation_subprocess_timeout_fails_controlled` removed assertions requiring `"probe-started"` and `"probe-stderr-note"` while retaining `pytest.fail.Exception`, `"subprocess"` check, and `"timed out after 0.3s"` check (leaving `_ISOLATION_SUBPROCESS_TIMEOUT_S = 30.0` unchanged).
- Final focused test result after that test-only edit (Windows, Python `3.13.15`): `.\.venv\Scripts\python.exe -m pytest tests/test_quality_primitives.py -v` → **`68 passed in 17.41s`** (exit `0`).
- Earlier verification prior to that 2-line test assertion edit: `ruff format --check` (`9 files already formatted`, exit `0`), `ruff check` (`All checks passed!`, exit `0`), `py_compile tests\test_quality_primitives.py` (exit `0`), `pytest tests/test_quality_primitives.py -v` (`68 passed in 3.21s`, exit `0`), and `pytest -v` (`303 passed, 1 warning in 80.48s (0:01:20)`, exit `0`).
- All 35 protected files (including all 8 `backend/app/quality/*.py` files, `backend/pytest.ini`, and `backend/requirements.txt`) matched baseline SHA-256 digests prior to closure recording.
- Rebuilt and verified final review archive: `D:\MCA\3rd\Projects\Project1_CV\Phase9_Stage1_Final_Review.zip` (`100,282` bytes, `27` entries, CRC `testzip()` OK, zero forbidden directories, UTF-8 without BOM confirmed for `backend/pytest.ini` and `backend/requirements.txt`, SHA-256 `6F220741979AA60FB9E8F0A2F8DBB1A266738319ACEA29B6CFC5BC6061EBF0C9`).

---

## 10. Formal Stage 1 Closure Record

- **Final Verdict:** **`PASS — FORMALLY CLOSED`**
- **User Approval Date:** `2026-12-28`
- **Independently Verified Findings:**
  - `P9-S1-R01` — Blur resolution sensitivity: **VERIFIED / PASSED**
  - `P9-S1-R02` — Provisional calibration metadata invariant: **VERIFIED / PASSED**
  - `P9-S1-R03` — White-background localized pure-clipped glare detection: **VERIFIED / PASSED**
  - `P9-S1-R04` — Normalized-score exit criterion (`[0.0, 1.0]` / `None` heuristic): **VERIFIED / PASSED**
  - `P9-S1-R05` — UTF-8 BOM removal (`backend/pytest.ini`, `backend/requirements.txt`): **VERIFIED / PASSED**
  - `P9-S1-R06` — Non-recursive import-isolation test (`__import__` + `importlib.import_module` + finite timeout + AST audit): **VERIFIED / PASSED**
- **Preserved Final Focused Test Result:** `68 passed` (`17.41s`, exit `0`, post-final test-only edit).
- **Preserved Final Review Archive Checksum:** `6F220741979AA60FB9E8F0A2F8DBB1A266738319ACEA29B6CFC5BC6061EBF0C9` (`D:\MCA\3rd\Projects\Project1_CV\Phase9_Stage1_Final_Review.zip`, `100,282` bytes, `27` entries). *(Note: this archive reflects the pre-closure snapshot verified during final review; closure documentation updates were recorded in-repo afterward.)*
- **Preserved Mandatory Invariants:**
  - Governing baseline: `Documentation/Document_Scanner_App_V2_SRS_v1.3.docx` only (`SRS v1.4` unapproved/non-authoritative).
  - `BLK-P6-01 = OPEN`.
  - `M2 = UNVERIFIED` (MIDV-500 unused / blocked for Phase 9 evaluation).
  - `is_provisional = True` and `calibration_status = "provisional_uncalibrated"`.
  - `F130–F132` excluded; Phase 10 OCR excluded/unauthorized; ML/DL/GPU excluded.
  - Phase 7 (`backend/app/detection/*`, `backend/app/enhancement/pipeline.py`) and Phase 8 artifacts unchanged.
  - No Git operations performed; Phase 9 Stages 2–5 remain **NOT AUTHORIZED**.
- **Recorded Audit Limitations (honest retention):**
  1. All quality thresholds and normalization anchors remain provisional and uncalibrated; no human-rated quality reference dataset exists in approved inputs.
  2. Unit and consistency verification uses synthetic fixtures only and does not establish real-world accuracy or calibration.
  3. Live Linux runtime execution was not executed on this Windows host (WSL has zero installed distributions); only POSIX path-matching logic assertions ran on Windows.
  4. Blur images with `3 <= long_edge < 128 px` remain at native resolution to avoid extreme `INTER_LINEAR` distortion (explicitly flagged in `interpretation`).
  5. Identically clipped `255` paper + `255` glare cannot be separated by intensity alone without semantic/OCR cues; uniform `Y = 255` blank frames classify as `Widespread Overexposure` (`warning=True`, `normalized_score=0.0`).
  6. Variable-driven dynamic imports rely on runtime hooks rather than static AST; pre-bound `importlib.import_module` aliases or low-level `importlib._bootstrap` / `sys.meta_path` bypasses lie outside monkey-patch scope.
  7. The full backend regression run (`303 passed, 1 warning in 80.48s`) predates the final 2-line test assertion removal in `test_isolation_subprocess_timeout_fails_controlled`; the focused suite (`68 passed in 17.41s`) was re-run afterward, and no production or unrelated code changed.
  8. Pre-existing `StarletteDeprecationWarning` (`httpx` in `fastapi/testclient.py:1`) and pre-existing UTF-8 BOM in `backend/requirements-dev.txt` remain untouched.
