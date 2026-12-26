"""V1 single-page document export encoders: JPEG, PNG, PDF (F72–F74, F80)."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Literal

import numpy as np
from PIL import Image

ExportFormat = Literal["jpeg", "png", "pdf"]
PdfPageSize = Literal["auto", "a4", "letter"]

VALID_EXPORT_FORMATS: frozenset[str] = frozenset({"jpeg", "png", "pdf"})
VALID_PDF_PAGE_SIZES: frozenset[str] = frozenset({"auto", "a4", "letter"})

_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

_FORMAT_META: dict[ExportFormat, tuple[str, str]] = {
    "jpeg": (".jpg", "image/jpeg"),
    "png": (".png", "image/png"),
    "pdf": (".pdf", "application/pdf"),
}

# Standard paper dimensions (inches), rendered at 150 DPI for V1 canvas fitting.
_PDF_PAPER_INCHES: dict[str, tuple[float, float]] = {
    "a4": (8.27, 11.69),
    "letter": (8.5, 11.0),
}
_DEFAULT_PDF_DPI = 150


@dataclass(frozen=True)
class ExportArtifact:
    """Encoded export payload ready for atomic storage and download."""

    data: bytes
    filename: str
    media_type: str
    format: ExportFormat
    extension: str
    size_bytes: int


def sanitize_export_filename(raw_name: str | None, fmt: ExportFormat) -> str:
    """Sanitize optional user filename and append the canonical extension (F80).

    Neutralizes path separators, traversal sequences, null/control characters,
    quotes/CRLF header injection characters, and Windows reserved device names.
    """
    ext, _ = _FORMAT_META[fmt]
    default_stem = "scanned_document"
    if not raw_name:
        return f"{default_stem}{ext}"

    # Strip directory components from both POSIX and Windows style paths.
    name = raw_name.replace("\\", "/").split("/")[-1]
    # Remove control chars (including CR/LF/NUL) and unsafe characters.
    name = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]+", "", name).strip()
    # Remove any trailing extension to avoid double/mismatched extensions.
    for known_ext in (".jpg", ".jpeg", ".png", ".pdf"):
        if name.lower().endswith(known_ext):
            name = name[: -len(known_ext)]
            break

    # Keep only safe ASCII/alphanumeric/dash/underscore/space/dot characters.
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name)
    name = re.sub(r"[. ]+$", "", name).lstrip(". ")
    name = re.sub(r"\s+", "_", name).strip("_")
    if not name or name.upper() in _WINDOWS_RESERVED_NAMES:
        name = default_stem
    name = name[:80]
    return f"{name}{ext}"


def _numpy_to_pil(image: np.ndarray, *, composite_alpha_white: bool) -> Image.Image:
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("Export image must be a non-empty NumPy array.")
    if image.dtype != np.uint8:
        raise ValueError(f"Expected uint8 image buffer, got {image.dtype}.")

    if image.ndim == 2:
        return Image.fromarray(image, mode="L")
    if image.ndim == 3 and image.shape[2] == 3:
        # OpenCV uses BGR ordering; convert to RGB for Pillow encoding.
        rgb = image[:, :, ::-1]
        return Image.fromarray(np.ascontiguousarray(rgb), mode="RGB")
    if image.ndim == 3 and image.shape[2] == 4:
        rgba = image[:, :, [2, 1, 0, 3]]
        pil_rgba = Image.fromarray(np.ascontiguousarray(rgba), mode="RGBA")
        if composite_alpha_white:
            bg = Image.new("RGB", pil_rgba.size, (255, 255, 255))
            bg.paste(pil_rgba, mask=pil_rgba.split()[3])
            return bg
        return pil_rgba
    raise ValueError(f"Unsupported image shape for export: {image.shape}.")


def encode_jpeg(image: np.ndarray, *, quality: int = 90) -> bytes:
    """Encode image as standard JPEG with alpha white-composite and zero EXIF (F72)."""
    if not (10 <= int(quality) <= 100):
        raise ValueError("JPEG quality must be between 10 and 100.")
    pil_img = _numpy_to_pil(image, composite_alpha_white=True)
    if pil_img.mode not in ("RGB", "L"):
        pil_img = pil_img.convert("RGB")
    buf = io.BytesIO()
    # Explicitly pass empty exif bytes so camera/GPS metadata is never emitted.
    pil_img.save(buf, format="JPEG", quality=int(quality), optimize=True, exif=b"")
    data = buf.getvalue()
    if not data.startswith(b"\xff\xd8\xff"):
        raise RuntimeError("Encoded JPEG failed magic-byte validation.")
    return data


def encode_png(image: np.ndarray, *, compress_level: int = 6) -> bytes:
    """Encode image as lossless PNG without extraneous private metadata chunks (F73)."""
    if not (0 <= int(compress_level) <= 9):
        raise ValueError("PNG compress_level must be between 0 and 9.")
    pil_img = _numpy_to_pil(image, composite_alpha_white=False)
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG", compress_level=int(compress_level), pnginfo=None)
    data = buf.getvalue()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError("Encoded PNG failed magic-byte validation.")
    return data


def encode_single_page_pdf(
    image: np.ndarray,
    *,
    page_size: PdfPageSize = "auto",
    quality: int = 90,
) -> bytes:
    """Encode processed scan into a single-page standards-compliant PDF (F74).

    Known V1 limitation (L-03): When page_size is 'a4' or 'letter', very small
    input images are scaled up to fit the 150 DPI paper canvas.
    """
    if page_size not in VALID_PDF_PAGE_SIZES:
        raise ValueError(f"Unsupported PDF page_size: {page_size!r}")
    if not (10 <= int(quality) <= 100):
        raise ValueError("PDF image quality must be between 10 and 100.")

    pil_img = _numpy_to_pil(image, composite_alpha_white=True)
    if pil_img.mode not in ("RGB", "L"):
        pil_img = pil_img.convert("RGB")

    if page_size in _PDF_PAPER_INCHES:
        paper_w_in, paper_h_in = _PDF_PAPER_INCHES[page_size]
        # Match landscape vs portrait page orientation to the scanned image.
        if pil_img.width > pil_img.height:
            paper_w_in, paper_h_in = paper_h_in, paper_w_in

        target_w = max(1, int(round(paper_w_in * _DEFAULT_PDF_DPI)))
        target_h = max(1, int(round(paper_h_in * _DEFAULT_PDF_DPI)))
        canvas_mode = "L" if pil_img.mode == "L" else "RGB"
        bg_color = 255 if canvas_mode == "L" else (255, 255, 255)
        canvas = Image.new(canvas_mode, (target_w, target_h), bg_color)

        scale = min(
            float(target_w) / float(pil_img.width),
            float(target_h) / float(pil_img.height),
        )
        fit_w = max(1, int(round(pil_img.width * scale)))
        fit_h = max(1, int(round(pil_img.height * scale)))
        resized = pil_img.resize((fit_w, fit_h), Image.Resampling.LANCZOS)
        offset_x = (target_w - fit_w) // 2
        offset_y = (target_h - fit_h) // 2
        canvas.paste(resized, (offset_x, offset_y))
        page_img = canvas
    else:
        page_img = pil_img

    buf = io.BytesIO()
    page_img.save(
        buf,
        format="PDF",
        resolution=float(_DEFAULT_PDF_DPI),
        quality=int(quality),
    )
    data = buf.getvalue()
    if not data.startswith(b"%PDF-"):
        raise RuntimeError("Encoded PDF failed header validation.")
    return data


def export_document(
    image: np.ndarray,
    *,
    fmt: ExportFormat,
    filename: str | None = None,
    quality: int = 90,
    pdf_page_size: PdfPageSize = "auto",
) -> ExportArtifact:
    """Encode image to requested V1 export format and return a validated artifact."""
    if fmt not in VALID_EXPORT_FORMATS:
        raise ValueError(f"Unsupported export format: {fmt!r}")

    ext, media_type = _FORMAT_META[fmt]
    safe_name = sanitize_export_filename(filename, fmt)

    if fmt == "jpeg":
        data = encode_jpeg(image, quality=quality)
    elif fmt == "png":
        data = encode_png(image)
    else:
        data = encode_single_page_pdf(image, page_size=pdf_page_size, quality=quality)

    return ExportArtifact(
        data=data,
        filename=safe_name,
        media_type=media_type,
        format=fmt,
        extension=ext,
        size_bytes=len(data),
    )
