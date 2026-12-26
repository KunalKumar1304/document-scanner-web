"""Unit tests for V1 JPEG, PNG, PDF export and filename sanitization (F72–F74, F80)."""

from __future__ import annotations

import io
import re

import numpy as np
import pytest
from PIL import Image

from app.export import export_document, sanitize_export_filename


def _sample_bgr() -> np.ndarray:
    img = np.full((300, 200, 3), 245, dtype=np.uint8)
    img[40:80, 30:170] = (30, 50, 180)
    return img


def test_jpeg_export_magic_alpha_composite_and_exif_strip() -> None:
    """F72: Valid JPEG magic bytes, alpha composited onto white, zero EXIF."""
    bgra = np.zeros((100, 100, 4), dtype=np.uint8)
    bgra[:, :, 3] = 0  # Fully transparent -> must composite to white.
    artifact = export_document(bgra, fmt="jpeg", filename="receipt", quality=90)
    assert artifact.data.startswith(b"\xff\xd8\xff")
    assert artifact.media_type == "image/jpeg"
    assert artifact.filename == "receipt.jpg"
    assert artifact.size_bytes == len(artifact.data)

    with Image.open(io.BytesIO(artifact.data)) as decoded:
        assert decoded.mode == "RGB"
        assert decoded.getpixel((50, 50)) == (255, 255, 255)
        assert not decoded.getexif()


def test_png_export_lossless_roundtrip() -> None:
    """F73: Valid PNG signature and exact pixel preservation."""
    src = _sample_bgr()
    artifact = export_document(src, fmt="png", filename="scan_page")
    assert artifact.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert artifact.filename == "scan_page.png"
    assert artifact.media_type == "image/png"

    with Image.open(io.BytesIO(artifact.data)) as decoded:
        rgb = np.array(decoded)
        bgr = rgb[:, :, ::-1]
        assert np.array_equal(bgr, src)


@pytest.mark.parametrize("page_size", ["auto", "a4", "letter"])
def test_single_page_pdf_export(page_size: str) -> None:
    """F74: Valid single-page %PDF- output for Auto, A4, and Letter."""
    src = _sample_bgr()
    artifact = export_document(
        src,
        fmt="pdf",
        filename="contract.pdf",
        pdf_page_size=page_size,  # type: ignore[arg-type]
    )
    assert artifact.data.startswith(b"%PDF-")
    assert artifact.filename == "contract.pdf"
    assert artifact.media_type == "application/pdf"
    # Verify single /Type /Page object (excluding /Pages).
    pages = re.findall(rb"/Type\s*/Page(?!s)\b", artifact.data)
    assert len(pages) == 1


@pytest.mark.parametrize(
    ("raw", "fmt", "expected"),
    [
        ("../../etc/passwd", "pdf", "passwd.pdf"),
        ("..\\..\\Windows\\System32\\cmd.exe", "png", "cmd.exe.png"),
        ("bad\r\nInjected: header.jpg", "jpeg", "badInjected_header.jpg"),
        ("CON", "pdf", "scanned_document.pdf"),
        ("", "png", "scanned_document.png"),
    ],
)
def test_sanitize_export_filename(raw: str, fmt: str, expected: str) -> None:
    """F80: Neutralize traversal, CRLF, reserved Windows names, and empty names."""
    assert sanitize_export_filename(raw, fmt) == expected  # type: ignore[arg-type]


def test_export_rejects_invalid_format_and_quality() -> None:
    src = _sample_bgr()
    with pytest.raises(ValueError):
        export_document(src, fmt="tiff")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        export_document(src, fmt="jpeg", quality=5)
