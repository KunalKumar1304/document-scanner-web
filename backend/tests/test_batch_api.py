"""Tests for Phase 8 Stage 2: BatchService, API-15–17, CompletionToken, Shutdown."""

from __future__ import annotations

import asyncio
import io
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from app.api.scanning import SingleImagePipelineResult
from app.api.scanning import process_single_image_pipeline as real_pipeline
from app.api.sessions import CallableCompletionToken, _run_thread_holding_lease
from app.core.config import Settings
from app.main import create_app
from app.models.schemas import JobScope, JobStatus
from app.scanner.homography import HomographyError
from app.services.session_manager import SessionManager


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        temp_storage_root=tmp_path / "storage",
        enforce_windows_acl=False,
        **overrides,  # type: ignore[arg-type]
    )


def _make_doc_png(
    width: int = 600,
    height: int = 440,
    *,
    bg: tuple[int, int, int] = (30, 30, 30),
    page: tuple[int, int, int] = (245, 245, 245),
) -> bytes:
    canvas = np.full((height, width, 3), bg, dtype=np.uint8)
    mx, my = width // 8, height // 8
    cv2.rectangle(canvas, (mx, my), (width - mx, height - my), page, thickness=-1)
    cv2.rectangle(
        canvas, (mx + 30, my + 40), (width - mx - 30, my + 65), (25, 25, 25), -1
    )
    cv2.rectangle(
        canvas, (mx + 30, my + 95), (width - mx - 80, my + 120), (25, 25, 25), -1
    )
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    return buf.tobytes()


def _make_blank_png(width: int = 400, height: int = 300) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (180, 180, 180)).save(buf, format="PNG")
    return buf.getvalue()


def _create_session(client: TestClient, headers: dict[str, str] | None = None) -> str:
    r = client.post("/api/v1/sessions", headers=headers or {})
    assert r.status_code == 201, r.text
    return r.json()["session_id"]


def _upload_image(
    client: TestClient,
    sid: str,
    data: bytes | None = None,
    filename: str = "doc.png",
    headers: dict[str, str] | None = None,
) -> str:
    payload = data if data is not None else _make_doc_png()
    r = client.post(
        f"/api/v1/sessions/{sid}/images",
        files={"file": (filename, payload, "image/png")},
        headers=headers or {},
    )
    assert r.status_code == 201, r.text
    return r.json()["image_id"]


def _wait_for_batch_terminal(
    client: TestClient,
    sid: str,
    bid: str,
    *,
    timeout: float = 15.0,
    headers: dict[str, str] | None = None,
) -> dict:
    terminal = {"completed", "completed_with_errors", "failed", "cancelled"}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"/api/v1/sessions/{sid}/batches/{bid}", headers=headers or {})
        assert r.status_code == 200, r.text
        data = r.json()
        if data["status"] in terminal:
            return data
        time.sleep(0.02)
    raise AssertionError(f"Batch {bid} did not reach terminal state within {timeout}s")


def test_valid_multi_image_batch_add_to_pages_and_poll_no_touch(
    tmp_path: Path,
) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        ids = [_upload_image(client, sid, filename=f"p{i}.png") for i in range(3)]

        submit = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": ids, "add_to_pages": True},
        )
        assert submit.status_code == 202, submit.text
        bid = submit.json()["batch_id"]
        assert submit.json()["total_items"] == 3

        final = _wait_for_batch_terminal(client, sid, bid)
        assert final["status"] in {"completed", "completed_with_errors"}
        assert final["is_provisional"] is True
        assert final["progress"]["percent"] == 100.0
        assert final["progress"]["total_items"] == 3
        assert final["progress"]["queued_count"] == 0
        assert final["progress"]["processing_count"] == 0
        assert all(it["is_provisional"] is True for it in final["items"])

        # Polling API-16 must NOT extend session idle TTL (touch=False)
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        before_access = sess_rec.last_access_mono
        time.sleep(0.02)
        poll_one = client.get(f"/api/v1/sessions/{sid}/batches/{bid}")
        poll_list = client.get(f"/api/v1/sessions/{sid}/batches")
        assert poll_one.status_code == 200
        assert poll_list.status_code == 200
        assert poll_list.json()["total_batches"] == 1
        assert sess_rec.last_access_mono == before_access

        # All active_batch_id claims released & pages populated
        for iid in ids:
            assert sess_rec.images[uuid.UUID(iid)].active_batch_id is None
        pages = client.get(f"/api/v1/sessions/{sid}/pages").json()["pages"]
        assert [p["image_id"] for p in pages] == ids

        # Existing /jobs endpoint remains intact
        job_resp = client.get(f"/api/v1/sessions/{sid}/jobs/{final['job_id']}")
        assert job_resp.status_code == 200


def test_mixed_orientation_and_enhancement_preset_batch(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        land = _upload_image(client, sid, _make_doc_png(640, 420), "land.png")
        port = _upload_image(client, sid, _make_doc_png(420, 640), "port.png")

        r = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={
                "image_ids": [land, port],
                "scan_config": {
                    "trim_margin_px": 2,
                    "rotation_deg": 90.0,
                    "auto_align": False,
                    "aspect_mode": "a4",
                },
                "enhance_config": {
                    "mode": "colour",
                    "brightness": 5.0,
                    "contrast": 1.1,
                    "sharpen": 0.2,
                    "clahe": True,
                    "shadow": False,
                    "denoise": 0.0,
                },
                "preset_name": "Clean Colour",
                "add_to_pages": True,
            },
        )
        assert r.status_code == 202, r.text
        final = _wait_for_batch_terminal(client, sid, r.json()["batch_id"])
        assert final["preset_name"] == "Clean Colour"
        assert final["status"] == "completed"
        assert (
            final["progress"]["completed_count"]
            + final["progress"]["needs_review_count"]
            == 2
        )

        for iid in (land, port):
            enh = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=enhanced")
            thumb = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail")
            assert enh.status_code == 200
            assert thumb.status_code == 200


def test_nine_valid_and_one_corrupt_completed_with_errors(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        ids = [_upload_image(client, sid, filename=f"d{i}.png") for i in range(10)]
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        corrupt_id = ids[4]
        corrupt_file = (
            sess_rec.uploads_dir / sess_rec.images[uuid.UUID(corrupt_id)].filename
        )
        corrupt_file.write_bytes(b"not-a-valid-image-payload")

        r = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": ids, "add_to_pages": True},
        )
        assert r.status_code == 202
        final = _wait_for_batch_terminal(client, sid, r.json()["batch_id"])
        assert final["status"] == "completed_with_errors"
        assert final["progress"]["total_items"] == 10
        assert final["progress"]["failed_count"] == 1
        assert final["progress"]["retry_eligible_count"] == 1
        assert (
            final["progress"]["completed_count"]
            + final["progress"]["needs_review_count"]
            == 9
        )
        assert final["items"][4]["status"] == "failed"
        assert final["items"][4]["error_code"] == "decode_error"
        assert final["progress"]["percent"] == 100.0
        # Only 9 valid images appended to pages
        pages = client.get(f"/api/v1/sessions/{sid}/pages").json()["pages"]
        assert len(pages) == 9
        assert corrupt_id not in [p["image_id"] for p in pages]


def test_needs_review_classification_for_fallback_and_clipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        blank_id = _upload_image(client, sid, _make_blank_png(), "blank.png")
        clipped_id = _upload_image(client, sid, _make_doc_png(), "clipped.png")
        clean_id = _upload_image(client, sid, _make_doc_png(), "clean.png")

        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        clipped_name = sess_rec.images[uuid.UUID(clipped_id)].filename
        clean_name = sess_rec.images[uuid.UUID(clean_id)].filename

        def _fake_pipeline(
            src_path: Path, **kwargs: object
        ) -> SingleImagePipelineResult:
            res = real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]
            if src_path.name == clipped_name:
                return SingleImagePipelineResult(
                    **{**res.__dict__, "auto_detected": True, "is_clipped": True}
                )
            if src_path.name == clean_name:
                return SingleImagePipelineResult(
                    **{
                        **res.__dict__,
                        "auto_detected": True,
                        "is_clipped": False,
                        "needs_manual_review": False,
                    }
                )
            return res

        monkeypatch.setattr(
            "app.services.batch_service.process_single_image_pipeline", _fake_pipeline
        )

        r = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": [blank_id, clipped_id, clean_id]},
        )
        assert r.status_code == 202
        final = _wait_for_batch_terminal(client, sid, r.json()["batch_id"])
        assert final["status"] == "completed"
        by_id = {it["image_id"]: it for it in final["items"]}
        assert by_id[blank_id]["status"] == "needs_review"
        assert by_id[clipped_id]["status"] == "needs_review"
        assert by_id[clipped_id]["is_clipped"] is True
        assert by_id[clean_id]["status"] == "completed"
        assert final["progress"]["needs_review_count"] == 2
        assert final["progress"]["completed_count"] == 1


def test_cross_session_and_auth_ownership_rejection(tmp_path: Path) -> None:
    tok_a = "token-alice-stage2-0123456789abcdef"
    tok_b = "token-bob-stage2-0123456789abcdef"
    settings = _make_settings(
        tmp_path,
        deployment_mode="remote",
        auth_mode="bearer",
        allowed_hosts=("scanner.example.test",),
        allowed_origins=("https://scanner.example.test",),
        api_principal_tokens={
            "alice": SecretStr(tok_a),
            "bob": SecretStr(tok_b),
        },
    )
    app = create_app(settings)
    base = "https://scanner.example.test"
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}

    with TestClient(app, base_url=base) as client:
        sid_a = _create_session(client, headers=hdr_a)
        img_a = _upload_image(client, sid_a, headers=hdr_a)
        sid_b = _create_session(client, headers=hdr_b)
        img_b = _upload_image(client, sid_b, headers=hdr_b)

        sub_a = client.post(
            f"/api/v1/sessions/{sid_a}/batches",
            json={"image_ids": [img_a]},
            headers=hdr_a,
        )
        assert sub_a.status_code == 202
        bid_a = sub_a.json()["batch_id"]
        _wait_for_batch_terminal(client, sid_a, bid_a, headers=hdr_a)

        # Bob cannot read/cancel/retry Alice's batch
        assert (
            client.get(
                f"/api/v1/sessions/{sid_a}/batches/{bid_a}", headers=hdr_b
            ).status_code
            == 403
        )
        # Alice cannot submit Bob's image or read Bob's batch id under Alice's session
        assert (
            client.post(
                f"/api/v1/sessions/{sid_a}/batches",
                json={"image_ids": [img_b]},
                headers=hdr_a,
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/sessions/{sid_b}/batches/{bid_a}", headers=hdr_b
            ).status_code
            == 404
        )
        # Non-UUIDv4 rejected with 422
        assert (
            client.get(
                f"/api/v1/sessions/{sid_a}/batches/00000000-0000-1000-8000-000000000000",
                headers=hdr_a,
            ).status_code
            == 422
        )


def test_duplicate_submission_and_atomic_claim_race(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = threading.Event()
    release = threading.Event()

    def _gated(src_path: Path, **kwargs: object) -> SingleImagePipelineResult:
        entered.set()
        release.wait(timeout=5.0)
        return real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline", _gated
    )
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        i1 = _upload_image(client, sid)
        i2 = _upload_image(client, sid)

        # Duplicate image_ids within one request -> 422
        dup = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": [i1, i1]},
        )
        assert dup.status_code == 422
        assert dup.json()["error"]["code"] == "duplicate_batch_image"

        first = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": [i1]},
        )
        assert first.status_code == 202
        assert entered.wait(timeout=5.0)

        # Overlapping submission [i2, i1] must fail ALL-OR-NOTHING with 409 (i2 free!)
        overlap = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": [i2, i1]},
        )
        assert overlap.status_code == 409
        assert overlap.json()["error"]["code"] == "image_processing"
        assert i1 in overlap.json()["error"]["details"]["locked_image_ids"]
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        assert sess_rec.images[uuid.UUID(i2)].active_batch_id is None

        release.set()
        _wait_for_batch_terminal(client, sid, first.json()["batch_id"])


def test_batch_capacity_and_queue_saturation_429(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = threading.Event()
    release = threading.Event()

    def _gated(src_path: Path, **kwargs: object) -> SingleImagePipelineResult:
        entered.set()
        release.wait(timeout=5.0)
        return real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline", _gated
    )
    app = create_app(
        _make_settings(
            tmp_path,
            max_active_batches_per_session=2,
            worker_concurrency=1,
            worker_queue_max_size=1,
        )
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        s1 = _create_session(client)
        a1, a2, a3 = (_upload_image(client, s1) for _ in range(3))

        b1 = client.post(f"/api/v1/sessions/{s1}/batches", json={"image_ids": [a1]})
        assert b1.status_code == 202
        assert entered.wait(timeout=5.0)

        b2 = client.post(f"/api/v1/sessions/{s1}/batches", json={"image_ids": [a2]})
        assert b2.status_code == 202

        # 3rd active batch in same session -> 429 batch_capacity_exceeded
        b3 = client.post(f"/api/v1/sessions/{s1}/batches", json={"image_ids": [a3]})
        assert b3.status_code == 429
        assert b3.json()["error"]["code"] == "batch_capacity_exceeded"
        s1_rec = app.state.session_manager._sessions[uuid.UUID(s1)]
        assert s1_rec.images[uuid.UUID(a3)].active_batch_id is None

        # Queue is now full (max=1 held by b2); another session hits 429 job_queue_full
        s2 = _create_session(client)
        x1 = _upload_image(client, s2)
        bx = client.post(f"/api/v1/sessions/{s2}/batches", json={"image_ids": [x1]})
        assert bx.status_code == 429
        assert bx.json()["error"]["code"] == "job_queue_full"
        s2_rec = app.state.session_manager._sessions[uuid.UUID(s2)]
        assert s2_rec.images[uuid.UUID(x1)].active_batch_id is None

        release.set()
        _wait_for_batch_terminal(client, s1, b1.json()["batch_id"])
        _wait_for_batch_terminal(client, s1, b2.json()["batch_id"])


def test_cancel_queued_and_running_batch_with_ownership_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = threading.Event()
    release = threading.Event()

    def _gated(src_path: Path, **kwargs: object) -> SingleImagePipelineResult:
        entered.set()
        release.wait(timeout=5.0)
        return real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline", _gated
    )
    app = create_app(_make_settings(tmp_path, worker_concurrency=1))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        i1, i2, i3 = (_upload_image(client, sid) for _ in range(3))

        # b1 occupies the single worker; b2 stays queued.
        b1 = client.post(
            f"/api/v1/sessions/{sid}/batches", json={"image_ids": [i1, i2]}
        )
        assert b1.status_code == 202
        bid1 = b1.json()["batch_id"]
        assert entered.wait(timeout=5.0)

        b2 = client.post(f"/api/v1/sessions/{sid}/batches", json={"image_ids": [i3]})
        assert b2.status_code == 202
        bid2 = b2.json()["batch_id"]

        # Cancel queued b2 -> immediate cancelled & claim cleared
        c2 = client.post(f"/api/v1/sessions/{sid}/batches/{bid2}/cancel")
        assert c2.status_code == 200
        assert c2.json()["status"] == "cancelled"
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        assert sess_rec.images[uuid.UUID(i3)].active_batch_id is None
        # Double-cancel terminal -> 409
        dc2 = client.post(f"/api/v1/sessions/{sid}/batches/{bid2}/cancel")
        assert dc2.status_code == 409
        assert dc2.json()["error"]["code"] == "batch_already_terminal"

        # Cancel running b1 -> cancelling, ownership STILL HELD until callable exits!
        c1 = client.post(f"/api/v1/sessions/{sid}/batches/{bid1}/cancel")
        assert c1.status_code == 200
        assert c1.json()["status"] == "cancelling"
        assert sess_rec.images[uuid.UUID(i1)].active_batch_id == uuid.UUID(bid1)
        assert client.delete(f"/api/v1/sessions/{sid}/images/{i1}").status_code == 409

        # Release native callable -> i1 exits, i2 cancelled, b1 becomes cancelled
        release.set()
        final1 = _wait_for_batch_terminal(client, sid, bid1)
        assert final1["status"] == "cancelled"
        assert final1["items"][1]["status"] == "cancelled"
        assert sess_rec.images[uuid.UUID(i1)].active_batch_id is None
        assert sess_rec.images[uuid.UUID(i2)].active_batch_id is None
        assert sess_rec.active_ops == 0


def test_retry_failed_cancelled_only_and_rejections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        good_id = _upload_image(client, sid, _make_doc_png(), "good.png")
        bad_id = _upload_image(client, sid, _make_doc_png(), "bad.png")
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        bad_path = sess_rec.uploads_dir / sess_rec.images[uuid.UUID(bad_id)].filename
        orig_bytes = bad_path.read_bytes()
        bad_path.write_bytes(b"corrupt")

        # Gate retry-while-active check
        entered = threading.Event()
        release = threading.Event()

        def _gated(src_path: Path, **kwargs: object) -> SingleImagePipelineResult:
            if src_path.name == sess_rec.images[uuid.UUID(good_id)].filename:
                entered.set()
                release.wait(timeout=5.0)
            return real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(
            "app.services.batch_service.process_single_image_pipeline", _gated
        )
        r = client.post(
            f"/api/v1/sessions/{sid}/batches", json={"image_ids": [good_id, bad_id]}
        )
        assert r.status_code == 202
        bid = r.json()["batch_id"]
        assert entered.wait(timeout=5.0)

        # Retry while source batch is active -> 409 batch_not_terminal
        r_active = client.post(f"/api/v1/sessions/{sid}/batches/{bid}/retry")
        assert r_active.status_code == 409
        assert r_active.json()["error"]["code"] == "batch_not_terminal"

        release.set()
        final = _wait_for_batch_terminal(client, sid, bid)
        assert final["status"] == "completed_with_errors"

        # Explicit retry of completed item -> 422 invalid_retry_items
        r_bad_sub = client.post(
            f"/api/v1/sessions/{sid}/batches/{bid}/retry",
            json={"image_ids": [good_id]},
        )
        assert r_bad_sub.status_code == 422
        assert r_bad_sub.json()["error"]["code"] == "invalid_retry_items"

        # Restore bad_id image bytes and retry failed items only (default omitted list)
        bad_path.write_bytes(orig_bytes)
        r_retry = client.post(f"/api/v1/sessions/{sid}/batches/{bid}/retry")
        assert r_retry.status_code == 202
        retry_bid = r_retry.json()["batch_id"]
        assert r_retry.json()["total_items"] == 1
        assert r_retry.json()["retried_from_batch_id"] == bid
        retry_final = _wait_for_batch_terminal(client, sid, retry_bid)
        assert retry_final["status"] == "completed"
        assert retry_final["items"][0]["image_id"] == bad_id

        # Source batch stays unchanged
        src_after = client.get(f"/api/v1/sessions/{sid}/batches/{bid}").json()
        assert src_after["status"] == "completed_with_errors"
        assert src_after["progress"]["failed_count"] == 1

        # Retry on batch with zero failed/cancelled items -> 422 no_retryable_items
        r_none = client.post(f"/api/v1/sessions/{sid}/batches/{retry_bid}/retry")
        assert r_none.status_code == 422
        assert r_none.json()["error"]["code"] == "no_retryable_items"


def test_session_deletion_safely_drains_active_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = threading.Event()
    release = threading.Event()

    def _gated(src_path: Path, **kwargs: object) -> SingleImagePipelineResult:
        entered.set()
        release.wait(timeout=5.0)
        return real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline", _gated
    )
    app = create_app(_make_settings(tmp_path, session_cleanup_grace_seconds=5.0))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        i1 = _upload_image(client, sid)
        i2 = _upload_image(client, sid)
        sess_dir = app.state.session_manager.root_dir / sid

        sub = client.post(
            f"/api/v1/sessions/{sid}/batches", json={"image_ids": [i1, i2]}
        )
        assert sub.status_code == 202
        assert entered.wait(timeout=5.0)

        with ThreadPoolExecutor(max_workers=1) as pool:
            del_future = pool.submit(client.delete, f"/api/v1/sessions/{sid}")
            time.sleep(0.05)
            # Directory must still exist while native batch work runs.
            assert sess_dir.exists()
            release.set()
            del_resp = del_future.result(timeout=5.0)

        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True
        assert not sess_dir.exists()


def test_job_manager_timeout_retains_ownership_until_callable_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = threading.Event()
    release = threading.Event()

    def _blocked(src_path: Path, **kwargs: object) -> SingleImagePipelineResult:
        entered.set()
        release.wait(timeout=5.0)
        return real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline", _blocked
    )
    app = create_app(_make_settings(tmp_path))
    real_submit = app.state.job_manager.submit_job

    async def _short_timeout_submit(**kwargs: object) -> object:
        kwargs["timeout_seconds"] = 0.12
        return await real_submit(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(app.state.job_manager, "submit_job", _short_timeout_submit)

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        i1, i2 = _upload_image(client, sid), _upload_image(client, sid)
        sub = client.post(
            f"/api/v1/sessions/{sid}/batches", json={"image_ids": [i1, i2]}
        )
        assert sub.status_code == 202
        bid = sub.json()["batch_id"]
        jid = sub.json()["job_id"]
        assert entered.wait(timeout=5.0)

        # Wait until JobManager marks the job TIMED_OUT while callable is blocked
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            jr = client.get(f"/api/v1/sessions/{sid}/jobs/{jid}").json()
            if jr["status"] == JobStatus.TIMED_OUT.value:
                break
            time.sleep(0.02)
        assert jr["status"] == JobStatus.TIMED_OUT.value

        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        # Ownership of blocked item 0 MUST stay held; unstarted item 1 released!
        assert sess_rec.images[uuid.UUID(i1)].active_batch_id == uuid.UUID(bid)
        assert sess_rec.images[uuid.UUID(i2)].active_batch_id is None
        assert sess_rec.active_ops >= 1

        release.set()
        final = _wait_for_batch_terminal(client, sid, bid)
        assert final["status"] == "cancelled"
        assert sess_rec.images[uuid.UUID(i1)].active_batch_id is None
        assert sess_rec.active_ops == 0


def test_cancelling_asyncio_wrapper_does_not_release_active_ops_early(
    tmp_path: Path,
) -> None:
    async def _run() -> None:
        manager = SessionManager(_make_settings(tmp_path))
        sess = await manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        await manager.acquire_operation(sess.session_id, owner_subject="local")
        assert sess.active_ops == 1

        entered = threading.Event()
        release = threading.Event()
        token = CallableCompletionToken()
        detached: set[asyncio.Task[None]] = set()
        exited_hook = False

        async def _on_exit(_tok: CallableCompletionToken) -> None:
            nonlocal exited_hook
            assert _tok.exited.is_set()
            exited_hook = True

        def _blocking() -> str:
            entered.set()
            release.wait(timeout=5.0)
            return "done"

        caller = asyncio.create_task(
            _run_thread_holding_lease(
                _blocking,
                manager=manager,
                session_id=sess.session_id,
                detached_tasks=detached,
                on_lease_transferred=lambda: None,
                on_callable_exit=_on_exit,
                completion_token=token,
            )
        )
        await asyncio.to_thread(entered.wait, 2.0)
        assert token.started.is_set()
        assert not token.exited.is_set()

        # Cancel caller task -> transfers ownership to detached holder
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(caller, timeout=2.0)
        assert len(detached) == 1
        assert sess.active_ops == 1
        assert not exited_hook

        # Even cancelling the detached holder while callable runs MUST NOT release!
        holder = next(iter(detached))
        holder.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(holder, timeout=2.0)
        assert sess.active_ops == 1
        assert not token.exited.is_set()
        assert not exited_hook

        # Now release callable and confirm token.exited fires cleanly
        release.set()
        await asyncio.to_thread(token.exited.wait, 2.0)
        assert token.exited.is_set()
        await manager.release_operation(sess.session_id)
        assert sess.active_ops == 0
        await manager.cleanup_all()

    asyncio.run(_run())


def test_bounded_shutdown_records_incomplete_and_preserves_session_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = threading.Event()
    release = threading.Event()

    def _blocked(src_path: Path, **kwargs: object) -> SingleImagePipelineResult:
        entered.set()
        release.wait(timeout=5.0)
        return real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline", _blocked
    )
    app = create_app(_make_settings(tmp_path, worker_shutdown_grace_seconds=0.1))
    sid = ""
    sess_dir: Path | None = None
    try:
        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            sid = _create_session(client)
            i1 = _upload_image(client, sid)
            sess_dir = app.state.session_manager.root_dir / sid
            sub = client.post(
                f"/api/v1/sessions/{sid}/batches", json={"image_ids": [i1]}
            )
            assert sub.status_code == 202
            assert entered.wait(timeout=5.0)
            # Exit TestClient lifespan while native callable is STILL blocked!

        assert app.state.incomplete_shutdown is True
        details = app.state.incomplete_shutdown_details
        assert details is not None
        assert details["pending_holder_count"] >= 1
        assert details["skipped_session_count"] == 1
        assert details["skipped_sessions"][0]["session_id"] == sid
        assert details["skipped_sessions"][0]["active_ops"] >= 1
        # Zero PII/filenames in details
        assert ".png" not in str(details)
        assert sess_dir is not None and sess_dir.exists()
    finally:
        release.set()


def test_failure_isolation_decode_homography_and_processing_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        i_ok = _upload_image(client, sid, _make_doc_png(), "ok.png")
        i_dec = _upload_image(client, sid, _make_doc_png(), "dec.png")
        i_hom = _upload_image(client, sid, _make_doc_png(), "hom.png")
        i_run = _upload_image(client, sid, _make_doc_png(), "run.png")

        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        names = {
            "dec": sess_rec.images[uuid.UUID(i_dec)].filename,
            "hom": sess_rec.images[uuid.UUID(i_hom)].filename,
            "run": sess_rec.images[uuid.UUID(i_run)].filename,
        }

        def _faulty(src_path: Path, **kwargs: object) -> SingleImagePipelineResult:
            if src_path.name == names["dec"]:
                raise ValueError(f"bad header at {src_path}")
            if src_path.name == names["hom"]:
                raise HomographyError("singular_homography", "Matrix is singular.")
            if src_path.name == names["run"]:
                raise RuntimeError("secret C:\\Users\\leak\\file.png boom")
            return real_pipeline(src_path, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(
            "app.services.batch_service.process_single_image_pipeline", _faulty
        )

        r = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": [i_ok, i_dec, i_hom, i_run]},
        )
        assert r.status_code == 202
        final = _wait_for_batch_terminal(client, sid, r.json()["batch_id"])
        assert final["status"] == "completed_with_errors"
        by_id = {it["image_id"]: it for it in final["items"]}
        assert by_id[i_ok]["status"] in {"completed", "needs_review"}
        assert by_id[i_dec]["error_code"] == "decode_error"
        assert by_id[i_hom]["error_code"] == "singular_homography"
        assert by_id[i_run]["error_code"] == "processing_error"
        # No raw paths or secret strings leaked
        assert "secret" not in str(final)
        assert "Users" not in str(final)


def test_batch_validation_errors_and_queue_unavailable_rollback(
    tmp_path: Path,
) -> None:
    app = create_app(_make_settings(tmp_path, max_batch_items=2))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        i1, i2, i3 = (_upload_image(client, sid) for _ in range(3))

        assert (
            client.post(
                f"/api/v1/sessions/{sid}/batches", json={"image_ids": []}
            ).status_code
            == 422
        )
        over = client.post(
            f"/api/v1/sessions/{sid}/batches", json={"image_ids": [i1, i2, i3]}
        )
        assert over.status_code == 422
        assert over.json()["error"]["code"] == "batch_limit_exceeded"

        # Export-locked image returns 409 export_in_progress without claiming others
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        sess_rec.images[uuid.UUID(i2)].active_export_refs = 1
        exp_locked = client.post(
            f"/api/v1/sessions/{sid}/batches", json={"image_ids": [i1, i2]}
        )
        assert exp_locked.status_code == 409
        assert exp_locked.json()["error"]["code"] == "export_in_progress"
        assert sess_rec.images[uuid.UUID(i1)].active_batch_id is None
        sess_rec.images[uuid.UUID(i2)].active_export_refs = 0

        # Stopped JobManager returns 503 job_queue_unavailable & rolls back claims
        app.state.job_manager._accepting = False
        unavail = client.post(
            f"/api/v1/sessions/{sid}/batches", json={"image_ids": [i1]}
        )
        assert unavail.status_code == 503
        assert unavail.json()["error"]["code"] == "job_queue_unavailable"
        assert sess_rec.images[uuid.UUID(i1)].active_batch_id is None
        app.state.job_manager._accepting = True

        # Ensure Scope import sanity check
        assert JobScope.SESSION.value == "session"
