"""Typed, environment-driven application settings (SRS F176, SEC-01/02/12/16)."""

from __future__ import annotations

import ipaddress
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DeploymentMode = Literal["localhost", "remote"]
AuthMode = Literal["none", "bearer", "cookie"]
SameSiteMode = Literal["lax", "strict"]

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_loopback_host(host: str) -> bool:
    normalized = host.strip().lower().strip("[]")
    if normalized in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _normalize_origin(origin: str) -> str:
    stripped = origin.strip().rstrip("/")
    if not stripped:
        raise ValueError("Origin entries must not be empty.")
    if stripped == "*":
        return "*"
    parsed = urlparse(stripped)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(
            f"Invalid origin '{origin}': must be an explicit http(s) origin."
        )
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(
            f"Invalid origin '{origin}': userinfo components are forbidden."
        )
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError(
            f"Invalid origin '{origin}': must not contain path, query, or fragment."
        )
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()
    if ":" in hostname:
        hostname = f"[{hostname}]"
    port = parsed.port
    default_port = 80 if scheme == "http" else 443
    if port is not None and port != default_port:
        return f"{scheme}://{hostname}:{port}"
    return f"{scheme}://{hostname}"


class Settings(BaseSettings):
    """Immutable validated configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="SCANNER_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        frozen=True,
    )

    # Application identity
    app_name: str = "Document Scanner App V2 API"
    app_description: str = "CPU-first document scanning application API."
    app_version: str = "0.1.0"
    service_name: str = "document-scanner-api"
    api_v1_prefix: str = "/api/v1"

    # Network & deployment mode (SEC-02, SEC-12, F4-08)
    deployment_mode: DeploymentMode = "localhost"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    enable_docs: bool | None = None
    allow_remote_docs: bool = False

    # CORS / Host / Origin / CSRF protection (SEC-01, SEC-13)
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "::1")
    allowed_origins: tuple[str, ...] = (
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    )
    trusted_proxies: tuple[str, ...] = ()
    cors_allow_credentials: bool = False
    cors_allowed_methods: tuple[str, ...] = ("GET", "POST", "PUT", "DELETE", "OPTIONS")
    cors_allowed_headers: tuple[str, ...] = (
        "Authorization",
        "Content-Type",
        "X-CSRF-Token",
        "X-Request-ID",
    )
    csrf_cookie_name: str = "scanner_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    auth_cookie_name: str = "scanner_auth"

    # Cookie attributes (F4-19)
    cookie_secure: bool | None = None
    cookie_httponly: bool = True
    cookie_samesite: SameSiteMode = "lax"

    # Authentication & Authorization boundary (SEC-12, F4-15, F4-19)
    auth_mode: AuthMode = "none"
    # Bearer credentials (separated from cookie credentials)
    api_bearer_tokens: tuple[SecretStr, ...] = ()
    api_principal_tokens: dict[str, SecretStr] = Field(default_factory=dict)
    operator_tokens: tuple[SecretStr, ...] = ()
    # Cookie credentials (separated from bearer credentials)
    cookie_auth_tokens: tuple[SecretStr, ...] = ()
    cookie_principal_tokens: dict[str, SecretStr] = Field(default_factory=dict)
    cookie_operator_tokens: tuple[SecretStr, ...] = ()

    # Feature flags (SEC-18, ADR-06)
    enable_model_lab: bool = False

    # Privacy guard: external AI/OCR disabled by default (F175, SEC-16)
    allow_external_ai_services: bool = False
    external_ai_consent_required: bool = True

    # Ephemeral sessions & storage (ARCH-13, SEC-03, SEC-09, SEC-10, F4-04, F4-05)
    temp_storage_root: Path = Field(
        default_factory=lambda: Path(tempfile.gettempdir()) / "doc_scanner_v2"
    )
    enforce_windows_acl: bool = True
    session_idle_ttl_seconds: int = Field(default=1800, ge=60, le=86400)  # 30 min
    session_max_lifetime_seconds: int = Field(default=14400, ge=60, le=172800)  # 4 hr
    session_reaper_interval_seconds: float = Field(default=60.0, gt=0.0, le=3600.0)
    session_cleanup_grace_seconds: float = Field(default=5.0, ge=0.05, le=120.0)
    max_active_sessions: int = Field(default=100, ge=1, le=100000)

    # Upload & image validation limits (SEC-04, F05-F08, F4-09)
    max_upload_bytes: int = Field(
        default=25 * 1024 * 1024, ge=1024, le=200 * 1024 * 1024
    )  # 25 MB proposed default
    upload_chunk_bytes: int = Field(default=64 * 1024, ge=4096, le=4 * 1024 * 1024)
    upload_read_timeout_seconds: float = Field(default=30.0, gt=0.05, le=600.0)
    multipart_overhead_bytes: int = Field(default=256 * 1024, ge=1024)
    max_image_width: int = Field(default=12000, ge=1, le=50000)
    max_image_height: int = Field(default=12000, ge=1, le=50000)
    max_image_pixels: int = Field(
        default=40_000_000, ge=1, le=200_000_000
    )  # 40 MP strict cap
    allowed_image_formats: tuple[str, ...] = ("JPEG", "PNG", "WEBP")

    # Bounded V1 Classical CV processing limits (Phase 6, ARCH-03, F28, F30, F72)
    detection_working_max_dim: int = Field(default=1024, ge=128, le=4096)
    preview_max_dim: int = Field(default=1600, ge=256, le=4096)
    preview_jpeg_quality: int = Field(default=85, ge=10, le=100)
    default_jpeg_quality: int = Field(default=90, ge=10, le=100)
    max_warp_pixels: int = Field(default=40_000_000, ge=100, le=200_000_000)
    max_warp_dimension: int = Field(default=12000, ge=2, le=50000)

    # Concurrency, rate limits & subprocess limits (SEC-05..08, F4-06, F4-09)
    max_concurrent_requests: int = Field(default=32, ge=1, le=1000)
    rate_limit_requests: int = Field(default=120, ge=1, le=100000)
    rate_limit_window_seconds: float = Field(default=60.0, gt=0.0, le=3600.0)
    rate_limit_max_buckets: int = Field(default=10_000, ge=1, le=1_000_000)
    rate_limit_overflow_requests: int | None = Field(default=None, ge=1, le=100_000)
    request_timeout_seconds: float = Field(default=30.0, gt=0.05, le=600.0)
    subprocess_timeout_seconds: float = Field(default=30.0, gt=0.05, le=600.0)

    # Background worker queue settings (F172, ADR-03, F4-13)
    worker_concurrency: int = Field(default=2, ge=1, le=64)
    worker_queue_max_size: int = Field(default=32, ge=1, le=10000)
    worker_job_timeout_seconds: float = Field(default=120.0, gt=0.05, le=3600.0)
    worker_shutdown_grace_seconds: float = Field(default=5.0, ge=0.05, le=120.0)
    job_retention_seconds: int = Field(default=1800, ge=10, le=86400)
    job_reaper_interval_seconds: float = Field(default=60.0, gt=0.0, le=3600.0)

    # Phase 8 batch, multi-page, thumbnail & export bounds (SRS v1.3, D1/D4/D8)
    max_batch_upload_files: int = Field(default=20, ge=1, le=100)
    max_batch_upload_total_bytes: int = Field(
        default=150 * 1024 * 1024, ge=1 * 1024 * 1024, le=500 * 1024 * 1024
    )
    batch_multipart_overhead_bytes: int = Field(
        default=2 * 1024 * 1024, ge=256 * 1024, le=16 * 1024 * 1024
    )
    batch_upload_timeout_seconds: float = Field(default=120.0, ge=30.0, le=600.0)
    max_session_images: int = Field(default=150, ge=1, le=500)
    max_batch_items: int = Field(default=100, ge=1, le=200)
    max_pages_per_document: int = Field(default=100, ge=1, le=200)
    max_active_batches_per_session: int = Field(default=2, ge=1, le=10)
    batch_job_timeout_seconds: float = Field(default=600.0, ge=30.0, le=3600.0)
    thumbnail_max_dim: int = Field(default=320, ge=128, le=640)
    thumbnail_jpeg_quality: int = Field(default=78, ge=40, le=95)
    max_export_bytes: int = Field(
        default=250 * 1024 * 1024, ge=1 * 1024 * 1024, le=1024 * 1024 * 1024
    )
    export_timeout_seconds: float = Field(default=120.0, ge=30.0, le=600.0)

    # Observability (SEC-11)
    log_level: str = "INFO"

    @property
    def docs_enabled(self) -> bool:
        """Resolved API docs flag: True in localhost by default, False in remote."""
        if self.enable_docs is None:
            return self.deployment_mode == "localhost"
        return self.enable_docs

    @property
    def effective_cookie_secure(self) -> bool:
        """Resolved Secure attribute: True in remote by default, False in localhost."""
        if self.cookie_secure is None:
            return self.deployment_mode == "remote"
        return self.cookie_secure

    @property
    def effective_overflow_rate_limit(self) -> int:
        """Conservative request limit for the shared rate-limiter overflow bucket."""
        if self.rate_limit_overflow_requests is not None:
            return self.rate_limit_overflow_requests
        return max(1, self.rate_limit_requests // 4)

    @field_validator("allowed_hosts")
    @classmethod
    def _validate_hosts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("allowed_hosts must contain at least one host.")
        normalized: list[str] = []
        for entry in value:
            host = entry.strip().lower().strip("[]")
            if not host or "*" in host:
                raise ValueError(
                    f"Invalid allowed_hosts entry '{entry}': "
                    "wildcards and blanks are forbidden."
                )
            normalized.append(host)
        return tuple(dict.fromkeys(normalized))

    @field_validator("allowed_origins")
    @classmethod
    def _validate_origins(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(_normalize_origin(entry) for entry in value))

    @field_validator("allowed_image_formats")
    @classmethod
    def _validate_image_formats(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        supported = {"JPEG", "PNG", "WEBP"}
        normalized = tuple(dict.fromkeys(fmt.strip().upper() for fmt in value))
        if not normalized:
            raise ValueError("allowed_image_formats must not be empty.")
        invalid = set(normalized) - supported
        if invalid:
            raise ValueError(
                f"Unsupported image format(s) in configuration: {sorted(invalid)}"
            )
        return normalized

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"Invalid log_level: {value}")
        return level

    @field_validator("api_principal_tokens", "cookie_principal_tokens")
    @classmethod
    def _validate_principal_names(
        cls, value: dict[str, SecretStr]
    ) -> dict[str, SecretStr]:
        for principal_id, secret in value.items():
            if not principal_id or not principal_id.strip():
                raise ValueError("Principal identifier keys must not be empty.")
            if not secret.get_secret_value():
                raise ValueError(
                    f"Credential for principal '{principal_id}' must not be empty."
                )
        return value

    def _validate_token_uniqueness(self) -> None:
        """Reject duplicate credential values reused across roles or principals."""
        seen: dict[str, str] = {}

        def _register(token_val: str, label: str) -> None:
            if not token_val:
                raise ValueError(f"Empty token configured in {label}.")
            existing = seen.get(token_val)
            if existing is not None:
                raise ValueError(
                    f"Duplicate credential configured across {existing} and {label}."
                )
            seen[token_val] = label

        for tok in self.api_bearer_tokens:
            _register(tok.get_secret_value(), "api_bearer_tokens")
        for pid, tok in self.api_principal_tokens.items():
            _register(tok.get_secret_value(), f"api_principal_tokens:{pid}")
        for tok in self.operator_tokens:
            _register(tok.get_secret_value(), "operator_tokens")
        for tok in self.cookie_auth_tokens:
            _register(tok.get_secret_value(), "cookie_auth_tokens")
        for pid, tok in self.cookie_principal_tokens.items():
            _register(tok.get_secret_value(), f"cookie_principal_tokens:{pid}")
        for tok in self.cookie_operator_tokens:
            _register(tok.get_secret_value(), "cookie_operator_tokens")

    @model_validator(mode="after")
    def _validate_security_invariants(self) -> Settings:
        if self.session_idle_ttl_seconds > self.session_max_lifetime_seconds:
            raise ValueError(
                "session_idle_ttl_seconds cannot exceed session_max_lifetime_seconds."
            )

        self._validate_token_uniqueness()

        if "*" in self.allowed_origins:
            if self.cors_allow_credentials:
                raise ValueError(
                    "Wildcard '*' origin is forbidden when cors_allow_credentials=True."
                )
            if self.deployment_mode == "remote":
                raise ValueError(
                    "Wildcard '*' origin is forbidden in remote deployment mode."
                )

        if self.deployment_mode == "localhost":
            if not _is_loopback_host(self.host):
                raise ValueError(
                    f"Binding to non-loopback host '{self.host}' requires "
                    "SCANNER_DEPLOYMENT_MODE=remote and remote auth configuration "
                    "(SEC-02, SEC-12)."
                )
        else:
            # Remote deployment hardening invariants (SEC-12, F176, F4-08, F4-19)
            if self.enable_docs is True and not self.allow_remote_docs:
                raise ValueError(
                    "Remote API docs require explicit allow_remote_docs=True (F4-08)."
                )
            if self.auth_mode == "none":
                raise ValueError(
                    "Remote deployment mode requires auth_mode='bearer' or 'cookie' "
                    "(SEC-12)."
                )
            if self.auth_mode == "bearer" and not (
                self.api_bearer_tokens or self.api_principal_tokens
            ):
                raise ValueError(
                    "Remote bearer auth requires at least one configured bearer "
                    "credential (SEC-12)."
                )
            if self.auth_mode == "cookie":
                if not (self.cookie_auth_tokens or self.cookie_principal_tokens):
                    raise ValueError(
                        "Remote cookie auth requires at least one configured cookie "
                        "credential (F4-19)."
                    )
                if self.cookie_secure is False:
                    raise ValueError(
                        "Remote cookie auth requires cookie_secure=True (F4-19)."
                    )
                if not self.cookie_httponly:
                    raise ValueError(
                        "Remote cookie auth requires cookie_httponly=True (F4-19)."
                    )
            if all(_is_loopback_host(h) for h in self.allowed_hosts):
                raise ValueError(
                    "Remote deployment mode requires non-loopback allowed_hosts."
                )
            for origin in self.allowed_origins:
                if not origin.startswith("https://"):
                    raise ValueError(
                        "Remote deployment mode requires HTTPS origins only "
                        f"(got '{origin}')."
                    )

        if self.allow_external_ai_services and not self.external_ai_consent_required:
            raise ValueError(
                "Enabling external AI services without explicit user consent gate "
                "is forbidden (F175, SEC-16)."
            )

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings loaded from the environment."""
    return Settings()
