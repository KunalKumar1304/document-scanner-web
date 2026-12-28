"""Training-free classical document classification package (Phase 9 Stage 3).

Provides deterministic, explainable feature extraction and seven-class heuristic
classification (F117–F121, SRS v1.3 §19). Independent of OCR, boundary detection,
FastAPI, Pydantic, learned models, and GPU dependencies.

F122 confidence estimation, uncertainty gating, API-12, and frontend integration
remain deferred to Stage 4.
"""

from app.classification.features import extract_document_features
from app.classification.rules import score_document_classes
from app.classification.schemas import (
    CLASSIFICATION_FEATURE_VERSION,
    DEFAULT_CALIBRATION_STATUS,
    DEFAULT_CLASSIFICATION_CONFIG,
    DOCUMENT_CLASSES,
    SPECIFIC_DOCUMENT_CLASSES,
    CalibrationStatus,
    ClassificationConfig,
    ClassScore,
    DocumentClassificationResult,
    DocumentClassLabel,
    DocumentFeatures,
    FallbackReason,
    GeometricFeatures,
    LayoutFeatures,
    OrientationKind,
    RuleContribution,
    ScoreKind,
    StructuralFeatures,
)
from app.classification.service import classify_document

__all__ = [
    "CLASSIFICATION_FEATURE_VERSION",
    "DEFAULT_CALIBRATION_STATUS",
    "DEFAULT_CLASSIFICATION_CONFIG",
    "DOCUMENT_CLASSES",
    "SPECIFIC_DOCUMENT_CLASSES",
    "CalibrationStatus",
    "ClassScore",
    "ClassificationConfig",
    "DocumentClassLabel",
    "DocumentClassificationResult",
    "DocumentFeatures",
    "FallbackReason",
    "GeometricFeatures",
    "LayoutFeatures",
    "OrientationKind",
    "RuleContribution",
    "ScoreKind",
    "StructuralFeatures",
    "classify_document",
    "extract_document_features",
    "score_document_classes",
]
