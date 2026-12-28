# Phase 9 — Stage 1 Correction Verification Report

**Project:** Document Scanner App V2  
**Phase:** 9 — Document Quality Assessment & Automatic Classification  
**Stage:** 1 — Quality Assessment Primitives (F111–F114)  
**Date:** 2026-12-28  
**Prior Review Package:** `Phase9_Stage1_Review_Updated.zip` (`FAIL — corrections required`)  
**Updated Review Package:** `D:\MCA\3rd\Projects\Project1_CV\Phase9_Stage1_Final_Review.zip` (supersedes `Phase9_Stage1_Correction_Review.zip`)  
**Status:** **`READY FOR FINAL INDEPENDENT REVIEW`** (formal Stage 1 closure NOT declared)

---

## 1. Finding-by-Finding Verification Matrix

| Finding | Correction | Regression Test | Verification | Status |
|---|---|---|---|---|
| **P9-S1-R01** (Medium) Blur assessment resolution-sensitive | Standardized eligible images (`long_edge >= 128 px`) to `working_max_edge = 1000 px` via `cv2.INTER_LINEAR` with Nyquist Gaussian anti-alias prefilter (`sigma = 0.45 * sqrt((1/scale)^2 - 1)`) when downscaling `scale < 0.9` in `backend/app/quality/blur.py`. Pre-resampling guards handle `< 3 px` and flat images. Tiny `3 <= long_edge < 128 px` patches stay native with an explicit note. | `test_blur_working_resolution_standardizes_small_and_large_images`, `test_blur_scale_consistency_across_resolutions` (4 parameterized cases, `250–3000 px`), `test_blur_threshold_boundaries` | All 29 resolution × blur-level assertions match expected tier (`Sharp`/`Slightly Soft`/`Blurry`); `1500–3000 px` variance spread `< 1.15x` and `500–3000 px` spread `< 1.75x` (vs `>160x` pre-fix); `pytest` PASSED (exit `0`). | **CORRECTED — PENDING RE-REVIEW** |
| **P9-S1-R02** (Medium) Provisional calibration metadata overridable | Added `_validate_provisional_metadata()` in `backend/app/quality/thresholds.py` called by `__post_init__` of all four frozen threshold dataclasses (`BlurThresholds`, `BrightnessThresholds`, `OverexposureThresholds`, `ContrastThresholds`), requiring exact `type(is_provisional) is bool and is_provisional is True` and exact `type(calibration_status) is str and calibration_status == "provisional_uncalibrated"`. | `test_threshold_provisional_metadata_cannot_be_overridden` (parameterized over all 4 dataclasses: defaults, explicit valid, `asdict()` round-trip, tampered direct/`dataclasses.replace()`/dict reconstruction, `FrozenInstanceError`) | All 4 parameterized tests PASSED (exit `0`); no ordinary construction path can promote thresholds to calibrated status. | **CORRECTED — PENDING RE-REVIEW** |
| **P9-S1-R03** (Medium) White-background heuristic suppressed glare detection | Removed blind `clusters = []` bypass in `backend/app/quality/overexposure.py`. White-background pages now run 8-connected-component glare detection on the pure-clipped mask (`Y >= 254.5`), requiring surrounding unclipped white paper (`ring_median >= 200.0`) and `ring_contrast >= 0.5`, while masking only the pure-clipped rim from Sobel edge evidence so dark text strokes remain detectable. | `test_overexposure_white_background_glare_cases_a_through_e` (Case A clean white `252`, Case B localized `255` glare over dark text, Case C left-boundary clipping on white & mid-tone, Case D partially destroyed text band, Case E clean `255` & `253` table boxes) + existing overexposure tests | All Cases A–E and all existing overexposure tests PASSED (exit `0`): clean white pages return `White Background`, `warning=False`, `normalized_score=1.0`; destructive localized glare returns `Localized Glare`, `text_region_clipped=True`, `warning=True`, `normalized_score <= 0.45`. | **CORRECTED — PENDING RE-REVIEW** |
| **P9-S1-R04** (Medium) Normalized-score exit criterion unimplemented | Added `normalized_score: float | None` and `normalized_score_basis: str` to `BlurAssessment`, `BrightnessAssessment`, `OverexposureAssessment`, and `ContrastAssessment` in `backend/app/quality/schemas.py`, with centralized anchor parameters in `thresholds.py` and deterministic piecewise-linear `[0.0, 1.0]` normalization (`None` for flat/tiny/blank inputs) in `blur.py`, `brightness.py`, `overexposure.py`, and `contrast.py`. | `test_normalized_scores_bounds_semantics_and_traceability`, `test_blur_threshold_boundaries` | Bounds, exact cutoff anchors (`blur 50->0.35, 120->0.60`; `brightness 0->0, 85->0.5, 160->1.0, 235->0.5, 255->0`; `overexposure clean=1.0, blown=0.0, text_glare<=0.45`; `contrast max=1.0, crisp>0.95, faded<0.50, dead=0.0`), `None` indeterminate handling, `"not a probability"` provenance, and `dataclasses.asdict()` serialization all PASSED (exit `0`). | **CORRECTED — PENDING RE-REVIEW** |
| **P9-S1-R05** (Medium) UTF-8 BOM in test configuration | Removed the 3 leading UTF-8 BOM bytes (`\xef\xbb\xbf`) from `backend/pytest.ini` (`96 -> 93` bytes, CRLF preserved) and `backend/requirements.txt` (`165 -> 162` bytes, LF preserved). No settings or dependency versions altered. | `test_backend_config_files_have_no_utf8_bom` | Byte check confirms `has_bom=False` for both files, valid UTF-8, `configparser` parses `pytest.ini`, and `python -m pytest tests/test_quality_primitives.py -v` runs without configuration parsing error (`64 passed`, exit `0`). | **CORRECTED — PENDING RE-REVIEW** |
| **P9-S1-R06** (Low) Import-isolation test environment-sensitive | Final targeted correction: removed `pathlib.Path.resolve()` from the import hook, precomputed pure normalized path prefixes (`abspath`/`realpath` before hook installation), added `threading.local()` re-entrancy guard, wrapped both `builtins.__import__` (with `_getframe(1)` fallback when `globals=None`) and `importlib.import_module()`, added explicit `timeout=30.0` + `subprocess.TimeoutExpired` handling, and expanded static AST audit for `import`, `from ... import`, relative `..` imports, and literal `__import__`/`import_module` calls. | `test_quality_package_is_independent_of_fastapi_and_excluded_modules`, `test_static_import_audit_detects_forbidden_and_allows_legitimate`, `test_runtime_import_hooks_detect_dynamic_and_ignore_transitive`, `test_isolation_subprocess_timeout_fails_controlled`, `test_isolation_path_matcher_windows_and_posix_cases` | All 5 tests PASSED on Windows (`68 passed in 3.21s`, full suite `303 passed, 1 warning in 80.48s`); live Linux runtime unavailable (WSL has zero installed distributions) and explicitly disclosed. | **CORRECTED — PENDING FINAL INDEPENDENT REVIEW** |

---

## 2. Empirical Evidence Summary (P9-S1-R01)

Pre-fix (`resize_to_max_edge` downscale-only `INTER_AREA`) on proportional document `sigma = 0.004 * H`:
- `H=250`: `lap_var=4784.77` (`Sharp`)
- `H=500`: `lap_var=381.92` (`Sharp`)
- `H=750`: `lap_var=80.51` (`Slightly Soft`)
- `H=1000`: `lap_var=29.38` (`Blurry`)
- `H=1500`: `lap_var=68.63` (`Slightly Soft` — `INTER_AREA` 3:2 box-filter spike)
- `H=2000`: `lap_var=26.53` (`Blurry`)
- `H=3000`: `lap_var=25.80` (`Blurry`)

Post-fix (`_standardize_blur_luminance`, `INTER_LINEAR` + Nyquist prefilter on `scale < 0.9`, `working_max_edge = 1000`):
- `sigma=0.004` (`base 3000×2400` resized to each target height):
  - `H=500`: `23.03` (`Blurry`), `H=750`: `24.99` (`Blurry`), `H=1000`: `29.46` (`Blurry`), `H=1500`: `25.34` (`Blurry`), `H=2000`: `24.73` (`Blurry`), `H=3000`: `24.81` (`Blurry`).
  - Spread across `500–3000 px`: `29.46 / 23.03 = 1.28x` (down from `>160x` across `250–3000 px`).
  - Spread across `1500–3000 px`: `25.34 / 24.73 = 1.02x` (`INTER_AREA` spike eliminated).
- `sigma=0.006`:
  - `H=500`: `8.12`, `H=750`: `9.32`, `H=1000`: `13.09`, `H=1500`: `9.31`, `H=2000`: `8.81`, `H=3000`: `8.77` — all `Blurry`.
- Unresolved physical limit documented honestly: `64×64` sharp content upscaled `15.6×` to `1000×1000` dropped to `28.5` (indistinguishable from blur `28.4`), motivating `min_normalize_edge = 128`.

---

## 3. Verification Suite Results

| Check | Command (from `backend/`) | Exit Code | Actual Result |
|---|---|---:|---|
| Ruff lint | `.\.venv\Scripts\ruff.exe check app\quality tests\test_quality_primitives.py` | `0` | `All checks passed!` |
| Ruff format | `.\.venv\Scripts\ruff.exe format --check app\quality tests\test_quality_primitives.py` | `0` | `9 files already formatted` |
| Python compile | `.\.venv\Scripts\python.exe -m py_compile app\quality\*.py tests\test_quality_primitives.py` (explicit file list) | `0` | Zero syntax/compile errors |
| Stage 1 unit tests | `.\.venv\Scripts\python.exe -m pytest tests/test_quality_primitives.py -v` | `0` | `64 passed in 2.39s` |
| Full backend regression | `.\.venv\Scripts\python.exe -m pytest -v` | `0` | `299 passed, 1 warning in 72.22s (0:01:12)` (`0` failed, `0` skipped, `0` deselected) |

Pre-existing warning: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.` (`fastapi/testclient.py:1`).

---

## 4. Protected Boundary Verification

- All 22 monitored protected files (Phase 7 `backend/app/detection/*`, `backend/app/enhancement/*`, `backend/app/api/*`, `backend/app/models/schemas.py`, `backend/pyproject.toml`, `backend/requirements-dev.txt`, SRS v1.3 & v1.4, `Documentation/Phase8/*`, `Documentation/Phase9/STAGE0_READINESS_REPORT.md`) match pre-correction SHA-256 digests exactly.
- Zero new dependencies, zero OCR, zero ML/DL/GPU, zero Stage 2 composite score (F115), zero recommendations (F116), zero classification (F117–F122), zero API-11/12 or frontend changes.
- Pre-existing observation noted without altering unrequested files: `backend/requirements-dev.txt` also begins with a UTF-8 BOM.
- Git operations: read-only `git status --short` only; zero staging, commits, pushes, merges, or branch operations.

---

## P9-S1-R06 — Final Correction Verification

1. **Original root cause:** The previous runtime import-isolation hook patched `builtins.__import__` and executed `pathlib.Path(file_path).resolve()` inside the callback on every import (observed running across 1,362 nested imports on Windows; on the independent Linux review environment, `Path.resolve()` triggered re-entrant imports causing a hang). In addition, `importlib.import_module()` was not intercepted, and `subprocess.run()` had no finite timeout.
2. **Corrected implementation (`backend/tests/test_quality_primitives.py` only):** No production file under `backend/app/quality/`, `backend/pytest.ini`, or `backend/requirements.txt` was changed (all 35 protected-file SHA-256 hashes match baseline). All helpers reside strictly in the test module.
3. **Import-hook changes (R06-A):** Precomputed `QUALITY_PREFIXES` (covering both `os.path.abspath` and `os.path.realpath`, normalized with trailing `/`), `CWD_NORM`, and `CASE_INSENSITIVE` *before* installing hooks. Inside callbacks, `_normalize_pure()` performs pure string normalization (Windows `\`, POSIX `/`, UNC `//`, dot/dot-dot segments, optional case-folding) with zero `pathlib`, zero filesystem syscalls, and zero imports, protected by a `threading.local()` re-entrancy guard. Both hooks are restored in `finally`.
4. **Subprocess timeout behavior (R06-B):** `_run_isolation_subprocess()` enforces `timeout=30.0` (configurable) on every isolation subprocess, explicitly catches `subprocess.TimeoutExpired`, decodes available `stdout`/`stderr`, and raises a controlled `pytest.fail(...)` diagnostic error.
5. **Dynamic import audit behavior (R06-C):** Intercepts both `builtins.__import__` (including 1-arg `__import__("pkg")` where Python passes `globals=None`, resolved via pre-bound `sys._getframe(1)`) and `importlib.import_module()` (caller frame via `sys._getframe(1)`, relative name resolution without imports). Preloads a synthetic `pydantic` module to confirm transitive third-party imports outside `app/quality/` produce no false positives.
6. **Static AST audit behavior (R06-D):** `_find_static_import_violations()` inspects every `backend/app/quality/*.py` file for `import module`, `from module import object` (including relative `..` imports resolved against `app.quality`), and constant-string `__import__("...")` / `import_module("...")` / `importlib.import_module("...")` calls (including relative `import_module(".api", "app")`).
7. **Added/updated regression tests (T01–T13):**
   - `test_quality_package_is_independent_of_fastapi_and_excluded_modules` (T01, T02, T07, T08, T10; also asserts `"pathlib" not in script` and `".resolve(" not in script`).
   - `test_static_import_audit_detects_forbidden_and_allows_legitimate` (T03–T08).
   - `test_runtime_import_hooks_detect_dynamic_and_ignore_transitive` (T06, T09, T10; wraps `fastapi`/`app.api` probe imports in `try/except ImportError` for minimal environments).
   - `test_isolation_subprocess_timeout_fails_controlled` (T11; `timeout_seconds=0.3` on a `5.0s` sleeping probe asserting diagnostic stdout/stderr in `pytest.fail.Exception`).
   - `test_isolation_path_matcher_windows_and_posix_cases` (T12 Windows + T13 POSIX path-logic cases including sibling prefix guard `quality_extra`, mixed separators, UNC, and case-sensitivity).
8. **Windows verification results (Python `3.13.15`, `cv2 5.0.0`, `numpy 2.2.6`, `pytest 9.2.0`, `ruff 0.17.8`):**
   - `.\.venv\Scripts\ruff.exe format --check app\quality tests\test_quality_primitives.py` → `9 files already formatted` (exit `0`).
   - `.\.venv\Scripts\ruff.exe check app\quality tests\test_quality_primitives.py` → `All checks passed!` (exit `0`).
   - `.\.venv\Scripts\python.exe -m py_compile tests\test_quality_primitives.py` → exit `0`.
   - `.\.venv\Scripts\python.exe -m pytest tests/test_quality_primitives.py -v` → `68 passed in 3.21s` (exit `0`).
   - `.\.venv\Scripts\python.exe -m pytest -v` → `303 passed, 1 warning in 80.48s (0:01:20)` (exit `0`; `0` failed, `0` skipped, `0` deselected).
9. **Linux verification results:** **NOT EXECUTED.** `wsl -l -q` returned zero installed Linux distributions on this host. Only the pure POSIX path-logic unit assertions inside `test_isolation_path_matcher_windows_and_posix_cases` (T13) ran on Windows; live Linux runtime execution remains pending the independent Linux re-review environment.
10. **Remaining limitations:**
    - Live Linux execution could not be performed on this Windows host.
    - Non-literal dynamic import expressions (e.g., `importlib.import_module(var)`) are not statically decidable by AST and rely on runtime hooks.
    - Runtime interception of `importlib.import_module` covers calls made through `importlib.import_module(...)` and bindings created after hook installation; aliases bound prior to hook installation or low-level `importlib._bootstrap` / `sys.meta_path` bypasses are not intercepted (complemented by static AST and `sys.modules` checks).
    - The 5 previously accepted findings (`P9-S1-R01`–`P9-S1-R05`) and all 35 protected files remain untouched.

---

## 5. Verdict

**`READY FOR FINAL INDEPENDENT REVIEW`** — formal Stage 1 closure requires a separate independent review and explicit user approval. Phase 9 Stage 2 remains unauthorized.
