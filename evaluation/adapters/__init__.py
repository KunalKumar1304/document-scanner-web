"""Stage 4 read-only dataset adapters, annotation normalizer, EXIF transforms, and manifests."""

from .annotations import (
    SUPPORTED_EXIF_ORIENTATIONS,
    NormalizedAnnotationResult,
    exif_corrected_dimensions,
    image_channels_from_mode,
    normalize_quad_annotation,
    transform_corners_exif,
    transform_point_exif,
)
from .base import AdapterRecord, BaseDatasetAdapter
from .manifest import EvaluationManifest, ManifestEntry, build_manifest
from .mendeley import ELIGIBLE_MENDELEY_STATUSES, MendeleyAdapter, parse_mendeley_csv_quad
from .midv500 import Midv500Adapter

__all__ = [
    "AdapterRecord",
    "BaseDatasetAdapter",
    "SUPPORTED_EXIF_ORIENTATIONS",
    "NormalizedAnnotationResult",
    "image_channels_from_mode",
    "exif_corrected_dimensions",
    "transform_point_exif",
    "transform_corners_exif",
    "normalize_quad_annotation",
    "Midv500Adapter",
    "ELIGIBLE_MENDELEY_STATUSES",
    "MendeleyAdapter",
    "parse_mendeley_csv_quad",
    "ManifestEntry",
    "EvaluationManifest",
    "build_manifest",
]
