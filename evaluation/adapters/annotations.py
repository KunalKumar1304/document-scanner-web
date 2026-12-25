"""Shared annotation normalization and continuous-boundary EXIF transformations.

Matches PHASE3_STEP3_EVALUATION_PROTOCOL.md §5 exactly (continuous boundary domain
[0, W_raw] x [0, H_raw], origin top-left, +X right, +Y down):
  - Orientation 1 (Normal):         (x, y) -> (x, y),                size (W_raw, H_raw)
  - Orientation 3 (Rotate 180°):    (x, y) -> (W_raw - x, H_raw - y), size (W_raw, H_raw)
  - Orientation 6 (Rotate 90° CW):  (x, y) -> (H_raw - y, x),         size (H_raw, W_raw)
  - Orientation 8 (Rotate 270° CW): (x, y) -> (y, W_raw - x),         size (H_raw, W_raw)

Unsupported EXIF orientations (2, 4, 5, 7) are rejected with structured errors rather
than guessed. Out-of-bounds coordinates are preserved verbatim without clamping.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Sequence

from evaluation.contracts import (
    ContractValidationError,
    DocumentQuad,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
)
from evaluation.geometry import Point2D, validate_quadrilateral
from evaluation.taxonomy import AnnotationCoordinateSpace, AnnotationValidity

SUPPORTED_EXIF_ORIENTATIONS: frozenset[int] = frozenset({1, 3, 6, 8})

MODE_CHANNEL_COUNTS: dict[str, int] = {
    "L": 1,
    "LA": 2,
    "RGB": 3,
    "RGBA": 4,
    "CMYK": 4,
    "YCbCr": 3,
    "P": 1,
    "1": 1,
}


def image_channels_from_mode(mode: str) -> int:
    """Return channel count for a Pillow image mode without modifying the image."""
    if mode in MODE_CHANNEL_COUNTS:
        return MODE_CHANNEL_COUNTS[mode]
    raise ContractValidationError(
        [
            EvaluationError(
                category=ErrorCategory.IMAGE_IO,
                code="UNSUPPORTED_IMAGE_MODE",
                message=f"Unsupported image color mode: {mode!r}.",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"mode": mode},
            )
        ]
    )


def _validate_exif_orientation(exif_orientation: int | None) -> int:
    if exif_orientation is None:
        return 1
    if exif_orientation not in SUPPORTED_EXIF_ORIENTATIONS:
        raise ContractValidationError(
            [
                EvaluationError(
                    category=ErrorCategory.DATA_INTEGRITY,
                    code="UNSUPPORTED_EXIF_ORIENTATION",
                    message=(
                        f"EXIF orientation {exif_orientation!r} is unsupported; "
                        f"supported values are {sorted(SUPPORTED_EXIF_ORIENTATIONS)} or None."
                    ),
                    recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                    context={"exif_orientation": exif_orientation},
                )
            ]
        )
    return exif_orientation


def exif_corrected_dimensions(
    raw_width: int,
    raw_height: int,
    exif_orientation: int | None,
) -> tuple[int, int]:
    """Compute EXIF-corrected (width, height) for orientations 1, 3, 6, 8."""
    orient = _validate_exif_orientation(exif_orientation)
    if orient in (1, 3):
        return raw_width, raw_height
    return raw_height, raw_width


def transform_point_exif(
    x: float,
    y: float,
    raw_width: float,
    raw_height: float,
    exif_orientation: int | None,
) -> Point2D:
    """Transform one continuous boundary point from raw image space to EXIF-corrected space."""
    orient = _validate_exif_orientation(exif_orientation)
    if orient == 1:
        return (x, y)
    if orient == 3:
        return (raw_width - x, raw_height - y)
    if orient == 6:
        return (raw_height - y, x)
    # orient == 8
    return (y, raw_width - x)


def transform_corners_exif(
    corners: Sequence[Point2D],
    raw_width: float,
    raw_height: float,
    exif_orientation: int | None,
    *,
    already_applied: bool = False,
) -> tuple[Point2D, ...]:
    """Transform corners into EXIF-corrected space with double-correction prevention.

    Raises ContractValidationError if `already_applied=True` and a non-identity EXIF
    orientation (3, 6, 8) is requested again.
    """
    orient = _validate_exif_orientation(exif_orientation)
    if already_applied:
        if orient != 1:
            raise ContractValidationError(
                [
                    EvaluationError(
                        category=ErrorCategory.PREPROCESSING,
                        code="DOUBLE_EXIF_CORRECTION_PREVENTED",
                        message=(
                            f"Refusing to apply EXIF orientation {orient} again: "
                            "EXIF transform has already been applied to these coordinates."
                        ),
                        recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                        context={"exif_orientation": orient},
                    )
                ]
            )
        return tuple((float(p[0]), float(p[1])) for p in corners)

    return tuple(
        transform_point_exif(float(p[0]), float(p[1]), float(raw_width), float(raw_height), orient)
        for p in corners
    )


@dataclass(frozen=True)
class NormalizedAnnotationResult:
    """Output of shared annotation normalization preserving raw and transformed coords."""

    validity: AnnotationValidity
    coordinate_space_out: AnnotationCoordinateSpace
    raw_corners_original: tuple[Point2D, ...] | None
    normalized_quad: DocumentQuad | None
    exif_transform_applied: bool
    error: EvaluationError | None = None


def _parse_raw_points(raw_quad: Any) -> tuple[tuple[Point2D, ...] | None, EvaluationError | None]:
    if not isinstance(raw_quad, (list, tuple)):
        return None, EvaluationError(
            category=ErrorCategory.SCHEMA_VALIDATION,
            code="ANNOTATION_QUAD_NOT_SEQUENCE",
            message=f"Annotation quad must be a list/tuple, got {type(raw_quad).__name__}.",
            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
        )
    if len(raw_quad) != 4:
        return None, EvaluationError(
            category=ErrorCategory.GEOMETRY,
            code="QUAD_INVALID_POINT_COUNT",
            message=f"Annotation quad must contain exactly 4 points, got {len(raw_quad)}.",
            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
        )
    parsed: list[Point2D] = []
    for idx, pt in enumerate(raw_quad):
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            return None, EvaluationError(
                category=ErrorCategory.GEOMETRY,
                code="QUAD_INVALID_POINT_SHAPE",
                message=f"Annotation point[{idx}] must have exactly 2 coordinates.",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"index": idx},
            )
        x, y = pt[0], pt[1]
        if (
            not isinstance(x, (int, float))
            or isinstance(x, bool)
            or not isinstance(y, (int, float))
            or isinstance(y, bool)
        ):
            return None, EvaluationError(
                category=ErrorCategory.GEOMETRY,
                code="QUAD_NON_NUMERIC_COORDINATE",
                message=f"Annotation point[{idx}] has non-numeric coordinates.",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"index": idx},
            )
        xf, yf = float(x), float(y)
        if not (math.isfinite(xf) and math.isfinite(yf)):
            return None, EvaluationError(
                category=ErrorCategory.GEOMETRY,
                code="QUAD_NON_FINITE_COORDINATE",
                message=f"Annotation point[{idx}] has non-finite coordinates.",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"index": idx},
            )
        parsed.append((xf, yf))
    return tuple(parsed), None


def normalize_quad_annotation(
    raw_quad: Any,
    *,
    coordinate_space: AnnotationCoordinateSpace,
    raw_width: int,
    raw_height: int,
    exif_orientation: int | None = None,
    exif_already_applied: bool = False,
) -> NormalizedAnnotationResult:
    """Validate and normalize a raw 4-point annotation into a DocumentQuad.

    - Never clamps out-of-bounds coordinates.
    - Never silently repairs invalid geometry.
    - Rejects ambiguous/unresolved coordinate space with a structured error.
    - Applies EXIF transformation only when source space is RAW_IMAGE_SPACE.
    """
    if coordinate_space in (
        AnnotationCoordinateSpace.AMBIGUOUS_UNRESOLVED,
        AnnotationCoordinateSpace.NONE,
    ):
        err = EvaluationError(
            category=ErrorCategory.DATA_INTEGRITY,
            code="AMBIGUOUS_COORDINATE_SPACE",
            message=(
                f"Cannot normalize annotation with coordinate_space={coordinate_space.value!r}; "
                "source convention is unresolved."
            ),
            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
            context={"coordinate_space": coordinate_space.value},
        )
        return NormalizedAnnotationResult(
            validity=AnnotationValidity.UNRESOLVED_SPACE,
            coordinate_space_out=coordinate_space,
            raw_corners_original=None,
            normalized_quad=None,
            exif_transform_applied=False,
            error=err,
        )

    raw_pts, parse_err = _parse_raw_points(raw_quad)
    if parse_err is not None or raw_pts is None:
        return NormalizedAnnotationResult(
            validity=AnnotationValidity.INVALID_JSON_OR_SCHEMA,
            coordinate_space_out=coordinate_space,
            raw_corners_original=None,
            normalized_quad=None,
            exif_transform_applied=False,
            error=parse_err,
        )

    if coordinate_space == AnnotationCoordinateSpace.RAW_IMAGE_SPACE:
        try:
            orient = _validate_exif_orientation(exif_orientation)
            transformed = transform_corners_exif(
                raw_pts,
                raw_width,
                raw_height,
                orient,
                already_applied=exif_already_applied,
            )
            transform_applied = (orient != 1) and (not exif_already_applied)
            out_space = AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE
        except ContractValidationError as exc:
            return NormalizedAnnotationResult(
                validity=AnnotationValidity.INVALID_JSON_OR_SCHEMA,
                coordinate_space_out=coordinate_space,
                raw_corners_original=raw_pts,
                normalized_quad=None,
                exif_transform_applied=False,
                error=exc.errors[0],
            )
    else:
        # Already in EXIF-corrected space: keep coordinates unchanged.
        transformed = raw_pts
        transform_applied = False
        out_space = AnnotationCoordinateSpace.EXIF_CORRECTED_SPACE

    geo_res = validate_quadrilateral(transformed)
    if not geo_res.is_valid or geo_res.corners is None:
        return NormalizedAnnotationResult(
            validity=AnnotationValidity.INVALID_GEOMETRY,
            coordinate_space_out=out_space,
            raw_corners_original=raw_pts,
            normalized_quad=None,
            exif_transform_applied=transform_applied,
            error=geo_res.error,
        )

    quad = DocumentQuad(
        corners=geo_res.corners,
        coordinate_space=out_space,
        validity=geo_res.validity,
    )
    return NormalizedAnnotationResult(
        validity=AnnotationValidity.VALID,
        coordinate_space_out=out_space,
        raw_corners_original=raw_pts,
        normalized_quad=quad,
        exif_transform_applied=transform_applied,
        error=None,
    )
