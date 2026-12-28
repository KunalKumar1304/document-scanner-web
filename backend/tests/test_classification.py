"""Focused unit tests for Phase 9 Stage 3 document classification (F117–F121)."""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.classification import (
    CLASSIFICATION_FEATURE_VERSION,
    DEFAULT_CALIBRATION_STATUS,
    DEFAULT_CLASSIFICATION_CONFIG,
    DOCUMENT_CLASSES,
    ClassificationConfig,
    classify_document,
    extract_document_features,
    score_document_classes,
)


def _draw_text_bar(
    img: np.ndarray,
    x0: int,
    y0: int,
    width: int,
    height: int = 8,
    *,
    ink: int = 30,
    gap: int = 5,
    chunk: int = 16,
) -> None:
    """Draw word-like dark horizontal chunks without any OCR text."""
    h, w = img.shape[:2]
    x = x0
    step = 0
    while x < x0 + width and x < w - 4:
        cw = chunk + ((step * 7) % 10)
        x1 = min(x0 + width, x + cw, w - 2)
        y1 = min(y0 + height, h - 2)
        if x1 > x and y1 > y0:
            img[y0:y1, x:x1] = ink
        x = x1 + gap
        step += 1


def _make_id_card(width: int = 640, height: int = 404) -> np.ndarray:
    """Synthetic ISO ID-1 landscape card (1.58:1) with frame, photo, field bands."""
    img = np.full((height, width), 240, dtype=np.uint8)
    # Plain single outer card border.
    cv2.rectangle(img, (12, 12), (width - 13, height - 13), 40, 3)
    # Header bar text.
    _draw_text_bar(img, 42, 42, 340, 14, ink=25, chunk=24)
    # Off-center textured portrait/photo rectangle on the left.
    px0, py0, px1, py1 = 42, 95, 224, 325
    cv2.rectangle(img, (px0, py0), (px1, py1), 95, -1)
    cv2.circle(img, (133, 175), 34, 145, -1)
    cv2.ellipse(img, (133, 285), (56, 48), 0, 180, 360, 50, -1)
    cv2.rectangle(img, (px0, py0), (px1, py1), 30, 2)
    # Sparse aligned short horizontal field bands on the right.
    for row_y, bar_w in ((115, 220), (165, 190), (215, 240), (265, 160), (315, 200)):
        _draw_text_bar(img, 265, row_y, bar_w, 11, ink=30, chunk=18)
    return img


def _make_receipt(width: int = 300, height: int = 780) -> np.ndarray:
    """Synthetic narrow elongated thermal receipt (H/W=2.6) with item/price rows."""
    img = np.full((height, width), 232, dtype=np.uint8)
    # Centered short header.
    _draw_text_bar(img, 82, 45, 136, 12, ink=45)
    _draw_text_bar(img, 96, 72, 108, 9, ink=55)
    # Itemized left/right price rows.
    for row_y in range(140, 580, 38):
        _draw_text_bar(img, 36, row_y, 115, 9, ink=45, chunk=18)
        _draw_text_bar(img, 212, row_y, 50, 9, ink=45, chunk=20)
    # Compact totals rows near bottom.
    for row_y in (635, 670, 710):
        _draw_text_bar(img, 42, row_y, 90, 10, ink=35, chunk=22)
        _draw_text_bar(img, 208, row_y, 54, 11, ink=30, chunk=24)
    return img


def _make_invoice(width: int = 600, height: int = 840) -> np.ndarray:
    """Synthetic standard A4-like invoice with table grid, amount col, footer."""
    img = np.full((height, width), 245, dtype=np.uint8)
    # Header block.
    _draw_text_bar(img, 48, 46, 180, 16, ink=25)
    _draw_text_bar(img, 48, 76, 140, 9, ink=40)
    _draw_text_bar(img, 390, 48, 155, 11, ink=35)
    _draw_text_bar(img, 390, 72, 135, 9, ink=45)
    # Multi-row, multi-column interior table grid.
    x_cols = [45, 290, 365, 455, 555]
    y_rows = [180, 220, 275, 330, 385, 440, 495, 550]
    for y in y_rows:
        cv2.line(img, (x_cols[0], y), (x_cols[-1], y), 35, 2)
    for x in x_cols:
        cv2.line(img, (x, y_rows[0]), (x, y_rows[-1]), 35, 2)
    # Right-aligned numeric amount blobs inside table rows.
    for y in y_rows[1:-1]:
        _draw_text_bar(img, 62, y + 22, 175, 10, ink=35)
        _draw_text_bar(img, 478, y + 22, 62, 10, ink=30, chunk=26)
    # Bottom-right totals summary block.
    for y in (635, 675, 720):
        _draw_text_bar(img, 355, y, 80, 10, ink=35)
        _draw_text_bar(img, 478, y, 62, 12, ink=25, chunk=26)
    return img


def _make_form(width: int = 600, height: int = 840) -> np.ndarray:
    """Synthetic standard form with standalone boxes, checkboxes, and underlines."""
    img = np.full((height, width), 245, dtype=np.uint8)
    _draw_text_bar(img, 180, 42, 240, 16, ink=25)
    # Standalone hollow entry boxes paired with short labels.
    for y in (120, 200, 280):
        _draw_text_bar(img, 50, y + 12, 110, 10, ink=30)
        cv2.rectangle(img, (190, y), (545, y + 40), 35, 2)
    # Checkboxes row group with short option labels.
    for y in (375, 425, 475):
        cv2.rectangle(img, (55, y), (77, y + 22), 30, 2)
        _draw_text_bar(img, 95, y + 6, 130, 9, ink=35)
        cv2.rectangle(img, (305, y), (327, y + 22), 30, 2)
        _draw_text_bar(img, 345, y + 6, 140, 9, ink=35)
    # Standalone horizontal underlines for fill-in responses.
    for y in (585, 660, 735):
        _draw_text_bar(img, 50, y - 16, 120, 9, ink=35)
        cv2.line(img, (195, y), (465, y), 35, 2)
    return img


def _make_certificate(width: int = 840, height: int = 600) -> np.ndarray:
    """Synthetic landscape certificate: double border, centered text, seal, sig."""
    img = np.full((height, width), 245, dtype=np.uint8)
    # Double ornate outer border with corner ornaments.
    cv2.rectangle(img, (18, 18), (width - 19, height - 19), 30, 4)
    cv2.rectangle(img, (36, 36), (width - 37, height - 37), 35, 2)
    for cx, cy in (
        (56, 56),
        (width - 57, 56),
        (56, height - 57),
        (width - 57, height - 57),
    ):
        cv2.circle(img, (cx, cy), 9, 30, 2)
    # Centered symmetric heading & recipient lines.
    for y, bw, bh in (
        (115, 360, 20),
        (175, 220, 10),
        (235, 300, 16),
        (290, 420, 10),
        (332, 320, 10),
    ):
        x0 = (width - bw) // 2
        _draw_text_bar(img, x0, y, bw, bh, ink=30, chunk=22)
    # Centered circular seal/emblem near lower middle.
    cv2.circle(img, (width // 2, 465), 42, 40, -1)
    cv2.circle(img, (width // 2, 465), 28, 220, 2)
    # Isolated signature underline areas bottom left & right.
    cv2.line(img, (125, 495), (295, 495), 35, 2)
    cv2.line(img, (545, 495), (715, 495), 35, 2)
    _draw_text_bar(img, 165, 508, 90, 8, ink=45)
    _draw_text_bar(img, 585, 508, 90, 8, ink=45)
    return img


def _make_letter(width: int = 600, height: int = 840) -> np.ndarray:
    """Synthetic portrait letter with letterhead, salutation, prose, and sign-off."""
    img = np.full((height, width), 245, dtype=np.uint8)
    # Top letterhead margin & address block.
    _draw_text_bar(img, 60, 75, 190, 12, ink=30)
    _draw_text_bar(img, 60, 100, 140, 8, ink=45)
    # Salutation line after clean gap.
    _draw_text_bar(img, 60, 190, 125, 10, ink=30)
    # Wide left-aligned prose paragraph blocks.
    for para_start in (235, 375, 515):
        for offset in range(0, 100, 24):
            w_line = 450 if offset < 72 else 310
            _draw_text_bar(img, 60, para_start + offset, w_line, 9, ink=32, chunk=22)
    # Sign-off / signature spacing after generous gap.
    _draw_text_bar(img, 60, 700, 110, 9, ink=35)
    _draw_text_bar(img, 60, 752, 140, 10, ink=30)
    return img


def _make_general_mixed_doc(width: int = 600, height: int = 800) -> np.ndarray:
    """Synthetic unstructured flyer/article lacking strong class-specific signatures."""
    img = np.full((height, width), 240, dtype=np.uint8)
    # Two-column magazine-like random blocks with no table, boxes, seal, or letter flow.
    for y in range(90, 700, 95):
        _draw_text_bar(img, 60, y, 210, 12, ink=45, chunk=14)
        _draw_text_bar(img, 60, y + 26, 200, 10, ink=55, chunk=16)
        _draw_text_bar(img, 320, y + 12, 210, 12, ink=45, chunk=15)
        _draw_text_bar(img, 320, y + 38, 190, 10, ink=55, chunk=13)
    return img


def _make_narrow_letter(width: int = 340, height: int = 700) -> np.ndarray:
    """Hard negative for Receipt: elongated portrait page filled with dense prose."""
    img = np.full((height, width), 245, dtype=np.uint8)
    _draw_text_bar(img, 26, 55, 115, 10, ink=30)
    _draw_text_bar(img, 26, 115, 95, 9, ink=35)
    for y in range(155, 575, 22):
        _draw_text_bar(img, 26, y, 286, 8, ink=32, gap=4, chunk=22)
    _draw_text_bar(img, 26, 635, 110, 9, ink=35)
    return img


def _scores_map(result) -> dict[str, float]:
    return {cs.label: cs.raw_score for cs in result.class_scores}


# ---------------------------------------------------------------------------
# Exact seven labels, config locks, and F122 exclusion
# ---------------------------------------------------------------------------


def test_exact_seven_labels_and_no_f122_fields() -> None:
    assert DOCUMENT_CLASSES == (
        "Identity Cards",
        "Receipts",
        "Invoices",
        "Forms",
        "Certificates",
        "Letters",
        "General Documents",
    )
    res = classify_document(_make_invoice())
    returned_labels = tuple(cs.label for cs in res.class_scores)
    assert len(returned_labels) == 7
    assert set(returned_labels) == set(DOCUMENT_CLASSES)
    assert res.score_kind == "heuristic_rule_score"
    assert res.feature_version == CLASSIFICATION_FEATURE_VERSION
    assert res.is_provisional is True
    assert res.is_calibrated is False
    assert res.calibration_status == DEFAULT_CALIBRATION_STATUS

    # F122 fields must not exist on Stage 3 result schema.
    field_names = {f.name for f in dataclasses.fields(res)}
    assert "confidence_estimate" not in field_names
    assert "is_uncertain" not in field_names
    assert "probability" not in field_names

    # Provisional config locks reject promotion or invalid values.
    assert ClassificationConfig(**dataclasses.asdict(DEFAULT_CLASSIFICATION_CONFIG))
    for bad in (
        {"is_provisional": False},
        {"is_calibrated": True},
        {"is_calibrated": 0},
        {"calibration_status": "calibrated"},
        {"working_max_edge": 16},
        {"min_specific_score": 1.2},
        {"min_conflict_margin": -0.1},
    ):
        with pytest.raises(ValueError):
            ClassificationConfig(**bad)
    with pytest.raises(dataclasses.FrozenInstanceError):
        DEFAULT_CLASSIFICATION_CONFIG.is_calibrated = True  # type: ignore[misc]


def test_feature_version_contract_and_rejection() -> None:
    """P9-S3-R01: config, features, and result feature versions always agree."""
    default_cfg = DEFAULT_CLASSIFICATION_CONFIG
    explicit_cfg = ClassificationConfig(feature_version=CLASSIFICATION_FEATURE_VERSION)
    assert default_cfg.feature_version == CLASSIFICATION_FEATURE_VERSION
    assert explicit_cfg.feature_version == CLASSIFICATION_FEATURE_VERSION

    # Standard document: config, extracted features, and result all agree.
    invoice = _make_invoice()
    feats = extract_document_features(invoice, config=explicit_cfg)
    assert feats.feature_version == explicit_cfg.feature_version
    res_default = classify_document(invoice, config=default_cfg)
    res_explicit = classify_document(invoice, config=explicit_cfg)
    assert res_default.feature_version == res_default.features.feature_version
    assert res_default.feature_version == default_cfg.feature_version
    assert res_explicit.feature_version == res_explicit.features.feature_version
    assert res_explicit.feature_version == CLASSIFICATION_FEATURE_VERSION
    assert res_explicit == res_default

    # Blank, uniform, and tiny inputs preserve the exact same version contract.
    for low_info in (
        np.full((300, 300), 255, dtype=np.uint8),
        np.full((300, 300), 128, dtype=np.uint8),
        np.full((16, 16), 240, dtype=np.uint8),
    ):
        li_res = classify_document(low_info, config=explicit_cfg)
        assert li_res.is_blank_or_low_info is True
        assert li_res.feature_version == li_res.features.feature_version
        assert li_res.feature_version == explicit_cfg.feature_version
        assert li_res.feature_version == CLASSIFICATION_FEATURE_VERSION

    # Unsupported feature versions are rejected at construction and replace().
    for bad_version in ("classical-layout-v2", "", "   ", None, 123):
        with pytest.raises(ValueError, match="feature_version"):
            ClassificationConfig(feature_version=bad_version)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="feature_version"):
            dataclasses.replace(default_cfg, feature_version=bad_version)  # type: ignore[arg-type]

    # Even if __post_init__ is bypassed, extraction and classification reject mismatch.
    tampered = ClassificationConfig()
    object.__setattr__(tampered, "feature_version", "classical-layout-v99")
    with pytest.raises(ValueError, match="feature_version"):
        extract_document_features(invoice, config=tampered)
    with pytest.raises(ValueError, match="feature_version"):
        classify_document(invoice, config=tampered)


# ---------------------------------------------------------------------------
# Positive fixtures for all seven classes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("factory", "expected"),
    [
        (_make_id_card, "Identity Cards"),
        (_make_receipt, "Receipts"),
        (_make_invoice, "Invoices"),
        (_make_form, "Forms"),
        (_make_certificate, "Certificates"),
        (_make_letter, "Letters"),
        (_make_general_mixed_doc, "General Documents"),
    ],
)
def test_positive_fixtures_classify_expected_label(factory, expected: str) -> None:
    res = classify_document(factory())
    assert res.label == expected, (
        f"Expected {expected}, got {res.label} (fallback={res.fallback_reason}, "
        f"scores={_scores_map(res)})"
    )
    assert len(res.class_scores) == 7
    for cs in res.class_scores:
        assert 0.0 <= cs.raw_score <= 1.0
        assert cs.contributions
        assert cs.evidence_summary
    if expected == "General Documents":
        assert res.fallback_reason in (
            "weak_specific_evidence",
            "conflicting_specific_evidence",
        )
    else:
        assert res.fallback_reason is None


# ---------------------------------------------------------------------------
# Hard negatives & pairwise discriminability
# ---------------------------------------------------------------------------


def test_id_card_vs_decorative_certificate() -> None:
    id_res = classify_document(_make_id_card())
    cert_res = classify_document(_make_certificate())
    id_map = _scores_map(id_res)
    cert_map = _scores_map(cert_res)

    assert id_res.label == "Identity Cards"
    assert id_map["Identity Cards"] > id_map["Certificates"]
    assert cert_res.label == "Certificates"
    assert cert_map["Certificates"] > cert_map["Identity Cards"]
    assert cert_res.features.geometry.decorative_border_score > (
        id_res.features.geometry.decorative_border_score
    )
    assert id_res.features.layout.photo_box_score > (
        cert_res.features.layout.photo_box_score
    )


def test_invoice_vs_form() -> None:
    inv_res = classify_document(_make_invoice())
    form_res = classify_document(_make_form())
    inv_map = _scores_map(inv_res)
    form_map = _scores_map(form_res)

    assert inv_res.label == "Invoices"
    assert inv_map["Invoices"] > inv_map["Forms"]
    assert inv_res.features.structural.table_grid_score > (
        form_res.features.structural.table_grid_score
    )
    assert form_res.label == "Forms"
    assert form_map["Forms"] > form_map["Invoices"]
    assert form_res.features.structural.checkbox_count >= 4
    assert form_res.features.structural.field_box_count >= 2


def test_receipt_vs_narrow_letter() -> None:
    receipt_res = classify_document(_make_receipt())
    narrow_letter_res = classify_document(_make_narrow_letter())
    assert receipt_res.label == "Receipts"
    assert (
        _scores_map(narrow_letter_res)["Receipts"]
        < _scores_map(receipt_res)["Receipts"]
    )
    assert narrow_letter_res.label != "Receipts"


def test_letter_vs_general_document() -> None:
    letter_res = classify_document(_make_letter())
    gen_res = classify_document(_make_general_mixed_doc())
    assert letter_res.label == "Letters"
    assert _scores_map(letter_res)["Letters"] > _scores_map(gen_res)["Letters"]
    assert gen_res.label == "General Documents"


def test_hybrid_ambiguous_layout_falls_back_to_general_documents() -> None:
    """Invoice grid mixed with form checkboxes triggers conflict fallback."""
    hybrid = _make_invoice()
    for y in (580, 625, 670):
        cv2.rectangle(hybrid, (55, y), (77, y + 22), 30, 2)
        cv2.rectangle(hybrid, (105, y), (255, y + 28), 35, 2)
    res = classify_document(hybrid)
    s_map = _scores_map(res)
    # Either conflict fallback or neither class cleanly dominates uncontested.
    assert res.label == "General Documents" or (
        abs(s_map["Invoices"] - s_map["Forms"]) < 0.25
    )

    # Also test explicit conflict gate directly on rule scoring.
    base_features = extract_document_features(_make_invoice())
    tight_cfg = ClassificationConfig(min_specific_score=0.20, min_conflict_margin=0.95)
    lbl, _, _, reason = score_document_classes(base_features, config=tight_cfg)
    assert lbl == "General Documents"
    assert reason == "conflicting_specific_evidence"


# ---------------------------------------------------------------------------
# Rotation / orientation, resolution scaling, and mild perspective variation
# ---------------------------------------------------------------------------


def test_rotation_resolution_and_mild_perspective_robustness() -> None:
    # 90° rotated ID card retains Identity Cards as top specific class.
    id_rot = cv2.rotate(_make_id_card(), cv2.ROTATE_90_CLOCKWISE)
    id_rot_res = classify_document(id_rot)
    assert id_rot_res.label == "Identity Cards", _scores_map(id_rot_res)

    # 90° rotated receipt retains strong Receipt evidence & classification.
    receipt_rot = cv2.rotate(_make_receipt(), cv2.ROTATE_90_CLOCKWISE)
    receipt_rot_res = classify_document(receipt_rot)
    assert receipt_rot_res.label == "Receipts", _scores_map(receipt_rot_res)

    # Resolution invariance: downscaled/upscaled invoice preserves classification.
    inv = _make_invoice()
    inv_large = cv2.resize(inv, (1200, 1680), interpolation=cv2.INTER_CUBIC)
    inv_small = cv2.resize(inv, (300, 420), interpolation=cv2.INTER_AREA)
    assert classify_document(inv_large).label == "Invoices"
    assert classify_document(inv_small).label == "Invoices"
    assert classify_document(inv_large).scale_factor < 1.0

    # Mild perspective skew on invoice remains classified as Invoices.
    h, w = inv.shape
    src_pts = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    dst_pts = np.float32([[18, 12], [w - 22, 20], [w - 12, h - 14], [14, h - 22]])
    mat = cv2.getPerspectiveTransform(src_pts, dst_pts)
    warped = cv2.warpPerspective(
        inv, mat, (w, h), borderMode=cv2.BORDER_CONSTANT, borderValue=245
    )
    warped_res = classify_document(warped)
    assert warped_res.label == "Invoices", _scores_map(warped_res)


# ---------------------------------------------------------------------------
# Blank, tiny, invalid inputs, determinism, non-mutation, BGR/RGB
# ---------------------------------------------------------------------------


def test_blank_low_info_and_tiny_images_fallback_honestly() -> None:
    for img, expected_reason in (
        (np.full((300, 300), 255, dtype=np.uint8), "blank_or_low_information"),
        (np.full((300, 300), 128, dtype=np.uint8), "blank_or_low_information"),
        (np.full((16, 16), 240, dtype=np.uint8), "too_small_for_layout"),
    ):
        res = classify_document(img)
        assert res.label == "General Documents"
        assert res.is_blank_or_low_info is True
        assert res.fallback_reason == expected_reason
        assert res.selected_raw_score == 0.0
        assert all(cs.raw_score == 0.0 for cs in res.class_scores)


@pytest.mark.parametrize(
    "bad_input",
    [
        None,
        np.array([], dtype=np.uint8),
        np.zeros((10, 10, 10, 1), dtype=np.uint8),
        np.zeros((50, 50, 2), dtype=np.uint8),
        np.zeros((50, 50), dtype=np.int32),
        np.full((50, 50), np.nan, dtype=np.float32),
        np.full((50, 50), np.inf, dtype=np.float32),
        np.full((50, 50), 300.0, dtype=np.float32),
    ],
)
def test_invalid_inputs_rejected_cleanly(bad_input) -> None:
    with pytest.raises(ValueError):
        classify_document(bad_input)


def test_determinism_non_mutation_color_order_and_serialization() -> None:
    bgr = cv2.cvtColor(_make_id_card(), cv2.COLOR_GRAY2BGR)
    snapshot = bgr.copy()
    bgr.flags.writeable = False

    r1 = classify_document(bgr, color_order="BGR")
    r2 = classify_document(bgr, color_order="BGR")
    assert r1 == r2
    assert np.array_equal(bgr, snapshot)

    rgb = cv2.cvtColor(snapshot, cv2.COLOR_BGR2RGB)
    r_rgb = classify_document(rgb, color_order="RGB")
    assert r1 == r_rgb

    as_dict = dataclasses.asdict(r1)
    assert as_dict["score_kind"] == "heuristic_rule_score"
    assert as_dict["is_calibrated"] is False
    assert as_dict["is_provisional"] is True
    assert len(as_dict["class_scores"]) == 7

    with pytest.raises(ValueError, match="color_order"):
        classify_document(snapshot, color_order="HSV")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Architectural isolation (no OCR, FastAPI, Pydantic, ML, GPU, detector)
# ---------------------------------------------------------------------------


def test_classification_package_has_no_prohibited_direct_imports() -> None:
    pkg_dir = Path(__file__).resolve().parents[1] / "app" / "classification"
    prohibited_roots = {
        "fastapi",
        "pydantic",
        "starlette",
        "pytesseract",
        "easyocr",
        "paddleocr",
        "torch",
        "tensorflow",
        "keras",
        "sklearn",
        "onnxruntime",
        "cupy",
    }
    prohibited_prefixes = (
        "app.ocr",
        "app.api",
        "app.detection",
        "app.enhancement",
        "app.scanner",
        "app.models",
        "app.services",
        "app.quality.scoring",
        "app.quality.recommendations",
        "app.quality.service",
    )

    py_files = sorted(pkg_dir.glob("*.py"))
    assert len(py_files) == 7
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for mod in modules:
                root = mod.split(".", 1)[0]
                assert root not in prohibited_roots, (
                    f"{py_file.name} imports prohibited package {mod!r}"
                )
                assert not any(
                    mod == p or mod.startswith(p + ".") for p in prohibited_prefixes
                ), f"{py_file.name} imports prohibited module {mod!r}"
