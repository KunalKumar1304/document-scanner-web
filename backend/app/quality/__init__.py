"""Document quality assessment package (Phase 9 Stages 1–2, F111–F116).

Provides deterministic, explainable, FastAPI-independent classical CV primitives,
provisional composite scoring (F115), evidence-linked recommendations (F116), and
stateless orchestration. Document classification (F117–F122) and API/frontend
integration remain outside Stage 2. All thresholds and weights are provisional
and uncalibrated.
"""

from app.quality.blur import assess_blur
from app.quality.brightness import assess_brightness
from app.quality.contrast import assess_contrast
from app.quality.luminance import (
    BT601_B_WEIGHT,
    BT601_G_WEIGHT,
    BT601_R_WEIGHT,
    LUMINANCE_MAX,
    LUMINANCE_MIN,
    ColorOrder,
    resize_to_max_edge,
    to_luminance,
    to_luminance_uint8,
    validate_image_array,
)
from app.quality.overexposure import assess_overexposure
from app.quality.recommendations import generate_quality_recommendations
from app.quality.schemas import (
    AssessmentTarget,
    BlurAssessment,
    BlurTier,
    BrightnessAssessment,
    BrightnessClassification,
    ContrastAssessment,
    ContrastClassification,
    GlareCluster,
    OverexposureAssessment,
    OverexposureClassification,
    QualityAssessmentReport,
    QualityCap,
    QualityRecommendation,
    QualityScoreResult,
    QualitySubScores,
    QualityTier,
    RecommendationCategory,
    RecommendationDimension,
    RecommendationPriority,
    SuggestedEnhancementAction,
)
from app.quality.scoring import compute_quality_score
from app.quality.service import assess_document_quality
from app.quality.thresholds import (
    DEFAULT_BLUR_THRESHOLDS,
    DEFAULT_BRIGHTNESS_THRESHOLDS,
    DEFAULT_CALIBRATION_STATUS,
    DEFAULT_CONTRAST_THRESHOLDS,
    DEFAULT_OVEREXPOSURE_THRESHOLDS,
    DEFAULT_QUALITY_SCORING_CONFIG,
    QUALITY_PRIMITIVES_VERSION,
    QUALITY_RECOMMENDATIONS_VERSION,
    QUALITY_SCORING_VERSION,
    BlurThresholds,
    BrightnessThresholds,
    CalibrationStatus,
    ContrastThresholds,
    OverexposureThresholds,
    QualityScoringConfig,
)

__all__ = [
    "BT601_B_WEIGHT",
    "BT601_G_WEIGHT",
    "BT601_R_WEIGHT",
    "DEFAULT_BLUR_THRESHOLDS",
    "DEFAULT_BRIGHTNESS_THRESHOLDS",
    "DEFAULT_CALIBRATION_STATUS",
    "DEFAULT_CONTRAST_THRESHOLDS",
    "DEFAULT_OVEREXPOSURE_THRESHOLDS",
    "DEFAULT_QUALITY_SCORING_CONFIG",
    "LUMINANCE_MAX",
    "LUMINANCE_MIN",
    "QUALITY_PRIMITIVES_VERSION",
    "QUALITY_RECOMMENDATIONS_VERSION",
    "QUALITY_SCORING_VERSION",
    "AssessmentTarget",
    "BlurAssessment",
    "BlurThresholds",
    "BlurTier",
    "BrightnessAssessment",
    "BrightnessClassification",
    "BrightnessThresholds",
    "CalibrationStatus",
    "ColorOrder",
    "ContrastAssessment",
    "ContrastClassification",
    "ContrastThresholds",
    "GlareCluster",
    "OverexposureAssessment",
    "OverexposureClassification",
    "OverexposureThresholds",
    "QualityAssessmentReport",
    "QualityCap",
    "QualityRecommendation",
    "QualityScoreResult",
    "QualityScoringConfig",
    "QualitySubScores",
    "QualityTier",
    "RecommendationCategory",
    "RecommendationDimension",
    "RecommendationPriority",
    "SuggestedEnhancementAction",
    "assess_blur",
    "assess_brightness",
    "assess_contrast",
    "assess_document_quality",
    "assess_overexposure",
    "compute_quality_score",
    "generate_quality_recommendations",
    "resize_to_max_edge",
    "to_luminance",
    "to_luminance_uint8",
    "validate_image_array",
]
