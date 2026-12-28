"""Blur and sharpness diagnostics using classical CV primitives (F111).

Evaluates Variance of Laplacian and Modified Laplacian on canonical BT.601
luminance ``Y ∈ [0, 255]`` standardized to ``thresholds.working_max_edge``
(SRS v1.3 §18).

P9-S1-R01 scale normalization:
- Images with ``long_edge >= thresholds.min_normalize_edge`` are resized to
  ``working_max_edge`` using bilinear interpolation (with Nyquist-matched
  Gaussian anti-alias prefiltering when downscaling by ``scale < 0.9``).
  Using ``INTER_LINEAR`` avoids the non-integer box-filter aliasing spikes
  observed with ``INTER_AREA`` (e.g. 1500px -> 1000px) while keeping both
  smaller and larger images comparable at the same working resolution.
- Tiny images (``min(h, w) < min_dimension_px``) and flat images are flagged
  ``Indeterminate`` before any resampling occurs.
- Small images with ``min_dimension_px <= long_edge < min_normalize_edge`` are
  evaluated at native resolution to avoid extreme interpolation distortion and
  unnecessary memory allocation; this limitation is documented explicitly in
  ``interpretation``.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from app.quality.luminance import ColorOrder, to_luminance
from app.quality.schemas import BlurAssessment, BlurTier
from app.quality.thresholds import DEFAULT_BLUR_THRESHOLDS, BlurThresholds


def _standardize_blur_luminance(
    luminance: np.ndarray,
    thresholds: BlurThresholds,
) -> tuple[np.ndarray, float]:
    """Resize luminance to standardized working longest edge when eligible."""
    h, w = luminance.shape
    long_edge = max(h, w)
    target = thresholds.working_max_edge
    if long_edge == target or long_edge < thresholds.min_normalize_edge:
        return luminance, 1.0

    scale = float(target) / float(long_edge)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    src = luminance
    if (
        scale < thresholds.downscale_antialias_max_scale
        and thresholds.downscale_antialias_factor > 0.0
    ):
        sigma = thresholds.downscale_antialias_factor * math.sqrt(
            max(0.0, (1.0 / scale) ** 2 - 1.0)
        )
        src = cv2.GaussianBlur(luminance, (0, 0), sigmaX=sigma, sigmaY=sigma)

    resized = cv2.resize(src, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    effective_scale = float(max(new_h, new_w)) / float(long_edge)
    return resized, effective_scale


def _compute_modified_laplacian(work: np.ndarray) -> float:
    """Compute Nayar–Nakagawa Modified Laplacian mean over the interior region."""
    center = work[1:-1, 1:-1]
    d2x = work[1:-1, :-2] - 2.0 * center + work[1:-1, 2:]
    d2y = work[:-2, 1:-1] - 2.0 * center + work[2:, 1:-1]
    return float(np.mean(np.abs(d2x) + np.abs(d2y)))


def _lerp_clamped(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    if x1 <= x0:
        return y1 if x >= x1 else y0
    t = max(0.0, min(1.0, (x - x0) / (x1 - x0)))
    return y0 + t * (y1 - y0)


def _normalize_blur_score(lap_var: float, thresholds: BlurThresholds) -> float:
    """Map Laplacian variance monotonically to provisional heuristic [0.0, 1.0]."""
    soft_x = thresholds.slightly_soft_min_laplacian_var
    sharp_x = thresholds.sharp_min_laplacian_var
    ideal_x = thresholds.score_ideal_laplacian_var
    soft_y = thresholds.score_at_slightly_soft_cutoff
    sharp_y = thresholds.score_at_sharp_cutoff

    if lap_var <= 0.0:
        return 0.0
    if lap_var < soft_x:
        score = _lerp_clamped(lap_var, 0.0, soft_x, 0.0, soft_y)
    elif lap_var < sharp_x:
        score = _lerp_clamped(lap_var, soft_x, sharp_x, soft_y, sharp_y)
    else:
        score = _lerp_clamped(lap_var, sharp_x, ideal_x, sharp_y, 1.0)
    return max(0.0, min(1.0, float(score)))


def assess_blur(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
    thresholds: BlurThresholds = DEFAULT_BLUR_THRESHOLDS,
) -> BlurAssessment:
    """Measure focus sharpness / blur deterministically on canonical luminance.

    Does not mutate ``image``. Checks minimum dimension and flatness before
    resampling to avoid unnecessary CPU/memory work.
    """
    y = to_luminance(image, color_order=color_order)
    orig_h, orig_w = y.shape
    orig_std = float(np.std(y, dtype=np.float64))
    is_too_small = min(orig_h, orig_w) < thresholds.min_dimension_px
    is_flat = orig_std < thresholds.flat_std_epsilon

    if is_too_small:
        return BlurAssessment(
            laplacian_variance=0.0,
            modified_laplacian=0.0,
            luminance_std=orig_std,
            original_width=orig_w,
            original_height=orig_h,
            working_width=orig_w,
            working_height=orig_h,
            scale_factor=1.0,
            is_flat=is_flat,
            is_too_small=True,
            normalized_score=None,
            normalized_score_basis=(
                "indeterminate: image below minimum kernel dimension; not a probability"
            ),
            tier="Indeterminate",
            warning=False,
            interpretation=(
                f"Image dimensions ({orig_w}x{orig_h}) are below the "
                f"minimum {thresholds.min_dimension_px}px kernel size for blur "
                "measurement."
            ),
            is_provisional=thresholds.is_provisional,
            calibration_status=thresholds.calibration_status,
        )

    if is_flat:
        return BlurAssessment(
            laplacian_variance=0.0,
            modified_laplacian=0.0,
            luminance_std=orig_std,
            original_width=orig_w,
            original_height=orig_h,
            working_width=orig_w,
            working_height=orig_h,
            scale_factor=1.0,
            is_flat=True,
            is_too_small=False,
            normalized_score=None,
            normalized_score_basis=(
                "indeterminate: flat/uniform luminance; not a probability"
            ),
            tier="Indeterminate",
            warning=False,
            interpretation=(
                "Luminance is uniform/flat; sharpness cannot be distinguished "
                "from focus blur on a low-information image."
            ),
            is_provisional=thresholds.is_provisional,
            calibration_status=thresholds.calibration_status,
        )

    work, scale_factor = _standardize_blur_luminance(y, thresholds)
    work_h, work_w = work.shape
    work_f64 = work.astype(np.float64, copy=False)
    lap = cv2.Laplacian(work_f64, cv2.CV_64F, ksize=3)
    lap_var = float(np.var(lap))
    mod_lap = _compute_modified_laplacian(work_f64)
    normalized_score = _normalize_blur_score(lap_var, thresholds)
    native_small_note = (
        f" Evaluated at native resolution (< {thresholds.min_normalize_edge}px "
        "long edge); cross-resolution comparison is limited."
        if max(orig_h, orig_w) < thresholds.min_normalize_edge
        else ""
    )

    tier: BlurTier
    if lap_var >= thresholds.sharp_min_laplacian_var:
        tier = "Sharp"
        warning = False
        interpretation = (
            f"Laplacian variance {lap_var:.2f} >= "
            f"{thresholds.sharp_min_laplacian_var:.1f} "
            "(provisional threshold): appears sharp."
            f"{native_small_note}"
        )
    elif lap_var >= thresholds.slightly_soft_min_laplacian_var:
        tier = "Slightly Soft"
        warning = False
        interpretation = (
            f"Laplacian variance {lap_var:.2f} is in "
            f"[{thresholds.slightly_soft_min_laplacian_var:.1f}, "
            f"{thresholds.sharp_min_laplacian_var:.1f}) (provisional thresholds): "
            f"appears slightly soft.{native_small_note}"
        )
    else:
        tier = "Blurry"
        warning = True
        interpretation = (
            f"Laplacian variance {lap_var:.2f} < "
            f"{thresholds.slightly_soft_min_laplacian_var:.1f} "
            f"(provisional threshold): appears blurry.{native_small_note}"
        )

    score_basis = (
        "provisional piecewise-linear mapping of laplacian_variance "
        f"[0->{0.0:.2f}, {thresholds.slightly_soft_min_laplacian_var:.1f}->"
        f"{thresholds.score_at_slightly_soft_cutoff:.2f}, "
        f"{thresholds.sharp_min_laplacian_var:.1f}->"
        f"{thresholds.score_at_sharp_cutoff:.2f}, "
        f"{thresholds.score_ideal_laplacian_var:.1f}->1.00]; "
        "uncalibrated heuristic, not a probability"
    )

    return BlurAssessment(
        laplacian_variance=lap_var,
        modified_laplacian=mod_lap,
        luminance_std=orig_std,
        original_width=orig_w,
        original_height=orig_h,
        working_width=work_w,
        working_height=work_h,
        scale_factor=scale_factor,
        is_flat=False,
        is_too_small=False,
        normalized_score=normalized_score,
        normalized_score_basis=score_basis,
        tier=tier,
        warning=warning,
        interpretation=interpretation,
        is_provisional=thresholds.is_provisional,
        calibration_status=thresholds.calibration_status,
    )
