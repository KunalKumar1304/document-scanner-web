"""Disk-backed bulk ZIP writer (SRS v1.3 D8, F79–F81)."""

from __future__ import annotations

import io
import os
import tempfile
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from app.export.encoder import (
    ExtendedPdfPageSize,
    FitMode,
    ZipItemFormat,
    compute_export_dimensions,
    render_naming_pattern,
    sanitize_export_stem,
    validate_naming_pattern,
)
from app.export.pdf_writer import (
    ExportCancelledError,
    ExportPageInput,
    ExportTooLargeError,
    _rotate_pil_orthogonal,
    normalize_pil_for_pdf,
    write_multipage_pdf,
)

_ITEM_EXT: dict[ZipItemFormat, str] = {
    "jpeg": ".jpg",
    "png": ".png",
    "pdf": ".pdf",
}
_PIL_FMT_TO_ZIP: dict[str, ZipItemFormat] = {
    "JPEG": "jpeg",
    "PNG": "png",
}


@dataclass(frozen=True)
class ZipWriteResult:
    """Completed disk-backed ZIP archive summary."""

    output_path: Path
    size_bytes: int
    entry_count: int
    entry_names: tuple[str, ...]


def _dedupe_entry_name(stem: str, ext: str, used: set[str]) -> str:
    safe_stem = sanitize_export_stem(stem)
    candidate = f"{safe_stem}{ext}"
    counter = 2
    while candidate.lower() in used:
        candidate = f"{safe_stem}_{counter}{ext}"
        counter += 1
    if (
        "/" in candidate
        or "\\" in candidate
        or ".." in candidate
        or "\x00" in candidate
        or "\r" in candidate
        or "\n" in candidate
    ):
        raise ValueError("Unsafe ZIP entry name blocked.")
    used.add(candidate.lower())
    return candidate


def _encode_zip_image_bytes(
    page: ExportPageInput,
    *,
    item_format: ZipItemFormat,
    quality: int,
    dpi: int,
    page_size: ExtendedPdfPageSize,
    fit_mode: FitMode,
    png_compress_level: int,
) -> bytes:
    if item_format == "pdf":
        with tempfile.TemporaryDirectory(prefix=".tmp_zpdf_") as tmp_dir:
            pdf_out = Path(tmp_dir) / "single.pdf"
            write_multipage_pdf(
                [page],
                pdf_out,
                page_size=page_size,
                dpi=dpi,
                fit_mode=fit_mode,
                compression="jpeg",
                quality=quality,
                png_compress_level=png_compress_level,
            )
            return pdf_out.read_bytes()

    # Preserve exact source bytes when no transform/conversion is needed.
    with Image.open(page.source_path) as opened:
        src_fmt = (opened.format or "").upper()
        needs_resize = page_size not in ("original", "auto")
        if (
            _PIL_FMT_TO_ZIP.get(src_fmt) == item_format
            and page.rotation_deg == 0
            and not needs_resize
        ):
            return page.source_path.read_bytes()

        opened.load()
        if item_format == "jpeg":
            pil_img = normalize_pil_for_pdf(opened)
        else:
            pil_img = opened.copy()
            if pil_img.mode == "P":
                pil_img = pil_img.convert(
                    "RGBA" if "transparency" in pil_img.info else "RGB"
                )
            elif pil_img.mode not in ("RGB", "RGBA", "L", "LA"):
                pil_img = normalize_pil_for_pdf(pil_img)

    if page.rotation_deg != 0:
        pil_img = _rotate_pil_orthogonal(pil_img, page.rotation_deg)

    if needs_resize:
        geom = compute_export_dimensions(
            pil_img.width,
            pil_img.height,
            page_size=page_size,
            dpi=dpi,
            fit_mode=fit_mode,
        )
        if (geom.embedded_w_px, geom.embedded_h_px) != pil_img.size:
            pil_img = pil_img.resize(
                (geom.embedded_w_px, geom.embedded_h_px),
                Image.Resampling.LANCZOS,
            )

    buf = io.BytesIO()
    if item_format == "jpeg":
        if pil_img.mode not in ("RGB", "L"):
            pil_img = pil_img.convert("RGB")
        pil_img.save(buf, format="JPEG", quality=int(quality), optimize=True, exif=b"")
    else:
        pil_img.save(
            buf,
            format="PNG",
            compress_level=int(max(0, min(9, png_compress_level))),
            pnginfo=None,
        )
    data = buf.getvalue()
    del pil_img
    return data


def write_bulk_zip(
    pages: Sequence[ExportPageInput],
    output_path: Path,
    *,
    item_format: ZipItemFormat = "jpeg",
    quality: int = 82,
    dpi: int = 150,
    page_size: ExtendedPdfPageSize = "original",
    fit_mode: FitMode = "contain",
    png_compress_level: int = 6,
    naming_pattern: str | None = None,
    filename_prefix: str = "scanned_document",
    date_str: str | None = None,
    max_export_bytes: int = 250 * 1024 * 1024,
    tmp_path: Path | None = None,
    cancel_check: Callable[[], bool] | None = None,
    before_publish: Callable[[], bool] | None = None,
    on_fs_published: Callable[[int], None] | None = None,
) -> ZipWriteResult:
    """Stream multiple documents into a collision-free, disk-backed ZIP archive."""
    if not pages:
        raise ValueError("At least one page is required to generate a ZIP archive.")
    if item_format not in _ITEM_EXT:
        raise ValueError(f"Unsupported ZIP item_format: {item_format!r}")
    if isinstance(quality, bool) or not (10 <= int(quality) <= 100):
        raise ValueError("quality must be between 10 and 100.")
    if isinstance(png_compress_level, bool) or not (0 <= int(png_compress_level) <= 9):
        raise ValueError("png_compress_level must be between 0 and 9.")
    if max_export_bytes < 1024:
        raise ValueError("max_export_bytes must be at least 1024 bytes.")

    validated_pattern = validate_naming_pattern(naming_pattern)
    eff_date = date_str or datetime.now(UTC).strftime("%Y%m%d")
    ext = _ITEM_EXT[item_format]
    compression = zipfile.ZIP_STORED if item_format == "jpeg" else zipfile.ZIP_DEFLATED
    compresslevel = (
        None if item_format == "jpeg" else int(max(0, min(9, png_compress_level)))
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if tmp_path is None:
        fd, raw_tmp = tempfile.mkstemp(
            prefix=".tmp_",
            suffix=".zip",
            dir=str(output_path.parent),
        )
        os.close(fd)
        stage_path = Path(raw_tmp)
    else:
        stage_path = tmp_path

    published = False
    used_names: set[str] = set()
    entry_names: list[str] = []

    try:
        with stage_path.open("wb") as fh:
            with zipfile.ZipFile(
                fh,
                mode="w",
                compression=compression,
                compresslevel=compresslevel,
                allowZip64=True,
            ) as zf:
                for idx, page in enumerate(pages, start=1):
                    if cancel_check is not None and cancel_check():
                        raise ExportCancelledError("ZIP export cancelled.")

                    raw_stem = page.stem or filename_prefix
                    rendered_stem = render_naming_pattern(
                        validated_pattern,
                        prefix=raw_stem,
                        date_str=eff_date,
                        index=idx,
                    )
                    entry_name = _dedupe_entry_name(rendered_stem, ext, used_names)

                    payload = _encode_zip_image_bytes(
                        page,
                        item_format=item_format,
                        quality=quality,
                        dpi=dpi,
                        page_size=page_size,
                        fit_mode=fit_mode,
                        png_compress_level=png_compress_level,
                    )
                    if fh.tell() + len(payload) > max_export_bytes:
                        raise ExportTooLargeError(
                            "Export exceeds configured max_export_bytes."
                        )
                    zf.writestr(entry_name, payload)
                    entry_names.append(entry_name)
                    del payload

                    fh.flush()
                    if fh.tell() > max_export_bytes:
                        raise ExportTooLargeError(
                            "Export exceeds configured max_export_bytes."
                        )

            fh.flush()
            os.fsync(fh.fileno())

        final_size = stage_path.stat().st_size
        if final_size > max_export_bytes:
            raise ExportTooLargeError("Export exceeds configured max_export_bytes.")

        if cancel_check is not None and cancel_check():
            raise ExportCancelledError("ZIP export cancelled.")
        if before_publish is not None and not before_publish():
            raise ExportCancelledError("ZIP export cancelled before publication.")

        os.replace(stage_path, output_path)
        published = True
        if on_fs_published is not None:
            on_fs_published(final_size)

        return ZipWriteResult(
            output_path=output_path,
            size_bytes=final_size,
            entry_count=len(entry_names),
            entry_names=tuple(entry_names),
        )
    finally:
        if not published:
            try:
                stage_path.unlink(missing_ok=True)
            except OSError:
                pass
