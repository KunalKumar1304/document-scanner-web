"""Evaluation contracts, errors, metadata, and validation schemas (Stage 1)."""

from .errors import ContractValidationError, ErrorCategory, ErrorRecoverability, EvaluationError
from .metadata import (
    ComparabilityKey,
    EvaluationConfig,
    ReproducibilityInfo,
    ResultMetadata,
    RuntimeEnvironment,
)
from .records import (
    DetectionPrediction,
    DocumentQuad,
    EvaluationResult,
    EvaluationSample,
    GroundTruthAnnotation,
)
from .schemas import (
    ValidationReport,
    validate_detection_output_schema,
    validate_evaluation_input_schema,
    validate_evaluation_outcome_schema,
    validate_ground_truth_schema,
    validate_result_metadata_schema,
)

__all__ = [
    "ErrorCategory",
    "ErrorRecoverability",
    "EvaluationError",
    "ContractValidationError",
    "DocumentQuad",
    "EvaluationSample",
    "GroundTruthAnnotation",
    "DetectionPrediction",
    "EvaluationResult",
    "RuntimeEnvironment",
    "ReproducibilityInfo",
    "EvaluationConfig",
    "ComparabilityKey",
    "ResultMetadata",
    "ValidationReport",
    "validate_evaluation_input_schema",
    "validate_ground_truth_schema",
    "validate_detection_output_schema",
    "validate_evaluation_outcome_schema",
    "validate_result_metadata_schema",
]
