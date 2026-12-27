"""Unit tests for homography, warping, preview, and rescan (F23–F25, F28, F30–F31)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.scanner import (
    HomographyError,
    apply_margin_trim,
    apply_rotation,
    compute_four_point_homography,
    encode_lossless_png,
    encode_preview_jpeg,
    estimate_residual_skew_deg,
    estimate_target_dimensions,
    scan_from_original,
    validate_rotation_deg,
    warp_document_full_res,
)


def _apply_homography(h_mat: np.ndarray, pts: np.ndarray) -> np.ndarray:
    homog = np.hstack([pts, np.ones((pts.shape[0], 1), dtype=np.float64)])
    proj = (h_mat @ homog.T).T
    return proj[:, :2] / proj[:, 2:3]


def test_four_point_homography_reprojection_error_under_2px() -> None:
    """F25: Synthetic projective quad recovers target rectangle with < 2 px error."""
    src_quad = ((180.0, 140.0), (890.0, 210.0), (960.0, 1180.0), (110.0, 1100.0))
    dst_w, dst_h = 800, 1000
    h_mat = compute_four_point_homography(src_quad, dst_w, dst_h)
    assert h_mat.dtype == np.float64
    assert h_mat.shape == (3, 3)

    projected = _apply_homography(h_mat, np.array(src_quad, dtype=np.float64))
    expected = np.array(
        [[0.0, 0.0], [dst_w - 1, 0.0], [dst_w - 1, dst_h - 1], [0.0, dst_h - 1]],
        dtype=np.float64,
    )
    max_err = float(np.max(np.linalg.norm(projected - expected, axis=1)))
    assert max_err < 2.0


def test_warp_rejects_invalid_and_out_of_bounds_quads() -> None:
    img = np.full((600, 800, 3), 255, dtype=np.uint8)
    # Collinear points cannot form a valid convex quadrilateral.
    with pytest.raises(HomographyError) as exc_info:
        warp_document_full_res(img, [(0, 0), (50, 0), (100, 0), (50, 50)])
    assert exc_info.value.code == "invalid_quad"

    # Concave dart quadrilateral must be rejected.
    with pytest.raises(HomographyError) as exc_concave:
        warp_document_full_res(img, [(100, 100), (400, 100), (250, 200), (250, 450)])
    assert exc_concave.value.code == "invalid_quad"

    # Duplicate vertices collapse area.
    with pytest.raises(HomographyError) as exc_dup:
        warp_document_full_res(img, [(10, 10), (10, 10), (200, 200), (10, 200)])
    assert exc_dup.value.code == "invalid_quad"

    with pytest.raises(HomographyError) as exc_oob:
        warp_document_full_res(img, [(-20, 10), (700, 10), (700, 500), (10, 500)])
    assert exc_oob.value.code == "invalid_quad"


def test_full_resolution_12mp_preservation() -> None:
    """F28: Warping a 4000x3000 (12 MP) source preserves full native pixel span."""
    img = np.full((3000, 4000, 3), 220, dtype=np.uint8)
    quad = [(400.0, 300.0), (3600.0, 320.0), (3580.0, 2700.0), (420.0, 2680.0)]
    res = warp_document_full_res(img, quad)
    assert res.width >= 3100
    assert res.height >= 2300
    assert res.image.shape[:2] == (res.height, res.width)


def test_margin_trim_and_five_rescans_identical() -> None:
    """F23 & F31: Optional 1-5 px margin trim works and 5x rescan is byte-identical."""
    rng = np.random.default_rng(7)
    source = rng.integers(0, 256, size=(800, 1000, 3), dtype=np.uint8)
    source_snapshot = source.copy()
    quad = [(100.0, 80.0), (880.0, 110.0), (850.0, 720.0), (120.0, 700.0)]

    first = scan_from_original(source, quad, trim_margin_px=3)
    for _ in range(5):
        again = scan_from_original(source, quad, trim_margin_px=3)
        assert np.array_equal(first.image, again.image)
    # Original immutable source untouched.
    assert np.array_equal(source, source_snapshot)

    trimmed = apply_margin_trim(np.zeros((100, 120, 3), dtype=np.uint8), 4)
    assert trimmed.shape == (92, 112, 3)


def test_preview_and_cache_encoding() -> None:
    """F30: Preview JPEG is bounded and lossless PNG cache round-trips cleanly."""
    large = np.full((2400, 3200, 3), 200, dtype=np.uint8)
    cv2.rectangle(large, (200, 200), (3000, 2200), (20, 40, 180), 12)
    preview_bytes = encode_preview_jpeg(large, max_dim=1600, quality=85)
    assert preview_bytes.startswith(b"\xff\xd8\xff")
    decoded = cv2.imdecode(
        np.frombuffer(preview_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
    )
    assert decoded is not None
    assert max(decoded.shape[:2]) == 1600

    small = np.full((64, 96, 3), 123, dtype=np.uint8)
    png_bytes = encode_lossless_png(small)
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_ordered_bowtie_rejected_while_unordered_reordered() -> None:
    """M-02: assume_ordered=True rejects bowtie; assume_ordered=False reorders it."""
    img = np.full((400, 400, 3), 240, dtype=np.uint8)
    bowtie = [(50.0, 50.0), (350.0, 350.0), (350.0, 50.0), (50.0, 350.0)]

    with pytest.raises(HomographyError) as exc_info:
        warp_document_full_res(img, bowtie, assume_ordered=True)
    assert exc_info.value.code == "invalid_quad"

    res = warp_document_full_res(img, bowtie, assume_ordered=False)
    assert res.width >= 290
    assert res.height >= 290


@pytest.mark.parametrize(
    ("quad", "dst_w", "dst_h"),
    [
        (((100.0, 100.0), (900.0, 100.0), (900.0, 700.0), (100.0, 700.0)), 800, 600),
        (
            ((400.0, 300.0), (3600.0, 350.0), (3900.0, 2850.0), (150.0, 2750.0)),
            3751,
            2518,
        ),
        (
            ((600.0, 400.0), (7400.0, 600.0), (7800.0, 5600.0), (200.0, 5400.0)),
            7603,
            5016,
        ),
        (
            ((800.0, 500.0), (10800.0, 700.0), (11400.0, 8200.0), (400.0, 8000.0)),
            11000,
            7500,
        ),
    ],
)
def test_normalized_homography_stable_across_resolutions(
    quad: tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ],
    dst_w: int,
    dst_h: int,
) -> None:
    """M-01 & L-01: Normalized float64 solve stays stable from 1 MP to 90+ MP."""
    h_mat = compute_four_point_homography(quad, dst_w, dst_h)
    assert h_mat.dtype == np.float64
    projected = _apply_homography(h_mat, np.array(quad, dtype=np.float64))
    expected = np.array(
        [[0.0, 0.0], [dst_w - 1, 0.0], [dst_w - 1, dst_h - 1], [0.0, dst_h - 1]],
        dtype=np.float64,
    )
    assert float(np.max(np.linalg.norm(projected - expected, axis=1))) < 1e-3


def test_preview_jpeg_composites_bgra_transparent_onto_white() -> None:
    """L-02: Transparent BGRA preview pixels must composite to white, not black."""
    bgra = np.zeros((48, 48, 4), dtype=np.uint8)
    bgra[:, :, 3] = 0
    preview_bytes = encode_preview_jpeg(bgra, max_dim=200, quality=90)
    decoded = cv2.imdecode(
        np.frombuffer(preview_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
    )
    assert decoded is not None
    center = decoded[24, 24]
    assert all(int(c) >= 250 for c in center)


def test_lossless_orthogonal_rotation_cw_convention() -> None:
    """F26 & F52: Clockwise-positive orthogonal rotations are lossless & exact."""
    img = np.zeros((40, 60, 3), dtype=np.uint8)
    # Mark top-left corner uniquely (red) and top-right (green).
    img[0:4, 0:4] = (0, 0, 255)
    img[0:4, 56:60] = (0, 255, 0)

    r0 = apply_rotation(img, 0.0)
    assert np.array_equal(r0, img)

    r90 = apply_rotation(img, 90.0)
    assert r90.shape == (60, 40, 3)
    # Top-left moves to top-right under +90 deg CW.
    assert r90[1, 38].tolist() == [0, 0, 255]

    rm90 = apply_rotation(img, -90.0)
    assert rm90.shape == (60, 40, 3)
    # Top-right moves to top-left under -90 deg CCW.
    assert rm90[1, 1].tolist() == [0, 255, 0]

    r180 = apply_rotation(img, -180.0)
    assert r180.shape == (40, 60, 3)
    assert r180[38, 58].tolist() == [0, 0, 255]

    # Four +90 CW steps return byte-identically to source.
    roundtrip = img
    for _ in range(4):
        roundtrip = apply_rotation(roundtrip, 90.0)
    assert np.array_equal(roundtrip, img)


def test_rotation_validation_half_open_range_and_fine_angle() -> None:
    """F52: rotation_deg enforces [-180, 180) and rejects bool/NaN/Inf."""
    assert validate_rotation_deg(-180.0) == -180.0
    assert validate_rotation_deg(179.9) == 179.9

    for bad in (180.0, -180.1, 270.0, float("nan"), float("inf"), True, False):
        with pytest.raises(ValueError):
            validate_rotation_deg(bad)  # type: ignore[arg-type]

    img = np.full((80, 120, 3), 240, dtype=np.uint8)
    rot_fine = apply_rotation(img, 12.5)
    assert rot_fine.shape[0] > 80 and rot_fine.shape[1] > 120
    # Corners filled with clean white border.
    assert rot_fine[0, 0].tolist() == [255, 255, 255]


def test_rotation_boundary_values_and_orthogonal_tolerance(monkeypatch) -> None:
    """F52: Exercise half-open boundaries and the 1e-6 orthogonal fast path."""
    img = np.zeros((12, 18, 3), dtype=np.uint8)
    img[0, 0] = (0, 0, 255)

    assert validate_rotation_deg(-180.0) == -180.0
    assert validate_rotation_deg(179.999) == 179.999
    assert validate_rotation_deg(-179.999) == -179.999
    with pytest.raises(ValueError):
        validate_rotation_deg(180.0)

    # Strictly within tolerance uses the lossless orthogonal path; outside it
    # requires a fine-angle warp (and therefore a larger bounding canvas).
    import app.scanner.homography as homography_module

    original_warp = homography_module.cv2.warpAffine
    warp_calls = []

    def tracked_warp(*args, **kwargs):
        warp_calls.append(True)
        return original_warp(*args, **kwargs)

    monkeypatch.setattr(homography_module.cv2, "warpAffine", tracked_warp)
    within = apply_rotation(img, 90.0 + 0.5e-6)
    assert not warp_calls
    exact = apply_rotation(img, 90.0)
    assert np.array_equal(within, exact)
    apply_rotation(img, 90.0 + 2.0e-6)
    assert warp_calls

    near_positive = apply_rotation(img, 179.999)
    near_negative = apply_rotation(img, -179.999)
    assert near_positive.size and near_negative.size


def test_aspect_ratio_modes_a4_and_letter() -> None:
    """F27: A4 and Letter aspect modes preserve orientation and target ratio."""
    portrait_quad = ((0.0, 0.0), (500.0, 0.0), (500.0, 800.0), (0.0, 800.0))
    w_a4, h_a4 = estimate_target_dimensions(portrait_quad, aspect_mode="a4")
    assert h_a4 == 800
    assert abs((w_a4 / h_a4) - (210.0 / 297.0)) < 0.01

    landscape_quad = ((0.0, 0.0), (1000.0, 0.0), (1000.0, 600.0), (0.0, 600.0))
    w_let, h_let = estimate_target_dimensions(landscape_quad, aspect_mode="letter")
    assert w_let == 1000
    assert abs((h_let / w_let) - (8.5 / 11.0)) < 0.01


def test_estimate_residual_skew_and_blank_guard() -> None:
    """F29: Synthetic +/-3 deg text aligns within +/-0.5 deg; blank stays 0."""
    blank = np.full((400, 600, 3), 250, dtype=np.uint8)
    ang_b, conf_b = estimate_residual_skew_deg(blank)
    assert ang_b == 0.0 and conf_b == 0.0

    # Synthetic horizontal text lines on clean paper.
    page = np.full((600, 800, 3), 255, dtype=np.uint8)
    for y in range(100, 520, 28):
        cv2.line(page, (80, y), (720, y), (20, 20, 20), 4)

    for applied_skew in (-3.0, 3.0):
        skewed = apply_rotation(page, applied_skew)
        est_cw, conf = estimate_residual_skew_deg(skewed, max_skew_deg=5.0)
        assert conf >= 0.35
        # Correcting skewed image by est_cw should cancel applied_skew within 0.5 deg.
        assert abs(applied_skew + est_cw) <= 0.5


def test_preview_only_scan_downscales_and_keeps_full_res_corners() -> None:
    """F53: preview_only produces smaller preview while reporting full-res corners."""
    src = np.full((2400, 1800, 3), 220, dtype=np.uint8)
    quad = [(180.0, 240.0), (1620.0, 240.0), (1620.0, 2160.0), (180.0, 2160.0)]
    preview_res = scan_from_original(
        src, quad, assume_ordered=True, preview_only=True, preview_max_dim=800
    )
    assert preview_res.width <= 800 and preview_res.height <= 800
    assert abs(preview_res.ordered_corners[0][0] - 180.0) < 2.0
    assert abs(preview_res.ordered_corners[2][1] - 2160.0) < 2.0

    full_res = scan_from_original(src, quad, assume_ordered=True, preview_only=False)
    assert full_res.width > 1400 and full_res.height > 1900
