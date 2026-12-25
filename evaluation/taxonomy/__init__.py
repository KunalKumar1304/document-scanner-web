"""Evaluation taxonomy definitions for Document Scanner App V2."""

from .definitions import (
    OUTCOME_ALIAS_MAP,
    VALID_GT_DENOMINATOR_OUTCOMES,
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    DenominatorMembership,
    EvaluationOutcome,
    GeometryValidity,
    ImageValidity,
    MendeleyStratum,
    Midv500PopulationScope,
    Midv500Stratum,
    SampleCategory,
    classify_denominator_membership,
    normalize_outcome_label,
)

__all__ = [
    "DatasetId",
    "Midv500Stratum",
    "Midv500PopulationScope",
    "MendeleyStratum",
    "SampleCategory",
    "GeometryValidity",
    "ImageValidity",
    "AnnotationValidity",
    "AnnotationCoordinateSpace",
    "EvaluationOutcome",
    "DenominatorMembership",
    "VALID_GT_DENOMINATOR_OUTCOMES",
    "OUTCOME_ALIAS_MAP",
    "normalize_outcome_label",
    "classify_denominator_membership",
]
