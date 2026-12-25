"""Stage 4 deterministic synthetic tests for evaluation/adapters (20 required categories).

Uses tiny synthetic fixtures under `evaluation/tests/fixtures/` ONLY.
Zero external datasets are accessed or modified.
"""

from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from evaluation.adapters import (
    MendeleyAdapter,
    Midv500Adapter,
    build_manifest,
    exif_corrected_dimensions,
    normalize_quad_annotation,
    transform_corners_exif,
    transform_point_exif,
)
from evaluation.contracts import ContractValidationError
from evaluation.taxonomy import (
    AnnotationCoordinateSpace,
    AnnotationValidity,
    DatasetId,
    Midv500PopulationScope,
    Midv500Stratum,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
MIDV_FIXTURE = FIXTURES_DIR / "midv500"
MENDELEY_FIXTURE = FIXTURES_DIR / "mendeley"
MENDELEY_LEDGER = MENDELEY_FIXTURE / "ledger.json"


def _dir_snapshot(root: Path) -> dict[str, tuple[int, str]]:
    snap: dict[str, tuple[int, str]] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            snap[p.relative_to(root).as_posix()] = (p.stat().st_size, digest)
    return snap


class TestStage4Adapters(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.midv_before = _dir_snapshot(MIDV_FIXTURE)
        cls.mendeley_before = _dir_snapshot(MENDELEY_FIXTURE)
        cls.midv_records = Midv500Adapter(MIDV_FIXTURE).load_records()
        cls.midv_by_id = {r.sample.sample_id: r for r in cls.midv_records}
        cls.men_records = MendeleyAdapter(MENDELEY_FIXTURE, MENDELEY_LEDGER).load_records()
        cls.men_by_id = {r.sample.sample_id: r for r in cls.men_records}

    # 1. MIDV-500 annotation parsing
    def test_01_midv500_annotation_parsing(self) -> None:
        rec = self.midv_by_id["midv500:01_syn_id:CA/CA01_01"]
        self.assertTrue(rec.included_in_evaluation)
        self.assertEqual(rec.ground_truth.annotation_validity, AnnotationValidity.VALID)
        self.assertEqual(rec.sample.image_width, 100)
        self.assertEqual(rec.sample.image_height, 200)
        self.assertEqual(rec.sample.image_channels, 3)
        self.assertEqual(rec.sample.image_mode, "RGB")
        self.assertEqual(rec.group_or_cluster_id, "01_syn_id:CA")
        self.assertEqual(
            rec.ground_truth.normalized_quad.corners,
            ((10.0, 20.0), (90.0, 20.0), (90.0, 180.0), (10.0, 180.0)),
        )

    # 2. MIDV-500 two-stratum classification (complete is population_scope, NOT stratum)
    def test_02_midv500_two_stratum_classification(self) -> None:
        inb = self.midv_by_id["midv500:01_syn_id:CA/CA01_01"]
        oob = self.midv_by_id["midv500:01_syn_id:CS/CS01_01"]
        self.assertEqual(inb.sample.evaluation_stratum, Midv500Stratum.IN_BOUNDS.value)
        self.assertEqual(inb.population_scope, Midv500PopulationScope.COMPLETE.value)
        self.assertEqual(oob.sample.evaluation_stratum, Midv500Stratum.OUT_OF_BOUNDS.value)
        self.assertEqual(oob.population_scope, Midv500PopulationScope.COMPLETE.value)
        self.assertTrue(oob.included_in_evaluation)

    # 3. MIDV-500 template exclusion
    def test_03_midv500_template_exclusion(self) -> None:
        tpl = self.midv_by_id["midv500:01_syn_id:__template__"]
        self.assertFalse(tpl.included_in_evaluation)
        self.assertEqual(tpl.exclusion_reason, "template_excluded")
        self.assertEqual(tpl.population_scope, Midv500PopulationScope.TEMPLATE_EXCLUDED.value)
        self.assertEqual(tpl.sample.image_mode, "RGBA")
        self.assertEqual(tpl.sample.image_channels, 4)

    # 4. MIDV-500 missing annotation handling
    def test_04_midv500_missing_annotation_handling(self) -> None:
        rec = self.midv_by_id["midv500:01_syn_id:CA/CA01_02"]
        self.assertFalse(rec.included_in_evaluation)
        self.assertEqual(rec.ground_truth.annotation_validity, AnnotationValidity.MISSING)
        self.assertEqual(rec.exclusion_reason, "missing_annotation")
        self.assertTrue(any(e.code == "MISSING_ANNOTATION" for e in rec.errors))

    # 5. Mendeley verified-pair parsing
    def test_05_mendeley_verified_pair_parsing(self) -> None:
        r1 = self.men_by_id["men_001"]
        r2 = self.men_by_id["men_002"]
        self.assertTrue(r1.included_in_evaluation)
        self.assertEqual(r1.sample.evaluation_stratum, "verified_individual")
        self.assertEqual(r1.group_or_cluster_id, "cluster_A")
        self.assertTrue(r2.included_in_evaluation)
        self.assertEqual(r2.sample.evaluation_stratum, "verified_stratum_inferred")
        self.assertEqual(r2.group_or_cluster_id, "cluster_B")
        # Orientation 6 raw (100, 80) -> corrected (80, 100)
        self.assertEqual((r2.sample.image_width, r2.sample.image_height), (80, 100))
        self.assertTrue(r2.sample.exif_applied)

    # 6. Mendeley quarantine exclusion
    def test_06_mendeley_quarantine_exclusion(self) -> None:
        rq = self.men_by_id["men_003"]
        self.assertFalse(rq.included_in_evaluation)
        self.assertEqual(rq.exclusion_reason, "quarantined_unresolved_space")
        self.assertEqual(rq.ground_truth.annotation_validity, AnnotationValidity.UNRESOLVED_SPACE)
        self.assertTrue(any(e.code == "AMBIGUOUS_COORDINATE_SPACE" for e in rq.errors))

    # 7. Mendeley invalid-geometry and visual-mismatch exclusion
    def test_07_mendeley_invalid_geometry_exclusion(self) -> None:
        ri = self.men_by_id["men_004"]
        rv = self.men_by_id["men_005"]
        self.assertFalse(ri.included_in_evaluation)
        self.assertEqual(ri.exclusion_reason, "excluded_invalid_geometry")
        self.assertEqual(ri.ground_truth.annotation_validity, AnnotationValidity.INVALID_GEOMETRY)
        self.assertFalse(rv.included_in_evaluation)
        self.assertEqual(rv.exclusion_reason, "excluded_visual_mismatch")

    # 8. EXIF orientation 1
    def test_08_exif_orientation_1(self) -> None:
        self.assertEqual(exif_corrected_dimensions(100, 80, 1), (100, 80))
        self.assertEqual(transform_point_exif(10.0, 20.0, 100.0, 80.0, 1), (10.0, 20.0))

    # 9. EXIF orientation 3 (180°)
    def test_09_exif_orientation_3(self) -> None:
        self.assertEqual(exif_corrected_dimensions(100, 80, 3), (100, 80))
        self.assertEqual(transform_point_exif(10.0, 20.0, 100.0, 80.0, 3), (90.0, 60.0))

    # 10. EXIF orientation 6 (90° CW)
    def test_10_exif_orientation_6(self) -> None:
        self.assertEqual(exif_corrected_dimensions(100, 80, 6), (80, 100))
        self.assertEqual(transform_point_exif(10.0, 20.0, 100.0, 80.0, 6), (60.0, 10.0))

    # 11. EXIF orientation 8 (270° CW)
    def test_11_exif_orientation_8(self) -> None:
        self.assertEqual(exif_corrected_dimensions(100, 80, 8), (80, 100))
        self.assertEqual(transform_point_exif(10.0, 20.0, 100.0, 80.0, 8), (20.0, 90.0))

    # 12. Double-EXIF correction prevention
    def test_12_double_exif_correction_prevented(self) -> None:
        pts = [(10.0, 20.0), (90.0, 20.0), (90.0, 60.0), (10.0, 60.0)]
        with self.assertRaises(ContractValidationError) as ctx:
            transform_corners_exif(pts, 100.0, 80.0, 6, already_applied=True)
        self.assertEqual(ctx.exception.errors[0].code, "DOUBLE_EXIF_CORRECTION_PREVENTED")

    # 13. Original coordinate preservation (no clamping on OOB!)
    def test_13_original_coordinate_preservation(self) -> None:
        oob = self.midv_by_id["midv500:01_syn_id:CS/CS01_01"]
        self.assertEqual(oob.ground_truth.raw_corners_original[0], (-15.0, 20.0))
        self.assertEqual(oob.ground_truth.normalized_quad.corners[0], (-15.0, 20.0))

        # Raw transformed Mendeley preserves original AND stores transformed
        rm = self.men_by_id["men_002"]
        self.assertEqual(rm.ground_truth.raw_corners_original[0], (10.0, 20.0))
        self.assertEqual(rm.ground_truth.normalized_quad.corners[0], (60.0, 10.0))

    # 14. Coordinate-space validation (ambiguous rejected, never guessed)
    def test_14_coordinate_space_validation(self) -> None:
        res = normalize_quad_annotation(
            [[0, 0], [10, 0], [10, 10], [0, 10]],
            coordinate_space=AnnotationCoordinateSpace.AMBIGUOUS_UNRESOLVED,
            raw_width=100,
            raw_height=100,
        )
        self.assertEqual(res.validity, AnnotationValidity.UNRESOLVED_SPACE)
        self.assertIsNone(res.normalized_quad)
        self.assertEqual(res.error.code, "AMBIGUOUS_COORDINATE_SPACE")

    # 15. Malformed annotation handling
    def test_15_malformed_annotation_handling(self) -> None:
        rec = self.midv_by_id["midv500:01_syn_id:CS/CS01_02"]
        self.assertFalse(rec.included_in_evaluation)
        self.assertEqual(rec.exclusion_reason, "malformed_annotation")
        self.assertTrue(any(e.code == "MALFORMED_ANNOTATION_JSON" for e in rec.errors))

    # 16. Duplicate sample detection in manifest builder
    def test_16_duplicate_sample_detection(self) -> None:
        dup_list = [self.midv_records[0], self.midv_records[0]]
        with self.assertRaises(ContractValidationError) as ctx:
            build_manifest(dup_list, dataset_id=DatasetId.MIDV500)
        self.assertEqual(ctx.exception.errors[0].code, "DUPLICATE_SAMPLE_ID")

    # 17. Missing image/annotation pair detection
    def test_17_missing_pair_detection_in_manifest(self) -> None:
        m = build_manifest(self.midv_records, dataset_id=DatasetId.MIDV500)
        self.assertEqual(m.missing_pair_count, 1)  # CA01_02 missing annotation
        self.assertEqual(m.included_count, 2)  # CA01_01 (in_bounds) + CS01_01 (out_of_bounds)
        self.assertEqual(m.excluded_count, 3)  # template + missing_ann + malformed_ann

    # 18. Deterministic manifest generation (order-independent SHA-256)
    def test_18_deterministic_manifest_generation(self) -> None:
        m1 = build_manifest(self.midv_records, dataset_id=DatasetId.MIDV500)
        m2 = build_manifest(list(reversed(self.midv_records)), dataset_id=DatasetId.MIDV500)
        self.assertEqual(m1.manifest_sha256, m2.manifest_sha256)
        self.assertEqual(m1.to_canonical_json(), m2.to_canonical_json())

    # 19. Structured error handling for unsupported EXIF orientation
    def test_19_structured_error_unsupported_exif(self) -> None:
        res = normalize_quad_annotation(
            [[10, 10], [50, 10], [50, 50], [10, 50]],
            coordinate_space=AnnotationCoordinateSpace.RAW_IMAGE_SPACE,
            raw_width=100,
            raw_height=100,
            exif_orientation=2,
        )
        self.assertEqual(res.validity, AnnotationValidity.INVALID_JSON_OR_SCHEMA)
        self.assertIsNotNone(res.error)
        self.assertEqual(res.error.code, "UNSUPPORTED_EXIF_ORIENTATION")

    # 20. Source dataset read-only protection (fixture bytes & hashes identical before/after)
    def test_20_source_fixture_readonly_protection(self) -> None:
        self.assertEqual(_dir_snapshot(MIDV_FIXTURE), self.midv_before)
        self.assertEqual(_dir_snapshot(MENDELEY_FIXTURE), self.mendeley_before)


if __name__ == "__main__":
    unittest.main()
