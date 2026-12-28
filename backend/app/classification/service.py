"""Stateless classical document classification service (Phase 9 Stage 3, F117–F121).

Operates independently of document boundary detection, FastAPI, Pydantic, session
storage, OCR, learned models, and GPU dependencies. Does NOT implement F122
confidence estimation or API-12 integration (deferred to Stage 4).
"""

from __future__ import annotations

import numpy as np

from app.classification.features import extract_document_features
from app.classification.rules import score_document_classes
from app.classification.schemas import (
    DEFAULT_CLASSIFICATION_CONFIG,
    ClassificationConfig,
    DocumentClassificationResult,
)
from app.quality.luminance import ColorOrder


def classify_document(
    image: np.ndarray,
    *,
    color_order: ColorOrder = "BGR",
    config: ClassificationConfig = DEFAULT_CLASSIFICATION_CONFIG,
) -> DocumentClassificationResult:
    """Classify a document image into one of the seven exact SRS v1.3 labels.

    Extracts deterministic classical CV features without mutating ``image`` and
    returns all seven raw heuristic scores (``score_kind="heuristic_rule_score"``),
    rule contributions, and diagnostic features. Scores remain provisional and
    uncalibrated and are NOT probabilities or F122 confidence estimates.
    """
    features = extract_document_features(
        image,
        color_order=color_order,
        config=config,
    )
    label, selected_score, class_scores, fallback_reason = score_document_classes(
        features,
        config=config,
    )
    geom = features.geometry
    return DocumentClassificationResult(
        label=label,
        selected_raw_score=selected_score,
        class_scores=class_scores,
        fallback_reason=fallback_reason,
        features=features,
        original_width=geom.original_width,
        original_height=geom.original_height,
        working_width=geom.working_width,
        working_height=geom.working_height,
        scale_factor=geom.scale_factor,
        is_blank_or_low_info=features.is_blank_or_low_info,
        score_kind="heuristic_rule_score",
        feature_version=features.feature_version,
        is_provisional=config.is_provisional,
        is_calibrated=config.is_calibrated,
        calibration_status=config.calibration_status,
    )
