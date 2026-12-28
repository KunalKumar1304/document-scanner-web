"""Stateless quality assessment orchestrator (Phase 9 Stage 2, F111–F116).

Converts the validated input image to canonical BT.601 luminance exactly once,
executes all four Stage 1 primitives on the shared luminance buffer without
mutating caller input, composes the provisional F115 score, and generates
evidence-linked F116 recommendations.

Free of FastAPI, Pydantic, session/storage, detection, enhancement, OCR, ML, and
GPU dependencies.
"""

from __future__ import annotations

import numpy as np

from app.quality.blur import assess_blur
from app.quality.brightness import assess_brightness
from app.quality.contrast import assess_contrast
from app.quality.luminance import ColorOrder, to_luminance
from app.quality.overexposure import assess_overexposure
from app.quality.recommendations import generate_quality_recommendations
from app.quality.schemas import AssessmentTarget, QualityAssessmentReport
from app.quality.scoring import compute_quality_score
from app.quality.thresholds import (
    DEFAULT_BLUR_THRESHOLDS,
    DEFAULT_BRIGHTNESS_THRESHOLDS,
    DEFAULT_CONTRAST_THRESHOLDS,
    DEFAULT_OVEREXPOSURE_THRESHOLDS,
    DEFAULT_QUALITY_SCORING_CONFIG,
    QUALITY_PRIMITIVES_VERSION,
    QUALITY_RECOMMENDATIONS_VERSION,
    BlurThresholds,
    BrightnessThresholds,
    ContrastThresholds,
    OverexposureThresholds,
    QualityScoringConfig,
)

_VALID_TARGETS: frozenset[str] = frozenset({"original", "warped"})


def assess_document_quality(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
    target: AssessmentTarget | None = None,
    blur_thresholds: BlurThresholds = DEFAULT_BLUR_THRESHOLDS,
    brightness_thresholds: BrightnessThresholds = DEFAULT_BRIGHTNESS_THRESHOLDS,
    overexposure_thresholds: OverexposureThresholds = DEFAULT_OVEREXPOSURE_THRESHOLDS,
    contrast_thresholds: ContrastThresholds = DEFAULT_CONTRAST_THRESHOLDS,
    scoring_config: QualityScoringConfig = DEFAULT_QUALITY_SCORING_CONFIG,
) -> QualityAssessmentReport:
    """Run full stateless document quality assessment (F111–F116) on an image.

    Converts ``image`` to canonical ``float32`` luminance exactly once and reuses
    the shared buffer across all four Stage 1 primitives. Never mutates ``image``.
    """
    if target is not None and target not in _VALID_TARGETS:
        raise ValueError(
            f"Unsupported target {target!r}; expected 'original', 'warped', or None."
        )

    luminance = to_luminance(image, color_order=color_order)
    height, width = luminance.shape

    blur = assess_blur(luminance, thresholds=blur_thresholds)
    brightness = assess_brightness(luminance, thresholds=brightness_thresholds)
    overexposure = assess_overexposure(luminance, thresholds=overexposure_thresholds)
    contrast = assess_contrast(luminance, thresholds=contrast_thresholds)

    composite = compute_quality_score(
        blur,
        brightness,
        overexposure,
        contrast,
        config=scoring_config,
    )
    recommendations = generate_quality_recommendations(
        blur,
        brightness,
        overexposure,
        contrast,
        composite,
        config=scoring_config,
        brightness_thresholds=brightness_thresholds,
    )

    return QualityAssessmentReport(
        width=width,
        height=height,
        target=target,
        blur=blur,
        brightness=brightness,
        overexposure=overexposure,
        contrast=contrast,
        composite=composite,
        recommendations=recommendations,
        algorithm_version=QUALITY_PRIMITIVES_VERSION,
        scoring_config_version=scoring_config.config_version,
        recommendations_version=QUALITY_RECOMMENDATIONS_VERSION,
        is_provisional=scoring_config.is_provisional,
        is_calibrated=scoring_config.is_calibrated,
        calibration_status=scoring_config.calibration_status,
    )
