# Stage 0 — Dataset Licensing Evidence Register (D7 Gate)

- **Project:** Document Scanner App V2
- **Phase / Step / Stage:** Phase 3 — Step 3 — **Stage 0 (D7 Licensing Verification)**
- **Access Date (UTC):** `2026-12-25`
- **Separation Principle:** Dataset licensing is legally distinct from project software licensing and model-weight licensing. Unverified items remain explicitly marked **UNVERIFIED**. **D7 clearance is NOT claimed where authoritative dataset-level terms remain unresolved.**

---

## 1. MIDV-500 (`midv500`)

| D7 Required Field | Evidence / Current Status | Verification Status |
| :--- | :--- | :--- |
| **1. Original source & exact release/version** | Mobile Identity Document Video dataset (`MIDV-500`), Arlazarov et al. (Smart Engines / MIPT / FRC CSC RAS). Local directory: `datasets/acquisition/midv500` (`50` categories, `30,600` files, `50,616,616,781` bytes). | `IDENTIFIED` (exact remote FTP release timestamp/version tag not recorded locally) |
| **2. Applicable license evidence (authoritative source)** | ArXiv papers describing MIDV-500 state: *"All source document images used in MIDV-500 are either in public domain or distributed under public copyright licenses"* and point to `ftp://smartengines.com/midv-500/documents.pdf` for per-template source attributions. **No single blanket dataset-level license (e.g., MIT/CC BY 4.0) was directly retrieved covering all compiled videos, frames, and annotations.** | **`PARTIALLY VERIFIED / UNVERIFIED FOR BLANKET TERMS`** |
| **3. Attribution & citation obligations** | Cite original MIDV-500 publication (Arlazarov et al.); individual Wikimedia/public-copyright template attributions listed in upstream `documents.pdf` (not present locally). | `PENDING documents.pdf INSPECTION` |
| **4. Modification & commercial-use restrictions** | Publicly distributed for research, academic, and scientific benchmarking. Commercial use / modification rights for the compiled dataset and every individual template remain **unverified**. | **`UNVERIFIED`** |
| **5. Redistribution restrictions** | Do **not** redistribute dataset images, annotations, or videos; do **not** bundle in public releases. Note: third-party MIT-licensed downloader/wrapper packages do **not** grant MIT rights to dataset assets. | **`RESTRICTED / DO NOT REDISTRIBUTE`** |
| **6. Acquisition/version details & access date** | Pre-acquired locally at `datasets/acquisition/midv500`; audited `2026-12-19` (`datasets/audit/midv500/`); web search access date `2026-12-25`. | `RECORDED` |
| **7. SHA-256 integrity manifest** | Per-dataset audit metadata exists (`dataset_inventory.json`, `image_integrity.json`, `annotation_validation.json`); full file-by-file SHA-256 manifest of all `30,600` files is **not yet generated** (deferred to Stage 3 manifest freeze). | **`PENDING STAGE 3`** |

**D7 Gate Determination for MIDV-500:** **`NOT CLEARED — REMAINS UNVERIFIED`** for blanket redistribution/commercial rights and per-template `documents.pdf` terms. Real-dataset benchmark execution remains gated until the user inspects upstream `documents.pdf` / Smart Engines terms or explicitly confirms local academic-only research scope.

---

## 2. Mendeley Document Corner (`mendeley_x3nm4cxr83_3`)

| D7 Required Field | Evidence / Current Status | Verification Status |
| :--- | :--- | :--- |
| **1. Original source & exact release/version** | *"A New Image Dataset for Document Corner Localization"*, Mendeley Data, DOI prefix `10.17632/x3nm4cxr83` (contributed by Shima Dizaj); local legacy archive `Document Scanner App/archives/x3nm4cxr83-3.zip` (`2,633,329,103` bytes, `mtime: 2026-11-29T10:00:42.7262595Z`). | `IDENTIFIED` (`-3` indicates version 3 archive filename) |
| **2. Applicable license evidence (authoritative source)** | Mendeley Data record (`data.mendeley.com`) retrieved via web search confirms **Creative Commons Attribution 4.0 International (`CC BY 4.0`)**. | **`VERIFIED (Release Record)`** |
| **3. Attribution & citation obligations** | Under **CC BY 4.0**: give appropriate credit to Shima Dizaj / Mendeley Data (`10.17632/x3nm4cxr83`), provide a link to the CC BY 4.0 license, and indicate if changes were made. | `VERIFIED` |
| **4. Modification & commercial-use restrictions** | **CC BY 4.0** permits adaptation, remixing, transformation, and commercial use with attribution and change indication. | `VERIFIED` |
| **5. Redistribution restrictions** | **CC BY 4.0** permits redistribution with attribution, license link, and change indication (do not redistribute legacy quarantined/unverified mixed archives without reviewing exact contents). | `VERIFIED (with attribution)` |
| **6. Acquisition/version details & access date** | Existing legacy archive `x3nm4cxr83-3.zip` (not modified or moved); web search access date `2026-12-25`. | `RECORDED` |
| **7. SHA-256 integrity manifest** | Legacy Phase 11 Step 2 audit confirmed SHA-256 verification across all `27` files in `archives/` (`52,313,466,152` bytes total); standalone per-archive SHA-256 hex digest for `x3nm4cxr83-3.zip` is **not recorded in the Markdown summaries** and should be extracted during Stage 3 manifest freeze. | **`PENDING STAGE 3 PER-ARCHIVE DIGEST`** |

**D7 Gate Determination for Mendeley (`x3nm4cxr83-3`):** **`CONDITIONALLY VERIFIED (CC BY 4.0 confirmed via Mendeley Data record; standalone archive SHA-256 digest pending Stage 3 manifest freeze)`**.

---

## 3. Deferred / Non-Primary Datasets (Reference Only — No D7 Clearance Requested)
- **SmartDoc 2015 — Challenge 1:** Deferred (**D6**); not acquired; `CC BY 4.0` reported for original release (verify inside acquired archive if later approved).
- **SmartDoc-QA:** Research-use restriction reported; no redistribution.
- **UVDoc:** Upstream third-party asset licensing uncertainty + severe archive integrity errors.
- **DocReal:** Image-dataset licensing unclear.
- **DocUNet original & DIR300:** Academic/non-commercial restrictions reported.
