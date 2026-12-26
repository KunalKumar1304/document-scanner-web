"""Unit tests for pluggable V1 document detection and geometry (F10, F13–F15, F22)."""

from __future__ import annotations

import inspect
import itertools

import cv2
import numpy as np
import pytest

from app.detection import (
    BaseDocumentDetector,
    ProvisionalClassicalV1Detector,
    build_fallback_quad,
    clamp_corners,
    get_active_detector,
    has_self_intersection,
    is_strictly_convex,
    order_corners_tl_tr_br_bl,
    polygon_area,
    scale_corners,
    validate_quad_points,
)
from app.detection import classical as classical_mod


def _make_synthetic_page(
    canvas_w: int,
    canvas_h: int,
    quad: list[tuple[int, int]],
    *,
    bg_color: tuple[int, int, int] = (40, 45, 50),
    page_color: tuple[int, int, int] = (242, 240, 235),
) -> np.ndarray:
    img = np.full((canvas_h, canvas_w, 3), bg_color, dtype=np.uint8)
    pts = np.array(quad, dtype=np.int32)
    cv2.fillConvexPoly(img, pts, page_color)
    # Add light simulated horizontal text lines inside the page.
    xs = [p[0] for p in quad]
    ys = [p[1] for p in quad]
    left = min(xs) + (max(xs) - min(xs)) // 6
    right = max(xs) - (max(xs) - min(xs)) // 6
    top = min(ys) + (max(ys) - min(ys)) // 6
    bottom = max(ys) - (max(ys) - min(ys)) // 6
    for y in range(top, bottom, max(16, (bottom - top) // 12)):
        cv2.line(img, (left, y), (right, y), (60, 60, 65), 3)
    return img


def test_order_corners_all_24_permutations_invariant() -> None:
    """F15: Produce identical [TL, TR, BR, BL] across all 24 permutations."""
    tl = (120.0, 90.0)
    tr = (680.0, 140.0)
    br = (640.0, 920.0)
    bl = (85.0, 860.0)
    expected = (tl, tr, br, bl)

    for perm in itertools.permutations(expected):
        ordered = order_corners_tl_tr_br_bl(list(perm))
        assert ordered == expected
        assert is_strictly_convex(ordered)
        assert not has_self_intersection(ordered)


def test_validate_quad_rejects_degenerate_and_bowtie() -> None:
    bowtie = ((0.0, 0.0), (100.0, 100.0), (100.0, 0.0), (0.0, 100.0))
    ok, reason = validate_quad_points(bowtie)
    assert not ok
    assert reason == "self_intersecting_quad"

    collinear = ((0.0, 0.0), (50.0, 0.0), (100.0, 0.0), (50.0, 50.0))
    ok, reason = validate_quad_points(collinear)
    assert not ok
    assert reason == "non_convex_or_collinear_quad"

    tiny = ((0.0, 0.0), (5.0, 0.0), (5.0, 5.0), (0.0, 5.0))
    ok, reason = validate_quad_points(tiny, min_area=100.0)
    assert not ok
    assert reason == "degenerate_area"


def test_active_detector_is_provisional_and_non_sobel_canny() -> None:
    """ARCH-01 & BLK-P6-01: Provisional flag True and zero Sobel/Canny calls."""
    detector = get_active_detector()
    assert isinstance(detector, BaseDocumentDetector)
    assert isinstance(detector, ProvisionalClassicalV1Detector)
    assert detector.is_provisional is True

    source = inspect.getsource(classical_mod)
    assert "cv2.Canny" not in source
    assert "cv2.Sobel" not in source


def test_detect_portrait_and_landscape_documents() -> None:
    """F10, F13, F14: Detect both portrait and landscape tilted sheets accurately."""
    detector = get_active_detector()

    portrait_quad = [(280, 180), (920, 210), (960, 1380), (240, 1350)]
    portrait = _make_synthetic_page(1200, 1600, portrait_quad)
    p_res = detector.detect(portrait)
    assert p_res.auto_detected is True
    assert p_res.is_provisional is True
    assert 0.45 <= p_res.confidence <= 1.0
    assert is_strictly_convex(p_res.corners)
    assert not has_self_intersection(p_res.corners)
    # Portrait proportions preserved (height > width).
    p_w = p_res.corners[1][0] - p_res.corners[0][0]
    p_h = p_res.corners[3][1] - p_res.corners[0][1]
    assert p_h > p_w

    landscape_quad = [(180, 240), (1420, 220), (1390, 960), (200, 990)]
    landscape = _make_synthetic_page(1600, 1200, landscape_quad)
    l_res = detector.detect(landscape)
    assert l_res.auto_detected is True
    assert 0.45 <= l_res.confidence <= 1.0
    assert is_strictly_convex(l_res.corners)
    # Landscape proportions preserved (width > height).
    l_w = l_res.corners[1][0] - l_res.corners[0][0]
    l_h = l_res.corners[3][1] - l_res.corners[0][1]
    assert l_w > l_h


@pytest.mark.parametrize(
    "image",
    [
        np.zeros((400, 300, 3), dtype=np.uint8),
        np.full((400, 300, 3), 255, dtype=np.uint8),
        np.full((400, 300, 3), 128, dtype=np.uint8),
        np.random.default_rng(42).integers(0, 256, size=(400, 300, 3), dtype=np.uint8),
        np.zeros((8, 8, 3), dtype=np.uint8),
    ],
)
def test_detect_failure_handling_returns_safe_fallback(image: np.ndarray) -> None:
    """F22: Blank, uniform, noise, and tiny images return safe fallback."""
    detector = get_active_detector()
    res = detector.detect(image)
    assert res.auto_detected is False
    assert res.failure_reason is not None
    assert len(res.corners) == 4
    assert is_strictly_convex(res.corners)
    assert polygon_area(res.corners) > 0.0
    h, w = image.shape[:2]
    for x, y in res.corners:
        assert 0.0 <= x <= w - 1
        assert 0.0 <= y <= h - 1


def test_scale_clamp_and_fallback_helpers() -> None:
    fb = build_fallback_quad(1000, 800, inset_ratio=0.05)
    assert fb[0] == pytest.approx((50.0, 40.0))
    scaled = scale_corners(fb, 2.0, 2.0)
    clamped = clamp_corners(scaled, 1500, 1200)
    assert clamped[2] == pytest.approx((1499.0, 1199.0))
