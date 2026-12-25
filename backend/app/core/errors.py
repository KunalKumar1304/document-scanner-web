"""Standardized application exceptions and safe FastAPI error handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import (
    contains_sensitive_pattern,
    correlation_id_ctx,
    sanitize_mapping,
    sanitize_string,
)
from app.models.schemas import ErrorDetail, ErrorResponse

logger = logging.getLogger("app.errors")


class AppError(Exception):
    """Base error producing a consistent API JSON error envelope."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers
        self.details = details


class BadRequestError(AppError):
    def __init__(
        self,
        message: str = "Bad request.",
        code: str = "bad_request",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=code,
            message=message,
            details=details,
        )


class UnauthorizedError(AppError):
    def __init__(
        self,
        message: str = "Authentication required.",
        code: str = "unauthorized",
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code=code,
            message=message,
            headers=headers,
        )


class ForbiddenError(AppError):
    def __init__(
        self,
        message: str = "Access denied.",
        code: str = "forbidden",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            code=code,
            message=message,
        )


class NotFoundError(AppError):
    def __init__(
        self,
        message: str = "Resource not found.",
        code: str = "not_found",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            code=code,
            message=message,
        )


class ConflictError(AppError):
    def __init__(
        self,
        message: str = "Resource conflict.",
        code: str = "conflict",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            code=code,
            message=message,
        )


class PayloadTooLargeError(AppError):
    def __init__(
        self,
        message: str = "Payload exceeds configured limit.",
        code: str = "payload_too_large",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code=code,
            message=message,
        )


class UnsupportedMediaTypeError(AppError):
    def __init__(
        self,
        message: str = "Unsupported media type.",
        code: str = "unsupported_media_type",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code=code,
            message=message,
        )


class UnprocessableEntityError(AppError):
    def __init__(
        self,
        message: str = "Input could not be processed.",
        code: str = "unprocessable_entity",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=code,
            message=message,
            details=details,
        )


class RateLimitError(AppError):
    def __init__(
        self,
        message: str = "Rate or capacity limit exceeded.",
        code: str = "rate_limited",
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code=code,
            message=message,
            headers=headers,
        )


class OutputLimitExceededError(AppError):
    """Raised when subprocess combined stdout/stderr exceeds memory cap (F4-01)."""

    def __init__(
        self,
        message: str = "Subprocess output exceeded the configured memory limit.",
        code: str = "subprocess_output_limit_exceeded",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_502_BAD_GATEWAY,
            code=code,
            message=message,
        )


class ServiceUnavailableError(AppError):
    def __init__(
        self,
        message: str = "Service temporarily unavailable.",
        code: str = "service_unavailable",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code=code,
            message=message,
        )


class StoragePermissionError(ServiceUnavailableError):
    """Raised when required OS storage permission hardening fails closed (F4-05)."""

    def __init__(
        self,
        message: str = "Secure storage permissions could not be verified.",
        code: str = "storage_permission_error",
    ) -> None:
        super().__init__(message=message, code=code)


class GatewayTimeoutError(AppError):
    def __init__(
        self,
        message: str = "Operation timed out.",
        code: str = "timeout",
    ) -> None:
        super().__init__(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            code=code,
            message=message,
        )


_SAFE_STATUS_MESSAGES: dict[int, str] = {
    400: "Bad request.",
    401: "Authentication required.",
    403: "Access denied.",
    404: "Not Found",
    405: "Method Not Allowed",
    409: "Conflict.",
    413: "Payload too large.",
    415: "Unsupported media type.",
    422: "Unprocessable entity.",
    429: "Too many requests.",
    500: "An unexpected internal error occurred.",
    502: "Bad gateway.",
    503: "Service temporarily unavailable.",
    504: "Operation timed out.",
}


def build_error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Create a sanitized JSONResponse conforming to ErrorResponse (F4-18)."""
    cid = correlation_id_ctx.get()
    safe_message = sanitize_string(message, scrub_paths=True)
    safe_details = (
        sanitize_mapping(details, scrub_paths=True) if details is not None else None
    )
    body = ErrorResponse(
        error=ErrorDetail(
            code=code,
            message=safe_message,
            correlation_id=cid,
            details=safe_details,
        )
    )
    response_headers = dict(headers or {})
    if cid and cid != "-":
        response_headers.setdefault("X-Request-ID", cid)
    response_headers.setdefault("X-Content-Type-Options", "nosniff")
    response_headers.setdefault("X-Frame-Options", "DENY")
    response_headers.setdefault("Referrer-Policy", "same-origin")
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(exclude_none=True),
        headers=response_headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register centralized exception handlers ensuring no raw stack/path leaks."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "Application error",
            extra={
                "error_code": exc.code,
                "status_code": exc.status_code,
                "method": request.method,
                "path": request.url.path,
            },
        )
        return build_error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Expose field locations and message types only — never echo raw uploaded input.
        safe_errors = [
            {
                "loc": [
                    sanitize_string(str(part), scrub_paths=True)
                    for part in err.get("loc", ())
                ],
                "msg": sanitize_string(
                    str(err.get("msg", "Invalid value")), scrub_paths=True
                ),
                "type": str(err.get("type", "validation_error")),
            }
            for err in exc.errors()
        ]
        return build_error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="validation_error",
            message="Request validation failed.",
            details={"fields": safe_errors},
        )

    @app.exception_handler(StarletteHTTPException)
    @app.exception_handler(HTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code_map = {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            405: "method_not_allowed",
            409: "conflict",
            413: "payload_too_large",
            415: "unsupported_media_type",
            422: "unprocessable_entity",
            429: "rate_limited",
            502: "bad_gateway",
            503: "service_unavailable",
            504: "timeout",
        }
        raw_detail = str(exc.detail) if exc.detail else ""
        if (
            exc.status_code >= 500
            or not raw_detail
            or contains_sensitive_pattern(raw_detail)
        ):
            safe_msg = _SAFE_STATUS_MESSAGES.get(exc.status_code, "Request failed.")
        else:
            safe_msg = raw_detail

        return build_error_response(
            status_code=exc.status_code,
            code=code_map.get(exc.status_code, "http_error"),
            message=safe_msg,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled server error",
            extra={
                "error_type": type(exc).__name__,
                "method": request.method,
                "path": request.url.path,
            },
        )
        return build_error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="internal_error",
            message="An unexpected internal error occurred.",
        )
