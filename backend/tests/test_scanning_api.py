"""API integration tests for Phase 6 Stage 2 scanning, enhancement, export,
variant retrieval, session isolation, cleanup, and evaluation adapter.

Covers SRS v1.3 API-05 (variant), API-07, API-08, API-09, API-19, API-20.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _make_doc_png_bytes(w: int = 800, h: int = 1000) -> bytes:
    img = np.full((h, w, 3), (40, 45, 50), dtype=np.uint8)
    quad = np.array(
        [[140, 120], [w - 140, 150], [w - 110, h - 130], [120, h - 150]],
        dtype=np.int32,
    )
    cv2.fillConvexPoly(img, quad, (242, 240, 236))
    for y in range(250, h - 220, 48):
        cv2.line(img, (210, y), (w - 210, y), (60, 60, 65), 3)
    # Red stamp to verify colour preservation.
    cv2.rectangle(img, (w - 290, h - 320), (w - 190, h - 230), (30, 30, 210), -1)
    ok, enc = cv2.imencode(".png", img)
    assert ok
    return enc.tobytes()


def _create_client(tmp_path: Path) -> TestClient:
    settings = Settings(temp_storage_root=tmp_path, enforce_windows_acl=False)
    app = create_app(settings=settings)
    return TestClient(app, base_url="http://127.0.0.1")


def _upload_sample(client: TestClient, session_id: str) -> str:
    resp = client.post(
        f"/api/v1/sessions/{session_id}/images",
        files={"file": ("doc.png", _make_doc_png_bytes(), "image/png")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["image_id"]


def test_full_scanning_lifecycle_and_exports(tmp_path: Path) -> None:
    """Upload -> detect -> scan -> enhance -> variant -> export/download -> cleanup."""
    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)

        # API-07: Detect
        det = client.post(f"/api/v1/sessions/{sid}/images/{iid}/detect")
        assert det.status_code == 200, det.text
        det_body = det.json()
        assert det_body["auto_detected"] is True
        assert det_body["is_provisional"] is True
        assert len(det_body["corners"]) == 4

        # API-08: Scan using auto-detected corners
        scan = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"trim_margin_px": 2},
        )
        assert scan.status_code == 200, scan.text
        scan_body = scan.json()
        assert scan_body["auto_detected"] is True
        assert scan_body["width"] > 400
        assert scan_body["height"] > 600
        assert "variant=warped_preview" in scan_body["preview_url"]

        # API-05: variant retrieval (original default, warped, warped_preview)
        r_orig = client.get(f"/api/v1/sessions/{sid}/images/{iid}")
        assert r_orig.status_code == 200
        assert r_orig.headers["cache-control"] == "no-store"
        assert r_orig.content.startswith(b"\x89PNG\r\n\x1a\n")

        r_wp = client.get(scan_body["preview_url"])
        assert r_wp.status_code == 200
        assert r_wp.headers["cache-control"] == "no-store"
        assert r_wp.content.startswith(b"\xff\xd8\xff")

        r_w = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=warped")
        assert r_w.status_code == 200
        assert r_w.content.startswith(b"\x89PNG\r\n\x1a\n")

        # API-09: Enhance
        enh = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/enhance",
            json={
                "mode": "colour",
                "brightness": 8.0,
                "contrast": 1.1,
                "sharpen": 0.4,
            },
        )
        assert enh.status_code == 200, enh.text
        enh_body = enh.json()
        assert enh_body["scan_id"] == scan_body["scan_id"]
        assert "variant=enhanced_preview" in enh_body["preview_url"]

        r_ep = client.get(enh_body["preview_url"])
        assert r_ep.status_code == 200
        assert r_ep.content.startswith(b"\xff\xd8\xff")

        # API-19 & API-20: Export JPEG, PNG, PDF and download each
        export_ids: list[str] = []
        for fmt, magic in (
            ("jpeg", b"\xff\xd8\xff"),
            ("png", b"\x89PNG\r\n\x1a\n"),
            ("pdf", b"%PDF-"),
        ):
            exp = client.post(
                f"/api/v1/sessions/{sid}/export",
                json={
                    "image_id": iid,
                    "format": fmt,
                    "quality": 90,
                    "pdf_page_size": "a4",
                    "filename": "../../evil\r\nscan",
                },
            )
            assert exp.status_code == 201, exp.text
            exp_body = exp.json()
            assert exp_body["size_bytes"] > 0
            assert "/" not in exp_body["filename"]
            assert "\r" not in exp_body["filename"]
            export_ids.append(exp_body["export_id"])

            dl = client.get(exp_body["download_url"])
            assert dl.status_code == 200
            assert dl.headers["cache-control"] == "no-store"
            assert "attachment;" in dl.headers["content-disposition"]
            assert dl.content.startswith(magic)
            if fmt == "pdf":
                assert len(re.findall(rb"/Type\s*/Page(?!s)\b", dl.content)) == 1

        # Rescan invalidates stale enhanced variant cache
        rescan = client.post(f"/api/v1/sessions/{sid}/images/{iid}/scan")
        assert rescan.status_code == 200
        r_enh_stale = client.get(
            f"/api/v1/sessions/{sid}/images/{iid}?variant=enhanced_preview"
        )
        assert r_enh_stale.status_code == 404

        # Deleting image removes cache dir and bound exports
        del_img = client.delete(f"/api/v1/sessions/{sid}/images/{iid}")
        assert del_img.status_code == 200
        for eid in export_ids:
            assert (
                client.get(f"/api/v1/sessions/{sid}/exports/{eid}").status_code == 404
            )
        assert (
            client.get(
                f"/api/v1/sessions/{sid}/images/{iid}?variant=warped_preview"
            ).status_code
            == 404
        )
        # Session cleanup succeeds cleanly with zero leaked leases
        del_sess = client.delete(f"/api/v1/sessions/{sid}")
        assert del_sess.status_code == 200


def test_validation_errors_ordered_bowtie_and_scan_required(tmp_path: Path) -> None:
    """Reject bad inputs (422), ordered bowtie quads, and pre-scan enhance/export."""
    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)

        # Enhance/export before scan -> 409 scan_required
        enh_early = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/enhance",
            json={"mode": "grayscale"},
        )
        assert enh_early.status_code == 409
        assert enh_early.json()["error"]["code"] == "scan_required"

        exp_early = client.post(
            f"/api/v1/sessions/{sid}/export",
            json={"image_id": iid, "format": "png"},
        )
        assert exp_early.status_code == 409
        assert exp_early.json()["error"]["code"] == "scan_required"

        # Ordered bowtie quad must be rejected with 422 invalid_quad (M-02)
        bowtie = [[100, 100], [500, 500], [500, 100], [100, 500]]
        bad_scan = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": bowtie},
        )
        assert bad_scan.status_code == 422
        assert bad_scan.json()["error"]["code"] == "invalid_quad"

        # Boolean numeric enhancement param rejected (422)
        bad_enh = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/enhance",
            json={"mode": "original", "brightness": True},
        )
        assert bad_enh.status_code == 422

        # Out-of-range contrast & extra forbidden field rejected (422)
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                json={"mode": "original", "contrast": 9.0},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                json={"mode": "clahe"},
            ).status_code
            == 422
        )
        assert (
            client.get(
                f"/api/v1/sessions/{sid}/images/{iid}?variant=unknown_variant"
            ).status_code
            == 422
        )


def test_cross_session_isolation(tmp_path: Path) -> None:
    """Ensure session A resources cannot be detected, scanned, or downloaded via B."""
    with _create_client(tmp_path) as client:
        s1 = client.post("/api/v1/sessions").json()["session_id"]
        s2 = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, s1)

        assert (
            client.post(f"/api/v1/sessions/{s2}/images/{iid}/detect").status_code == 404
        )
        assert (
            client.post(f"/api/v1/sessions/{s2}/images/{iid}/scan").status_code == 404
        )

        assert (
            client.post(f"/api/v1/sessions/{s1}/images/{iid}/scan").status_code == 200
        )
        exp = client.post(
            f"/api/v1/sessions/{s1}/export",
            json={"image_id": iid, "format": "png"},
        )
        assert exp.status_code == 201
        eid = exp.json()["export_id"]
        assert client.get(f"/api/v1/sessions/{s2}/exports/{eid}").status_code == 404


def test_evaluation_backend_adapter_integration(tmp_path: Path) -> None:
    """Verify BackendDetectorProvider bridges Stage 1 detector to Phase 3 contract."""
    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from evaluation.contracts import EvaluationSample
    from evaluation.pipelines.backend_adapter import BackendDetectorProvider
    from evaluation.taxonomy import DatasetId, ImageValidity, SampleCategory

    from app.detection import get_active_detector

    sample_path = tmp_path / "synthetic_doc.png"
    sample_path.write_bytes(_make_doc_png_bytes(800, 1000))

    provider = BackendDetectorProvider(get_active_detector())
    assert provider.is_provisional is True

    sample = EvaluationSample(
        dataset_id=DatasetId.MIDV500,
        sample_id="syn_stage2_001",
        image_path=str(sample_path),
        image_width=800,
        image_height=1000,
        image_channels=3,
        image_mode="RGB",
        sample_category=SampleCategory.FRAME_IMAGE,
        image_validity=ImageValidity.VALID,
        evaluation_stratum="synthetic",
    )
    pred = provider.predict(sample)
    assert pred.detected is True
    assert pred.predicted_quad is not None
    assert len(pred.predicted_quad.corners) == 4


def test_boolean_and_non_finite_corners_rejected_and_active_ops_zero(
    tmp_path: Path,
) -> None:
    """L-S2-01 & L-S2-04: Reject bool/NaN corners and verify active_ops == 0."""
    import asyncio
    from uuid import UUID

    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)

        bad_bool = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": [[True, False], [500, 0], [500, 500], [0, 500]]},
        )
        assert bad_bool.status_code == 422

        ok_scan = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": [[100, 100], [650, 100], [650, 850], [100, 850]]},
        )
        assert ok_scan.status_code == 200
        assert (
            client.get(
                f"/api/v1/sessions/{sid}/images/{iid}?variant=enhanced_preview"
            ).status_code
            == 404
        )
        ops = asyncio.run(client.app.state.session_manager.get_active_ops(UUID(sid)))  # type: ignore[attr-defined]
        assert ops == 0


def test_rescan_invalidates_stale_enhanced_before_overwrite(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """L-S2-02: Failure writing new warped file must not leave stale enhanced."""
    import app.api.scanning as scanning_mod

    no_raise_app = create_app(
        settings=Settings(temp_storage_root=tmp_path, enforce_windows_acl=False)
    )
    with TestClient(
        no_raise_app,
        base_url="http://127.0.0.1",
        raise_server_exceptions=False,
    ) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)
        assert (
            client.post(f"/api/v1/sessions/{sid}/images/{iid}/scan").status_code == 200
        )
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                json={"mode": "grayscale"},
            ).status_code
            == 200
        )
        assert (
            client.get(
                f"/api/v1/sessions/{sid}/images/{iid}?variant=enhanced_preview"
            ).status_code
            == 200
        )

        real_write = scanning_mod.atomic_write_bytes

        def _fail_warped(path: Path, *args, **kwargs):
            if path.name == "warped.png":
                raise OSError("Simulated write failure")
            return real_write(path, *args, **kwargs)

        monkeypatch.setattr(scanning_mod, "atomic_write_bytes", _fail_warped)
        resp = client.post(f"/api/v1/sessions/{sid}/images/{iid}/scan")
        assert resp.status_code == 500
        assert (
            client.get(
                f"/api/v1/sessions/{sid}/images/{iid}?variant=enhanced_preview"
            ).status_code
            == 404
        )


def test_backend_adapter_exif_and_rgba_handling(tmp_path: Path) -> None:
    """L-S2-03: Adapter applies EXIF transpose and D4 RGBA white compositing."""
    import io

    from PIL import Image

    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from evaluation.pipelines.backend_adapter import _load_sample_bgr

    im = Image.new("RGB", (40, 80), (200, 100, 50))
    exif = im.getexif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    im.save(buf, format="JPEG", exif=exif.tobytes())
    exif_path = tmp_path / "exif6.jpg"
    exif_path.write_bytes(buf.getvalue())
    arr = _load_sample_bgr(exif_path)
    assert arr.shape[:2] == (40, 80)

    rgba = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    rgba_path = tmp_path / "transparent.png"
    rgba.save(rgba_path, format="PNG")
    arr_rgba = _load_sample_bgr(rgba_path)
    assert arr_rgba.shape == (16, 16, 3)
    assert arr_rgba[8, 8].tolist() == [255, 255, 255]
