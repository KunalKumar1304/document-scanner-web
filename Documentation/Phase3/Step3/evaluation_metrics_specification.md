# Phase 3 — Step 3: Evaluation Metrics Specification

- **Specification Version:** `1.0`
- **Mode:** Planning only (no metrics executed in this step)
- **Coordinate Space:** Continuous EXIF-corrected image coordinates (`+X` right, `+Y` down; origin top-left; canvas `[0, W] × [0, H]`).

---

## 1. Primary Geometric Metrics

### 1.1 Polygon Intersection over Union (IoU)

Given ground-truth convex simple quadrilateral $G$ and predicted convex simple quadrilateral $P$ in EXIF-corrected image coordinates:

$$\text{IoU}(G, P) = \frac{\text{Area}(G \cap P)}{\text{Area}(G \cup P)} = \frac{\text{Area}(G \cap P)}{\text{Area}(G) + \text{Area}(P) - \text{Area}(G \cap P)}$$

- **Units:** Dimensionless ratio in $[0, 1]$.
- **Invariance:** Naturally invariant to starting vertex and CW/CCW winding direction (provided both polygons are simple, non-self-intersecting, and convex).
- **Out-of-bounds handling:** Computed directly on the un-clamped continuous polygons $G$ and $P$. No silent clipping to $[0, W] \times [0, H]$ is performed for the primary metric. (A viewport-clipped IoU may be reported solely as a **diagnostic** metric for MIDV-500's out-of-bounds stratum.)
- **Failure scoring (denominator-preserving):**
  - `NO_DETECTION`, `INVALID_GEOMETRY`, `PROCESSING_ERROR`, `TIMEOUT` → `IoU = 0.0` (included in valid-GT denominator).
  - `INVALID_IMAGE`, `INVALID_ANNOTATION`, `EXCLUDED_BY_PROTOCOL` → excluded from valid-GT denominator and reported separately.
- **Aggregation:** Mean, median, IQR, P05, P95, and min/max over the valid-GT denominator $N$.

### 1.2 Cyclic Corner Correspondence

Let $G = (g_0, g_1, g_2, g_3)$ and $P = (p_0, p_1, p_2, p_3)$ be valid simple quadrilaterals.

Define the set of **8 adjacency-preserving vertex bijections** $\mathcal{C}$:
- 4 cyclic shifts preserving order: $p_{(i + s) \bmod 4}$ for $s \in \{0, 1, 2, 3\}$.
- 4 cyclic shifts of the reversed order: $p_{(s - i) \bmod 4}$ for $s \in \{0, 1, 2, 3\}$.

Arbitrary permutations outside $\mathcal{C}$ are **forbidden** because they alter polygon edge adjacency.

The optimal cyclic alignment $c^* \in \mathcal{C}$ minimizes the mean Euclidean corner distance:

$$c^* = \arg\min_{c \in \mathcal{C}} \frac{1}{4} \sum_{i=0}^{3} \left\| g_i - p_{c(i)} \right\|_2$$

### 1.3 Normalized Corner Error (NCE)

Using the EXIF-corrected image diagonal $D = \sqrt{W^2 + H^2}$:

- **Mean Normalized Corner Error (sample-level):**
  $$\text{NCE}_{\text{mean}}(G, P) = \frac{1}{4 D} \sum_{i=0}^{3} \left\| g_i - p_{c^*(i)} \right\|_2$$

- **Maximum Normalized Corner Error (sample-level):**
  $$\text{NCE}_{\text{max}}(G, P) = \frac{1}{D} \max_{i \in \{0,1,2,3\}} \left\| g_i - p_{c^*(i)} \right\|_2$$

- **Units:** Dimensionless fraction of image diagonal $D$ (often displayed multiplied by `100` as `% of diagonal`, always labeled explicitly).
- **Failure & aggregation rule:**
  - Conditional NCE is computed over **successfully detected valid-geometry predictions** (`SUCCESS` and `OUT_OF_BOUNDS_PREDICTION`), always reported alongside the exact coverage count $N_{\text{matched}} / N_{\text{valid\_GT}}$ so a method cannot game NCE by abstaining on hard images.
  - Pixel-space errors ($\text{px}$) may be shown secondarily per dataset, never pooled across datasets with differing resolutions.

### 1.4 IoU Accuracy Thresholds (`Acc@t`)

For threshold $t \in \{0.75, 0.85, 0.90\}$:

$$\text{Acc@}t = \frac{1}{N} \sum_{k=1}^{N} \mathbf{1}\!\left[\text{IoU}(G_k, P_k) \ge t\right]$$

- **Units:** Proportion in $[0, 1]$ (or percentage $0\text{–}100\%$).
- **Denominator:** Full valid-GT denominator $N$ (all failure outcomes score `IoU = 0.0`, hence contribute `0` to the numerator).
- **Interpretation:**
  - `Acc@0.75`: coarse usable document localization.
  - `Acc@0.85`: strong geometric alignment suitable for perspective rectification.
  - `Acc@0.90`: tight high-precision boundary fit.

---

## 2. Diagnostic Metrics (Non-Primary)

Diagnostic metrics complement primary metrics without replacing them:

| Metric | Definition | Inclusion Rationale |
| :--- | :--- | :--- |
| Detection Recall / Coverage | $\frac{N_{\text{valid\_pred}}}{N_{\text{valid\_GT}}}$ | Distinguishes abstention (`NO_DETECTION`) from poor localization. |
| Failure Rate (by taxonomy) | $\frac{N_{\text{outcome}}}{N_{\text{valid\_GT}}}$ for each outcome label | Surfaces `NO_DETECTION`, `INVALID_GEOMETRY`, `PROCESSING_ERROR`, `TIMEOUT`. |
| Invalid Quadrilateral Rate | $\frac{N_{\text{INVALID\_GEOMETRY}}}{N_{\text{valid\_GT}}}$ | Measures geometric robustness of candidate extraction. |
| Out-of-Bounds Prediction Rate | $\frac{N_{\text{OUT\_OF\_BOUNDS\_PREDICTION}}}{N_{\text{valid\_GT}}}$ | Tracks predictions extending beyond `[0, W) × [0, H)`. |
| Viewport-Clipped IoU (diagnostic) | $\text{IoU}(G \cap B, P \cap B)$ where $B = [0, W] \times [0, H]$ | Helpful specifically for MIDV-500 OOB stratum without altering primary un-clamped IoU. |
| Boundary-Specific Accuracy | Per-stratum `Acc@t` and IoU for boundary-touching / OOB / in-bounds slices | Reveals failure modes near frame edges. |
| Confidence Calibration | Correlation / reliability curve (IoU vs. pipeline confidence) | **Optional** — only for pipelines exposing native confidence scores. |
| False-Positive Rate | Evaluated **only** if negative (no-document) frames exist | **Deferred** — current primary datasets (MIDV-500, Mendeley) contain documents in all valid frames; precision on valid-GT frames is reported via `Acc@t` instead of mislabeling it as negative-class FPR. |

---

## 3. Aggregation & Non-Pooling Rules

1. **Primary denominator integrity:** Never silently drop `NO_DETECTION`, `INVALID_GEOMETRY`, `PROCESSING_ERROR`, or `TIMEOUT` from IoU or `Acc@t` denominators.
2. **Per-dataset & per-stratum first:** Compute and report all metrics per dataset and per stratum independently.
3. **No misleading global average:** Do not average MIDV-500 (`15,000` video frames) directly with Mendeley (`526` smartphone photos) into a single unweighted or sample-weighted headline score.
4. **Uncertainty:** Where confidence intervals are reported, use cluster-aware bootstrap resampling (grouping by video clip for MIDV-500 and duplicate cluster for Mendeley).


## 4. Geometry Validity and Backend Contract

The initial benchmark contract requires exactly four distinct finite vertices forming a simple, convex quadrilateral with non-zero area. Self-intersecting, degenerate, or non-convex four-point shapes are classified as `INVALID_GEOMETRY`; they do not enter polygon IoU or NCE scoring as valid predictions. For valid ground truth, an invalid prediction remains in the valid-GT denominator and receives IoU `0.0`. This convexity requirement is explicit because the candidate initial clipping backends (`cv2.intersectConvexConvex` and convex-clipper Sutherland–Hodgman) rely on convex polygon inputs. The actual backend remains undecided pending environment inspection and Stage 1 approval.
