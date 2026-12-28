"""Composite document quality scoring (Phase 9 Stage 2, F115, SRS v1.3 §18.1).

Computes a deterministic, uncalibrated 0–100 score using:
``Q = 100 * sum(w_i * s_i)`` across blur, contrast, brightness, and overexposure
normalized sub-scores, subject to evidence-backed critical penalty caps.

Important safety invariants:
- Sub-scores are preserved verbatim (including ``None``); weights are never
  silently renormalized when a required input is unavailable.
- Widespread overexposure does NOT trigger a critical cap by itself; a critical
  overexposure cap requires explicit content-clipping evidence
  (``overexposure.text_region_clipped``).
- Uniform/blank or tiny inputs return ``score=None`` and ``tier="Indeterminate"``.
- Scores remain explicitly provisional and uncalibrated (``is_calibrated=False``).
"""

from __future__ import annotations

import math

from app.quality.schemas import (
    BlurAssessment,
    BrightnessAssessment,
    ContrastAssessment,
    OverexposureAssessment,
    QualityCap,
    QualityScoreResult,
    QualitySubScores,
    QualityTier,
)
from app.quality.thresholds import (
    DEFAULT_QUALITY_SCORING_CONFIG,
    QualityScoringConfig,
)


def _validate_optional_unit_score(name: str, value: float | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"{name} sub-score must be a finite float in [0, 1] or None, "
            f"got {type(value).__name__}."
        )
    result = float(value)
    if not math.isfinite(result) or not (0.0 <= result <= 1.0):
        raise ValueError(f"{name} sub-score must be in [0, 1], got {result}.")
    return result


def _assign_tier(score: float, config: QualityScoringConfig) -> QualityTier:
    if score >= config.excellent_min_score:
        return "Excellent"
    if score >= config.good_min_score:
        return "Good"
    if score >= config.fair_min_score:
        return "Fair"
    return "Poor"


def _evaluate_critical_caps(
    blur: BlurAssessment,
    overexposure: OverexposureAssessment,
    config: QualityScoringConfig,
) -> tuple[QualityCap, ...]:
    """Evaluate evidence-backed critical caps for valid non-indeterminate inputs."""
    caps: list[QualityCap] = []

    if blur.tier == "Blurry":
        caps.append(
            QualityCap(
                code="critical_blur",
                cap_value=config.critical_blur_cap,
                evidence_keys=(
                    "blur.tier",
                    "blur.laplacian_variance",
                    "blur.normalized_score",
                ),
                reason=(
                    f"Severe blur detected (tier='Blurry', "
                    f"laplacian_variance={blur.laplacian_variance:.2f}); "
                    f"score capped at {config.critical_blur_cap:.1f} (provisional)."
                ),
            )
        )

    # Do not cap solely on is_widespread_overexposure=True (e.g., blank white pages
    # or unclipped white backgrounds). Require explicit content-clipping evidence.
    if (
        overexposure.is_widespread_overexposure
        and not overexposure.likely_white_background
        and overexposure.text_region_clipped
    ):
        caps.append(
            QualityCap(
                code="critical_widespread_content_clipping",
                cap_value=config.critical_widespread_overexposure_cap,
                evidence_keys=(
                    "overexposure.is_widespread_overexposure",
                    "overexposure.text_region_clipped",
                    "overexposure.text_overlapping_glare_count",
                    "overexposure.interior_saturated_percent",
                ),
                reason=(
                    "Widespread overexposure overlaps meaningful content "
                    f"({overexposure.interior_saturated_percent:.1f}% interior "
                    f"saturation, {overexposure.text_overlapping_glare_count} "
                    "text-overlapping cluster(s)); score capped at "
                    f"{config.critical_widespread_overexposure_cap:.1f} (provisional)."
                ),
            )
        )
    elif overexposure.text_region_clipped:
        caps.append(
            QualityCap(
                code="critical_text_region_glare",
                cap_value=config.critical_text_glare_cap,
                evidence_keys=(
                    "overexposure.text_region_clipped",
                    "overexposure.text_overlapping_glare_count",
                    "overexposure.localized_glare_cluster_count",
                ),
                reason=(
                    "Localized glare overlaps text-bearing regions "
                    f"({overexposure.text_overlapping_glare_count} cluster(s)); "
                    f"score capped at {config.critical_text_glare_cap:.1f} "
                    "(provisional)."
                ),
            )
        )

    caps.sort(key=lambda cap: (cap.cap_value, cap.code))
    return tuple(caps)


def compute_quality_score(
    blur: BlurAssessment,
    brightness: BrightnessAssessment,
    overexposure: OverexposureAssessment,
    contrast: ContrastAssessment,
    *,
    config: QualityScoringConfig = DEFAULT_QUALITY_SCORING_CONFIG,
) -> QualityScoreResult:
    """Compose Stage 1 assessments into a deterministic provisional quality score."""
    blur_s = _validate_optional_unit_score("blur", blur.normalized_score)
    brightness_s = _validate_optional_unit_score(
        "brightness", brightness.normalized_score
    )
    overexp_s = _validate_optional_unit_score(
        "overexposure", overexposure.normalized_score
    )
    contrast_s = _validate_optional_unit_score("contrast", contrast.normalized_score)

    sub_scores = QualitySubScores(
        blur=blur_s,
        brightness=brightness_s,
        overexposure=overexp_s,
        contrast=contrast_s,
    )
    weights = (
        ("blur", config.blur_weight),
        ("contrast", config.contrast_weight),
        ("brightness", config.brightness_weight),
        ("overexposure", config.overexposure_weight),
    )

    indeterminate_reasons: list[str] = []
    if blur.is_too_small:
        indeterminate_reasons.append("blur.is_too_small")
    if blur.is_flat:
        indeterminate_reasons.append("blur.is_flat")
    if contrast.is_blank_or_uniform:
        indeterminate_reasons.append("contrast.is_blank_or_uniform")
    if blur_s is None:
        indeterminate_reasons.append("blur.normalized_score_unavailable")
    if brightness_s is None:
        indeterminate_reasons.append("brightness.normalized_score_unavailable")
    if overexp_s is None:
        indeterminate_reasons.append("overexposure.normalized_score_unavailable")
    if contrast_s is None:
        indeterminate_reasons.append("contrast.normalized_score_unavailable")

    if indeterminate_reasons:
        return QualityScoreResult(
            sub_scores=sub_scores,
            raw_weighted_score=None,
            score=None,
            applied_caps=(),
            tier="Indeterminate",
            is_indeterminate=True,
            indeterminate_reasons=tuple(indeterminate_reasons),
            weights=weights,
            config_version=config.config_version,
            is_provisional=config.is_provisional,
            is_calibrated=config.is_calibrated,
            calibration_status=config.calibration_status,
        )

    assert blur_s is not None
    assert brightness_s is not None
    assert overexp_s is not None
    assert contrast_s is not None

    weighted_unit = (
        config.blur_weight * blur_s
        + config.contrast_weight * contrast_s
        + config.brightness_weight * brightness_s
        + config.overexposure_weight * overexp_s
    )
    raw_weighted = max(0.0, min(100.0, 100.0 * weighted_unit))

    applied_caps = _evaluate_critical_caps(blur, overexposure, config)
    if applied_caps:
        final_score = min(raw_weighted, *(cap.cap_value for cap in applied_caps))
    else:
        final_score = raw_weighted
    final_score = max(0.0, min(100.0, final_score))

    return QualityScoreResult(
        sub_scores=sub_scores,
        raw_weighted_score=raw_weighted,
        score=final_score,
        applied_caps=applied_caps,
        tier=_assign_tier(final_score, config),
        is_indeterminate=False,
        indeterminate_reasons=(),
        weights=weights,
        config_version=config.config_version,
        is_provisional=config.is_provisional,
        is_calibrated=config.is_calibrated,
        calibration_status=config.calibration_status,
    )
