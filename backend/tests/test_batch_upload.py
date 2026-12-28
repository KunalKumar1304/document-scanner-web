"""Tests for Phase 8 Stage 1: API-04b sequential multi-file upload & config bounds."""

from __future__ import annotations

import asyncio
import io
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from starlette.datastructures import UploadFile

from app.core.config import Settings
from app.core.errors import GatewayTimeoutError
from app.main import create_app


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        temp_storage_root=tmp_path / "storage",
        enforce_windows_acl=False,
        **overrides,  # type: ignore[arg-type]
    )


def _encode_image(
    fmt: str, size: tuple[int, int] = (200, 150), color=(40, 120, 200)
) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    if fmt == "JPEG":
        img.save(buf, format="JPEG", quality=92)
    elif fmt == "PNG":
        img.save(buf, format="PNG")
    elif fmt == "WEBP":
        img.save(buf, format="WEBP", quality=92)
    elif fmt == "BMP":
        img.save(buf, format="BMP")
    else:
        raise ValueError(fmt)
    return buf.getvalue()


def test_phase8_config_defaults_and_bounds() -> None:
    s = Settings()
    assert s.max_batch_upload_files == 20
    assert s.max_batch_upload_total_bytes == 150 * 1024 * 1024
    assert s.batch_multipart_overhead_bytes == 2 * 1024 * 1024
    assert s.batch_upload_timeout_seconds == 120.0
    assert s.max_session_images == 150
    assert s.max_batch_items == 100
    assert s.max_pages_per_document == 100
    assert s.max_active_batches_per_session == 2
    assert s.batch_job_timeout_seconds == 600.0
    assert s.thumbnail_max_dim == 320
    assert s.thumbnail_jpeg_quality == 78
    assert s.max_export_bytes == 250 * 1024 * 1024
    assert s.export_timeout_seconds == 120.0
    # Existing preserved defaults
    assert s.rate_limit_requests == 120
    assert s.rate_limit_window_seconds == 60.0
    assert s.max_concurrent_requests == 32
    assert s.worker_job_timeout_seconds == 120.0


def test_batch_upload_valid_mixed_formats_and_single_compat(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]

        # Single-image V1 upload still returns 201
        single = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("single.png", _encode_image("PNG"), "image/png")},
        )
        assert single.status_code == 201

        # Multi-file upload supports JPEG/PNG/WEBP in one request
        resp = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[
                ("files", ("a.jpg", _encode_image("JPEG"), "image/jpeg")),
                ("files", ("../../evil.png", _encode_image("PNG"), "image/png")),
                ("files", ("c.webp", _encode_image("WEBP"), "image/webp")),
            ],
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 3
        assert body["succeeded_count"] == 3
        assert body["failed_count"] == 0
        assert [r["image"]["format"] for r in body["results"]] == [
            "JPEG",
            "PNG",
            "WEBP",
        ]
        # Every uploaded image is retrievable & pages stack stays untouched
        for item in body["results"]:
            fetch = client.get(item["image"]["preview_url"])
            assert fetch.status_code == 200
        assert client.get(f"/api/v1/sessions/{sid}/pages").json()["total_pages"] == 0

        # Traversal filename was discarded on disk
        uploads_dir = app.state.session_manager.root_dir / sid / "uploads"
        assert all("evil" not in p.name for p in uploads_dir.iterdir())


def test_batch_upload_partial_validation_isolates_invalid_files(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        valid_png = _encode_image("PNG")
        valid_jpg = _encode_image("JPEG")
        bmp_bytes = _encode_image("BMP")
        truncated_png = valid_png[:40]

        resp = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[
                ("files", ("ok1.png", valid_png, "image/png")),
                ("files", ("bad.bmp", bmp_bytes, "image/bmp")),
                ("files", ("mismatch.png", valid_jpg, "image/png")),
                ("files", ("empty.png", b"", "image/png")),
                ("files", ("broken.png", truncated_png, "image/png")),
                ("files", ("ok2.jpg", valid_jpg, "image/jpeg")),
            ],
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 6
        assert body["succeeded_count"] == 2
        assert body["failed_count"] == 4

        by_idx = {r["index"]: r for r in body["results"]}
        assert by_idx[0]["status"] == "succeeded"
        assert by_idx[5]["status"] == "succeeded"
        assert by_idx[1]["error"]["code"] == "invalid_image_signature"
        assert by_idx[2]["error"]["code"] == "format_mismatch"
        assert by_idx[3]["error"]["code"] == "empty_upload"
        assert by_idx[4]["error"]["code"] == "malformed_image"
        for bad_idx in (1, 2, 3, 4):
            assert by_idx[bad_idx]["image"] is None

        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        assert len(sess_rec.images) == 2


def test_batch_upload_empty_file_count_and_session_caps(tmp_path: Path) -> None:
    app = create_app(
        _make_settings(
            tmp_path,
            max_batch_upload_files=2,
            max_session_images=3,
        )
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]

        # Empty batch (no files parts) -> 422 empty_batch_upload
        r_empty = client.post(f"/api/v1/sessions/{sid}/images/batch")
        assert r_empty.status_code == 422
        assert r_empty.json()["error"]["code"] == "empty_batch_upload"

        # Over file-count limit -> 422 batch_upload_limit_exceeded
        png = _encode_image("PNG")
        r_over = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[("files", (f"f{i}.png", png, "image/png")) for i in range(3)],
        )
        assert r_over.status_code == 422
        assert r_over.json()["error"]["code"] == "batch_upload_limit_exceeded"

        # Fill session to max_session_images=3, then 4th rejected at item level
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/batch",
                files=[
                    ("files", ("1.png", png, "image/png")),
                    ("files", ("2.png", png, "image/png")),
                ],
            ).json()["succeeded_count"]
            == 2
        )
        r_cap = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[
                ("files", ("3.png", png, "image/png")),
                ("files", ("4.png", png, "image/png")),
            ],
        )
        assert r_cap.status_code == 200
        assert r_cap.json()["succeeded_count"] == 1
        assert r_cap.json()["failed_count"] == 1
        assert (
            r_cap.json()["results"][1]["error"]["code"]
            == "session_image_limit_exceeded"
        )


def test_batch_upload_cumulative_and_per_file_byte_caps(tmp_path: Path) -> None:
    rng = Image.effect_noise((600, 600), 90.0).convert("RGB")
    buf = io.BytesIO()
    rng.save(buf, format="PNG")
    big_png = buf.getvalue()
    small_png = _encode_image("PNG", (64, 64))
    assert len(big_png) > 600_000
    assert len(small_png) < 20_000

    # Cumulative cap allows 1 big_png + 1 small_png, blocks 2nd big_png!
    app = create_app(
        _make_settings(
            tmp_path,
            max_upload_bytes=len(big_png) + 10_000,
            max_batch_upload_total_bytes=1 * 1024 * 1024,
            batch_multipart_overhead_bytes=2 * 1024 * 1024,
        )
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]

        r_cum = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[
                ("files", ("big1.png", big_png, "image/png")),
                ("files", ("big2.png", big_png, "image/png")),
                ("files", ("tail.png", small_png, "image/png")),
            ],
        )
        assert r_cum.status_code == 200
        body = r_cum.json()
        assert body["succeeded_count"] == 1
        assert body["failed_count"] == 2
        assert body["results"][0]["status"] == "succeeded"
        assert body["results"][1]["error"]["code"] == "upload_batch_size_exceeded"
        assert body["results"][2]["error"]["code"] == "upload_batch_size_exceeded"

    # Single-file cap exceeded does NOT trip cumulative cap for subsequent small file
    app2 = create_app(
        _make_settings(
            tmp_path / "case2",
            max_upload_bytes=100_000,
            max_batch_upload_total_bytes=2 * 1024 * 1024,
        )
    )
    with TestClient(app2, base_url="http://127.0.0.1:8000") as client2:
        sid2 = client2.post("/api/v1/sessions").json()["session_id"]
        r_single = client2.post(
            f"/api/v1/sessions/{sid2}/images/batch",
            files=[
                ("files", ("too_big.png", big_png, "image/png")),
                ("files", ("ok.png", small_png, "image/png")),
            ],
        )
        assert r_single.status_code == 200
        b2 = r_single.json()
        assert b2["succeeded_count"] == 1
        assert b2["failed_count"] == 1
        assert b2["results"][0]["error"]["code"] == "upload_too_large"
        assert b2["results"][1]["status"] == "succeeded"


def test_batch_upload_payload_too_large_and_invalid_session(tmp_path: Path) -> None:
    app = create_app(
        _make_settings(
            tmp_path,
            max_batch_upload_total_bytes=1 * 1024 * 1024,
            batch_multipart_overhead_bytes=256 * 1024,
        )
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        r_413 = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files={"files": ("a.png", _encode_image("PNG"), "image/png")},
            headers={"content-length": str(2 * 1024 * 1024)},
        )
        assert r_413.status_code == 413
        assert r_413.json()["error"]["code"] == "payload_too_large"

        unknown_sid = str(uuid.uuid4())
        r_404 = client.post(
            f"/api/v1/sessions/{unknown_sid}/images/batch",
            files={"files": ("a.png", _encode_image("PNG"), "image/png")},
        )
        assert r_404.status_code == 404


def test_batch_upload_timeout_before_first_upload_returns_504_and_closes_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed_files: set[str] = set()
    orig_close = UploadFile.close

    async def _counting_close(self: UploadFile) -> None:
        if self.filename is not None:
            closed_files.add(self.filename)
        await orig_close(self)

    clock = {"now": 100.0}

    async def _timeout_read(*args: object, **kwargs: object) -> bytes:
        clock["now"] = 300.0
        raise GatewayTimeoutError(
            message="Timed out while receiving uploaded file data.",
            code="upload_timeout",
        )

    monkeypatch.setattr(UploadFile, "close", _counting_close)
    monkeypatch.setattr(
        "app.api.sessions.time",
        SimpleNamespace(monotonic=lambda: clock["now"]),
    )
    monkeypatch.setattr("app.api.sessions.read_upload_bounded", _timeout_read)

    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        png = _encode_image("PNG")
        resp = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[
                ("files", ("a.png", png, "image/png")),
                ("files", ("b.png", png, "image/png")),
                ("files", ("c.png", png, "image/png")),
            ],
        )
        assert resp.status_code == 504
        assert resp.json()["error"]["code"] == "upload_timeout"
        assert closed_files == {"a.png", "b.png", "c.png"}
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        assert len(sess_rec.images) == 0
        assert sess_rec.active_ops == 0
        assert not list(sess_rec.uploads_dir.glob(".tmp_*"))


def test_batch_upload_timeout_after_first_upload_preserves_committed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.upload_validator import read_upload_bounded as real_read

    closed_files: set[str] = set()
    orig_close = UploadFile.close

    async def _counting_close(self: UploadFile) -> None:
        if self.filename is not None:
            closed_files.add(self.filename)
        await orig_close(self)

    clock = {"now": 100.0}
    reads = 0

    async def _second_times_out(*args: object, **kwargs: object) -> bytes:
        nonlocal reads
        reads += 1
        if reads == 1:
            return await real_read(*args, **kwargs)  # type: ignore[arg-type]
        clock["now"] = 300.0
        raise GatewayTimeoutError(
            message="Timed out while receiving uploaded file data.",
            code="upload_timeout",
        )

    monkeypatch.setattr(UploadFile, "close", _counting_close)
    monkeypatch.setattr(
        "app.api.sessions.time",
        SimpleNamespace(monotonic=lambda: clock["now"]),
    )
    monkeypatch.setattr("app.api.sessions.read_upload_bounded", _second_times_out)

    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        png = _encode_image("PNG")
        resp = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[
                ("files", ("ok.png", png, "image/png")),
                ("files", ("slow.png", png, "image/png")),
                ("files", ("tail.png", png, "image/png")),
            ],
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 3
        assert body["succeeded_count"] == 1
        assert body["failed_count"] == 2
        assert body["results"][0]["status"] == "succeeded"
        assert body["results"][1]["error"]["code"] == "upload_timeout"
        assert body["results"][2]["error"]["code"] == "upload_timeout"
        assert closed_files == {"ok.png", "slow.png", "tail.png"}

        fetch = client.get(body["results"][0]["image"]["preview_url"])
        assert fetch.status_code == 200
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        assert len(sess_rec.images) == 1
        assert sess_rec.active_ops == 0


def test_batch_upload_timeout_during_validation_and_write_no_partial_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.storage import atomic_write_bytes as real_write
    from app.services.upload_validator import (
        validate_and_normalize_image as real_validate,
    )

    # Subcase 1: validation timeout transfers lease until blocked thread exits.
    val_entered = threading.Event()
    val_release = threading.Event()
    clock_ticks = iter([100.0, 100.0, 219.95, 221.0, 221.0, 221.0])

    def _slow_validate(*args: object, **kwargs: object) -> object:
        val_entered.set()
        val_release.wait(timeout=5.0)
        return real_validate(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.api.sessions.time",
        SimpleNamespace(monotonic=lambda: next(clock_ticks, 221.0)),
    )
    monkeypatch.setattr("app.api.sessions.validate_and_normalize_image", _slow_validate)

    app1 = create_app(_make_settings(tmp_path / "val_timeout"))
    with TestClient(app1, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        png = _encode_image("PNG")
        resp = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[("files", ("a.png", png, "image/png"))],
        )
        assert resp.status_code == 504
        assert resp.json()["error"]["code"] == "upload_timeout"
        assert val_entered.is_set()
        sess_rec = app1.state.session_manager._sessions[uuid.UUID(sid)]
        assert len(sess_rec.images) == 0
        assert not list(sess_rec.uploads_dir.iterdir())
        val_release.set()

    # Subcase 2: disk-write timeout leaves no registered image and cleans .tmp_*.
    write_entered = threading.Event()
    write_release = threading.Event()
    tmp_cleaned = threading.Event()
    write_ticks = iter([100.0, 100.0, 100.0, 219.95, 221.0, 221.0])

    def _slow_failing_write(path: Path, data: bytes, **kwargs: object) -> None:
        tmp = path.parent / ".tmp_stuck"
        tmp.write_bytes(b"partial")
        write_entered.set()
        write_release.wait(timeout=5.0)
        try:
            raise OSError("simulated write abort")
        finally:
            tmp.unlink(missing_ok=True)
            tmp_cleaned.set()

    monkeypatch.setattr("app.api.sessions.validate_and_normalize_image", real_validate)
    monkeypatch.setattr(
        "app.api.sessions.time",
        SimpleNamespace(monotonic=lambda: next(write_ticks, 221.0)),
    )
    monkeypatch.setattr("app.api.sessions.atomic_write_bytes", _slow_failing_write)

    app2 = create_app(_make_settings(tmp_path / "write_timeout"))
    with TestClient(app2, base_url="http://127.0.0.1:8000") as client2:
        sid2 = client2.post("/api/v1/sessions").json()["session_id"]
        png = _encode_image("PNG")
        resp2 = client2.post(
            f"/api/v1/sessions/{sid2}/images/batch",
            files=[("files", ("a.png", png, "image/png"))],
        )
        assert resp2.status_code == 504
        assert resp2.json()["error"]["code"] == "upload_timeout"
        assert write_entered.is_set()
        sess2 = app2.state.session_manager._sessions[uuid.UUID(sid2)]
        assert len(sess2.images) == 0
        assert sess2.active_ops >= 1
        write_release.set()
        assert tmp_cleaned.wait(timeout=2.0)

    # Confirm no temp files remain after blocked writer exited.
    assert real_write is not None
    assert not list(sess2.uploads_dir.glob(".tmp_*"))


def test_batch_upload_repeated_cancel_cleans_up_and_drains_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.sessions import upload_images_batch
    from app.core.security import AuthPrincipal
    from app.services.session_manager import SessionManager

    async def _run() -> None:
        settings = _make_settings(tmp_path)
        manager = SessionManager(settings)
        sess = await manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        detached: set[asyncio.Task[None]] = set()
        app_state = SimpleNamespace(
            settings=settings,
            session_manager=manager,
            detached_thread_tasks=detached,
        )
        fake_req = SimpleNamespace(
            app=SimpleNamespace(state=app_state),
            headers={},
        )
        principal = AuthPrincipal(
            subject="local",
            role="user",
            authenticated=False,
        )
        png = _encode_image("PNG")

        closed: list[str] = []

        class _FakeUpload:
            def __init__(self, name: str, data: bytes) -> None:
                self.filename = name
                self._buf = io.BytesIO(data)

            async def read(self, size: int = -1) -> bytes:
                return self._buf.read(size)

            async def close(self) -> None:
                closed.append(self.filename)

        entered = threading.Event()
        release = threading.Event()

        def _blocked_write(path: Path, data: bytes, **kwargs: object) -> None:
            entered.set()
            release.wait(timeout=5.0)
            raise OSError("aborted")

        monkeypatch.setattr("app.api.sessions.atomic_write_bytes", _blocked_write)

        uploads = [_FakeUpload("f1.png", png), _FakeUpload("f2.png", png)]
        task = asyncio.create_task(
            upload_images_batch(
                sess.session_id,
                fake_req,  # type: ignore[arg-type]
                principal,
                files=uploads,  # type: ignore[arg-type]
            )
        )
        await asyncio.to_thread(entered.wait, 2.0)
        for _ in range(3):
            task.cancel()
            await asyncio.sleep(0)

        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=2.0)

        assert set(closed) == {"f1.png", "f2.png"}
        assert len(sess.images) == 0
        assert sess.active_ops == 1  # held by detached holder until write exits

        release.set()
        if detached:
            await asyncio.wait_for(
                asyncio.gather(*list(detached), return_exceptions=True),
                timeout=2.0,
            )
        assert sess.active_ops == 0
        await manager.cleanup_all()

    asyncio.run(_run())
