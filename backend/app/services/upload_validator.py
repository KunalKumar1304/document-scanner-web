"""Streaming upload validation, magic-byte checking, decode & EXIF normalization.

Covers SRS SEC-04, SEC-11, F05-F08, F101, F4-09, F4-17.
"""

from __future__ import annotations

import asyncio
import io
import logging
from dataclasses import dataclass

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import Settings
from app.core.errors import (
    GatewayTimeoutError,
    PayloadTooLargeError,
    UnprocessableEntityError,
    UnsupportedMediaTypeError,
)
from app.core.logging import redact_filename
from app.core.storage import generate_safe_filename

logger = logging.getLogger("app.uploads")

_MEDIA_TYPES: dict[str, str] = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}

_EXTENSION_TO_FORMAT: dict[str, str] = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
}


@dataclass(frozen=True)
class ValidatedImage:
    """Normalized, metadata-stripped image verified safe to store."""

    data: bytes
    width: int
    height: int
    format: str
    media_type: str
    safe_filename: str


def detect_magic_format(header: bytes) -> str | None:
    """Identify supported image format purely from leading magic bytes."""
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "WEBP"
    return None


async def read_upload_bounded(
    upload: UploadFile,
    *,
    max_bytes: int,
    chunk_bytes: int,
    read_timeout_seconds: float | None = None,
) -> bytes:
    """Stream upload chunks enforcing max_bytes and optional per-chunk timeout."""
    buffer = bytearray()
    while True:
        read_coro = upload.read(chunk_bytes)
        if read_timeout_seconds is not None:
            try:
                chunk = await asyncio.wait_for(read_coro, timeout=read_timeout_seconds)
            except TimeoutError as exc:
                raise GatewayTimeoutError(
                    message="Timed out while receiving uploaded file data.",
                    code="upload_timeout",
                ) from exc
        else:
            chunk = await read_coro
        if not chunk:
            break
        if len(buffer) + len(chunk) > max_bytes:
            raise PayloadTooLargeError(
                message=(
                    f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes."
                ),
                code="upload_too_large",
            )
        buffer.extend(chunk)
    if not buffer:
        raise UnprocessableEntityError(
            message="Uploaded file is empty.",
            code="empty_upload",
        )
    return bytes(buffer)


def _check_filename_sanity(filename: str | None) -> str | None:
    """Reject null-byte filenames and return optional lowercased extension only."""
    if filename is None:
        return None
    if "\x00" in filename:
        raise UnprocessableEntityError(
            message="Invalid uploaded filename.",
            code="invalid_filename",
        )
    if ".." in filename or "/" in filename or "\\" in filename:
        logger.warning(
            "Client supplied traversal-like filename; discarding original name",
            extra={"file_hint": redact_filename(filename)},
        )
    _, dot, ext = filename.rpartition(".")
    if dot and ext:
        return f".{ext.lower()}"
    return None


def _reencode_clean_image(img: Image.Image, fmt: str) -> bytes:
    """Re-encode normalized image stripping EXIF/GPS/embedded metadata."""
    output = io.BytesIO()
    if fmt == "JPEG":
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.save(output, format="JPEG", quality=92, optimize=False)
    elif fmt == "PNG":
        if img.mode not in ("RGB", "RGBA", "L", "LA"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        img.save(output, format="PNG")
    elif fmt == "WEBP":
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        img.save(output, format="WEBP", quality=92)
    else:
        raise UnsupportedMediaTypeError(
            message="Unsupported image format.",
            code="unsupported_format",
        )
    return output.getvalue()


def validate_and_normalize_image(
    raw_bytes: bytes,
    *,
    settings: Settings,
    original_filename: str | None = None,
) -> ValidatedImage:
    """Validate magic bytes, dimensions, bomb limits, full decode & EXIF normalize.

    NOTE (F4-17): Does NOT mutate process-global Image.MAX_IMAGE_PIXELS.
    Pillow's built-in safe global default remains intact while exact per-instance
    width * height <= settings.max_image_pixels is enforced on lazy header data
    prior to img.load().
    """
    ext = _check_filename_sanity(original_filename)

    if len(raw_bytes) > settings.max_upload_bytes:
        raise PayloadTooLargeError(
            message=(
                f"Uploaded file exceeds maximum allowed size of "
                f"{settings.max_upload_bytes} bytes."
            ),
            code="upload_too_large",
        )
    if not raw_bytes:
        raise UnprocessableEntityError(
            message="Uploaded file is empty.",
            code="empty_upload",
        )

    # 1. Magic-byte / file-signature validation
    magic_format = detect_magic_format(raw_bytes[:16])
    if magic_format is None or magic_format not in settings.allowed_image_formats:
        logger.warning(
            "Rejected upload with unsupported or invalid magic signature",
            extra={
                "file_hint": redact_filename(original_filename),
                "size_bytes": len(raw_bytes),
            },
        )
        raise UnsupportedMediaTypeError(
            message="Unsupported or invalid image file signature.",
            code="invalid_image_signature",
        )

    if ext is not None and ext in _EXTENSION_TO_FORMAT:
        declared_fmt = _EXTENSION_TO_FORMAT[ext]
        if declared_fmt != magic_format:
            logger.warning(
                "Upload extension does not match magic bytes",
                extra={"file_hint": redact_filename(original_filename)},
            )
            raise UnsupportedMediaTypeError(
                message="File extension does not match detected image format.",
                code="format_mismatch",
            )

    # 2. Lazy header parse + per-instance dimension/pixel checks before full decode
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            detected_format = (img.format or "").upper()
            if detected_format != magic_format:
                raise UnsupportedMediaTypeError(
                    message="Decoded image format does not match file signature.",
                    code="format_mismatch",
                )
            if detected_format not in settings.allowed_image_formats:
                raise UnsupportedMediaTypeError(
                    message="Unsupported image format.",
                    code="unsupported_format",
                )

            width, height = img.size
            if width < 1 or height < 1:
                raise UnprocessableEntityError(
                    message="Image dimensions must be positive.",
                    code="invalid_dimensions",
                )
            if width * height > settings.max_image_pixels:
                raise PayloadTooLargeError(
                    message="Image pixel count exceeds decompression-bomb limit.",
                    code="image_pixel_limit_exceeded",
                )
            if width > settings.max_image_width or height > settings.max_image_height:
                raise UnprocessableEntityError(
                    message="Image dimensions exceed maximum allowed bounds.",
                    code="image_dimensions_exceeded",
                )

            # 3. Full actual pixel decode to catch truncated/malformed payloads
            img.load()

            # 4. EXIF orientation normalization (F07)
            normalized = ImageOps.exif_transpose(img)
            norm_width, norm_height = normalized.size
            if norm_width < 1 or norm_height < 1:
                raise UnprocessableEntityError(
                    message="Normalized image dimensions are invalid.",
                    code="invalid_dimensions",
                )

            # 5. Re-encode cleanly without EXIF/GPS metadata
            clean_bytes = _reencode_clean_image(normalized, detected_format)
            safe_filename = generate_safe_filename(detected_format)
    except Image.DecompressionBombError as exc:
        raise PayloadTooLargeError(
            message="Image rejected by decompression-bomb protection.",
            code="decompression_bomb_detected",
        ) from exc
    except (UnidentifiedImageError, SyntaxError, ValueError, OSError) as exc:
        logger.warning(
            "Rejected malformed image upload",
            extra={
                "file_hint": redact_filename(original_filename),
                "error_type": type(exc).__name__,
            },
        )
        raise UnprocessableEntityError(
            message="Uploaded file contains malformed or unreadable image data.",
            code="malformed_image",
        ) from exc

    return ValidatedImage(
        data=clean_bytes,
        width=norm_width,
        height=norm_height,
        format=detected_format,
        media_type=_MEDIA_TYPES[detected_format],
        safe_filename=safe_filename,
    )
