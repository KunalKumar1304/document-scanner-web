"""Explainable seven-class heuristic classification rules (Phase 9 Stage 3, F117–F121).

Each specific class aggregates orthogonal evidence groups whose positive weights sum
to ``1.0`` plus explicitly documented negative conflict guards to prevent brittle
single-threshold triggers and avoid double-counting derived cues.

Heuristic scores are NOT calibrated probabilities and NOT F122 confidence estimates.
"""

from __future__ import annotations

from app.classification.geometry import clamp01
from app.classification.schemas import (
    DEFAULT_CLASSIFICATION_CONFIG,
    DOCUMENT_CLASSES,
    ClassificationConfig,
    ClassScore,
    DocumentClassLabel,
    DocumentFeatures,
    FallbackReason,
    RuleContribution,
)


def _rule(
    rule_id: str,
    feature_keys: tuple[str, ...],
    weight: float,
    cue_strength: float,
    explanation: str,
) -> RuleContribution:
    cue = clamp01(cue_strength) if weight >= 0.0 else clamp01(cue_strength)
    return RuleContribution(
        rule_id=rule_id,
        feature_keys=feature_keys,
        weight=weight,
        cue_strength=cue,
        contribution=weight * cue,
        explanation=explanation,
    )


def _finalize_score(
    label: DocumentClassLabel,
    contributions: tuple[RuleContribution, ...],
) -> ClassScore:
    raw = clamp01(sum(c.contribution for c in contributions))
    top_pos = sorted(
        (c for c in contributions if c.contribution > 0.02),
        key=lambda c: (-c.contribution, c.rule_id),
    )[:3]
    if top_pos:
        parts = [f"{c.rule_id} (+{c.contribution:.2f})" for c in top_pos]
        summary = f"Top heuristic cues for {label}: " + ", ".join(parts) + "."
    else:
        summary = f"No strong heuristic cues triggered for {label}."
    return ClassScore(
        label=label,
        raw_score=raw,
        contributions=contributions,
        evidence_summary=summary,
    )


def _score_identity_card(f: DocumentFeatures) -> ClassScore:
    g, s, ly = f.geometry, f.structural, f.layout
    # Slight landscape preference; rotated portrait card retains 0.90x ratio credit.
    orient_factor = 1.0 if g.orientation == "landscape" else 0.90
    border_cue = g.outer_border_coverage * (1.0 - 0.55 * g.decorative_border_score)
    sparse_cue = (
        ly.sparse_field_band_score
        * (1.0 - 0.70 * ly.prose_paragraph_score)
        * (1.0 - 0.50 * s.table_grid_score)
    )
    cert_conflict = g.decorative_border_score * ly.seal_emblem_score
    struct_conflict = max(s.table_grid_score, ly.prose_paragraph_score)

    contribs = (
        _rule(
            "id_compact_card_ratio",
            ("geometry.compact_card_ratio_score", "geometry.orientation"),
            0.30,
            g.compact_card_ratio_score * orient_factor,
            f"Long/short ratio {g.long_short_ratio:.2f} vs ISO card ~1.46–1.68.",
        ),
        _rule(
            "id_plain_outer_frame",
            ("geometry.outer_border_coverage", "geometry.decorative_border_score"),
            0.20,
            border_cue,
            "Framed outer boundary discounted for ornate double certificate borders.",
        ),
        _rule(
            "id_offcenter_photo_box",
            ("layout.photo_box_score",),
            0.28,
            ly.photo_box_score,
            "Off-center portrait/photo-like region cue distinct from centered seals.",
        ),
        _rule(
            "id_sparse_field_bands",
            (
                "layout.sparse_field_band_score",
                "layout.prose_paragraph_score",
                "structural.table_grid_score",
            ),
            0.22,
            sparse_cue,
            "Sparse short horizontal field lines without dense prose or table grid.",
        ),
        _rule(
            "id_penalty_certificate_conflict",
            ("geometry.decorative_border_score", "layout.seal_emblem_score"),
            -0.28,
            cert_conflict,
            "Discounted when decorative double border co-occurs with centered seal.",
        ),
        _rule(
            "id_penalty_grid_or_prose",
            ("structural.table_grid_score", "layout.prose_paragraph_score"),
            -0.22,
            struct_conflict,
            "Discounted when heavy table grid or wide prose paragraphs dominate.",
        ),
    )
    return _finalize_score("Identity Cards", contribs)


def _score_receipt(f: DocumentFeatures) -> ClassScore:
    g, s, ly = f.geometry, f.structural, f.layout
    low_grid_border = (1.0 - s.table_grid_score) * (
        1.0 - 0.55 * g.outer_border_coverage
    )
    form_or_prose = max(ly.prose_paragraph_score, s.checkbox_score, s.field_box_score)
    cert_conflict = g.decorative_border_score * ly.seal_emblem_score

    contribs = (
        _rule(
            "receipt_elongated_ratio",
            ("geometry.receipt_ratio_score", "geometry.aspect_ratio_hw"),
            0.34,
            g.receipt_ratio_score,
            f"Elongated strip aspect (H/W={g.aspect_ratio_hw:.2f}, "
            f"long/short={g.long_short_ratio:.2f}).",
        ),
        _rule(
            "receipt_narrow_column",
            ("layout.narrow_column_score", "layout.active_col_width_ratio"),
            0.24,
            ly.narrow_column_score,
            f"Single-column layout occupancy ({ly.active_col_width_ratio:.2f}).",
        ),
        _rule(
            "receipt_item_price_rows",
            ("layout.item_price_row_score",),
            0.28,
            ly.item_price_row_score,
            "Stacked left-item / gap / right-price row layout cue.",
        ),
        _rule(
            "receipt_low_grid_border",
            ("structural.table_grid_score", "geometry.outer_border_coverage"),
            0.14,
            low_grid_border,
            "Absence of dense table grids and closed outer framing.",
        ),
        _rule(
            "receipt_penalty_prose_or_form",
            (
                "layout.prose_paragraph_score",
                "structural.checkbox_score",
                "structural.field_box_score",
            ),
            -0.30,
            form_or_prose,
            "Discounted for wide prose paragraphs, checkboxes, or entry boxes.",
        ),
        _rule(
            "receipt_penalty_certificate_conflict",
            ("geometry.decorative_border_score", "layout.seal_emblem_score"),
            -0.25,
            cert_conflict,
            "Discounted for decorative framed certificate signatures.",
        ),
    )
    return _finalize_score("Receipts", contribs)


def _score_invoice(f: DocumentFeatures) -> ClassScore:
    g, s, ly = f.geometry, f.structural, f.layout
    # Suppress form double-match when standalone form widgets dominate over grid.
    form_dom = clamp01(
        max(s.checkbox_score, s.field_box_score * (1.0 - s.table_grid_score))
        + 0.4 * s.underline_score * (1.0 - s.table_grid_score)
    )
    cert_conflict = g.decorative_border_score * ly.seal_emblem_score

    contribs = (
        _rule(
            "invoice_standard_page_ratio",
            ("geometry.standard_page_ratio_score",),
            0.16,
            g.standard_page_ratio_score,
            f"Standard page long/short ratio ({g.long_short_ratio:.2f}).",
        ),
        _rule(
            "invoice_table_grid",
            ("structural.table_grid_score", "structural.intersection_count"),
            0.36,
            s.table_grid_score,
            f"Interior multi-row/column table grid "
            f"({s.intersection_count} intersections, {s.grid_cell_count} cells).",
        ),
        _rule(
            "invoice_aligned_amount_col",
            ("layout.aligned_amount_col_score",),
            0.26,
            ly.aligned_amount_col_score,
            "Right-aligned column of short amount-like segments.",
        ),
        _rule(
            "invoice_footer_totals",
            ("layout.footer_totals_score",),
            0.22,
            ly.footer_totals_score,
            "Compact bottom-right summary/totals block cue.",
        ),
        _rule(
            "invoice_penalty_form_widgets",
            (
                "structural.checkbox_score",
                "structural.field_box_score",
                "structural.underline_score",
            ),
            -0.30,
            form_dom,
            "Discounted when checkboxes, standalone boxes, or underlines dominate.",
        ),
        _rule(
            "invoice_penalty_certificate_conflict",
            ("geometry.decorative_border_score", "layout.seal_emblem_score"),
            -0.25,
            cert_conflict,
            "Discounted for decorative certificate borders with centered seal.",
        ),
    )
    return _finalize_score("Invoices", contribs)


def _score_form(f: DocumentFeatures) -> ClassScore:
    g, s, ly = f.geometry, f.structural, f.layout
    # Separate pure certificate signature underline from multi-underline forms.
    underline_effective = s.underline_score * (
        1.0 - 0.70 * g.decorative_border_score * ly.seal_emblem_score
        if s.underline_count <= 2
        else 1.0
    )
    # Invoice dominance guard: strong closed grid + aligned amounts + footer totals
    # remains active even when form checkboxes are mixed in (hybrid ambiguity).
    invoice_dom = clamp01(
        0.45 * s.table_grid_score
        + 0.30 * ly.aligned_amount_col_score
        + 0.25 * ly.footer_totals_score
    )

    contribs = (
        _rule(
            "form_standard_page_ratio",
            ("geometry.standard_page_ratio_score",),
            0.14,
            g.standard_page_ratio_score,
            f"Standard page long/short ratio ({g.long_short_ratio:.2f}).",
        ),
        _rule(
            "form_standalone_field_boxes",
            ("structural.field_box_score", "structural.field_box_count"),
            0.26,
            s.field_box_score,
            f"{s.field_box_count} standalone hollow rectangular entry box(es).",
        ),
        _rule(
            "form_checkboxes",
            ("structural.checkbox_score", "structural.checkbox_count"),
            0.22,
            s.checkbox_score,
            f"{s.checkbox_count} hollow square checkbox contour(s).",
        ),
        _rule(
            "form_underlines",
            ("structural.underline_score", "structural.underline_count"),
            0.20,
            underline_effective,
            f"{s.underline_count} standalone horizontal entry underline(s).",
        ),
        _rule(
            "form_label_field_alternation",
            ("layout.label_field_alternation_score",),
            0.18,
            ly.label_field_alternation_score,
            "Repeated alternating short label/entry-gap row structure.",
        ),
        _rule(
            "form_penalty_invoice_dominance",
            (
                "structural.table_grid_score",
                "layout.aligned_amount_col_score",
                "layout.footer_totals_score",
            ),
            -0.30,
            invoice_dom,
            "Discounted when table grid, amount column, and footer totals dominate.",
        ),
    )
    return _finalize_score("Forms", contribs)


def _score_certificate(f: DocumentFeatures) -> ClassScore:
    g, s, ly = f.geometry, f.structural, f.layout
    # Slight landscape preference; portrait certificates retain 0.85x ratio credit.
    orient_factor = 1.0 if g.orientation == "landscape" else 0.85
    # Reward ornate double border strongly; plain outer border alone gets modest credit.
    border_cue = max(g.decorative_border_score, 0.35 * g.outer_border_coverage)
    sym_sparse = ly.center_symmetry_score * clamp01(
        0.55 + 0.45 * ly.sparse_field_band_score
    )
    # Strong ID card conflict guard: off-center photo box + card aspect ratio.
    id_conflict = ly.photo_box_score * max(g.compact_card_ratio_score, 0.50)
    other_conflict = max(
        s.table_grid_score,
        s.checkbox_score,
        ly.prose_paragraph_score * (1.0 - g.decorative_border_score),
    )

    contribs = (
        _rule(
            "cert_page_ratio",
            ("geometry.standard_page_ratio_score", "geometry.orientation"),
            0.16,
            max(g.standard_page_ratio_score, 0.45 * g.compact_card_ratio_score)
            * orient_factor,
            f"Certificate frame ratio {g.long_short_ratio:.2f} ({g.orientation}).",
        ),
        _rule(
            "cert_decorative_border",
            ("geometry.decorative_border_score", "geometry.outer_border_coverage"),
            0.28,
            border_cue,
            "Decorative/double outer frame cue (plain frame discounted).",
        ),
        _rule(
            "cert_centered_symmetry",
            ("layout.center_symmetry_score", "layout.sparse_field_band_score"),
            0.24,
            sym_sparse,
            f"Horizontally centered sparse text layout "
            f"(symmetry={ly.center_symmetry_score:.2f}).",
        ),
        _rule(
            "cert_centered_seal",
            ("layout.seal_emblem_score",),
            0.18,
            ly.seal_emblem_score,
            "Compact horizontally centered seal/emblem-like region.",
        ),
        _rule(
            "cert_signature_area",
            ("layout.signature_area_score",),
            0.14,
            ly.signature_area_score,
            "Sparse bottom signature area/underline cue.",
        ),
        _rule(
            "cert_penalty_id_photo_conflict",
            ("layout.photo_box_score", "geometry.compact_card_ratio_score"),
            -0.30,
            id_conflict,
            "Discounted when off-center photo box indicates an Identity Card.",
        ),
        _rule(
            "cert_penalty_grid_or_prose",
            (
                "structural.table_grid_score",
                "structural.checkbox_score",
                "layout.prose_paragraph_score",
            ),
            -0.25,
            other_conflict,
            "Discounted for table grids, checkboxes, or unframed wide prose.",
        ),
    )
    return _finalize_score("Certificates", contribs)


def _score_letter(f: DocumentFeatures) -> ClassScore:
    g, s, ly = f.geometry, f.structural, f.layout
    orient_factor = 1.0 if g.orientation == "portrait" else 0.85
    header_salutation = clamp01(
        0.45 * ly.top_letterhead_margin_score
        + 0.55 * ly.salutation_signature_spacing_score
    )
    low_structure = (
        (1.0 - s.table_grid_score)
        * (1.0 - 0.70 * s.checkbox_score)
        * (1.0 - 0.70 * g.decorative_border_score)
        * (1.0 - 0.65 * g.receipt_ratio_score)
    )
    sym_conflict = clamp01((ly.center_symmetry_score - 0.74) / 0.26)
    id_conflict = ly.photo_box_score * max(g.compact_card_ratio_score, 0.45)
    struct_conflict = max(
        s.table_grid_score,
        s.checkbox_score,
        g.decorative_border_score * ly.seal_emblem_score,
        id_conflict,
    )

    contribs = (
        _rule(
            "letter_standard_portrait_ratio",
            ("geometry.standard_page_ratio_score", "geometry.orientation"),
            0.18,
            g.standard_page_ratio_score * orient_factor,
            f"Standard page ratio ({g.long_short_ratio:.2f}, {g.orientation}).",
        ),
        _rule(
            "letter_prose_paragraphs",
            ("layout.prose_paragraph_score",),
            0.36,
            ly.prose_paragraph_score,
            "Left-aligned wide multi-line prose paragraph structure.",
        ),
        _rule(
            "letter_salutation_signature_spacing",
            (
                "layout.top_letterhead_margin_score",
                "layout.salutation_signature_spacing_score",
            ),
            0.24,
            header_salutation,
            "Clean top margin plus salutation/signature spacing cues.",
        ),
        _rule(
            "letter_low_grid_structure",
            (
                "structural.table_grid_score",
                "structural.checkbox_score",
                "geometry.decorative_border_score",
                "geometry.receipt_ratio_score",
            ),
            0.22,
            low_structure,
            "Absence of table grids, checkboxes, decorative frames, or strip ratio.",
        ),
        _rule(
            "letter_penalty_structure_or_symmetry",
            (
                "structural.table_grid_score",
                "structural.checkbox_score",
                "geometry.decorative_border_score",
                "layout.center_symmetry_score",
            ),
            -0.28,
            max(struct_conflict, 0.75 * sym_conflict),
            "Discounted for structured grids, checkboxes, ornate seals, or symmetry.",
        ),
    )
    return _finalize_score("Letters", contribs)


def _score_general_document(
    features: DocumentFeatures,
    specific_scores: list[ClassScore],
    config: ClassificationConfig,
) -> ClassScore:
    if features.is_blank_or_low_info:
        return ClassScore(
            label="General Documents",
            raw_score=0.0,
            contributions=(
                _rule(
                    "general_low_information_fallback",
                    ("is_blank_or_low_info",),
                    0.0,
                    1.0,
                    f"Fallback due to insufficient visual detail "
                    f"({features.low_info_reason}).",
                ),
            ),
            evidence_summary=(
                "Fallback to General Documents due to blank, uniform, or too-small "
                "input; raw heuristic score kept at 0.00."
            ),
        )

    ranked = sorted(specific_scores, key=lambda c: (-c.raw_score, c.label))
    top1 = ranked[0].raw_score
    top2 = ranked[1].raw_score
    margin = top1 - top2

    weak_cue = clamp01((config.min_specific_score + 0.12 - top1) / 0.40)
    conflict_cue = (
        clamp01((config.min_conflict_margin + 0.06 - margin) / 0.12)
        if top1 >= 0.25
        else 0.0
    )

    contribs = (
        _rule(
            "general_weak_specific_evidence",
            ("max_specific_raw_score",),
            0.60,
            weak_cue,
            f"Best specific heuristic score is {top1:.2f} "
            f"(threshold {config.min_specific_score:.2f}).",
        ),
        _rule(
            "general_mixed_layout_conflict",
            ("top_two_specific_margin",),
            0.40,
            conflict_cue,
            f"Top two specific classes differ by {margin:.2f} "
            f"({ranked[0].label} vs {ranked[1].label}).",
        ),
    )
    return _finalize_score("General Documents", contribs)


def score_document_classes(
    features: DocumentFeatures,
    *,
    config: ClassificationConfig = DEFAULT_CLASSIFICATION_CONFIG,
) -> tuple[DocumentClassLabel, float, tuple[ClassScore, ...], FallbackReason | None]:
    """Compute all seven raw heuristic scores and apply weak/conflict fallback."""
    if features.is_blank_or_low_info:
        zero_scores: list[ClassScore] = []
        for label in DOCUMENT_CLASSES:
            if label == "General Documents":
                continue
            zero_scores.append(
                ClassScore(
                    label=label,
                    raw_score=0.0,
                    contributions=(),
                    evidence_summary=(
                        f"Insufficient visual information ({features.low_info_reason})."
                    ),
                )
            )
        gen = _score_general_document(features, zero_scores, config)
        ordered = tuple(
            sorted((*zero_scores, gen), key=lambda c: (-c.raw_score, c.label))
        )
        reason: FallbackReason = (
            "too_small_for_layout"
            if features.low_info_reason == "too_small_for_layout"
            else "blank_or_low_information"
        )
        return "General Documents", gen.raw_score, ordered, reason

    specific = [
        _score_identity_card(features),
        _score_receipt(features),
        _score_invoice(features),
        _score_form(features),
        _score_certificate(features),
        _score_letter(features),
    ]
    gen = _score_general_document(features, specific, config)

    ranked_specific = sorted(specific, key=lambda c: (-c.raw_score, c.label))
    top1 = ranked_specific[0]
    top2 = ranked_specific[1]

    all_scores = tuple(sorted((*specific, gen), key=lambda c: (-c.raw_score, c.label)))

    if top1.raw_score < config.min_specific_score:
        return "General Documents", gen.raw_score, all_scores, "weak_specific_evidence"
    if (top1.raw_score - top2.raw_score) < config.min_conflict_margin:
        return (
            "General Documents",
            gen.raw_score,
            all_scores,
            "conflicting_specific_evidence",
        )
    return top1.label, top1.raw_score, all_scores, None
