"""Immutable typed output schemas for Phase 9 quality assessment (F111–F116).

These domain dataclasses are independent of FastAPI and Pydantic API schemas.
Raw measurements, provisional normalized heuristic scores (``[0.0, 1.0]`` or
``None`` when indeterminate/degenerate), composite scoring (F115), and
evidence-linked recommendations (F116) remain separated for traceability.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.quality.thresholds import (
    DEFAULT_CALIBRATION_STATUS,
    QUALITY_PRIMITIVES_VERSION,
    QUALITY_RECOMMENDATIONS_VERSION,
    QUALITY_SCORING_VERSION,
    CalibrationStatus,
)

BlurTier = Literal["Sharp", "Slightly Soft", "Blurry", "Indeterminate"]
BrightnessClassification = Literal[
    "Underexposed",
    "Dim",
    "Optimal",
    "Bright",
    "Overbright",
]
OverexposureClassification = Literal[
    "Normal",
    "White Background",
    "Localized Glare",
    "Widespread Overexposure",
    "Severe Glare and Overexposure",
]
ContrastClassification = Literal["Blank or Uniform", "Low", "Acceptable"]


@dataclass(frozen=True)
class BlurAssessment:
    """Raw sharpness measurements, normalized score, and provisional tier (F111)."""

    # Raw measurements (for downstream calibration and Stage 2 composition).
    laplacian_variance: float
    modified_laplacian: float
    luminance_std: float
    original_width: int
    original_height: int
    working_width: int
    working_height: int
    scale_factor: float
    is_flat: bool
    is_too_small: bool

    # Provisional normalized heuristic score in [0.0, 1.0] (None if indeterminate).
    normalized_score: float | None
    normalized_score_basis: str

    # Provisional threshold-based interpretation.
    tier: BlurTier
    warning: bool
    interpretation: str
    is_provisional: bool = True
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS
    algorithm_version: str = QUALITY_PRIMITIVES_VERSION


@dataclass(frozen=True)
class BrightnessAssessment:
    """Global/local illumination measurements, normalized score, and flags (F112)."""

    # Raw measurements on canonical Y in [0, 255].
    mean: float
    std: float
    p5: float
    p50: float
    p95: float
    local_mean_std: float
    local_min_mean: float
    local_max_mean: float
    local_range: float
    grid_rows: int
    grid_cols: int
    tile_means: tuple[tuple[float, ...], ...]

    # Provisional normalized heuristic score in [0.0, 1.0].
    normalized_score: float
    normalized_score_basis: str

    # Provisional threshold-based interpretation.
    classification: BrightnessClassification
    is_too_dark: bool
    is_too_bright: bool
    is_uneven: bool
    warning: bool
    interpretation: str
    is_provisional: bool = True
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS
    algorithm_version: str = QUALITY_PRIMITIVES_VERSION


@dataclass(frozen=True)
class GlareCluster:
    """Evidence for a single compact interior highlight cluster (F113)."""

    bbox: tuple[int, int, int, int]
    area_px: int
    area_percent: float
    mean_luminance: float
    ring_median_luminance: float | None
    ring_contrast: float
    overlaps_text_region: bool
    outer_ring_edge_density: float


@dataclass(frozen=True)
class OverexposureAssessment:
    """Saturation/glare measurements, normalized score, and provisional flags (F113)."""

    # Raw measurements.
    saturated_percent: float
    interior_saturated_percent: float
    margin_saturated_percent: float
    pure_clipped_percent: float
    midtone_paper_percent: float
    dark_content_percent: float
    largest_cluster_area_percent: float
    localized_glare_cluster_count: int
    text_overlapping_glare_count: int
    clusters: tuple[GlareCluster, ...]
    original_width: int
    original_height: int
    working_width: int
    working_height: int
    scale_factor: float

    # Provisional normalized heuristic score in [0.0, 1.0].
    normalized_score: float
    normalized_score_basis: str

    # Provisional threshold-based interpretation.
    likely_white_background: bool
    has_localized_glare: bool
    is_widespread_overexposure: bool
    text_region_clipped: bool
    classification: OverexposureClassification
    warning: bool
    interpretation: str
    is_provisional: bool = True
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS
    algorithm_version: str = QUALITY_PRIMITIVES_VERSION


@dataclass(frozen=True)
class ContrastAssessment:
    """Global, local, and fg/bg contrast metrics with normalized score (F114)."""

    # Raw measurements on canonical Y in [0, 255].
    rms_contrast: float
    dynamic_range: float
    p5: float
    p95: float
    michelson_global: float
    local_contrast_median: float
    local_michelson_median: float
    grid_rows: int
    grid_cols: int
    tile_contrasts: tuple[tuple[float, ...], ...]
    otsu_threshold: float | None
    background_mean: float | None
    foreground_mean: float | None
    foreground_fraction: float | None
    text_background_delta: float | None
    is_blank_or_uniform: bool

    # Provisional normalized heuristic score in [0.0, 1.0] (None if blank/uniform).
    normalized_score: float | None
    normalized_score_basis: str

    # Provisional threshold-based interpretation.
    is_low_dynamic_range: bool
    is_low_rms: bool
    is_low_separation: bool
    is_low_local_contrast: bool
    classification: ContrastClassification
    warning: bool
    interpretation: str
    is_provisional: bool = True
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS
    algorithm_version: str = QUALITY_PRIMITIVES_VERSION


QualityTier = Literal["Excellent", "Good", "Fair", "Poor", "Indeterminate"]
RecommendationCategory = Literal["capture_advice", "enhancement_action"]
RecommendationPriority = Literal["critical", "high", "medium", "low"]
RecommendationDimension = Literal[
    "blur",
    "brightness",
    "overexposure",
    "contrast",
    "input",
]
AssessmentTarget = Literal["original", "warped"]


@dataclass(frozen=True)
class QualitySubScores:
    """Immutable view of Stage 1 normalized sub-scores in [0.0, 1.0] (F115)."""

    blur: float | None
    brightness: float | None
    overexposure: float | None
    contrast: float | None


@dataclass(frozen=True)
class QualityCap:
    """Evidence record for a critical penalty cap applied to composite score (F115)."""

    code: str
    cap_value: float
    evidence_keys: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class QualityScoreResult:
    """Composite provisional quality score, tier, sub-scores, and caps (F115)."""

    sub_scores: QualitySubScores
    raw_weighted_score: float | None
    score: float | None
    applied_caps: tuple[QualityCap, ...]
    tier: QualityTier
    is_indeterminate: bool
    indeterminate_reasons: tuple[str, ...]
    weights: tuple[tuple[str, float], ...]
    config_version: str = QUALITY_SCORING_VERSION
    is_provisional: bool = True
    is_calibrated: bool = False
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS


@dataclass(frozen=True)
class SuggestedEnhancementAction:
    """Optional user-controlled enhancement action mapping to EnhanceRequest (F116)."""

    action_id: str
    label: str
    params: tuple[tuple[str, str | int | float | bool], ...]


@dataclass(frozen=True)
class QualityRecommendation:
    """Deterministic, evidence-linked recommendation item (F116)."""

    id: str
    dimension: RecommendationDimension
    category: RecommendationCategory
    priority: RecommendationPriority
    message: str
    evidence_keys: tuple[str, ...]
    suggested_action: SuggestedEnhancementAction | None = None
    irreversible_loss_note: str | None = None


@dataclass(frozen=True)
class QualityAssessmentReport:
    """Complete stateless quality assessment report combining F111–F116."""

    width: int
    height: int
    target: AssessmentTarget | None
    blur: BlurAssessment
    brightness: BrightnessAssessment
    overexposure: OverexposureAssessment
    contrast: ContrastAssessment
    composite: QualityScoreResult
    recommendations: tuple[QualityRecommendation, ...]
    algorithm_version: str = QUALITY_PRIMITIVES_VERSION
    scoring_config_version: str = QUALITY_SCORING_VERSION
    recommendations_version: str = QUALITY_RECOMMENDATIONS_VERSION
    is_provisional: bool = True
    is_calibrated: bool = False
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS
