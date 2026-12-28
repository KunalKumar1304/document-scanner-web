"""Unit and integration tests for Phase 9 Stage 2 quality scoring & recs (F115–F116)."""

from __future__ import annotations

import dataclasses

import cv2
import numpy as np
import pytest

from app.enhancement import EnhancementParams
from app.models.schemas import EnhanceRequest
from app.quality import (
    DEFAULT_CALIBRATION_STATUS,
    DEFAULT_QUALITY_SCORING_CONFIG,
    QUALITY_PRIMITIVES_VERSION,
    QUALITY_RECOMMENDATIONS_VERSION,
    QUALITY_SCORING_VERSION,
    BlurAssessment,
    BrightnessAssessment,
    ContrastAssessment,
    OverexposureAssessment,
    QualityScoringConfig,
    assess_document_quality,
    compute_quality_score,
    generate_quality_recommendations,
)


def _make_text_page(
    *,
    height: int = 320,
    width: int = 280,
    bg_level: int = 200,
    ink_level: int = 25,
) -> np.ndarray:
    img = np.full((height, width), bg_level, dtype=np.uint8)
    for row in range(40, height - 40, 28):
        for col in range(30, width - 35, 18):
            w_bar = 10 if (row + col) % 3 != 0 else 13
            img[row : row + 8, col : min(width - 25, col + w_bar)] = ink_level
    return img


def _make_checker_doc(
    *,
    height: int = 240,
    width: int = 240,
    block: int = 8,
    low: int = 25,
    high: int = 210,
) -> np.ndarray:
    ys = (np.arange(height) // block)[:, None]
    xs = (np.arange(width) // block)[None, :]
    pattern = ((ys + xs) % 2) == 0
    return np.where(pattern, high, low).astype(np.uint8)


def _make_assessments(
    *,
    blur_score: float | None = 0.90,
    blur_tier: str = "Sharp",
    blur_warning: bool = False,
    blur_flat: bool = False,
    blur_small: bool = False,
    blur_var: float = 260.0,
    brightness_score: float = 0.95,
    brightness_mean: float = 165.0,
    brightness_class: str = "Optimal",
    brightness_dark: bool = False,
    brightness_bright: bool = False,
    brightness_uneven: bool = False,
    brightness_local_std: float = 5.0,
    brightness_warning: bool = False,
    overexp_score: float = 0.95,
    overexp_sat_pct: float = 0.0,
    overexp_white_bg: bool = False,
    overexp_localized: bool = False,
    overexp_glare_count: int = 0,
    overexp_text_clipped: bool = False,
    overexp_text_count: int = 0,
    overexp_widespread: bool = False,
    overexp_warning: bool = False,
    overexp_class: str = "Normal",
    contrast_score: float | None = 0.90,
    contrast_blank: bool = False,
    contrast_low_dyn: bool = False,
    contrast_low_rms: bool = False,
    contrast_low_sep: bool = False,
    contrast_low_local: bool = False,
    contrast_warning: bool = False,
    contrast_class: str = "Acceptable",
) -> tuple[
    BlurAssessment,
    BrightnessAssessment,
    OverexposureAssessment,
    ContrastAssessment,
]:
    blur = BlurAssessment(
        laplacian_variance=blur_var,
        modified_laplacian=15.0,
        luminance_std=50.0 if not blur_flat else 0.0,
        original_width=280,
        original_height=320,
        working_width=280,
        working_height=320,
        scale_factor=1.0,
        is_flat=blur_flat,
        is_too_small=blur_small,
        normalized_score=blur_score,
        normalized_score_basis="synthetic test fixture; not a probability",
        tier=blur_tier,  # type: ignore[arg-type]
        warning=blur_warning,
        interpretation="synthetic",
    )
    brightness = BrightnessAssessment(
        mean=brightness_mean,
        std=35.0,
        p5=25.0,
        p50=brightness_mean,
        p95=210.0,
        local_mean_std=brightness_local_std,
        local_min_mean=brightness_mean - brightness_local_std,
        local_max_mean=brightness_mean + brightness_local_std,
        local_range=2.0 * brightness_local_std,
        grid_rows=4,
        grid_cols=4,
        tile_means=((brightness_mean,) * 4,) * 4,
        normalized_score=brightness_score,
        normalized_score_basis="synthetic test fixture; not a probability",
        classification=brightness_class,  # type: ignore[arg-type]
        is_too_dark=brightness_dark,
        is_too_bright=brightness_bright,
        is_uneven=brightness_uneven,
        warning=brightness_warning,
        interpretation="synthetic",
    )
    overexp = OverexposureAssessment(
        saturated_percent=overexp_sat_pct,
        interior_saturated_percent=overexp_sat_pct,
        margin_saturated_percent=0.0,
        pure_clipped_percent=overexp_sat_pct,
        midtone_paper_percent=70.0 if not overexp_white_bg else 0.0,
        dark_content_percent=10.0 if not blur_flat else 0.0,
        largest_cluster_area_percent=overexp_sat_pct,
        localized_glare_cluster_count=overexp_glare_count,
        text_overlapping_glare_count=overexp_text_count,
        clusters=(),
        original_width=280,
        original_height=320,
        working_width=280,
        working_height=320,
        scale_factor=1.0,
        normalized_score=overexp_score,
        normalized_score_basis="synthetic test fixture; not a probability",
        likely_white_background=overexp_white_bg,
        has_localized_glare=overexp_localized,
        is_widespread_overexposure=overexp_widespread,
        text_region_clipped=overexp_text_clipped,
        classification=overexp_class,  # type: ignore[arg-type]
        warning=overexp_warning,
        interpretation="synthetic",
    )
    contrast = ContrastAssessment(
        rms_contrast=55.0 if not contrast_blank else 0.0,
        dynamic_range=170.0 if not contrast_blank else 0.0,
        p5=25.0,
        p95=195.0,
        michelson_global=0.77 if not contrast_blank else 0.0,
        local_contrast_median=120.0 if not contrast_blank else 0.0,
        local_michelson_median=0.70 if not contrast_blank else 0.0,
        grid_rows=4,
        grid_cols=4,
        tile_contrasts=((120.0,) * 4,) * 4,
        otsu_threshold=110.0 if not contrast_blank else None,
        background_mean=195.0 if not contrast_blank else None,
        foreground_mean=25.0 if not contrast_blank else None,
        foreground_fraction=0.10 if not contrast_blank else None,
        text_background_delta=170.0 if not contrast_blank else None,
        is_blank_or_uniform=contrast_blank,
        normalized_score=contrast_score,
        normalized_score_basis="synthetic test fixture; not a probability",
        is_low_dynamic_range=contrast_low_dyn,
        is_low_rms=contrast_low_rms,
        is_low_separation=contrast_low_sep,
        is_low_local_contrast=contrast_low_local,
        classification=contrast_class,  # type: ignore[arg-type]
        warning=contrast_warning,
        interpretation="synthetic",
    )
    return blur, brightness, overexp, contrast


# ---------------------------------------------------------------------------
# Configuration validation & provisional invariants (F115)
# ---------------------------------------------------------------------------


def test_scoring_config_defaults_and_validation() -> None:
    cfg = DEFAULT_QUALITY_SCORING_CONFIG
    assert cfg.blur_weight == pytest.approx(0.35)
    assert cfg.contrast_weight == pytest.approx(0.25)
    assert cfg.brightness_weight == pytest.approx(0.20)
    assert cfg.overexposure_weight == pytest.approx(0.20)
    assert cfg.config_version == QUALITY_SCORING_VERSION == "quality-scoring-v1"
    assert QUALITY_RECOMMENDATIONS_VERSION == "quality-recommendations-v1"
    assert cfg.is_provisional is True
    assert cfg.is_calibrated is False
    assert cfg.calibration_status == DEFAULT_CALIBRATION_STATUS

    # Round-trip reconstruction preserves valid provisional config.
    assert QualityScoringConfig(**dataclasses.asdict(cfg)) == cfg

    # Weights must sum to 1 within 1e-9 and reject negative/non-finite/bool.
    invalid_kwargs = [
        {"blur_weight": 0.40},
        {"blur_weight": -0.05, "contrast_weight": 0.65},
        {"blur_weight": float("nan")},
        {"blur_weight": float("inf")},
        {"blur_weight": True},
        {"fair_min_score": 80.0, "good_min_score": 70.0},
        {"excellent_min_score": 101.0},
        {"critical_blur_cap": -1.0},
        {"critical_text_glare_cap": True},
        {"good_subscore_min": 1.2},
        {"is_provisional": False},
        {"is_calibrated": True},
        {"is_calibrated": 0},
        {"calibration_status": "calibrated"},
        {"config_version": "   "},
    ]
    for kwargs in invalid_kwargs:
        with pytest.raises(ValueError):
            QualityScoringConfig(**kwargs)
        with pytest.raises(ValueError):
            dataclasses.replace(cfg, **kwargs)

    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.is_calibrated = True  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Composite scoring, tiers, caps, and indeterminate handling (F115)
# ---------------------------------------------------------------------------


def test_composite_score_formula_unrounded_and_tier_boundaries() -> None:
    # Exact weighted sum: 100 * (0.35*0.85 + 0.25*0.77 + 0.20*0.91 + 0.20*0.83) = 83.8.
    b, br, ov, co = _make_assessments(
        blur_score=0.85,
        contrast_score=0.77,
        brightness_score=0.91,
        overexp_score=0.83,
    )
    expected = 100.0 * (0.35 * 0.85 + 0.25 * 0.77 + 0.20 * 0.91 + 0.20 * 0.83)
    res = compute_quality_score(b, br, ov, co)
    assert res.raw_weighted_score == pytest.approx(expected, abs=1e-12)
    assert res.score == pytest.approx(expected, abs=1e-12)
    assert res.applied_caps == ()
    assert res.tier == "Good"
    assert res.is_indeterminate is False
    assert res.is_provisional is True
    assert res.is_calibrated is False

    # Exact tier boundaries: 85 Excellent, 70 Good, 50 Fair, <50 Poor.
    for val, expected_tier in (
        (0.85, "Excellent"),
        (0.70, "Good"),
        (0.50, "Fair"),
        (0.499, "Poor"),
    ):
        r = compute_quality_score(
            *_make_assessments(
                blur_score=val,
                brightness_score=val,
                overexp_score=val,
                contrast_score=val,
            )
        )
        assert r.tier == expected_tier

    # Reject invalid sub-score values injected directly into scoring.
    bad_blur = dataclasses.replace(b, normalized_score=1.2)
    with pytest.raises(ValueError):
        compute_quality_score(bad_blur, br, ov, co)
    bool_brightness = dataclasses.replace(br, normalized_score=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        compute_quality_score(b, bool_brightness, ov, co)


def test_critical_caps_require_content_clipping_and_preserve_precedence() -> None:
    # 1. Severe blur caps high weighted score to 45.0.
    blur_res = compute_quality_score(
        *_make_assessments(
            blur_score=0.30,
            blur_tier="Blurry",
            blur_warning=True,
            blur_var=30.0,
            brightness_score=1.0,
            overexp_score=1.0,
            contrast_score=1.0,
        )
    )
    assert blur_res.raw_weighted_score == pytest.approx(75.5)
    assert blur_res.score == pytest.approx(45.0)
    assert blur_res.tier == "Poor"
    assert [c.code for c in blur_res.applied_caps] == ["critical_blur"]

    # 2. Widespread overexposure WITHOUT text_region_clipped must NOT apply cap.
    wide_no_clip = compute_quality_score(
        *_make_assessments(
            blur_score=1.0,
            brightness_score=1.0,
            contrast_score=1.0,
            overexp_score=0.25,
            overexp_sat_pct=40.0,
            overexp_widespread=True,
            overexp_text_clipped=False,
            overexp_warning=True,
            overexp_class="Widespread Overexposure",
        )
    )
    assert wide_no_clip.applied_caps == ()
    assert wide_no_clip.score == pytest.approx(85.0)
    assert wide_no_clip.tier == "Excellent"

    # 3. Widespread overexposure WITH text_region_clipped DOES apply critical cap.
    wide_clipped = compute_quality_score(
        *_make_assessments(
            blur_score=1.0,
            brightness_score=1.0,
            contrast_score=1.0,
            overexp_score=0.25,
            overexp_sat_pct=40.0,
            overexp_widespread=True,
            overexp_localized=True,
            overexp_glare_count=1,
            overexp_text_clipped=True,
            overexp_text_count=1,
            overexp_warning=True,
            overexp_class="Severe Glare and Overexposure",
        )
    )
    assert wide_clipped.raw_weighted_score == pytest.approx(85.0)
    assert wide_clipped.score == pytest.approx(45.0)
    assert [c.code for c in wide_clipped.applied_caps] == [
        "critical_widespread_content_clipping"
    ]

    # 4. Localized glare WITHOUT text clipping must NOT apply a critical cap.
    local_blank_glare = compute_quality_score(
        *_make_assessments(
            blur_score=1.0,
            brightness_score=1.0,
            contrast_score=1.0,
            overexp_score=0.85,
            overexp_localized=True,
            overexp_glare_count=1,
            overexp_text_clipped=False,
            overexp_warning=False,
            overexp_class="Localized Glare",
        )
    )
    assert local_blank_glare.applied_caps == ()
    assert local_blank_glare.score == pytest.approx(97.0)

    # 5. Multiple active caps record all caps and enforce the lowest cap value.
    custom_cfg = QualityScoringConfig(
        critical_blur_cap=40.0, critical_text_glare_cap=45.0
    )
    dual_cap = compute_quality_score(
        *_make_assessments(
            blur_score=0.30,
            blur_tier="Blurry",
            blur_warning=True,
            blur_var=25.0,
            overexp_score=0.40,
            overexp_localized=True,
            overexp_glare_count=1,
            overexp_text_clipped=True,
            overexp_text_count=1,
            overexp_warning=True,
            overexp_class="Localized Glare",
        ),
        config=custom_cfg,
    )
    assert [c.code for c in dual_cap.applied_caps] == [
        "critical_blur",
        "critical_text_region_glare",
    ]
    assert dual_cap.score == pytest.approx(40.0)


def test_indeterminate_blank_and_tiny_images_do_not_fabricate_score_or_cap() -> None:
    blank = np.full((120, 120), 255, dtype=np.uint8)
    blank_report = assess_document_quality(blank)
    assert blank_report.composite.is_indeterminate is True
    assert blank_report.composite.raw_weighted_score is None
    assert blank_report.composite.score is None
    assert blank_report.composite.tier == "Indeterminate"
    assert blank_report.composite.applied_caps == ()
    assert blank_report.composite.sub_scores.blur is None
    assert blank_report.composite.sub_scores.contrast is None
    assert all(r.category == "capture_advice" for r in blank_report.recommendations)
    assert any(r.id == "input_blank_or_uniform" for r in blank_report.recommendations)

    tiny = np.array([[0, 255], [255, 0]], dtype=np.uint8)
    tiny_report = assess_document_quality(tiny)
    assert tiny_report.composite.is_indeterminate is True
    assert tiny_report.composite.score is None
    assert tiny_report.composite.tier == "Indeterminate"
    assert tiny_report.composite.applied_caps == ()
    assert all(r.category == "capture_advice" for r in tiny_report.recommendations)
    assert any(r.id == "input_image_too_small" for r in tiny_report.recommendations)

    # Clean white page with crisp dark text stays scored with no glare/cap.
    white_doc = _make_text_page(bg_level=252, ink_level=25)
    white_report = assess_document_quality(white_doc)
    assert white_report.composite.is_indeterminate is False
    assert white_report.overexposure.likely_white_background is True
    assert white_report.composite.applied_caps == ()
    assert not any(r.dimension == "overexposure" for r in white_report.recommendations)


# ---------------------------------------------------------------------------
# Controlled degradation monotonicity (F115)
# ---------------------------------------------------------------------------


def test_score_monotonic_under_blur_contrast_and_brightness_degradation() -> None:
    base = _make_checker_doc(height=240, width=240, block=8, low=25, high=210)
    blur_scores = [
        assess_document_quality(base).composite.score,
        assess_document_quality(
            cv2.GaussianBlur(base, (0, 0), sigmaX=1.2, sigmaY=1.2)
        ).composite.score,
        assess_document_quality(
            cv2.GaussianBlur(base, (0, 0), sigmaX=2.8, sigmaY=2.8)
        ).composite.score,
        assess_document_quality(
            cv2.GaussianBlur(base, (0, 0), sigmaX=5.0, sigmaY=5.0)
        ).composite.score,
    ]
    assert all(s is not None for s in blur_scores)
    assert blur_scores[0] >= blur_scores[1] >= blur_scores[2] >= blur_scores[3]  # type: ignore[operator]
    assert blur_scores[0] > blur_scores[3]  # type: ignore[operator]

    # Decreasing contrast (shrinking gap around midpoint 160).
    contrast_scores = []
    for half_span in (90, 45, 20, 8):
        img = _make_checker_doc(
            height=240,
            width=240,
            block=8,
            low=160 - half_span,
            high=160 + half_span,
        )
        contrast_scores.append(assess_document_quality(img).composite.score)
    assert all(s is not None for s in contrast_scores)
    assert (
        contrast_scores[0]
        >= contrast_scores[1]
        >= contrast_scores[2]
        >= contrast_scores[3]
    )  # type: ignore[operator]
    assert contrast_scores[0] > contrast_scores[3]  # type: ignore[operator]

    # Worsening underexposure.
    dark_scores = []
    for bg, ink in ((190, 25), (110, 20), (70, 15), (40, 5)):
        dark_scores.append(
            assess_document_quality(
                _make_text_page(bg_level=bg, ink_level=ink)
            ).composite.score
        )
    assert all(s is not None for s in dark_scores)
    assert dark_scores[0] >= dark_scores[1] >= dark_scores[2] >= dark_scores[3]  # type: ignore[operator]
    assert dark_scores[0] > dark_scores[3]  # type: ignore[operator]


# ---------------------------------------------------------------------------
# Recommendations, S2-R01 localized glare, action validity, ordering (F116)
# ---------------------------------------------------------------------------


def test_clean_image_emits_no_recommendations() -> None:
    b, br, ov, co = _make_assessments()
    comp = compute_quality_score(b, br, ov, co)
    recs = generate_quality_recommendations(b, br, ov, co, comp)
    assert recs == ()


def test_localized_glare_without_clipping_always_emits_low_priority_advice() -> None:
    """S2-R01: localized glare emits capture advice even with warning=False, s>=0.70."""
    b, br, ov, co = _make_assessments(
        overexp_score=0.85,
        overexp_localized=True,
        overexp_glare_count=1,
        overexp_text_clipped=False,
        overexp_text_count=0,
        overexp_warning=False,
        overexp_class="Localized Glare",
    )
    comp = compute_quality_score(b, br, ov, co)
    recs = generate_quality_recommendations(b, br, ov, co, comp)

    assert comp.applied_caps == ()
    glare_recs = [r for r in recs if r.dimension == "overexposure"]
    assert len(glare_recs) == 1
    rec = glare_recs[0]
    assert rec.id == "overexposure_capture_localized_glare"
    assert rec.category == "capture_advice"
    assert rec.priority == "low"
    assert rec.suggested_action is None
    assert "reposition" in rec.message.lower() or "tilt" in rec.message.lower()
    assert "no text clipping detected" in rec.message.lower()
    assert "overexposure.has_localized_glare" in rec.evidence_keys
    assert "overexposure.localized_glare_cluster_count" in rec.evidence_keys
    assert "overexposure.text_region_clipped" in rec.evidence_keys

    # Meaningful text clipping keeps critical priority and irreversible-loss caveat.
    b2, br2, ov2, co2 = _make_assessments(
        overexp_score=0.40,
        overexp_localized=True,
        overexp_glare_count=1,
        overexp_text_clipped=True,
        overexp_text_count=1,
        overexp_warning=True,
        overexp_class="Localized Glare",
    )
    comp2 = compute_quality_score(b2, br2, ov2, co2)
    recs2 = generate_quality_recommendations(b2, br2, ov2, co2, comp2)
    assert len(comp2.applied_caps) == 1
    clip_recs = [r for r in recs2 if r.dimension == "overexposure"]
    assert len(clip_recs) == 1
    assert clip_recs[0].priority == "critical"
    assert clip_recs[0].category == "capture_advice"
    assert clip_recs[0].irreversible_loss_note is not None
    assert "flash" in clip_recs[0].message.lower()


def test_every_warning_and_subscore_below_good_emits_valid_recommendations() -> None:
    b, br, ov, co = _make_assessments(
        blur_score=0.30,
        blur_tier="Blurry",
        blur_warning=True,
        blur_var=25.0,
        brightness_score=0.40,
        brightness_mean=60.0,
        brightness_class="Underexposed",
        brightness_dark=True,
        brightness_uneven=True,
        brightness_local_std=42.0,
        brightness_warning=True,
        overexp_score=0.45,
        overexp_widespread=True,
        overexp_sat_pct=20.0,
        overexp_warning=True,
        overexp_class="Widespread Overexposure",
        contrast_score=0.35,
        contrast_low_dyn=True,
        contrast_low_rms=True,
        contrast_low_sep=True,
        contrast_low_local=True,
        contrast_warning=True,
        contrast_class="Low",
    )
    comp = compute_quality_score(b, br, ov, co)
    recs = generate_quality_recommendations(b, br, ov, co, comp)

    dims = {r.dimension for r in recs}
    assert {"blur", "brightness", "overexposure", "contrast"}.issubset(dims)

    # Priority ordering: critical -> high -> medium -> low, tie-broken by id.
    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    sort_keys = [(rank[r.priority], r.id) for r in recs]
    assert sort_keys == sorted(sort_keys)

    # Every recommendation has non-empty evidence keys; every action validates against
    # both EnhancementParams and EnhanceRequest; never emits unsupported "receipt".
    for rec in recs:
        assert rec.evidence_keys
        assert "receipt" not in rec.message.lower()
        if rec.suggested_action is not None:
            params_dict = dict(rec.suggested_action.params)
            assert "receipt" not in str(params_dict).lower()
            assert EnhancementParams(**params_dict) is not None
            assert EnhanceRequest(**params_dict) is not None

    # Irreversible-loss caveats required for blur & overexposure.
    blur_recs = [r for r in recs if r.dimension == "blur"]
    assert any(r.category == "capture_advice" for r in blur_recs)
    assert all(r.irreversible_loss_note is not None for r in blur_recs)
    over_recs = [r for r in recs if r.dimension == "overexposure"]
    assert all(r.irreversible_loss_note is not None for r in over_recs)

    # Mild tile-unevenness sub-score < 0.70 without warning=True still gets advice.
    b_ok, br_mild, ov_ok, co_ok = _make_assessments(
        brightness_score=0.65,
        brightness_mean=165.0,
        brightness_class="Optimal",
        brightness_local_std=30.0,
        brightness_uneven=False,
        brightness_warning=False,
    )
    recs_mild = generate_quality_recommendations(
        b_ok, br_mild, ov_ok, co_ok, compute_quality_score(b_ok, br_mild, ov_ok, co_ok)
    )
    assert any(r.dimension == "brightness" for r in recs_mild)


def test_excessive_brightness_recommendation_includes_clipping_caveat() -> None:
    b, br, ov, co = _make_assessments(
        brightness_score=0.25,
        brightness_mean=245.0,
        brightness_class="Overbright",
        brightness_bright=True,
        brightness_warning=True,
    )
    recs = generate_quality_recommendations(
        b, br, ov, co, compute_quality_score(b, br, ov, co)
    )
    br_recs = [r for r in recs if r.dimension == "brightness"]
    assert any(r.category == "capture_advice" for r in br_recs)
    assert any(r.category == "enhancement_action" for r in br_recs)
    for rec in br_recs:
        assert rec.irreversible_loss_note is not None
        assert rec.suggested_action is None or EnhancementParams(
            **dict(rec.suggested_action.params)
        )


# ---------------------------------------------------------------------------
# Stateless orchestrator (service.py)
# ---------------------------------------------------------------------------


def test_service_converts_luminance_once_preserves_input_and_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.quality.service as service_mod

    orig_to_lum = service_mod.to_luminance
    calls = 0

    def counting_to_luminance(*args: object, **kwargs: object) -> np.ndarray:
        nonlocal calls
        calls += 1
        return orig_to_lum(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(service_mod, "to_luminance", counting_to_luminance)

    page_bgr = cv2.cvtColor(_make_text_page(), cv2.COLOR_GRAY2BGR)
    snapshot = page_bgr.copy()
    page_bgr.flags.writeable = False

    report_1 = assess_document_quality(page_bgr, target="warped")
    assert calls == 1
    assert np.array_equal(page_bgr, snapshot)
    assert report_1.target == "warped"
    assert report_1.width == page_bgr.shape[1]
    assert report_1.height == page_bgr.shape[0]
    assert report_1.algorithm_version == QUALITY_PRIMITIVES_VERSION
    assert report_1.scoring_config_version == QUALITY_SCORING_VERSION
    assert report_1.recommendations_version == QUALITY_RECOMMENDATIONS_VERSION
    assert report_1.is_provisional is True
    assert report_1.is_calibrated is False
    assert report_1.calibration_status == DEFAULT_CALIBRATION_STATUS

    # Deterministic repeat + BGR/RGB equivalence.
    report_2 = assess_document_quality(page_bgr, target="warped")
    assert report_1 == report_2
    page_rgb = cv2.cvtColor(snapshot, cv2.COLOR_BGR2RGB)
    report_rgb = assess_document_quality(page_rgb, color_order="RGB", target="warped")
    assert report_1 == report_rgb

    # Dataclass serialization works cleanly.
    serialized = dataclasses.asdict(report_1)
    assert serialized["composite"]["is_calibrated"] is False
    assert serialized["composite"]["is_provisional"] is True

    # Invalid target rejected.
    with pytest.raises(ValueError, match="target"):
        assess_document_quality(snapshot, target="enhanced")  # type: ignore[arg-type]
