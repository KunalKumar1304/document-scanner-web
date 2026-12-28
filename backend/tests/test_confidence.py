"""Unit tests for Phase 9 Stage 4 F122 classification confidence & uncertainty."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from app.classification import DOCUMENT_CLASSES, ClassScore, classify_document
from app.services.classification_confidence import (
    CLASSIFICATION_CONFIDENCE_VERSION,
    DEFAULT_CONFIDENCE_CONFIG,
    ConfidenceConfig,
    compute_confidence_from_scores,
    evaluate_classification_confidence,
)


def _cs(label: str, score: float, summary: str = "synthetic") -> ClassScore:
    return ClassScore(
        label=label,  # type: ignore[arg-type]
        raw_score=score,
        contributions=(),
        evidence_summary=summary,
    )


def _seven(overrides: dict[str, float]) -> tuple[ClassScore, ...]:
    return tuple(_cs(lbl, overrides.get(lbl, 0.10)) for lbl in DOCUMENT_CLASSES)


def test_confidence_config_validation_and_provisional_locks() -> None:
    cfg = DEFAULT_CONFIDENCE_CONFIG
    assert cfg.confidence_uncertainty_threshold == pytest.approx(0.55)
    assert cfg.margin_uncertainty_threshold == pytest.approx(0.12)
    assert cfg.confidence_version == CLASSIFICATION_CONFIDENCE_VERSION
    assert cfg.is_provisional is True
    assert cfg.is_calibrated is False
    assert cfg.calibration_status == "provisional_uncalibrated"
    assert ConfidenceConfig(**dataclasses.asdict(cfg)) == cfg

    for bad in (
        {"is_provisional": False},
        {"is_calibrated": True},
        {"is_calibrated": 0},
        {"calibration_status": "calibrated"},
        {"strength_weight": 0.80, "margin_weight": 0.30},
        {"confidence_uncertainty_threshold": 1.1},
        {"margin_uncertainty_threshold": -0.01},
        {"margin_saturation": 0.0},
        {"fallback_confidence_cap": 0.60},
        {"default_top_k": 0},
        {"default_top_k": True},
        {"confidence_version": "other-v2"},
    ):
        with pytest.raises(ValueError):
            ConfidenceConfig(**bad)
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.is_calibrated = True  # type: ignore[misc]


def test_high_confidence_vs_low_confidence_and_margins() -> None:
    # High separation: top1=0.85, top2=0.25, margin=0.60 -> confident heuristic.
    high = compute_confidence_from_scores(
        _seven({"Invoices": 0.85, "Forms": 0.25, "General Documents": 0.0}),
        selected_label="Invoices",
    )
    assert high.label == "Invoices"
    assert high.classification_score == pytest.approx(0.85)
    assert high.margin == pytest.approx(0.60)
    assert high.confidence_estimate == pytest.approx(0.65 * 0.85 + 0.35 * 1.0)
    assert high.is_uncertain is False
    assert high.uncertainty_reasons == ()
    assert high.confidence_kind == "heuristic_estimate"
    assert high.is_provisional is True
    assert high.is_calibrated is False

    # No probability field allowed anywhere on result or candidates.
    res_fields = {f.name for f in dataclasses.fields(high)}
    assert "probability" not in res_fields
    assert "calibrated_probability" not in res_fields
    assert "probability" not in {
        f.name for f in dataclasses.fields(high.top_k_candidates[0])
    }

    # Small top-two margin triggers uncertainty even with high top-1 score.
    tight = compute_confidence_from_scores(
        _seven({"Invoices": 0.80, "Forms": 0.72, "General Documents": 0.0}),
        selected_label="Invoices",
    )
    assert tight.margin == pytest.approx(0.08)
    assert tight.is_uncertain is True
    assert "small_top_two_margin" in tight.uncertainty_reasons

    # Low confidence score triggers uncertainty even when margin >= 0.12.
    low = compute_confidence_from_scores(
        _seven({"Letters": 0.35, "Forms": 0.10, "General Documents": 0.20}),
        selected_label="Letters",
    )
    assert low.margin == pytest.approx(0.25)
    assert low.confidence_estimate < 0.55
    assert low.is_uncertain is True
    assert "low_confidence_estimate" in low.uncertainty_reasons


def test_exact_uncertainty_threshold_boundaries() -> None:
    # margin == 0.12 and confidence_estimate == 0.55 -> NOT uncertain.
    # 0.65 * s + 0.35 * (0.12 / 0.40) = 0.65 * s + 0.105 = 0.55 => s = 0.445 / 0.65
    s_exact = 0.445 / 0.65
    at_boundary = compute_confidence_from_scores(
        _seven(
            {"Forms": s_exact, "Invoices": s_exact - 0.12, "General Documents": 0.0}
        ),
        selected_label="Forms",
    )
    assert at_boundary.margin == pytest.approx(0.12, abs=1e-9)
    assert at_boundary.confidence_estimate == pytest.approx(0.55, abs=1e-9)
    assert at_boundary.is_uncertain is False

    # Slightly below margin threshold (0.119) -> uncertain.
    below_margin = compute_confidence_from_scores(
        _seven({"Forms": 0.80, "Invoices": 0.681, "General Documents": 0.0}),
        selected_label="Forms",
    )
    assert below_margin.margin < 0.12
    assert below_margin.is_uncertain is True
    assert "small_top_two_margin" in below_margin.uncertainty_reasons

    # Slightly below confidence threshold -> uncertain.
    below_conf = compute_confidence_from_scores(
        _seven(
            {
                "Forms": s_exact - 0.01,
                "Invoices": s_exact - 0.13,
                "General Documents": 0.0,
            }
        ),
        selected_label="Forms",
    )
    assert below_conf.confidence_estimate < 0.55
    assert below_conf.is_uncertain is True
    assert "low_confidence_estimate" in below_conf.uncertainty_reasons


def test_ties_single_candidate_empty_and_general_fallback() -> None:
    # Equal-score tie -> deterministic alphabetical ordering & uncertain.
    tied = compute_confidence_from_scores(
        _seven({"Letters": 0.70, "Forms": 0.70, "General Documents": 0.0}),
        top_k=2,
    )
    assert [c.label for c in tied.top_k_candidates] == ["Forms", "Letters"]
    assert tied.margin == 0.0
    assert tied.is_uncertain is True
    assert "small_top_two_margin" in tied.uncertainty_reasons

    # Single candidate -> safe margin=0.0 & uncertain.
    single = compute_confidence_from_scores((_cs("Receipts", 0.90),), top_k=5)
    assert len(single.top_k_candidates) == 1
    assert single.margin == 0.0
    assert single.is_uncertain is True
    assert "single_candidate_no_margin" in single.uncertainty_reasons

    # Empty candidate list -> safe fallback & uncertain.
    empty = compute_confidence_from_scores(())
    assert empty.label == "General Documents"
    assert empty.confidence_estimate == 0.0
    assert empty.is_uncertain is True
    assert "no_candidates_available" in empty.uncertainty_reasons

    # General Documents fallback never implies certainty.
    fallback = compute_confidence_from_scores(
        _seven({"Invoices": 0.80, "Forms": 0.78, "General Documents": 0.45}),
        selected_label="General Documents",
        fallback_reason="conflicting_specific_evidence",
    )
    assert fallback.label == "General Documents"
    assert (
        fallback.confidence_estimate
        <= DEFAULT_CONFIDENCE_CONFIG.fallback_confidence_cap
    )
    assert fallback.confidence_estimate < 0.55
    assert fallback.is_uncertain is True
    assert "conflicting_specific_evidence" in fallback.uncertainty_reasons


def test_stage3_integration_blank_non_mutation_top_k_and_serialization() -> None:
    # Blank image via real Stage 3 classifier.
    blank = np.full((240, 240), 255, dtype=np.uint8)
    stage3 = classify_document(blank)
    snapshot = dataclasses.asdict(stage3)

    conf = evaluate_classification_confidence(stage3, top_k=3)
    assert dataclasses.asdict(stage3) == snapshot  # Non-mutation.
    assert conf.is_uncertain is True
    assert conf.confidence_estimate == 0.0
    assert conf.margin == 0.0
    assert len(conf.all_class_scores) == 7
    assert len(conf.top_k_candidates) == 3
    assert [c.rank for c in conf.top_k_candidates] == [1, 2, 3]
    assert "blank_or_low_information" in conf.uncertainty_reasons

    # Invalid top_k rejected.
    for bad_k in (0, -1, True, "3"):
        with pytest.raises(ValueError, match="top_k"):
            evaluate_classification_confidence(stage3, top_k=bad_k)  # type: ignore[arg-type]

    # Deterministic repeat + clean serialization.
    conf2 = evaluate_classification_confidence(stage3, top_k=3)
    assert conf == conf2
    serialized = dataclasses.asdict(conf)
    assert serialized["confidence_kind"] == "heuristic_estimate"
    assert serialized["is_calibrated"] is False
    assert serialized["is_provisional"] is True
    assert "probability" not in serialized
