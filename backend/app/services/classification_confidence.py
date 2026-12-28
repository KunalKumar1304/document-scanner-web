"""Heuristic classification confidence & uncertainty evaluation (Stage 4, F122).

Placed in ``backend/app/services/classification_confidence.py`` (rather than adding
a file inside ``backend/app/classification/``) so all seven frozen Stage 3 modules
and ``backend/tests/test_classification.py`` (which asserts ``len(py_files) == 7``)
remain byte-for-byte unmodified while reusing Stage 3 outputs with zero duplication.

Terminology invariant (SRS v1.3 §19.1):
- ``classification_score``: raw class-specific heuristic score in ``[0.0, 1.0]``.
- ``confidence_estimate``: normalized heuristic certainty indicator in ``[0.0, 1.0]``
  derived from top-1 score strength and top-1 vs. top-2 margin.
- NOT a calibrated probability (no ``probability`` field is exposed).
- Provisional SRS uncertainty gates: ``confidence_estimate < 0.55`` or
  ``margin < 0.12`` (explicitly uncalibrated).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from app.classification.schemas import (
    DEFAULT_CALIBRATION_STATUS,
    CalibrationStatus,
    ClassScore,
    DocumentClassificationResult,
    DocumentClassLabel,
    FallbackReason,
    RuleContribution,
)

CLASSIFICATION_CONFIDENCE_VERSION = "classification-confidence-v1"
ConfidenceKind = Literal["heuristic_estimate"]
PROVISIONAL_CONFIDENCE_NOTE = (
    "Heuristic estimate derived from raw classical CV rule score strength and "
    "top-two margin. Provisional and uncalibrated; NOT a calibrated probability."
)


def _clamp01(value: float) -> float:
    if value <= 0.0:
        return 0.0
    if value >= 1.0:
        return 1.0
    return float(value)


def _require_finite_number(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number, not {type(value).__name__}.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite, got {result}.")
    return result


@dataclass(frozen=True)
class ConfidenceConfig:
    """Provisional F122 confidence and uncertainty-gate configuration."""

    confidence_uncertainty_threshold: float = 0.55
    margin_uncertainty_threshold: float = 0.12
    strength_weight: float = 0.65
    margin_weight: float = 0.35
    margin_saturation: float = 0.40
    fallback_confidence_cap: float = 0.49
    default_top_k: int = 3
    confidence_version: str = CLASSIFICATION_CONFIDENCE_VERSION
    is_provisional: bool = True
    is_calibrated: bool = False
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS

    def __post_init__(self) -> None:
        if type(self.is_provisional) is not bool or self.is_provisional is not True:
            raise ValueError(
                "Confidence config must remain provisional (is_provisional=True)."
            )
        if type(self.is_calibrated) is not bool or self.is_calibrated is not False:
            raise ValueError(
                "Confidence config must remain uncalibrated (is_calibrated=False)."
            )
        if self.calibration_status != DEFAULT_CALIBRATION_STATUS:
            raise ValueError(
                f"calibration_status must remain {DEFAULT_CALIBRATION_STATUS!r}."
            )
        conf_thr = _require_finite_number(
            "confidence_uncertainty_threshold", self.confidence_uncertainty_threshold
        )
        margin_thr = _require_finite_number(
            "margin_uncertainty_threshold", self.margin_uncertainty_threshold
        )
        sw = _require_finite_number("strength_weight", self.strength_weight)
        mw = _require_finite_number("margin_weight", self.margin_weight)
        sat = _require_finite_number("margin_saturation", self.margin_saturation)
        cap = _require_finite_number(
            "fallback_confidence_cap", self.fallback_confidence_cap
        )
        if not (0.0 <= conf_thr <= 1.0):
            raise ValueError("confidence_uncertainty_threshold must be in [0, 1].")
        if not (0.0 <= margin_thr <= 1.0):
            raise ValueError("margin_uncertainty_threshold must be in [0, 1].")
        if sw < 0.0 or mw < 0.0 or not math.isclose(sw + mw, 1.0, abs_tol=1e-9):
            raise ValueError("strength_weight and margin_weight must sum to 1.0.")
        if sat <= 0.0 or sat > 1.0:
            raise ValueError("margin_saturation must be in (0, 1].")
        if not (0.0 <= cap < conf_thr):
            raise ValueError(
                "fallback_confidence_cap must be in "
                "[0, confidence_uncertainty_threshold)."
            )
        if type(self.default_top_k) is not int or self.default_top_k < 1:
            raise ValueError("default_top_k must be a positive integer.")
        if (
            not isinstance(self.confidence_version, str)
            or self.confidence_version != CLASSIFICATION_CONFIDENCE_VERSION
        ):
            raise ValueError(
                f"Unsupported confidence_version {self.confidence_version!r}; "
                f"expected {CLASSIFICATION_CONFIDENCE_VERSION!r}."
            )


DEFAULT_CONFIDENCE_CONFIG = ConfidenceConfig()


@dataclass(frozen=True)
class RankedCandidate:
    """Single top-K ranked classification candidate with traceable evidence."""

    rank: int
    label: DocumentClassLabel
    classification_score: float
    evidence_summary: str
    contributions: tuple[RuleContribution, ...]


@dataclass(frozen=True)
class ClassificationConfidenceResult:
    """F122 heuristic confidence, top-K candidates, and uncertainty assessment.

    Deliberately omits any ``probability`` or calibrated-probability value.
    """

    label: DocumentClassLabel
    classification_score: float
    confidence_estimate: float
    margin: float
    is_uncertain: bool
    uncertainty_reasons: tuple[str, ...]
    top_k_candidates: tuple[RankedCandidate, ...]
    all_class_scores: tuple[ClassScore, ...]
    fallback_reason: FallbackReason | None
    confidence_kind: ConfidenceKind = "heuristic_estimate"
    confidence_version: str = CLASSIFICATION_CONFIDENCE_VERSION
    confidence_threshold: float = 0.55
    margin_threshold: float = 0.12
    provisional_note: str = PROVISIONAL_CONFIDENCE_NOTE
    is_provisional: bool = True
    is_calibrated: bool = False
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS


def _validate_top_k(top_k: int | None, config: ConfidenceConfig) -> int:
    k = config.default_top_k if top_k is None else top_k
    if type(k) is not int or k < 1:
        raise ValueError(f"top_k must be a positive integer, got {k!r}.")
    return k


def compute_confidence_from_scores(
    class_scores: tuple[ClassScore, ...] | list[ClassScore],
    *,
    selected_label: DocumentClassLabel | None = None,
    fallback_reason: FallbackReason | None = None,
    is_blank_or_low_info: bool = False,
    top_k: int | None = None,
    config: ConfidenceConfig = DEFAULT_CONFIDENCE_CONFIG,
) -> ClassificationConfidenceResult:
    """Compute bounded heuristic confidence & uncertainty without mutating inputs."""
    k = _validate_top_k(top_k, config)
    preserved_all = tuple(class_scores)
    if not preserved_all:
        fallback_lbl: DocumentClassLabel = (
            "General Documents" if selected_label is None else selected_label
        )
        return ClassificationConfidenceResult(
            label=fallback_lbl,
            classification_score=0.0,
            confidence_estimate=0.0,
            margin=0.0,
            is_uncertain=True,
            uncertainty_reasons=("no_candidates_available",),
            top_k_candidates=(),
            all_class_scores=(),
            fallback_reason=fallback_reason,
            confidence_version=config.confidence_version,
            confidence_threshold=config.confidence_uncertainty_threshold,
            margin_threshold=config.margin_uncertainty_threshold,
            is_provisional=config.is_provisional,
            is_calibrated=config.is_calibrated,
            calibration_status=config.calibration_status,
        )

    ranked_all = sorted(preserved_all, key=lambda cs: (-cs.raw_score, cs.label))
    top_k_candidates = tuple(
        RankedCandidate(
            rank=idx + 1,
            label=cs.label,
            classification_score=_clamp01(
                _require_finite_number(f"{cs.label}.raw_score", cs.raw_score)
            ),
            evidence_summary=cs.evidence_summary,
            contributions=cs.contributions,
        )
        for idx, cs in enumerate(ranked_all[: min(k, len(ranked_all))])
    )

    # Validate all scores are finite numbers even beyond top_k.
    for cs in ranked_all:
        _require_finite_number(f"{cs.label}.raw_score", cs.raw_score)

    effective_label = ranked_all[0].label if selected_label is None else selected_label
    score_lookup = {cs.label: _clamp01(float(cs.raw_score)) for cs in ranked_all}
    selected_score = score_lookup.get(
        effective_label, _clamp01(float(ranked_all[0].raw_score))
    )

    if is_blank_or_low_info:
        reason_tag = (
            fallback_reason
            if fallback_reason is not None
            else "blank_or_low_information"
        )
        return ClassificationConfidenceResult(
            label=effective_label,
            classification_score=0.0,
            confidence_estimate=0.0,
            margin=0.0,
            is_uncertain=True,
            uncertainty_reasons=(reason_tag,),
            top_k_candidates=top_k_candidates,
            all_class_scores=preserved_all,
            fallback_reason=fallback_reason,
            confidence_version=config.confidence_version,
            confidence_threshold=config.confidence_uncertainty_threshold,
            margin_threshold=config.margin_uncertainty_threshold,
            is_provisional=config.is_provisional,
            is_calibrated=config.is_calibrated,
            calibration_status=config.calibration_status,
        )

    # Compute top-two margin across competing specific classes when available so
    # the catch-all General Documents score does not mask competing-class margins.
    specific_ranked = [cs for cs in ranked_all if cs.label != "General Documents"]
    margin_pool = specific_ranked if len(specific_ranked) >= 1 else ranked_all
    top1_score = _clamp01(float(margin_pool[0].raw_score))
    if len(margin_pool) >= 2:
        top2_score = _clamp01(float(margin_pool[1].raw_score))
        margin = max(0.0, min(1.0, top1_score - top2_score))
        single_candidate = False
    else:
        margin = 0.0
        single_candidate = True

    strength_component = _clamp01(top1_score)
    margin_component = _clamp01(margin / config.margin_saturation)
    raw_estimate = _clamp01(
        config.strength_weight * strength_component
        + config.margin_weight * margin_component
    )

    reasons: list[str] = []
    if single_candidate:
        reasons.append("single_candidate_no_margin")

    is_general_fallback = effective_label == "General Documents"
    if is_general_fallback:
        confidence_estimate = min(raw_estimate, config.fallback_confidence_cap)
        if fallback_reason is not None:
            reasons.append(fallback_reason)
        else:
            reasons.append("general_documents_fallback")
    else:
        confidence_estimate = raw_estimate

    if confidence_estimate < config.confidence_uncertainty_threshold:
        reasons.append("low_confidence_estimate")
    if margin < config.margin_uncertainty_threshold:
        reasons.append("small_top_two_margin")

    # Preserve exact deduplicated order.
    dedup_reasons = tuple(dict.fromkeys(reasons))
    is_uncertain = bool(dedup_reasons)

    return ClassificationConfidenceResult(
        label=effective_label,
        classification_score=selected_score,
        confidence_estimate=confidence_estimate,
        margin=margin,
        is_uncertain=is_uncertain,
        uncertainty_reasons=dedup_reasons,
        top_k_candidates=top_k_candidates,
        all_class_scores=preserved_all,
        fallback_reason=fallback_reason,
        confidence_version=config.confidence_version,
        confidence_threshold=config.confidence_uncertainty_threshold,
        margin_threshold=config.margin_uncertainty_threshold,
        is_provisional=config.is_provisional,
        is_calibrated=config.is_calibrated,
        calibration_status=config.calibration_status,
    )


def evaluate_classification_confidence(
    result: DocumentClassificationResult,
    *,
    top_k: int | None = None,
    config: ConfidenceConfig = DEFAULT_CONFIDENCE_CONFIG,
) -> ClassificationConfidenceResult:
    """Attach F122 heuristic confidence & uncertainty metadata to a Stage 3 result."""
    return compute_confidence_from_scores(
        result.class_scores,
        selected_label=result.label,
        fallback_reason=result.fallback_reason,
        is_blank_or_low_info=result.is_blank_or_low_info,
        top_k=top_k,
        config=config,
    )
