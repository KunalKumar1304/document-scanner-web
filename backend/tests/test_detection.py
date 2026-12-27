"""Unit tests for pluggable V1 document detection and geometry (F10, F13–F15, F22)."""

from __future__ import annotations

import inspect
import itertools
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from app.detection import (
    DEFAULT_CANDIDATE_IOU_THRESHOLD,
    BaseDocumentDetector,
    ProvisionalClassicalV1Detector,
    build_fallback_quad,
    clamp_corners,
    get_active_detector,
    has_self_intersection,
    is_strictly_convex,
    order_corners_tl_tr_br_bl,
    polygon_area,
    polygon_iou,
    scale_corners,
    validate_quad_points,
)
from app.detection import classical as classical_mod
from app.detection.classical import (
    CONFIDENCE_CLIPPED_CAP,
    _build_working_candidate,
    _suppress_overlapping_candidates,
)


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


def _rotated_rect_quad(
    cx: float, cy: float, w: float, h: float, angle_deg: float
) -> list[tuple[int, int]]:
    box = cv2.boxPoints(((cx, cy), (w, h), angle_deg))
    ordered = order_corners_tl_tr_br_bl([(float(p[0]), float(p[1])) for p in box])
    return [(int(round(x)), int(round(y))) for x, y in ordered]


def test_f11_off_centre_and_smaller_document_detection() -> None:
    """F11: Off-centre documents across quadrants and smaller (~8% area) sheets."""
    detector = ProvisionalClassicalV1Detector()
    # Top-left quadrant small sheet (~7.5% of 1000x800 frame).
    small_quad = [(60, 50), (310, 55), (305, 295), (55, 290)]
    small_img = _make_synthetic_page(1000, 800, small_quad)
    res_small = detector.detect(small_img)
    assert res_small.auto_detected is True
    assert res_small.pipeline_id == "provisional_classical_seg_contour_v1"
    assert res_small.pipeline_version == "0.1.0-provisional"
    assert res_small.is_provisional is True
    iou_small = polygon_iou(
        res_small.corners, [(float(x), float(y)) for x, y in small_quad]
    )
    assert iou_small >= 0.85

    # Bottom-right off-centre sheet.
    br_quad = [(560, 420), (940, 430), (930, 750), (550, 740)]
    br_img = _make_synthetic_page(1000, 800, br_quad)
    res_br = detector.detect(br_img)
    assert res_br.auto_detected is True
    assert (
        polygon_iou(res_br.corners, [(float(x), float(y)) for x, y in br_quad]) >= 0.85
    )


@pytest.mark.parametrize(
    ("zone_name", "cx", "cy"),
    [
        ("top_left", 190, 160),
        ("top_center", 600, 160),
        ("top_right", 1010, 160),
        ("mid_left", 190, 450),
        ("center", 600, 450),
        ("mid_right", 1010, 450),
        ("bottom_left", 190, 740),
        ("bottom_center", 600, 740),
        ("bottom_right", 1010, 740),
    ],
)
def test_f11_off_centre_all_nine_spatial_zones(
    zone_name: str, cx: int, cy: int
) -> None:
    """F11: Detect smaller (~6% area) documents across all 9 spatial zones."""
    detector = ProvisionalClassicalV1Detector()
    half_w, half_h = 135, 110
    quad = [
        (cx - half_w, cy - half_h + 4),
        (cx + half_w, cy - half_h),
        (cx + half_w - 4, cy + half_h),
        (cx - half_w + 2, cy + half_h - 3),
    ]
    img = _make_synthetic_page(1200, 900, quad)
    res = detector.detect(img)
    assert res.auto_detected is True, zone_name
    assert res.pipeline_id == "provisional_classical_seg_contour_v1"
    assert res.pipeline_version == "0.1.0-provisional"
    assert res.is_provisional is True
    assert polygon_iou(res.corners, [(float(x), float(y)) for x, y in quad]) >= 0.85, (
        zone_name
    )


def test_f11_cluttered_distractor_scenes() -> None:
    """F11: Cluttered distractors neither hide a real doc nor cause false passes."""
    detector = ProvisionalClassicalV1Detector()

    # Scene 1: Cluttered desk with small circles, strips, and triangles + real doc.
    img = np.full((900, 1200, 3), (38, 42, 48), dtype=np.uint8)
    cv2.circle(img, (180, 180), 45, (190, 185, 175), -1)
    cv2.rectangle(img, (90, 680), (310, 715), (200, 195, 185), -1)  # thin strip
    tri = np.array([[980, 120], [1120, 220], [950, 250]], dtype=np.int32)
    cv2.fillConvexPoly(img, tri, (180, 175, 170))
    doc_quad = [(420, 160), (910, 180), (890, 760), (400, 740)]
    cv2.fillConvexPoly(img, np.array(doc_quad, dtype=np.int32), (242, 240, 236))
    for y in range(260, 680, 48):
        cv2.line(img, (480, y), (830, y), (65, 65, 70), 3)

    res = detector.detect(img)
    assert res.auto_detected is True
    assert polygon_iou(res.corners, [(float(x), float(y)) for x, y in doc_quad]) >= 0.85

    # Scene 2: Non-document clutter specks/strips only (< 4% each, low-contrast blobs).
    clutter_only = np.full((800, 1000, 3), (45, 48, 52), dtype=np.uint8)
    for cx, cy in ((180, 200), (760, 220), (500, 600), (260, 560)):
        cv2.circle(clutter_only, (cx, cy), 42, (95, 98, 102), -1)
    cv2.rectangle(clutter_only, (340, 140), (580, 165), (90, 92, 95), -1)
    clutter_res = detector.detect(clutter_only)
    assert clutter_res.auto_detected is False
    assert clutter_res.needs_manual_review is True


@pytest.mark.parametrize(
    "angle_deg",
    [0.0, 15.0, -15.0, 30.0, -30.0, 45.0, -45.0, 90.0, 180.0, 270.0],
)
def test_f12_rotated_document_detection(angle_deg: float) -> None:
    """F12: Orthogonal (0/90/180/270) and oblique (±15/30/45°) tilts."""
    detector = ProvisionalClassicalV1Detector()
    quad = _rotated_rect_quad(600.0, 500.0, 360.0, 520.0, angle_deg)
    img = _make_synthetic_page(1200, 1000, quad)
    res = detector.detect(img)
    assert res.auto_detected is True
    assert is_strictly_convex(res.corners)
    assert not has_self_intersection(res.corners)
    assert polygon_iou(res.corners, [(float(x), float(y)) for x, y in quad]) >= 0.85


def test_f16_f17_boundary_touch_vs_positive_clipping() -> None:
    """F16/F17: Vertex touch, ambiguous flush edge, and positively clipped docs."""
    detector = ProvisionalClassicalV1Detector()

    # Case 1 (F16 unambiguous vertex/short border contact): Single vertex grazes y=0
    # with all 4 corners intact -> auto-detected without triggering manual review.
    vertex_touch = [(320, 0), (800, 110), (740, 680), (240, 580)]
    vertex_img = _make_synthetic_page(1000, 800, vertex_touch)
    res_vertex = detector.detect(vertex_img)
    assert res_vertex.auto_detected is True
    assert res_vertex.is_clipped is False
    assert res_vertex.needs_manual_review is False
    assert (
        polygon_iou(res_vertex.corners, [(float(x), float(y)) for x, y in vertex_touch])
        >= 0.85
    )

    # Case 2 (F16 / conservative ambiguous test): Upright sheet flush along y=0
    # without tilted truncation -> NOT classified clipped, flagged for review.
    flush_top = [(220, 0), (780, 0), (780, 620), (220, 620)]
    flush_img = _make_synthetic_page(1000, 800, flush_top)
    res_flush = detector.detect(flush_img)
    assert res_flush.auto_detected is True
    assert res_flush.is_clipped is False
    assert res_flush.needs_manual_review is True
    for x, y in res_flush.corners:
        assert 0.0 <= x <= 999.0
        assert 0.0 <= y <= 799.0

    # Case 3 (F17 positive clipping): Rotated document cut across right/bottom edges,
    # creating >4 visible boundary intersections (pentagon/hexagon truncation).
    img_clip = np.full((800, 1000, 3), (40, 45, 50), dtype=np.uint8)
    clipped_poly = np.array(
        [[620, 340], [999, 190], [999, 799], [740, 799], [520, 540]],
        dtype=np.int32,
    )
    cv2.fillConvexPoly(img_clip, clipped_poly, (242, 240, 236))
    for offset in range(-80, 160, 35):
        cv2.line(img_clip, (650, 500 + offset), (960, 420 + offset), (65, 65, 70), 2)

    res_clip = detector.detect(img_clip)
    assert res_clip.is_clipped is True
    assert res_clip.needs_manual_review is True
    assert res_clip.confidence <= CONFIDENCE_CLIPPED_CAP
    assert res_clip.auto_detected is False
    assert res_clip.failure_reason == "clipped_document"


def test_m_s2_01_clipped_vs_unclipped_ranking_and_clipped_only_f17() -> None:
    """M-S2-01: Valid unclipped docs always outrank capped clipped docs in F18."""
    # 1. Direct unit test of suppression & ranking ordering: clipped candidate with
    #    raw_score=0.90 (capped to 0.44) must never outrank unclipped 0.82 candidate.
    unclipped_cand = _build_working_candidate(
        ((60.0, 80.0), (340.0, 80.0), (340.0, 440.0), (60.0, 440.0)),
        raw_score=0.82,
        is_clipped=False,
        is_ambiguous_border=False,
        solidity=0.98,
    )
    clipped_cand = _build_working_candidate(
        ((520.0, 200.0), (999.0, 200.0), (999.0, 799.0), (520.0, 799.0)),
        raw_score=0.90,
        is_clipped=True,
        is_ambiguous_border=False,
        solidity=0.95,
    )
    ranked_two = _suppress_overlapping_candidates(
        [clipped_cand, unclipped_cand], max_candidates=5
    )
    assert len(ranked_two) == 2
    assert ranked_two[0].is_clipped is False
    assert ranked_two[0].score == pytest.approx(0.82)
    assert ranked_two[1].is_clipped is True
    assert ranked_two[1].score == pytest.approx(CONFIDENCE_CLIPPED_CAP)

    # Even with max_candidates=1, eligible unclipped candidate beats clipped one.
    ranked_one = _suppress_overlapping_candidates(
        [clipped_cand, unclipped_cand], max_candidates=1
    )
    assert len(ranked_one) == 1
    assert ranked_one[0].is_clipped is False
    assert ranked_one[0].score == pytest.approx(0.82)

    # 2. End-to-end synthetic multi-document scene containing a large high-contrast
    #    clipped pentagon on right/bottom plus a smaller slightly darker complete
    #    unclipped sheet on the left.
    detector = ProvisionalClassicalV1Detector()
    scene = np.full((900, 1200, 3), (38, 42, 48), dtype=np.uint8)
    unclipped_quad = [(80, 180), (370, 190), (360, 560), (70, 550)]
    cv2.fillConvexPoly(scene, np.array(unclipped_quad, dtype=np.int32), (195, 195, 192))
    for y in range(240, 500, 40):
        cv2.line(scene, (120, y), (320, y), (80, 80, 85), 2)

    clipped_poly = np.array(
        [[690, 260], [1199, 120], [1199, 899], [790, 899], [560, 540]],
        dtype=np.int32,
    )
    cv2.fillConvexPoly(scene, clipped_poly, (246, 244, 240))
    for offset in range(-120, 180, 42):
        cv2.line(scene, (730, 520 + offset), (1140, 420 + offset), (55, 55, 60), 2)

    res = detector.detect(scene, max_candidates=5)
    assert res.auto_detected is True
    assert res.is_clipped is False
    assert len(res.candidates) >= 2
    assert res.candidates[0].is_clipped is False
    assert res.candidates[0].confidence >= 0.45
    assert any(c.is_clipped for c in res.candidates[1:])
    confidences = [c.confidence for c in res.candidates]
    assert confidences == sorted(confidences, reverse=True)
    for cand in res.candidates:
        if cand.is_clipped:
            assert cand.confidence <= CONFIDENCE_CLIPPED_CAP
    assert (
        polygon_iou(res.corners, [(float(x), float(y)) for x, y in unclipped_quad])
        >= 0.85
    )


def test_f19_failed_lsd_without_primary_triggers_f22_fallback() -> None:
    """F19/F22: When no primary candidate qualifies and LSD fails, emit F22 fallback."""
    detector = ProvisionalClassicalV1Detector()
    # Sparse 4 tiny isolated corner dots (< 4% area each) pass std check
    # (std >= 2.0), yield empty primary_candidates, and trigger LSD refinement.
    sparse_img = np.full((600, 800, 3), (35, 38, 42), dtype=np.uint8)
    for x, y in ((120, 100), (680, 100), (680, 500), (120, 500)):
        cv2.circle(sparse_img, (x, y), 14, (235, 235, 235), -1)

    class _EmptyLSD:
        def detect(self, _gray: np.ndarray) -> tuple[None, None, None, None]:
            return None, None, None, None

    with patch("cv2.createLineSegmentDetector", return_value=_EmptyLSD()):
        res = detector.detect(sparse_img)

    assert "lsd_line_refinement" in res.stage_path
    assert res.auto_detected is False
    assert res.needs_manual_review is True
    assert res.is_clipped is False
    assert res.failure_reason == "no_document_above_threshold"
    assert len(res.corners) == 4
    assert is_strictly_convex(res.corners)
    assert polygon_area(res.corners) > 0.0
    for x, y in res.corners:
        assert 0.0 <= x <= 799.0
        assert 0.0 <= y <= 599.0


def test_f19_lsd_reconstructs_weak_corner_occluded_primary() -> None:
    """F19: LSD 4-line refinement improves score over a weak notched primary."""
    detector = ProvisionalClassicalV1Detector()
    true_quad = [(180, 140), (820, 140), (820, 860), (180, 860)]
    # Deeply notched medium-contrast sheet (solidity ~ 0.81 < 0.85) with
    # >= 95 px intact shoulders on the top edge so LSD can detect and refine
    # the 4 straight boundary lines above the weak primary candidate's score.
    notched = np.full((1000, 1000, 3), (48, 52, 56), dtype=np.uint8)
    poly = np.array(
        [
            [180, 140],
            [295, 140],
            [500, 560],
            [705, 140],
            [820, 140],
            [820, 860],
            [180, 860],
        ],
        dtype=np.int32,
    )
    cv2.fillPoly(notched, [poly], (128, 130, 132))

    class _NoopLSD:
        def detect(self, _gray: np.ndarray) -> tuple[None, None, None, None]:
            return None, None, None, None

    with patch("cv2.createLineSegmentDetector", return_value=_NoopLSD()):
        primary_only = detector.detect(notched)

    refined = detector.detect(notched)
    assert "lsd_line_refinement" in refined.stage_path
    assert refined.auto_detected is True
    assert is_strictly_convex(refined.corners)
    assert refined.confidence > primary_only.confidence
    assert (
        polygon_iou(refined.corners, [(float(x), float(y)) for x, y in true_quad])
        >= 0.90
    )


def test_f18_multi_document_detection_and_polygon_iou_safety() -> None:
    """F18: Multiple separated sheets respect IoU suppression; malformed IoU is safe."""
    detector = ProvisionalClassicalV1Detector()
    img = np.full((900, 1200, 3), (38, 42, 48), dtype=np.uint8)
    q1 = [(70, 90), (480, 110), (470, 760), (65, 740)]
    q2 = [(640, 120), (1120, 100), (1110, 780), (650, 790)]
    for quad in (q1, q2):
        cv2.fillConvexPoly(img, np.array(quad, dtype=np.int32), (242, 240, 236))

    res = detector.detect(img, max_candidates=5)
    assert res.auto_detected is True
    assert len(res.candidates) >= 2
    assert len(res.candidates) <= 5
    for i in range(len(res.candidates)):
        for j in range(i + 1, len(res.candidates)):
            assert (
                polygon_iou(res.candidates[i].corners, res.candidates[j].corners)
                <= DEFAULT_CANDIDATE_IOU_THRESHOLD
            )

    # Negative tests for malformed/degenerate polygon_iou inputs -> safe 0.0.
    valid_a = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]
    collinear = [(0.0, 0.0), (50.0, 0.0), (100.0, 0.0), (10.0, 0.0)]
    bowtie = [(0.0, 0.0), (100.0, 100.0), (100.0, 0.0), (0.0, 100.0)]
    zero_area = [(10.0, 10.0), (10.0, 10.0), (10.0, 10.0), (10.0, 10.0)]
    assert polygon_iou(valid_a, collinear) == 0.0
    assert polygon_iou(valid_a, bowtie) == 0.0
    assert polygon_iou(valid_a, zero_area) == 0.0
    assert polygon_iou([(0.0, 0.0), (1.0, 0.0)], valid_a) == 0.0


def test_f19_f96_lsd_gating_and_failed_lsd_fallback() -> None:
    """F19/F96/F97: Clean sheets bypass LSD; irregular shapes gate LSD safely."""
    detector = ProvisionalClassicalV1Detector()

    # Clean high-contrast sheet -> F96 bypasses lsd_line_refinement.
    clean_quad = [(180, 140), (820, 150), (810, 860), (170, 850)]
    clean_img = _make_synthetic_page(1000, 1000, clean_quad)
    clean_res = detector.detect(clean_img)
    assert "contour_hull_primary" in clean_res.stage_path
    assert "lsd_line_refinement" not in clean_res.stage_path
    assert clean_res.timings_ms is not None
    assert all(v >= 0.0 for v in clean_res.timings_ms.values())
    assert "total_ms" in clean_res.timings_ms

    # Irregular silhouette (>20% hull area missing -> solidity < 0.85 -> LSD).
    notched_img = np.full((1000, 1000, 3), (38, 42, 48), dtype=np.uint8)
    notched_poly = np.array(
        [
            [200, 150],
            [260, 150],
            [500, 530],  # wide deep notch along top edge (~21% of rect area)
            [740, 150],
            [800, 150],
            [800, 850],
            [200, 850],
        ],
        dtype=np.int32,
    )
    cv2.fillPoly(notched_img, [notched_poly], (242, 240, 236))
    for y in range(560, 800, 45):
        cv2.line(notched_img, (260, y), (740, y), (65, 65, 70), 2)

    notched_res = detector.detect(notched_img)
    assert "lsd_line_refinement" in notched_res.stage_path
    assert is_strictly_convex(notched_res.corners)
    assert not has_self_intersection(notched_res.corners)
    assert notched_res.timings_ms is not None
    assert notched_res.timings_ms["refinement_ms"] >= 0.0

    # Negative test: parallel LSD output -> preserves valid convex quad cleanly.
    class _ParallelLSD:
        def detect(self, _gray: np.ndarray) -> tuple[np.ndarray, None, None, None]:
            # Only parallel horizontal segments -> cannot form 4-line quad.
            lines = np.array(
                [[[100.0, 200.0, 400.0, 200.0]], [[100.0, 400.0, 400.0, 400.0]]],
                dtype=np.float32,
            )
            return lines, None, None, None

    with patch("cv2.createLineSegmentDetector", return_value=_ParallelLSD()):
        fallback_res = detector.detect(notched_img)
    assert "lsd_line_refinement" in fallback_res.stage_path
    assert len(fallback_res.corners) == 4
    assert is_strictly_convex(fallback_res.corners)
    assert polygon_area(fallback_res.corners) > 0.0


def test_f20_confidence_ranking_heuristic() -> None:
    """F20: Clean page outscores low-contrast cluttered page and clipped page."""
    detector = ProvisionalClassicalV1Detector()
    quad = [(180, 140), (820, 150), (810, 860), (170, 850)]
    clean_res = detector.detect(_make_synthetic_page(1000, 1000, quad))

    # Low-contrast noisy sheet.
    low_img = _make_synthetic_page(
        1000, 1000, quad, bg_color=(110, 112, 115), page_color=(148, 150, 152)
    )
    rng = np.random.default_rng(7)
    noise = rng.integers(-18, 19, size=low_img.shape, dtype=np.int16)
    low_img = np.clip(low_img.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    low_res = detector.detect(low_img)

    assert clean_res.confidence > low_res.confidence
    assert 0.0 <= low_res.confidence <= 1.0
