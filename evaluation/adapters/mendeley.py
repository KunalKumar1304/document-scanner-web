"""Read-only Mendeley Document Corner (x3nm4cxr83-3) adapter.

Enforces the exact Phase 11 Step 3 inclusion policy:
  - Eligible (526 in real audit): `verified_individual` (96) + `verified_stratum_inferred` (430).
  - Excluded: `quarantined_unresolved_space` (538), `excluded_invalid_geometry` (29),
    `excluded_visual_mismatch` (1).
  - Never silently infers unresolved coordinate spaces.
  - Supports EXIF orientations 1, 3, 6, 8 with double-correction prevention.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from PIL import Image

from evaluation.contracts import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
    EvaluationSample,
    GroundTruthAnnotation,
)
from evaluation.taxonomy import (
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    ImageValidity,
    MendeleyStratum,
    SampleCategory,
)

from .annotations import (
    exif_corrected_dimensions,
    image_channels_from_mode,
    normalize_quad_annotation,
)
from .base import AdapterRecord, BaseDatasetAdapter

_EXIF_ORIENTATION_TAG = 274

ELIGIBLE_MENDELEY_STATUSES: frozenset[str] = frozenset(
    {
        MendeleyStratum.VERIFIED_INDIVIDUAL.value,
        MendeleyStratum.VERIFIED_STRATUM_INFERRED.value,
    }
)

_SPACE_DECISION_MAP: dict[str, AnnotationCoordinateSpace] = {
    "corrected_direct": AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
    "missing_exif_visual_identity": AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
    "exif_corrected_space": AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
    "raw_transformed": AnnotationCoordinateSpace.RAW_IMAGE_SPACE,
    "raw_image_space": AnnotationCoordinateSpace.RAW_IMAGE_SPACE,
    "unresolved": AnnotationCoordinateSpace.AMBIGUOUS_UNRESOLVED,
    "ambiguous_unresolved": AnnotationCoordinateSpace.AMBIGUOUS_UNRESOLVED,
}


def parse_mendeley_csv_quad(csv_path: Path) -> list[list[float]]:
    """Parse an 8-column or 9-column headerless Mendeley corner CSV file read-only."""
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    if len(rows) != 1:
        raise ValueError(f"Expected 1 row in Mendeley CSV, got {len(rows)}.")
    row = [cell.strip() for cell in rows[0]]
    if len(row) not in (8, 9):
        raise ValueError(f"Expected 8 or 9 columns in Mendeley CSV, got {len(row)}.")
    coords = [float(row[i]) for i in range(8)]
    return [[coords[0], coords[1]], [coords[2], coords[3]], [coords[4], coords[5]], [coords[6], coords[7]]]


class MendeleyAdapter(BaseDatasetAdapter):
    """Read-only adapter driven by a verified Mendeley ledger JSON (synthetic or future approved export).

    Each ledger entry must provide:
      - `sample_id`: unique sample ID
      - `image_path`: relative path under `dataset_root`
      - `annotation_path`: relative path to 8/9-col CSV (optional if missing)
      - `eligibility_status`: one of MendeleyStratum values
      - `coordinate_space_decision`: Step 3 coordinate-space decision string
      - `exif_orientation`: optional int (1, 3, 6, 8, or null; overrides header if explicitly recorded)
      - `exif_already_applied`: optional bool (default False)
      - `duplicate_cluster_id`: optional str
    """

    def __init__(self, dataset_root: Path, ledger_path: Path) -> None:
        self._root = Path(dataset_root)
        self._ledger_path = Path(ledger_path)

    @property
    def dataset_id(self) -> DatasetId:
        return DatasetId.MENDELEY

    def load_records(self) -> list[AdapterRecord]:
        if not self._ledger_path.exists():
            raise FileNotFoundError(f"Mendeley ledger file does not exist: {self._ledger_path}")

        with self._ledger_path.open("r", encoding="utf-8") as f:
            entries: list[dict[str, Any]] = json.load(f)

        records: list[AdapterRecord] = []
        for entry in sorted(entries, key=lambda e: str(e.get("sample_id", ""))):
            sample_id = str(entry["sample_id"])
            img_rel = str(entry["image_path"])
            ann_rel = entry.get("annotation_path")
            eligibility = str(entry.get("eligibility_status", MendeleyStratum.QUARANTINED_UNRESOLVED_SPACE.value))
            space_decision = str(entry.get("coordinate_space_decision", "unresolved"))
            cluster_id = entry.get("duplicate_cluster_id")
            exif_already_applied = bool(entry.get("exif_already_applied", False))
            errs: list[EvaluationError] = []

            img_path = self._root / img_rel
            raw_w, raw_h, ch, mode = 1, 1, 1, "UNKNOWN"
            header_exif: int | None = None
            img_val = ImageValidity.VALID

            if not img_path.exists():
                img_val = ImageValidity.MISSING
                errs.append(
                    EvaluationError(
                        category=ErrorCategory.IMAGE_IO,
                        code="MISSING_IMAGE",
                        message=f"Mendeley image not found: {img_rel}",
                        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                        context={"sample_id": sample_id},
                    )
                )
            else:
                try:
                    if img_path.stat().st_size == 0:
                        img_val = ImageValidity.ZERO_BYTE
                        errs.append(
                            EvaluationError(
                                category=ErrorCategory.IMAGE_IO,
                                code="ZERO_BYTE_IMAGE",
                                message=f"Mendeley image is zero bytes: {img_rel}",
                                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                                context={"sample_id": sample_id},
                            )
                        )
                    else:
                        with Image.open(img_path) as im:
                            raw_w, raw_h = im.size
                            mode = str(im.mode)
                            ch = image_channels_from_mode(mode)
                            raw_tag = im.getexif().get(_EXIF_ORIENTATION_TAG) if hasattr(im, "getexif") else None
                            header_exif = int(raw_tag) if isinstance(raw_tag, int) else None
                except Exception as exc:
                    img_val = ImageValidity.INVALID_CORRUPT
                    errs.append(
                        EvaluationError(
                            category=ErrorCategory.IMAGE_IO,
                            code="IMAGE_READ_ERROR",
                            message=f"Failed to read Mendeley image header: {type(exc).__name__}: {exc}",
                            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                            context={"sample_id": sample_id},
                        )
                    )

            exif_orient = entry["exif_orientation"] if "exif_orientation" in entry else header_exif
            if exif_orient is not None:
                exif_orient = int(exif_orient)

            try:
                corr_w, corr_h = exif_corrected_dimensions(raw_w, raw_h, exif_orient) if img_val == ImageValidity.VALID else (raw_w, raw_h)
            except ContractValidationError as exc:
                errs.extend(exc.errors)
                corr_w, corr_h = raw_w, raw_h

            coord_space = _SPACE_DECISION_MAP.get(space_decision, AnnotationCoordinateSpace.AMBIGUOUS_UNRESOLVED)

            # Enforce strict quarantine/exclusion policy even before geometry parsing.
            is_eligible_status = eligibility in ELIGIBLE_MENDELEY_STATUSES
            excl_reason: str | None = None if is_eligible_status else eligibility

            if not ann_rel:
                gt_rec = GroundTruthAnnotation(
                    sample_id=sample_id,
                    annotation_source=None,
                    annotation_coordinate_space=AnnotationCoordinateSpace.NONE,
                    annotation_validity=AnnotationValidity.MISSING,
                    exclusion_reason=excl_reason or "missing_annotation",
                )
                errs.append(
                    EvaluationError(
                        category=ErrorCategory.DATA_INTEGRITY,
                        code="MISSING_ANNOTATION",
                        message=f"Mendeley sample {sample_id} has no annotation path.",
                        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                        context={"sample_id": sample_id},
                    )
                )
                sample = EvaluationSample(
                    dataset_id=DatasetId.MENDELEY,
                    sample_id=sample_id,
                    image_path=img_rel,
                    image_width=max(corr_w, 1),
                    image_height=max(corr_h, 1),
                    image_channels=max(ch, 1),
                    image_mode=mode,
                    sample_category=SampleCategory.SMARTPHONE_PHOTO,
                    image_validity=img_val,
                    evaluation_stratum=eligibility,
                    exif_orientation=exif_orient,
                    exif_applied=exif_already_applied,
                    exclusion_reason=excl_reason or "missing_annotation",
                    dataset_metadata={
                        "coordinate_space_decision": space_decision,
                        "duplicate_cluster_id": cluster_id,
                    },
                )
                records.append(
                    AdapterRecord(
                        sample=sample,
                        ground_truth=gt_rec,
                        population_scope="mendeley_paired_candidates",
                        group_or_cluster_id=cluster_id,
                        included_in_evaluation=False,
                        exclusion_reason=excl_reason or "missing_annotation",
                        errors=tuple(errs),
                    )
                )
                continue

            ann_path = self._root / str(ann_rel)
            if not ann_path.exists():
                gt_rec = GroundTruthAnnotation(
                    sample_id=sample_id,
                    annotation_source=str(ann_rel),
                    annotation_coordinate_space=coord_space,
                    annotation_validity=AnnotationValidity.MISSING,
                    exclusion_reason=excl_reason or "missing_annotation",
                )
                errs.append(
                    EvaluationError(
                        category=ErrorCategory.DATA_INTEGRITY,
                        code="MISSING_ANNOTATION",
                        message=f"Mendeley annotation file not found: {ann_rel}",
                        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                        context={"sample_id": sample_id},
                    )
                )
                included = False
                final_excl = excl_reason or "missing_annotation"
                exif_applied_flag = exif_already_applied
            else:
                try:
                    raw_quad = parse_mendeley_csv_quad(ann_path)
                except Exception as exc:
                    errs.append(
                        EvaluationError(
                            category=ErrorCategory.SCHEMA_VALIDATION,
                            code="MALFORMED_ANNOTATION_CSV",
                            message=f"Failed to parse Mendeley CSV: {type(exc).__name__}: {exc}",
                            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                            context={"sample_id": sample_id, "annotation": str(ann_rel)},
                        )
                    )
                    gt_rec = GroundTruthAnnotation(
                        sample_id=sample_id,
                        annotation_source=str(ann_rel),
                        annotation_coordinate_space=coord_space,
                        annotation_validity=AnnotationValidity.INVALID_JSON_OR_SCHEMA,
                        exclusion_reason=excl_reason or "malformed_annotation",
                    )
                    included = False
                    final_excl = excl_reason or "malformed_annotation"
                    exif_applied_flag = exif_already_applied
                else:
                    norm = normalize_quad_annotation(
                        raw_quad,
                        coordinate_space=coord_space,
                        raw_width=max(raw_w, 1),
                        raw_height=max(raw_h, 1),
                        exif_orientation=exif_orient,
                        exif_already_applied=exif_already_applied,
                    )
                    if norm.error is not None:
                        errs.append(norm.error)

                    exif_applied_flag = exif_already_applied or norm.exif_transform_applied
                    included = (
                        is_eligible_status
                        and img_val == ImageValidity.VALID
                        and norm.validity == AnnotationValidity.VALID
                    )
                    final_excl = excl_reason
                    if not included and final_excl is None:
                        final_excl = (
                            "invalid_image"
                            if img_val != ImageValidity.VALID
                            else f"annotation_{norm.validity.value}"
                        )
                    gt_rec = GroundTruthAnnotation(
                        sample_id=sample_id,
                        annotation_source=str(ann_rel),
                        annotation_coordinate_space=norm.coordinate_space_out,
                        annotation_validity=norm.validity,
                        raw_corners_original=norm.raw_corners_original,
                        normalized_quad=norm.normalized_quad,
                        exclusion_reason=final_excl,
                    )

            sample = EvaluationSample(
                dataset_id=DatasetId.MENDELEY,
                sample_id=sample_id,
                image_path=img_rel,
                image_width=max(corr_w, 1),
                image_height=max(corr_h, 1),
                image_channels=max(ch, 1),
                image_mode=mode,
                sample_category=SampleCategory.SMARTPHONE_PHOTO,
                image_validity=img_val,
                evaluation_stratum=eligibility,
                exif_orientation=exif_orient,
                exif_applied=exif_applied_flag,
                exclusion_reason=final_excl,
                dataset_metadata={
                    "coordinate_space_decision": space_decision,
                    "duplicate_cluster_id": cluster_id,
                },
            )
            records.append(
                AdapterRecord(
                    sample=sample,
                    ground_truth=gt_rec,
                    population_scope="mendeley_paired_candidates",
                    group_or_cluster_id=cluster_id,
                    included_in_evaluation=included,
                    exclusion_reason=final_excl,
                    errors=tuple(errs),
                )
            )

        return records
