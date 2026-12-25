"""Structured error representation for the Phase 3 evaluation framework."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ErrorCategory(str, Enum):
    """High-level categories of structured evaluation errors."""

    SCHEMA_VALIDATION = "schema_validation"
    DATA_INTEGRITY = "data_integrity"
    GEOMETRY = "geometry"
    IMAGE_IO = "image_io"
    PREPROCESSING = "preprocessing"
    PIPELINE_EXECUTION = "pipeline_execution"
    TIMEOUT = "timeout"
    CONFIGURATION = "configuration"
    LICENSING_GATE = "licensing_gate"
    INTERNAL = "internal"


class ErrorRecoverability(str, Enum):
    """Whether an error is isolated to a sample or halts a run/stage."""

    RECOVERABLE_SAMPLE_LEVEL = "recoverable_sample_level"
    NON_RECOVERABLE_RUN_LEVEL = "non_recoverable_run_level"


@dataclass(frozen=True)
class EvaluationError:
    """Structured, deterministic, serializable error representation.

    Replaces unstructured raw exceptions as the evaluation framework's external
    error contract.
    """

    category: ErrorCategory
    code: str
    message: str
    recoverability: ErrorRecoverability
    context: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.category, ErrorCategory):
            raise TypeError(f"category must be ErrorCategory, got {type(self.category).__name__}.")
        if not isinstance(self.recoverability, ErrorRecoverability):
            raise TypeError(
                f"recoverability must be ErrorRecoverability, got {type(self.recoverability).__name__}."
            )
        if not isinstance(self.code, str) or not self.code.strip():
            raise ValueError("Error code must be a non-empty string.")
        if not isinstance(self.message, str) or not self.message.strip():
            raise ValueError("Error message must be a non-empty string.")
        if not isinstance(self.context, dict):
            raise TypeError(f"context must be a dict, got {type(self.context).__name__}.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize error deterministically to a JSON-compatible dictionary."""
        return {
            "category": self.category.value,
            "code": self.code,
            "message": self.message,
            "recoverability": self.recoverability.value,
            "context": dict(sorted(self.context.items())),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "EvaluationError":
        if not isinstance(payload, dict):
            raise TypeError("EvaluationError payload must be a dict.")
        return cls(
            category=ErrorCategory(payload["category"]),
            code=payload["code"],
            message=payload["message"],
            recoverability=ErrorRecoverability(payload["recoverability"]),
            context=dict(payload.get("context", {})),
        )


class ContractValidationError(ValueError):
    """Raised when strict contract validation fails; carries structured EvaluationError items."""

    def __init__(self, errors: list[EvaluationError]) -> None:
        if not errors:
            raise ValueError("ContractValidationError requires at least one EvaluationError.")
        self.errors = list(errors)
        summary = "; ".join(f"[{err.code}] {err.message}" for err in self.errors)
        super().__init__(summary)
