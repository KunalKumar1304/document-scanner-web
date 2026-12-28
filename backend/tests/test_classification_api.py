"""API integration tests for SRS v1.3 API-12 (POST .../classify, F117–F122)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.classification import DOCUMENT_CLASSES
from app.core.config import Settings
from app.main import create_app


def _make_invoice_png() -> bytes:
    img = np.full((840, 600, 3), 245, dtype=np.uint8)
    x_cols = [45, 290, 365, 455, 555]
    y_rows = [180, 220, 275, 330, 385, 440, 495, 550]
    for y in y_rows:
        cv2.line(img, (x_cols[0], y), (x_cols[-1], y), (35, 35, 35), 2)
    for x in x_cols:
        cv2.line(img, (x, y_rows[0]), (x, y_rows[-1]), (35, 35, 35), 2)
    for y in y_rows[1:-1]:
        cv2.rectangle(img, (62, y + 18), (240, y + 28), (35, 35, 35), -1)
        cv2.rectangle(img, (478, y + 18), (540, y + 28), (30, 30, 30), -1)
    for y in (635, 675, 720):
        cv2.rectangle(img, (355, y), (435, y + 10), (35, 35, 35), -1)
        cv2.rectangle(img, (478, y), (540, y + 12), (25, 25, 25), -1)
    ok, enc = cv2.imencode(".png", img)
    assert ok
    return enc.tobytes()


def _client(tmp_path: Path, *, raise_server_exceptions: bool = True) -> TestClient:
    settings = Settings(temp_storage_root=tmp_path, enforce_windows_acl=False)
    return TestClient(
        create_app(settings=settings),
        base_url="http://127.0.0.1",
        raise_server_exceptions=raise_server_exceptions,
    )


def _session_dir_snapshot(root: Path, session_id: str) -> dict[str, str]:
    sdir = root / session_id
    out: dict[str, str] = {}
    if sdir.exists():
        for p in sorted(sdir.rglob("*")):
            if p.is_file():
                out[p.relative_to(sdir).as_posix()] = hashlib.sha256(
                    p.read_bytes()
                ).hexdigest()
    return out


def test_classify_api_standalone_and_warped_non_mutation_and_determinism(
    tmp_path: Path,
) -> None:
    with _client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        up = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("invoice.png", _make_invoice_png(), "image/png")},
        )
        assert up.status_code == 201, up.text
        iid = up.json()["image_id"]
        snap_before = _session_dir_snapshot(tmp_path, sid)

        # Standalone image works without boundary detection or scanning.
        r1 = client.post(f"/api/v1/sessions/{sid}/images/{iid}/classify", json={})
        r2 = client.post(f"/api/v1/sessions/{sid}/images/{iid}/classify")
        assert r1.status_code == 200, r1.text
        assert r2.status_code == 200, r2.text
        assert r1.json() == r2.json()
        assert _session_dir_snapshot(tmp_path, sid) == snap_before

        body = r1.json()
        assert body["label"] in DOCUMENT_CLASSES
        assert body["target"] == "original"
        assert body["confidence_kind"] == "heuristic_estimate"
        assert body["is_provisional"] is True
        assert body["is_calibrated"] is False
        assert body["calibration_status"] == "provisional_uncalibrated"
        assert set(body["all_scores"].keys()) == set(DOCUMENT_CLASSES)
        assert "probability" not in body
        assert "calibrated_probability" not in body
        assert 1 <= len(body["top_k"]) <= 3
        for cand in body["top_k"]:
            assert "probability" not in cand
            assert cand["evidence_summary"]

        # After scanning, classify prefers existing warped image and reports target.
        scan = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": [[20, 20], [580, 20], [580, 820], [20, 820]]},
        )
        assert scan.status_code == 200, scan.text
        warped_snap = _session_dir_snapshot(tmp_path, sid)

        rw = client.post(f"/api/v1/sessions/{sid}/images/{iid}/classify", json={})
        assert rw.status_code == 200, rw.text
        assert rw.json()["target"] == "warped"
        assert _session_dir_snapshot(tmp_path, sid) == warped_snap


def test_classify_api_rejects_ocr_cues_and_enforces_errors(
    tmp_path: Path, monkeypatch
) -> None:
    with _client(tmp_path, raise_server_exceptions=False) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        up = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("invoice.png", _make_invoice_png(), "image/png")},
        )
        iid = up.json()["image_id"]

        # Unsupported OCR request parameters rejected strictly with 422.
        for bad_body in (
            {"use_ocr_cues": True},
            {"use_ocr_cues": False},
            {"ocr": True},
            {"target": "original"},
        ):
            resp = client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/classify",
                json=bad_body,
            )
            assert resp.status_code == 422, (bad_body, resp.text)
            assert resp.json()["error"]["code"] == "validation_error"

        # Missing session, missing image, and cross-session access -> 404.
        assert (
            client.post(f"/api/v1/sessions/{uuid4()}/images/{iid}/classify").status_code
            == 404
        )
        assert (
            client.post(f"/api/v1/sessions/{sid}/images/{uuid4()}/classify").status_code
            == 404
        )
        sid2 = client.post("/api/v1/sessions").json()["session_id"]
        assert (
            client.post(f"/api/v1/sessions/{sid2}/images/{iid}/classify").status_code
            == 404
        )

        # Safe 500 error envelope without leaking paths.
        import app.api.classification as cls_api

        def _boom(*_args, **_kwargs):
            raise RuntimeError("C:\\private\\ocr\\secret.png")

        monkeypatch.setattr(cls_api, "classify_document", _boom)
        err = client.post(f"/api/v1/sessions/{sid}/images/{iid}/classify")
        assert err.status_code == 500
        payload = err.json()
        assert payload["error"]["code"] == "internal_error"
        assert "secret" not in str(payload).lower()
        assert "C:\\" not in str(payload)
