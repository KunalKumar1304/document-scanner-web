"""Phase 8 Stage 6 end-to-end integration, concurrency & failure QA tests.

Covers PHASE8_IMPLEMENTATION_PLAN.md v2.3 §9.1 scenarios 1–3, 5–12, 14,
§11 Level 2 synthetic camera capture integration, and Phase 7 protection /
explicit exclusion invariants (SRS v1.3).
"""

from __future__ import annotations

import asyncio
import io
import re
import threading
import time
import uuid
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.scanning import (
    ExportOutcomeCoordinator,
)
from app.api.scanning import (
    process_single_image_pipeline as real_pipeline,
)
from app.api.scanning import (
    write_multipage_pdf as real_write_pdf,
)
from app.api.sessions import CallableCompletionToken, _run_thread_holding_lease
from app.core.config import Settings
from app.core.errors import GatewayTimeoutError
from app.export import ExportCancelledError, ExportPageInput, write_bulk_zip
from app.main import create_app
from app.services.session_manager import StoredExportRecord


# ---------------------------------------------------------------------------
# Helpers & Independent PDF 1.4 structural validator
# ---------------------------------------------------------------------------
def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        temp_storage_root=tmp_path / "storage",
        enforce_windows_acl=False,
        **overrides,  # type: ignore[arg-type]
    )


def _make_doc_bytes(
    width: int = 600,
    height: int = 440,
    *,
    fmt: str = "PNG",
    bg: tuple[int, int, int] = (30, 30, 30),
    page: tuple[int, int, int] = (245, 245, 245),
) -> bytes:
    canvas = np.full((height, width, 3), bg, dtype=np.uint8)
    mx, my = width // 8, height // 8
    cv2.rectangle(canvas, (mx, my), (width - mx, height - my), page, thickness=-1)
    cv2.rectangle(
        canvas, (mx + 25, my + 30), (width - mx - 25, my + 55), (25, 25, 25), -1
    )
    cv2.rectangle(
        canvas, (mx + 25, my + 80), (width - mx - 60, my + 105), (40, 40, 40), -1
    )
    ext = ".jpg" if fmt.upper() == "JPEG" else ".png"
    ok, buf = cv2.imencode(ext, canvas)
    assert ok
    return buf.tobytes()


def _create_session(client: TestClient) -> str:
    r = client.post("/api/v1/sessions")
    assert r.status_code == 201, r.text
    return r.json()["session_id"]


def _upload_image(
    client: TestClient,
    sid: str,
    data: bytes | None = None,
    filename: str = "doc.png",
    content_type: str = "image/png",
) -> str:
    payload = data if data is not None else _make_doc_bytes()
    r = client.post(
        f"/api/v1/sessions/{sid}/images",
        files={"file": (filename, payload, content_type)},
    )
    assert r.status_code == 201, r.text
    return r.json()["image_id"]


def _wait_for_batch_terminal(
    client: TestClient,
    sid: str,
    bid: str,
    *,
    timeout: float = 30.0,
) -> dict:
    terminal = {"completed", "completed_with_errors", "failed", "cancelled"}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"/api/v1/sessions/{sid}/batches/{bid}")
        assert r.status_code == 200, r.text
        data = r.json()
        if data["status"] in terminal:
            return data
        time.sleep(0.02)
    raise AssertionError(f"Batch {bid} did not reach terminal state in {timeout}s")


def _dir_size_bytes(root: Path) -> int:
    if not root.exists():
        return 0
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def _find_tmp_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return [p for p in root.rglob(".tmp_*") if p.is_file()]


def validate_pdf_14_structure(
    pdf_bytes: bytes,
    *,
    expected_pages: int,
) -> list[dict[str, object]]:
    """Independent stdlib PDF 1.4 parser verifying xref, objects, streams & boxes."""
    assert pdf_bytes.startswith(b"%PDF-1.4\n"), "Missing %PDF-1.4 header"
    assert pdf_bytes.rstrip().endswith(b"%%EOF"), "Missing %%EOF trailer"

    m_sx = re.search(rb"startxref\s+(\d+)\s+%%EOF", pdf_bytes)
    assert m_sx is not None, "Missing startxref"
    xref_off = int(m_sx.group(1))
    assert pdf_bytes[xref_off : xref_off + 5] == b"xref\n", "Bad startxref offset"

    trailer_pos = pdf_bytes.index(b"trailer\n", xref_off)
    xref_block = pdf_bytes[xref_off:trailer_pos]
    lines = xref_block.splitlines(keepends=True)
    header_parts = lines[1].strip().split()
    first_id, count = int(header_parts[0]), int(header_parts[1])
    assert first_id == 0
    assert len(lines[2:]) == count, "xref entry count mismatch"

    offsets: dict[int, int] = {}
    for idx, entry in enumerate(lines[2:]):
        assert len(entry) == 20, f"xref[{idx}] len={len(entry)} != 20"
        off_s, gen_s, flag = entry[:10], entry[11:16], entry[17:18]
        assert flag in (b"f", b"n")
        if flag == b"n":
            off = int(off_s)
            assert int(gen_s) == 0
            offsets[idx] = off
            prefix = f"{idx} 0 obj\n".encode("ascii")
            assert pdf_bytes[off : off + len(prefix)] == prefix

    trailer_block = pdf_bytes[trailer_pos : m_sx.start()]
    m_size = re.search(rb"/Size\s+(\d+)", trailer_block)
    m_root = re.search(rb"/Root\s+(\d+)\s+0\s+R", trailer_block)
    assert m_size and int(m_size.group(1)) == count
    assert m_root and int(m_root.group(1)) in offsets

    obj_bodies: dict[int, bytes] = {}
    for obj_id, off in offsets.items():
        end_pos = pdf_bytes.index(b"\nendobj\n", off)
        obj_bodies[obj_id] = pdf_bytes[off:end_pos]

    for obj_id, body in obj_bodies.items():
        dict_part = body.split(b"\nstream\n", 1)[0]
        for ref_m in re.finditer(rb"\b(\d+)\s+0\s+R\b", dict_part):
            ref_id = int(ref_m.group(1))
            assert ref_id in obj_bodies, f"Obj {obj_id} dangling ref {ref_id} 0 R"

    root_id = int(m_root.group(1))
    m_pages_ref = re.search(rb"/Pages\s+(\d+)\s+0\s+R", obj_bodies[root_id])
    assert m_pages_ref is not None
    pages_obj = obj_bodies[int(m_pages_ref.group(1))]
    m_cnt = re.search(rb"/Count\s+(\d+)", pages_obj)
    assert m_cnt and int(m_cnt.group(1)) == expected_pages
    m_kids = re.search(rb"/Kids\s*\[\s*([^\]]+)\]", pages_obj)
    assert m_kids is not None
    kid_ids = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", m_kids.group(1))]
    assert len(kid_ids) == expected_pages

    parsed_pages: list[dict[str, object]] = []
    for kid in kid_ids:
        pbody = obj_bodies[kid]
        m_mb = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([0-9.]+)\s+([0-9.]+)\s*\]", pbody)
        m_im = re.search(rb"/Im0\s+(\d+)\s+0\s+R", pbody)
        m_co = re.search(rb"/Contents\s+(\d+)\s+0\s+R", pbody)
        assert m_mb and m_im and m_co

        page_w = float(m_mb.group(1))
        page_h = float(m_mb.group(2))

        im_body = obj_bodies[int(m_im.group(1))]
        im_hdr, im_rest = im_body.split(b"\nstream\n", 1)
        im_stream = im_rest.rsplit(b"\nendstream", 1)[0]
        w_px = int(re.search(rb"/Width\s+(\d+)", im_hdr).group(1))  # type: ignore[union-attr]
        h_px = int(re.search(rb"/Height\s+(\d+)", im_hdr).group(1))  # type: ignore[union-attr]
        bpc = int(re.search(rb"/BitsPerComponent\s+(\d+)", im_hdr).group(1))  # type: ignore[union-attr]
        length = int(re.search(rb"/Length\s+(\d+)", im_hdr).group(1))  # type: ignore[union-attr]
        cs = re.search(rb"/ColorSpace\s+(/[A-Za-z]+)", im_hdr).group(1).decode()  # type: ignore[union-attr]
        flt = re.search(rb"/Filter\s+(/[A-Za-z]+)", im_hdr).group(1).decode()  # type: ignore[union-attr]
        assert bpc == 8
        assert length == len(im_stream)

        if flt == "/FlateDecode":
            raw = zlib.decompress(im_stream)
            ch = 3 if cs == "/DeviceRGB" else 1
            assert len(raw) == w_px * h_px * ch
            decoded = Image.frombytes("RGB" if ch == 3 else "L", (w_px, h_px), raw)
        else:
            assert flt == "/DCTDecode"
            decoded = Image.open(io.BytesIO(im_stream))
            decoded.load()
            assert decoded.size == (w_px, h_px)
        decoded.close()

        c_body = obj_bodies[int(m_co.group(1))]
        c_hdr, c_rest = c_body.split(b"\nstream\n", 1)
        c_stream = c_rest.rsplit(b"\nendstream", 1)[0]
        assert int(re.search(rb"/Length\s+(\d+)", c_hdr).group(1)) == len(c_stream)  # type: ignore[union-attr]
        c_text = c_stream.decode("ascii")
        m_cm = re.search(
            r"([0-9.]+)\s+0\s+0\s+([0-9.]+)\s+(-?[0-9.]+)\s+(-?[0-9.]+)\s+cm",
            c_text,
        )
        assert m_cm is not None
        draw_w_pt = float(m_cm.group(1))
        draw_h_pt = float(m_cm.group(2))
        parsed_pages.append(
            {
                "page_w_pt": page_w,
                "page_h_pt": page_h,
                "embedded_w_px": w_px,
                "embedded_h_px": h_px,
                "draw_w_pt": draw_w_pt,
                "draw_h_pt": draw_h_pt,
                "eff_dpi_x": (w_px / (draw_w_pt / 72.0)) if draw_w_pt > 0 else 0.0,
                "eff_dpi_y": (h_px / (draw_h_pt / 72.0)) if draw_h_pt > 0 else 0.0,
                "color_space": cs,
                "filter": flt,
                "has_clip": "re W n" in c_text,
            }
        )
    return parsed_pages


# ---------------------------------------------------------------------------
# Scenario 1: Multiple concurrent sessions + zero leakage + /health latency
# ---------------------------------------------------------------------------
def test_s01_concurrent_sessions_isolation_and_health_latency(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    doc_payload = _make_doc_bytes(560, 400)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sessions = [_create_session(client) for _ in range(5)]

        def _session_workflow(sid: str) -> tuple[str, list[str], list[str]]:
            up = client.post(
                f"/api/v1/sessions/{sid}/images/batch",
                files=[
                    ("files", ("a.png", doc_payload, "image/png")),
                    ("files", ("b.png", doc_payload, "image/png")),
                ],
            )
            assert up.status_code == 200, up.text
            iids = [r["image"]["image_id"] for r in up.json()["results"]]
            assert len(iids) == 2

            sub = client.post(
                f"/api/v1/sessions/{sid}/batches",
                json={"image_ids": iids, "add_to_pages": True},
            )
            assert sub.status_code == 202, sub.text
            final = _wait_for_batch_terminal(client, sid, sub.json()["batch_id"])
            assert final["status"] in {"completed", "completed_with_errors"}
            assert final["is_provisional"] is True

            pg = client.get(f"/api/v1/sessions/{sid}/pages")
            assert pg.status_code == 200
            pids = [p["page_id"] for p in pg.json()["pages"]]
            assert len(pids) == 2

            reord = client.put(
                f"/api/v1/sessions/{sid}/pages",
                json={"action": "reorder", "page_order": list(reversed(pids))},
            )
            assert reord.status_code == 200
            assert [p["page_id"] for p in reord.json()["pages"]] == list(reversed(pids))
            return sid, iids, pids

        health_latencies_ms: list[float] = []
        stop_probe = threading.Event()

        def _probe_health() -> None:
            while not stop_probe.is_set():
                t0 = time.perf_counter()
                resp = client.get("/api/v1/health")
                dt_ms = (time.perf_counter() - t0) * 1000.0
                assert resp.status_code == 200
                health_latencies_ms.append(dt_ms)
                time.sleep(0.01)

        probe_t = threading.Thread(target=_probe_health, daemon=True)
        probe_t.start()
        try:
            with ThreadPoolExecutor(max_workers=5) as pool:
                results = list(pool.map(_session_workflow, sessions))
        finally:
            stop_probe.set()
            probe_t.join(timeout=2.0)

        assert health_latencies_ms
        # Assert every individual /health probe stayed under 50 ms (not median only).
        health_latencies_ms.sort()
        max_ms = health_latencies_ms[-1]
        median_ms = health_latencies_ms[len(health_latencies_ms) // 2]
        assert max_ms < 50.0, (
            f"Max /health latency {max_ms:.2f} ms >= 50 ms "
            f"(median={median_ms:.2f} ms, n={len(health_latencies_ms)})"
        )

        # Strict cross-session isolation checks.
        s0, iids0, pids0 = results[0]
        s1, iids1, pids1 = results[1]
        assert set(iids0).isdisjoint(iids1)
        assert set(pids0).isdisjoint(pids1)
        cross_add = client.put(
            f"/api/v1/sessions/{s0}/pages",
            json={"action": "add", "image_ids": [iids1[0]]},
        )
        assert cross_add.status_code == 404
        cross_rm = client.put(
            f"/api/v1/sessions/{s0}/pages",
            json={"action": "remove", "page_ids": [pids1[0]]},
        )
        assert cross_rm.status_code == 404


# ---------------------------------------------------------------------------
# Scenario 2 & 3: Active-batch cap (429) & worker_concurrency=2 bound
# ---------------------------------------------------------------------------
def test_s02_s03_batch_capacity_and_worker_concurrency_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = threading.Lock()
    active_calls = 0
    peak_calls = 0
    entered = threading.Event()
    release = threading.Event()

    def _instrumented_pipeline(*args: object, **kwargs: object) -> object:
        nonlocal active_calls, peak_calls
        with lock:
            active_calls += 1
            peak_calls = max(peak_calls, active_calls)
            if active_calls >= 2:
                entered.set()
        try:
            release.wait(timeout=10.0)
            return real_pipeline(*args, **kwargs)  # type: ignore[arg-type]
        finally:
            with lock:
                active_calls -= 1

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline",
        _instrumented_pipeline,
    )

    app = create_app(_make_settings(tmp_path))
    doc_payload = _make_doc_bytes(480, 360)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        ids = [_upload_image(client, sid, doc_payload, f"d{i}.png") for i in range(21)]

        # Submit 2 concurrent 10-page batches (max_active_batches_per_session=2).
        b1 = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": ids[:10], "add_to_pages": True},
        )
        b2 = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": ids[10:20], "add_to_pages": True},
        )
        assert b1.status_code == 202, b1.text
        assert b2.status_code == 202, b2.text
        bid1, bid2 = b1.json()["batch_id"], b2.json()["batch_id"]

        assert entered.wait(timeout=5.0)
        # 3rd active batch in same session -> 429 batch_capacity_exceeded.
        b3 = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": [ids[20]]},
        )
        assert b3.status_code == 429, b3.text
        assert b3.json()["error"]["code"] == "batch_capacity_exceeded"

        # Poll both batches and list endpoint while blocked (must stay responsive).
        p1 = client.get(f"/api/v1/sessions/{sid}/batches/{bid1}")
        p2 = client.get(f"/api/v1/sessions/{sid}/batches/{bid2}")
        plist = client.get(f"/api/v1/sessions/{sid}/batches")
        assert p1.status_code == 200 and p2.status_code == 200
        assert plist.status_code == 200
        assert plist.json()["total_batches"] == 2
        for poll_data in (p1.json(), p2.json()):
            assert poll_data["status"] in {"queued", "processing"}
            assert poll_data["is_provisional"] is True
            prog = poll_data["progress"]
            assert prog["total_items"] == 10
            assert prog["completed_count"] == 0
            assert prog["processing_count"] + prog["queued_count"] == 10

        release.set()
        f1 = _wait_for_batch_terminal(client, sid, bid1)
        f2 = _wait_for_batch_terminal(client, sid, bid2)
        assert f1["progress"]["total_items"] == 10
        assert f2["progress"]["total_items"] == 10
        assert peak_calls <= 2, f"Exceeded worker_concurrency=2: peak={peak_calls}"
        assert len(client.get(f"/api/v1/sessions/{sid}/pages").json()["pages"]) == 20


# ---------------------------------------------------------------------------
# Scenario 5: Concurrent lazy thumbnail generation (<= 320 px, rot=90)
# ---------------------------------------------------------------------------
def test_s05_concurrent_thumbnails_cold_and_warm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.sessions import encode_preview_jpeg as real_encode_thumb

    encode_lock = threading.Lock()
    encode_calls = 0

    def _spy_encode(*args: object, **kwargs: object) -> bytes:
        nonlocal encode_calls
        with encode_lock:
            encode_calls += 1
        return real_encode_thumb(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.api.sessions.encode_preview_jpeg", _spy_encode)

    app = create_app(_make_settings(tmp_path))
    doc_payload = _make_doc_bytes(800, 600)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        iids = [_upload_image(client, sid, doc_payload, f"t{i}.png") for i in range(6)]
        # Use single-image /scan so has_thumbnail starts False (truly cold cache;
        # batch_service pre-warms thumbnails via include_thumbnail=True).
        for iid in iids:
            sc = client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/scan",
                json={"corners": [[20, 20], [780, 20], [780, 580], [20, 580]]},
            )
            assert sc.status_code == 200, sc.text
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        for iid in iids:
            assert sess_rec.images[uuid.UUID(iid)].has_thumbnail is False

        def _fetch(idx: int) -> tuple[int, int, int, int]:
            iid = iids[idx % len(iids)]
            rot = 90 if idx % 2 else 0
            r = client.get(
                f"/api/v1/sessions/{sid}/images/{iid}?variant=thumbnail&rot={rot}&rev=1"
            )
            assert r.status_code == 200, f"Unexpected {r.status_code}: {r.text}"
            with Image.open(io.BytesIO(r.content)) as im:
                assert im.format == "JPEG"
                return r.status_code, rot, im.width, im.height

        # Cold concurrent wave: commit_thumbnail_artifact guarantees atomic
        # revision-guarded commit (not single-flight cold coalescing), so we
        # verify every response is valid and every image caches a thumbnail.
        with ThreadPoolExecutor(max_workers=10) as pool:
            futs = [pool.submit(_fetch, i) for i in range(12)]
            cold_outcomes = [f.result() for f in as_completed(futs)]
        assert len(cold_outcomes) == 12
        assert encode_calls >= 6
        for iid in iids:
            assert sess_rec.images[uuid.UUID(iid)].has_thumbnail is True

        # Warm concurrent wave MUST hit cached thumbnails with zero re-encoding.
        with encode_lock:
            encode_calls = 0
        with ThreadPoolExecutor(max_workers=10) as pool:
            futs = [pool.submit(_fetch, i) for i in range(30)]
            warm_outcomes = [f.result() for f in as_completed(futs)]

        assert len(warm_outcomes) == 30
        assert encode_calls == 0, f"Expected 0 warm encodes, got {encode_calls}"
        for code, rot, w, h in [*cold_outcomes, *warm_outcomes]:
            assert code == 200
            assert max(w, h) <= 320
            if rot == 0:
                assert w >= h
            else:
                assert h >= w


# ---------------------------------------------------------------------------
# Scenario 6: Rate-limit burst returns 429 + Retry-After header
# ---------------------------------------------------------------------------
def test_s06_rate_limit_preserves_defaults_and_retry_after(tmp_path: Path) -> None:
    default_settings = Settings()
    assert default_settings.rate_limit_requests == 120
    assert default_settings.rate_limit_window_seconds == 60.0
    assert default_settings.max_concurrent_requests == 32

    # Low threshold instance verifies real 429 + Retry-After header semantics.
    app = create_app(_make_settings(tmp_path, rate_limit_requests=6))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        responses = [client.get(f"/api/v1/sessions/{sid}/pages") for _ in range(10)]
        limited = [r for r in responses if r.status_code == 429]
        assert limited, "Expected at least one 429 under burst"
        assert limited[0].json()["error"]["code"] == "rate_limited"
        hdrs = {k.lower(): v for k, v in limited[0].headers.items()}
        assert "retry-after" in hdrs
        retry_after = int(hdrs["retry-after"])
        assert 1 <= retry_after <= 60


# ---------------------------------------------------------------------------
# Scenario 7 & 8: Cancel queued/running + active_batch_id hold + DELETE drain
# ---------------------------------------------------------------------------
def test_s07_cancel_queued_and_running_preserves_ownership_until_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first_entered = threading.Event()
    release_first = threading.Event()
    seen_images: list[str] = []
    seen_lock = threading.Lock()

    def _gated_pipeline(*args: object, **kwargs: object) -> object:
        with seen_lock:
            idx = len(seen_images)
            seen_images.append(str(idx))
        if idx == 0:
            first_entered.set()
            release_first.wait(timeout=10.0)
        return real_pipeline(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline",
        _gated_pipeline,
    )

    app = create_app(_make_settings(tmp_path, worker_concurrency=1))
    doc_payload = _make_doc_bytes(440, 320)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        ids = [_upload_image(client, sid, doc_payload, f"c{i}.png") for i in range(4)]

        r1 = client.post(f"/api/v1/sessions/{sid}/batches", json={"image_ids": ids[:2]})
        r2 = client.post(f"/api/v1/sessions/{sid}/batches", json={"image_ids": ids[2:]})
        assert r1.status_code == 202 and r2.status_code == 202
        b1, b2 = r1.json()["batch_id"], r2.json()["batch_id"]

        assert first_entered.wait(timeout=5.0)
        # Cancel queued b2 -> stops cleanly without executing items.
        c2 = client.post(f"/api/v1/sessions/{sid}/batches/{b2}/cancel")
        assert c2.status_code == 200
        # Cancel running b1 -> ownership stays held until native callable exits.
        c1 = client.post(f"/api/v1/sessions/{sid}/batches/{b1}/cancel")
        assert c1.status_code == 200

        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        assert sess_rec.images[uuid.UUID(ids[0])].active_batch_id is not None

        release_first.set()
        f1 = _wait_for_batch_terminal(client, sid, b1)
        f2 = _wait_for_batch_terminal(client, sid, b2)
        assert f1["status"] == "cancelled"
        assert f2["status"] == "cancelled"
        assert f2["progress"]["completed_count"] == 0
        for iid in ids:
            assert sess_rec.images[uuid.UUID(iid)].active_batch_id is None


def test_s08_delete_session_while_batch_active_returns_409_or_drains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = threading.Event()
    release = threading.Event()
    exited = threading.Event()

    def _blocked_pipeline(*args: object, **kwargs: object) -> object:
        entered.set()
        try:
            release.wait(timeout=10.0)
            return real_pipeline(*args, **kwargs)  # type: ignore[arg-type]
        finally:
            exited.set()

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline",
        _blocked_pipeline,
    )

    app = create_app(_make_settings(tmp_path, session_cleanup_grace_seconds=0.15))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        iid = _upload_image(client, sid)
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        sess_dir = sess_rec.session_dir
        sub = client.post(f"/api/v1/sessions/{sid}/batches", json={"image_ids": [iid]})
        assert sub.status_code == 202
        bid = sub.json()["batch_id"]
        assert entered.wait(timeout=5.0)

        try:
            # While blocked beyond cleanup grace, DELETE returns 409
            # session_cleanup_pending and concurrent reads see session_closing.
            del_pending = client.delete(f"/api/v1/sessions/{sid}")
            assert del_pending.status_code == 409
            assert del_pending.json()["error"]["code"] == "session_cleanup_pending"
            assert sess_dir.exists()
            assert sess_rec.active_ops >= 1

            closing_read = client.get(f"/api/v1/sessions/{sid}/batches/{bid}")
            assert closing_read.status_code == 409
            assert closing_read.json()["error"]["code"] == "session_closing"
        finally:
            release.set()

        assert exited.wait(timeout=5.0)
        # Once native callable exits and ops drain, DELETE succeeds (200).
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            d_ok = client.delete(f"/api/v1/sessions/{sid}")
            if d_ok.status_code == 200:
                break
            assert d_ok.status_code == 409, d_ok.text
            time.sleep(0.02)
        else:
            raise AssertionError("Session delete did not succeed after drain")
        assert not sess_dir.exists()


# ---------------------------------------------------------------------------
# Scenario 9: Export snapshot isolation & survival after source DELETE
# ---------------------------------------------------------------------------
def test_s09_export_snapshot_isolation_and_post_delete_survival(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = threading.Event()
    release = threading.Event()

    def _blocked_pdf(*args: object, **kwargs: object) -> object:
        entered.set()
        release.wait(timeout=10.0)
        return real_write_pdf(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.api.scanning.write_multipage_pdf", _blocked_pdf)

    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        # Distinct warm-red page (BGR=(40, 60, 220)) lets us verify snapshot fidelity.
        iid = _upload_image(
            client,
            sid,
            _make_doc_bytes(500, 380, bg=(20, 20, 20), page=(40, 60, 220)),
        )
        sc = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": [[10, 10], [490, 10], [490, 370], [10, 370]]},
        )
        assert sc.status_code == 200
        pg = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "add", "image_ids": [iid]},
        )
        assert pg.status_code == 200
        pid = pg.json()["pages"][0]["page_id"]

        with ThreadPoolExecutor(max_workers=1) as pool:
            exp_fut = pool.submit(
                client.post,
                f"/api/v1/sessions/{sid}/export",
                json={"page_ids": [pid], "format": "pdf", "dpi": 150},
            )
            assert entered.wait(timeout=5.0)
            try:
                # Mutating operations MUST be rejected with 409 export_in_progress.
                r_corners = client.put(
                    f"/api/v1/sessions/{sid}/images/{iid}/corners",
                    json={"corners": [[20, 20], [480, 20], [480, 360], [20, 360]]},
                )
                r_scan = client.post(
                    f"/api/v1/sessions/{sid}/images/{iid}/scan", json={}
                )
                r_enh = client.post(
                    f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                    json={"mode": "grayscale"},
                )
                r_del = client.delete(f"/api/v1/sessions/{sid}/images/{iid}")
                for resp in (r_corners, r_scan, r_enh, r_del):
                    assert resp.status_code == 409, (
                        f"Expected 409, got {resp.status_code}"
                    )
                    assert resp.json()["error"]["code"] == "export_in_progress"
            finally:
                release.set()
            exp_resp = exp_fut.result()

        assert exp_resp.status_code == 201, exp_resp.text
        exp_id = exp_resp.json()["export_id"]

        # Mutate image to grayscale AFTER export finishes, then delete source;
        # finalized PDF MUST still contain the original warm-red snapshot!
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images/{iid}/enhance",
                json={"mode": "grayscale"},
            ).status_code
            == 200
        )
        assert client.delete(f"/api/v1/sessions/{sid}/images/{iid}").status_code == 200
        dl = client.get(f"/api/v1/sessions/{sid}/exports/{exp_id}")
        assert dl.status_code == 200
        parsed = validate_pdf_14_structure(dl.content, expected_pages=1)
        assert len(parsed) == 1
        assert parsed[0]["color_space"] == "/DeviceRGB"
        # Extract embedded JPEG/Flate center pixel and confirm red >> blue.
        m_im = re.search(rb"3 0 obj\n(.*?)\nstream\n(.*?)\nendstream", dl.content, re.S)
        assert m_im is not None
        with Image.open(io.BytesIO(m_im.group(2))) as embedded:
            r_px, _g_px, b_px = embedded.convert("RGB").getpixel(
                (embedded.width // 2, embedded.height // 2)
            )
        assert r_px - b_px > 100, f"Snapshot lost color fidelity: R={r_px}, B={b_px}"


# ---------------------------------------------------------------------------
# Scenario 10: Mixed PNG modes, orientations, DPI, fit modes & no upsampling
# ---------------------------------------------------------------------------
def test_s10_pdf_structural_all_modes_dpi_fit_and_no_upsampling(tmp_path: Path) -> None:
    fixtures: list[tuple[str, Image.Image, int]] = []
    fixtures.append(("rgb.png", Image.new("RGB", (320, 240), (200, 120, 80)), 0))
    fixtures.append(("gray.png", Image.new("L", (240, 320), 140), 90))
    fixtures.append(("bin.png", Image.new("1", (300, 200), 1), 0))
    rgba = Image.new("RGBA", (220, 300), (20, 140, 220, 128))
    fixtures.append(("rgba.png", rgba, 0))
    la = Image.new("LA", (260, 200), (80, 100))
    fixtures.append(("la.png", la, 180))
    pal = Image.new("P", (240, 180))
    pal.putpalette([i % 256 for i in range(768)])
    fixtures.append(("pal.png", pal, 0))
    pal_trns = Image.new("P", (240, 180))
    pal_trns.putpalette([255, 0, 0] + [0, 255, 0] * 255)
    pal_trns.info["transparency"] = 0
    fixtures.append(("pal_trns.png", pal_trns, 0))
    arr16 = np.full((200, 260), 40000, dtype=np.uint16)
    fixtures.append(("u16.png", Image.fromarray(arr16), 270))

    inputs: list[ExportPageInput] = []
    src_dims: list[tuple[int, int]] = []
    for name, img, rot in fixtures:
        p = tmp_path / name
        save_kwargs = {"transparency": 0} if name == "pal_trns.png" else {}
        img.save(p, format="PNG", **save_kwargs)
        eff_w, eff_h = (img.height, img.width) if rot in (90, 270) else img.size
        src_dims.append((eff_w, eff_h))
        inputs.append(ExportPageInput(source_path=p, rotation_deg=rot, stem=name))

    for page_size in ("a4", "letter", "id_card", "auto", "original"):
        for dpi in (150, 200, 300):
            for fit_mode in ("contain", "cover", "stretch"):
                out_pdf = tmp_path / f"{page_size}_{dpi}_{fit_mode}.pdf"
                res = real_write_pdf(
                    inputs,
                    out_pdf,
                    page_size=page_size,  # type: ignore[arg-type]
                    dpi=dpi,
                    fit_mode=fit_mode,  # type: ignore[arg-type]
                    compression="flate",
                )
                assert res.page_count == len(inputs)
                parsed = validate_pdf_14_structure(
                    out_pdf.read_bytes(), expected_pages=len(inputs)
                )
                for idx, pmeta in enumerate(parsed):
                    src_w, src_h = src_dims[idx]
                    # Strictly enforce NO raster upsampling on any placement mode.
                    assert int(pmeta["embedded_w_px"]) <= src_w  # type: ignore[arg-type]
                    assert int(pmeta["embedded_h_px"]) <= src_h  # type: ignore[arg-type]
                    if fit_mode == "cover" and page_size not in ("auto", "original"):
                        assert pmeta["has_clip"] is True
                assert not _find_tmp_files(tmp_path)


# ---------------------------------------------------------------------------
# Scenario 11: 20-page bulk ZIP (STORED jpeg, DEFLATED png, dedupe, safety)
# ---------------------------------------------------------------------------
def test_s11_bulk_zip_20_pages_compression_collision_and_safety(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    doc_payload = _make_doc_bytes(480, 360)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = _create_session(client)
        ids = [_upload_image(client, sid, doc_payload, f"z{i}.png") for i in range(20)]
        sub = client.post(
            f"/api/v1/sessions/{sid}/batches",
            json={"image_ids": ids, "add_to_pages": True},
        )
        assert sub.status_code == 202
        bid = sub.json()["batch_id"]
        final = _wait_for_batch_terminal(client, sid, bid)
        assert final["status"] in {"completed", "completed_with_errors"}

        for item_fmt, expected_comp in (
            ("jpeg", zipfile.ZIP_STORED),
            ("png", zipfile.ZIP_DEFLATED),
        ):
            exp = client.post(
                f"/api/v1/sessions/{sid}/export",
                json={
                    "batch_id": bid,
                    "format": "zip",
                    "item_format": item_fmt,
                    "filename": "CON.txt",
                    "naming_pattern": "{prefix}",
                },
            )
            assert exp.status_code == 201, exp.text
            assert exp.json()["page_count"] == 20
            # Reserved device name CON.txt must be sanitized.
            assert not exp.json()["filename"].upper().startswith("CON")

            dl = client.get(f"/api/v1/sessions/{sid}/exports/{exp.json()['export_id']}")
            assert dl.status_code == 200
            with zipfile.ZipFile(io.BytesIO(dl.content), "r") as zf:
                assert zf.testzip() is None
                infos = zf.infolist()
                assert len(infos) == 20
                names = [i.filename for i in infos]
                # Genuine duplicate-stem collisions ({prefix} x 20) dedupe uniquely.
                assert len(set(names)) == 20
                for info in infos:
                    assert info.compress_type == expected_comp
                    assert ".." not in info.filename
                    assert "/" not in info.filename
                    assert "\\" not in info.filename

    # Direct writer check: duplicate stems, Zip-Slip traversal, and reserved names.
    src_p = tmp_path / "dup_src.png"
    src_p.write_bytes(doc_payload)
    coll_zip = tmp_path / "collision.zip"
    write_bulk_zip(
        [
            ExportPageInput(source_path=src_p, rotation_deg=0, stem="same"),
            ExportPageInput(source_path=src_p, rotation_deg=0, stem="same"),
            ExportPageInput(source_path=src_p, rotation_deg=0, stem="../evil\\path"),
            ExportPageInput(source_path=src_p, rotation_deg=0, stem="CON.txt"),
        ],
        coll_zip,
        naming_pattern="{prefix}",
    )
    with zipfile.ZipFile(coll_zip, "r") as zf:
        assert zf.testzip() is None
        cnames = zf.namelist()
        assert len(cnames) == 4
        assert len(set(cnames)) == 4
        for name in cnames:
            assert ".." not in name and "/" not in name and "\\" not in name
            assert not name.upper().startswith("CON.")


# ---------------------------------------------------------------------------
# Scenario 12: Temp cleanup, ExportOutcomeCoordinator races & fail-closed shutdown
# ---------------------------------------------------------------------------
def test_s12_temp_cleanup_fault_injection_and_coordinator_races(
    tmp_path: Path,
) -> None:
    src = tmp_path / "src.png"
    src.write_bytes(_make_doc_bytes(320, 240))
    page = ExportPageInput(source_path=src, rotation_deg=0, stem="doc")

    # Mid-PDF cancellation leaves zero .tmp_* files.
    out_pdf = tmp_path / "cancel.pdf"
    with pytest.raises(ExportCancelledError):
        real_write_pdf([page, page], out_pdf, cancel_check=lambda: True)
    assert not out_pdf.exists()
    assert not _find_tmp_files(tmp_path)

    # Mid-ZIP cancellation leaves zero .tmp_* files.
    out_zip = tmp_path / "cancel.zip"
    with pytest.raises(ExportCancelledError):
        write_bulk_zip([page, page], out_zip, cancel_check=lambda: True)
    assert not out_zip.exists()
    assert not _find_tmp_files(tmp_path)

    # Disk-write failure at publication cleans up .tmp_* and leaves no target file.
    def _fail_publish() -> bool:
        raise OSError("simulated disk error before publish")

    fail_pdf = tmp_path / "fail_publish.pdf"
    with pytest.raises(OSError, match="simulated disk error"):
        real_write_pdf([page], fail_pdf, before_publish=_fail_publish)
    assert not fail_pdf.exists()
    assert not _find_tmp_files(tmp_path)

    from datetime import UTC, datetime

    # Coordinator: cancel wins -> no publish.
    c1 = ExportOutcomeCoordinator(uuid.uuid4())
    assert c1.request_cancel() == "cancel_accepted"
    assert c1.begin_publish() is False
    assert c1.mark_cancelled() is True
    assert c1.state == "CANCELLED"

    def _stub_export_record(eid: uuid.UUID) -> StoredExportRecord:
        return StoredExportRecord(
            export_id=eid,
            stored_filename=f"{eid}.pdf",
            download_filename="doc.pdf",
            media_type="application/pdf",
            format="pdf",
            size_bytes=128,
            created_at=datetime.now(UTC),
            kind="multi_pdf",
            page_count=1,
        )

    # Coordinator: publish wins -> abandoned FS_PUBLISHED rolls back and unlinks file.
    eid2 = uuid.uuid4()
    target2 = tmp_path / "exp2.pdf"
    target2.write_bytes(b"%PDF-1.4\n")
    c2 = ExportOutcomeCoordinator(eid2)
    assert c2.begin_publish() is True
    assert c2.request_cancel() == "publication_in_progress"
    c2.mark_fs_published(_stub_export_record(eid2), target2)
    c2.release_outcome_wait()
    assert c2.try_claim_rollback() is True
    target2.unlink()
    c2.mark_rolled_back()
    assert c2.state == "ROLLED_BACK"
    assert not target2.exists()
    assert not _find_tmp_files(tmp_path)

    # Coordinator: COMMITTED retains artifact even on subsequent cancel request.
    eid3 = uuid.uuid4()
    c3 = ExportOutcomeCoordinator(eid3)
    assert c3.begin_publish() is True
    c3.mark_fs_published(_stub_export_record(eid3), tmp_path / "exp3.pdf")
    assert c3.mark_committed() is True
    assert c3.request_cancel() == "COMMITTED"
    assert c3.state == "COMMITTED"


def test_s12_fail_closed_shutdown_retains_active_lease_and_session_dir(
    tmp_path: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()

    async def _run() -> None:
        settings = _make_settings(tmp_path, worker_shutdown_grace_seconds=0.1)
        app = create_app(settings)
        async with app.router.lifespan_context(app):
            sess = await app.state.session_manager.create_session(
                owner_subject="local", owner_authenticated=False
            )
            sess_dir = sess.session_dir
            assert sess_dir.exists()
            token = CallableCompletionToken()
            await app.state.session_manager.acquire_operation(
                sess.session_id,
                owner_subject="local",
                is_operator=False,
            )
            transferred = False

            def _mark_transferred() -> None:
                nonlocal transferred
                transferred = True

            def _blocked_native() -> None:
                started.set()
                release.wait(timeout=5.0)

            task = asyncio.create_task(
                _run_thread_holding_lease(
                    _blocked_native,
                    manager=app.state.session_manager,
                    session_id=sess.session_id,
                    detached_tasks=app.state.detached_thread_tasks,
                    on_lease_transferred=_mark_transferred,
                    completion_token=token,
                    timeout_seconds=0.05,
                    timeout_message="blocked native callable",
                )
            )
            assert await asyncio.to_thread(started.wait, 2.0)
            with pytest.raises(GatewayTimeoutError):
                await task
            assert transferred is True
            assert not token.exited.is_set()
            assert sess.active_ops >= 1

        try:
            # Lifespan shutdown exited after grace overrun: fail-closed invariants hold.
            assert app.state.incomplete_shutdown is True
            assert app.state.incomplete_shutdown_details["pending_holder_count"] >= 1
            assert sess_dir.exists()
            assert sess.active_ops >= 1
        finally:
            release.set()

        # Release native callable; wait for token exit and holder task completion.
        assert token.exited.wait(timeout=3.0)
        pending = [t for t in app.state.detached_thread_tasks if not t.done()]
        if pending:
            await asyncio.wait(pending, timeout=3.0)
        assert sess.active_ops == 0
        await app.state.session_manager.stop()
        assert not sess_dir.exists()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Scenario 14: Queue saturation (worker_queue_max_size=32 -> 429 + Retry-After)
# ---------------------------------------------------------------------------
def test_s14_queue_saturation_returns_429_and_drains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    entered_count = 0
    entered_lock = threading.Lock()
    workers_busy = threading.Event()

    def _hold_pipeline(*args: object, **kwargs: object) -> object:
        nonlocal entered_count
        with entered_lock:
            entered_count += 1
            if entered_count >= 2:
                workers_busy.set()
        release.wait(timeout=15.0)
        return real_pipeline(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "app.services.batch_service.process_single_image_pipeline",
        _hold_pipeline,
    )

    app = create_app(_make_settings(tmp_path))
    doc_payload = _make_doc_bytes(320, 240)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert app.state.settings.worker_queue_max_size == 32
        assert app.state.settings.worker_concurrency == 2
        submitted: list[tuple[str, str]] = []
        saturated_resp = None

        assert app.state.settings.rate_limit_requests == 120
        try:
            # 2 active workers + 32 queued = 34 accepted; 35th MUST return 429.
            # Use 18 sessions x 1 batch upload (2 distinct images) = 36 slots
            # while staying comfortably under the 120 req/60s rate limit.
            for s_idx in range(18):
                sid = _create_session(client)
                up = client.post(
                    f"/api/v1/sessions/{sid}/images/batch",
                    files=[
                        ("files", (f"q_{s_idx}_a.png", doc_payload, "image/png")),
                        ("files", (f"q_{s_idx}_b.png", doc_payload, "image/png")),
                    ],
                )
                assert up.status_code == 200, up.text
                iids = [res["image"]["image_id"] for res in up.json()["results"]]
                for iid in iids:
                    r = client.post(
                        f"/api/v1/sessions/{sid}/batches",
                        json={"image_ids": [iid]},
                    )
                    if r.status_code == 202:
                        submitted.append((sid, r.json()["batch_id"]))
                    elif r.status_code == 429:
                        saturated_resp = r
                        break
                    else:
                        raise AssertionError(
                            f"Unexpected status {r.status_code}: {r.text}"
                        )
                    if len(submitted) == 2:
                        assert workers_busy.wait(timeout=5.0)
                if saturated_resp is not None:
                    break

            assert saturated_resp is not None, "Expected 429 job_queue_full saturation"
            assert saturated_resp.json()["error"]["code"] == "job_queue_full"
            hdrs = {k.lower(): v for k, v in saturated_resp.headers.items()}
            assert "retry-after" in hdrs
            assert int(hdrs["retry-after"]) >= 1
            expected_cap = (
                app.state.settings.worker_concurrency
                + app.state.settings.worker_queue_max_size
            )
            assert len(submitted) == expected_cap
        finally:
            release.set()

        # Verify all 34 accepted batches drain cleanly without tripping rate limit.
        terminal = {"completed", "completed_with_errors", "failed", "cancelled"}
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if all(
                app.state.session_manager._sessions[uuid.UUID(sid)]
                .batches[uuid.UUID(bid)]
                .status
                in terminal
                for sid, bid in submitted
            ):
                break
            time.sleep(0.05)
        else:
            raise AssertionError("Not all saturated batches drained within 30s")

        for sid, bid in submitted:
            st = (
                app.state.session_manager._sessions[uuid.UUID(sid)]
                .batches[uuid.UUID(bid)]
                .status
            )
            assert st in {"completed", "completed_with_errors"}


# ---------------------------------------------------------------------------
# §11 Level 2 (F04 camera blob integration), API-19 exclusions & OpenAPI surface
# ---------------------------------------------------------------------------
def test_f04_camera_blob_e2e_and_phase7_exclusions(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # Verify explicit Phase 8 + authorized Phase 9 route contracts (no OCR routes).
        openapi = client.get("/openapi.json").json()
        paths = openapi["paths"]
        expected_phase8_routes = {
            "/": {"get"},
            "/api/v1/health": {"get"},
            "/api/v1/ready": {"get"},
            "/api/v1/jobs/{job_id}": {"get"},
            "/api/v1/jobs/{job_id}/cancel": {"post"},
            "/api/v1/sessions": {"post"},
            "/api/v1/sessions/{session_id}": {"delete"},
            "/api/v1/sessions/{session_id}/batches": {"get", "post"},
            "/api/v1/sessions/{session_id}/batches/{batch_id}": {"get"},
            "/api/v1/sessions/{session_id}/batches/{batch_id}/cancel": {"post"},
            "/api/v1/sessions/{session_id}/batches/{batch_id}/retry": {"post"},
            "/api/v1/sessions/{session_id}/export": {"post"},
            "/api/v1/sessions/{session_id}/exports/{export_id}": {"get"},
            "/api/v1/sessions/{session_id}/images": {"post"},
            "/api/v1/sessions/{session_id}/images/batch": {"post"},
            "/api/v1/sessions/{session_id}/images/{image_id}": {"get", "delete"},
            "/api/v1/sessions/{session_id}/images/{image_id}/corners": {"put"},
            "/api/v1/sessions/{session_id}/images/{image_id}/detect": {"post"},
            "/api/v1/sessions/{session_id}/images/{image_id}/enhance": {"post"},
            "/api/v1/sessions/{session_id}/images/{image_id}/scan": {"post"},
            "/api/v1/sessions/{session_id}/jobs/{job_id}": {"get"},
            "/api/v1/sessions/{session_id}/jobs/{job_id}/cancel": {"post"},
            "/api/v1/sessions/{session_id}/pages": {"get", "put"},
        }
        expected_phase9_routes = {
            "/api/v1/sessions/{session_id}/images/{image_id}/quality": {"post"},
            "/api/v1/sessions/{session_id}/images/{image_id}/classify": {"post"},
        }
        for route_path, expected_methods in {
            **expected_phase8_routes,
            **expected_phase9_routes,
        }.items():
            assert route_path in paths, f"Missing expected route: {route_path}"
            actual_methods = {m.lower() for m in paths[route_path]}
            assert actual_methods == expected_methods, (
                f"Unexpected methods for {route_path}: {sorted(actual_methods)}"
            )
        assert not any("ocr" in p.lower() for p in paths)

        sid = _create_session(client)
        jpeg_blob = _make_doc_bytes(640, 480, fmt="JPEG")
        iid = _upload_image(client, sid, jpeg_blob, "capture.jpg", "image/jpeg")

        det = client.post(f"/api/v1/sessions/{sid}/images/{iid}/detect")
        assert det.status_code == 200
        assert det.json()["is_provisional"] is True

        sc = client.post(
            f"/api/v1/sessions/{sid}/images/{iid}/scan",
            json={"corners": det.json()["corners"]},
        )
        assert sc.status_code == 200

        pg = client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "add", "image_ids": [iid]},
        )
        assert pg.status_code == 200
        page = pg.json()["pages"][0]
        assert page["is_provisional"] is True

        th = client.get(page["thumbnail_url"])
        assert th.status_code == 200

        # searchable_pdf remains explicitly unavailable (Phase 10 excluded).
        ocr_exp = client.post(
            f"/api/v1/sessions/{sid}/export",
            json={"page_ids": [page["page_id"]], "format": "searchable_pdf"},
        )
        assert ocr_exp.status_code == 422
        assert ocr_exp.json()["error"]["code"] == "ocr_not_available"
        assert (
            _dir_size_bytes(
                app.state.session_manager._sessions[uuid.UUID(sid)].session_dir
            )
            > 0
        )
        assert not _find_tmp_files(
            app.state.session_manager._sessions[uuid.UUID(sid)].session_dir
        )
