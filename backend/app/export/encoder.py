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
ExtendedPdfPageSize = Literal["original", "auto", "a4", "letter", "id_card"]
FitMode = Literal["contain", "cover", "stretch"]
QualityTier = Literal["compact", "balanced", "archival"]
PdfCompression = Literal["jpeg", "flate"]
ZipItemFormat = Literal["jpeg", "png", "pdf"]

VALID_EXPORT_FORMATS: frozenset[str] = frozenset({"jpeg", "png", "pdf"})
VALID_PDF_PAGE_SIZES: frozenset[str] = frozenset({"auto", "a4", "letter"})
VALID_EXTENDED_PDF_PAGE_SIZES: frozenset[str] = frozenset(
    {"original", "auto", "a4", "letter", "id_card"}
)
VALID_FIT_MODES: frozenset[str] = frozenset({"contain", "cover", "stretch"})
VALID_PDF_DPIS: frozenset[int] = frozenset({150, 200, 300})
VALID_QUALITY_TIERS: dict[str, int] = {
    "compact": 60,
    "balanced": 82,
    "archival": 95,
}
PAPER_SIZE_INCHES: dict[str, tuple[float, float]] = {
    "a4": (8.27, 11.69),
    "letter": (8.5, 11.0),
    "id_card": (3.370, 2.125),
}
_KNOWN_EXTENSIONS: tuple[str, ...] = (".jpg", ".jpeg", ".png", ".pdf", ".zip")
_NAMING_TOKEN_RE = re.compile(r"\{([^{}]*)\}")
_ALLOWED_NAMING_TOKENS: frozenset[str] = frozenset(
    {"prefix", "date", "index", "index:03d"}
)
_SAFE_LITERAL_RE = re.compile(r"^[A-Za-z0-9._ -]*$")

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


@dataclass(frozen=True)
class ExportGeometry:
    """Resolved PDF page MediaBox, raster pixel box, placement, and effective DPI."""

    page_w_pt: float
    page_h_pt: float
    embedded_w_px: int
    embedded_h_px: int
    draw_w_pt: float
    draw_h_pt: float
    offset_x_pt: float
    offset_y_pt: float
    clip_to_page: bool
    eff_dpi_x: float
    eff_dpi_y: float


def sanitize_export_stem(
    raw_name: str | None, *, default_stem: str = "scanned_document"
) -> str:
    """Sanitize a filename stem (stripping paths, CRLF, reserved names & .zip)."""
    if not raw_name:
        return default_stem

    # Strip directory components from both POSIX and Windows style paths.
    name = raw_name.replace("\\", "/").split("/")[-1]
    # Remove control chars (including CR/LF/NUL) and unsafe characters.
    name = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]+", "", name).strip()
    # Remove any trailing known extension to avoid double/mismatched extensions.
    for known_ext in _KNOWN_EXTENSIONS:
        if name.lower().endswith(known_ext):
            name = name[: -len(known_ext)]
            break

    # Keep only safe ASCII/alphanumeric/dash/underscore/space/dot characters.
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name)
    name = re.sub(r"[. ]+$", "", name).lstrip(". ")
    name = re.sub(r"\s+", "_", name).strip("_")
    name = name.replace("..", "_")
    base_name = name.split(".", 1)[0].rstrip(" ").upper()
    if not name or base_name in _WINDOWS_RESERVED_NAMES:
        name = default_stem
    return name[:80]


def sanitize_export_filename(raw_name: str | None, fmt: ExportFormat) -> str:
    """Sanitize optional user filename and append the canonical extension (F80).

    Neutralizes path separators, traversal sequences, null/control characters,
    quotes/CRLF header injection characters, trailing .zip/.pdf/.png/.jpg, and
    Windows reserved device names.
    """
    ext, _ = _FORMAT_META[fmt]
    return f"{sanitize_export_stem(raw_name)}{ext}"


def resolve_quality_tier(
    quality: int | None,
    quality_tier: QualityTier | None,
    *,
    default: int = 82,
) -> int:
    """Resolve effective JPEG quality from explicit value or named tier (F76)."""
    if quality is not None:
        if isinstance(quality, bool) or not isinstance(quality, int):
            raise ValueError("quality must be an integer, not a boolean.")
        if not (10 <= quality <= 100):
            raise ValueError("quality must be between 10 and 100.")
        return quality
    if quality_tier is not None:
        if quality_tier not in VALID_QUALITY_TIERS:
            raise ValueError(f"Unsupported quality_tier: {quality_tier!r}")
        return VALID_QUALITY_TIERS[quality_tier]
    return default


def validate_naming_pattern(pattern: str | None) -> str:
    """Validate an export naming pattern strictly against allowlisted tokens."""
    if pattern is None:
        return "{index:03d}_{prefix}"
    if not isinstance(pattern, str) or not pattern or len(pattern) > 80:
        raise ValueError("naming_pattern must be a non-empty string (<= 80 chars).")
    if (
        "/" in pattern
        or "\\" in pattern
        or ".." in pattern
        or "\x00" in pattern
        or "\r" in pattern
        or "\n" in pattern
    ):
        raise ValueError("naming_pattern contains forbidden path/control characters.")

    pos = 0
    for match in _NAMING_TOKEN_RE.finditer(pattern):
        literal = pattern[pos : match.start()]
        if "{" in literal or "}" in literal or not _SAFE_LITERAL_RE.match(literal):
            raise ValueError("naming_pattern contains disallowed literal characters.")
        token = match.group(1)
        if token not in _ALLOWED_NAMING_TOKENS:
            raise ValueError(f"Disallowed naming_pattern token: {token!r}.")
        pos = match.end()

    tail = pattern[pos:]
    if "{" in tail or "}" in tail or not _SAFE_LITERAL_RE.match(tail):
        raise ValueError("naming_pattern contains disallowed literal characters.")
    return pattern


def render_naming_pattern(
    pattern: str,
    *,
    prefix: str,
    date_str: str,
    index: int,
) -> str:
    """Render a validated allowlist naming pattern safely (never calls str.format)."""
    safe_pattern = validate_naming_pattern(pattern)
    safe_prefix = sanitize_export_stem(prefix)
    safe_date = re.sub(r"[^0-9]", "", date_str)[:8] or "00000000"
    replacements = {
        "prefix": safe_prefix,
        "date": safe_date,
        "index": str(int(index)),
        "index:03d": f"{int(index):03d}",
    }
    rendered = _NAMING_TOKEN_RE.sub(
        lambda m: replacements[m.group(1)],
        safe_pattern,
    )
    return sanitize_export_stem(rendered)


def compute_export_dimensions(
    src_w: int,
    src_h: int,
    *,
    page_size: ExtendedPdfPageSize = "original",
    dpi: int = 150,
    fit_mode: FitMode = "contain",
) -> ExportGeometry:
    """Compute PDF MediaBox, no-upscale raster box, placement & effective DPI (D8).

    Distinguishes three separate concepts:
    1. Raster resampling: ``embedded_w_px <= src_w`` and ``embedded_h_px <= src_h``
       always (downscale only; never synthesize additional pixels).
    2. PDF placement: scales the embedded raster within ``MediaBox`` per
       ``contain``, ``cover`` (clipped via ``re W n``), or ``stretch``.
    3. Effective DPI: ``embedded_px / (draw_pt / 72.0)`` along each axis.
    """
    if src_w < 1 or src_h < 1:
        raise ValueError("Source image dimensions must be positive.")
    if page_size not in VALID_EXTENDED_PDF_PAGE_SIZES:
        raise ValueError(f"Unsupported page_size: {page_size!r}")
    if isinstance(dpi, bool) or dpi not in VALID_PDF_DPIS:
        raise ValueError(f"Unsupported dpi: {dpi!r} (allowed: 150, 200, 300).")
    if fit_mode not in VALID_FIT_MODES:
        raise ValueError(f"Unsupported fit_mode: {fit_mode!r}")

    if page_size in ("auto", "original"):
        page_w_pt = (float(src_w) / float(dpi)) * 72.0
        page_h_pt = (float(src_h) / float(dpi)) * 72.0
        return ExportGeometry(
            page_w_pt=page_w_pt,
            page_h_pt=page_h_pt,
            embedded_w_px=src_w,
            embedded_h_px=src_h,
            draw_w_pt=page_w_pt,
            draw_h_pt=page_h_pt,
            offset_x_pt=0.0,
            offset_y_pt=0.0,
            clip_to_page=False,
            eff_dpi_x=float(dpi),
            eff_dpi_y=float(dpi),
        )

    pw, ph = PAPER_SIZE_INCHES[page_size]
    short_in, long_in = (pw, ph) if pw <= ph else (ph, pw)
    if src_w > src_h:
        paper_w_in, paper_h_in = long_in, short_in
    else:
        paper_w_in, paper_h_in = short_in, long_in

    page_w_pt = paper_w_in * 72.0
    page_h_pt = paper_h_in * 72.0
    box_w = max(1, int(round(paper_w_in * dpi)))
    box_h = max(1, int(round(paper_h_in * dpi)))

    # 1. Raster resampling: downscale only, never upscale.
    if fit_mode == "contain":
        rscale = min(float(box_w) / float(src_w), float(box_h) / float(src_h))
        if rscale < 1.0:
            emb_w = max(1, min(src_w, int(round(src_w * rscale))))
            emb_h = max(1, min(src_h, int(round(src_h * rscale))))
        else:
            emb_w, emb_h = src_w, src_h
    elif fit_mode == "cover":
        rscale = max(float(box_w) / float(src_w), float(box_h) / float(src_h))
        if rscale < 1.0:
            emb_w = max(1, min(src_w, int(round(src_w * rscale))))
            emb_h = max(1, min(src_h, int(round(src_h * rscale))))
        else:
            emb_w, emb_h = src_w, src_h
    else:  # stretch
        emb_w = min(src_w, box_w)
        emb_h = min(src_h, box_h)

    # 2. PDF physical placement rectangle within MediaBox.
    if fit_mode == "contain":
        pscale = min(page_w_pt / float(emb_w), page_h_pt / float(emb_h))
        draw_w_pt = float(emb_w) * pscale
        draw_h_pt = float(emb_h) * pscale
        offset_x_pt = (page_w_pt - draw_w_pt) / 2.0
        offset_y_pt = (page_h_pt - draw_h_pt) / 2.0
        clip_to_page = False
    elif fit_mode == "cover":
        pscale = max(page_w_pt / float(emb_w), page_h_pt / float(emb_h))
        draw_w_pt = float(emb_w) * pscale
        draw_h_pt = float(emb_h) * pscale
        offset_x_pt = (page_w_pt - draw_w_pt) / 2.0
        offset_y_pt = (page_h_pt - draw_h_pt) / 2.0
        clip_to_page = True
    else:  # stretch
        draw_w_pt = page_w_pt
        draw_h_pt = page_h_pt
        offset_x_pt = 0.0
        offset_y_pt = 0.0
        clip_to_page = False

    # 3. Effective DPI based on embedded pixel count & physical placement size.
    eff_dpi_x = float(emb_w) / (draw_w_pt / 72.0)
    eff_dpi_y = float(emb_h) / (draw_h_pt / 72.0)

    return ExportGeometry(
        page_w_pt=page_w_pt,
        page_h_pt=page_h_pt,
        embedded_w_px=emb_w,
        embedded_h_px=emb_h,
        draw_w_pt=draw_w_pt,
        draw_h_pt=draw_h_pt,
        offset_x_pt=offset_x_pt,
        offset_y_pt=offset_y_pt,
        clip_to_page=clip_to_page,
        eff_dpi_x=eff_dpi_x,
        eff_dpi_y=eff_dpi_y,
    )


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
