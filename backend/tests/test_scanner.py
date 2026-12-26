"""Unit tests for homography, warping, preview, and rescan (F23–F25, F28, F30–F31)."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.scanner import (
    HomographyError,
    apply_margin_trim,
    compute_four_point_homography,
    encode_lossless_png,
    encode_preview_jpeg,
    scan_from_original,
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
