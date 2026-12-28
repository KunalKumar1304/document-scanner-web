"""Tests for Phase 8 Stage 1: SessionManager locks, state.json, API-18, thumbnails."""

from __future__ import annotations

import asyncio
import io
import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import Settings
from app.main import create_app
from app.scanner.homography import _apply_orthogonal_rotation, rotate_orthogonal
from app.services.session_manager import (
    BatchItemRecord,
    BatchRecord,
    SessionManager,
    StoredExportRecord,
    StoredImageRecord,
    _serialize_state_snapshot,
)


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        temp_storage_root=tmp_path / "storage",
        enforce_windows_acl=False,
        **overrides,  # type: ignore[arg-type]
    )


def _make_png_bytes(width: int = 400, height: int = 240, color=(20, 120, 220)) -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_document_png_bytes(width: int = 640, height: int = 480) -> bytes:
    canvas = np.full((height, width, 3), 40, dtype=np.uint8)
    cv2.rectangle(canvas, (80, 60), (560, 420), (245, 245, 245), thickness=-1)
    cv2.rectangle(canvas, (140, 120), (500, 150), (30, 30, 30), thickness=-1)
    cv2.rectangle(canvas, (140, 190), (460, 220), (30, 30, 30), thickness=-1)
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    return buf.tobytes()


def _create_session_and_upload(
    client: TestClient, data: bytes | None = None, filename: str = "doc.png"
) -> tuple[str, str]:
    s_resp = client.post("/api/v1/sessions")
    assert s_resp.status_code == 201
    sid = s_resp.json()["session_id"]
    payload = data if data is not None else _make_png_bytes()
    u_resp = client.post(
        f"/api/v1/sessions/{sid}/images",
        files={"file": (filename, payload, "image/png")},
    )
    assert u_resp.status_code == 201
    return sid, u_resp.json()["image_id"]


def _upload_more(
    client: TestClient, sid: str, data: bytes | None = None, filename: str = "p.png"
) -> str:
    payload = data if data is not None else _make_png_bytes()
    resp = client.post(
        f"/api/v1/sessions/{sid}/images",
        files={"file": (filename, payload, "image/png")},
    )
    assert resp.status_code == 201
    return resp.json()["image_id"]


def test_rotate_orthogonal_and_private_alias() -> None:
    assert _apply_orthogonal_rotation is rotate_orthogonal
    img = np.arange(2 * 3 * 3, dtype=np.uint8).reshape((2, 3, 3))
    np.testing.assert_array_equal(rotate_orthogonal(img, 0), img)
    r90 = rotate_orthogonal(img, 90)
    assert r90.shape == (3, 2, 3)
    # CW 90: (x=0, y=0) -> (x'=H-1-y=1, y'=x=0)
    np.testing.assert_array_equal(r90[0, 1], img[0, 0])
    r180 = rotate_orthogonal(img, 180)
    assert r180.shape == (2, 3, 3)
    np.testing.assert_array_equal(r180[1, 2], img[0, 0])
    r270 = rotate_orthogonal(img, 270)
    assert r270.shape == (3, 2, 3)
    np.testing.assert_array_equal(r270[2, 0], img[0, 0])
    np.testing.assert_array_equal(rotate_orthogonal(img, -90), r270)

    with pytest.raises(ValueError):
        rotate_orthogonal(img, True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        rotate_orthogonal(img, 45)
    with pytest.raises(ValueError):
        rotate_orthogonal(np.array([], dtype=np.uint8), 90)


def test_global_lock_unblocked_during_slow_artifact_write(tmp_path: Path) -> None:
    async def _run() -> None:
        settings = _make_settings(tmp_path)
        manager = SessionManager(settings)
        sess_a = await manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        sess_b = await manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        img_a_id = uuid.uuid4()
        await manager.register_image(
            sess_a.session_id,
            StoredImageRecord(
                image_id=img_a_id,
                filename=f"{img_a_id}.png",
                width=100,
                height=100,
                format="PNG",
                media_type="image/png",
                size_bytes=10,
                created_at=datetime.now(UTC),
            ),
        )

        entered = threading.Event()
        release = threading.Event()

        def _slow_artifact() -> None:
            entered.set()
            release.wait(timeout=5.0)

        slow_task = asyncio.create_task(
            manager.invalidate_and_update_image_state(
                sess_a,
                img_a_id,
                artifact_fn=_slow_artifact,
                bump_state_revision=True,
            )
        )
        await asyncio.to_thread(entered.wait, 2.0)
        assert entered.is_set()

        # Global _lock and unrelated session B MUST remain responsive!
        async def _other_session_work() -> None:
            got = await manager.get_session(
                sess_b.session_id, owner_subject="local", is_operator=False
            )
            assert got.session_id == sess_b.session_id
            img_b_id = uuid.uuid4()
            await manager.register_image(
                sess_b.session_id,
                StoredImageRecord(
                    image_id=img_b_id,
                    filename=f"{img_b_id}.png",
                    width=50,
                    height=50,
                    format="PNG",
                    media_type="image/png",
                    size_bytes=5,
                    created_at=datetime.now(UTC),
                ),
            )
            pages = await manager.apply_page_action(
                sess_b, action="add", image_ids=[img_b_id]
            )
            assert len(pages) == 1

        try:
            await asyncio.wait_for(_other_session_work(), timeout=1.0)
        finally:
            release.set()
        await asyncio.wait_for(slow_task, timeout=2.0)
        await manager.cleanup_all()

    asyncio.run(_run())


def test_deadlock_free_concurrent_session_operations(tmp_path: Path) -> None:
    async def _run() -> None:
        settings = _make_settings(tmp_path)
        manager = SessionManager(settings)
        sess = await manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        img_ids = [uuid.uuid4() for _ in range(8)]
        for iid in img_ids:
            await manager.register_image(
                sess.session_id,
                StoredImageRecord(
                    image_id=iid,
                    filename=f"{iid}.png",
                    width=100,
                    height=100,
                    format="PNG",
                    media_type="image/png",
                    size_bytes=12,
                    created_at=datetime.now(UTC),
                ),
            )

        await manager.apply_page_action(sess, action="add", image_ids=img_ids[:4])

        async def _worker_ops(idx: int) -> None:
            iid = img_ids[idx % len(img_ids)]
            await manager.update_image_scan_state(sess, iid, has_warped=True)
            await manager.get_pages_snapshot(sess)
            eid = uuid.uuid4()
            await manager.register_export(
                sess,
                StoredExportRecord(
                    export_id=eid,
                    stored_filename=f"{eid}.pdf",
                    download_filename="doc.pdf",
                    media_type="application/pdf",
                    format="pdf",
                    size_bytes=100,
                    created_at=datetime.now(UTC),
                    kind="merged_pdf",
                    source_image_ids=(iid,),
                    page_count=1,
                ),
            )
            await manager.get_export_record_locked(sess, eid)

        await asyncio.wait_for(
            asyncio.gather(*[_worker_ops(i) for i in range(16)]),
            timeout=5.0,
        )
        await manager.cleanup_all()

    asyncio.run(_run())


def test_pages_all_five_actions_and_state_json_validation(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid, i1 = _create_session_and_upload(client, filename="p1.png")
        i2 = _upload_more(client, sid, filename="p2.png")
        i3 = _upload_more(client, sid, filename="p3.png")
        i4 = _upload_more(client, sid, filename="p4.png")

        # Initially empty
        empty = client.get(f"/api/v1/sessions/{sid}/pages")
        assert empty.status_code == 200
        assert empty.json() == {"pages": [], "total_pages": 0, "max_pages": 100}

        # 1. Add + insert_index
        r_add = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "add", "image_ids": [i1, i3]},
        )
        assert r_add.status_code == 200
        pages = r_add.json()["pages"]
        assert [p["image_id"] for p in pages] == [i1, i3]
        assert [p["order_index"] for p in pages] == [0, 1]
        assert all(p["is_provisional"] is True for p in pages)
        p1, p3 = pages[0]["page_id"], pages[1]["page_id"]

        r_ins = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "add", "image_ids": [i2], "insert_index": 1},
        )
        assert r_ins.status_code == 200
        pages = r_ins.json()["pages"]
        assert [p["image_id"] for p in pages] == [i1, i2, i3]
        assert [p["order_index"] for p in pages] == [0, 1, 2]
        p2 = pages[1]["page_id"]

        # Duplicate / out-of-bounds add errors
        assert (
            client.put(
                f"/api/v1/sessions/{sid}/pages",
                json={"action": "add", "image_ids": [i4, i4]},
            ).json()["error"]["code"]
            == "duplicate_image_id"
        )
        assert (
            client.put(
                f"/api/v1/sessions/{sid}/pages",
                json={"action": "add", "image_ids": [i1]},
            ).json()["error"]["code"]
            == "duplicate_page_image"
        )
        assert (
            client.put(
                f"/api/v1/sessions/{sid}/pages",
                json={"action": "add", "image_ids": [i4], "insert_index": 99},
            ).json()["error"]["code"]
            == "invalid_insert_index"
        )

        # 2. Rotate (single & multi-select, wraps mod 360, rejects bool / 45)
        r_rot = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "rotate", "page_ids": [p1, p2], "delta_deg": 90},
        )
        assert r_rot.status_code == 200
        assert [p["rotation_deg"] for p in r_rot.json()["pages"]] == [90, 90, 0]

        r_rot2 = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "rotate", "page_ids": [p1], "delta_deg": -180},
        )
        assert r_rot2.status_code == 200
        assert r_rot2.json()["pages"][0]["rotation_deg"] == 270

        bad_rot = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "rotate", "page_ids": [p1], "delta_deg": 45},
        )
        assert bad_rot.status_code == 422
        assert bad_rot.json()["error"]["code"] == "invalid_rotation"

        bool_rot = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "rotate", "page_ids": [p1], "delta_deg": True},
        )
        assert bool_rot.status_code == 422

        # 3. Reorder (strict permutation)
        r_ord = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "reorder", "page_order": [p3, p1, p2]},
        )
        assert r_ord.status_code == 200
        assert [p["page_id"] for p in r_ord.json()["pages"]] == [p3, p1, p2]
        assert [p["order_index"] for p in r_ord.json()["pages"]] == [0, 1, 2]

        bad_ord = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "reorder", "page_order": [p3, p1]},
        )
        assert bad_ord.status_code == 422
        assert bad_ord.json()["error"]["code"] == "invalid_page_order"

        # 4. Replace (preserve_rotation False resets, True keeps)
        r_rep = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={
                "action": "replace",
                "page_id": p1,
                "image_id": i4,
                "preserve_rotation": True,
            },
        )
        assert r_rep.status_code == 200
        p1_after = r_rep.json()["pages"][1]
        assert p1_after["page_id"] == p1
        assert p1_after["image_id"] == i4
        assert p1_after["order_index"] == 1
        assert p1_after["rotation_deg"] == 270

        r_rep_reset = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={
                "action": "replace",
                "page_id": p1,
                "image_id": i1,
                "preserve_rotation": False,
            },
        )
        assert r_rep_reset.status_code == 200
        assert r_rep_reset.json()["pages"][1]["rotation_deg"] == 0

        # Verify state.json on disk contains clean schema and no client filenames
        session_dir = app.state.session_manager.root_dir / sid
        raw_state = (session_dir / "state.json").read_text(encoding="utf-8")
        assert "p1.png" not in raw_state
        state_obj = json.loads(raw_state)
        assert state_obj["schema_version"] == 1
        assert state_obj["session_id"] == sid
        assert [p["order_index"] for p in state_obj["pages"]] == [0, 1, 2]

        # 5. Remove (re-indexes cleanly and allows empty stack)
        r_rem = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "remove", "page_ids": [p1]},
        )
        assert r_rem.status_code == 200
        assert [p["page_id"] for p in r_rem.json()["pages"]] == [p3, p2]
        assert [p["order_index"] for p in r_rem.json()["pages"]] == [0, 1]

        r_rem_all = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "remove", "page_ids": [p3, p2]},
        )
        assert r_rem_all.status_code == 200
        assert r_rem_all.json()["total_pages"] == 0


def test_state_json_rollback_on_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        raise_server_exceptions=False,
    ) as client:
        sid, i1 = _create_session_and_upload(client)
        i2 = _upload_more(client, sid)

        ok = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "add", "image_ids": [i1]},
        )
        assert ok.status_code == 200
        state_path = app.state.session_manager.root_dir / sid / "state.json"
        before_json = state_path.read_text(encoding="utf-8")

        def _boom(*args: object, **kwargs: object) -> None:
            raise OSError("simulated disk full")

        monkeypatch.setattr("app.services.session_manager.atomic_write_json", _boom)

        fail = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "add", "image_ids": [i2]},
        )
        assert fail.status_code == 500
        assert fail.json()["error"]["code"] == "internal_error"
        assert "disk full" not in fail.text
        assert state_path.read_text(encoding="utf-8") == before_json

        # In-memory stack must still contain only i1
        after = client.get(f"/api/v1/sessions/{sid}/pages")
        assert after.status_code == 200
        assert [p["image_id"] for p in after.json()["pages"]] == [i1]


def test_ownership_409_guards_and_delete_page_unlinking(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid, i1 = _create_session_and_upload(client, data=_make_document_png_bytes())
        i2 = _upload_more(client, sid, data=_make_document_png_bytes())
        i3 = _upload_more(client, sid, data=_make_document_png_bytes())

        # Perform initial scan on i1 so enhance has a valid warped cache
        sc = client.post(
            f"/api/v1/sessions/{sid}/images/{i1}/scan",
            json={"corners": [[80, 60], [560, 60], [560, 420], [80, 420]]},
        )
        assert sc.status_code == 200

        r_add = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "add", "image_ids": [i1, i2]},
        )
        p1 = r_add.json()["pages"][0]["page_id"]

        # Simulate active batch lock on i1
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        img1 = sess_rec.images[uuid.UUID(i1)]
        img1.active_batch_id = uuid.uuid4()

        for method, url, payload in (
            (
                "PUT",
                f"/api/v1/sessions/{sid}/images/{i1}/corners",
                {"corners": [[90, 70], [550, 70], [550, 410], [90, 410]]},
            ),
            ("POST", f"/api/v1/sessions/{sid}/images/{i1}/scan", {}),
            ("POST", f"/api/v1/sessions/{sid}/images/{i1}/enhance", {"mode": "colour"}),
            (
                "PUT",
                f"/api/v1/sessions/{sid}/pages",
                {"action": "replace", "page_id": p1, "image_id": i3},
            ),
        ):
            res = client.request(method, url, json=payload)
            assert res.status_code == 409, (method, url, res.text)
            assert res.json()["error"]["code"] == "image_processing"

        del_locked = client.delete(f"/api/v1/sessions/{sid}/images/{i1}")
        assert del_locked.status_code == 409
        assert del_locked.json()["error"]["code"] == "image_processing"

        # Simulate export lock on i3 and verify replacing p1 WITH locked i3 returns 409
        img1.active_batch_id = None
        img3 = sess_rec.images[uuid.UUID(i3)]
        img3.active_export_refs = 1
        rep_locked_new = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "replace", "page_id": p1, "image_id": i3},
        )
        assert rep_locked_new.status_code == 409
        assert rep_locked_new.json()["error"]["code"] == "export_in_progress"
        img3.active_export_refs = 0

        # Attach both a single-image export and a merged_pdf export referencing i1
        single_eid = uuid.uuid4()
        merged_eid = uuid.uuid4()
        single_path = sess_rec.exports_dir / f"{single_eid}.pdf"
        merged_path = sess_rec.exports_dir / f"{merged_eid}.pdf"
        single_path.write_bytes(b"%PDF-1.4 single")
        merged_path.write_bytes(b"%PDF-1.4 merged")
        sess_rec.exports[single_eid] = StoredExportRecord(
            export_id=single_eid,
            image_id=uuid.UUID(i1),
            stored_filename=single_path.name,
            download_filename="single.pdf",
            media_type="application/pdf",
            format="pdf",
            size_bytes=15,
            created_at=datetime.now(UTC),
            kind="single",
        )
        sess_rec.exports[merged_eid] = StoredExportRecord(
            export_id=merged_eid,
            image_id=None,
            stored_filename=merged_path.name,
            download_filename="merged.pdf",
            media_type="application/pdf",
            format="pdf",
            size_bytes=15,
            created_at=datetime.now(UTC),
            kind="merged_pdf",
            source_image_ids=(uuid.UUID(i1), uuid.UUID(i2)),
            page_count=2,
        )

        # Now delete i1: page unlinked & reindexed, single export gone, merged kept!
        del_ok = client.delete(f"/api/v1/sessions/{sid}/images/{i1}")
        assert del_ok.status_code == 200
        pages_after = client.get(f"/api/v1/sessions/{sid}/pages").json()["pages"]
        assert [p["image_id"] for p in pages_after] == [i2]
        assert pages_after[0]["order_index"] == 0
        assert not single_path.exists()
        assert merged_path.exists()
        assert merged_eid in sess_rec.exports
        assert single_eid not in sess_rec.exports


def test_cross_session_and_max_page_limit(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, max_pages_per_document=100))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid_a, img_a = _create_session_and_upload(client)
        sid_b, img_b = _create_session_and_upload(client)

        add_a = client.put(
            f"/api/v1/sessions/{sid_a}/pages",
            json={"action": "add", "image_ids": [img_a]},
        )
        assert add_a.status_code == 200
        page_a = add_a.json()["pages"][0]["page_id"]

        # Cross-session image_id and page_id rejected with 404
        assert (
            client.put(
                f"/api/v1/sessions/{sid_a}/pages",
                json={"action": "add", "image_ids": [img_b]},
            ).status_code
            == 404
        )
        assert (
            client.put(
                f"/api/v1/sessions/{sid_b}/pages",
                json={"action": "remove", "page_ids": [page_a]},
            ).status_code
            == 404
        )

        # Fill session B to 100 pages, then verify 101st fails with 422
        b_images = [img_b] + [_upload_more(client, sid_b) for _ in range(100)]
        r_100 = client.put(
            f"/api/v1/sessions/{sid_b}/pages",
            json={"action": "add", "image_ids": b_images[:100]},
        )
        assert r_100.status_code == 200
        assert r_100.json()["total_pages"] == 100

        r_101 = client.put(
            f"/api/v1/sessions/{sid_b}/pages",
            json={"action": "add", "image_ids": [b_images[100]]},
        )
        assert r_101.status_code == 422
        assert r_101.json()["error"]["code"] == "page_limit_exceeded"


def test_lazy_thumbnail_rotation_and_invalidation(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        raw = _make_document_png_bytes(width=800, height=400)
        sid, iid = _create_session_and_upload(client, data=raw)
        thumb_path = (
            app.state.session_manager.root_dir / sid / "work" / iid / "thumbnail.jpg"
        )
        assert not thumb_path.exists()

        # First fetch generates thumbnail lazily
        r0 = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail&rot=0")
        assert r0.status_code == 200
        assert r0.headers["content-type"] == "image/jpeg"
        assert r0.headers["cache-control"] == "no-store"
        assert thumb_path.is_file()
        im0 = Image.open(io.BytesIO(r0.content))
        assert max(im0.size) == 320
        assert im0.size[0] > im0.size[1]

        # Rotated thumbnail swaps dimensions cleanly
        r90 = client.get(
            f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail&rot=90"
        )
        assert r90.status_code == 200
        im90 = Image.open(io.BytesIO(r90.content))
        assert im90.size == (im0.size[1], im0.size[0])

        # Invalid rot rejected with 422
        bad = client.get(
            f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail&rot=45"
        )
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "invalid_rotation"

        # Full scan invalidates cached thumbnail.jpg
        sc = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": [[80, 60], [700, 60], [700, 360], [80, 360]]},
        )
        assert sc.status_code == 200
        assert not thumb_path.exists()

        # Regenerate from warped_preview, then enhance invalidates it again
        r_after_scan = client.get(
            f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail"
        )
        assert r_after_scan.status_code == 200
        assert thumb_path.is_file()

        enh = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/enhance",
            json={"mode": "grayscale"},
        )
        assert enh.status_code == 200
        assert not thumb_path.exists()


def test_batch_record_snapshot_serialization_validation() -> None:
    sid = uuid.uuid4()
    bid = uuid.uuid4()
    jid = uuid.uuid4()
    iid = uuid.uuid4()
    now = datetime.now(UTC)
    batch = BatchRecord(
        batch_id=bid,
        session_id=sid,
        job_id=jid,
        status="queued",
        scan_config={"rotation_deg": 0.0},
        items=[BatchItemRecord(image_id=iid, order_index=0, status="queued")],
        created_at=now,
        updated_at=now,
    )
    payload = _serialize_state_snapshot(sid, [], {bid: batch}, now)
    assert payload["schema_version"] == 1
    assert payload["batches"][0]["items"][0]["status"] == "queued"

    batch.items[0].order_index = 2
    with pytest.raises(ValueError, match="contiguous"):
        _serialize_state_snapshot(sid, [], {bid: batch}, now)


def test_cancel_during_state_json_write_holds_lock_and_keeps_consistency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.storage import atomic_write_json as real_atomic_write_json

    async def _run() -> None:
        manager = SessionManager(_make_settings(tmp_path))
        sess = await manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        i1, i2 = uuid.uuid4(), uuid.uuid4()
        for iid in (i1, i2):
            await manager.register_image(
                sess.session_id,
                StoredImageRecord(
                    image_id=iid,
                    filename=f"{iid}.png",
                    width=100,
                    height=100,
                    format="PNG",
                    media_type="image/png",
                    size_bytes=10,
                    created_at=datetime.now(UTC),
                ),
            )
        initial = await manager.apply_page_action(sess, action="add", image_ids=[i1])
        p1 = initial[0]["page_id"]

        write_entered = threading.Event()
        release_write = threading.Event()
        call_count = 0

        def _gated_write(path: Path, payload: dict[str, object], **kw: object) -> None:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                write_entered.set()
                release_write.wait(timeout=5.0)
            real_atomic_write_json(path, payload, **kw)  # type: ignore[arg-type]

        monkeypatch.setattr(
            "app.services.session_manager.atomic_write_json", _gated_write
        )

        task_a = asyncio.create_task(
            manager.apply_page_action(sess, action="add", image_ids=[i2])
        )
        await asyncio.to_thread(write_entered.wait, 2.0)
        assert write_entered.is_set()

        # Repeated cancellation must NOT release state_lock before writer exits.
        for _ in range(3):
            task_a.cancel()
            await asyncio.sleep(0)
        assert sess.state_lock.locked()
        assert not task_a.done()

        # Second writer must stay queued behind task_a while its write is active.
        task_b = asyncio.create_task(
            manager.apply_page_action(sess, action="remove", page_ids=[p1])
        )
        await asyncio.sleep(0.02)
        assert call_count == 1
        assert not task_b.done()

        release_write.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task_a, timeout=2.0)

        await asyncio.wait_for(task_b, timeout=2.0)
        state_path = sess.session_dir / "state.json"
        persisted = json.loads(state_path.read_text(encoding="utf-8"))
        # task_a committed [i1, i2] on both disk and memory before releasing lock,
        # then task_b removed p1 -> final state must be strictly [i2] in both places.
        assert [p.image_id for p in sess.pages] == [i2]
        assert [p["image_id"] for p in persisted["pages"]] == [str(i2)]
        await manager.cleanup_all()

    asyncio.run(_run())


def test_cancel_during_failed_state_json_write_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _run() -> None:
        manager = SessionManager(_make_settings(tmp_path))
        sess = await manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        i1, i2 = uuid.uuid4(), uuid.uuid4()
        for iid in (i1, i2):
            await manager.register_image(
                sess.session_id,
                StoredImageRecord(
                    image_id=iid,
                    filename=f"{iid}.png",
                    width=100,
                    height=100,
                    format="PNG",
                    media_type="image/png",
                    size_bytes=10,
                    created_at=datetime.now(UTC),
                ),
            )
        await manager.apply_page_action(sess, action="add", image_ids=[i1])
        state_path = sess.session_dir / "state.json"
        before_json = state_path.read_text(encoding="utf-8")

        entered = threading.Event()
        release = threading.Event()

        def _failing_write(*args: object, **kwargs: object) -> None:
            entered.set()
            release.wait(timeout=5.0)
            raise OSError("simulated disk full")

        monkeypatch.setattr(
            "app.services.session_manager.atomic_write_json", _failing_write
        )

        task = asyncio.create_task(
            manager.apply_page_action(sess, action="add", image_ids=[i2])
        )
        await asyncio.to_thread(entered.wait, 2.0)
        task.cancel()
        await asyncio.sleep(0)
        assert sess.state_lock.locked()
        assert not task.done()

        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=2.0)

        assert [p.image_id for p in sess.pages] == [i1]
        assert state_path.read_text(encoding="utf-8") == before_json
        await manager.cleanup_all()

    asyncio.run(_run())


def test_cancel_during_invalidate_and_update_image_state_holds_lock(
    tmp_path: Path,
) -> None:
    async def _run() -> None:
        manager = SessionManager(_make_settings(tmp_path))
        sess = await manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        iid = uuid.uuid4()
        await manager.register_image(
            sess.session_id,
            StoredImageRecord(
                image_id=iid,
                filename=f"{iid}.png",
                width=200,
                height=200,
                format="PNG",
                media_type="image/png",
                size_bytes=20,
                created_at=datetime.now(UTC),
            ),
        )
        entered = threading.Event()
        release = threading.Event()
        order: list[str] = []

        def _slow_first() -> None:
            order.append("first_start")
            entered.set()
            release.wait(timeout=5.0)
            order.append("first_end")

        t1 = asyncio.create_task(
            manager.invalidate_and_update_image_state(
                sess,
                iid,
                artifact_fn=_slow_first,
                bump_state_revision=True,
                warped_width=111,
            )
        )
        await asyncio.to_thread(entered.wait, 2.0)
        for _ in range(2):
            t1.cancel()
            await asyncio.sleep(0)
        assert sess.state_lock.locked()

        t2 = asyncio.create_task(
            manager.invalidate_and_update_image_state(
                sess,
                iid,
                artifact_fn=lambda: order.append("second"),
                bump_state_revision=True,
                warped_width=222,
            )
        )
        await asyncio.sleep(0.02)
        assert order == ["first_start"]

        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(t1, timeout=2.0)
        await asyncio.wait_for(t2, timeout=2.0)

        assert order == ["first_start", "first_end", "second"]
        img = sess.images[iid]
        assert img.state_revision == 2
        assert img.warped_width == 222
        await manager.cleanup_all()

    asyncio.run(_run())


def test_thumbnail_commit_rejected_retries_without_returning_stale_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # Solid green source image
        green = _make_png_bytes(width=400, height=300, color=(0, 220, 0))
        sid, iid = _create_session_and_upload(client, data=green)

        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        cache_dir = sess_rec.work_dir / iid
        cache_dir.mkdir(parents=True, exist_ok=True)
        # Solid red enhanced preview to simulate concurrent enhancement
        red_jpg = io.BytesIO()
        Image.new("RGB", (400, 300), (230, 10, 10)).save(red_jpg, format="JPEG")
        real_commit = app.state.session_manager.commit_thumbnail_artifact
        attempts = 0

        async def _racing_commit(
            session: object,
            image_id: uuid.UUID,
            expected_rev: int,
            write_fn: object,
        ) -> bool:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                # Commit a newer enhanced revision right before attempt 1 writes.
                (cache_dir / "enhanced_preview.jpg").write_bytes(red_jpg.getvalue())
                async with sess_rec.state_lock:
                    rec = sess_rec.images[image_id]
                    rec.has_enhanced = True
                    rec.has_thumbnail = False
                    rec.state_revision += 1
            return await real_commit(session, image_id, expected_rev, write_fn)  # type: ignore[arg-type]

        monkeypatch.setattr(
            app.state.session_manager, "commit_thumbnail_artifact", _racing_commit
        )

        resp = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail")
        assert resp.status_code == 200
        assert attempts == 2
        px = np.array(Image.open(io.BytesIO(resp.content)).convert("RGB"))
        # Must be red (fresh enhanced preview), NOT green (stale attempt 1)!
        assert float(px[:, :, 0].mean()) > 180.0
        assert float(px[:, :, 1].mean()) < 60.0


def test_thumbnail_commit_rejected_on_active_batch_returns_409(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid, iid = _create_session_and_upload(client)
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        thumb_path = sess_rec.work_dir / iid / "thumbnail.jpg"
        real_commit = app.state.session_manager.commit_thumbnail_artifact

        async def _claim_then_commit(
            session: object,
            image_id: uuid.UUID,
            expected_rev: int,
            write_fn: object,
        ) -> bool:
            async with sess_rec.state_lock:
                sess_rec.images[image_id].active_batch_id = uuid.uuid4()
            return await real_commit(session, image_id, expected_rev, write_fn)  # type: ignore[arg-type]

        monkeypatch.setattr(
            app.state.session_manager, "commit_thumbnail_artifact", _claim_then_commit
        )

        resp = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail")
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "image_processing"
        assert not thumb_path.exists()


def test_concurrent_enhance_and_thumbnail_no_stale_cache(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # Vivid blue document so grayscale enhancement is unambiguously distinct.
        blue_doc = _make_png_bytes(width=500, height=360, color=(20, 40, 220))
        sid, iid = _create_session_and_upload(client, data=blue_doc)
        sc = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": [[20, 20], [480, 20], [480, 340], [20, 340]]},
        )
        assert sc.status_code == 200
        rev_after_scan = (
            app.state.session_manager._sessions[uuid.UUID(sid)]
            .images[uuid.UUID(iid)]
            .state_revision
        )

        # Warm initial thumbnail from blue warped preview
        warm = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail")
        assert warm.status_code == 200
        warm_px = np.array(Image.open(io.BytesIO(warm.content)).convert("RGB"))
        assert float(warm_px[:, :, 2].mean() - warm_px[:, :, 0].mean()) > 100.0

        def _do_enhance() -> int:
            return client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                json={"mode": "grayscale"},
            ).status_code

        def _do_thumb() -> int:
            return client.get(
                f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail"
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_enh = pool.submit(_do_enhance)
            f_th = pool.submit(_do_thumb)
            assert f_enh.result(timeout=10.0) == 200
            assert f_th.result(timeout=10.0) in (200, 409)

        img = app.state.session_manager._sessions[uuid.UUID(sid)].images[uuid.UUID(iid)]
        assert img.has_enhanced is True
        assert img.state_revision == rev_after_scan + 1

        # Subsequent thumbnail fetch MUST reflect grayscale enhanced preview.
        after = client.get(f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail")
        assert after.status_code == 200
        after_px = np.array(Image.open(io.BytesIO(after.content)).convert("RGB"))
        assert abs(float(after_px[:, :, 2].mean() - after_px[:, :, 0].mean())) < 15.0
