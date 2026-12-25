"""Tests for config, remote docs, privacy guard, errors, logging & redaction."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.errors import (
    ForbiddenError,
    ServiceUnavailableError,
    build_error_response,
)
from app.core.logging import StructuredJsonFormatter, redact_filename, sanitize_mapping
from app.core.security import _extract_origin, ensure_external_ai_allowed
from app.main import create_app


class _SecretObject:
    def __str__(self) -> str:
        return "SHOULD_NEVER_BE_LOGGED_SECRET"


def test_default_settings_match_srs_proposals(tmp_path: Path) -> None:
    settings = Settings(temp_storage_root=tmp_path)
    assert settings.host == "127.0.0.1"
    assert settings.deployment_mode == "localhost"
    assert settings.docs_enabled is True
    assert settings.session_idle_ttl_seconds == 1800
    assert settings.session_max_lifetime_seconds == 14400
    assert settings.max_upload_bytes == 25 * 1024 * 1024
    assert settings.allow_external_ai_services is False
    assert settings.external_ai_consent_required is True
    assert settings.enable_model_lab is False
    assert settings.enforce_windows_acl is True
    assert "*" not in settings.allowed_origins
    assert "testserver" not in settings.allowed_hosts


def test_localhost_rejects_public_binding(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(
            host="0.0.0.0", deployment_mode="localhost", temp_storage_root=tmp_path
        )


def test_wildcard_origin_with_credentials_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(
            allowed_origins=("*",),
            cors_allow_credentials=True,
            temp_storage_root=tmp_path,
        )


def test_remote_mode_requires_auth_https_host_and_disables_docs_by_default(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValidationError):
        Settings(
            deployment_mode="remote",
            host="0.0.0.0",
            auth_mode="none",
            allowed_hosts=("scanner.example.com",),
            allowed_origins=("https://app.example.com",),
            temp_storage_root=tmp_path,
        )

    with pytest.raises(ValidationError):
        Settings(
            deployment_mode="remote",
            host="0.0.0.0",
            auth_mode="bearer",
            api_bearer_tokens=(),
            allowed_hosts=("scanner.example.com",),
            allowed_origins=("https://app.example.com",),
            temp_storage_root=tmp_path,
        )

    with pytest.raises(ValidationError):
        Settings(
            deployment_mode="remote",
            host="0.0.0.0",
            auth_mode="bearer",
            api_bearer_tokens=(SecretStr("tok-123"),),
            allowed_hosts=("scanner.example.com",),
            allowed_origins=("http://app.example.com",),
            temp_storage_root=tmp_path,
        )

    # F4-08: enable_docs=True without allow_remote_docs fails fast
    with pytest.raises(ValidationError):
        Settings(
            deployment_mode="remote",
            host="0.0.0.0",
            auth_mode="bearer",
            api_bearer_tokens=(SecretStr("tok-123"),),
            enable_docs=True,
            allow_remote_docs=False,
            allowed_hosts=("scanner.example.com",),
            allowed_origins=("https://app.example.com",),
            temp_storage_root=tmp_path,
        )

    # Remote default disables /docs, /redoc, /openapi.json
    valid = Settings(
        deployment_mode="remote",
        host="0.0.0.0",
        auth_mode="bearer",
        api_bearer_tokens=(SecretStr("tok-123"),),
        allowed_hosts=("scanner.example.com",),
        allowed_origins=("https://app.example.com",),
        temp_storage_root=tmp_path,
    )
    assert valid.docs_enabled is False
    with TestClient(create_app(valid), base_url="https://scanner.example.com") as c:
        assert c.get("/docs").status_code == 404
        assert c.get("/redoc").status_code == 404
        assert c.get("/openapi.json").status_code == 404

    # Explicit opt-in enables remote docs
    opt_in = Settings(
        deployment_mode="remote",
        host="0.0.0.0",
        auth_mode="bearer",
        api_bearer_tokens=(SecretStr("tok-123"),),
        enable_docs=True,
        allow_remote_docs=True,
        allowed_hosts=("scanner.example.com",),
        allowed_origins=("https://app.example.com",),
        temp_storage_root=tmp_path,
    )
    assert opt_in.docs_enabled is True
    with TestClient(create_app(opt_in), base_url="https://scanner.example.com") as c:
        assert c.get("/openapi.json").status_code == 200


def test_origin_normalization_and_userinfo_rejection() -> None:
    assert _extract_origin("http://localhost:80") == "http://localhost"
    assert _extract_origin("https://app.example.com:443") == "https://app.example.com"
    assert _extract_origin("https://user:pass@evil.example.com") is None
    assert _extract_origin("null") is None


def test_idle_ttl_cannot_exceed_max_lifetime(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        Settings(
            session_idle_ttl_seconds=3600,
            session_max_lifetime_seconds=1800,
            temp_storage_root=tmp_path,
        )


def test_external_ai_privacy_guard_fail_closed(tmp_path: Path) -> None:
    default_settings = Settings(temp_storage_root=tmp_path)
    with pytest.raises(ServiceUnavailableError) as exc:
        ensure_external_ai_allowed(default_settings, user_consented=True)
    assert exc.value.status_code == 503

    with pytest.raises(ValidationError):
        Settings(
            allow_external_ai_services=True,
            external_ai_consent_required=False,
            temp_storage_root=tmp_path,
        )

    opted_in = Settings(
        allow_external_ai_services=True,
        external_ai_consent_required=True,
        temp_storage_root=tmp_path,
    )
    with pytest.raises(ForbiddenError) as exc2:
        ensure_external_ai_allowed(opted_in, user_consented=False)
    assert exc2.value.status_code == 403
    ensure_external_ai_allowed(opted_in, user_consented=True)


def test_standardized_error_envelope_and_sanitization(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))

    @app.get("/_test_http_500_leak")
    async def _http_500() -> None:
        raise HTTPException(
            status_code=500, detail=r"Failed reading C:\Users\alice\secret.txt"
        )

    with TestClient(app, base_url="http://127.0.0.1") as client:
        resp = client.get(
            "/api/v1/does-not-exist",
            headers={"X-Request-ID": "req-abc-123"},
        )
        assert resp.status_code == 404
        assert resp.headers["X-Request-ID"] == "req-abc-123"
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        body = resp.json()
        assert body["error"]["code"] == "not_found"
        assert body["error"]["correlation_id"] == "req-abc-123"

        leak_resp = client.get("/_test_http_500_leak")
        assert leak_resp.status_code == 500
        assert "alice" not in leak_resp.text
        assert "secret.txt" not in leak_resp.text

    # Direct build_error_response strips paths & tokens from details (F4-18)
    built = build_error_response(
        status_code=400,
        code="bad",
        message=r"Cannot access C:\secret\file.png with Bearer mytok123",
        details={
            "nested": {
                "path": "/tmp/private/doc.png",
                "authorization": "Bearer secret-abc",
            }
        },
    )
    text = built.body.decode("utf-8")
    assert "secret\\file.png" not in text
    assert "/tmp/private" not in text
    assert "mytok123" not in text
    assert "secret-abc" not in text


def test_recursive_log_redaction_nested_cycles_and_custom_objects() -> None:
    fake_b64 = "A" * 160
    cyclic: dict[str, object] = {"safe": 1}
    cyclic["self"] = cyclic

    sanitized = sanitize_mapping(
        {
            "image_bytes": b"secret-image-bytes",
            "ocr_text": "SSN 123-45-6789",
            "filename": "passport_john_doe.jpg",
            "authorization": "Bearer super-secret-token",
            "note": f"data:image/png;base64,{fake_b64}",
            "nested_list": [
                {
                    "level2": [
                        {"level3": {"api_key": "k-123", "raw": memoryview(b"abc")}}
                    ]
                }
            ],
            "nested_tuples": ([b"hidden-bytes"], {"Bearer hidden-tok"}),
            "custom": _SecretObject(),
            "cycle": cyclic,
            "safe_metric_ms": 12.5,
        }
    )
    assert sanitized["image_bytes"] == "[REDACTED]"
    assert sanitized["ocr_text"] == "[REDACTED]"
    assert sanitized["filename"] == "[REDACTED]"
    assert sanitized["authorization"] == "[REDACTED]"
    assert "AAAA" not in sanitized["note"]
    assert sanitized["nested_list"][0]["level2"][0]["level3"]["api_key"] == "[REDACTED]"
    assert "REDACTED_BYTES" in sanitized["nested_list"][0]["level2"][0]["level3"]["raw"]
    assert "hidden-tok" not in json.dumps(sanitized)
    assert "SHOULD_NEVER_BE_LOGGED_SECRET" not in json.dumps(sanitized)
    assert sanitized["custom"] == "[REDACTED_OBJECT:_SecretObject]"
    assert sanitized["cycle"]["self"] == "[CYCLE]"
    assert sanitized["safe_metric_ms"] == 12.5
    assert "john_doe" not in redact_filename("passport_john_doe.jpg")

    formatter = StructuredJsonFormatter()
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Token was Bearer mysecrettoken123 and payload " + fake_b64,
        args=(),
        exc_info=None,
    )
    parsed = json.loads(formatter.format(record))
    assert "mysecrettoken123" not in parsed["message"]
    assert fake_b64 not in parsed["message"]

    # F4-18 (E4): container /app/ and /srv/ paths scrubbed while /api/v1/ preserved
    from app.core.logging import sanitize_string

    scrubbed = sanitize_string(
        "Failed at /app/backend/secret.txt and /srv/data/key.pem on /api/v1/health",
        scrub_paths=True,
    )
    assert "/app/backend" not in scrubbed
    assert "/srv/data" not in scrubbed
    assert "[REDACTED_PATH]" in scrubbed
    assert "/api/v1/health" in scrubbed
