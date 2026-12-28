"""Zero-dependency incremental PDF 1.4 writer (SRS v1.3 D8, F75–F78).

Uses Python stdlib (``io``, ``os``, ``tempfile``, ``zlib``) plus existing
Pillow/OpenCV and ``rotate_orthogonal``; processes one page in RAM at a time.
"""

from __future__ import annotations

import io
import os
import tempfile
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from app.export.encoder import (
    ExtendedPdfPageSize,
    FitMode,
    PdfCompression,
    compute_export_dimensions,
)
from app.scanner.homography import rotate_orthogonal


class ExportCancelledError(Exception):
    """Raised when cooperative export cancellation prevents publication."""


class ExportTooLargeError(Exception):
    """Raised when an export stream exceeds ``max_export_bytes``."""


@dataclass(frozen=True)
class ExportPageInput:
    """Single source page description handed to PDF/ZIP writers."""

    source_path: Path
    rotation_deg: int = 0
    stem: str = "page"


@dataclass(frozen=True)
class PdfPageMeta:
    """Per-page geometric and resolution metadata returned by the PDF writer."""

    page_index: int
    page_w_pt: float
    page_h_pt: float
    embedded_w_px: int
    embedded_h_px: int
    draw_w_pt: float
    draw_h_pt: float
    eff_dpi_x: float
    eff_dpi_y: float
    color_space: str
    filter_name: str
    clip_to_page: bool


@dataclass(frozen=True)
class PdfWriteResult:
    """Completed multi-page PDF artifact summary."""

    output_path: Path
    size_bytes: int
    page_count: int
    pages: tuple[PdfPageMeta, ...]


def normalize_pil_for_pdf(pil_img: Image.Image) -> Image.Image:
    """Normalize Pillow image modes/depths strictly to uint8 RGB or L (D8).

    Explicitly handles: RGB, L, binary 1, RGBA, LA, P (opaque and tRNS),
    16-bit PNG (I;16*), CMYK, and unexpected modes. Transparent pixels are
    alpha-composited onto solid opaque white.
    """
    mode = pil_img.mode
    if mode == "RGB":
        return pil_img.copy()
    if mode == "L":
        return pil_img.copy()
    if mode == "1":
        # Convert 1-bit binary to 8-bit L ({0, 255}) for universal viewer safety.
        return pil_img.convert("L")
    if mode == "RGBA":
        rgba = pil_img
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[3])
        return bg
    if mode == "LA":
        la = pil_img
        bg_l = Image.new("L", la.size, 255)
        bg_l.paste(la.split()[0], mask=la.split()[1])
        return bg_l
    if mode == "PA":
        rgba = pil_img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[3])
        return bg
    if mode == "P":
        if "transparency" in pil_img.info:
            rgba = pil_img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            return bg
        return pil_img.convert("RGB")
    if mode.startswith("I;16") or mode == "I":
        arr = np.asarray(pil_img)
        if arr.dtype == np.uint16:
            arr8 = np.right_shift(arr, 8).astype(np.uint8)
        else:
            max_val = int(arr.max()) if arr.size else 0
            if max_val > 255:
                arr8 = np.clip(arr >> 8, 0, 255).astype(np.uint8)
            else:
                arr8 = np.clip(arr, 0, 255).astype(np.uint8)
        return Image.fromarray(np.ascontiguousarray(arr8), mode="L")
    # CMYK or any other mode -> 8-bit RGB
    return pil_img.convert("RGB")


def _rotate_pil_orthogonal(pil_img: Image.Image, rotation_deg: int) -> Image.Image:
    if rotation_deg == 0:
        return pil_img
    arr = np.asarray(pil_img)
    rotated = rotate_orthogonal(arr, rotation_deg)
    return Image.fromarray(np.ascontiguousarray(rotated), mode=pil_img.mode)


def _encode_pdf_image_stream(
    pil_img: Image.Image,
    *,
    compression: PdfCompression,
    quality: int,
    png_compress_level: int,
) -> tuple[bytes, str, str]:
    color_space = "/DeviceGray" if pil_img.mode == "L" else "/DeviceRGB"
    channels = 1 if pil_img.mode == "L" else 3
    if compression == "jpeg":
        buf = io.BytesIO()
        pil_img.save(
            buf,
            format="JPEG",
            quality=int(quality),
            optimize=True,
            exif=b"",
        )
        data = buf.getvalue()
        if not data.startswith(b"\xff\xd8\xff"):
            raise RuntimeError("Encoded JPEG stream failed magic-byte validation.")
        return data, color_space, "/DCTDecode"

    raw = pil_img.tobytes()
    expected_len = pil_img.width * pil_img.height * channels
    if len(raw) != expected_len:
        raise RuntimeError(
            f"Normalized raster length mismatch ({len(raw)} != {expected_len})."
        )
    compressed = zlib.compress(raw, level=int(max(0, min(9, png_compress_level))))
    return compressed, color_space, "/FlateDecode"


def write_multipage_pdf(
    pages: Sequence[ExportPageInput],
    output_path: Path,
    *,
    page_size: ExtendedPdfPageSize = "auto",
    dpi: int = 150,
    fit_mode: FitMode = "contain",
    compression: PdfCompression = "jpeg",
    quality: int = 82,
    png_compress_level: int = 6,
    max_export_bytes: int = 250 * 1024 * 1024,
    tmp_path: Path | None = None,
    cancel_check: Callable[[], bool] | None = None,
    before_publish: Callable[[], bool] | None = None,
    on_fs_published: Callable[[int], None] | None = None,
) -> PdfWriteResult:
    """Stream a standards-compliant PDF 1.4 file incrementally to disk (D8).

    Object allocation avoids backpatching:
      - ``1``: /Catalog (written at end)
      - ``2``: /Pages (written at end)
      - page ``i``: ``3+3*i`` Image XObject, ``4+3*i`` Content stream, ``5+3*i`` Page
    """
    if not pages:
        raise ValueError("At least one page is required to generate a PDF.")
    if compression not in ("jpeg", "flate"):
        raise ValueError(f"Unsupported PDF compression: {compression!r}")
    if isinstance(quality, bool) or not (10 <= int(quality) <= 100):
        raise ValueError("PDF JPEG quality must be between 10 and 100.")
    if isinstance(png_compress_level, bool) or not (0 <= int(png_compress_level) <= 9):
        raise ValueError("png_compress_level must be between 0 and 9.")
    if max_export_bytes < 1024:
        raise ValueError("max_export_bytes must be at least 1024 bytes.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if tmp_path is None:
        fd, raw_tmp = tempfile.mkstemp(
            prefix=".tmp_",
            suffix=".pdf",
            dir=str(output_path.parent),
        )
        os.close(fd)
        stage_path = Path(raw_tmp)
    else:
        stage_path = tmp_path

    published = False
    offsets: dict[int, int] = {}
    kid_ids: list[int] = []
    page_metas: list[PdfPageMeta] = []

    def _write_bytes(fh: io.BufferedWriter, chunk: bytes) -> None:
        if fh.tell() + len(chunk) > max_export_bytes:
            raise ExportTooLargeError("Export exceeds configured max_export_bytes.")
        fh.write(chunk)

    try:
        with stage_path.open("wb") as fh:
            # Binary comment header per PDF 1.4 spec §3.4.1
            _write_bytes(fh, b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")

            for idx, page in enumerate(pages):
                if cancel_check is not None and cancel_check():
                    raise ExportCancelledError("PDF export cancelled.")

                img_id = 3 + 3 * idx
                cnt_id = 4 + 3 * idx
                pag_id = 5 + 3 * idx

                with Image.open(page.source_path) as opened:
                    opened.load()
                    pil_img = normalize_pil_for_pdf(opened)

                if page.rotation_deg != 0:
                    pil_img = _rotate_pil_orthogonal(pil_img, page.rotation_deg)

                geom = compute_export_dimensions(
                    pil_img.width,
                    pil_img.height,
                    page_size=page_size,
                    dpi=dpi,
                    fit_mode=fit_mode,
                )

                # Downscale only — never resample upward.
                if (geom.embedded_w_px, geom.embedded_h_px) != pil_img.size:
                    pil_img = pil_img.resize(
                        (geom.embedded_w_px, geom.embedded_h_px),
                        Image.Resampling.LANCZOS,
                    )

                stream_bytes, color_space, filter_name = _encode_pdf_image_stream(
                    pil_img,
                    compression=compression,
                    quality=quality,
                    png_compress_level=png_compress_level,
                )
                emb_w, emb_h = pil_img.size
                del pil_img

                # Image XObject
                offsets[img_id] = fh.tell()
                img_header = (
                    f"{img_id} 0 obj\n"
                    f"<< /Type /XObject /Subtype /Image "
                    f"/Width {emb_w} /Height {emb_h} "
                    f"/ColorSpace {color_space} /BitsPerComponent 8 "
                    f"/Filter {filter_name} /Length {len(stream_bytes)} >>\n"
                    f"stream\n"
                ).encode("ascii")
                _write_bytes(fh, img_header)
                _write_bytes(fh, stream_bytes)
                _write_bytes(fh, b"\nendstream\nendobj\n")
                del stream_bytes

                # Content stream (clip overflow strictly for cover mode)
                if geom.clip_to_page:
                    content_str = (
                        f"q 0 0 {geom.page_w_pt:.4f} {geom.page_h_pt:.4f} re W n "
                        f"{geom.draw_w_pt:.4f} 0 0 {geom.draw_h_pt:.4f} "
                        f"{geom.offset_x_pt:.4f} {geom.offset_y_pt:.4f} cm "
                        f"/Im0 Do Q\n"
                    )
                else:
                    content_str = (
                        f"q {geom.draw_w_pt:.4f} 0 0 {geom.draw_h_pt:.4f} "
                        f"{geom.offset_x_pt:.4f} {geom.offset_y_pt:.4f} cm "
                        f"/Im0 Do Q\n"
                    )
                content_bytes = content_str.encode("ascii")
                offsets[cnt_id] = fh.tell()
                cnt_header = (
                    f"{cnt_id} 0 obj\n<< /Length {len(content_bytes)} >>\nstream\n"
                ).encode("ascii")
                _write_bytes(fh, cnt_header)
                _write_bytes(fh, content_bytes)
                _write_bytes(fh, b"\nendstream\nendobj\n")

                # Page object
                offsets[pag_id] = fh.tell()
                page_obj = (
                    f"{pag_id} 0 obj\n"
                    f"<< /Type /Page /Parent 2 0 R "
                    f"/MediaBox [0 0 {geom.page_w_pt:.4f} {geom.page_h_pt:.4f}] "
                    f"/Resources << /XObject << /Im0 {img_id} 0 R >> "
                    f"/ProcSet [/PDF /ImageC /ImageB] >> "
                    f"/Contents {cnt_id} 0 R >>\n"
                    f"endobj\n"
                ).encode("ascii")
                _write_bytes(fh, page_obj)
                kid_ids.append(pag_id)

                page_metas.append(
                    PdfPageMeta(
                        page_index=idx,
                        page_w_pt=geom.page_w_pt,
                        page_h_pt=geom.page_h_pt,
                        embedded_w_px=emb_w,
                        embedded_h_px=emb_h,
                        draw_w_pt=geom.draw_w_pt,
                        draw_h_pt=geom.draw_h_pt,
                        eff_dpi_x=geom.eff_dpi_x,
                        eff_dpi_y=geom.eff_dpi_y,
                        color_space=color_space,
                        filter_name=filter_name,
                        clip_to_page=geom.clip_to_page,
                    )
                )

            if cancel_check is not None and cancel_check():
                raise ExportCancelledError("PDF export cancelled.")

            # /Pages object (ID 2)
            kids_ref = " ".join(f"{kid} 0 R" for kid in kid_ids)
            offsets[2] = fh.tell()
            pages_obj = (
                f"2 0 obj\n"
                f"<< /Type /Pages /Count {len(kid_ids)} /Kids [ {kids_ref} ] >>\n"
                f"endobj\n"
            ).encode("ascii")
            _write_bytes(fh, pages_obj)

            # /Catalog object (ID 1)
            offsets[1] = fh.tell()
            catalog_obj = b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            _write_bytes(fh, catalog_obj)

            # Cross-reference table (strict 20-byte entries per PDF 1.4 §3.4.3)
            max_id = max(offsets.keys())
            xref_offset = fh.tell()
            xref_lines = [f"xref\n0 {max_id + 1}\n".encode("ascii")]
            xref_lines.append(b"0000000000 65535 f \n")
            for obj_id in range(1, max_id + 1):
                xref_lines.append(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))
            _write_bytes(fh, b"".join(xref_lines))

            # Trailer
            trailer = (
                f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\n"
                f"startxref\n{xref_offset}\n%%EOF\n"
            ).encode("ascii")
            _write_bytes(fh, trailer)

            fh.flush()
            os.fsync(fh.fileno())

        final_size = stage_path.stat().st_size
        if final_size > max_export_bytes:
            raise ExportTooLargeError("Export exceeds configured max_export_bytes.")

        # Quick header/EOF self-check before entering synchronized publication.
        with stage_path.open("rb") as vf:
            head = vf.read(8)
            vf.seek(max(0, final_size - 32))
            tail = vf.read()
        if not head.startswith(b"%PDF-1.4") or b"%%EOF" not in tail:
            raise RuntimeError("Generated PDF failed structural sanity check.")

        if before_publish is not None and not before_publish():
            raise ExportCancelledError("PDF export cancelled before publication.")

        os.replace(stage_path, output_path)
        published = True
        if on_fs_published is not None:
            on_fs_published(final_size)

        return PdfWriteResult(
            output_path=output_path,
            size_bytes=final_size,
            page_count=len(page_metas),
            pages=tuple(page_metas),
        )
    finally:
        if not published:
            try:
                stage_path.unlink(missing_ok=True)
            except OSError:
                pass
