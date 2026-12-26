"""Full-resolution four-point homography & perspective warp (F23, F24, F25, F28)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from app.detection.geometry import (
    CornerTuple,
    order_corners_tl_tr_br_bl,
    validate_quad_points,
)


class HomographyError(ValueError):
    """Raised when source corners cannot produce a well-conditioned homography."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class WarpResult:
    """Output of a full-resolution perspective transformation."""

    image: np.ndarray
    homography: np.ndarray
    width: int
    height: int
    ordered_corners: CornerTuple


def _hartley_normalization(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute Hartley similarity normalization for 2D float64 points.

    Centers centroid at origin and scales mean distance to sqrt(2) so
    homography solving and condition-number checks are resolution-invariant.
    """
    pts64 = np.asarray(pts, dtype=np.float64)
    mean = np.mean(pts64, axis=0)
    shifted = pts64 - mean
    dists = np.hypot(shifted[:, 0], shifted[:, 1])
    mean_dist = float(np.mean(dists))
    if not math.isfinite(mean_dist) or mean_dist < 1e-9:
        raise HomographyError(
            "singular_homography",
            "Point configuration is degenerate during coordinate normalization.",
        )
    scale = math.sqrt(2.0) / mean_dist
    t_mat = np.array(
        [
            [scale, 0.0, -scale * float(mean[0])],
            [0.0, scale, -scale * float(mean[1])],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    norm_pts = (t_mat @ np.hstack([pts64, np.ones((pts64.shape[0], 1))]).T).T[:, :2]
    return norm_pts, t_mat


def estimate_target_dimensions(
    corners: CornerTuple,
    *,
    max_pixels: int = 40_000_000,
    max_dimension: int = 12_000,
) -> tuple[int, int]:
    """Estimate output (width, height) from ordered [TL, TR, BR, BL] edges."""
    tl, tr, br, bl = corners
    width_top = math.hypot(tr[0] - tl[0], tr[1] - tl[1])
    width_bottom = math.hypot(br[0] - bl[0], br[1] - bl[1])
    height_left = math.hypot(bl[0] - tl[0], bl[1] - tl[1])
    height_right = math.hypot(br[0] - tr[0], br[1] - tr[1])

    out_w = int(round(max(width_top, width_bottom)))
    out_h = int(round(max(height_left, height_right)))
    if out_w < 2 or out_h < 2:
        raise HomographyError(
            "degenerate_output_dimensions",
            f"Computed output dimensions ({out_w}x{out_h}) are too small.",
        )

    # Guard against extreme aspect-ratio / huge target dimensions without
    # downscaling normal full-resolution scans (F28).
    scale = 1.0
    if max(out_w, out_h) > max_dimension:
        scale = min(scale, float(max_dimension) / float(max(out_w, out_h)))
    if out_w * out_h > max_pixels:
        scale = min(scale, math.sqrt(float(max_pixels) / float(out_w * out_h)))

    if scale < 1.0:
        out_w = max(2, int(math.floor(out_w * scale)))
        out_h = max(2, int(math.floor(out_h * scale)))

    return out_w, out_h


def compute_four_point_homography(
    corners: CornerTuple,
    dst_width: int,
    dst_height: int,
    *,
    max_condition_number: float = 1e6,
) -> np.ndarray:
    """Compute a validated float64 3x3 homography via normalized DLT (F25).

    Solves directly in float64 on Hartley-normalized coordinates (no float32
    downcast) and checks the condition number of the normalized matrix so
    stability validation is independent of image resolution.
    """
    src = np.array(corners, dtype=np.float64)
    dst = np.array(
        [
            [0.0, 0.0],
            [float(dst_width - 1), 0.0],
            [float(dst_width - 1), float(dst_height - 1)],
            [0.0, float(dst_height - 1)],
        ],
        dtype=np.float64,
    )

    src_norm, t_src = _hartley_normalization(src)
    dst_norm, t_dst = _hartley_normalization(dst)

    h_norm, _ = cv2.findHomography(src_norm, dst_norm, method=0)
    if h_norm is None or h_norm.shape != (3, 3) or not np.all(np.isfinite(h_norm)):
        raise HomographyError(
            "singular_homography", "Homography matrix contains non-finite values."
        )
    h_norm = h_norm.astype(np.float64, copy=False)

    det_norm = float(np.linalg.det(h_norm))
    if abs(det_norm) < 1e-12:
        raise HomographyError("singular_homography", "Homography matrix is singular.")

    cond_norm = float(np.linalg.cond(h_norm))
    if not math.isfinite(cond_norm) or cond_norm > max_condition_number:
        raise HomographyError(
            "singular_homography",
            f"Normalized homography is ill-conditioned (cond={cond_norm:.2e}).",
        )

    h_mat = np.linalg.inv(t_dst) @ h_norm @ t_src
    if not np.all(np.isfinite(h_mat)) or abs(float(h_mat[2, 2])) < 1e-15:
        raise HomographyError(
            "singular_homography", "Denormalized homography matrix is singular."
        )
    h_mat = (h_mat / float(h_mat[2, 2])).astype(np.float64, copy=False)
    return h_mat


def apply_margin_trim(image: np.ndarray, trim_margin_px: int) -> np.ndarray:
    """Optionally trim 1..5 px perimeter edge bleed without clipping content (F23)."""
    margin = int(trim_margin_px)
    if margin <= 0:
        return image
    if margin > 5:
        raise ValueError("trim_margin_px must be between 0 and 5.")
    h, w = image.shape[:2]
    if h <= 2 * margin + 2 or w <= 2 * margin + 2:
        return image
    return np.ascontiguousarray(image[margin : h - margin, margin : w - margin])


def warp_document_full_res(
    image: np.ndarray,
    corners: CornerTuple | list[list[float]] | list[tuple[float, float]],
    *,
    assume_ordered: bool = False,
    trim_margin_px: int = 0,
    max_pixels: int = 40_000_000,
    max_dimension: int = 12_000,
    interpolation: int = cv2.INTER_CUBIC,
) -> WarpResult:
    """Warp full-res source image with validated 4-point homography (F23–F25, F28).

    Args:
        assume_ordered: When True (e.g., user/API-supplied [TL, TR, BR, BL]
            coordinates), validate geometry strictly BEFORE any reordering so
            explicitly ordered bowtie/self-intersecting quads are rejected.
            When False (default for unordered detector vertices), apply
            24-permutation-invariant ordering first.
    """
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("Source image must be a non-empty NumPy array.")
    if image.ndim not in (2, 3):
        raise ValueError(f"Unsupported image dimensions: {image.ndim}")

    h, w = image.shape[:2]
    if len(corners) != 4:
        raise HomographyError(
            "invalid_quad", f"Expected exactly 4 corner points, got {len(corners)}."
        )

    raw_pts: list[tuple[float, float]] = [(float(p[0]), float(p[1])) for p in corners]
    if assume_ordered:
        ok, reason = validate_quad_points(raw_pts, min_area=100.0)
        if not ok:
            raise HomographyError("invalid_quad", f"Invalid quadrilateral: {reason}.")
        ordered: CornerTuple = (
            raw_pts[0],
            raw_pts[1],
            raw_pts[2],
            raw_pts[3],
        )
    else:
        try:
            ordered = order_corners_tl_tr_br_bl(raw_pts)
        except ValueError as exc:
            raise HomographyError("invalid_quad", str(exc)) from exc
        ok, reason = validate_quad_points(ordered, min_area=100.0)
        if not ok:
            raise HomographyError("invalid_quad", f"Invalid quadrilateral: {reason}.")

    # Verify bounds (small 0.5 px tolerance for rounding).
    for x, y in ordered:
        if x < -0.5 or y < -0.5 or x > (w - 0.5) or y > (h - 0.5):
            raise HomographyError(
                "invalid_quad",
                f"Corner ({x:.2f}, {y:.2f}) lies outside image bounds ({w}x{h}).",
            )

    dst_w, dst_h = estimate_target_dimensions(
        ordered,
        max_pixels=max_pixels,
        max_dimension=max_dimension,
    )
    h_mat = compute_four_point_homography(ordered, dst_w, dst_h)

    warped = cv2.warpPerspective(
        image,
        h_mat,
        (dst_w, dst_h),
        flags=interpolation,
        borderMode=cv2.BORDER_REPLICATE,
    )
    if trim_margin_px > 0:
        warped = apply_margin_trim(warped, trim_margin_px)

    out_h, out_w = warped.shape[:2]
    return WarpResult(
        image=np.ascontiguousarray(warped),
        homography=h_mat,
        width=out_w,
        height=out_h,
        ordered_corners=ordered,
    )
