"""API integration tests for SRS v1.3 API-11 (POST .../quality, F111–F116)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _make_doc_png() -> bytes:
    img = np.full((640, 480, 3), (35, 40, 45), dtype=np.uint8)
    quad = np.array([[60, 50], [420, 60], [430, 590], [50, 580]], dtype=np.int32)
    cv2.fillConvexPoly(img, quad, (235, 235, 235))
    for y in range(110, 520, 32):
        cv2.line(img, (95, y), (385, y), (35, 35, 35), 3)
    ok, enc = cv2.imencode(".png", img)
    assert ok
    return enc.tobytes()


def _client(
    tmp_path: Path,
    *,
    raise_server_exceptions: bool = True,
    **overrides: object,
) -> TestClient:
    settings = Settings(
        temp_storage_root=tmp_path,
        enforce_windows_acl=False,
        **overrides,  # type: ignore[arg-type]
    )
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


def test_quality_api_original_and_warped_contracts_and_non_mutation(
    tmp_path: Path,
) -> None:
    with _client(tmp_path) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        up = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("doc.png", _make_doc_png(), "image/png")},
        )
        assert up.status_code == 201, up.text
        iid = up.json()["image_id"]

        # Warped requested before scan -> structured 422 (never substitutes original!).
        missing_warp = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/quality",
            json={"target": "warped"},
        )
        assert missing_warp.status_code == 422, missing_warp.text
        assert missing_warp.json()["error"]["code"] == "warped_image_unavailable"

        snap_before = _session_dir_snapshot(tmp_path, sid)

        # Original target succeeds and is deterministic & read-only.
        r1 = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/quality",
            json={"target": "original"},
        )
        r2 = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/quality",
            json={"target": "original"},
        )
        assert r1.status_code == 200, r1.text
        assert r2.status_code == 200, r2.text
        assert r1.json() == r2.json()
        assert _session_dir_snapshot(tmp_path, sid) == snap_before

        body = r1.json()
        assert body["target"] == "original"
        assert body["width"] == 480
        assert body["height"] == 640
        assert body["is_provisional"] is True
        assert body["is_calibrated"] is False
        assert body["calibration_status"] == "provisional_uncalibrated"
        assert set(body["sub_scores"].keys()) == {
            "blur",
            "brightness",
            "overexposure",
            "contrast",
        }
        assert body["tier"] in {"Excellent", "Good", "Fair", "Poor", "Indeterminate"}
        assert "algorithm_version" in body
        assert "scoring_config_version" in body
        assert "recommendations_version" in body
        for rec in body["recommendations"]:
            assert rec["evidence_keys"]
            if rec["suggested_action"] is not None:
                assert rec["suggested_action"]["action_id"]

        # Scan, then assess warped target without mutating warped bytes.
        scan = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": [[60, 50], [420, 60], [430, 590], [50, 580]]},
        )
        assert scan.status_code == 200, scan.text
        warped_snap = _session_dir_snapshot(tmp_path, sid)

        rw = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/quality",
            json={"target": "warped"},
        )
        assert rw.status_code == 200, rw.text
        assert rw.json()["target"] == "warped"
        assert rw.json()["width"] == scan.json()["width"]
        assert rw.json()["height"] == scan.json()["height"]
        assert _session_dir_snapshot(tmp_path, sid) == warped_snap


def test_quality_api_validation_not_found_and_safe_500(
    tmp_path: Path, monkeypatch
) -> None:
    with _client(tmp_path, raise_server_exceptions=False) as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        up = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("doc.png", _make_doc_png(), "image/png")},
        )
        iid = up.json()["image_id"]

        # Invalid target & unknown field rejected with 422.
        bad_target = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/quality",
            json={"target": "enhanced"},
        )
        assert bad_target.status_code == 422
        assert bad_target.json()["error"]["code"] == "validation_error"

        bad_extra = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/quality",
            json={"target": "original", "use_ocr_cues": True},
        )
        assert bad_extra.status_code == 422
        assert bad_extra.json()["error"]["code"] == "validation_error"

        # Missing session or image -> 404.
        assert (
            client.post(
                f"/api/v1/sessions/{uuid4()}/images/{iid}/quality",
                json={"target": "original"},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/{uuid4()}/quality",
                json={"target": "original"},
            ).status_code
            == 404
        )

        # Cross-session access -> 404.
        sid2 = client.post("/api/v1/sessions").json()["session_id"]
        assert (
            client.post(
                f"/api/v1/sessions/{sid2}/images/{iid}/quality",
                json={"target": "original"},
            ).status_code
            == 404
        )

        # Unexpected internal error does not leak absolute paths or details.
        import app.api.quality as quality_api

        def _boom(*_args, **_kwargs):
            raise RuntimeError("C:\\secret\\internal\\boom.png")

        monkeypatch.setattr(quality_api, "assess_document_quality", _boom)
        err = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/quality",
            json={"target": "original"},
        )
        assert err.status_code == 500
        payload = err.json()
        assert payload["error"]["code"] == "internal_error"
        assert "secret" not in str(payload).lower()
        assert "C:\\" not in str(payload)
