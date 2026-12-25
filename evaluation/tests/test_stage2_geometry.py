"""Stage 2 deterministic synthetic tests for evaluation/geometry (18 required categories).

Uses analytical expected values only. Zero external datasets are accessed.
"""

from __future__ import annotations

import math
import unittest

from evaluation.contracts import ContractValidationError, DocumentQuad, ErrorCategory
from evaluation.geometry import (
    has_out_of_bounds_corner,
    intersection_area,
    polygon_area,
    quadrilateral_iou,
    signed_polygon_area,
    union_area,
    validate_quadrilateral,
    winding_direction,
)
from evaluation.taxonomy import GeometryValidity


class TestStage2GeometryEngine(unittest.TestCase):
    # 1. Valid quadrilateral
    def test_01_valid_quadrilateral_cw_and_ccw(self) -> None:
        cw_quad = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        ccw_quad = [(0.0, 0.0), (0.0, 10.0), (10.0, 10.0), (10.0, 0.0)]

        res_cw = validate_quadrilateral(cw_quad)
        self.assertTrue(res_cw.is_valid)
        self.assertEqual(res_cw.validity, GeometryValidity.VALID_CONVEX_QUAD)
        self.assertEqual(res_cw.winding, "cw")
        self.assertAlmostEqual(res_cw.area, 100.0, places=9)

        res_ccw = validate_quadrilateral(ccw_quad)
        self.assertTrue(res_ccw.is_valid)
        self.assertEqual(res_ccw.validity, GeometryValidity.VALID_CONVEX_QUAD)
        self.assertEqual(res_ccw.winding, "ccw")
        self.assertAlmostEqual(res_ccw.area, 100.0, places=9)

    # 2. Invalid coordinate dimensions
    def test_02_invalid_coordinate_dimensions(self) -> None:
        for bad in [
            [(0, 0), (1, 0), (1, 1)],  # 3 points
            [(0, 0), (1, 0), (1, 1), (0, 1), (0.5, 0.5)],  # 5 points
            [(0, 0), (1, 0, 0), (1, 1), (0, 1)],  # 3D point
            [(0, 0), ("1", 0), (1, 1), (0, 1)],  # non-numeric
            [(0, 0), (True, 0), (1, 1), (0, 1)],  # bool
        ]:
            res = validate_quadrilateral(bad)
            self.assertFalse(res.is_valid)
            self.assertIsNotNone(res.error)

    # 3. NaN and infinity
    def test_03_nan_and_infinity_rejected(self) -> None:
        for bad_val in [math.nan, math.inf, -math.inf]:
            res = validate_quadrilateral([(0.0, 0.0), (bad_val, 0.0), (10.0, 10.0), (0.0, 10.0)])
            self.assertFalse(res.is_valid)
            self.assertEqual(res.validity, GeometryValidity.NON_FINITE_COORDINATE)
            self.assertEqual(res.error.code, "QUAD_NON_FINITE_COORDINATE")

    # 4. Duplicate corners
    def test_04_duplicate_corners_rejected(self) -> None:
        dup = [(0.0, 0.0), (10.0, 0.0), (10.0, 0.0), (0.0, 10.0)]
        res = validate_quadrilateral(dup)
        self.assertTrue(res.is_structurally_valid)
        self.assertFalse(res.is_geometrically_valid)
        self.assertEqual(res.validity, GeometryValidity.DUPLICATE_CORNERS)

    # 5. Degenerate polygon
    def test_05_degenerate_collinear_polygon_rejected(self) -> None:
        collinear_line = [(0.0, 0.0), (2.0, 0.0), (4.0, 0.0), (6.0, 0.0)]
        res_line = validate_quadrilateral(collinear_line)
        self.assertFalse(res_line.is_valid)
        self.assertEqual(res_line.validity, GeometryValidity.DEGENERATE_AREA)

        collinear_vertex = [(0.0, 0.0), (5.0, 0.0), (10.0, 0.0), (10.0, 10.0)]
        res_v = validate_quadrilateral(collinear_vertex)
        self.assertFalse(res_v.is_valid)
        self.assertEqual(res_v.validity, GeometryValidity.DEGENERATE_AREA)

    # 6. Convex polygon validation (does not blindly trust DocumentQuad.validity)
    def test_06_convex_validation_ignores_unverified_quad_flag(self) -> None:
        # Concave arrow wrapped inside a DocumentQuad carrying default VALID_CONVEX_QUAD flag.
        concave_doc = DocumentQuad(corners=((0.0, 0.0), (10.0, 0.0), (4.0, 4.0), (0.0, 10.0)))
        res = validate_quadrilateral(concave_doc)
        self.assertFalse(res.is_valid)
        self.assertEqual(res.validity, GeometryValidity.NON_CONVEX)

    # 7. Concave polygon rejection
    def test_07_concave_polygon_rejected(self) -> None:
        concave = [(0.0, 0.0), (10.0, 0.0), (3.0, 3.0), (0.0, 10.0)]
        res = validate_quadrilateral(concave)
        self.assertTrue(res.is_structurally_valid)
        self.assertFalse(res.is_geometrically_valid)
        self.assertEqual(res.validity, GeometryValidity.NON_CONVEX)

    # 8. Self-intersecting polygon rejection (bowtie)
    def test_08_self_intersecting_bowtie_rejected(self) -> None:
        bowtie = [(0.0, 0.0), (10.0, 10.0), (10.0, 0.0), (0.0, 10.0)]
        res = validate_quadrilateral(bowtie)
        self.assertTrue(res.is_structurally_valid)
        self.assertFalse(res.is_geometrically_valid)
        self.assertEqual(res.validity, GeometryValidity.SELF_INTERSECTING)

    # 9. Identical polygon IoU (including cyclic shift and reversed winding)
    def test_09_identical_polygon_iou(self) -> None:
        a = [(0.0, 0.0), (20.0, 0.0), (20.0, 10.0), (0.0, 10.0)]
        b_shifted = [(20.0, 0.0), (20.0, 10.0), (0.0, 10.0), (0.0, 0.0)]
        c_ccw = [(0.0, 0.0), (0.0, 10.0), (20.0, 10.0), (20.0, 0.0)]
        self.assertAlmostEqual(quadrilateral_iou(a, a), 1.0, places=6)
        self.assertAlmostEqual(quadrilateral_iou(a, b_shifted), 1.0, places=6)
        self.assertAlmostEqual(quadrilateral_iou(a, c_ccw), 1.0, places=6)

    # 10. Disjoint polygon IoU
    def test_10_disjoint_polygon_iou(self) -> None:
        a = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        b = [(50.0, 50.0), (60.0, 50.0), (60.0, 60.0), (50.0, 60.0)]
        self.assertAlmostEqual(intersection_area(a, b), 0.0, places=6)
        self.assertAlmostEqual(quadrilateral_iou(a, b), 0.0, places=6)

    # 11. Partial overlap IoU (analytical: inter=50, union=150, IoU=1/3)
    def test_11_partial_overlap_iou(self) -> None:
        a = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        b = [(5.0, 0.0), (15.0, 0.0), (15.0, 10.0), (5.0, 10.0)]
        self.assertAlmostEqual(intersection_area(a, b), 50.0, places=5)
        self.assertAlmostEqual(union_area(a, b), 150.0, places=5)
        self.assertAlmostEqual(quadrilateral_iou(a, b), 1.0 / 3.0, places=6)

    # 12. Edge touching
    def test_12_edge_touching_iou_zero(self) -> None:
        a = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        b = [(10.0, 0.0), (20.0, 0.0), (20.0, 10.0), (10.0, 10.0)]
        self.assertAlmostEqual(intersection_area(a, b), 0.0, places=6)
        self.assertAlmostEqual(quadrilateral_iou(a, b), 0.0, places=6)

    # 13. Corner touching
    def test_13_corner_touching_iou_zero(self) -> None:
        a = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        b = [(10.0, 10.0), (20.0, 10.0), (20.0, 20.0), (10.0, 20.0)]
        self.assertAlmostEqual(intersection_area(a, b), 0.0, places=6)
        self.assertAlmostEqual(quadrilateral_iou(a, b), 0.0, places=6)

    # 14. Out-of-bounds geometry (preserved un-clamped)
    def test_14_out_of_bounds_geometry_preserved_unclamped(self) -> None:
        a = [(-20.0, -10.0), (80.0, -10.0), (80.0, 90.0), (-20.0, 90.0)]
        b = [(30.0, -10.0), (130.0, -10.0), (130.0, 90.0), (30.0, 90.0)]
        res_a = validate_quadrilateral(a)
        self.assertTrue(res_a.is_valid)
        self.assertEqual(res_a.corners[0], (-20.0, -10.0))  # not clamped
        self.assertTrue(has_out_of_bounds_corner(res_a.corners, 100.0, 100.0))
        # Overlap width=50, height=100 -> inter=5000, union=15000, IoU=1/3
        self.assertAlmostEqual(quadrilateral_iou(a, b), 1.0 / 3.0, places=6)

    # 15. Tiny polygon behavior
    def test_15_tiny_polygon_behavior(self) -> None:
        s = 1e-3
        a = [(0.0, 0.0), (s, 0.0), (s, s), (0.0, s)]
        b = [(0.5 * s, 0.0), (1.5 * s, 0.0), (1.5 * s, s), (0.5 * s, s)]
        self.assertTrue(validate_quadrilateral(a).is_valid)
        self.assertAlmostEqual(quadrilateral_iou(a, b), 1.0 / 3.0, places=5)

    # 16. Polygon area and union calculations
    def test_16_polygon_area_and_union(self) -> None:
        rect = [(0.0, 0.0), (12.0, 0.0), (12.0, 5.0), (0.0, 5.0)]
        self.assertAlmostEqual(signed_polygon_area(rect), 60.0, places=9)
        self.assertAlmostEqual(polygon_area(rect), 60.0, places=9)
        self.assertEqual(winding_direction(rect), "cw")
        nested = [(2.0, 1.0), (10.0, 1.0), (10.0, 4.0), (2.0, 4.0)]  # area = 24
        self.assertAlmostEqual(intersection_area(rect, nested), 24.0, places=5)
        self.assertAlmostEqual(union_area(rect, nested), 60.0, places=5)
        self.assertAlmostEqual(quadrilateral_iou(rect, nested), 24.0 / 60.0, places=6)

    # 17. Numerical stability (large coordinate offset)
    def test_17_numerical_stability_large_offset(self) -> None:
        off = 1_000_000.0
        a = [(off, off), (off + 10.0, off), (off + 10.0, off + 10.0), (off, off + 10.0)]
        b = [(off + 5.0, off), (off + 15.0, off), (off + 15.0, off + 10.0), (off + 5.0, off + 10.0)]
        self.assertAlmostEqual(quadrilateral_iou(a, b), 1.0 / 3.0, places=6)

    # 18. Invalid input error handling (never silently returns IoU = 0.0)
    def test_18_invalid_input_raises_structured_error(self) -> None:
        valid = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        bowtie = [(0.0, 0.0), (10.0, 10.0), (10.0, 0.0), (0.0, 10.0)]
        with self.assertRaises(ContractValidationError) as ctx:
            quadrilateral_iou(valid, bowtie)
        self.assertEqual(ctx.exception.errors[0].category, ErrorCategory.GEOMETRY)
        self.assertEqual(ctx.exception.errors[0].code, "QUAD_SELF_INTERSECTING")


if __name__ == "__main__":
    unittest.main()
