"""Base dataset adapter contract and normalized adapter record."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from evaluation.contracts import EvaluationError, EvaluationSample, GroundTruthAnnotation
from evaluation.taxonomy import DatasetId


@dataclass(frozen=True)
class AdapterRecord:
    """Standardized output produced by a read-only dataset adapter."""

    sample: EvaluationSample
    ground_truth: GroundTruthAnnotation
    population_scope: str | None = None
    group_or_cluster_id: str | None = None
    included_in_evaluation: bool = True
    exclusion_reason: str | None = None
    errors: tuple[EvaluationError, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample": self.sample.to_dict(),
            "ground_truth": self.ground_truth.to_dict(),
            "population_scope": self.population_scope,
            "group_or_cluster_id": self.group_or_cluster_id,
            "included_in_evaluation": self.included_in_evaluation,
            "exclusion_reason": self.exclusion_reason,
            "errors": [e.to_dict() for e in self.errors],
        }


class BaseDatasetAdapter(ABC):
    """Read-only base interface for dataset adapters."""

    @property
    @abstractmethod
    def dataset_id(self) -> DatasetId:
        """Canonical dataset identifier."""

    @abstractmethod
    def load_records(self) -> list[AdapterRecord]:
        """Read dataset entries strictly read-only and return deterministic AdapterRecords."""
