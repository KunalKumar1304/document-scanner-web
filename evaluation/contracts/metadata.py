"""Metadata and reproducibility contracts separating required vs. optional fields."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from evaluation.taxonomy import DatasetId


@dataclass(frozen=True)
class RuntimeEnvironment:
    """Required runtime environment metadata."""

    python_version: str
    os_platform: str
    cpu_model: str
    cpu_core_count: int
    ram_bytes: int | None = None
    cuda_available: bool = False
    opencv_version: str | None = None
    numpy_version: str | None = None
    pillow_version: str | None = None
    opencv_threads: int | None = None
    opencv_optimized: bool | None = None

    def __post_init__(self) -> None:
        for name, val in [
            ("python_version", self.python_version),
            ("os_platform", self.os_platform),
            ("cpu_model", self.cpu_model),
        ]:
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        if not isinstance(self.cpu_core_count, int) or isinstance(self.cpu_core_count, bool) or self.cpu_core_count <= 0:
            raise ValueError("cpu_core_count must be a positive int.")
        if not isinstance(self.cuda_available, bool):
            raise TypeError("cuda_available must be a bool.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "python_version": self.python_version,
            "os_platform": self.os_platform,
            "cpu_model": self.cpu_model,
            "cpu_core_count": self.cpu_core_count,
            "ram_bytes": self.ram_bytes,
            "cuda_available": self.cuda_available,
            "opencv_version": self.opencv_version,
            "numpy_version": self.numpy_version,
            "pillow_version": self.pillow_version,
            "opencv_threads": self.opencv_threads,
            "opencv_optimized": self.opencv_optimized,
        }


@dataclass(frozen=True)
class ReproducibilityInfo:
    """Required reproducibility provenance fields."""

    manifest_version: str
    manifest_sha256: str
    random_seeds: dict[str, int] | None = None
    git_commit: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.manifest_version, str) or not self.manifest_version.strip():
            raise ValueError("manifest_version must be a non-empty string.")
        if not isinstance(self.manifest_sha256, str) or len(self.manifest_sha256.strip()) < 8:
            raise ValueError("manifest_sha256 must be a valid non-empty hash string.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_version": self.manifest_version,
            "manifest_sha256": self.manifest_sha256,
            "random_seeds": (
                dict(sorted(self.random_seeds.items())) if self.random_seeds is not None else None
            ),
            "git_commit": self.git_commit,
            "notes": self.notes,
        }


@dataclass(frozen=True)
class EvaluationConfig:
    """Required evaluation configuration aligned with D1-D7."""

    coordinate_convention: str
    metric_spec_version: str
    rgba_policy: str
    timeout_seconds: float
    warmup_runs: int
    measurement_repetitions: int
    algorithm_parameters: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name, val in [
            ("coordinate_convention", self.coordinate_convention),
            ("metric_spec_version", self.metric_spec_version),
            ("rgba_policy", self.rgba_policy),
        ]:
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        if isinstance(self.timeout_seconds, bool) or self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0.")
        if isinstance(self.warmup_runs, bool) or self.warmup_runs < 0:
            raise ValueError("warmup_runs must be >= 0.")
        if isinstance(self.measurement_repetitions, bool) or self.measurement_repetitions < 1:
            raise ValueError("measurement_repetitions must be >= 1.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "coordinate_convention": self.coordinate_convention,
            "metric_spec_version": self.metric_spec_version,
            "rgba_policy": self.rgba_policy,
            "timeout_seconds": float(self.timeout_seconds),
            "warmup_runs": self.warmup_runs,
            "measurement_repetitions": self.measurement_repetitions,
            "algorithm_parameters": dict(sorted(self.algorithm_parameters.items())),
        }


@dataclass(frozen=True)
class ComparabilityKey:
    """Immutable guard key preventing accidental comparison of incompatible runs."""

    dataset_id: DatasetId
    manifest_sha256: str
    evaluation_scope_or_stratum: str
    coordinate_convention: str
    metric_spec_version: str

    def is_comparable_to(self, other: "ComparabilityKey") -> bool:
        return self == other


@dataclass(frozen=True)
class ResultMetadata:
    """Top-level run metadata contract combining required and optional provenance."""

    # Required fields
    experiment_id: str
    dataset_id: DatasetId
    pipeline_id: str
    pipeline_version: str
    start_timestamp_utc: str
    end_timestamp_utc: str
    duration_seconds: float
    runtime_environment: RuntimeEnvironment
    evaluation_config: EvaluationConfig
    reproducibility: ReproducibilityInfo

    # Optional fields
    ground_truth_provenance: str | None = None
    prediction_provenance: str | None = None
    licensing_status: str | None = None
    output_artifact_references: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        for name, val in [
            ("experiment_id", self.experiment_id),
            ("pipeline_id", self.pipeline_id),
            ("pipeline_version", self.pipeline_version),
            ("start_timestamp_utc", self.start_timestamp_utc),
            ("end_timestamp_utc", self.end_timestamp_utc),
        ]:
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        if not isinstance(self.dataset_id, DatasetId):
            raise TypeError("dataset_id must be DatasetId.")
        if isinstance(self.duration_seconds, bool) or self.duration_seconds < 0:
            raise ValueError("duration_seconds must be >= 0.")
        if not isinstance(self.runtime_environment, RuntimeEnvironment):
            raise TypeError("runtime_environment must be RuntimeEnvironment.")
        if not isinstance(self.evaluation_config, EvaluationConfig):
            raise TypeError("evaluation_config must be EvaluationConfig.")
        if not isinstance(self.reproducibility, ReproducibilityInfo):
            raise TypeError("reproducibility must be ReproducibilityInfo.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "dataset_id": self.dataset_id.value,
            "pipeline_id": self.pipeline_id,
            "pipeline_version": self.pipeline_version,
            "start_timestamp_utc": self.start_timestamp_utc,
            "end_timestamp_utc": self.end_timestamp_utc,
            "duration_seconds": float(self.duration_seconds),
            "runtime_environment": self.runtime_environment.to_dict(),
            "evaluation_config": self.evaluation_config.to_dict(),
            "reproducibility": self.reproducibility.to_dict(),
            "ground_truth_provenance": self.ground_truth_provenance,
            "prediction_provenance": self.prediction_provenance,
            "licensing_status": self.licensing_status,
            "output_artifact_references": list(self.output_artifact_references),
        }
