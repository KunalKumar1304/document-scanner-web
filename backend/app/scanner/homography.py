"""Full-resolution four-point homography, aspect, rotation & deskew (F23–F29, F52)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np

from app.detection.geometry import (
    CornerTuple,
    order_corners_tl_tr_br_bl,
    validate_quad_points,
)

AspectMode = Literal["auto", "a4", "letter"]
VALID_ASPECT_MODES: frozenset[str] = frozenset({"auto", "a4", "letter"})
# Short-side / long-side ratios for standard paper formats (portrait: w/h).
_ASPECT_RATIOS: dict[str, float] = {
    "a4": 210.0 / 297.0,
    "letter": 8.5 / 11.0,
}

ROTATION_MIN_DEG = -180.0
ROTATION_MAX_DEG_EXCLUSIVE = 180.0
_ORTHO_TOL_DEG = 1e-6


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
    applied_rotation_deg: float = 0.0
    deskew_angle_deg: float = 0.0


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
    aspect_mode: AspectMode = "auto",
    max_pixels: int = 40_000_000,
    max_dimension: int = 12_000,
) -> tuple[int, int]:
    """Estimate output (width, height) from ordered [TL, TR, BR, BL] edges (F27)."""
    if aspect_mode not in VALID_ASPECT_MODES:
        raise ValueError(f"Unsupported aspect_mode: {aspect_mode!r}")

    tl, tr, br, bl = corners
    width_top = math.hypot(tr[0] - tl[0], tr[1] - tl[1])
    width_bottom = math.hypot(br[0] - bl[0], br[1] - bl[1])
    height_left = math.hypot(bl[0] - tl[0], bl[1] - tl[1])
    height_right = math.hypot(br[0] - tr[0], br[1] - tr[1])

    raw_w = max(width_top, width_bottom)
    raw_h = max(height_left, height_right)
    out_w = int(round(raw_w))
    out_h = int(round(raw_h))
    if out_w < 2 or out_h < 2:
        raise HomographyError(
            "degenerate_output_dimensions",
            f"Computed output dimensions ({out_w}x{out_h}) are too small.",
        )

    if aspect_mode in _ASPECT_RATIOS:
        short_over_long = _ASPECT_RATIOS[aspect_mode]
        long_edge = max(raw_w, raw_h)
        if out_h >= out_w:
            out_h = max(2, int(round(long_edge)))
            out_w = max(2, int(round(long_edge * short_over_long)))
        else:
            out_w = max(2, int(round(long_edge)))
            out_h = max(2, int(round(long_edge * short_over_long)))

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


def validate_rotation_deg(rotation_deg: float) -> float:
    """Validate single rotation_deg in [-180.0, 180.0) (clockwise positive)."""
    if isinstance(rotation_deg, bool) or not isinstance(rotation_deg, (int, float)):
        raise ValueError("rotation_deg must be a finite number, not a boolean.")
    val = float(rotation_deg)
    if not math.isfinite(val):
        raise ValueError("rotation_deg must be a finite number.")
    if val < ROTATION_MIN_DEG or val >= ROTATION_MAX_DEG_EXCLUSIVE:
        raise ValueError(
            f"rotation_deg must be in [{ROTATION_MIN_DEG}, "
            f"{ROTATION_MAX_DEG_EXCLUSIVE}), got {val}."
        )
    return val


def rotate_orthogonal(image: np.ndarray, ortho_deg: int) -> np.ndarray:
    """Apply lossless 90-degree-multiple rotation (clockwise positive, F26/F52/F67)."""
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("Input image must be a non-empty NumPy array.")
    if isinstance(ortho_deg, bool) or not isinstance(ortho_deg, int):
        raise ValueError("ortho_deg must be an integer multiple of 90, not a boolean.")
    if ortho_deg % 90 != 0:
        raise ValueError(f"Expected multiple of 90 degrees, got {ortho_deg}.")
    norm = ortho_deg % 360
    if norm == 0:
        return image
    if norm == 90:
        return np.ascontiguousarray(cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE))
    if norm == 180:
        return np.ascontiguousarray(cv2.rotate(image, cv2.ROTATE_180))
    return np.ascontiguousarray(cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE))


_apply_orthogonal_rotation = rotate_orthogonal


def _white_border_value(image: np.ndarray) -> int | tuple[int, ...]:
    if image.ndim == 2:
        return 255
    if image.ndim == 3 and image.shape[2] == 4:
        return (255, 255, 255, 255)
    return (255, 255, 255)


def apply_rotation(image: np.ndarray, rotation_deg: float) -> np.ndarray:
    """Rotate image clockwise-positive with lossless orthogonal fast path (F26, F52).

    Angles in [-180.0, 180.0) are decomposed into the nearest 90-degree
    orthogonal step (executed losslessly via ``cv2.rotate``) plus a fine
    residual angle in [-45.0, +45.0] applied with ``cv2.INTER_CUBIC`` and
    clean white/paper border fill.
    """
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("Input image must be a non-empty NumPy array.")
    angle = validate_rotation_deg(rotation_deg)
    if abs(angle) < _ORTHO_TOL_DEG:
        return np.ascontiguousarray(image)

    nearest_ortho = int(round(angle / 90.0)) * 90
    residual = angle - float(nearest_ortho)

    out = _apply_orthogonal_rotation(image, nearest_ortho)
    if abs(residual) < _ORTHO_TOL_DEG:
        return np.ascontiguousarray(out)

    h, w = out.shape[:2]
    center = (w / 2.0, h / 2.0)
    # OpenCV getRotationMatrix2D uses counter-clockwise positive angles.
    rot_mat = cv2.getRotationMatrix2D(center, -residual, 1.0)
    cos_v = abs(rot_mat[0, 0])
    sin_v = abs(rot_mat[0, 1])
    new_w = max(2, int(round((h * sin_v) + (w * cos_v))))
    new_h = max(2, int(round((h * cos_v) + (w * sin_v))))
    rot_mat[0, 2] += (new_w / 2.0) - center[0]
    rot_mat[1, 2] += (new_h / 2.0) - center[1]

    rotated = cv2.warpAffine(
        out,
        rot_mat,
        (new_w, new_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=_white_border_value(out),
    )
    return np.ascontiguousarray(rotated)


def estimate_residual_skew_deg(
    image: np.ndarray,
    *,
    max_skew_deg: float = 5.0,
    coarse_step_deg: float = 0.5,
    fine_step_deg: float = 0.1,
) -> tuple[float, float]:
    """Estimate small residual text skew (cw-positive deg, confidence) (F29).

    Uses horizontal projection-profile variance maximization over a binarized
    working image. Returns ``(0.0, 0.0)`` when content is blank or lacks
    reliable horizontal text-line structure.
    """
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        return 0.0, 0.0

    if image.ndim == 2:
        gray = image
    elif image.ndim == 3 and image.shape[2] == 4:
        gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    else:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # Reject completely flat/blank images early.
    if float(np.std(gray)) < 5.0:
        return 0.0, 0.0

    h, w = gray.shape[:2]
    max_dim = 1000
    long_edge = max(h, w)
    if long_edge > max_dim:
        scale = float(max_dim) / float(long_edge)
        work = cv2.resize(
            gray,
            (max(2, int(round(w * scale))), max(2, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        work = gray

    # Foreground ink mask (dark text = 1, paper = 0).
    _, binary = cv2.threshold(work, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ink_ratio = float(np.count_nonzero(binary)) / float(binary.size)
    if ink_ratio < 0.005 or ink_ratio > 0.65:
        return 0.0, 0.0

    wh, ww = binary.shape[:2]
    center = (ww / 2.0, wh / 2.0)

    def _score_angle(cw_deg: float) -> float:
        # Rotate by +cw_deg CW (OpenCV takes CCW-positive, so pass -cw_deg).
        mat = cv2.getRotationMatrix2D(center, -cw_deg, 1.0)
        rot = cv2.warpAffine(
            binary,
            mat,
            (ww, wh),
            flags=cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        )
        proj = np.sum(rot, axis=1, dtype=np.float64)
        return float(np.var(proj))

    # Coarse sweep across [-max_skew_deg, +max_skew_deg].
    coarse_angles = np.arange(
        -max_skew_deg, max_skew_deg + 1e-9, coarse_step_deg, dtype=np.float64
    )
    coarse_scores = np.array([_score_angle(float(a)) for a in coarse_angles])
    best_idx = int(np.argmax(coarse_scores))
    best_coarse = float(coarse_angles[best_idx])
    best_score = float(coarse_scores[best_idx])
    median_score = float(np.median(coarse_scores))
    min_score = float(np.min(coarse_scores))

    if best_score <= 1e-6 or median_score <= 0.0:
        return 0.0, 0.0

    # Fine sweep around best coarse angle.
    lo = max(-max_skew_deg, best_coarse - coarse_step_deg)
    hi = min(max_skew_deg, best_coarse + coarse_step_deg)
    fine_angles = np.arange(lo, hi + 1e-9, fine_step_deg, dtype=np.float64)
    fine_scores = np.array([_score_angle(float(a)) for a in fine_angles])
    fine_best_idx = int(np.argmax(fine_scores))
    best_angle = float(fine_angles[fine_best_idx])
    fine_best_score = float(fine_scores[fine_best_idx])

    # Confidence measures how sharply the peak stands above the baseline variance.
    spread = (fine_best_score - min_score) / max(fine_best_score, 1e-9)
    ratio_gain = (fine_best_score - median_score) / max(median_score, 1e-9)
    confidence = max(0.0, min(1.0, min(spread, ratio_gain * 0.8)))

    return round(best_angle, 2), round(confidence, 4)


def warp_document_full_res(
    image: np.ndarray,
    corners: CornerTuple | list[list[float]] | list[tuple[float, float]],
    *,
    assume_ordered: bool = False,
    aspect_mode: AspectMode = "auto",
    trim_margin_px: int = 0,
    max_pixels: int = 40_000_000,
    max_dimension: int = 12_000,
    interpolation: int = cv2.INTER_CUBIC,
) -> WarpResult:
    """Warp full-res source image with validated 4-point homography (F23–F25, F27–F28).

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
        aspect_mode=aspect_mode,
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
