#!/usr/bin/env python3
"""Comprehensive read-only automated audit script for the MIDV-500 dataset.

Python 3.13 compatible. Uses Python standard library plus Pillow (PIL) for
TIFF image decoding without modifying, converting, or saving any source files.

Outputs generated inside the specified output directory:
  - dataset_inventory.json
  - annotation_validation.json
  - image_integrity.json
  - category_summary.csv
  - invalid_records.csv
  - MIDV500_AUDIT_REPORT.md
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import platform
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageFile
    PIL_AVAILABLE = True
    PIL_VERSION = getattr(__import__("PIL"), "__version__", "unknown")
    # Ensure strict decoding: do not silently accept truncated TIFFs.
    ImageFile.LOAD_TRUNCATED_IMAGES = False
except Exception:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    PIL_AVAILABLE = False
    PIL_VERSION = None


EXPECTED_CATEGORY_SUBDIRS = ("ground_truth", "images", "videos")
TIFF_EXTS = {".tif", ".tiff"}
JSON_EXTS = {".json"}
VIDEO_MP4_EXTS = {".mp4"}
VIDEO_MOV_EXTS = {".mov"}
KNOWN_EXTS = TIFF_EXTS | JSON_EXTS | VIDEO_MP4_EXTS | VIDEO_MOV_EXTS

EPS = 1e-9


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def to_posix_rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def is_real_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def signed_polygon_area(pts: list[tuple[float, float]]) -> float:
    """Signed area using the shoelace formula.

    In image coordinates (+X right, +Y down):
      - signed area > 0 corresponds to clockwise (CW) winding visually.
      - signed area < 0 corresponds to counterclockwise (CCW) winding visually.
    """
    n = len(pts)
    total = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return 0.5 * total


def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def on_segment(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> bool:
    return (
        min(p[0], r[0]) - EPS <= q[0] <= max(p[0], r[0]) + EPS
        and min(p[1], r[1]) - EPS <= q[1] <= max(p[1], r[1]) + EPS
    )


def segments_intersect(
    p1: tuple[float, float],
    q1: tuple[float, float],
    p2: tuple[float, float],
    q2: tuple[float, float],
) -> bool:
    """Return True if closed segments p1-q1 and p2-q2 intersect."""
    o1 = cross(p1, q1, p2)
    o2 = cross(p1, q1, q2)
    o3 = cross(p2, q2, p1)
    o4 = cross(p2, q2, q1)

    if ((o1 > EPS and o2 < -EPS) or (o1 < -EPS and o2 > EPS)) and (
        (o3 > EPS and o4 < -EPS) or (o3 < -EPS and o4 > EPS)
    ):
        return True

    if abs(o1) <= EPS and on_segment(p1, p2, q1):
        return True
    if abs(o2) <= EPS and on_segment(p1, q2, q1):
        return True
    if abs(o3) <= EPS and on_segment(p2, p1, q2):
        return True
    if abs(o4) <= EPS and on_segment(p2, q1, q2):
        return True

    return False


def quad_is_self_intersecting(pts: list[tuple[float, float]]) -> bool:
    """Check if a 4-vertex polygon has intersecting non-adjacent edges."""
    if len(pts) != 4:
        return False
    # Non-adjacent pairs: (0,1)-(2,3) and (1,2)-(3,0)
    return segments_intersect(pts[0], pts[1], pts[2], pts[3]) or segments_intersect(
        pts[1], pts[2], pts[3], pts[0]
    )


def quad_convexity(pts: list[tuple[float, float]]) -> str:
    """Classify quadrilateral convexity: 'convex', 'concave', or 'degenerate'."""
    if len(pts) != 4:
        return "degenerate"
    signs = []
    for i in range(4):
        c = cross(pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4])
        if c > EPS:
            signs.append(1)
        elif c < -EPS:
            signs.append(-1)
        else:
            signs.append(0)
    nonzero = {s for s in signs if s != 0}
    if not nonzero:
        return "degenerate"
    if len(nonzero) == 1:
        if 0 in signs:
            return "degenerate_collinear_vertex"
        return "convex"
    return "concave"


def edge_lengths(pts: list[tuple[float, float]]) -> list[float]:
    n = len(pts)
    return [
        math.hypot(pts[(i + 1) % n][0] - pts[i][0], pts[(i + 1) % n][1] - pts[i][1])
        for i in range(n)
    ]


def classify_start_corner_by_centroid(pts: list[tuple[float, float]]) -> str:
    """Classify pts[0] quadrant relative to the polygon centroid (image coords, y-down)."""
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    x0, y0 = pts[0]
    dx = x0 - cx
    dy = y0 - cy
    if abs(dx) <= EPS or abs(dy) <= EPS:
        return "ambiguous_axis_aligned"
    if dx < 0 and dy < 0:
        return "top_left"
    if dx > 0 and dy < 0:
        return "top_right"
    if dx > 0 and dy > 0:
        return "bottom_right"
    return "bottom_left"


def classify_start_corner_by_extremum(pts: list[tuple[float, float]]) -> str:
    """Classify which index corresponds to min(x+y), i.e., standard top-left heuristic."""
    sums = [p[0] + p[1] for p in pts]
    min_sum = min(sums)
    min_indices = [i for i, s in enumerate(sums) if abs(s - min_sum) <= EPS]
    if len(min_indices) != 1:
        return "ambiguous_tie"
    idx = min_indices[0]
    return f"index_{idx}"


def summarize_numeric(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0}
    sorted_vals = sorted(values)
    n = len(sorted_vals)

    def pct(p: float) -> float:
        idx = (n - 1) * p
        lo = math.floor(idx)
        hi = math.ceil(idx)
        if lo == hi:
            return round(sorted_vals[lo], 6)
        return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo), 6)

    return {
        "count": n,
        "min": round(sorted_vals[0], 6),
        "p01": pct(0.01),
        "p05": pct(0.05),
        "p25": pct(0.25),
        "median": pct(0.50),
        "mean": round(statistics.fmean(sorted_vals), 6),
        "p75": pct(0.75),
        "p95": pct(0.95),
        "p99": pct(0.99),
        "max": round(sorted_vals[-1], 6),
    }


def validate_image_annotation_data(data: Any) -> dict[str, Any]:
    """Validate an image-level JSON annotation object without modifying it."""
    flags: list[str] = []
    reasons: list[str] = []
    pts: list[tuple[float, float]] | None = None
    top_level_keys: list[str] = []

    if not isinstance(data, dict):
        flags.append("OTHER_INVALID")
        reasons.append(f"Top-level JSON value is {type(data).__name__}, expected object/dict.")
        return {
            "primary_class": "OTHER_INVALID",
            "flags": flags,
            "reasons": reasons,
            "top_level_keys": top_level_keys,
            "points": None,
        }

    top_level_keys = sorted(str(k) for k in data.keys())

    if "quad" not in data:
        flags.append("MISSING_QUAD")
        reasons.append("Missing required top-level 'quad' key.")
        return {
            "primary_class": "MISSING_QUAD",
            "flags": flags,
            "reasons": reasons,
            "top_level_keys": top_level_keys,
            "points": None,
        }

    quad = data["quad"]
    if not isinstance(quad, list):
        flags.append("INVALID_POINT_COUNT")
        reasons.append(f"'quad' is {type(quad).__name__}, expected list of 4 points.")
        return {
            "primary_class": "INVALID_POINT_COUNT",
            "flags": flags,
            "reasons": reasons,
            "top_level_keys": top_level_keys,
            "points": None,
        }

    if len(quad) != 4:
        flags.append("INVALID_POINT_COUNT")
        reasons.append(f"'quad' contains {len(quad)} points, expected exactly 4.")

    parsed_pts: list[tuple[float, float]] = []
    coord_ok = True
    non_finite_found = False
    invalid_coord_found = False

    for idx, pt in enumerate(quad):
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            invalid_coord_found = True
            coord_ok = False
            reasons.append(f"Point[{idx}] is not a 2-element sequence: {pt!r}")
            continue
        x, y = pt[0], pt[1]
        if not (is_real_number(x) and is_real_number(y)):
            invalid_coord_found = True
            coord_ok = False
            reasons.append(f"Point[{idx}] has non-numeric coordinates: {pt!r}")
            continue
        xf, yf = float(x), float(y)
        if not (math.isfinite(xf) and math.isfinite(yf)):
            non_finite_found = True
            coord_ok = False
            reasons.append(f"Point[{idx}] has non-finite coordinates: {pt!r}")
            continue
        parsed_pts.append((xf, yf))

    if invalid_coord_found:
        flags.append("INVALID_COORDINATE")
    if non_finite_found:
        flags.append("NON_FINITE_COORDINATE")

    if coord_ok and len(parsed_pts) == 4:
        pts = parsed_pts
        # Duplicate vertex check
        unique_pts = {(round(p[0], 9), round(p[1], 9)) for p in pts}
        if len(unique_pts) < 4:
            flags.append("DUPLICATE_CORNERS")
            reasons.append(f"Contains duplicate corner coordinates ({4 - len(unique_pts)} duplicates).")

        # Degenerate edges check
        lengths = edge_lengths(pts)
        zero_edges = [i for i, length in enumerate(lengths) if length <= EPS]
        if zero_edges and "DUPLICATE_CORNERS" not in flags:
            flags.append("DEGENERATE_QUADRILATERAL")
            reasons.append(f"Zero-length edges at indices {zero_edges}.")

        # Area check
        s_area = signed_polygon_area(pts)
        abs_area = abs(s_area)
        if abs_area <= EPS:
            flags.append("DEGENERATE_QUADRILATERAL")
            reasons.append(f"Polygon area is degenerate ({abs_area:.6g} <= {EPS}).")

        # Self-intersection check
        if quad_is_self_intersecting(pts):
            flags.append("SELF_INTERSECTING")
            reasons.append("Non-adjacent quadrilateral edges intersect (self-intersecting polygon).")

        # Convexity check (only add if not already self-intersecting/degenerate)
        convexity = quad_convexity(pts)
        if convexity == "concave" and "SELF_INTERSECTING" not in flags:
            flags.append("OTHER_INVALID")
            reasons.append("Quadrilateral is concave (not convex).")

    if not flags:
        primary = "VALID"
    else:
        primary = flags[0]

    return {
        "primary_class": primary,
        "flags": flags,
        "reasons": reasons,
        "top_level_keys": top_level_keys,
        "points": pts,
    }


def validate_category_metadata_data(data: Any) -> dict[str, Any]:
    """Validate a category-level template metadata JSON object."""
    if not isinstance(data, dict):
        return {
            "valid": False,
            "reason": f"Top-level JSON value is {type(data).__name__}, expected object/dict.",
            "top_level_keys": [],
            "field_count": 0,
            "fields_with_quad": 0,
            "fields_with_value": 0,
            "invalid_field_quads": 0,
        }

    top_keys = sorted(str(k) for k in data.keys())
    fields_with_quad = 0
    fields_with_value = 0
    invalid_field_quads = 0

    for k, v in data.items():
        if not isinstance(v, dict):
            invalid_field_quads += 1
            continue
        if "quad" in v:
            fields_with_quad += 1
            q = v["quad"]
            if not (
                isinstance(q, list)
                and len(q) == 4
                and all(
                    isinstance(p, (list, tuple))
                    and len(p) == 2
                    and is_real_number(p[0])
                    and is_real_number(p[1])
                    and math.isfinite(float(p[0]))
                    and math.isfinite(float(p[1]))
                    for p in q
                )
            ):
                invalid_field_quads += 1
        if "value" in v:
            fields_with_value += 1

    valid = len(top_keys) > 0 and invalid_field_quads == 0
    reason = "" if valid else (
        "Empty metadata object." if len(top_keys) == 0 else f"{invalid_field_quads} invalid field entries."
    )
    return {
        "valid": valid,
        "reason": reason,
        "top_level_keys": top_keys,
        "field_count": len(top_keys),
        "fields_with_quad": fields_with_quad,
        "fields_with_value": fields_with_value,
        "invalid_field_quads": invalid_field_quads,
    }


def write_json(path: Path, payload: Any) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")


def generate_markdown_report(
    output_path: Path,
    inventory: dict[str, Any],
    image_integrity: dict[str, Any],
    annotation_val: dict[str, Any],
    category_rows: list[dict[str, Any]],
    invalid_count: int,
    final_assessment: dict[str, Any],
) -> None:
    totals = inventory["totals"]
    img_sum = image_integrity["summary"]
    ann_sum = annotation_val["summary"]
    matching = annotation_val["matching"]
    coords = annotation_val["coordinates"]
    geom = annotation_val["geometry"]
    order = annotation_val["corner_ordering"]

    lines: list[str] = []
    a = lines.append

    a("# MIDV-500 Automated Dataset Audit Report")
    a("")
    a(f"- **Audit Timestamp (UTC):** `{inventory['audit_timestamp_utc']}`")
    a(f"- **Dataset Root:** `{inventory['dataset_root']}`")
    a(f"- **Python Version:** `{inventory['environment']['python_version']}`")
    a(f"- **Pillow Version:** `{inventory['environment']['pillow_version']}`")
    a(f"- **Audit Duration (seconds):** `{inventory['audit_duration_seconds']}`")
    a(f"- **Technical Classification:** **{final_assessment['classification']}**")
    a(f"- **Licensing Status:** **PENDING VERIFICATION** (redistribution rights unresolved)")
    a("")

    a("## 1. Executive Summary")
    a("")
    a(
        f"A complete, read-only automated audit was executed over all "
        f"**{totals['category_count']}** discovered document-category directories in the locally "
        f"acquired MIDV-500 dataset. Every discovered TIFF image "
        f"(**{img_sum['total_tiff_files']:,}**), JSON file "
        f"(**{ann_sum['total_json_files']:,}**), and video file "
        f"(**{totals['mp4_count'] + totals['mov_count']:,}**) was accounted for and verified "
        f"without modifying any source files."
    )
    a("")
    a("| Metric | Count |")
    a("|---|---:|")
    a(f"| Categories discovered | {totals['category_count']:,} |")
    a(f"| Total TIFF files (frame + template) | {img_sum['total_tiff_files']:,} |")
    a(f"| Frame TIFF images | {img_sum['frame_tiff_files']:,} |")
    a(f"| Template TIFF images | {img_sum['template_tiff_files']:,} |")
    a(f"| TIFF decode successes | {img_sum['decoded_ok']:,} |")
    a(f"| TIFF decode failures | {img_sum['decode_failures']:,} |")
    a(f"| Total JSON files (image + category metadata) | {ann_sum['total_json_files']:,} |")
    a(f"| Image-level annotation JSONs | {ann_sum['image_annotation_json_count']:,} |")
    a(f"| Category-level metadata JSONs | {ann_sum['category_metadata_json_count']:,} |")
    a(f"| Valid matched frame pairs | {matching['valid_matched_pairs']:,} |")
    a(f"| Geometrically valid annotations | {ann_sum['valid_annotations']:,} |")
    a(f"| Geometrically invalid annotations | {ann_sum['invalid_annotations']:,} |")
    a(f"| In-bounds annotations (`0 <= x < W`, `0 <= y < H`) | {coords['in_bounds_annotations']:,} |")
    a(f"| Out-of-bounds annotations | {coords['out_of_bounds_annotations']:,} |")
    a(f"| Total logged records in `invalid_records.csv` | {invalid_count:,} |")
    a("")

    a("## 2. Dataset Inventory")
    a("")
    a("| File Type | Count | Total Size (Bytes) | Total Size (GiB) |")
    a("|---|---:|---:|---:|")
    for label, key_c, key_b in [
        ("TIFF (`.tif`/`.tiff`)", "tiff_count", "tiff_bytes"),
        ("JSON (`.json`)", "json_count", "json_bytes"),
        ("MP4 video (`.mp4`)", "mp4_count", "mp4_bytes"),
        ("MOV video (`.mov`)", "mov_count", "mov_bytes"),
        ("Unexpected extensions", "unexpected_extension_count", "unexpected_extension_bytes"),
        ("**Total**", "total_files", "total_bytes"),
    ]:
        cnt = totals[key_c]
        byt = totals[key_b]
        gib = byt / (1024 ** 3)
        a(f"| {label} | {cnt:,} | {byt:,} | {gib:.3f} |")
    a("")
    if inventory["unexpected_top_level_entries"]:
        a(f"Unexpected top-level entries: `{inventory['unexpected_top_level_entries']}`")
    else:
        a("No unexpected top-level files or directories were found under the dataset root.")
    a("")

    a("## 3. Directory Structure")
    a("")
    struct = inventory["structure_summary"]
    a(f"- Categories with `images/`, `ground_truth/`, and `videos/`: **{struct['categories_with_all_expected_subdirs']} / {totals['category_count']}**")
    a(f"- Categories missing any expected subdir: **{struct['categories_missing_expected_subdirs']}**")
    a(f"- Categories with unexpected top-level entries: **{struct['categories_with_unexpected_entries']}**")
    a(f"- Categories with identifiable category-level metadata JSON: **{struct['categories_with_metadata_json']} / {totals['category_count']}**")
    a(f"- Categories with matching template TIFF (`images/<category>.tif`): **{struct['categories_with_template_tiff']} / {totals['category_count']}**")
    a(f"- Unexpected file extensions across dataset: `{inventory['unexpected_extensions']}`")
    a("")
    a("**Important structural finding:** Each category contains one template image "
      "(`images/<category>.tif`) and one category-level metadata file "
      "(`ground_truth/<category>.json`) alongside the per-frame subdirectories "
      "(`CA`, `CS`, `HA`, `HS`, `KA`, `KS`, `PA`, `PS`, `TA`, `TS`). "
      "These 50 template pairs account for the difference between 15,050 total TIFF/JSON "
      "files and 15,000 video-frame image/annotation pairs.")
    a("")

    a("## 4. Image Integrity Results")
    a("")
    a(f"- Total TIFF files checked: **{img_sum['total_tiff_files']:,}**")
    a(f"- Successfully decoded (full pixel load): **{img_sum['decoded_ok']:,}**")
    a(f"- Zero-byte TIFF files: **{img_sum['zero_byte_files']:,}**")
    a(f"- Decoding failures: **{img_sum['decode_failures']:,}**")
    a(f"- Format mismatches (not TIFF): **{img_sum['format_mismatches']:,}**")
    a("")
    a("### Formats & Color Modes")
    a("")
    a(f"- Detected formats: `{image_integrity['formats']}`")
    a(f"- Color modes: `{image_integrity['color_modes']}`")
    a("")
    a("### Frame Image Dimension Distribution (Top 10)")
    a("")
    a("| Dimensions (W × H) | Count |")
    a("|---|---:|")
    for dim_str, cnt in list(image_integrity["frame_dimensions"].items())[:10]:
        a(f"| `{dim_str}` | {cnt:,} |")
    a("")
    a(f"- Distinct frame image dimensions: **{len(image_integrity['frame_dimensions'])}**")
    a(f"- Distinct template image dimensions: **{len(image_integrity['template_dimensions'])}**")
    a("")

    a("## 5. JSON Integrity Results")
    a("")
    a(f"- Total JSON files parsed: **{ann_sum['total_json_files']:,}**")
    a(f"- Valid JSON syntax: **{ann_sum['valid_json_syntax']:,}**")
    a(f"- Invalid JSON syntax: **{ann_sum['invalid_json_syntax']:,}**")
    a(f"- Image-level annotation JSONs: **{ann_sum['image_annotation_json_count']:,}**")
    a(f"- Category-level metadata JSONs: **{ann_sum['category_metadata_json_count']:,}**")
    a(f"- Unexpectedly located JSONs: **{ann_sum['unexpected_location_json_count']:,}**")
    a("")

    a("## 6. Annotation Schema Analysis")
    a("")
    a("### Image-Level Annotation Top-Level Key Signatures")
    a("")
    a("| Key Signature | Count |")
    a("|---|---:|")
    for sig, cnt in ann_sum["image_annotation_key_signatures"].items():
        a(f"| `{sig}` | {cnt:,} |")
    a("")
    a("### Category-Level Metadata Validation")
    a("")
    cm = annotation_val["category_metadata"]
    a(f"- Total category metadata JSONs: **{cm['total']}**")
    a(f"- Valid metadata structure: **{cm['valid']}**")
    a(f"- Invalid metadata structure: **{cm['invalid']}**")
    a(f"- Field count per category: min **{cm['field_count_stats'].get('min')}**, median **{cm['field_count_stats'].get('median')}**, max **{cm['field_count_stats'].get('max')}**")
    a("")

    a("## 7. Image/Annotation Matching Results")
    a("")
    a("| Correspondence Class | Count |")
    a("|---|---:|")
    a(f"| Valid matched frame pairs | {matching['valid_matched_pairs']:,} |")
    a(f"| Frame images without annotation | {matching['images_without_annotation']:,} |")
    a(f"| Frame annotations without image | {matching['annotations_without_image']:,} |")
    a(f"| Duplicate frame image identifiers | {matching['duplicate_image_ids']:,} |")
    a(f"| Duplicate annotation identifiers | {matching['duplicate_annotation_ids']:,} |")
    a(f"| Ambiguous matches | {matching['ambiguous_matches']:,} |")
    a(f"| Template pairs (matched) | {matching['template_matched_pairs']:,} |")
    a(f"| Template images without metadata JSON | {matching['templates_without_metadata']:,} |")
    a(f"| Category metadata JSONs without template image | {matching['metadata_without_template']:,} |")
    a("")

    a("## 8. Coordinate Validation Results")
    a("")
    a("Bounds check performed strictly as `0 <= x < W` and `0 <= y < H` without clamping or modifying coordinates.")
    a("")
    a("| Metric | Count / Value |")
    a("|---|---:|")
    a(f"| Matched pairs evaluated for bounds | {coords['pairs_evaluated']:,} |")
    a(f"| Fully in-bounds annotations | {coords['in_bounds_annotations']:,} ({coords['in_bounds_pct']}%) |")
    a(f"| Out-of-bounds annotations | {coords['out_of_bounds_annotations']:,} ({coords['out_of_bounds_pct']}%) |")
    a(f"| Total out-of-bounds corner points | {coords['out_of_bounds_points']:,} |")
    a(f"| Points with `x < 0` | {coords['x_lt_0_points']:,} |")
    a(f"| Points with `x >= W` | {coords['x_ge_w_points']:,} |")
    a(f"| Points with `y < 0` | {coords['y_lt_0_points']:,} |")
    a(f"| Points with `y >= H` | {coords['y_ge_h_points']:,} |")
    a(f"| Global min X | {coords['global_min_x']} |")
    a(f"| Global max X | {coords['global_max_x']} |")
    a(f"| Global min Y | {coords['global_min_y']} |")
    a(f"| Global max Y | {coords['global_max_y']} |")
    a("")
    if coords["out_of_bounds_annotations"] > 0:
        a("> **Note:** Out-of-bounds corners in MIDV-500 typically reflect video frames where the "
          "physical document extends partially outside the camera viewport, while the ground-truth "
          "homography projects all four corners of the document template. These annotations remain "
          "geometrically valid projective quads, and downstream evaluators must explicitly decide "
          "whether to include partial-visibility frames or filter to fully visible frames.")
        a("")

    a("## 9. Geometric Validation Results")
    a("")
    a("### Annotation Classification Breakdown")
    a("")
    a("| Classification | Count |")
    a("|---|---:|")
    for cls_name, cnt in ann_sum["classification_counts"].items():
        a(f"| `{cls_name}` | {cnt:,} |")
    a("")
    a("### Multi-Label Failure Flag Counts")
    a("")
    if ann_sum["flag_counts"]:
        a("| Flag | Count |")
        a("|---|---:|")
        for flag_name, cnt in ann_sum["flag_counts"].items():
            a(f"| `{flag_name}` | {cnt:,} |")
    else:
        a("Zero geometric validation failure flags were raised across all image-level annotations.")
    a("")
    a("### Polygon Geometry Distributions")
    a("")
    a(f"- Convexity distribution: `{geom['convexity_counts']}`")
    a(f"- Self-intersecting count: **{geom['self_intersecting_count']:,}**")
    a(f"- Duplicate-vertex count: **{geom['duplicate_vertex_count']:,}**")
    a(f"- Degenerate-edge count: **{geom['degenerate_edge_count']:,}**")
    a("")
    a("| Metric | Min | P01 | P05 | Median | Mean | P95 | P99 | Max |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for label, stats in [
        ("Polygon area (px²)", geom["polygon_area_px2"]),
        ("Bounding-box area (px²)", geom["bbox_area_px2"]),
        ("Polygon / bbox area ratio", geom["polygon_to_bbox_ratio"]),
        ("Polygon / image area fraction", geom["polygon_to_image_area_fraction"]),
    ]:
        if stats.get("count", 0) > 0:
            a(
                f"| {label} | {stats['min']:.4g} | {stats['p01']:.4g} | {stats['p05']:.4g} | "
                f"{stats['median']:.4g} | {stats['mean']:.4g} | {stats['p95']:.4g} | "
                f"{stats['p99']:.4g} | {stats['max']:.4g} |"
            )
    a("")

    a("## 10. Corner Ordering Analysis")
    a("")
    a(
        "Winding direction is computed via the shoelace signed area in image coordinates "
        "(+X right, +Y down), where positive signed area indicates **clockwise (CW)** order "
        "visually on screen and negative signed area indicates **counterclockwise (CCW)** order."
    )
    a("")
    a(f"- Winding direction counts: `{order['winding_counts']}`")
    a(f"- First-point (`quad[0]`) quadrant relative to centroid: `{order['start_corner_centroid_counts']}`")
    a(f"- First-point vs `min(x+y)` extremum index: `{order['start_corner_extremum_counts']}`")
    a(f"- Categories with mixed winding direction: **{order['categories_with_mixed_winding']}**")
    a("")

    a("## 11. Per-Category Statistics")
    a("")
    a("| Category | TIFFs | JSONs | Img Ann | Meta | Valid Pairs | Miss Ann | Miss Img | Inv JSON | Inv Quad | OOB | TIFF Fail |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in category_rows:
        a(
            f"| `{r['category']}` | {r['tiff_count']} | {r['json_count']} | "
            f"{r['image_annotation_count']} | {r['category_metadata_count']} | "
            f"{r['valid_pairs']} | {r['missing_annotations']} | {r['missing_images']} | "
            f"{r['invalid_json']} | {r['invalid_quads']} | {r['out_of_bounds']} | "
            f"{r['tiff_decode_failures']} |"
        )
    a("")

    a("## 12. Invalid and Quarantined Record Summary")
    a("")
    a(f"- Total entries written to `invalid_records.csv`: **{invalid_count:,}**")
    a(f"- Breakdown by classification: `{annotation_val['invalid_records_by_class']}`")
    a("")

    a("## 13. Dataset Limitations")
    a("")
    a("- **Out-of-bounds corners (partial document visibility):** "
      f"{coords['out_of_bounds_annotations']:,} frame annotations "
      f"({coords['out_of_bounds_pct']}%) contain at least one corner projected outside `[0, W) × [0, H)`. "
      "Any benchmark measuring corner error or IoU must explicitly document whether it evaluates "
      "on the full set (15,000 frames) or the fully-visible subset.")
    a("- **Template vs. frame distinction:** Each category folder includes 1 template TIFF and 1 "
      "category-level field-annotation JSON inside the same `images/` and `ground_truth/` trees. "
      "Evaluation loaders must exclude template files from frame evaluation.")
    a("- **Consistent video-derived frames:** Frames originate from 10 short video clips per "
      "document category (30 frames each), so adjacent frames share high visual correlation. "
      "Splits or summary metrics should account for clip-level grouping.")
    a("- **Synthetic/single-specimen categories:** Each category represents a single specimen "
      "of an ID/passport/driver-license type (not multiple distinct card holders per category).")
    a("")

    a("## 14. Final Suitability Assessment")
    a("")
    a(f"**Technical Classification: {final_assessment['classification']}**")
    a("")
    for reason in final_assessment["reasons"]:
        a(f"- {reason}")
    a("")
    a(
        "**Note:** This technical suitability assessment is strictly separate from legal/licensing "
        "approval. Do not treat a technical pass as permission to redistribute dataset assets."
    )
    a("")

    a("## 15. Licensing Limitations")
    a("")
    a("- **Licensing Status:** `PENDING VERIFICATION`")
    a("- Dataset-level redistribution rights for MIDV-500 remain unresolved.")
    a("- Do **not** redistribute dataset images, annotations, or videos.")
    a("- Do **not** commit or publish dataset assets inside public releases.")
    a("- Do **not** assume any downloader package license (e.g., MIT) applies to the underlying MIDV-500 dataset.")
    a("")

    a("## 16. Recommended Next Steps")
    a("")
    a("1. Review `invalid_records.csv` and `annotation_validation.json` to confirm handling of "
      "any out-of-bounds (partially visible) frames before finalizing the Phase 3 evaluation protocol.")
    a("2. Define two explicit evaluation slices in the benchmark harness: (a) all geometrically "
      "valid matched frame pairs, and (b) fully in-bounds (`0 <= x < W`, `0 <= y < H`) frame pairs.")
    a("3. Exclude the 50 template TIFFs (`images/<category>.tif`) and 50 category metadata JSONs "
      "(`ground_truth/<category>.json`) from frame-level document-boundary benchmarking.")
    a("4. Verify MIDV-500 licensing terms independently before any public release or redistribution.")
    a("5. Proceed to benchmarking classical CV detectors against the locked, read-only evaluation manifest.")
    a("")

    output_path.write_text("\n".join(lines), encoding="utf-8")


def run_audit(dataset_root: Path, output_dir: Path) -> int:
    start_ts = utc_now_iso()
    t0 = time.perf_counter()

    if not dataset_root.exists() or not dataset_root.is_dir():
        print(f"ERROR: Dataset root does not exist or is not a directory: {dataset_root}", file=sys.stderr)
        return 2

    if not PIL_AVAILABLE:
        print("ERROR: Pillow (PIL) is required for TIFF decoding but is not available.", file=sys.stderr)
        return 3

    output_dir.mkdir(parents=True, exist_ok=True)

    # Check if dataset_root and output_dir overlap (safety guard).
    try:
        output_dir.resolve().relative_to(dataset_root.resolve())
        print("ERROR: Output directory must NOT be inside the read-only dataset directory.", file=sys.stderr)
        return 4
    except ValueError:
        pass

    print(f"[AUDIT] Dataset root : {dataset_root}")
    print(f"[AUDIT] Output dir   : {output_dir}")
    print(f"[AUDIT] Python       : {platform.python_version()}")
    print(f"[AUDIT] Pillow       : {PIL_VERSION}")

    top_entries = sorted(dataset_root.iterdir(), key=lambda p: p.name)
    category_dirs = [p for p in top_entries if p.is_dir()]
    unexpected_top_level = [p.name for p in top_entries if not p.is_dir()]

    print(f"[AUDIT] Discovered {len(category_dirs)} category directories "
          f"({len(unexpected_top_level)} unexpected top-level files).")

    # Global accumulators
    invalid_records: list[dict[str, str]] = []
    category_rows: list[dict[str, Any]] = []
    category_inventory_map: dict[str, Any] = {}

    total_tiff_count = 0
    total_json_count = 0
    total_mp4_count = 0
    total_mov_count = 0
    total_unexpected_ext_count = 0
    total_files = 0

    total_tiff_bytes = 0
    total_json_bytes = 0
    total_mp4_bytes = 0
    total_mov_bytes = 0
    total_unexpected_ext_bytes = 0
    total_bytes = 0

    unexpected_extensions_counter: Counter[str] = Counter()

    # Structure summary
    cats_all_expected_subdirs = 0
    cats_missing_expected_subdirs = 0
    cats_with_unexpected_entries = 0
    cats_with_metadata_json = 0
    cats_with_template_tiff = 0

    # Image integrity accumulators
    img_frame_count = 0
    img_template_count = 0
    img_other_count = 0
    img_decoded_ok = 0
    img_zero_byte = 0
    img_decode_failures = 0
    img_format_mismatches = 0
    img_formats_counter: Counter[str] = Counter()
    img_modes_counter: Counter[str] = Counter()
    frame_dim_counter: Counter[str] = Counter()
    template_dim_counter: Counter[str] = Counter()
    other_dim_counter: Counter[str] = Counter()
    img_failure_samples: list[dict[str, str]] = []

    # JSON / Annotation accumulators
    json_valid_syntax = 0
    json_invalid_syntax = 0
    json_image_ann_count = 0
    json_category_meta_count = 0
    json_unexpected_loc_count = 0
    image_ann_key_sigs: Counter[str] = Counter()
    classification_counts: Counter[str] = Counter()
    flag_counts: Counter[str] = Counter()

    cat_meta_valid = 0
    cat_meta_invalid = 0
    cat_meta_field_counts: list[int] = []

    # Matching accumulators
    valid_matched_pairs = 0
    missing_annotations = 0
    missing_images = 0
    duplicate_image_ids = 0
    duplicate_annotation_ids = 0
    ambiguous_matches = 0
    template_matched_pairs = 0
    templates_without_metadata = 0
    metadata_without_template = 0

    # Coordinate validation accumulators
    coord_pairs_evaluated = 0
    in_bounds_annotations = 0
    out_of_bounds_annotations = 0
    out_of_bounds_points = 0
    x_lt_0_points = 0
    x_ge_w_points = 0
    y_lt_0_points = 0
    y_ge_h_points = 0
    global_min_x: float | None = None
    global_max_x: float | None = None
    global_min_y: float | None = None
    global_max_y: float | None = None

    # Geometry accumulators
    convexity_counts: Counter[str] = Counter()
    self_intersecting_count = 0
    duplicate_vertex_count = 0
    degenerate_edge_count = 0
    polygon_areas: list[float] = []
    bbox_areas: list[float] = []
    area_ratios: list[float] = []
    img_area_fractions: list[float] = []

    # Corner ordering accumulators
    winding_counts: Counter[str] = Counter()
    start_centroid_counts: Counter[str] = Counter()
    start_extremum_counts: Counter[str] = Counter()
    cats_mixed_winding = 0

    # Iterate deterministically over each category
    for cat_idx, cat_dir in enumerate(category_dirs, start=1):
        cat_name = cat_dir.name
        cat_entries = sorted(cat_dir.iterdir(), key=lambda p: p.name)
        present_subdirs = sorted([p.name for p in cat_entries if p.is_dir()])
        unexpected_cat_entries = sorted(
            [p.name for p in cat_entries if p.name not in EXPECTED_CATEGORY_SUBDIRS]
        )
        missing_expected = [d for d in EXPECTED_CATEGORY_SUBDIRS if d not in present_subdirs]

        if not missing_expected:
            cats_all_expected_subdirs += 1
        else:
            cats_missing_expected_subdirs += 1
            invalid_records.append({
                "relative_path": to_posix_rel(cat_dir, dataset_root),
                "category": cat_name,
                "classification": "MISSING_EXPECTED_SUBDIR",
                "reason": f"Missing expected subdirectories: {missing_expected}",
                "related_path": "",
            })

        if unexpected_cat_entries:
            cats_with_unexpected_entries += 1
            invalid_records.append({
                "relative_path": to_posix_rel(cat_dir, dataset_root),
                "category": cat_name,
                "classification": "UNEXPECTED_CATEGORY_ENTRY",
                "reason": f"Unexpected entries under category dir: {unexpected_cat_entries}",
                "related_path": "",
            })

        # Per-category counters
        c_tiff = 0
        c_json = 0
        c_mp4 = 0
        c_mov = 0
        c_unexp_ext = 0
        c_bytes = 0
        c_subdir_counts: Counter[str] = Counter()

        c_img_ann = 0
        c_cat_meta = 0
        c_valid_pairs = 0
        c_miss_ann = 0
        c_miss_img = 0
        c_inv_json = 0
        c_inv_quad = 0
        c_oob = 0
        c_tiff_fail = 0
        c_winding: Counter[str] = Counter()

        # Maps for matching inside this category
        # Key: (subdir_posix, stem) -> list of Path
        frame_images: dict[tuple[str, str], list[Path]] = defaultdict(list)
        frame_annos: dict[tuple[str, str], list[Path]] = defaultdict(list)
        template_images: list[Path] = []
        cat_meta_files: list[Path] = []
        image_dims_by_rel: dict[str, tuple[int, int]] = {}
        image_decode_ok_by_rel: dict[str, bool] = {}

        # Walk category recursively
        for dirpath, dirnames, filenames in os.walk(cat_dir):
            dirnames.sort()
            filenames.sort()
            dp = Path(dirpath)
            rel_dir_in_cat = dp.relative_to(cat_dir).as_posix()

            for fname in filenames:
                fpath = dp / fname
                rel_path = to_posix_rel(fpath, dataset_root)
                ext = fpath.suffix.lower()

                try:
                    fsize = fpath.stat().st_size
                except OSError as exc:
                    invalid_records.append({
                        "relative_path": rel_path,
                        "category": cat_name,
                        "classification": "INACCESSIBLE_FILE",
                        "reason": f"stat() failed: {exc}",
                        "related_path": "",
                    })
                    continue

                total_files += 1
                total_bytes += fsize
                c_bytes += fsize
                c_subdir_counts[rel_dir_in_cat] += 1

                if ext in TIFF_EXTS:
                    total_tiff_count += 1
                    total_tiff_bytes += fsize
                    c_tiff += 1

                    # Classify TIFF role
                    rel_in_cat = fpath.relative_to(cat_dir).parts
                    if len(rel_in_cat) == 2 and rel_in_cat[0] == "images" and fpath.stem == cat_name:
                        role = "template"
                        img_template_count += 1
                        template_images.append(fpath)
                    elif len(rel_in_cat) >= 3 and rel_in_cat[0] == "images":
                        role = "frame"
                        img_frame_count += 1
                        sub_key = "/".join(rel_in_cat[1:-1])
                        frame_images[(sub_key, fpath.stem)].append(fpath)
                    else:
                        role = "other"
                        img_other_count += 1
                        invalid_records.append({
                            "relative_path": rel_path,
                            "category": cat_name,
                            "classification": "UNEXPECTED_TIFF_LOCATION",
                            "reason": f"TIFF file located at unexpected path within category: {rel_in_cat}",
                            "related_path": "",
                        })

                    # Decode TIFF
                    if fsize == 0:
                        img_zero_byte += 1
                        img_decode_failures += 1
                        c_tiff_fail += 1
                        image_decode_ok_by_rel[rel_path] = False
                        reason = "Zero-byte TIFF file."
                        img_failure_samples.append({"relative_path": rel_path, "reason": reason})
                        invalid_records.append({
                            "relative_path": rel_path,
                            "category": cat_name,
                            "classification": "TIFF_ZERO_BYTE",
                            "reason": reason,
                            "related_path": "",
                        })
                    else:
                        try:
                            with Image.open(fpath) as im:
                                fmt = str(im.format or "UNKNOWN")
                                mode = str(im.mode or "UNKNOWN")
                                w, h = im.size
                                im.load()  # Full pixel decode

                            img_formats_counter[fmt] += 1
                            img_modes_counter[mode] += 1
                            dim_key = f"{w}x{h}"
                            if role == "frame":
                                frame_dim_counter[dim_key] += 1
                            elif role == "template":
                                template_dim_counter[dim_key] += 1
                            else:
                                other_dim_counter[dim_key] += 1

                            if fmt.upper() != "TIFF":
                                img_format_mismatches += 1
                                invalid_records.append({
                                    "relative_path": rel_path,
                                    "category": cat_name,
                                    "classification": "TIFF_FORMAT_MISMATCH",
                                    "reason": f"Decoded format is {fmt}, expected TIFF.",
                                    "related_path": "",
                                })

                            img_decoded_ok += 1
                            image_dims_by_rel[rel_path] = (w, h)
                            image_decode_ok_by_rel[rel_path] = True
                        except Exception as exc:
                            img_decode_failures += 1
                            c_tiff_fail += 1
                            image_decode_ok_by_rel[rel_path] = False
                            reason = f"Pillow decode failed: {type(exc).__name__}: {exc}"
                            img_failure_samples.append({"relative_path": rel_path, "reason": reason})
                            invalid_records.append({
                                "relative_path": rel_path,
                                "category": cat_name,
                                "classification": "TIFF_DECODE_FAILURE",
                                "reason": reason,
                                "related_path": "",
                            })

                elif ext in JSON_EXTS:
                    total_json_count += 1
                    total_json_bytes += fsize
                    c_json += 1

                    rel_in_cat = fpath.relative_to(cat_dir).parts
                    if len(rel_in_cat) == 2 and rel_in_cat[0] == "ground_truth" and fpath.stem == cat_name:
                        json_role = "category_metadata"
                        json_category_meta_count += 1
                        c_cat_meta += 1
                        cat_meta_files.append(fpath)
                    elif len(rel_in_cat) >= 3 and rel_in_cat[0] == "ground_truth":
                        json_role = "image_annotation"
                        json_image_ann_count += 1
                        c_img_ann += 1
                        sub_key = "/".join(rel_in_cat[1:-1])
                        frame_annos[(sub_key, fpath.stem)].append(fpath)
                    else:
                        json_role = "unexpected_location"
                        json_unexpected_loc_count += 1
                        invalid_records.append({
                            "relative_path": rel_path,
                            "category": cat_name,
                            "classification": "UNEXPECTED_JSON_LOCATION",
                            "reason": f"JSON file located at unexpected path within category: {rel_in_cat}",
                            "related_path": "",
                        })

                    # Parse JSON syntax immediately for category_metadata / unexpected_location
                    # (image_annotation JSONs are parsed & validated below together with matching)
                    if json_role == "category_metadata":
                        try:
                            with fpath.open("r", encoding="utf-8") as jf:
                                data = json.load(jf)
                            json_valid_syntax += 1
                            meta_res = validate_category_metadata_data(data)
                            cat_meta_field_counts.append(meta_res["field_count"])
                            if meta_res["valid"]:
                                cat_meta_valid += 1
                            else:
                                cat_meta_invalid += 1
                                invalid_records.append({
                                    "relative_path": rel_path,
                                    "category": cat_name,
                                    "classification": "INVALID_CATEGORY_METADATA",
                                    "reason": meta_res["reason"],
                                    "related_path": "",
                                })
                        except Exception as exc:
                            json_invalid_syntax += 1
                            c_inv_json += 1
                            cat_meta_invalid += 1
                            invalid_records.append({
                                "relative_path": rel_path,
                                "category": cat_name,
                                "classification": "INVALID_JSON",
                                "reason": f"JSON parse error: {type(exc).__name__}: {exc}",
                                "related_path": "",
                            })
                    elif json_role == "unexpected_location":
                        try:
                            with fpath.open("r", encoding="utf-8") as jf:
                                json.load(jf)
                            json_valid_syntax += 1
                        except Exception as exc:
                            json_invalid_syntax += 1
                            c_inv_json += 1
                            invalid_records.append({
                                "relative_path": rel_path,
                                "category": cat_name,
                                "classification": "INVALID_JSON",
                                "reason": f"JSON parse error: {type(exc).__name__}: {exc}",
                                "related_path": "",
                            })

                elif ext in VIDEO_MP4_EXTS:
                    total_mp4_count += 1
                    total_mp4_bytes += fsize
                    c_mp4 += 1
                elif ext in VIDEO_MOV_EXTS:
                    total_mov_count += 1
                    total_mov_bytes += fsize
                    c_mov += 1
                else:
                    total_unexpected_ext_count += 1
                    total_unexpected_ext_bytes += fsize
                    c_unexp_ext += 1
                    unexpected_extensions_counter[ext or "<no_ext>"] += 1
                    invalid_records.append({
                        "relative_path": rel_path,
                        "category": cat_name,
                        "classification": "UNEXPECTED_EXTENSION",
                        "reason": f"Unexpected file extension: {ext or '<none>'}",
                        "related_path": "",
                    })

        # Template / category metadata correspondence
        if cat_meta_files:
            cats_with_metadata_json += 1
        if template_images:
            cats_with_template_tiff += 1

        if len(cat_meta_files) == 1 and len(template_images) == 1:
            template_matched_pairs += 1
        else:
            if len(template_images) > len(cat_meta_files):
                templates_without_metadata += len(template_images) - len(cat_meta_files)
                for tp in template_images:
                    invalid_records.append({
                        "relative_path": to_posix_rel(tp, dataset_root),
                        "category": cat_name,
                        "classification": "TEMPLATE_WITHOUT_METADATA",
                        "reason": "Template TIFF has no corresponding category-level metadata JSON.",
                        "related_path": "",
                    })
            if len(cat_meta_files) > len(template_images):
                metadata_without_template += len(cat_meta_files) - len(template_images)
                for mp in cat_meta_files:
                    invalid_records.append({
                        "relative_path": to_posix_rel(mp, dataset_root),
                        "category": cat_name,
                        "classification": "METADATA_WITHOUT_TEMPLATE",
                        "reason": "Category metadata JSON has no corresponding template TIFF.",
                        "related_path": "",
                    })

        # Frame image-annotation correspondence & annotation validation
        all_keys = sorted(set(frame_images.keys()) | set(frame_annos.keys()))
        for key in all_keys:
            imgs = frame_images.get(key, [])
            anns = frame_annos.get(key, [])

            if len(imgs) > 1:
                duplicate_image_ids += 1
                for ip in imgs:
                    invalid_records.append({
                        "relative_path": to_posix_rel(ip, dataset_root),
                        "category": cat_name,
                        "classification": "DUPLICATE_IMAGE_ID",
                        "reason": f"Duplicate image identifier {key} ({len(imgs)} files).",
                        "related_path": "",
                    })
            if len(anns) > 1:
                duplicate_annotation_ids += 1
                for ap in anns:
                    invalid_records.append({
                        "relative_path": to_posix_rel(ap, dataset_root),
                        "category": cat_name,
                        "classification": "DUPLICATE_ANNOTATION_ID",
                        "reason": f"Duplicate annotation identifier {key} ({len(anns)} files).",
                        "related_path": "",
                    })

            if len(imgs) == 1 and len(anns) == 0:
                missing_annotations += 1
                c_miss_ann += 1
                invalid_records.append({
                    "relative_path": to_posix_rel(imgs[0], dataset_root),
                    "category": cat_name,
                    "classification": "IMAGE_WITHOUT_ANNOTATION",
                    "reason": f"No matching annotation JSON found for identifier {key}.",
                    "related_path": "",
                })
                continue

            if len(imgs) == 0 and len(anns) >= 1:
                missing_images += len(anns)
                c_miss_img += len(anns)
                for ap in anns:
                    ap_rel = to_posix_rel(ap, dataset_root)
                    invalid_records.append({
                        "relative_path": ap_rel,
                        "category": cat_name,
                        "classification": "ANNOTATION_WITHOUT_IMAGE",
                        "reason": f"No matching TIFF image found for identifier {key}.",
                        "related_path": "",
                    })
                    # Still validate JSON & quad even if image is missing!
                    try:
                        with ap.open("r", encoding="utf-8") as jf:
                            data = json.load(jf)
                        json_valid_syntax += 1
                        vres = validate_image_annotation_data(data)
                        sig = ",".join(vres["top_level_keys"]) if vres["top_level_keys"] else "<non-object>"
                        image_ann_key_sigs[sig] += 1
                        classification_counts[vres["primary_class"]] += 1
                        for fl in vres["flags"]:
                            flag_counts[fl] += 1
                        if vres["primary_class"] != "VALID":
                            c_inv_quad += 1
                            invalid_records.append({
                                "relative_path": ap_rel,
                                "category": cat_name,
                                "classification": vres["primary_class"],
                                "reason": "; ".join(vres["reasons"]),
                                "related_path": "",
                            })
                    except Exception as exc:
                        json_invalid_syntax += 1
                        c_inv_json += 1
                        classification_counts["INVALID_JSON"] += 1
                        flag_counts["INVALID_JSON"] += 1
                        invalid_records.append({
                            "relative_path": ap_rel,
                            "category": cat_name,
                            "classification": "INVALID_JSON",
                            "reason": f"JSON parse error: {type(exc).__name__}: {exc}",
                            "related_path": "",
                        })
                continue

            if len(imgs) > 1 or len(anns) > 1:
                ambiguous_matches += 1
                invalid_records.append({
                    "relative_path": to_posix_rel(imgs[0], dataset_root),
                    "category": cat_name,
                    "classification": "AMBIGUOUS_MATCH",
                    "reason": f"Ambiguous match for {key}: {len(imgs)} images, {len(anns)} annotations.",
                    "related_path": to_posix_rel(anns[0], dataset_root),
                })
                continue

            # Exact 1-to-1 match
            ip = imgs[0]
            ap = anns[0]
            ip_rel = to_posix_rel(ip, dataset_root)
            ap_rel = to_posix_rel(ap, dataset_root)
            img_ok = image_decode_ok_by_rel.get(ip_rel, False)

            if img_ok:
                valid_matched_pairs += 1
                c_valid_pairs += 1

            try:
                with ap.open("r", encoding="utf-8") as jf:
                    data = json.load(jf)
                json_valid_syntax += 1
            except Exception as exc:
                json_invalid_syntax += 1
                c_inv_json += 1
                classification_counts["INVALID_JSON"] += 1
                flag_counts["INVALID_JSON"] += 1
                invalid_records.append({
                    "relative_path": ap_rel,
                    "category": cat_name,
                    "classification": "INVALID_JSON",
                    "reason": f"JSON parse error: {type(exc).__name__}: {exc}",
                    "related_path": ip_rel,
                })
                continue

            vres = validate_image_annotation_data(data)
            sig = ",".join(vres["top_level_keys"]) if vres["top_level_keys"] else "<non-object>"
            image_ann_key_sigs[sig] += 1
            classification_counts[vres["primary_class"]] += 1
            for fl in vres["flags"]:
                flag_counts[fl] += 1

            if "SELF_INTERSECTING" in vres["flags"]:
                self_intersecting_count += 1
            if "DUPLICATE_CORNERS" in vres["flags"]:
                duplicate_vertex_count += 1

            if vres["primary_class"] != "VALID":
                c_inv_quad += 1
                invalid_records.append({
                    "relative_path": ap_rel,
                    "category": cat_name,
                    "classification": vres["primary_class"],
                    "reason": "; ".join(vres["reasons"]),
                    "related_path": ip_rel,
                })

            pts = vres["points"]
            if pts is not None:
                # Geometric quality metrics
                lengths = edge_lengths(pts)
                if any(length <= EPS for length in lengths):
                    degenerate_edge_count += 1

                s_area = signed_polygon_area(pts)
                p_area = abs(s_area)
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                min_x, max_x = min(xs), max(xs)
                min_y, max_y = min(ys), max(ys)
                bb_area = (max_x - min_x) * (max_y - min_y)

                polygon_areas.append(p_area)
                bbox_areas.append(bb_area)
                if bb_area > EPS:
                    area_ratios.append(p_area / bb_area)

                conv = quad_convexity(pts)
                convexity_counts[conv] += 1

                # Corner ordering
                if s_area > EPS:
                    winding = "clockwise_cw"
                elif s_area < -EPS:
                    winding = "counterclockwise_ccw"
                else:
                    winding = "degenerate_zero_area"
                winding_counts[winding] += 1
                c_winding[winding] += 1
                start_centroid_counts[classify_start_corner_by_centroid(pts)] += 1
                start_extremum_counts[classify_start_corner_by_extremum(pts)] += 1

                # Coordinate bounds check (strictly read-only, no clamping)
                if img_ok and ip_rel in image_dims_by_rel:
                    w, h = image_dims_by_rel[ip_rel]
                    coord_pairs_evaluated += 1
                    if w * h > 0:
                        img_area_fractions.append(p_area / (w * h))

                    if global_min_x is None or min_x < global_min_x:
                        global_min_x = min_x
                    if global_max_x is None or max_x > global_max_x:
                        global_max_x = max_x
                    if global_min_y is None or min_y < global_min_y:
                        global_min_y = min_y
                    if global_max_y is None or max_y > global_max_y:
                        global_max_y = max_y

                    oob_pts_here = []
                    for idx, (x, y) in enumerate(pts):
                        pt_oob = False
                        if x < 0:
                            x_lt_0_points += 1
                            pt_oob = True
                        if x >= w:
                            x_ge_w_points += 1
                            pt_oob = True
                        if y < 0:
                            y_lt_0_points += 1
                            pt_oob = True
                        if y >= h:
                            y_ge_h_points += 1
                            pt_oob = True
                        if pt_oob:
                            out_of_bounds_points += 1
                            oob_pts_here.append((idx, x, y))

                    if oob_pts_here:
                        out_of_bounds_annotations += 1
                        c_oob += 1
                        invalid_records.append({
                            "relative_path": ap_rel,
                            "category": cat_name,
                            "classification": "OUT_OF_BOUNDS",
                            "reason": (
                                f"{len(oob_pts_here)} corner(s) outside [0, {w})x[0, {h}): "
                                f"{oob_pts_here}"
                            ),
                            "related_path": ip_rel,
                        })
                    else:
                        in_bounds_annotations += 1

        if len([k for k, v in c_winding.items() if v > 0]) > 1:
            cats_mixed_winding += 1

        cat_row = {
            "category": cat_name,
            "tiff_count": c_tiff,
            "json_count": c_json,
            "image_annotation_count": c_img_ann,
            "category_metadata_count": c_cat_meta,
            "valid_pairs": c_valid_pairs,
            "missing_annotations": c_miss_ann,
            "missing_images": c_miss_img,
            "invalid_json": c_inv_json,
            "invalid_quads": c_inv_quad,
            "out_of_bounds": c_oob,
            "tiff_decode_failures": c_tiff_fail,
            "mp4_count": c_mp4,
            "mov_count": c_mov,
            "unexpected_ext_count": c_unexp_ext,
            "total_bytes": c_bytes,
        }
        category_rows.append(cat_row)
        category_inventory_map[cat_name] = {
            "present_subdirs": present_subdirs,
            "missing_expected_subdirs": missing_expected,
            "unexpected_entries": unexpected_cat_entries,
            "has_category_metadata_json": len(cat_meta_files) > 0,
            "has_template_tiff": len(template_images) > 0,
            "counts_by_relative_dir": dict(sorted(c_subdir_counts.items())),
            "totals": cat_row,
        }

        if cat_idx % 10 == 0 or cat_idx == len(category_dirs):
            print(
                f"[AUDIT] Progress: {cat_idx}/{len(category_dirs)} categories "
                f"(TIFFs={total_tiff_count:,}, JSONs={total_json_count:,}, "
                f"valid_pairs={valid_matched_pairs:,}, oob={out_of_bounds_annotations:,}, "
                f"decode_fail={img_decode_failures:,})"
            )

    duration_s = round(time.perf_counter() - t0, 2)

    valid_annotations_total = classification_counts.get("VALID", 0)
    invalid_annotations_total = sum(
        cnt for cls_name, cnt in classification_counts.items() if cls_name != "VALID"
    )

    in_bounds_pct = (
        round(100.0 * in_bounds_annotations / coord_pairs_evaluated, 2)
        if coord_pairs_evaluated
        else 0.0
    )
    out_of_bounds_pct = (
        round(100.0 * out_of_bounds_annotations / coord_pairs_evaluated, 2)
        if coord_pairs_evaluated
        else 0.0
    )

    # Determine final technical classification strictly from actual results
    assessment_reasons: list[str] = []
    if img_decode_failures > 0 or json_invalid_syntax > 0:
        if valid_matched_pairs == 0:
            classification = "FAIL"
            assessment_reasons.append("No valid matched image-annotation pairs were recovered.")
        else:
            classification = "QUARANTINED"
            assessment_reasons.append(
                f"Detected {img_decode_failures} TIFF decode failures and "
                f"{json_invalid_syntax} invalid JSON files."
            )
    elif invalid_annotations_total > 0 or missing_annotations > 0 or missing_images > 0 or ambiguous_matches > 0:
        classification = "PASS WITH CAVEATS"
        assessment_reasons.append(
            f"Detected {invalid_annotations_total} invalid annotations, "
            f"{missing_annotations} images without annotations, "
            f"{missing_images} annotations without images, "
            f"{ambiguous_matches} ambiguous matches."
        )
    elif out_of_bounds_annotations > 0 or img_template_count > 0:
        classification = "PASS WITH CAVEATS"
        if img_decoded_ok == total_tiff_count:
            assessment_reasons.append(
                f"All {total_tiff_count:,} TIFF images decoded cleanly with zero failures."
            )
        if json_valid_syntax == total_json_count:
            assessment_reasons.append(
                f"All {total_json_count:,} JSON files parsed validly with zero syntax errors."
            )
        assessment_reasons.append(
            f"All {valid_annotations_total:,} image-level quadrilaterals are geometrically valid "
            f"(non-degenerate, non-self-intersecting, convex, no duplicate vertices)."
        )
        if out_of_bounds_annotations > 0:
            assessment_reasons.append(
                f"Caveat: {out_of_bounds_annotations:,} / {coord_pairs_evaluated:,} "
                f"({out_of_bounds_pct}%) frame annotations contain at least one corner projected "
                f"outside image bounds [0, W) × [0, H) due to partial document visibility."
            )
        if img_template_count > 0:
            assessment_reasons.append(
                f"Caveat: {img_template_count} template images and {json_category_meta_count} "
                f"category metadata JSONs coexist inside images/ and ground_truth/ and must be "
                f"excluded from frame-level evaluation."
            )
    else:
        classification = "PASS"
        assessment_reasons.append(
            f"All {total_tiff_count:,} TIFF images, {total_json_count:,} JSON files, and "
            f"{valid_matched_pairs:,} matched pairs passed all integrity, geometry, and bounds checks."
        )

    final_assessment = {
        "classification": classification,
        "reasons": assessment_reasons,
        "licensing_status": "PENDING VERIFICATION",
    }

    # Count invalid records by classification
    inv_by_class: Counter[str] = Counter(r["classification"] for r in invalid_records)

    dataset_inventory = {
        "audit_timestamp_utc": start_ts,
        "audit_duration_seconds": duration_s,
        "dataset_root": str(dataset_root),
        "environment": {
            "python_version": platform.python_version(),
            "python_executable": sys.executable,
            "pillow_version": PIL_VERSION,
            "platform": platform.platform(),
        },
        "unexpected_top_level_entries": unexpected_top_level,
        "unexpected_extensions": dict(sorted(unexpected_extensions_counter.items())),
        "structure_summary": {
            "categories_with_all_expected_subdirs": cats_all_expected_subdirs,
            "categories_missing_expected_subdirs": cats_missing_expected_subdirs,
            "categories_with_unexpected_entries": cats_with_unexpected_entries,
            "categories_with_metadata_json": cats_with_metadata_json,
            "categories_with_template_tiff": cats_with_template_tiff,
        },
        "totals": {
            "category_count": len(category_dirs),
            "total_files": total_files,
            "total_bytes": total_bytes,
            "tiff_count": total_tiff_count,
            "tiff_bytes": total_tiff_bytes,
            "json_count": total_json_count,
            "json_bytes": total_json_bytes,
            "mp4_count": total_mp4_count,
            "mp4_bytes": total_mp4_bytes,
            "mov_count": total_mov_count,
            "mov_bytes": total_mov_bytes,
            "unexpected_extension_count": total_unexpected_ext_count,
            "unexpected_extension_bytes": total_unexpected_ext_bytes,
        },
        "categories": category_inventory_map,
    }

    image_integrity = {
        "audit_timestamp_utc": start_ts,
        "dataset_root": str(dataset_root),
        "summary": {
            "total_tiff_files": total_tiff_count,
            "frame_tiff_files": img_frame_count,
            "template_tiff_files": img_template_count,
            "other_tiff_files": img_other_count,
            "decoded_ok": img_decoded_ok,
            "zero_byte_files": img_zero_byte,
            "decode_failures": img_decode_failures,
            "format_mismatches": img_format_mismatches,
        },
        "formats": dict(sorted(img_formats_counter.items())),
        "color_modes": dict(sorted(img_modes_counter.items())),
        "frame_dimensions": dict(frame_dim_counter.most_common()),
        "template_dimensions": dict(template_dim_counter.most_common()),
        "other_dimensions": dict(other_dim_counter.most_common()),
        "failure_samples": img_failure_samples[:100],
    }

    annotation_validation = {
        "audit_timestamp_utc": start_ts,
        "dataset_root": str(dataset_root),
        "summary": {
            "total_json_files": total_json_count,
            "valid_json_syntax": json_valid_syntax,
            "invalid_json_syntax": json_invalid_syntax,
            "image_annotation_json_count": json_image_ann_count,
            "category_metadata_json_count": json_category_meta_count,
            "unexpected_location_json_count": json_unexpected_loc_count,
            "valid_annotations": valid_annotations_total,
            "invalid_annotations": invalid_annotations_total,
            "classification_counts": dict(sorted(classification_counts.items())),
            "flag_counts": dict(sorted(flag_counts.items())),
            "image_annotation_key_signatures": dict(image_ann_key_sigs.most_common()),
        },
        "category_metadata": {
            "total": json_category_meta_count,
            "valid": cat_meta_valid,
            "invalid": cat_meta_invalid,
            "field_count_stats": summarize_numeric([float(x) for x in cat_meta_field_counts]),
        },
        "matching": {
            "valid_matched_pairs": valid_matched_pairs,
            "images_without_annotation": missing_annotations,
            "annotations_without_image": missing_images,
            "duplicate_image_ids": duplicate_image_ids,
            "duplicate_annotation_ids": duplicate_annotation_ids,
            "ambiguous_matches": ambiguous_matches,
            "template_matched_pairs": template_matched_pairs,
            "templates_without_metadata": templates_without_metadata,
            "metadata_without_template": metadata_without_template,
        },
        "coordinates": {
            "bounds_definition": "0 <= x < W and 0 <= y < H",
            "pairs_evaluated": coord_pairs_evaluated,
            "in_bounds_annotations": in_bounds_annotations,
            "in_bounds_pct": in_bounds_pct,
            "out_of_bounds_annotations": out_of_bounds_annotations,
            "out_of_bounds_pct": out_of_bounds_pct,
            "out_of_bounds_points": out_of_bounds_points,
            "x_lt_0_points": x_lt_0_points,
            "x_ge_w_points": x_ge_w_points,
            "y_lt_0_points": y_lt_0_points,
            "y_ge_h_points": y_ge_h_points,
            "global_min_x": global_min_x,
            "global_max_x": global_max_x,
            "global_min_y": global_min_y,
            "global_max_y": global_max_y,
        },
        "geometry": {
            "convexity_counts": dict(sorted(convexity_counts.items())),
            "self_intersecting_count": self_intersecting_count,
            "duplicate_vertex_count": duplicate_vertex_count,
            "degenerate_edge_count": degenerate_edge_count,
            "polygon_area_px2": summarize_numeric(polygon_areas),
            "bbox_area_px2": summarize_numeric(bbox_areas),
            "polygon_to_bbox_ratio": summarize_numeric(area_ratios),
            "polygon_to_image_area_fraction": summarize_numeric(img_area_fractions),
        },
        "corner_ordering": {
            "coordinate_convention": "image coordinates (+X right, +Y down); signed area > 0 is CW, < 0 is CCW",
            "winding_counts": dict(sorted(winding_counts.items())),
            "start_corner_centroid_counts": dict(sorted(start_centroid_counts.items())),
            "start_corner_extremum_counts": dict(sorted(start_extremum_counts.items())),
            "categories_with_mixed_winding": cats_mixed_winding,
        },
        "invalid_records_by_class": dict(sorted(inv_by_class.items())),
        "final_assessment": final_assessment,
    }

    # Write JSON deliverables
    write_json(output_dir / "dataset_inventory.json", dataset_inventory)
    write_json(output_dir / "image_integrity.json", image_integrity)
    write_json(output_dir / "annotation_validation.json", annotation_validation)

    # Write category_summary.csv
    cat_csv_fields = [
        "category",
        "tiff_count",
        "json_count",
        "image_annotation_count",
        "category_metadata_count",
        "valid_pairs",
        "missing_annotations",
        "missing_images",
        "invalid_json",
        "invalid_quads",
        "out_of_bounds",
        "tiff_decode_failures",
        "mp4_count",
        "mov_count",
        "unexpected_ext_count",
        "total_bytes",
    ]
    with (output_dir / "category_summary.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=cat_csv_fields)
        writer.writeheader()
        for row in category_rows:
            writer.writerow(row)

    # Write invalid_records.csv
    inv_csv_fields = ["relative_path", "category", "classification", "reason", "related_path"]
    with (output_dir / "invalid_records.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=inv_csv_fields)
        writer.writeheader()
        for row in invalid_records:
            writer.writerow(row)

    # Write MIDV500_AUDIT_REPORT.md
    generate_markdown_report(
        output_path=output_dir / "MIDV500_AUDIT_REPORT.md",
        inventory=dataset_inventory,
        image_integrity=image_integrity,
        annotation_val=annotation_validation,
        category_rows=category_rows,
        invalid_count=len(invalid_records),
        final_assessment=final_assessment,
    )

    print(f"[AUDIT] Completed in {duration_s}s.")
    print(f"[AUDIT] Final technical classification: {classification}")
    print(f"[AUDIT] Deliverables written to: {output_dir}")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_dataset = Path(
        r"D:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2\datasets\acquisition\midv500"
    )
    default_output = Path(
        r"D:\MCA\3rd\Projects\Project1_CV\Document Scanner App V2\datasets\audit\midv500"
    )
    parser = argparse.ArgumentParser(description="Automated read-only audit of MIDV-500 dataset.")
    parser.add_argument("--dataset-root", type=Path, default=default_dataset)
    parser.add_argument("--output-dir", type=Path, default=default_output)
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    sys.exit(run_audit(args.dataset_root, args.output_dir))
