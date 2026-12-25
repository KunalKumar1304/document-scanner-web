"""Deterministic manifest builder with duplicate/missing-pair detection and SHA-256 hashing.

No train/validation/test splitting is performed in Stage 4.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Sequence

from evaluation.contracts import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
)
from evaluation.taxonomy import AnnotationValidity, DatasetId, ImageValidity

from .base import AdapterRecord


@dataclass(frozen=True)
class ManifestEntry:
    """Single deterministic manifest entry serialized without mutating source datasets."""

    dataset_id: str
    sample_id: str
    image_path: str
    annotation_path: str | None
    image_width: int
    image_height: int
    image_channels: int
    image_mode: str
    category: str
    stratum: str
    population_scope: str | None
    group_or_cluster_id: str | None
    annotation_coordinate_space: str
    exif_orientation: int | None
    exif_applied: bool
    image_validity: str
    annotation_validity: str
    included_in_evaluation: bool
    exclusion_reason: str | None
    dataset_provenance: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "sample_id": self.sample_id,
            "image_path": self.image_path,
            "annotation_path": self.annotation_path,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "image_channels": self.image_channels,
            "image_mode": self.image_mode,
            "category": self.category,
            "stratum": self.stratum,
            "population_scope": self.population_scope,
            "group_or_cluster_id": self.group_or_cluster_id,
            "annotation_coordinate_space": self.annotation_coordinate_space,
            "exif_orientation": self.exif_orientation,
            "exif_applied": self.exif_applied,
            "image_validity": self.image_validity,
            "annotation_validity": self.annotation_validity,
            "included_in_evaluation": self.included_in_evaluation,
            "exclusion_reason": self.exclusion_reason,
            "dataset_provenance": dict(sorted(self.dataset_provenance.items())),
        }


@dataclass(frozen=True)
class EvaluationManifest:
    """Immutable, deterministically hashed evaluation manifest."""

    manifest_version: str
    dataset_id: str
    total_entries: int
    included_count: int
    excluded_count: int
    missing_pair_count: int
    manifest_sha256: str
    entries: tuple[ManifestEntry, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_version": self.manifest_version,
            "dataset_id": self.dataset_id,
            "total_entries": self.total_entries,
            "included_count": self.included_count,
            "excluded_count": self.excluded_count,
            "missing_pair_count": self.missing_pair_count,
            "manifest_sha256": self.manifest_sha256,
            "entries": [e.to_dict() for e in self.entries],
        }

    def to_canonical_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, indent=2, ensure_ascii=False)


def build_manifest(
    records: Sequence[AdapterRecord],
    *,
    dataset_id: DatasetId,
    manifest_version: str = "1.0",
) -> EvaluationManifest:
    """Build a deterministic manifest from AdapterRecord items.

    Rejects duplicate sample_id values explicitly via ContractValidationError.
    """
    seen_ids: set[str] = set()
    duplicates: list[str] = []
    entries: list[ManifestEntry] = []
    missing_pairs = 0

    for rec in records:
        sid = rec.sample.sample_id
        if sid in seen_ids:
            duplicates.append(sid)
            continue
        seen_ids.add(sid)

        is_missing_pair = (
            rec.sample.image_validity == ImageValidity.MISSING
            or rec.ground_truth.annotation_validity == AnnotationValidity.MISSING
        )
        if is_missing_pair:
            missing_pairs += 1

        entries.append(
            ManifestEntry(
                dataset_id=rec.sample.dataset_id.value,
                sample_id=sid,
                image_path=rec.sample.image_path,
                annotation_path=rec.ground_truth.annotation_source,
                image_width=rec.sample.image_width,
                image_height=rec.sample.image_height,
                image_channels=rec.sample.image_channels,
                image_mode=rec.sample.image_mode,
                category=rec.sample.sample_category.value,
                stratum=rec.sample.evaluation_stratum,
                population_scope=rec.population_scope,
                group_or_cluster_id=rec.group_or_cluster_id,
                annotation_coordinate_space=rec.ground_truth.annotation_coordinate_space.value,
                exif_orientation=rec.sample.exif_orientation,
                exif_applied=rec.sample.exif_applied,
                image_validity=rec.sample.image_validity.value,
                annotation_validity=rec.ground_truth.annotation_validity.value,
                included_in_evaluation=rec.included_in_evaluation,
                exclusion_reason=rec.exclusion_reason,
                dataset_provenance=dict(rec.sample.dataset_metadata),
            )
        )

    if duplicates:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.DATA_INTEGRITY,
                    code="DUPLICATE_SAMPLE_ID",
                    message=f"Duplicate sample_id entries detected: {sorted(duplicates)}.",
                    recoverability=ErrorRecoverability.NON_RECOVERABLE_RUN_LEVEL,
                    context={"duplicate_sample_ids": sorted(duplicates)},
                )
            ]
        )

    # Deterministic ordering independent of input order.
    entries_sorted = sorted(entries, key=lambda e: (e.dataset_id, e.sample_id, e.image_path))
    included_count = sum(1 for e in entries_sorted if e.included_in_evaluation)
    excluded_count = len(entries_sorted) - included_count

    canonical_payload = json.dumps(
        [e.to_dict() for e in entries_sorted],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    digest = hashlib.sha256(canonical_payload).hexdigest()

    return EvaluationManifest(
        manifest_version=manifest_version,
        dataset_id=dataset_id.value,
        total_entries=len(entries_sorted),
        included_count=included_count,
        excluded_count=excluded_count,
        missing_pair_count=missing_pairs,
        manifest_sha256=digest,
        entries=tuple(entries_sorted),
    )
