# Stage 0 — D5 Sampling Feasibility Report

- **Project:** Document Scanner App V2
- **Phase / Step / Stage:** Phase 3 — Step 3 — **Stage 0 (D5 Constraint Feasibility Check)**
- **Verification Timestamp (UTC):** `2026-12-25`
- **Mode:** Read-only feasibility check from accepted Step 2 audit outputs (`category_summary.csv`, `invalid_records.csv`). **No sampling was executed and no manifest was created.**

---

## 1. D5 Constraints Evaluated

1. Total smoke sample size: **`150` images**.
2. Target per category: **`3` images from each of the `50` categories** (`3 × 50 = 150`).
3. Selection method: **Deterministic** and **clip-aware**.
4. Stratum coverage: Representation of **both actual mutually exclusive frame strata**:
   - Stratum 1: `in_bounds` (`9,737` frames overall)
   - Stratum 2: `out_of_bounds` (`5,263` frames overall)
   - *(Note: `complete` = `15,000` is the overall frame evaluation population, not a third stratum.)*
5. Exclusions: **All `50` template pairs excluded**.

---

## 2. Observed Inventory Statistics (Read-Only Check)

| Metric | Observed Value |
| :--- | ---: |
| Total discovered categories | `50` |
| Categories with `0` `in_bounds` frames | **`0`** |
| Categories with `0` `out_of_bounds` frames | **`0`** |
| Minimum `in_bounds` frames in any category | **`129`** (`39_rus_internalpassport`) |
| Minimum `out_of_bounds` frames in any category | **`61`** (`49_usa_ssn82`) |
| Minimum distinct clips (of `10`/category) with ≥ 1 `in_bounds` frame | **`7`** |
| Minimum distinct clips (of `10`/category) with ≥ 1 `out_of_bounds` frame | **`4`** |
| Total `in_bounds` frames | `9,737` |
| Total `out_of_bounds` frames | `5,263` |
| Sum (`complete` frame population) | **`15,000`** |
| Excluded template pairs | `50` |

---

## 3. Joint Satisfiability Assessment

**Result: `FEASIBLE — NO CONSTRAINT CONFLICT`**

- Every single one of the `50` categories contains at least **`129` `in_bounds` frames** across at least **`7` distinct clips** and at least **`61` `out_of_bounds` frames** across at least **`4` distinct clips**.
- Therefore, it is mathematically and empirically possible to select exactly **`3` distinct-clip frames per category (`150` total)** deterministically, excluding all `50` templates, with **both `in_bounds` and `out_of_bounds` represented even within every individual category** (and hence across the full 150-image subset).
- No constraint relaxation, sample-size change, or workaround is required.
- Concrete deterministic selection rules and the actual 150-image smoke manifest remain deferred to **Stage 5** (not executed here).
