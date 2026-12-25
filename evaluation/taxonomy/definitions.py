"""Canonical evaluation taxonomies aligned with SRS v1.4 and Phase 3 Step 3 D1-D7.

Important:
- MIDV-500 defines exactly two mutually exclusive frame strata: `in_bounds` and `out_of_bounds`.
  `complete` is the overall frame evaluation population scope, NOT a third mutually exclusive stratum.
- Failure outcomes (`NO_DETECTION`, `INVALID_GEOMETRY`, `TIMEOUT`, `ERROR`) remain inside the
  valid-ground-truth evaluation denominator and receive IoU = 0.0 during later metric stages.
"""

from __future__ import annotations

from enum import Enum


class DatasetId(str, Enum):
    """Canonical dataset identifiers."""

    MIDV500 = "midv500"
    MENDELEY = "mendeley_x3nm4cxr83_3"
    SMARTDOC_2015_C1 = "smartdoc_2015_c1"  # Deferred per D6 (reserved identifier only)
    SMARTDOC_QA = "smartdoc_qa"
    UVDOC = "uvdoc"
    DOCREAL = "docreal"
    DOCUNET_ORIGINAL = "docunet_original"
    DIR300 = "dir300"


class Midv500Stratum(str, Enum):
    """The two mutually exclusive MIDV-500 frame evaluation strata (approved D5 correction)."""

    IN_BOUNDS = "in_bounds"
    OUT_OF_BOUNDS = "out_of_bounds"


class Midv500PopulationScope(str, Enum):
    """Overall MIDV-500 population scopes (kept distinct from mutually exclusive frame strata)."""

    COMPLETE = "complete"
    TEMPLATE_EXCLUDED = "template_excluded"


class MendeleyStratum(str, Enum):
    """Mendeley Document Corner verified/quarantined cohort classifications."""

    VERIFIED_INDIVIDUAL = "verified_individual"
    VERIFIED_STRATUM_INFERRED = "verified_stratum_inferred"
    QUARANTINED_UNRESOLVED_SPACE = "quarantined_unresolved_space"
    EXCLUDED_INVALID_GEOMETRY = "excluded_invalid_geometry"
    EXCLUDED_VISUAL_MISMATCH = "excluded_visual_mismatch"


class SampleCategory(str, Enum):
    """High-level sample role within an evaluation manifest."""

    FRAME_IMAGE = "frame_image"
    SMARTPHONE_PHOTO = "smartphone_photo"
    TEMPLATE_ASSET = "template_asset"
    QUALITY_STRESS_IMAGE = "quality_stress_image"
    QUALITATIVE_ONLY = "qualitative_only"


class ImageValidity(str, Enum):
    """Source image readability/format validity classification."""

    VALID = "valid"
    INVALID_CORRUPT = "invalid_corrupt"
    UNSUPPORTED_FORMAT = "unsupported_format"
    ZERO_BYTE = "zero_byte"
    MISSING = "missing"


class AnnotationValidity(str, Enum):
    """Ground-truth annotation validity classification."""

    VALID = "valid"
    MISSING = "missing"
    INVALID_JSON_OR_SCHEMA = "invalid_json_or_schema"
    INVALID_GEOMETRY = "invalid_geometry"
    UNRESOLVED_SPACE = "unresolved_space"


class AnnotationCoordinateSpace(str, Enum):
    """Coordinate-space provenance for ground-truth annotations."""

    RAW_IMAGE_SPACE = "raw_image_space"
    EXIF_CORRECTED_SPACE = "exif_corrected_space"
    AMBIGUOUS_UNRESOLVED = "ambiguous_unresolved"
    NONE = "none"


class GeometryValidity(str, Enum):
    """Document quadrilateral structural/geometric validity classification.

    Stage 1 defines the classification taxonomy only; polygon clipping/IoU
    algorithms belong to Stage 2.
    """

    VALID_CONVEX_QUAD = "valid_convex_quad"
    INVALID_POINT_COUNT = "invalid_point_count"
    INVALID_COORDINATE = "invalid_coordinate"
    NON_FINITE_COORDINATE = "non_finite_coordinate"
    DUPLICATE_CORNERS = "duplicate_corners"
    DEGENERATE_AREA = "degenerate_area"
    SELF_INTERSECTING = "self_intersecting"
    NON_CONVEX = "non_convex"


class EvaluationOutcome(str, Enum):
    """Canonical structured outcome taxonomy for every evaluation sample."""

    SUCCESS = "SUCCESS"
    NO_DETECTION = "NO_DETECTION"
    INVALID_GEOMETRY = "INVALID_GEOMETRY"
    OUT_OF_BOUNDS_PREDICTION = "OUT_OF_BOUNDS_PREDICTION"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"
    INVALID_IMAGE = "INVALID_IMAGE"
    INVALID_ANNOTATION = "INVALID_ANNOTATION"
    EXCLUDED_BY_PROTOCOL = "EXCLUDED_BY_PROTOCOL"


class DenominatorMembership(str, Enum):
    """Whether a sample participates in the valid-ground-truth evaluation denominator."""

    INCLUDED = "included"
    EXCLUDED_GT_OR_PROTOCOL = "excluded_gt_or_protocol"


# Outcomes that ALWAYS remain inside the valid-GT evaluation denominator.
# `NO_DETECTION`, `INVALID_GEOMETRY`, `TIMEOUT`, and `ERROR` receive IoU = 0.0
# during later metric calculation stages (Stage 2+).
VALID_GT_DENOMINATOR_OUTCOMES: frozenset[EvaluationOutcome] = frozenset(
    {
        EvaluationOutcome.SUCCESS,
        EvaluationOutcome.OUT_OF_BOUNDS_PREDICTION,
        EvaluationOutcome.NO_DETECTION,
        EvaluationOutcome.INVALID_GEOMETRY,
        EvaluationOutcome.TIMEOUT,
        EvaluationOutcome.ERROR,
    }
)

# Explicit alias mapping reconciling Step 3 protocol wording (`PROCESSING_ERROR`)
# with canonical Stage 1 outcome label (`ERROR`).
OUTCOME_ALIAS_MAP: dict[str, EvaluationOutcome] = {
    "PROCESSING_ERROR": EvaluationOutcome.ERROR,
}


def normalize_outcome_label(label: str | EvaluationOutcome) -> EvaluationOutcome:
    """Resolve an outcome label or approved alias to its canonical EvaluationOutcome."""
    if isinstance(label, EvaluationOutcome):
        return label
    if not isinstance(label, str) or not label.strip():
        raise ValueError(f"Outcome label must be a non-empty string, got {label!r}.")
    cleaned = label.strip().upper()
    if cleaned in OUTCOME_ALIAS_MAP:
        return OUTCOME_ALIAS_MAP[cleaned]
    try:
        return EvaluationOutcome(cleaned)
    except ValueError as exc:
        raise ValueError(f"Unknown evaluation outcome label: {label!r}.") from exc


def classify_denominator_membership(outcome: EvaluationOutcome) -> DenominatorMembership:
    """Return whether an outcome belongs in the valid-GT evaluation denominator."""
    if not isinstance(outcome, EvaluationOutcome):
        raise TypeError(f"Expected EvaluationOutcome, got {type(outcome).__name__}.")
    if outcome in VALID_GT_DENOMINATOR_OUTCOMES:
        return DenominatorMembership.INCLUDED
    return DenominatorMembership.EXCLUDED_GT_OR_PROTOCOL
