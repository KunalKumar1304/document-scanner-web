"""Security middleware, origin/host/CSRF checks, auth boundary & privacy guard.

Covers SRS SEC-01, SEC-02, SEC-05, SEC-06, SEC-11, SEC-12, SEC-13, SEC-16, F175,
and Stage 5 findings F4-06, F4-09, F4-15, F4-19.

IMPORTANT:
- CORS is NOT CSRF protection and NOT authentication.
- UUIDv4 session IDs are NOT authentication for non-localhost deployments.
- Do NOT wrap call_next(request) in a blanket asyncio.wait_for() here (F4-09);
  use run_with_deadline() at safe handler boundaries before response streaming.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import logging
import re
import time
import uuid
from collections import deque
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import SecretStr
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import Settings
from app.core.errors import (
    ForbiddenError,
    GatewayTimeoutError,
    ServiceUnavailableError,
    UnauthorizedError,
    build_error_response,
)
from app.core.logging import correlation_id_ctx

logger = logging.getLogger("app.security")

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_STATE_CHANGING_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True)
class AuthPrincipal:
    """Represents the authenticated caller (or anonymous localhost caller)."""

    subject: str
    role: Literal["anonymous", "user", "operator"]
    authenticated: bool


def _full_sha256_subject(prefix: str, token: str) -> str:
    """Derive a collision-resistant full 64-char SHA-256 subject identifier."""
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"{prefix}:{digest}"


def _extract_host_without_port(raw_host: str) -> str | None:
    """Extract normalized hostname from HTTP Host header, rejecting smuggling."""
    host = raw_host.strip()
    if not host or "," in host or "@" in host or "/" in host or "\\" in host:
        return None
    if host.startswith("["):
        end = host.find("]")
        if end == -1:
            return None
        addr_raw = host[1:end]
        try:
            addr = str(ipaddress.IPv6Address(addr_raw)).lower()
        except ValueError:
            return None
        rest = host[end + 1 :]
        if rest:
            if not rest.startswith(":") or not rest[1:].isdigit():
                return None
            port = int(rest[1:])
            if not (1 <= port <= 65535):
                return None
        return addr
    if host.count(":") == 1:
        name, port_str = host.split(":", 1)
        if not name or not port_str.isdigit():
            return None
        port = int(port_str)
        if not (1 <= port <= 65535):
            return None
        return name.lower()
    if ":" in host:
        return None
    return host.lower()


def _extract_origin(value: str) -> str | None:
    """Normalize an Origin or Referer header to scheme://host[:non_default_port].

    Rejects null origins and URLs containing username/password components.
    """
    stripped = value.strip()
    if not stripped or stripped.lower() == "null":
        return None
    parsed = urlparse(stripped)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    hostname = parsed.hostname
    if not hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host_fmt = f"[{hostname.lower()}]" if ":" in hostname else hostname.lower()
    default_port = 80 if scheme == "http" else 443
    if port is not None and port != default_port:
        return f"{scheme}://{host_fmt}:{port}"
    return f"{scheme}://{host_fmt}"


def _match_token_pool(
    candidate: str,
    secret_pool: tuple[SecretStr, ...],
) -> str | None:
    """Constant-time match against a tuple of SecretStr; returns matched token."""
    candidate_bytes = candidate.encode("utf-8")
    matched: str | None = None
    for secret in secret_pool:
        secret_value = secret.get_secret_value()
        if hmac.compare_digest(candidate_bytes, secret_value.encode("utf-8")):
            matched = secret_value
    return matched


def _match_principal_map(
    candidate: str,
    principal_map: dict[str, SecretStr],
) -> str | None:
    """Constant-time match against principal_id -> SecretStr mapping."""
    candidate_bytes = candidate.encode("utf-8")
    matched_id: str | None = None
    for principal_id, secret in principal_map.items():
        secret_value = secret.get_secret_value()
        if hmac.compare_digest(candidate_bytes, secret_value.encode("utf-8")):
            matched_id = principal_id
    return matched_id


def build_auth_cookie_options(settings: Settings) -> dict[str, Any]:
    """Centralized Secure/HttpOnly/SameSite options for authentication cookies."""
    return {
        "key": settings.auth_cookie_name,
        "httponly": settings.cookie_httponly,
        "secure": settings.effective_cookie_secure,
        "samesite": settings.cookie_samesite,
        "path": "/",
    }


def build_csrf_cookie_options(settings: Settings) -> dict[str, Any]:
    """Centralized options for double-submit CSRF cookies (JS-readable)."""
    return {
        "key": settings.csrf_cookie_name,
        "httponly": False,
        "secure": settings.effective_cookie_secure,
        "samesite": settings.cookie_samesite,
        "path": "/",
    }


async def run_with_deadline[T](
    awaitable: Awaitable[T],
    *,
    timeout_seconds: float,
    code: str = "request_timeout",
    message: str = "Request processing exceeded the configured timeout.",
) -> T:
    """Run a bounded non-streaming handler operation with an explicit deadline.

    NOTE (F4-09): Cancelling an awaitable wrapping asyncio.to_thread() does NOT
    terminate the underlying worker thread. Callers using worker threads must
    keep referenced resources valid until the thread actually exits.
    """
    try:
        return await asyncio.wait_for(awaitable, timeout=timeout_seconds)
    except TimeoutError as exc:
        raise GatewayTimeoutError(message=message, code=code) from exc


class SlidingWindowRateLimiter:
    """Strictly bounded sliding-window rate limiter with shared overflow bucket.

    Capacity rules (F4-06):
    - `max_buckets` strictly limits dedicated tracked-client buckets (`_buckets`).
    - Exactly one shared overflow bucket (`_overflow_bucket`) is kept separate
      and never consumes a tracked-client slot.
    - Maximum total buckets in memory: `max_buckets + 1`.
    """

    def __init__(
        self,
        max_requests: int,
        window_seconds: float,
        *,
        max_buckets: int = 10_000,
        overflow_max_requests: int | None = None,
    ) -> None:
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._max_buckets = max_buckets
        self._overflow_max_requests = (
            overflow_max_requests
            if overflow_max_requests is not None
            else max(1, max_requests // 4)
        )
        self._buckets: dict[str, deque[float]] = {}
        self._overflow_bucket: deque[float] = deque()
        self._lock = asyncio.Lock()

    @property
    def tracked_bucket_count(self) -> int:
        return len(self._buckets)

    @property
    def total_bucket_count(self) -> int:
        return len(self._buckets) + 1

    async def allow(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self._window_seconds
        async with self._lock:
            bucket = self._buckets.get(key)
            limit = self._max_requests
            if bucket is None:
                if len(self._buckets) >= self._max_buckets:
                    self._prune_expired(cutoff)
                if len(self._buckets) >= self._max_buckets:
                    # Tracked capacity remains full -> route to shared overflow bucket.
                    bucket = self._overflow_bucket
                    limit = self._overflow_max_requests
                else:
                    bucket = deque()
                    self._buckets[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(bucket[0] + self._window_seconds - now) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    def _prune_expired(self, cutoff: float) -> None:
        stale = [k for k, dq in self._buckets.items() if not dq or dq[-1] <= cutoff]
        for key in stale:
            self._buckets.pop(key, None)


def _resolve_client_key(request: Request, trusted_proxies: tuple[str, ...]) -> str:
    """Return client IP key walking X-Forwarded-For right-to-left for trusted hops."""
    peer_host = request.client.host if request.client else "unknown"
    if trusted_proxies and peer_host in trusted_proxies:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            trusted_set = frozenset(trusted_proxies)
            for raw_entry in reversed(forwarded.split(",")):
                candidate = raw_entry.strip()
                if not candidate:
                    continue
                try:
                    normalized = str(ipaddress.ip_address(candidate))
                except ValueError:
                    continue
                if normalized not in trusted_set and candidate not in trusted_set:
                    return normalized
    return peer_host


def _attach_security_headers(
    response: Response,
    cid: str,
    start: float,
) -> Response:
    response.headers["X-Request-ID"] = cid
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault(
        "Server-Timing",
        f"app;dur={(time.perf_counter() - start) * 1000.0:.2f}",
    )
    return response


class SecurityMiddleware(BaseHTTPMiddleware):
    """Enforce correlation IDs, Host/DNS-rebinding, Origin/Referer, CSRF & caps."""

    def __init__(self, app: FastAPI, settings: Settings) -> None:
        super().__init__(app)
        self._settings = settings
        self._allowed_hosts = frozenset(settings.allowed_hosts)
        self._allowed_origins = frozenset(settings.allowed_origins)
        self._rate_limiter = SlidingWindowRateLimiter(
            max_requests=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
            max_buckets=settings.rate_limit_max_buckets,
            overflow_max_requests=settings.effective_overflow_rate_limit,
        )
        self._active_requests = 0
        self._concurrency_lock = asyncio.Lock()

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        incoming_cid = request.headers.get("x-request-id", "")
        cid = (
            incoming_cid
            if _SAFE_REQUEST_ID_RE.match(incoming_cid)
            else str(uuid.uuid4())
        )
        cid_token = correlation_id_ctx.set(cid)
        start = time.perf_counter()

        try:
            # 1. Host header / DNS-rebinding protection (SEC-13)
            raw_host = request.headers.get("host", "")
            host = _extract_host_without_port(raw_host)
            if host is None or host not in self._allowed_hosts:
                logger.warning(
                    "Rejected request with disallowed Host header",
                    extra={"method": request.method, "path": request.url.path},
                )
                return _attach_security_headers(
                    build_error_response(
                        status_code=400,
                        code="invalid_host",
                        message="Host header is not allowed.",
                    ),
                    cid,
                    start,
                )

            # 2. Browser Origin / Referer & CSRF validation on state changes (SEC-13)
            if request.method in _STATE_CHANGING_METHODS:
                origin_hdr = request.headers.get("origin")
                referer_hdr = request.headers.get("referer")
                if origin_hdr is not None:
                    origin = _extract_origin(origin_hdr)
                    if origin is None or origin not in self._allowed_origins:
                        return _attach_security_headers(
                            build_error_response(
                                status_code=403,
                                code="invalid_origin",
                                message="Request origin is not allowed.",
                            ),
                            cid,
                            start,
                        )
                elif referer_hdr is not None:
                    referer_origin = _extract_origin(referer_hdr)
                    if (
                        referer_origin is None
                        or referer_origin not in self._allowed_origins
                    ):
                        return _attach_security_headers(
                            build_error_response(
                                status_code=403,
                                code="invalid_referer",
                                message="Request referer is not allowed.",
                            ),
                            cid,
                            start,
                        )
                elif self._settings.auth_mode == "cookie":
                    return _attach_security_headers(
                        build_error_response(
                            status_code=403,
                            code="missing_origin",
                            message=(
                                "Origin or Referer is required for cookie-auth writes."
                            ),
                        ),
                        cid,
                        start,
                    )

                if self._settings.auth_mode == "cookie":
                    csrf_cookie = request.cookies.get(
                        self._settings.csrf_cookie_name, ""
                    )
                    csrf_header = request.headers.get(
                        self._settings.csrf_header_name, ""
                    )
                    if (
                        not csrf_cookie
                        or not csrf_header
                        or not hmac.compare_digest(
                            csrf_cookie.encode("utf-8"),
                            csrf_header.encode("utf-8"),
                        )
                    ):
                        return _attach_security_headers(
                            build_error_response(
                                status_code=403,
                                code="csrf_failed",
                                message="Missing or invalid CSRF token.",
                            ),
                            cid,
                            start,
                        )

            # 3. Rate limiting (SEC-05, F4-06)
            client_key = _resolve_client_key(request, self._settings.trusted_proxies)
            allowed, retry_after = await self._rate_limiter.allow(client_key)
            if not allowed:
                return _attach_security_headers(
                    build_error_response(
                        status_code=429,
                        code="rate_limited",
                        message="Too many requests. Please retry later.",
                        headers={"Retry-After": str(retry_after)},
                    ),
                    cid,
                    start,
                )

            # 4. Bounded concurrency gate (SEC-05)
            async with self._concurrency_lock:
                if self._active_requests >= self._settings.max_concurrent_requests:
                    return _attach_security_headers(
                        build_error_response(
                            status_code=503,
                            code="server_busy",
                            message="Server is at maximum concurrent request capacity.",
                            headers={"Retry-After": "1"},
                        ),
                        cid,
                        start,
                    )
                self._active_requests += 1

            try:
                response = await call_next(request)
            finally:
                async with self._concurrency_lock:
                    self._active_requests -= 1

            return _attach_security_headers(response, cid, start)
        finally:
            correlation_id_ctx.reset(cid_token)


def configure_cors(app: FastAPI, settings: Settings) -> None:
    """Attach explicit CORS policy (never wildcard with credentials, SEC-01)."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=list(settings.cors_allowed_methods),
        allow_headers=list(settings.cors_allowed_headers),
        expose_headers=["X-Request-ID"],
    )


def _extract_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization", "")
    if not auth_header:
        return None
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def resolve_principal(request: Request) -> AuthPrincipal:
    """Resolve distinct caller identity with separated bearer/cookie credentials."""
    settings: Settings = request.app.state.settings

    if settings.auth_mode != "cookie":
        bearer = _extract_bearer_token(request)
        if bearer is not None:
            if settings.operator_tokens:
                matched_op = _match_token_pool(bearer, settings.operator_tokens)
                if matched_op is not None:
                    return AuthPrincipal(
                        subject=_full_sha256_subject("operator", matched_op),
                        role="operator",
                        authenticated=True,
                    )
            if settings.api_principal_tokens:
                matched_id = _match_principal_map(bearer, settings.api_principal_tokens)
                if matched_id is not None:
                    return AuthPrincipal(
                        subject=f"principal:{matched_id}",
                        role="user",
                        authenticated=True,
                    )
            if settings.api_bearer_tokens:
                matched_user = _match_token_pool(bearer, settings.api_bearer_tokens)
                if matched_user is not None:
                    return AuthPrincipal(
                        subject=_full_sha256_subject("user", matched_user),
                        role="user",
                        authenticated=True,
                    )
            raise UnauthorizedError(
                message="Invalid bearer credentials.",
                code="invalid_token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    if settings.auth_mode == "cookie":
        cookie_token = request.cookies.get(settings.auth_cookie_name, "")
        if not cookie_token:
            raise UnauthorizedError(
                message="Authentication cookie required.",
                code="auth_required",
            )
        # Strictly check dedicated cookie credentials only (never bearer pools).
        if settings.cookie_operator_tokens:
            matched_cop = _match_token_pool(
                cookie_token, settings.cookie_operator_tokens
            )
            if matched_cop is not None:
                return AuthPrincipal(
                    subject=_full_sha256_subject("operator", matched_cop),
                    role="operator",
                    authenticated=True,
                )
        if settings.cookie_principal_tokens:
            matched_cid = _match_principal_map(
                cookie_token, settings.cookie_principal_tokens
            )
            if matched_cid is not None:
                return AuthPrincipal(
                    subject=f"principal:{matched_cid}",
                    role="user",
                    authenticated=True,
                )
        if settings.cookie_auth_tokens:
            matched_cuser = _match_token_pool(cookie_token, settings.cookie_auth_tokens)
            if matched_cuser is not None:
                return AuthPrincipal(
                    subject=_full_sha256_subject("user", matched_cuser),
                    role="user",
                    authenticated=True,
                )
        raise UnauthorizedError(
            message="Invalid session credentials.",
            code="invalid_token",
        )

    if settings.deployment_mode == "remote" or settings.auth_mode == "bearer":
        raise UnauthorizedError(
            message="Bearer authentication required.",
            code="auth_required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthPrincipal(subject="local", role="anonymous", authenticated=False)


def get_current_principal(request: Request) -> AuthPrincipal:
    """FastAPI dependency returning the resolved AuthPrincipal."""
    return resolve_principal(request)


def require_operator(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
) -> AuthPrincipal:
    """Fail-closed operator authorization boundary for privileged routes.

    Enforced in both localhost and remote deployment modes.
    """
    settings: Settings = request.app.state.settings
    has_operator_creds = bool(
        settings.operator_tokens or settings.cookie_operator_tokens
    )
    if not has_operator_creds:
        raise ForbiddenError(
            message=(
                "Operator routes are disabled because no operator credentials "
                "are configured."
            ),
            code="operator_access_disabled",
        )
    if not principal.authenticated:
        raise UnauthorizedError(
            message="Operator authentication required.",
            code="auth_required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if principal.role != "operator":
        raise ForbiddenError(
            message="Operator role required for this resource.",
            code="operator_role_required",
        )
    return principal


def ensure_external_ai_allowed(
    settings: Settings, *, user_consented: bool = False
) -> None:
    """Fail-closed privacy guard blocking outbound AI/OCR services (F175, SEC-16)."""
    if not settings.allow_external_ai_services:
        raise ServiceUnavailableError(
            message="External AI/OCR services are disabled by policy.",
            code="external_ai_disabled",
        )
    if settings.external_ai_consent_required and not user_consented:
        raise ForbiddenError(
            message="Explicit user consent is required for external AI/OCR services.",
            code="external_ai_consent_required",
        )
