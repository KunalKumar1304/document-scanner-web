"""Evidence-linked quality recommendations (Phase 9 Stage 2, F116, SRS v1.3 §18.1).

Maps triggered diagnostic warnings, sub-scores below ``config.good_subscore_min``,
localized-glare evidence, and indeterminate inputs to deterministic, priority-ordered
capture advice and optional supported enhancement actions.

No enhancement action is auto-applied, no unsupported preset (such as ``"receipt"``)
is emitted, and no recommendation claims digital enhancement can recover lost focus
detail or irreversibly clipped highlights.
"""

from __future__ import annotations

from app.quality.schemas import (
    BlurAssessment,
    BrightnessAssessment,
    ContrastAssessment,
    OverexposureAssessment,
    QualityRecommendation,
    QualityScoreResult,
    RecommendationPriority,
    SuggestedEnhancementAction,
)
from app.quality.thresholds import (
    DEFAULT_BRIGHTNESS_THRESHOLDS,
    DEFAULT_QUALITY_SCORING_CONFIG,
    BrightnessThresholds,
    QualityScoringConfig,
)

_PRIORITY_ORDER: dict[RecommendationPriority, int] = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
}

_BLUR_LOSS_NOTE = (
    "Sharpening may improve perceived edge contrast slightly but cannot recover "
    "detail irreversibly lost to motion blur or out-of-focus capture."
)
_CLIPPING_LOSS_NOTE = (
    "Reducing brightness or adjusting tone cannot reconstruct pixels that were "
    "irreversibly clipped during capture."
)


def _add_blur_recommendations(
    recs: list[QualityRecommendation],
    blur: BlurAssessment,
    *,
    good_min: float,
    allow_enhancements: bool,
) -> None:
    if blur.is_too_small or blur.is_flat or blur.normalized_score is None:
        return
    if not (blur.warning or blur.normalized_score < good_min):
        return

    if blur.warning:
        recs.append(
            QualityRecommendation(
                id="blur_capture_severe",
                dimension="blur",
                category="capture_advice",
                priority="critical",
                message=(
                    "Capture appears blurry. Hold the camera steady to avoid "
                    "movement, refocus squarely on the document text, and rescan."
                ),
                evidence_keys=(
                    "blur.tier",
                    "blur.warning",
                    "blur.laplacian_variance",
                    "blur.normalized_score",
                ),
                irreversible_loss_note=_BLUR_LOSS_NOTE,
            )
        )
    else:
        recs.append(
            QualityRecommendation(
                id="blur_capture_soft",
                dimension="blur",
                category="capture_advice",
                priority="medium",
                message=(
                    "Capture is slightly soft. Brace the camera, avoid movement, "
                    "confirm focus lock, and rescan if small text is hard to read."
                ),
                evidence_keys=(
                    "blur.tier",
                    "blur.laplacian_variance",
                    "blur.normalized_score",
                ),
                irreversible_loss_note=_BLUR_LOSS_NOTE,
            )
        )

    if allow_enhancements:
        recs.append(
            QualityRecommendation(
                id="blur_optional_sharpen",
                dimension="blur",
                category="enhancement_action",
                priority="low",
                message=(
                    "Optionally apply mild sharpening to accentuate remaining edges. "
                    "Rescanning is preferred when focus detail is missing."
                ),
                evidence_keys=(
                    "blur.tier",
                    "blur.laplacian_variance",
                    "blur.normalized_score",
                ),
                suggested_action=SuggestedEnhancementAction(
                    action_id="apply_sharpen_mild",
                    label="Apply mild sharpening (optional)",
                    params=(("mode", "original"), ("sharpen", 0.4)),
                ),
                irreversible_loss_note=_BLUR_LOSS_NOTE,
            )
        )


def _add_brightness_recommendations(
    recs: list[QualityRecommendation],
    brightness: BrightnessAssessment,
    *,
    good_min: float,
    brightness_thresholds: BrightnessThresholds,
    allow_enhancements: bool,
) -> None:
    start_count = len(recs)
    needs_attention = brightness.warning or brightness.normalized_score < good_min
    if not needs_attention:
        return

    if brightness.is_too_dark:
        recs.append(
            QualityRecommendation(
                id="brightness_capture_underexposed",
                dimension="brightness",
                category="capture_advice",
                priority="high",
                message=(
                    "Image is underexposed. Move to brighter, even lighting and "
                    "rescan without casting shadows over the page."
                ),
                evidence_keys=(
                    "brightness.classification",
                    "brightness.is_too_dark",
                    "brightness.mean",
                    "brightness.normalized_score",
                ),
            )
        )
        if allow_enhancements:
            recs.append(
                QualityRecommendation(
                    id="brightness_enhance_brighten_strong",
                    dimension="brightness",
                    category="enhancement_action",
                    priority="medium",
                    message="Optionally raise brightness to improve readability.",
                    evidence_keys=(
                        "brightness.is_too_dark",
                        "brightness.mean",
                        "brightness.normalized_score",
                    ),
                    suggested_action=SuggestedEnhancementAction(
                        action_id="apply_brightness_boost",
                        label="Increase brightness (+25)",
                        params=(("mode", "original"), ("brightness", 25.0)),
                    ),
                )
            )
    elif brightness.mean < brightness_thresholds.optimal_mean_min:
        recs.append(
            QualityRecommendation(
                id="brightness_capture_dim",
                dimension="brightness",
                category="capture_advice",
                priority="medium",
                message=(
                    "Lighting is slightly dim. Add even ambient light to improve "
                    "scan clarity."
                ),
                evidence_keys=(
                    "brightness.classification",
                    "brightness.mean",
                    "brightness.normalized_score",
                ),
            )
        )
        if allow_enhancements:
            recs.append(
                QualityRecommendation(
                    id="brightness_enhance_brighten_mild",
                    dimension="brightness",
                    category="enhancement_action",
                    priority="low",
                    message="Optionally apply a mild brightness increase.",
                    evidence_keys=(
                        "brightness.mean",
                        "brightness.normalized_score",
                    ),
                    suggested_action=SuggestedEnhancementAction(
                        action_id="apply_brightness_mild_boost",
                        label="Increase brightness (+15)",
                        params=(("mode", "original"), ("brightness", 15.0)),
                    ),
                )
            )

    if brightness.is_too_bright:
        recs.append(
            QualityRecommendation(
                id="brightness_capture_overbright",
                dimension="brightness",
                category="capture_advice",
                priority="high",
                message=(
                    "Image is excessively bright. Reduce exposure or avoid direct "
                    "light sources and rescan to preserve subtle print."
                ),
                evidence_keys=(
                    "brightness.classification",
                    "brightness.is_too_bright",
                    "brightness.mean",
                    "brightness.normalized_score",
                ),
                irreversible_loss_note=_CLIPPING_LOSS_NOTE,
            )
        )
        if allow_enhancements:
            recs.append(
                QualityRecommendation(
                    id="brightness_enhance_darken",
                    dimension="brightness",
                    category="enhancement_action",
                    priority="medium",
                    message=(
                        "Optionally reduce brightness to tone down overall exposure. "
                        "Clipped bright detail cannot be recovered."
                    ),
                    evidence_keys=(
                        "brightness.is_too_bright",
                        "brightness.mean",
                        "brightness.normalized_score",
                    ),
                    suggested_action=SuggestedEnhancementAction(
                        action_id="apply_brightness_reduce",
                        label="Reduce brightness (-20)",
                        params=(("mode", "original"), ("brightness", -20.0)),
                    ),
                    irreversible_loss_note=_CLIPPING_LOSS_NOTE,
                )
            )
    elif (
        brightness.mean > brightness_thresholds.optimal_mean_max
        and brightness.normalized_score < good_min
    ):
        recs.append(
            QualityRecommendation(
                id="brightness_capture_bright",
                dimension="brightness",
                category="capture_advice",
                priority="medium",
                message=(
                    "Image is slightly over-bright. Avoid direct glare or lower "
                    "exposure when capturing again."
                ),
                evidence_keys=(
                    "brightness.classification",
                    "brightness.mean",
                    "brightness.normalized_score",
                ),
                irreversible_loss_note=_CLIPPING_LOSS_NOTE,
            )
        )
        if allow_enhancements:
            recs.append(
                QualityRecommendation(
                    id="brightness_enhance_darken_mild",
                    dimension="brightness",
                    category="enhancement_action",
                    priority="low",
                    message=(
                        "Optionally apply a mild brightness reduction; clipped "
                        "detail cannot be recovered."
                    ),
                    evidence_keys=(
                        "brightness.mean",
                        "brightness.normalized_score",
                    ),
                    suggested_action=SuggestedEnhancementAction(
                        action_id="apply_brightness_mild_reduce",
                        label="Reduce brightness (-10)",
                        params=(("mode", "original"), ("brightness", -10.0)),
                    ),
                    irreversible_loss_note=_CLIPPING_LOSS_NOTE,
                )
            )

    if brightness.is_uneven:
        recs.append(
            QualityRecommendation(
                id="brightness_capture_uneven",
                dimension="brightness",
                category="capture_advice",
                priority="high",
                message=(
                    "Illumination is uneven across the document. Use diffused light "
                    "and avoid casting shadows across the page."
                ),
                evidence_keys=(
                    "brightness.is_uneven",
                    "brightness.local_mean_std",
                    "brightness.local_range",
                    "brightness.normalized_score",
                ),
            )
        )
        if allow_enhancements:
            recs.append(
                QualityRecommendation(
                    id="brightness_enhance_shadow_correction",
                    dimension="brightness",
                    category="enhancement_action",
                    priority="medium",
                    message=(
                        "Optionally enable shadow correction to balance uneven "
                        "background illumination."
                    ),
                    evidence_keys=(
                        "brightness.is_uneven",
                        "brightness.local_mean_std",
                        "brightness.normalized_score",
                    ),
                    suggested_action=SuggestedEnhancementAction(
                        action_id="apply_shadow_correction",
                        label="Enable shadow correction",
                        params=(("mode", "original"), ("shadow", True)),
                    ),
                )
            )

    # Guarantee coverage when mild tile variation alone pushes sub-score < good_min.
    if len(recs) == start_count and brightness.normalized_score < good_min:
        recs.append(
            QualityRecommendation(
                id="brightness_capture_mild_uneven",
                dimension="brightness",
                category="capture_advice",
                priority="low",
                message=(
                    "Minor illumination variation detected across the page. "
                    "Use more even lighting during capture for best consistency."
                ),
                evidence_keys=(
                    "brightness.local_mean_std",
                    "brightness.normalized_score",
                ),
            )
        )


def _add_overexposure_recommendations(
    recs: list[QualityRecommendation],
    overexposure: OverexposureAssessment,
    *,
    good_min: float,
    is_blank_flat: bool,
) -> None:
    if is_blank_flat and not (
        overexposure.has_localized_glare
        or overexposure.localized_glare_cluster_count > 0
        or overexposure.text_region_clipped
    ):
        return

    start_count = len(recs)
    has_localized = (
        overexposure.has_localized_glare
        or overexposure.localized_glare_cluster_count > 0
    )

    if overexposure.text_region_clipped:
        evidence = [
            "overexposure.text_region_clipped",
            "overexposure.text_overlapping_glare_count",
            "overexposure.localized_glare_cluster_count",
        ]
        if overexposure.is_widespread_overexposure:
            evidence.append("overexposure.is_widespread_overexposure")
            evidence.append("overexposure.interior_saturated_percent")
        recs.append(
            QualityRecommendation(
                id="overexposure_capture_text_clipping",
                dimension="overexposure",
                category="capture_advice",
                priority="critical",
                message=(
                    "Bright glare or overexposure overlaps text-bearing regions. "
                    "Disable flash, tilt the document or camera slightly to move "
                    "reflections off the text, and rescan."
                ),
                evidence_keys=tuple(evidence),
                irreversible_loss_note=_CLIPPING_LOSS_NOTE,
            )
        )
    elif overexposure.is_widespread_overexposure:
        recs.append(
            QualityRecommendation(
                id="overexposure_capture_widespread",
                dimension="overexposure",
                category="capture_advice",
                priority="high",
                message=(
                    "Widespread near-saturated highlights were detected without "
                    "confirmed text-region clipping. Disable flash, lower exposure "
                    "or avoid direct light, and confirm no content was washed out."
                ),
                evidence_keys=(
                    "overexposure.is_widespread_overexposure",
                    "overexposure.interior_saturated_percent",
                    "overexposure.warning",
                ),
                irreversible_loss_note=_CLIPPING_LOSS_NOTE,
            )
        )

    # S2-R01 invariant: emit lower-priority capture advice for localized glare
    # outside text regions even when warning=False and normalized_score >= 0.70.
    if has_localized and not overexposure.text_region_clipped:
        recs.append(
            QualityRecommendation(
                id="overexposure_capture_localized_glare",
                dimension="overexposure",
                category="capture_advice",
                priority="low",
                message=(
                    "Localized bright glare was detected outside text-bearing "
                    "regions (no text clipping detected). Reposition or tilt the "
                    "document slightly to reduce the reflection before scanning."
                ),
                evidence_keys=(
                    "overexposure.has_localized_glare",
                    "overexposure.localized_glare_cluster_count",
                    "overexposure.text_region_clipped",
                ),
            )
        )

    if len(recs) == start_count and (
        overexposure.warning or overexposure.normalized_score < good_min
    ):
        recs.append(
            QualityRecommendation(
                id="overexposure_capture_saturation",
                dimension="overexposure",
                category="capture_advice",
                priority="medium",
                message=(
                    "Elevated highlight saturation detected. Reduce direct lighting "
                    "or exposure slightly when rescanning."
                ),
                evidence_keys=(
                    "overexposure.interior_saturated_percent",
                    "overexposure.normalized_score",
                ),
                irreversible_loss_note=_CLIPPING_LOSS_NOTE,
            )
        )


def _add_contrast_recommendations(
    recs: list[QualityRecommendation],
    contrast: ContrastAssessment,
    *,
    good_min: float,
    allow_enhancements: bool,
) -> None:
    if contrast.is_blank_or_uniform or contrast.normalized_score is None:
        return
    needs_attention = (
        contrast.warning
        or contrast.is_low_local_contrast
        or contrast.normalized_score < good_min
    )
    if not needs_attention:
        return

    capture_evidence = ["contrast.classification", "contrast.normalized_score"]
    if contrast.is_low_dynamic_range:
        capture_evidence.append("contrast.dynamic_range")
    if contrast.is_low_rms:
        capture_evidence.append("contrast.rms_contrast")
    if contrast.is_low_separation:
        capture_evidence.append("contrast.text_background_delta")
    if contrast.is_low_local_contrast:
        capture_evidence.append("contrast.local_contrast_median")

    recs.append(
        QualityRecommendation(
            id="contrast_capture_low",
            dimension="contrast",
            category="capture_advice",
            priority="high" if contrast.warning else "medium",
            message=(
                "Document contrast is low. Flatten the page, reduce haze or glare, "
                "and capture under even diffused lighting."
            ),
            evidence_keys=tuple(capture_evidence),
        )
    )

    if not allow_enhancements:
        return

    recs.append(
        QualityRecommendation(
            id="contrast_enhance_clahe",
            dimension="contrast",
            category="enhancement_action",
            priority="medium" if contrast.warning else "low",
            message=(
                "Optionally enable CLAHE local contrast enhancement to improve "
                "readability of faint print while preserving colour."
            ),
            evidence_keys=tuple(capture_evidence),
            suggested_action=SuggestedEnhancementAction(
                action_id="apply_clahe",
                label="Enable CLAHE contrast enhancement",
                params=(
                    ("mode", "original"),
                    ("clahe", True),
                    ("clahe_clip_limit", 2.0),
                ),
            ),
        )
    )

    if contrast.is_low_separation:
        recs.append(
            QualityRecommendation(
                id="contrast_enhance_adaptive_threshold",
                dimension="contrast",
                category="enhancement_action",
                priority="medium",
                message=(
                    "Text-to-background separation is low. Optionally apply adaptive "
                    "thresholding for monochrome legibility (note: removes colour)."
                ),
                evidence_keys=(
                    "contrast.is_low_separation",
                    "contrast.text_background_delta",
                    "contrast.normalized_score",
                ),
                suggested_action=SuggestedEnhancementAction(
                    action_id="apply_adaptive_threshold",
                    label="Apply adaptive thresholding (optional)",
                    params=(
                        ("mode", "adaptive_threshold"),
                        ("adaptive_c", 10.0),
                    ),
                ),
            )
        )


def generate_quality_recommendations(
    blur: BlurAssessment,
    brightness: BrightnessAssessment,
    overexposure: OverexposureAssessment,
    contrast: ContrastAssessment,
    composite: QualityScoreResult,
    *,
    config: QualityScoringConfig = DEFAULT_QUALITY_SCORING_CONFIG,
    brightness_thresholds: BrightnessThresholds = DEFAULT_BRIGHTNESS_THRESHOLDS,
) -> tuple[QualityRecommendation, ...]:
    """Generate deterministic, priority-ordered, evidence-linked recommendations."""
    recs: list[QualityRecommendation] = []
    good_min = config.good_subscore_min
    is_blank_flat = blur.is_flat and contrast.is_blank_or_uniform
    allow_enhancements = not composite.is_indeterminate

    if blur.is_too_small:
        recs.append(
            QualityRecommendation(
                id="input_image_too_small",
                dimension="input",
                category="capture_advice",
                priority="high",
                message=(
                    "Image dimensions are too small for reliable sharpness scoring. "
                    "Recapture or provide a higher-resolution image."
                ),
                evidence_keys=(
                    "blur.is_too_small",
                    "blur.original_width",
                    "blur.original_height",
                ),
            )
        )
    elif is_blank_flat or blur.is_flat or contrast.is_blank_or_uniform:
        recs.append(
            QualityRecommendation(
                id="input_blank_or_uniform",
                dimension="input",
                category="capture_advice",
                priority="medium",
                message=(
                    "Image appears blank or uniform with insufficient detail for "
                    "composite quality scoring. Confirm the intended document page "
                    "is inside the frame and recapture if needed."
                ),
                evidence_keys=("blur.is_flat", "contrast.is_blank_or_uniform"),
            )
        )

    _add_blur_recommendations(
        recs,
        blur,
        good_min=good_min,
        allow_enhancements=allow_enhancements,
    )
    _add_brightness_recommendations(
        recs,
        brightness,
        good_min=good_min,
        brightness_thresholds=brightness_thresholds,
        allow_enhancements=allow_enhancements,
    )
    _add_overexposure_recommendations(
        recs,
        overexposure,
        good_min=good_min,
        is_blank_flat=is_blank_flat,
    )
    _add_contrast_recommendations(
        recs,
        contrast,
        good_min=good_min,
        allow_enhancements=allow_enhancements,
    )

    recs.sort(key=lambda rec: (_PRIORITY_ORDER[rec.priority], rec.id))
    return tuple(recs)
