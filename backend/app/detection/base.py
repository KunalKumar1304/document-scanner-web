"""Pluggable document-detector contract (ARCH-01, ARCH-02, BLK-P6-01)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

from app.detection.geometry import CornerTuple


@dataclass(frozen=True)
class CandidateQuad:
    """Ranked non-overlapping document candidate quadrilateral (F18)."""

    corners: CornerTuple
    confidence: float
    is_clipped: bool = False

    def to_corner_list(self) -> list[list[float]]:
        """Return JSON-serializable [[x, y], ...] ordered [TL, TR, BR, BL]."""
        return [[round(x, 2), round(y, 2)] for x, y in self.corners]


@dataclass(frozen=True)
class DetectionResult:
    """Standardized output of a document boundary detector (SRS v1.3 F10–F22)."""

    corners: CornerTuple
    confidence: float
    auto_detected: bool
    is_clipped: bool
    pipeline_id: str
    pipeline_version: str
    is_provisional: bool = True
    failure_reason: str | None = None
    needs_manual_review: bool = False
    candidates: tuple[CandidateQuad, ...] = ()
    stage_path: tuple[str, ...] = ()
    timings_ms: dict[str, float] | None = None

    def to_corner_list(self) -> list[list[float]]:
        """Return JSON-serializable [[x, y], ...] ordered [TL, TR, BR, BL]."""
        return [[round(x, 2), round(y, 2)] for x, y in self.corners]


class BaseDocumentDetector(ABC):
    """Abstract interface for classical CPU-first document detection pipelines.

    Implementations MUST comply with ARCH-01:
      - No Sobel or Canny as primary boundary detectors.
      - No deep-learning models or neural networks.
    """

    @property
    @abstractmethod
    def pipeline_id(self) -> str:
        """Stable identifier for benchmarking and provenance."""

    @property
    @abstractmethod
    def pipeline_version(self) -> str:
        """Semantic version of the pipeline implementation."""

    @property
    @abstractmethod
    def is_provisional(self) -> bool:
        """True until locked by cleared Phase 3 real-dataset evidence (BLK-P6-01)."""

    @abstractmethod
    def detect(self, image_bgr: np.ndarray) -> DetectionResult:
        """Detect the primary document quadrilateral in a full-resolution image."""
