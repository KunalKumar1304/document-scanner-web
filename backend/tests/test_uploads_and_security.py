"""Tests for upload validation, session isolation, Host/Origin/CSRF & rate limits."""

from __future__ import annotations

import asyncio
import io
import logging
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from app.core.config import Settings
from app.core.logging import StructuredJsonFormatter
from app.core.security import SecurityMiddleware, SlidingWindowRateLimiter
from app.main import create_app


def _make_image_bytes(
    fmt: str,
    size: tuple[int, int] = (40, 24),
    color: str = "blue",
    exif_orientation: int | None = None,
) -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    if fmt == "JPEG" and exif_orientation is not None:
        exif = img.getexif()
        exif[0x0112] = exif_orientation
        img.save(buf, format=fmt, exif=exif.tobytes())
    else:
        img.save(buf, format=fmt)
    return buf.getvalue()


def test_valid_image_uploads_and_cross_session_isolation(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        s1 = client.post("/api/v1/sessions").json()["session_id"]
        s2 = client.post("/api/v1/sessions").json()["session_id"]

        for fmt, ext, mime in (
            ("PNG", "png", "image/png"),
            ("JPEG", "jpg", "image/jpeg"),
            ("WEBP", "webp", "image/webp"),
        ):
            payload = _make_image_bytes(fmt)
            resp = client.post(
                f"/api/v1/sessions/{s1}/images",
                files={"file": (f"sample.{ext}", payload, mime)},
            )
            assert resp.status_code == 201
            body = resp.json()
            assert body["format"] == fmt
            assert body["width"] == 40
            assert body["height"] == 24
            image_id = body["image_id"]

            get_ok = client.get(f"/api/v1/sessions/{s1}/images/{image_id}")
            assert get_ok.status_code == 200
            assert get_ok.headers["content-type"].startswith(mime)

            assert (
                client.get(f"/api/v1/sessions/{s2}/images/{image_id}").status_code
                == 404
            )
            assert (
                client.delete(f"/api/v1/sessions/{s2}/images/{image_id}").status_code
                == 404
            )

        assert (
            client.delete(f"/api/v1/sessions/{s1}/images/{image_id}").status_code == 200
        )
        assert client.get(f"/api/v1/sessions/{s1}/images/{image_id}").status_code == 404


def test_exif_orientation_normalized_and_metadata_stripped(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        raw = _make_image_bytes("JPEG", size=(60, 30), exif_orientation=6)
        resp = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("photo.jpg", raw, "image/jpeg")},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["width"] == 30
        assert data["height"] == 60

        stored = client.get(data["preview_url"]).content
        with Image.open(io.BytesIO(stored)) as img:
            assert img.size == (30, 60)
            assert not img.getexif()


def test_invalid_signatures_and_disguised_files_rejected(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]

        bad_payloads = [
            ("evil.exe", b"MZ\x90\x00\x03\x00\x00\x00fake-pe", "image/png"),
            ("script.png", b"#!/bin/sh\necho pwned", "image/png"),
            ("xss.png", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "image/png"),
            ("doc.jpg", b"%PDF-1.7\nfake-pdf", "image/jpeg"),
            ("archive.webp", b"PK\x03\x04fake-zip", "image/webp"),
            ("elf.png", b"\x7fELF\x02\x01\x01\x00", "image/png"),
        ]
        for fname, content, ctype in bad_payloads:
            resp = client.post(
                f"/api/v1/sessions/{sid}/images",
                files={"file": (fname, content, ctype)},
            )
            assert resp.status_code == 415

        png_bytes = _make_image_bytes("PNG")
        mismatch = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("spoofed.jpg", png_bytes, "image/jpeg")},
        )
        assert mismatch.status_code == 415


def test_malformed_image_and_path_traversal_filename(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]

        malformed = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={
                "file": ("broken.png", b"\x89PNG\r\n\x1a\n" + b"garbage", "image/png")
            },
        )
        assert malformed.status_code == 422

        png_bytes = _make_image_bytes("PNG")
        traversal = client.post(
            f"/api/v1/sessions/{sid}/images",
            files={"file": ("../../etc/passwd.png", png_bytes, "image/png")},
        )
        assert traversal.status_code == 201
        uploads_dir = tmp_path / "sessions" / sid / "uploads"
        stored_files = list(uploads_dir.iterdir())
        assert len(stored_files) == 1
        assert "passwd" not in stored_files[0].name
        assert stored_files[0].suffix == ".png"


def test_oversized_upload_excessive_dimensions_and_bomb_protection(
    tmp_path: Path,
) -> None:
    settings = Settings(
        temp_storage_root=tmp_path,
        max_upload_bytes=16 * 1024,
        max_image_width=100,
        max_image_height=100,
        max_image_pixels=2500,
    )
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]

        big_bytes = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (20 * 1024))
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images",
                files={"file": ("big.png", big_bytes, "image/png")},
            ).status_code
            == 413
        )

        wide = _make_image_bytes("PNG", size=(120, 10))
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images",
                files={"file": ("wide.png", wide, "image/png")},
            ).status_code
            == 422
        )

        bomb = _make_image_bytes("PNG", size=(80, 80))
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/images",
                files={"file": ("bomb.png", bomb, "image/png")},
            ).status_code
            == 413
        )


def test_host_origin_referer_dns_rebinding_and_cors(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        spoof = client.get("/api/v1/health", headers={"Host": "evil.attacker.com"})
        assert spoof.status_code == 400
        # Security headers & correlation ID attached even on middleware errors
        assert spoof.headers.get("x-content-type-options") == "nosniff"
        assert spoof.headers.get("x-request-id")

        assert (
            client.get("/api/v1/health", headers={"Host": "testserver"}).status_code
            == 400
        )
        # Trailing dot hostname rejected unless explicitly allowlisted
        assert (
            client.get("/api/v1/health", headers={"Host": "localhost."}).status_code
            == 400
        )
        assert (
            client.get("/api/v1/health", headers={"Host": "[::1]:8000"}).status_code
            == 200
        )
        assert (
            client.get("/api/v1/health", headers={"Host": "127.0.0.1:8000"}).status_code
            == 200
        )

        assert (
            client.post(
                "/api/v1/sessions",
                headers={"Origin": "https://evil.example.com"},
            ).status_code
            == 403
        )
        assert (
            client.post("/api/v1/sessions", headers={"Origin": "null"}).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/sessions",
                headers={"Origin": "http://user:pass@localhost:5173"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/sessions",
                headers={"Referer": "https://evil.example.com/attack"},
            ).status_code
            == 403
        )

        ok = client.post(
            "/api/v1/sessions",
            headers={"Origin": "http://localhost:5173"},
        )
        assert ok.status_code == 201
        assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_csrf_protection_enforced_for_cookie_auth(tmp_path: Path) -> None:
    # F4-19: cookie auth uses dedicated cookie_auth_tokens (separate from bearer)
    settings = Settings(
        temp_storage_root=tmp_path,
        auth_mode="cookie",
        cookie_auth_tokens=(SecretStr("session-cookie-secret"),),
    )
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.cookies.set("scanner_auth", "session-cookie-secret")
        client.cookies.set("scanner_csrf", "csrf-token-xyz")

        assert client.post("/api/v1/sessions").status_code == 403
        assert (
            client.post(
                "/api/v1/sessions", headers={"Origin": "http://localhost:5173"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/sessions",
                headers={
                    "Origin": "http://localhost:5173",
                    "X-CSRF-Token": "wrong",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/sessions",
                headers={
                    "Origin": "http://localhost:5173",
                    "X-CSRF-Token": "csrf-token-xyz",
                },
            ).status_code
            == 201
        )


def test_rate_limiter_strict_cap_and_shared_overflow_bucket() -> None:
    async def scenario() -> None:
        rl = SlidingWindowRateLimiter(
            max_requests=4,
            window_seconds=10.0,
            max_buckets=3,
            overflow_max_requests=2,
        )
        # Fill 3 dedicated tracked buckets
        for ip in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
            ok, _ = await rl.allow(ip)
            assert ok is True
        assert rl.tracked_bucket_count == 3
        assert rl.total_bucket_count == 4  # max_buckets + 1

        # Concurrent untracked clients route to single shared overflow bucket
        results = await asyncio.gather(
            rl.allow("10.0.0.10"),
            rl.allow("10.0.0.11"),
            rl.allow("10.0.0.12"),
        )
        allowed_count = sum(1 for ok, _ in results if ok)
        assert allowed_count == 2  # overflow conservative limit = 2
        assert rl.tracked_bucket_count == 3  # never exceeds max_buckets
        assert rl.total_bucket_count == 4  # strictly max_buckets + 1

        # Existing tracked client still retains its own dedicated quota (4 total)
        for _ in range(3):
            ok, _ = await rl.allow("10.0.0.1")
            assert ok is True
        ok_last, retry_after = await rl.allow("10.0.0.1")
        assert ok_last is False
        assert retry_after >= 1

    asyncio.run(scenario())


def test_rate_limit_enforced_with_429_and_untrusted_forwarded_ignored(
    tmp_path: Path,
) -> None:
    app = create_app(
        Settings(
            temp_storage_root=tmp_path,
            rate_limit_requests=3,
            rate_limit_window_seconds=60.0,
        )
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/health").status_code == 200
        assert (
            client.get(
                "/api/v1/health", headers={"X-Forwarded-For": "1.2.3.4"}
            ).status_code
            == 200
        )
        assert (
            client.get(
                "/api/v1/health", headers={"X-Forwarded-For": "5.6.7.8"}
            ).status_code
            == 200
        )
        limited = client.get("/api/v1/health", headers={"X-Forwarded-For": "9.9.9.9"})
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers


def test_trusted_proxy_right_to_left_x_forwarded_for() -> None:
    from starlette.requests import Request

    from app.core.security import _resolve_client_key

    def _req(peer: str, xff: str | None) -> Request:
        headers = [(b"x-forwarded-for", xff.encode())] if xff is not None else []
        return Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/health",
                "headers": headers,
                "query_string": b"",
                "scheme": "http",
                "client": (peer, 12345),
            }
        )

    # Spoofed leftmost IP ignored; rightmost untrusted valid IP selected
    assert (
        _resolve_client_key(_req("10.0.0.1", "1.2.3.4, 203.0.113.9"), ("10.0.0.1",))
        == "203.0.113.9"
    )
    # Multi-hop trusted chain skips all trusted proxies
    assert (
        _resolve_client_key(
            _req("10.0.0.2", "198.51.100.5, 10.0.0.1"),
            ("10.0.0.1", "10.0.0.2"),
        )
        == "198.51.100.5"
    )
    # Invalid garbage IP falls back safely to peer_host
    assert _resolve_client_key(_req("10.0.0.1", "not-an-ip"), ("10.0.0.1",)) == (
        "10.0.0.1"
    )
    # Untrusted peer cannot spoof header at all
    assert _resolve_client_key(_req("192.0.2.5", "203.0.113.9"), ("10.0.0.1",)) == (
        "192.0.2.5"
    )


def test_concurrency_limit_and_sensitive_filename_not_logged(
    tmp_path: Path,
) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path, max_concurrent_requests=1))
    records: list[str] = []

    class CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(StructuredJsonFormatter().format(record))

    handler = CaptureHandler()
    app_logger = logging.getLogger("app")
    app_logger.addHandler(handler)
    try:
        with TestClient(app, base_url="http://127.0.0.1") as client:
            sid = client.post("/api/v1/sessions").json()["session_id"]
            resp = client.post(
                f"/api/v1/sessions/{sid}/images",
                files={
                    "file": (
                        "passport_secret_alice_ssn_12345.png",
                        b"NOT_AN_IMAGE",
                        "image/png",
                    )
                },
            )
            assert resp.status_code == 415
            joined = "\n".join(records)
            assert "alice" not in joined.lower()
            assert "ssn_12345" not in joined.lower()
            assert "passport" not in joined.lower()
            assert "NOT_AN_IMAGE" not in joined

            async def saturate_and_hit() -> int:
                mw = SecurityMiddleware(
                    app, Settings(temp_storage_root=tmp_path, max_concurrent_requests=1)
                )
                mw._active_requests = 1
                from starlette.requests import Request

                async def _noop_receive() -> dict[str, object]:
                    return {"type": "http.request", "body": b""}

                req = Request(
                    {
                        "type": "http",
                        "method": "GET",
                        "path": "/api/v1/health",
                        "headers": [(b"host", b"127.0.0.1")],
                        "query_string": b"",
                        "scheme": "http",
                        "client": ("127.0.0.1", 12345),
                    },
                    _noop_receive,
                )

                async def _next(_r: Request) -> object:
                    raise AssertionError("Should not invoke handler when saturated")

                res = await mw.dispatch(req, _next)  # type: ignore[arg-type]
                return res.status_code

            assert asyncio.run(saturate_and_hit()) == 503
    finally:
        app_logger.removeHandler(handler)
