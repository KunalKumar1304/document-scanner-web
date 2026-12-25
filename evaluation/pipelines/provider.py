"""Prediction-provider interface for Stage 5 evaluation pipeline orchestration.

Defines a clean external boundary so evaluation pipelines can consume predictions
without embedding model inference, training, or detector implementations.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from evaluation.contracts import (
    DetectionPrediction,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
    EvaluationSample,
)
from evaluation.taxonomy import EvaluationOutcome


@dataclass(frozen=True)
class ProviderResponse:
    """Standardized response returned by a PredictionProvider for one sample.

    Either wraps a `DetectionPrediction` (when `outcome` is None), or signals an
    explicit non-detection / timeout / error outcome with a structured error.
    """

    prediction: DetectionPrediction | None = None
    explicit_outcome: EvaluationOutcome | None = None
    error: EvaluationError | None = None

    def __post_init__(self) -> None:
        if self.explicit_outcome is not None:
            if self.explicit_outcome not in (
                EvaluationOutcome.NO_DETECTION,
                EvaluationOutcome.TIMEOUT,
                EvaluationOutcome.ERROR,
            ):
                raise ValueError(
                    "ProviderResponse explicit_outcome must be NO_DETECTION, TIMEOUT, or ERROR; "
                    f"got {self.explicit_outcome.value}."
                )
            if self.explicit_outcome in (EvaluationOutcome.TIMEOUT, EvaluationOutcome.ERROR) and self.error is None:
                raise ValueError(
                    f"ProviderResponse with outcome {self.explicit_outcome.value} requires a structured EvaluationError."
                )
        elif self.prediction is None:
            raise ValueError("ProviderResponse must supply either prediction or explicit_outcome.")

    @classmethod
    def from_prediction(cls, prediction: DetectionPrediction) -> "ProviderResponse":
        return cls(prediction=prediction)

    @classmethod
    def no_detection(cls, *, prediction: DetectionPrediction | None = None) -> "ProviderResponse":
        return cls(prediction=prediction, explicit_outcome=EvaluationOutcome.NO_DETECTION)

    @classmethod
    def timeout(
        cls,
        message: str,
        *,
        code: str = "PROVIDER_TIMEOUT",
        context: dict[str, Any] | None = None,
    ) -> "ProviderResponse":
        return cls(
            explicit_outcome=EvaluationOutcome.TIMEOUT,
            error=EvaluationError(
                category=ErrorCategory.TIMEOUT,
                code=code,
                message=message,
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context=context or {},
            ),
        )

    @classmethod
    def error_response(
        cls,
        message: str,
        *,
        code: str = "PROVIDER_ERROR",
        context: dict[str, Any] | None = None,
    ) -> "ProviderResponse":
        return cls(
            explicit_outcome=EvaluationOutcome.ERROR,
            error=EvaluationError(
                category=ErrorCategory.PIPELINE_EXECUTION,
                code=code,
                message=message,
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context=context or {},
            ),
        )


class PredictionProvider(ABC):
    """External prediction provider interface (no inference logic lives in Stage 5)."""

    @property
    @abstractmethod
    def pipeline_id(self) -> str:
        """Unique identifier of the external pipeline/provider."""

    @property
    @abstractmethod
    def pipeline_version(self) -> str:
        """Version tag of the external pipeline/provider."""

    @abstractmethod
    def predict(self, sample: EvaluationSample) -> DetectionPrediction | ProviderResponse:
        """Produce a prediction (or structured failure response) for one EvaluationSample."""
