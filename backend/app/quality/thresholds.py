"""Centralized provisional thresholds for Phase 9 Stage 1 primitives (F111–F114).

All numeric thresholds, normalization anchors, and interpretation boundaries in
this module are PROVISIONAL engineering defaults derived from SRS v1.3 Sections
18 and 18.1. They MUST NOT be treated as calibrated production cutoffs until
evaluated against lawful human-rated reference data.

P9-S1-R02 invariant:
    No ordinary construction path (including ``dataclasses.replace``,
    ``copy.replace``, or dict reconstruction) may flip ``is_provisional`` to
    ``False`` or set ``calibration_status`` to anything other than
    ``"provisional_uncalibrated"``. Future transition to calibrated thresholds
    is deliberately deferred to a separately authorized governance workflow
    backed by human-rated reference evidence.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

QUALITY_PRIMITIVES_VERSION = "quality-primitives-v1"
QUALITY_SCORING_VERSION = "quality-scoring-v1"
QUALITY_RECOMMENDATIONS_VERSION = "quality-recommendations-v1"
CalibrationStatus = Literal["provisional_uncalibrated"]
DEFAULT_CALIBRATION_STATUS: CalibrationStatus = "provisional_uncalibrated"


def _require_finite_number(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number, not {type(value).__name__}.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {value}.")
    return result


def _require_int(name: str, value: int, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, not {type(value).__name__}.")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}.")
    return value


def _require_unit_score(name: str, value: float) -> float:
    score = _require_finite_number(name, value)
    if not (0.0 <= score <= 1.0):
        raise ValueError(f"{name} must be in [0, 1], got {score}.")
    return score


def _validate_provisional_metadata(
    is_provisional: object,
    calibration_status: object,
) -> None:
    """Enforce that thresholds remain explicitly provisional and uncalibrated."""
    if type(is_provisional) is not bool or is_provisional is not True:
        raise ValueError(
            "Thresholds must remain provisional (is_provisional=True) until "
            "approved human-rated calibration evidence is established."
        )
    if (
        type(calibration_status) is not str
        or calibration_status != DEFAULT_CALIBRATION_STATUS
    ):
        raise ValueError(
            f"calibration_status must be {DEFAULT_CALIBRATION_STATUS!r} until "
            "approved human-rated calibration evidence is established; "
            f"got {calibration_status!r}."
        )


@dataclass(frozen=True)
class BlurThresholds:
    """Provisional blur/sharpness thresholds (F111, SRS v1.3 §18)."""

    working_max_edge: int = 1000
    min_normalize_edge: int = 128
    downscale_antialias_factor: float = 0.45
    downscale_antialias_max_scale: float = 0.9
    sharp_min_laplacian_var: float = 120.0
    slightly_soft_min_laplacian_var: float = 50.0
    score_ideal_laplacian_var: float = 300.0
    score_at_slightly_soft_cutoff: float = 0.35
    score_at_sharp_cutoff: float = 0.60
    flat_std_epsilon: float = 1e-3
    min_dimension_px: int = 3
    is_provisional: bool = True
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS

    def __post_init__(self) -> None:
        _validate_provisional_metadata(self.is_provisional, self.calibration_status)
        max_edge = _require_int("working_max_edge", self.working_max_edge, minimum=3)
        min_dim = _require_int("min_dimension_px", self.min_dimension_px, minimum=3)
        min_norm = _require_int(
            "min_normalize_edge", self.min_normalize_edge, minimum=min_dim
        )
        if min_norm > max_edge:
            raise ValueError(
                "min_normalize_edge must be <= working_max_edge, "
                f"got {min_norm} > {max_edge}."
            )
        aa_factor = _require_finite_number(
            "downscale_antialias_factor", self.downscale_antialias_factor
        )
        aa_max_scale = _require_finite_number(
            "downscale_antialias_max_scale", self.downscale_antialias_max_scale
        )
        if aa_factor < 0.0:
            raise ValueError("downscale_antialias_factor must be >= 0.")
        if not (0.0 < aa_max_scale <= 1.0):
            raise ValueError("downscale_antialias_max_scale must be in (0, 1].")
        sharp = _require_finite_number(
            "sharp_min_laplacian_var", self.sharp_min_laplacian_var
        )
        soft = _require_finite_number(
            "slightly_soft_min_laplacian_var", self.slightly_soft_min_laplacian_var
        )
        ideal = _require_finite_number(
            "score_ideal_laplacian_var", self.score_ideal_laplacian_var
        )
        s_soft = _require_unit_score(
            "score_at_slightly_soft_cutoff", self.score_at_slightly_soft_cutoff
        )
        s_sharp = _require_unit_score(
            "score_at_sharp_cutoff", self.score_at_sharp_cutoff
        )
        flat_eps = _require_finite_number("flat_std_epsilon", self.flat_std_epsilon)
        if soft < 0.0 or sharp < soft or ideal < sharp:
            raise ValueError(
                "Require 0 <= slightly_soft_min_laplacian_var "
                "<= sharp_min_laplacian_var <= score_ideal_laplacian_var."
            )
        if not (0.0 <= s_soft <= s_sharp <= 1.0):
            raise ValueError(
                "Require 0 <= score_at_slightly_soft_cutoff "
                "<= score_at_sharp_cutoff <= 1."
            )
        if flat_eps < 0.0:
            raise ValueError(f"flat_std_epsilon must be >= 0, got {flat_eps}.")


@dataclass(frozen=True)
class BrightnessThresholds:
    """Provisional brightness/illumination thresholds (F112, SRS v1.3 §18)."""

    grid_rows: int = 4
    grid_cols: int = 4
    underexposed_mean_max: float = 85.0
    optimal_mean_min: float = 110.0
    optimal_mean_max: float = 215.0
    overbright_mean_min: float = 235.0
    uneven_local_std_min: float = 35.0
    uneven_severe_local_std: float = 80.0
    score_at_exposure_cutoff: float = 0.50
    score_at_uneven_cutoff: float = 0.60
    is_provisional: bool = True
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS

    def __post_init__(self) -> None:
        _validate_provisional_metadata(self.is_provisional, self.calibration_status)
        _require_int("grid_rows", self.grid_rows, minimum=1)
        _require_int("grid_cols", self.grid_cols, minimum=1)
        under = _require_finite_number(
            "underexposed_mean_max", self.underexposed_mean_max
        )
        opt_min = _require_finite_number("optimal_mean_min", self.optimal_mean_min)
        opt_max = _require_finite_number("optimal_mean_max", self.optimal_mean_max)
        over = _require_finite_number("overbright_mean_min", self.overbright_mean_min)
        uneven = _require_finite_number(
            "uneven_local_std_min", self.uneven_local_std_min
        )
        uneven_severe = _require_finite_number(
            "uneven_severe_local_std", self.uneven_severe_local_std
        )
        _require_unit_score("score_at_exposure_cutoff", self.score_at_exposure_cutoff)
        _require_unit_score("score_at_uneven_cutoff", self.score_at_uneven_cutoff)
        if not (0.0 <= under <= opt_min <= opt_max <= over <= 255.0):
            raise ValueError(
                "Require 0 <= underexposed_mean_max <= optimal_mean_min "
                "<= optimal_mean_max <= overbright_mean_min <= 255."
            )
        if uneven < 0.0 or uneven_severe < uneven:
            raise ValueError(
                "Require 0 <= uneven_local_std_min <= uneven_severe_local_std."
            )


@dataclass(frozen=True)
class OverexposureThresholds:
    """Provisional overexposure/glare thresholds (F113, SRS v1.3 §18)."""

    saturated_level: float = 250.0
    pure_clipped_level: float = 254.5
    widespread_saturated_percent_min: float = 15.0
    severe_saturated_percent: float = 50.0
    margin_fraction: float = 0.05
    working_max_edge: int = 1000
    glare_min_cluster_area_px: int = 16
    glare_min_cluster_area_fraction: float = 0.002
    glare_max_cluster_area_fraction: float = 0.45
    glare_surrounding_contrast_min: float = 12.0
    pure_clip_surrounding_contrast_min: float = 0.5
    white_bg_min_ring_paper_luminance: float = 200.0
    glare_ring_inner_pad_px: int = 3
    glare_ring_outer_pad_px: int = 12
    white_bg_min_saturated_percent: float = 50.0
    white_bg_max_midtone_percent: float = 10.0
    white_bg_min_dark_content_percent: float = 0.5
    midtone_paper_low: float = 120.0
    text_gradient_threshold: float = 40.0
    text_tile_edge_density_min: float = 0.03
    text_outer_ring_edge_density_min: float = 0.05
    grid_rows: int = 4
    grid_cols: int = 4
    glare_cluster_count_warning_min: int = 1
    score_at_widespread_cutoff: float = 0.50
    score_cap_text_glare: float = 0.45
    score_penalty_blank_glare: float = 0.15
    is_provisional: bool = True
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS

    def __post_init__(self) -> None:
        _validate_provisional_metadata(self.is_provisional, self.calibration_status)
        sat = _require_finite_number("saturated_level", self.saturated_level)
        pure = _require_finite_number("pure_clipped_level", self.pure_clipped_level)
        widespread = _require_finite_number(
            "widespread_saturated_percent_min", self.widespread_saturated_percent_min
        )
        severe_sat = _require_finite_number(
            "severe_saturated_percent", self.severe_saturated_percent
        )
        margin = _require_finite_number("margin_fraction", self.margin_fraction)
        _require_int("working_max_edge", self.working_max_edge, minimum=3)
        _require_int(
            "glare_min_cluster_area_px", self.glare_min_cluster_area_px, minimum=1
        )
        min_frac = _require_finite_number(
            "glare_min_cluster_area_fraction", self.glare_min_cluster_area_fraction
        )
        max_frac = _require_finite_number(
            "glare_max_cluster_area_fraction", self.glare_max_cluster_area_fraction
        )
        contrast_min = _require_finite_number(
            "glare_surrounding_contrast_min", self.glare_surrounding_contrast_min
        )
        pure_contrast_min = _require_finite_number(
            "pure_clip_surrounding_contrast_min",
            self.pure_clip_surrounding_contrast_min,
        )
        ring_paper_min = _require_finite_number(
            "white_bg_min_ring_paper_luminance",
            self.white_bg_min_ring_paper_luminance,
        )
        inner_pad = _require_int(
            "glare_ring_inner_pad_px", self.glare_ring_inner_pad_px, minimum=1
        )
        _require_int(
            "glare_ring_outer_pad_px",
            self.glare_ring_outer_pad_px,
            minimum=inner_pad + 1,
        )
        white_sat = _require_finite_number(
            "white_bg_min_saturated_percent", self.white_bg_min_saturated_percent
        )
        white_mid = _require_finite_number(
            "white_bg_max_midtone_percent", self.white_bg_max_midtone_percent
        )
        white_dark = _require_finite_number(
            "white_bg_min_dark_content_percent", self.white_bg_min_dark_content_percent
        )
        mid_low = _require_finite_number("midtone_paper_low", self.midtone_paper_low)
        grad_thr = _require_finite_number(
            "text_gradient_threshold", self.text_gradient_threshold
        )
        tile_dens = _require_finite_number(
            "text_tile_edge_density_min", self.text_tile_edge_density_min
        )
        ring_dens = _require_finite_number(
            "text_outer_ring_edge_density_min", self.text_outer_ring_edge_density_min
        )
        _require_int("grid_rows", self.grid_rows, minimum=1)
        _require_int("grid_cols", self.grid_cols, minimum=1)
        _require_int(
            "glare_cluster_count_warning_min",
            self.glare_cluster_count_warning_min,
            minimum=1,
        )
        _require_unit_score(
            "score_at_widespread_cutoff", self.score_at_widespread_cutoff
        )
        _require_unit_score("score_cap_text_glare", self.score_cap_text_glare)
        _require_unit_score("score_penalty_blank_glare", self.score_penalty_blank_glare)
        if not (0.0 <= mid_low < sat <= pure <= 255.0):
            raise ValueError(
                "Require 0 <= midtone_paper_low < saturated_level "
                "<= pure_clipped_level <= 255."
            )
        if not (mid_low <= ring_paper_min < pure):
            raise ValueError(
                "Require midtone_paper_low <= white_bg_min_ring_paper_luminance "
                "< pure_clipped_level."
            )
        if not (0.0 <= widespread <= severe_sat <= 100.0):
            raise ValueError(
                "Require 0 <= widespread_saturated_percent_min "
                "<= severe_saturated_percent <= 100."
            )
        if not (0.0 <= margin < 0.5):
            raise ValueError("margin_fraction must be in [0, 0.5).")
        if not (0.0 <= min_frac <= max_frac <= 1.0):
            raise ValueError(
                "Require 0 <= glare_min_cluster_area_fraction "
                "<= glare_max_cluster_area_fraction <= 1."
            )
        if contrast_min < 0.0:
            raise ValueError("glare_surrounding_contrast_min must be >= 0.")
        if pure_contrast_min < 0.0:
            raise ValueError("pure_clip_surrounding_contrast_min must be >= 0.")
        if not (0.0 <= white_sat <= 100.0):
            raise ValueError("white_bg_min_saturated_percent must be in [0, 100].")
        if not (0.0 <= white_mid <= 100.0):
            raise ValueError("white_bg_max_midtone_percent must be in [0, 100].")
        if not (0.0 <= white_dark <= 100.0):
            raise ValueError("white_bg_min_dark_content_percent must be in [0, 100].")
        if grad_thr < 0.0:
            raise ValueError("text_gradient_threshold must be >= 0.")
        if not (0.0 <= tile_dens <= 1.0):
            raise ValueError("text_tile_edge_density_min must be in [0, 1].")
        if not (0.0 <= ring_dens <= 1.0):
            raise ValueError("text_outer_ring_edge_density_min must be in [0, 1].")


@dataclass(frozen=True)
class ContrastThresholds:
    """Provisional thresholds for contrast diagnostics (F114, SRS v1.3 §18)."""

    grid_rows: int = 4
    grid_cols: int = 4
    low_dynamic_range_max: float = 45.0
    ideal_dynamic_range: float = 180.0
    low_rms_max: float = 20.0
    ideal_rms: float = 65.0
    low_separation_max: float = 35.0
    ideal_separation: float = 150.0
    low_local_contrast_max: float = 30.0
    score_at_low_cutoff: float = 0.50
    flat_std_epsilon: float = 1e-3
    min_class_fraction: float = 0.002
    is_provisional: bool = True
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS

    def __post_init__(self) -> None:
        _validate_provisional_metadata(self.is_provisional, self.calibration_status)
        _require_int("grid_rows", self.grid_rows, minimum=1)
        _require_int("grid_cols", self.grid_cols, minimum=1)
        dyn = _require_finite_number(
            "low_dynamic_range_max", self.low_dynamic_range_max
        )
        ideal_dyn = _require_finite_number(
            "ideal_dynamic_range", self.ideal_dynamic_range
        )
        rms = _require_finite_number("low_rms_max", self.low_rms_max)
        ideal_rms = _require_finite_number("ideal_rms", self.ideal_rms)
        sep = _require_finite_number("low_separation_max", self.low_separation_max)
        ideal_sep = _require_finite_number("ideal_separation", self.ideal_separation)
        loc = _require_finite_number(
            "low_local_contrast_max", self.low_local_contrast_max
        )
        _require_unit_score("score_at_low_cutoff", self.score_at_low_cutoff)
        flat_eps = _require_finite_number("flat_std_epsilon", self.flat_std_epsilon)
        min_frac = _require_finite_number("min_class_fraction", self.min_class_fraction)
        if not (0.0 <= dyn <= ideal_dyn <= 255.0):
            raise ValueError(
                "Require 0 <= low_dynamic_range_max <= ideal_dynamic_range <= 255."
            )
        if not (0.0 <= rms <= ideal_rms <= 255.0):
            raise ValueError("Require 0 <= low_rms_max <= ideal_rms <= 255.")
        if not (0.0 <= sep <= ideal_sep <= 255.0):
            raise ValueError(
                "Require 0 <= low_separation_max <= ideal_separation <= 255."
            )
        if not (0.0 <= loc <= 255.0):
            raise ValueError("low_local_contrast_max must be in [0, 255].")
        if flat_eps < 0.0:
            raise ValueError("flat_std_epsilon must be >= 0.")
        if not (0.0 <= min_frac < 0.5):
            raise ValueError("min_class_fraction must be in [0, 0.5).")


DEFAULT_BLUR_THRESHOLDS = BlurThresholds()
DEFAULT_BRIGHTNESS_THRESHOLDS = BrightnessThresholds()
DEFAULT_OVEREXPOSURE_THRESHOLDS = OverexposureThresholds()
DEFAULT_CONTRAST_THRESHOLDS = ContrastThresholds()


@dataclass(frozen=True)
class QualityScoringConfig:
    """Provisional composite quality-scoring configuration (F115, SRS v1.3 §18.1)."""

    blur_weight: float = 0.35
    contrast_weight: float = 0.25
    brightness_weight: float = 0.20
    overexposure_weight: float = 0.20
    excellent_min_score: float = 85.0
    good_min_score: float = 70.0
    fair_min_score: float = 50.0
    critical_blur_cap: float = 45.0
    critical_text_glare_cap: float = 45.0
    critical_widespread_overexposure_cap: float = 45.0
    good_subscore_min: float = 0.70
    config_version: str = QUALITY_SCORING_VERSION
    is_provisional: bool = True
    is_calibrated: bool = False
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS

    def __post_init__(self) -> None:
        _validate_provisional_metadata(self.is_provisional, self.calibration_status)
        if type(self.is_calibrated) is not bool or self.is_calibrated is not False:
            raise ValueError(
                "Scoring config must remain uncalibrated (is_calibrated=False) "
                "until approved human-rated calibration evidence is established."
            )
        if not isinstance(self.config_version, str) or not self.config_version.strip():
            raise ValueError("config_version must be a non-empty string.")

        blur_w = _require_finite_number("blur_weight", self.blur_weight)
        contrast_w = _require_finite_number("contrast_weight", self.contrast_weight)
        brightness_w = _require_finite_number(
            "brightness_weight", self.brightness_weight
        )
        overexp_w = _require_finite_number(
            "overexposure_weight", self.overexposure_weight
        )
        for name, weight in (
            ("blur_weight", blur_w),
            ("contrast_weight", contrast_w),
            ("brightness_weight", brightness_w),
            ("overexposure_weight", overexp_w),
        ):
            if weight < 0.0:
                raise ValueError(f"{name} must be >= 0, got {weight}.")
        weight_sum = blur_w + contrast_w + brightness_w + overexp_w
        if not math.isclose(weight_sum, 1.0, rel_tol=0.0, abs_tol=1e-9):
            raise ValueError(
                f"Scoring weights must sum to 1.0 within 1e-9; got {weight_sum}."
            )

        fair_min = _require_finite_number("fair_min_score", self.fair_min_score)
        good_min = _require_finite_number("good_min_score", self.good_min_score)
        exc_min = _require_finite_number(
            "excellent_min_score", self.excellent_min_score
        )
        if not (0.0 <= fair_min <= good_min <= exc_min <= 100.0):
            raise ValueError(
                "Require 0 <= fair_min_score <= good_min_score "
                "<= excellent_min_score <= 100."
            )

        for cap_name, raw_cap in (
            ("critical_blur_cap", self.critical_blur_cap),
            ("critical_text_glare_cap", self.critical_text_glare_cap),
            (
                "critical_widespread_overexposure_cap",
                self.critical_widespread_overexposure_cap,
            ),
        ):
            cap = _require_finite_number(cap_name, raw_cap)
            if not (0.0 <= cap <= 100.0):
                raise ValueError(f"{cap_name} must be in [0, 100], got {cap}.")

        _require_unit_score("good_subscore_min", self.good_subscore_min)


DEFAULT_QUALITY_SCORING_CONFIG = QualityScoringConfig()
