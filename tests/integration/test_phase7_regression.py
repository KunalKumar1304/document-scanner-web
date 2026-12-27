"""Phase 7 Stage 4 golden synthetic regression suite (SRS v1.3 F108).

Uses deterministic synthetic fixtures only. Zero real datasets accessed.
"""

from __future__ import annotations

import io
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_ROOT = _REPO_ROOT / "backend"
for _p in (str(_REPO_ROOT), str(_BACKEND_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.detection import (  # noqa: E402
    BaseDocumentDetector,
    get_active_detector,
    is_strictly_convex,
)
from app.enhancement import EnhancementParams, enhance_document  # noqa: E402
from app.export import export_document  # noqa: E402
from app.scanner import scan_from_original  # noqa: E402

from evaluation.contracts import (  # noqa: E402
    DetectionPrediction,
    DocumentQuad,
    EvaluationConfig,
    EvaluationSample,
)
from evaluation.pipelines import (  # noqa: E402
    PredictionProvider,
    run_evaluation_pipeline,
)
from evaluation.pipelines.backend_adapter import BackendDetectorProvider  # noqa: E402
from scripts.benchmark.stage_benchmark import (  # noqa: E402
    DEFAULT_PROVISIONAL_PIPELINE_ID,
    DEFAULT_PROVISIONAL_PIPELINE_VERSION,
    SYNTHETIC_FIXTURE_SPECS,
    evaluate_regression_tolerances,
    generate_synthetic_fixture_dataset,
    render_synthetic_fixture,
)


def _eval_config() -> EvaluationConfig:
    return EvaluationConfig(
        coordinate_convention="continuous_image_boundary",
        metric_spec_version="1.0",
        rgba_policy="opaque_drop_alpha_transparent_white_composite",
        timeout_seconds=10.0,
        warmup_runs=3,
        measurement_repetitions=5,
        algorithm_parameters={"suite": "phase7_golden_regression"},
    )


def test_golden_synthetic_detection_regression_and_gating(tmp_path: Path) -> None:
    """F108: Active provisional detector clears golden synthetic IoU/NCE tolerances."""
    records, manifest_sha256, _ = generate_synthetic_fixture_dataset(
        tmp_path / "fixtures", seed=42
    )
    detector = get_active_detector(working_max_dim=1024)
    assert detector.pipeline_id == DEFAULT_PROVISIONAL_PIPELINE_ID
    assert detector.pipeline_version == DEFAULT_PROVISIONAL_PIPELINE_VERSION
    assert detector.is_provisional is True

    provider = BackendDetectorProvider(detector)
    run_out = run_evaluation_pipeline(
        records,
        provider,
        _eval_config(),
        manifest_sha256=manifest_sha256,
    )
    metrics = evaluate_regression_tolerances(run_out, detector=detector)
    assert metrics.valid_gt_count == len(SYNTHETIC_FIXTURE_SPECS)
    assert metrics.detected_count == len(SYNTHETIC_FIXTURE_SPECS)
    assert metrics.mean_iou >= 0.90
    assert metrics.acc_at_0_85 == pytest.approx(1.0)
    assert metrics.mean_nce <= 0.03

    # Verify F96 conditional gating behavior on clean vs notched fixtures.
    clean_spec = SYNTHETIC_FIXTURE_SPECS[0]
    notched_spec = next(
        s for s in SYNTHETIC_FIXTURE_SPECS if s.scenario == "notched_irregular"
    )
    clean_res = detector.detect(render_synthetic_fixture(clean_spec, seed=42))
    notched_res = detector.detect(render_synthetic_fixture(notched_spec, seed=42))
    assert "lsd_line_refinement" not in clean_res.stage_path
    assert "lsd_line_refinement" in notched_res.stage_path


def test_regression_suite_catches_injected_degradation(tmp_path: Path) -> None:
    """F108: Intentionally degraded predictions trigger explicit AssertionError."""
    records, manifest_sha256, _ = generate_synthetic_fixture_dataset(
        tmp_path / "fixtures", seed=42
    )
    detector = get_active_detector(working_max_dim=1024)

    class _DegradedProvider(PredictionProvider):
        @property
        def pipeline_id(self) -> str:
            return detector.pipeline_id

        @property
        def pipeline_version(self) -> str:
            return detector.pipeline_version

        def predict(self, sample: EvaluationSample) -> DetectionPrediction:
            # Deliberately shrunk off-target box to drop IoU sharply below 0.85.
            bad_quad = DocumentQuad(
                corners=((10.0, 10.0), (140.0, 10.0), (140.0, 140.0), (10.0, 140.0))
            )
            return DetectionPrediction(
                sample_id=sample.sample_id,
                pipeline_id=self.pipeline_id,
                detected=True,
                predicted_quad=bad_quad,
                confidence=0.90,
            )

    degraded_out = run_evaluation_pipeline(
        records,
        _DegradedProvider(),
        _eval_config(),
        manifest_sha256=manifest_sha256,
    )
    with pytest.raises(AssertionError, match="Regression failure"):
        evaluate_regression_tolerances(degraded_out, detector=detector)

    class _LockedDetectorProxy(BaseDocumentDetector):
        @property
        def pipeline_id(self) -> str:
            return detector.pipeline_id

        @property
        def pipeline_version(self) -> str:
            return detector.pipeline_version

        @property
        def is_provisional(self) -> bool:
            return False

        def detect(self, image_bgr: np.ndarray):  # type: ignore[override]
            return detector.detect(image_bgr)

    with pytest.raises(AssertionError, match="is_provisional=True"):
        evaluate_regression_tolerances(degraded_out, detector=_LockedDetectorProxy())


def test_golden_geometry_rotation_aspect_and_deskew_regression() -> None:
    """F26/F27/F29/F52/F108: Lossless rotation, aspect ratio, and signed deskew."""
    # 1. Golden lossless orthogonal rotations (+90, -90, -180): dims & pixel identity.
    doc = np.full((600, 420, 3), 245, dtype=np.uint8)
    for y in range(100, 500, 36):
        cv2.line(doc, (60, y), (360, y), (45, 45, 50), 3)
    # Asymmetric marker to make rotation direction unambiguous.
    cv2.rectangle(doc, (30, 30), (110, 90), (20, 40, 210), -1)
    corners = [[0.0, 0.0], [419.0, 0.0], [419.0, 599.0], [0.0, 599.0]]
    unrot = scan_from_original(doc, corners, assume_ordered=True, rotation_deg=0.0)
    rot90 = scan_from_original(doc, corners, assume_ordered=True, rotation_deg=90.0)
    rot_m90 = scan_from_original(doc, corners, assume_ordered=True, rotation_deg=-90.0)
    rot180 = scan_from_original(doc, corners, assume_ordered=True, rotation_deg=-180.0)
    assert rot90.width == unrot.height
    assert rot90.height == unrot.width
    assert rot90.applied_rotation_deg == pytest.approx(90.0)
    assert np.array_equal(rot90.image, cv2.rotate(unrot.image, cv2.ROTATE_90_CLOCKWISE))
    assert np.array_equal(
        rot_m90.image, cv2.rotate(unrot.image, cv2.ROTATE_90_COUNTERCLOCKWISE)
    )
    assert np.array_equal(rot180.image, cv2.rotate(unrot.image, cv2.ROTATE_180))

    # 2. A4 (~1.414) and Letter (~1.294) on foreshortened portrait & landscape quads.
    canvas = np.full((1000, 1200, 3), 240, dtype=np.uint8)
    portrait_trap = [[280.0, 120.0], [640.0, 140.0], [720.0, 820.0], [200.0, 800.0]]
    landscape_trap = [[150.0, 240.0], [920.0, 200.0], [1000.0, 720.0], [100.0, 680.0]]
    for mode, expected_ratio in (("a4", 1.4142), ("letter", 1.2941)):
        w_port = scan_from_original(
            canvas, portrait_trap, assume_ordered=True, aspect_mode=mode
        )
        assert w_port.height > w_port.width
        p_ratio = float(w_port.height) / float(w_port.width)
        assert abs(p_ratio - expected_ratio) / expected_ratio <= 0.02

        w_land = scan_from_original(
            canvas, landscape_trap, assume_ordered=True, aspect_mode=mode
        )
        assert w_land.width > w_land.height
        l_ratio = float(w_land.width) / float(w_land.height)
        assert abs(l_ratio - expected_ratio) / expected_ratio <= 0.02

    # 3. F29 residual skew (+3.0 deg / -3.0 deg): check SIGNED correction angle!
    text_page = np.full((800, 620, 3), 248, dtype=np.uint8)
    for y in range(120, 680, 28):
        cv2.line(text_page, (80, y), (540, y), (35, 35, 40), 3)

    for true_skew in (3.0, -3.0):
        # OpenCV getRotationMatrix2D rotates CCW-positive, so +3.0 tilts text CCW;
        # clockwise-positive deskew correction must be +3.0 (same sign).
        mat = cv2.getRotationMatrix2D((310.0, 400.0), true_skew, 1.0)
        skewed = cv2.warpAffine(
            text_page,
            mat,
            (620, 800),
            flags=cv2.INTER_CUBIC,
            borderValue=(248, 248, 248),
        )
        res = scan_from_original(
            skewed,
            [[0.0, 0.0], [619.0, 0.0], [619.0, 799.0], [0.0, 799.0]],
            assume_ordered=True,
            auto_align=True,
        )
        assert abs(res.deskew_angle_deg - true_skew) <= 0.5

    # Blank sheet guard leaves angle untouched.
    blank = np.full((500, 400, 3), 245, dtype=np.uint8)
    blank_res = scan_from_original(
        blank,
        [[0.0, 0.0], [399.0, 0.0], [399.0, 499.0], [0.0, 499.0]],
        assume_ordered=True,
        auto_align=True,
    )
    assert blank_res.deskew_angle_deg == pytest.approx(0.0)


def test_golden_enhancement_and_export_regression() -> None:
    """F35/F39-F41/F44/F72-F74/F108: Shadowed adaptive binarization and exports."""
    shadow_spec = next(
        s for s in SYNTHETIC_FIXTURE_SPECS if s.scenario == "shadowed_page"
    )
    src = render_synthetic_fixture(shadow_spec, seed=42)
    detector = get_active_detector(working_max_dim=1024)
    det = detector.detect(src)
    assert is_strictly_convex(det.corners)

    warped = scan_from_original(src, det.to_corner_list(), assume_ordered=True).image

    # Adaptive + shadow + CLAHE + denoise yields crisp binary {0, 255} output.
    enhanced_bin = enhance_document(
        warped,
        EnhancementParams(
            mode="adaptive_threshold",
            shadow=True,
            clahe=True,
            clahe_clip_limit=2.0,
            denoise=0.3,
        ),
    )
    unique_vals = set(np.unique(enhanced_bin).tolist())
    assert unique_vals.issubset({0, 255})
    dark_ratio = float(np.mean(enhanced_bin == 0))
    assert 0.01 < dark_ratio < 0.35

    # Colour CLAHE preserves colour channel separation without collapsing to gray.
    colour_doc = warped.copy()
    cv2.rectangle(colour_doc, (40, 40), (140, 140), (20, 20, 220), -1)
    enhanced_col = enhance_document(
        colour_doc,
        EnhancementParams(mode="colour", clahe=True, shadow=True, denoise=0.25),
    )
    patch = enhanced_col[70:110, 70:110]
    assert float(np.mean(patch[:, :, 2])) > float(np.mean(patch[:, :, 0])) + 50.0

    # Exports produce valid headers, EXIF-free JPEG, and exact decoded dimensions.
    jpg = export_document(enhanced_col, fmt="jpeg", quality=90)
    png = export_document(enhanced_col, fmt="png")
    pdf = export_document(enhanced_col, fmt="pdf", pdf_page_size="a4", quality=90)
    assert jpg.data.startswith(b"\xff\xd8\xff")
    assert png.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert pdf.data.startswith(b"%PDF-")
    assert pdf.size_bytes > 1000
    assert math.isfinite(float(jpg.size_bytes + png.size_bytes + pdf.size_bytes))

    expected_size = (enhanced_col.shape[1], enhanced_col.shape[0])
    with Image.open(io.BytesIO(jpg.data)) as pil_jpg:
        assert pil_jpg.size == expected_size
        assert len(pil_jpg.getexif()) == 0
        assert not pil_jpg.info.get("exif")
    with Image.open(io.BytesIO(png.data)) as pil_png:
        assert pil_png.size == expected_size
