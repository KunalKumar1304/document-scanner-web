"""Evaluation adapter bridging backend BaseDocumentDetector to PredictionProvider.

Allows candidate classical detectors in backend/app/detection/ to run inside
the existing Phase 3 evaluation pipeline orchestrator without duplicating
geometry, metric, or licensing logic.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image, ImageOps

from evaluation.contracts import DetectionPrediction, DocumentQuad, EvaluationSample
from evaluation.pipelines.image_conversion import convert_image_d4
from evaluation.pipelines.provider import PredictionProvider, ProviderResponse

if TYPE_CHECKING:
    from app.detection.base import BaseDocumentDetector


def _load_sample_bgr(image_path: Path) -> np.ndarray:
    """Load an evaluation sample applying EXIF transpose and D4 RGBA policy (L-S2-03)."""
    with Image.open(image_path) as raw_img:
        transposed = ImageOps.exif_transpose(raw_img)
        converted = convert_image_d4(transposed)
    rgb = converted.image_rgb
    return np.ascontiguousarray(rgb[:, :, ::-1])


class BackendDetectorProvider(PredictionProvider):
    """Wraps any backend BaseDocumentDetector as a Phase 3 PredictionProvider."""

    def __init__(self, detector: BaseDocumentDetector) -> None:
        self._detector = detector

    @property
    def pipeline_id(self) -> str:
        return self._detector.pipeline_id

    @property
    def pipeline_version(self) -> str:
        return self._detector.pipeline_version

    @property
    def is_provisional(self) -> bool:
        return self._detector.is_provisional

    def predict(
        self, sample: EvaluationSample
    ) -> DetectionPrediction | ProviderResponse:
        image_path = Path(sample.image_path)
        if not image_path.is_file():
            return ProviderResponse.error_response(
                f"Sample image file not found: {image_path}",
                code="SAMPLE_IMAGE_MISSING",
                context={"sample_id": sample.sample_id},
            )

        try:
            image_bgr = _load_sample_bgr(image_path)
            result = self._detector.detect(image_bgr)
        except Exception as exc:
            return ProviderResponse.error_response(
                f"Detector raised {type(exc).__name__}: {exc}",
                code="DETECTOR_EXECUTION_ERROR",
                context={"sample_id": sample.sample_id},
            )

        if not result.auto_detected:
            return ProviderResponse.no_detection(
                prediction=DetectionPrediction(
                    sample_id=sample.sample_id,
                    pipeline_id=self.pipeline_id,
                    detected=False,
                    confidence=result.confidence,
                )
            )

        return DetectionPrediction(
            sample_id=sample.sample_id,
            pipeline_id=self.pipeline_id,
            detected=True,
            predicted_quad=DocumentQuad(corners=result.corners),
            confidence=result.confidence,
        )
