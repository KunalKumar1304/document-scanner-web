"""Typed schemas for Phase 9 Stage 3 classical document classification (F117–F121).

Defines the exact seven SRS v1.3 document-class labels, immutable feature records,
rule-contribution evidence entries, per-class raw heuristic scores, and final
classification result.

Important boundaries:
- Uncalibrated raw heuristic scores are NOT probabilities and NOT F122 confidence
  estimates. F122 (``confidence_estimate``, ``is_uncertain``, ``top_k`` uncertainty
  gating) is intentionally deferred to Stage 4.
- All thresholds and rule weights remain provisional and uncalibrated
  (``is_provisional=True``, ``is_calibrated=False``,
  ``calibration_status="provisional_uncalibrated"``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

CLASSIFICATION_FEATURE_VERSION = "classical-layout-v1"
DEFAULT_CALIBRATION_STATUS = "provisional_uncalibrated"

CalibrationStatus = Literal["provisional_uncalibrated"]
DocumentClassLabel = Literal[
    "Identity Cards",
    "Receipts",
    "Invoices",
    "Forms",
    "Certificates",
    "Letters",
    "General Documents",
]
OrientationKind = Literal["portrait", "landscape", "square"]
FallbackReason = Literal[
    "blank_or_low_information",
    "too_small_for_layout",
    "weak_specific_evidence",
    "conflicting_specific_evidence",
]
ScoreKind = Literal["heuristic_rule_score"]

DOCUMENT_CLASSES: tuple[DocumentClassLabel, ...] = (
    "Identity Cards",
    "Receipts",
    "Invoices",
    "Forms",
    "Certificates",
    "Letters",
    "General Documents",
)

SPECIFIC_DOCUMENT_CLASSES: tuple[DocumentClassLabel, ...] = (
    "Identity Cards",
    "Receipts",
    "Invoices",
    "Forms",
    "Certificates",
    "Letters",
)


def _validate_provisional_metadata(
    is_provisional: bool,
    is_calibrated: bool,
    calibration_status: str,
) -> None:
    if type(is_provisional) is not bool or is_provisional is not True:
        raise ValueError(
            "Classification config must remain provisional (is_provisional=True) "
            "until approved labeled evaluation evidence is established."
        )
    if type(is_calibrated) is not bool or is_calibrated is not False:
        raise ValueError(
            "Classification config must remain uncalibrated (is_calibrated=False) "
            "until approved labeled evaluation evidence is established."
        )
    if calibration_status != DEFAULT_CALIBRATION_STATUS:
        raise ValueError(
            f"calibration_status must remain {DEFAULT_CALIBRATION_STATUS!r}, "
            f"got {calibration_status!r}."
        )


@dataclass(frozen=True)
class GeometricFeatures:
    """Resolution-normalized geometric and outer-frame descriptors."""

    original_width: int
    original_height: int
    working_width: int
    working_height: int
    scale_factor: float
    aspect_ratio_hw: float
    aspect_ratio_wh: float
    long_short_ratio: float
    orientation: OrientationKind
    region_occupancy: float
    margin_top: float
    margin_bottom: float
    margin_left: float
    margin_right: float
    has_outer_border: bool
    outer_border_coverage: float
    outer_border_thickness_norm: float
    decorative_border_score: float
    compact_card_ratio_score: float
    standard_page_ratio_score: float
    receipt_ratio_score: float


@dataclass(frozen=True)
class StructuralFeatures:
    """Morphology-derived line, intersection, grid, box, and stroke descriptors."""

    horizontal_line_density: float
    vertical_line_density: float
    h_line_count: int
    v_line_count: int
    intersection_count: int
    grid_cell_count: int
    grid_regularity: float
    table_grid_score: float
    checkbox_count: int
    checkbox_score: float
    field_box_count: int
    field_box_score: float
    underline_count: int
    underline_score: float


@dataclass(frozen=True)
class LayoutFeatures:
    """OCR-free projection and connected-component layout descriptors."""

    ink_density: float
    text_region_density: float
    text_line_count: int
    mean_line_width_ratio: float
    max_line_width_ratio: float
    active_col_width_ratio: float
    center_symmetry_score: float
    prose_paragraph_score: float
    sparse_field_band_score: float
    top_letterhead_margin_score: float
    salutation_signature_spacing_score: float
    item_price_row_score: float
    aligned_amount_col_score: float
    footer_totals_score: float
    signature_area_score: float
    photo_box_score: float
    seal_emblem_score: float
    label_field_alternation_score: float
    narrow_column_score: float


@dataclass(frozen=True)
class DocumentFeatures:
    """Aggregated classical CV feature bundle extracted without OCR or models."""

    geometry: GeometricFeatures
    structural: StructuralFeatures
    layout: LayoutFeatures
    luminance_std: float
    dynamic_range: float
    is_blank_or_low_info: bool
    low_info_reason: str | None = None
    feature_version: str = CLASSIFICATION_FEATURE_VERSION


@dataclass(frozen=True)
class RuleContribution:
    """Single interpretable rule contribution toward a class heuristic score."""

    rule_id: str
    feature_keys: tuple[str, ...]
    weight: float
    cue_strength: float
    contribution: float
    explanation: str


@dataclass(frozen=True)
class ClassScore:
    """Per-class raw heuristic rule score and traceable evidence breakdown."""

    label: DocumentClassLabel
    raw_score: float
    contributions: tuple[RuleContribution, ...]
    evidence_summary: str


@dataclass(frozen=True)
class ClassificationConfig:
    """Provisional heuristic classification thresholds (F117–F121)."""

    working_max_edge: int = 1000
    min_dimension_px: int = 32
    blank_std_min: float = 4.0
    blank_dynamic_range_min: float = 12.0
    blank_ink_density_min: float = 0.003
    min_specific_score: float = 0.42
    min_conflict_margin: float = 0.06
    is_provisional: bool = True
    is_calibrated: bool = False
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS
    feature_version: str = CLASSIFICATION_FEATURE_VERSION

    def __post_init__(self) -> None:
        _validate_provisional_metadata(
            self.is_provisional,
            self.is_calibrated,
            self.calibration_status,
        )
        if type(self.working_max_edge) is not int or self.working_max_edge < 64:
            raise ValueError("working_max_edge must be an int >= 64.")
        if type(self.min_dimension_px) is not int or self.min_dimension_px < 8:
            raise ValueError("min_dimension_px must be an int >= 8.")
        if not (0.0 <= self.min_specific_score <= 1.0):
            raise ValueError("min_specific_score must be in [0.0, 1.0].")
        if not (0.0 <= self.min_conflict_margin <= 1.0):
            raise ValueError("min_conflict_margin must be in [0.0, 1.0].")
        if (
            not isinstance(self.feature_version, str)
            or self.feature_version != CLASSIFICATION_FEATURE_VERSION
        ):
            raise ValueError(
                f"Unsupported feature_version {self.feature_version!r}; "
                f"expected {CLASSIFICATION_FEATURE_VERSION!r}."
            )


DEFAULT_CLASSIFICATION_CONFIG = ClassificationConfig()


@dataclass(frozen=True)
class DocumentClassificationResult:
    """Stateless seven-class heuristic classification output (F117–F121).

    Note: ``class_scores`` contains all seven exact SRS v1.3 labels with raw
    heuristic rule scores (``score_kind="heuristic_rule_score"``), never
    calibrated probabilities or F122 confidence estimates.
    """

    label: DocumentClassLabel
    selected_raw_score: float
    class_scores: tuple[ClassScore, ...]
    fallback_reason: FallbackReason | None
    features: DocumentFeatures
    original_width: int
    original_height: int
    working_width: int
    working_height: int
    scale_factor: float
    is_blank_or_low_info: bool
    score_kind: ScoreKind = "heuristic_rule_score"
    feature_version: str = CLASSIFICATION_FEATURE_VERSION
    is_provisional: bool = True
    is_calibrated: bool = False
    calibration_status: CalibrationStatus = DEFAULT_CALIBRATION_STATUS
