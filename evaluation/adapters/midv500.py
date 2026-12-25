"""Read-only MIDV-500 dataset adapter producing standardized Stage 1 records.

Population & stratum rules (approved D5 correction):
  - Two mutually exclusive frame strata: `in_bounds` and `out_of_bounds`.
  - Overall frame evaluation population scope: `complete` (NOT a third stratum).
  - Template pairs (`images/<cat>.tif` + `ground_truth/<cat>.json`): `template_excluded`
    and always excluded from evaluation (`included_in_evaluation=False`).
  - Strictly read-only: never writes, renames, moves, clamps, or modifies source files.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from PIL import Image

from evaluation.contracts import (
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
    EvaluationSample,
    GroundTruthAnnotation,
)
from evaluation.geometry import has_out_of_bounds_corner
from evaluation.taxonomy import (
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    ImageValidity,
    Midv500PopulationScope,
    Midv500Stratum,
    SampleCategory,
)

from .annotations import image_channels_from_mode, normalize_quad_annotation
from .base import AdapterRecord, BaseDatasetAdapter

_TIFF_EXTS = {".tif", ".tiff"}
_EXIF_ORIENTATION_TAG = 274


def _read_image_header_readonly(path: Path) -> tuple[int, int, int, str, int | None, ImageValidity, EvaluationError | None]:
    """Read image metadata strictly read-only without decoding/modifying source files."""
    if not path.exists():
        return (
            1, 1, 1, "UNKNOWN", None,
            ImageValidity.MISSING,
            EvaluationError(
                category=ErrorCategory.IMAGE_IO,
                code="MISSING_IMAGE",
                message=f"Image file does not exist: {path.name}",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
            ),
        )
    try:
        if path.stat().st_size == 0:
            return (
                1, 1, 1, "UNKNOWN", None,
                ImageValidity.ZERO_BYTE,
                EvaluationError(
                    category=ErrorCategory.IMAGE_IO,
                    code="ZERO_BYTE_IMAGE",
                    message=f"Image file is zero bytes: {path.name}",
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                ),
            )
        with Image.open(path) as im:
            w, h = im.size
            mode = str(im.mode)
            channels = image_channels_from_mode(mode)
            exif_raw = im.getexif().get(_EXIF_ORIENTATION_TAG) if hasattr(im, "getexif") else None
            exif_orient = int(exif_raw) if isinstance(exif_raw, int) else None
            return w, h, channels, mode, exif_orient, ImageValidity.VALID, None
    except Exception as exc:
        return (
            1, 1, 1, "UNKNOWN", None,
            ImageValidity.INVALID_CORRUPT,
            EvaluationError(
                category=ErrorCategory.IMAGE_IO,
                code="IMAGE_READ_ERROR",
                message=f"Failed to read image header: {type(exc).__name__}: {exc}",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
            ),
        )


def _rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


class Midv500Adapter(BaseDatasetAdapter):
    """Read-only adapter for MIDV-500 directory layout (synthetic fixtures or approved local root)."""

    def __init__(self, dataset_root: Path) -> None:
        self._root = Path(dataset_root)

    @property
    def dataset_id(self) -> DatasetId:
        return DatasetId.MIDV500

    def load_records(self) -> list[AdapterRecord]:
        if not self._root.exists() or not self._root.is_dir():
            raise FileNotFoundError(f"MIDV-500 root directory does not exist: {self._root}")

        records: list[AdapterRecord] = []
        cat_dirs = sorted([p for p in self._root.iterdir() if p.is_dir()], key=lambda p: p.name)

        for cat_dir in cat_dirs:
            cat_name = cat_dir.name
            images_dir = cat_dir / "images"
            gt_dir = cat_dir / "ground_truth"

            # 1. Handle template pair explicitly (always excluded from frame evaluation).
            tpl_img = images_dir / f"{cat_name}.tif"
            tpl_gt = gt_dir / f"{cat_name}.json"
            if tpl_img.exists() or tpl_gt.exists():
                w, h, ch, mode, exif_o, img_val, img_err = _read_image_header_readonly(tpl_img)
                errs: list[EvaluationError] = []
                if img_err is not None:
                    errs.append(img_err)
                tpl_sample = EvaluationSample(
                    dataset_id=DatasetId.MIDV500,
                    sample_id=f"midv500:{cat_name}:__template__",
                    image_path=_rel_posix(tpl_img, self._root) if tpl_img.exists() else f"{cat_name}/images/{cat_name}.tif",
                    image_width=max(w, 1),
                    image_height=max(h, 1),
                    image_channels=max(ch, 1),
                    image_mode=mode,
                    sample_category=SampleCategory.TEMPLATE_ASSET,
                    image_validity=img_val,
                    evaluation_stratum=Midv500PopulationScope.TEMPLATE_EXCLUDED.value,
                    exif_orientation=exif_o,
                    exif_applied=False,
                    exclusion_reason="template_excluded",
                    dataset_metadata={"category": cat_name, "is_template": True},
                )
                tpl_gt_rec = GroundTruthAnnotation(
                    sample_id=tpl_sample.sample_id,
                    annotation_source=_rel_posix(tpl_gt, self._root) if tpl_gt.exists() else None,
                    annotation_coordinate_space=AnnotationCoordinateSpace.NONE,
                    annotation_validity=AnnotationValidity.MISSING if not tpl_gt.exists() else AnnotationValidity.INVALID_JSON_OR_SCHEMA,
                    normalized_quad=None,
                    exclusion_reason="template_excluded",
                )
                records.append(
                    AdapterRecord(
                        sample=tpl_sample,
                        ground_truth=tpl_gt_rec,
                        population_scope=Midv500PopulationScope.TEMPLATE_EXCLUDED.value,
                        group_or_cluster_id=f"{cat_name}:template",
                        included_in_evaluation=False,
                        exclusion_reason="template_excluded",
                        errors=tuple(errs),
                    )
                )

            # 2. Discover frame images & frame annotation JSONs across clip subdirectories.
            frame_imgs: dict[tuple[str, str], Path] = {}
            frame_anns: dict[tuple[str, str], Path] = {}

            if images_dir.is_dir():
                for dirpath, dirnames, filenames in os.walk(images_dir):
                    dirnames.sort()
                    filenames.sort()
                    dp = Path(dirpath)
                    if dp == images_dir:
                        continue  # Template files handled above
                    subdir = dp.relative_to(images_dir).as_posix()
                    for fname in filenames:
                        fp = dp / fname
                        if fp.suffix.lower() in _TIFF_EXTS:
                            frame_imgs[(subdir, fp.stem)] = fp

            if gt_dir.is_dir():
                for dirpath, dirnames, filenames in os.walk(gt_dir):
                    dirnames.sort()
                    filenames.sort()
                    dp = Path(dirpath)
                    if dp == gt_dir:
                        continue  # Category metadata JSON handled above
                    subdir = dp.relative_to(gt_dir).as_posix()
                    for fname in filenames:
                        fp = dp / fname
                        if fp.suffix.lower() == ".json":
                            frame_anns[(subdir, fp.stem)] = fp

            for key in sorted(set(frame_imgs.keys()) | set(frame_anns.keys())):
                subdir, stem = key
                img_path = frame_imgs.get(key)
                ann_path = frame_anns.get(key)
                sample_id = f"midv500:{cat_name}:{subdir}/{stem}"
                clip_id = f"{cat_name}:{subdir}"
                errs = []

                if img_path is None:
                    errs.append(
                        EvaluationError(
                            category=ErrorCategory.DATA_INTEGRITY,
                            code="MISSING_IMAGE",
                            message=f"Annotation {subdir}/{stem}.json has no matching TIFF image.",
                            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                            context={"sample_id": sample_id},
                        )
                    )
                    sample = EvaluationSample(
                        dataset_id=DatasetId.MIDV500,
                        sample_id=sample_id,
                        image_path=f"{cat_name}/images/{subdir}/{stem}.tif",
                        image_width=1,
                        image_height=1,
                        image_channels=1,
                        image_mode="UNKNOWN",
                        sample_category=SampleCategory.FRAME_IMAGE,
                        image_validity=ImageValidity.MISSING,
                        evaluation_stratum=Midv500Stratum.IN_BOUNDS.value,
                        exclusion_reason="missing_image",
                        dataset_metadata={"category": cat_name, "clip_id": clip_id},
                    )
                    gt_rec = GroundTruthAnnotation(
                        sample_id=sample_id,
                        annotation_source=_rel_posix(ann_path, self._root) if ann_path else None,
                        annotation_coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
                        annotation_validity=AnnotationValidity.INVALID_JSON_OR_SCHEMA,
                        exclusion_reason="missing_image",
                    )
                    records.append(
                        AdapterRecord(
                            sample=sample,
                            ground_truth=gt_rec,
                            population_scope=Midv500PopulationScope.COMPLETE.value,
                            group_or_cluster_id=clip_id,
                            included_in_evaluation=False,
                            exclusion_reason="missing_image",
                            errors=tuple(errs),
                        )
                    )
                    continue

                w, h, ch, mode, exif_o, img_val, img_err = _read_image_header_readonly(img_path)
                if img_err is not None:
                    errs.append(img_err)

                if ann_path is None:
                    errs.append(
                        EvaluationError(
                            category=ErrorCategory.DATA_INTEGRITY,
                            code="MISSING_ANNOTATION",
                            message=f"Image {subdir}/{stem}.tif has no matching annotation JSON.",
                            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                            context={"sample_id": sample_id},
                        )
                    )
                    sample = EvaluationSample(
                        dataset_id=DatasetId.MIDV500,
                        sample_id=sample_id,
                        image_path=_rel_posix(img_path, self._root),
                        image_width=max(w, 1),
                        image_height=max(h, 1),
                        image_channels=max(ch, 1),
                        image_mode=mode,
                        sample_category=SampleCategory.FRAME_IMAGE,
                        image_validity=img_val,
                        evaluation_stratum=Midv500Stratum.IN_BOUNDS.value,
                        exif_orientation=exif_o,
                        exif_applied=False,
                        exclusion_reason="missing_annotation",
                        dataset_metadata={"category": cat_name, "clip_id": clip_id},
                    )
                    gt_rec = GroundTruthAnnotation(
                        sample_id=sample_id,
                        annotation_source=None,
                        annotation_coordinate_space=AnnotationCoordinateSpace.NONE,
                        annotation_validity=AnnotationValidity.MISSING,
                        exclusion_reason="missing_annotation",
                    )
                    records.append(
                        AdapterRecord(
                            sample=sample,
                            ground_truth=gt_rec,
                            population_scope=Midv500PopulationScope.COMPLETE.value,
                            group_or_cluster_id=clip_id,
                            included_in_evaluation=False,
                            exclusion_reason="missing_annotation",
                            errors=tuple(errs),
                        )
                    )
                    continue

                # Parse annotation JSON read-only
                try:
                    with ann_path.open("r", encoding="utf-8") as jf:
                        payload: Any = json.load(jf)
                    if not isinstance(payload, dict) or "quad" not in payload:
                        raise ValueError("Annotation JSON missing required top-level 'quad' field.")
                    raw_quad = payload["quad"]
                except Exception as exc:
                    errs.append(
                        EvaluationError(
                            category=ErrorCategory.SCHEMA_VALIDATION,
                            code="MALFORMED_ANNOTATION_JSON",
                            message=f"Failed to parse annotation JSON: {type(exc).__name__}: {exc}",
                            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                            context={"sample_id": sample_id, "annotation": _rel_posix(ann_path, self._root)},
                        )
                    )
                    sample = EvaluationSample(
                        dataset_id=DatasetId.MIDV500,
                        sample_id=sample_id,
                        image_path=_rel_posix(img_path, self._root),
                        image_width=max(w, 1),
                        image_height=max(h, 1),
                        image_channels=max(ch, 1),
                        image_mode=mode,
                        sample_category=SampleCategory.FRAME_IMAGE,
                        image_validity=img_val,
                        evaluation_stratum=Midv500Stratum.IN_BOUNDS.value,
                        exif_orientation=exif_o,
                        exif_applied=False,
                        exclusion_reason="malformed_annotation",
                        dataset_metadata={"category": cat_name, "clip_id": clip_id},
                    )
                    gt_rec = GroundTruthAnnotation(
                        sample_id=sample_id,
                        annotation_source=_rel_posix(ann_path, self._root),
                        annotation_coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
                        annotation_validity=AnnotationValidity.INVALID_JSON_OR_SCHEMA,
                        exclusion_reason="malformed_annotation",
                    )
                    records.append(
                        AdapterRecord(
                            sample=sample,
                            ground_truth=gt_rec,
                            population_scope=Midv500PopulationScope.COMPLETE.value,
                            group_or_cluster_id=clip_id,
                            included_in_evaluation=False,
                            exclusion_reason="malformed_annotation",
                            errors=tuple(errs),
                        )
                    )
                    continue

                norm = normalize_quad_annotation(
                    raw_quad,
                    coordinate_space=AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE,
                    raw_width=max(w, 1),
                    raw_height=max(h, 1),
                    exif_orientation=exif_o,
                )
                if norm.error is not None:
                    errs.append(norm.error)

                if norm.normalized_quad is not None and img_val == ImageValidity.VALID:
                    is_oob = has_out_of_bounds_corner(norm.normalized_quad.corners, float(w), float(h))
                    stratum = Midv500Stratum.OUT_OF_BOUNDS.value if is_oob else Midv500Stratum.IN_BOUNDS.value
                else:
                    stratum = Midv500Stratum.IN_BOUNDS.value

                included = (img_val == ImageValidity.VALID) and (norm.validity == AnnotationValidity.VALID)
                excl_reason = None if included else (
                    "invalid_image" if img_val != ImageValidity.VALID else "invalid_annotation"
                )

                sample = EvaluationSample(
                    dataset_id=DatasetId.MIDV500,
                    sample_id=sample_id,
                    image_path=_rel_posix(img_path, self._root),
                    image_width=max(w, 1),
                    image_height=max(h, 1),
                    image_channels=max(ch, 1),
                    image_mode=mode,
                    sample_category=SampleCategory.FRAME_IMAGE,
                    image_validity=img_val,
                    evaluation_stratum=stratum,
                    exif_orientation=exif_o,
                    exif_applied=norm.exif_transform_applied,
                    exclusion_reason=excl_reason,
                    dataset_metadata={"category": cat_name, "clip_id": clip_id},
                )
                gt_rec = GroundTruthAnnotation(
                    sample_id=sample_id,
                    annotation_source=_rel_posix(ann_path, self._root),
                    annotation_coordinate_space=norm.coordinate_space_out,
                    annotation_validity=norm.validity,
                    raw_corners_original=norm.raw_corners_original,
                    normalized_quad=norm.normalized_quad,
                    exclusion_reason=excl_reason,
                )
                records.append(
                    AdapterRecord(
                        sample=sample,
                        ground_truth=gt_rec,
                        population_scope=Midv500PopulationScope.COMPLETE.value,
                        group_or_cluster_id=clip_id,
                        included_in_evaluation=included,
                        exclusion_reason=excl_reason,
                        errors=tuple(errs),
                    )
                )

        return records
