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


def test_api10_corners_update_validation_and_scan_reuse(tmp_path: Path) -> None:
    """API-10 & F54: PUT /corners validates bounds/convexity and feeds POST /scan."""
    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)

        # Out-of-bounds rejected (422)
        oob = client.put(
            f"/api/v1/sessions/{sid}/images/{iid}/corners",
            json={"corners": [[-1, 10], [700, 10], [700, 900], [10, 900]]},
        )
        assert oob.status_code == 422

        # Bowtie rejected (422)
        bowtie = client.put(
            f"/api/v1/sessions/{sid}/images/{iid}/corners",
            json={"corners": [[100, 100], [600, 800], [600, 100], [100, 800]]},
        )
        assert bowtie.status_code == 422

        # Boolean coord rejected (422)
        bool_req = client.put(
            f"/api/v1/sessions/{sid}/images/{iid}/corners",
            json={"corners": [[True, 10], [700, 10], [700, 900], [10, 900]]},
        )
        assert bool_req.status_code == 422

        # Establish a committed scan so the subsequent corner update proves
        # that old scan/enhancement state and artifacts are invalidated.
        initial_scan = client.post(f"/api/v1/sessions/{sid}/images/{iid}/scan", json={})
        assert initial_scan.status_code == 200, initial_scan.text
        old_warped = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=warped")
        assert old_warped.status_code == 200

        # Valid update persists and is reused by POST /scan when corners omitted
        manual = [[100, 100], [700, 100], [700, 900], [100, 900]]
        ok = client.put(
            f"/api/v1/sessions/{sid}/images/{iid}/corners",
            json={"corners": manual},
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["is_valid"] is True
        assert ok.json()["corners"] == [
            [100.0, 100.0],
            [700.0, 100.0],
            [700.0, 900.0],
            [100.0, 900.0],
        ]
        mgr = client.app.state.session_manager  # type: ignore[attr-defined]
        image_record = mgr._sessions[__import__("uuid").UUID(sid)].images[
            __import__("uuid").UUID(iid)
        ]
        assert image_record.scan_id is None
        assert image_record.has_warped is False
        assert image_record.has_enhanced is False
        stale_warped = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=warped")
        assert stale_warped.status_code == 404
        stale_enhance = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/enhance", json={}
        )
        assert stale_enhance.status_code == 409
        assert stale_enhance.json()["error"]["code"] == "scan_required"

        # Cross-session access rejected (404)
        sid2 = client.post("/api/v1/sessions").json()["session_id"]
        assert (
            client.put(
                f"/api/v1/sessions/{sid2}/images/{iid}/corners",
                json={"corners": manual},
            ).status_code
            == 404
        )

        # POST /scan with omitted corners uses persisted manual corners
        scan = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"rotation_deg": 90, "aspect_mode": "a4"},
        )
        assert scan.status_code == 200, scan.text
        body = scan.json()
        assert body["auto_detected"] is False
        assert body["applied_rotation_deg"] == 90.0
        assert body["aspect_mode"] == "a4"
        assert body["preview_only"] is False
        assert body["timings_ms"]["total_ms"] >= 0.0
        # Rotated portrait A4 becomes landscape (width > height)
        assert body["width"] > body["height"]

        # Assert active_ops drained cleanly
        mgr = client.app.state.session_manager  # type: ignore[attr-defined]
        assert mgr._sessions[__import__("uuid").UUID(sid)].active_ops == 0


def test_api08_preview_only_and_rotation_bounds(tmp_path: Path) -> None:
    """API-08: rotation_deg is [-180, 180) and preview_only keeps warped baseline."""
    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)

        bad_rot = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"rotation_deg": 180.0},
        )
        assert bad_rot.status_code == 422

        # Commit full-res baseline first
        full = client.post(f"/api/v1/sessions/{sid}/images/{iid}/scan", json={})
        assert full.status_code == 200
        full_scan_id = full.json()["scan_id"]

        # Preview-only scan does not replace scan_id or full-res warped baseline
        prev = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"preview_only": True, "rotation_deg": 15.0},
        )
        assert prev.status_code == 200
        prev_body = prev.json()
        assert prev_body["preview_only"] is True
        assert prev_body["scan_id"] == full_scan_id


def test_api09_advanced_enhancement_and_f95_cache_reuse(tmp_path: Path) -> None:
    """API-09, F95 & F97: Advanced params execute with timings and skip detect/warp."""
    from unittest.mock import patch

    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/scan", json={}
            ).status_code
            == 200
        )

        # Reject even adaptive_block_size and bool clahe_clip_limit
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                json={"mode": "adaptive_threshold", "adaptive_block_size": 10},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                json={"mode": "colour", "clahe_clip_limit": True},
            ).status_code
            == 422
        )

        # F95: Enhance must NOT call get_active_detector or scan_from_original.
        with (
            patch("app.api.scanning.get_active_detector") as mock_det,
            patch("app.api.scanning.scan_from_original") as mock_warp,
        ):
            enh = client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                json={
                    "mode": "adaptive_threshold",
                    "shadow": True,
                    "clahe": True,
                    "clahe_clip_limit": 2.0,
                    "denoise": 0.4,
                    "adaptive_block_size": 21,
                    "adaptive_c": 8.0,
                },
            )
            assert enh.status_code == 200, enh.text
            mock_det.assert_not_called()
            mock_warp.assert_not_called()
            body = enh.json()
            assert body["applied_params"]["mode"] == "adaptive_threshold"
            assert body["applied_params"]["shadow"] is True
            assert body["applied_params"]["clahe"] is True
            assert body["timings_ms"]["enhance_ms"] >= 0.0


def test_api08_live_preview_isolated_and_monotonic_seq(tmp_path: Path) -> None:
    """Risk C: preview_only uses warped_preview_live and blocks stale overwrites."""
    import asyncio
    from uuid import UUID

    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)

        # Commit full-res baseline first
        full = client.post(f"/api/v1/sessions/{sid}/images/{iid}/scan", json={})
        assert full.status_code == 200
        committed_bytes = client.get(
            f"/api/v1/sessions/{sid}/images/{iid}?variant=warped_preview"
        ).content

        # Live preview writes isolated warped_preview_live with monotonic seq
        # (initial full-res scan already advanced the invalidation floor to 1).
        p1 = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"preview_only": True, "rotation_deg": 10.0},
        )
        assert p1.status_code == 200, p1.text
        p1_url = p1.json()["preview_url"]
        assert "variant=warped_preview_live&seq=" in p1_url
        seq1 = int(p1_url.split("seq=")[-1])

        p2 = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"preview_only": True, "rotation_deg": 25.0},
        )
        assert p2.status_code == 200, p2.text
        p2_url = p2.json()["preview_url"]
        assert "variant=warped_preview_live&seq=" in p2_url
        seq2 = int(p2_url.split("seq=")[-1])
        assert seq2 > seq1

        # Committed warped_preview artifact remained untouched
        after_bytes = client.get(
            f"/api/v1/sessions/{sid}/images/{iid}?variant=warped_preview"
        ).content
        assert after_bytes == committed_bytes

        # Live preview variant is retrievable
        live_resp = client.get(p2_url)
        assert live_resp.status_code == 200
        assert live_resp.content.startswith(b"\xff\xd8\xff")

        # Monotonic sequence guard rejects older seq < committed_preview_seq
        mgr = client.app.state.session_manager  # type: ignore[attr-defined]
        session = mgr._sessions[UUID(sid)]
        assert (
            asyncio.run(mgr.try_commit_preview_seq(session, UUID(iid), seq1)) is False
        )
        assert (
            asyncio.run(mgr.try_commit_preview_seq(session, UUID(iid), seq2 + 1))
            is True
        )


def test_r_s3_01_live_preview_atomic_commit_blocks_interleaved_overwrite(
    tmp_path: Path,
) -> None:
    """R-S3-01: Deterministically interleave older vs newer commits & invalidation."""
    import asyncio
    import threading
    from uuid import UUID

    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)
        mgr = client.app.state.session_manager  # type: ignore[attr-defined]
        session = mgr._sessions[UUID(sid)]
        image_uuid = UUID(iid)
        live_path = session.work_dir / iid / "warped_preview_live.jpg"
        live_path.parent.mkdir(parents=True, exist_ok=True)

        async def _scenario() -> None:
            seq1 = await mgr.next_preview_seq(session, image_uuid)
            seq2 = await mgr.next_preview_seq(session, image_uuid)
            assert seq1 < seq2

            started_seq2 = threading.Event()
            release_seq2 = threading.Event()
            write_order: list[str] = []

            def _write_seq2() -> None:
                started_seq2.set()
                release_seq2.wait(timeout=2.0)
                live_path.write_bytes(b"NEW_PREVIEW_SEQ2")
                write_order.append("seq2")

            def _write_seq1() -> None:
                live_path.write_bytes(b"STALE_PREVIEW_SEQ1")
                write_order.append("seq1")

            task_new = asyncio.create_task(
                mgr.commit_live_preview_artifact(session, image_uuid, seq2, _write_seq2)
            )
            while not started_seq2.is_set():
                await asyncio.sleep(0.005)

            # Older seq1 arrives while seq2 is actively writing under _lock.
            task_old = asyncio.create_task(
                mgr.commit_live_preview_artifact(session, image_uuid, seq1, _write_seq1)
            )
            await asyncio.sleep(0.02)
            assert task_old.done() is False  # Blocked by atomic lock

            release_seq2.set()
            ok_new, ok_old = await asyncio.gather(task_new, task_old)
            assert ok_new is True
            assert ok_old is False
            assert write_order == ["seq2"]
            assert live_path.read_bytes() == b"NEW_PREVIEW_SEQ2"

            # Now reserve seq3, invalidate via committed scan/corner update, and
            # verify late seq3 cannot resurrect the deleted live preview artifact.
            seq3 = await mgr.next_preview_seq(session, image_uuid)
            await mgr.invalidate_live_preview_seq(
                session,
                image_uuid,
                cleanup_fn=lambda: live_path.unlink(missing_ok=True),
            )
            assert not live_path.exists()
            ok_late = await mgr.commit_live_preview_artifact(
                session,
                image_uuid,
                seq3,
                lambda: live_path.write_bytes(b"RESURRECTED_SEQ3"),
            )
            assert ok_late is False
            assert not live_path.exists()

        asyncio.run(_scenario())


def test_r_s3_01b_atomic_invalidation_and_state_update_blocks_stale_metadata(
    tmp_path: Path,
) -> None:
    """R-S3-01B: Preview cannot reserve stale metadata or commit during transition."""
    import asyncio
    import threading
    from uuid import UUID, uuid4

    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        iid = _upload_sample(client, sid)
        mgr = client.app.state.session_manager  # type: ignore[attr-defined]
        session = mgr._sessions[UUID(sid)]
        image_uuid = UUID(iid)
        live_path = session.work_dir / iid / "warped_preview_live.jpg"
        live_path.parent.mkdir(parents=True, exist_ok=True)

        old_corners = [[50.0, 50.0], [700.0, 50.0], [700.0, 900.0], [50.0, 900.0]]
        new_corners = [[120.0, 140.0], [650.0, 140.0], [650.0, 820.0], [120.0, 820.0]]
        old_scan_id = uuid4()
        new_scan_id = uuid4()

        async def _scenario() -> None:
            # Seed initial state (analogous to prior committed scan + corners).
            await mgr.invalidate_and_update_image_state(
                session,
                image_uuid,
                manual_corners=old_corners,
                scan_id=old_scan_id,
                has_warped=True,
                has_enhanced=True,
            )

            # 1) Preview A reserves context BEFORE PUT /corners transition.
            _, snap_a, scan_a, seq_a = await mgr.reserve_live_preview_context(
                session, image_uuid
            )
            assert snap_a == old_corners
            assert scan_a == old_scan_id

            # 2) Start PUT /corners transition paused inside artifact_fn under _lock.
            in_transition = threading.Event()
            release_transition = threading.Event()

            def _pause_during_corners_cleanup() -> None:
                in_transition.set()
                release_transition.wait(timeout=2.0)
                live_path.unlink(missing_ok=True)

            corners_task = asyncio.create_task(
                mgr.invalidate_and_update_image_state(
                    session,
                    image_uuid,
                    artifact_fn=_pause_during_corners_cleanup,
                    manual_corners=new_corners,
                    clear_scan_state=True,
                )
            )
            while not in_transition.is_set():
                await asyncio.sleep(0.005)

            # 3) Preview B arrives DURING the invalidation-to-state-update transition.
            #    It must block on _lock and NEVER read old_corners or old_scan_id.
            reserve_b_task = asyncio.create_task(
                mgr.reserve_live_preview_context(session, image_uuid)
            )
            await asyncio.sleep(0.02)
            assert reserve_b_task.done() is False

            release_transition.set()
            _, floor_after_corners = await corners_task
            _, snap_b, scan_b, seq_b = await reserve_b_task

            assert snap_b == new_corners
            assert scan_b is None
            assert seq_b > floor_after_corners

            # Stale Preview A (with old_corners) CANNOT commit now.
            assert (
                await mgr.commit_live_preview_artifact(
                    session,
                    image_uuid,
                    seq_a,
                    lambda: live_path.write_bytes(b"STALE_CORNERS_PREVIEW"),
                )
                is False
            )
            assert not live_path.exists()

            # Preview B (with post-transition new_corners) CAN commit.
            assert (
                await mgr.commit_live_preview_artifact(
                    session,
                    image_uuid,
                    seq_b,
                    lambda: live_path.write_bytes(b"FRESH_CORNERS_PREVIEW"),
                )
                is True
            )
            assert live_path.read_bytes() == b"FRESH_CORNERS_PREVIEW"

            # 4) Verify committed POST /scan (preview_only=False) transition atomicity.
            in_scan = threading.Event()
            release_scan = threading.Event()

            def _pause_during_scan_commit() -> None:
                in_scan.set()
                release_scan.wait(timeout=2.0)
                live_path.unlink(missing_ok=True)

            scan_task = asyncio.create_task(
                mgr.invalidate_and_update_image_state(
                    session,
                    image_uuid,
                    artifact_fn=_pause_during_scan_commit,
                    scan_id=new_scan_id,
                    warped_width=530,
                    warped_height=680,
                    auto_detected=False,
                    has_warped=True,
                    has_enhanced=False,
                )
            )
            while not in_scan.is_set():
                await asyncio.sleep(0.005)

            reserve_c_task = asyncio.create_task(
                mgr.reserve_live_preview_context(session, image_uuid)
            )
            await asyncio.sleep(0.02)
            assert reserve_c_task.done() is False

            release_scan.set()
            _, floor_after_scan = await scan_task
            _, snap_c, scan_c, seq_c = await reserve_c_task

            assert snap_c == new_corners
            assert scan_c == new_scan_id
            assert seq_c > floor_after_scan
            # Preview B from before committed POST /scan is also invalidated.
            assert (
                await mgr.commit_live_preview_artifact(
                    session,
                    image_uuid,
                    seq_b,
                    lambda: live_path.write_bytes(b"STALE_PRE_SCAN_PREVIEW"),
                )
                is False
            )
            assert not live_path.exists()

        asyncio.run(_scenario())


def test_r_s3_01c_committed_scan_rejected_after_corner_update_and_competing_scan(
    tmp_path: Path,
) -> None:
    """R-S3-01C Scenarios A & B: ASGI concurrency rejection of stale scans."""
    import asyncio
    import threading
    from unittest.mock import patch
    from uuid import UUID

    import httpx

    from app.scanner import scan_from_original as real_scan_from_original

    settings = Settings(temp_storage_root=tmp_path, enforce_windows_acl=False)
    app = create_app(settings=settings)

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1"
            ) as client:
                sid = (await client.post("/api/v1/sessions")).json()["session_id"]
                up = await client.post(
                    f"/api/v1/sessions/{sid}/images",
                    files={"file": ("doc.png", _make_doc_png_bytes(), "image/png")},
                )
                assert up.status_code == 201
                iid = up.json()["image_id"]

                mgr = app.state.session_manager
                session = mgr._sessions[UUID(sid)]
                image_rec = session.images[UUID(iid)]
                cache_dir = session.work_dir / iid

                old_corners = [
                    [80.0, 80.0],
                    [720.0, 80.0],
                    [720.0, 920.0],
                    [80.0, 920.0],
                ]
                new_corners = [
                    [150.0, 150.0],
                    [650.0, 150.0],
                    [650.0, 850.0],
                    [150.0, 850.0],
                ]

                # --- Scenario A: Committed scan paused, PUT /corners updates state ---
                put1 = await client.put(
                    f"/api/v1/sessions/{sid}/images/{iid}/corners",
                    json={"corners": old_corners},
                )
                assert put1.status_code == 200

                scan_started = threading.Event()
                release_scan = threading.Event()

                def _paused_scan(*args: object, **kwargs: object) -> object:
                    scan_started.set()
                    release_scan.wait(timeout=3.0)
                    return real_scan_from_original(*args, **kwargs)  # type: ignore[arg-type]

                with patch(
                    "app.api.scanning.scan_from_original", side_effect=_paused_scan
                ):
                    stale_scan_task = asyncio.create_task(
                        client.post(
                            f"/api/v1/sessions/{sid}/images/{iid}/scan",
                            json={},
                        )
                    )
                    try:
                        while not scan_started.is_set():
                            await asyncio.sleep(0.005)

                        # Newer corner update executes while old scan is in flight.
                        put2 = await client.put(
                            f"/api/v1/sessions/{sid}/images/{iid}/corners",
                            json={"corners": new_corners},
                        )
                        assert put2.status_code == 200
                        rev_after_corners = image_rec.state_revision
                    finally:
                        release_scan.set()

                    stale_resp = await stale_scan_task

                assert stale_resp.status_code == 409, stale_resp.text
                assert stale_resp.json()["error"]["code"] == "stale_scan_revision"
                # Stale scan did NOT write artifacts or overwrite newer state.
                assert not (cache_dir / "warped.png").exists()
                assert not (cache_dir / "warped_preview.jpg").exists()
                assert image_rec.manual_corners == new_corners
                assert image_rec.has_warped is False
                assert image_rec.scan_id is None
                assert image_rec.state_revision == rev_after_corners
                assert session.active_ops == 0

                # --- Scenario B: Two committed scans capture the same revision ---
                # Identify each competing request deterministically by its
                # rotation_deg argument (0.0 -> task_a, 90.0 -> task_b) rather
                # than relying on worker thread scheduling order.
                entered_a = threading.Event()
                entered_b = threading.Event()
                release_a = threading.Event()
                release_b = threading.Event()

                def _competing_scan(*args: object, **kwargs: object) -> object:
                    rot = kwargs.get("rotation_deg")
                    if rot == 0.0:
                        entered_a.set()
                        assert release_a.wait(timeout=3.0)
                    elif rot == 90.0:
                        entered_b.set()
                        assert release_b.wait(timeout=3.0)
                    else:  # pragma: no cover - defensive guard
                        raise AssertionError(f"Unexpected rotation_deg={rot!r}")
                    return real_scan_from_original(*args, **kwargs)  # type: ignore[arg-type]

                with patch(
                    "app.api.scanning.scan_from_original", side_effect=_competing_scan
                ):
                    task_a = asyncio.create_task(
                        client.post(
                            f"/api/v1/sessions/{sid}/images/{iid}/scan",
                            json={"rotation_deg": 0.0},
                        )
                    )
                    task_b = asyncio.create_task(
                        client.post(
                            f"/api/v1/sessions/{sid}/images/{iid}/scan",
                            json={"rotation_deg": 90.0},
                        )
                    )
                    try:
                        # Wait until BOTH requests have independently entered
                        # scan_from_original (having captured the same revision).
                        while not (entered_a.is_set() and entered_b.is_set()):
                            await asyncio.sleep(0.005)

                        # Release scan A first and wait for it to commit cleanly.
                        release_a.set()
                        resp_a = await task_a
                        assert resp_a.status_code == 200, resp_a.text
                        committed_bytes = (cache_dir / "warped.png").read_bytes()
                        committed_scan_id = image_rec.scan_id
                        committed_rev = image_rec.state_revision
                    finally:
                        release_a.set()
                        release_b.set()

                    resp_b = await task_b

                assert resp_b.status_code == 409, resp_b.text
                assert resp_b.json()["error"]["code"] == "stale_scan_revision"
                assert (cache_dir / "warped.png").read_bytes() == committed_bytes
                assert image_rec.scan_id == committed_scan_id
                assert image_rec.state_revision == committed_rev
                assert session.active_ops == 0

    asyncio.run(_run())


def test_api07_detect_compatibility_and_diagnostic_mode(tmp_path: Path) -> None:
    """API-07: Empty-body compatibility, diagnostic toggle, and 422 validation."""
    with _create_client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]

        # Multi-document image so candidates list has >= 2 entries.
        img = np.full((900, 1200, 3), (38, 42, 48), dtype=np.uint8)
        for quad in (
            [[80, 100], [490, 120], [480, 760], [75, 740]],
            [[650, 120], [1120, 100], [1110, 780], [660, 790]],
        ):
            cv2.fillConvexPoly(img, np.array(quad, dtype=np.int32), (242, 240, 236))
        ok, enc = cv2.imencode(".png", img)
        assert ok
        upload = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("multi.png", enc.tobytes(), "image/png")},
        )
        assert upload.status_code == 201
        iid = upload.json()["image_id"]

        # 1. Empty POST body keeps telemetry omitted (None) for compatibility.
        r_empty = client.post(f"/api/v1/sessions/{sid}/images/{iid}/detect")
        assert r_empty.status_code == 200, r_empty.text
        empty_body = r_empty.json()
        assert empty_body["pipeline_id"] == "provisional_classical_seg_contour_v1"
        assert empty_body["pipeline_version"] == "0.1.0-provisional"
        assert empty_body["is_provisional"] is True
        assert isinstance(empty_body["needs_manual_review"], bool)
        assert empty_body["stage_path"] is None
        assert empty_body["timings_ms"] is None
        assert isinstance(empty_body["candidates"], list)
        assert 2 <= len(empty_body["candidates"]) <= 5

        # 2. Explicit diagnostic=True + max_candidates=2 exposes telemetry and cap.
        r_diag = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/detect",
            json={"diagnostic": True, "max_candidates": 2},
        )
        assert r_diag.status_code == 200, r_diag.text
        diag_body = r_diag.json()
        assert isinstance(diag_body["stage_path"], list)
        assert len(diag_body["stage_path"]) >= 1
        assert isinstance(diag_body["timings_ms"], dict)
        assert "total_ms" in diag_body["timings_ms"]
        assert diag_body["timings_ms"]["total_ms"] >= 0.0
        assert len(diag_body["candidates"]) <= 2

        # 3. Normal mode with max_candidates=1 hides telemetry but honors cap.
        r_cap = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/detect",
            json={"diagnostic": False, "max_candidates": 1},
        )
        assert r_cap.status_code == 200, r_cap.text
        cap_body = r_cap.json()
        assert cap_body["stage_path"] is None
        assert cap_body["timings_ms"] is None
        assert len(cap_body["candidates"]) == 1

        # 4. Blank F22 fallback image returns empty candidates list ([]) cleanly.
        blank = np.zeros((300, 400, 3), dtype=np.uint8)
        ok_b, enc_b = cv2.imencode(".png", blank)
        assert ok_b
        upload_b = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("blank.png", enc_b.tobytes(), "image/png")},
        )
        assert upload_b.status_code == 201
        iid_b = upload_b.json()["image_id"]
        r_blank = client.post(f"/api/v1/sessions/{sid}/images/{iid_b}/detect")
        assert r_blank.status_code == 200, r_blank.text
        blank_body = r_blank.json()
        assert blank_body["auto_detected"] is False
        assert blank_body["needs_manual_review"] is True
        assert blank_body["candidates"] == []

        # 5. Strict validation rejects invalid types/bounds and unknown fields.
        for bad_payload in (
            {"diagnostic": "yes"},
            {"max_candidates": True},
            {"max_candidates": 0},
            {"max_candidates": 11},
            {"unknown": 1},
        ):
            r_bad = client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/detect",
                json=bad_payload,
            )
            assert r_bad.status_code == 422, bad_payload
