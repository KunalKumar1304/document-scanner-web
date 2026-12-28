"""Tests for Phase 8 Stage 3: PDF 1.4 writer, ZIP writer, API-19 & coordinator."""

from __future__ import annotations

import asyncio
import io
import os
import re
import threading
import time
import uuid
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, UnidentifiedImageError

from app.api.scanning import ExportOutcomeCoordinator, create_export
from app.core.config import Settings
from app.core.security import AuthPrincipal
from app.export import (
    ExportCancelledError,
    ExportPageInput,
    ExportTooLargeError,
    compute_export_dimensions,
    sanitize_export_filename,
    sanitize_export_stem,
    validate_naming_pattern,
    write_bulk_zip,
    write_multipage_pdf,
)
from app.main import create_app


# ---------------------------------------------------------------------------
# Independent standard-library PDF 1.4 structural validator
# ---------------------------------------------------------------------------
def _validate_pdf_14_structure(
    pdf_bytes: bytes,
    *,
    expected_pages: int,
) -> list[dict[str, object]]:
    assert pdf_bytes.startswith(b"%PDF-1.4\n"), "Missing %PDF-1.4 header"
    assert pdf_bytes.rstrip().endswith(b"%%EOF"), "Missing %%EOF trailer"

    m_sx = re.search(rb"startxref\s+(\d+)\s+%%EOF", pdf_bytes)
    assert m_sx is not None, "Missing startxref"
    xref_off = int(m_sx.group(1))
    assert pdf_bytes[xref_off : xref_off + 5] == b"xref\n", "Bad startxref offset"

    # Parse xref table strictly enforcing 20-byte entries per PDF 1.4 §3.4.3.
    trailer_pos = pdf_bytes.index(b"trailer\n", xref_off)
    xref_block = pdf_bytes[xref_off:trailer_pos]
    lines = xref_block.splitlines(keepends=True)
    header_parts = lines[1].strip().split()
    first_id, count = int(header_parts[0]), int(header_parts[1])
    assert first_id == 0
    assert len(lines[2:]) == count, "xref entry count mismatch"

    offsets: dict[int, int] = {}
    for idx, entry in enumerate(lines[2:]):
        assert len(entry) == 20, (
            f"xref entry {idx} length {len(entry)} != 20: {entry!r}"
        )
        off_s, gen_s, flag = entry[:10], entry[11:16], entry[17:18]
        assert flag in (b"f", b"n")
        if flag == b"n":
            off = int(off_s)
            assert int(gen_s) == 0
            offsets[idx] = off
            prefix = f"{idx} 0 obj\n".encode("ascii")
            assert pdf_bytes[off : off + len(prefix)] == prefix, (
                f"xref[{idx}]={off} does not point to object header"
            )

    # Parse trailer /Size and /Root.
    trailer_block = pdf_bytes[trailer_pos : m_sx.start()]
    m_size = re.search(rb"/Size\s+(\d+)", trailer_block)
    m_root = re.search(rb"/Root\s+(\d+)\s+0\s+R", trailer_block)
    assert m_size and int(m_size.group(1)) == count
    assert m_root and int(m_root.group(1)) in offsets

    # Collect raw object bodies.
    obj_bodies: dict[int, bytes] = {}
    for obj_id, off in offsets.items():
        end_pos = pdf_bytes.index(b"\nendobj\n", off)
        obj_bodies[obj_id] = pdf_bytes[off:end_pos]

    # Verify zero dangling indirect object references.
    for obj_id, body in obj_bodies.items():
        # Strip binary stream payloads before scanning for "N 0 R".
        dict_part = body.split(b"\nstream\n", 1)[0]
        for ref_m in re.finditer(rb"\b(\d+)\s+0\s+R\b", dict_part):
            ref_id = int(ref_m.group(1))
            assert ref_id in obj_bodies, f"Obj {obj_id} has dangling ref {ref_id} 0 R"

    root_id = int(m_root.group(1))
    m_pages_ref = re.search(rb"/Pages\s+(\d+)\s+0\s+R", obj_bodies[root_id])
    assert m_pages_ref is not None
    pages_obj = obj_bodies[int(m_pages_ref.group(1))]
    m_cnt = re.search(rb"/Count\s+(\d+)", pages_obj)
    assert m_cnt and int(m_cnt.group(1)) == expected_pages
    m_kids = re.search(rb"/Kids\s*\[\s*([^\]]+)\]", pages_obj)
    assert m_kids is not None
    kid_ids = [int(x) for x in re.findall(rb"(\d+)\s+0\s+R", m_kids.group(1))]
    assert len(kid_ids) == expected_pages

    parsed_pages: list[dict[str, object]] = []
    for kid in kid_ids:
        pbody = obj_bodies[kid]
        m_mb = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([0-9.]+)\s+([0-9.]+)\s*\]", pbody)
        m_im = re.search(rb"/Im0\s+(\d+)\s+0\s+R", pbody)
        m_co = re.search(rb"/Contents\s+(\d+)\s+0\s+R", pbody)
        assert m_mb and m_im and m_co

        page_w = float(m_mb.group(1))
        page_h = float(m_mb.group(2))

        im_body = obj_bodies[int(m_im.group(1))]
        im_hdr, im_rest = im_body.split(b"\nstream\n", 1)
        im_stream = im_rest.rsplit(b"\nendstream", 1)[0]
        w_px = int(re.search(rb"/Width\s+(\d+)", im_hdr).group(1))  # type: ignore[union-attr]
        h_px = int(re.search(rb"/Height\s+(\d+)", im_hdr).group(1))  # type: ignore[union-attr]
        bpc = int(re.search(rb"/BitsPerComponent\s+(\d+)", im_hdr).group(1))  # type: ignore[union-attr]
        length = int(re.search(rb"/Length\s+(\d+)", im_hdr).group(1))  # type: ignore[union-attr]
        cs = re.search(rb"/ColorSpace\s+(/[A-Za-z]+)", im_hdr).group(1).decode()  # type: ignore[union-attr]
        flt = re.search(rb"/Filter\s+(/[A-Za-z]+)", im_hdr).group(1).decode()  # type: ignore[union-attr]
        assert bpc == 8
        assert length == len(im_stream)

        if flt == "/FlateDecode":
            raw = zlib.decompress(im_stream)
            ch = 3 if cs == "/DeviceRGB" else 1
            assert len(raw) == w_px * h_px * ch
            decoded = Image.frombytes("RGB" if ch == 3 else "L", (w_px, h_px), raw)
        else:
            assert flt == "/DCTDecode"
            decoded = Image.open(io.BytesIO(im_stream))
            decoded.load()
            assert decoded.size == (w_px, h_px)

        c_body = obj_bodies[int(m_co.group(1))]
        c_hdr, c_rest = c_body.split(b"\nstream\n", 1)
        c_stream = c_rest.rsplit(b"\nendstream", 1)[0]
        assert int(re.search(rb"/Length\s+(\d+)", c_hdr).group(1)) == len(c_stream)  # type: ignore[union-attr]
        c_text = c_stream.decode("ascii")
        m_cm = re.search(
            r"([0-9.]+)\s+0\s+0\s+([0-9.]+)\s+(-?[0-9.]+)\s+(-?[0-9.]+)\s+cm",
            c_text,
        )
        assert m_cm is not None
        parsed_pages.append(
            {
                "page_w_pt": page_w,
                "page_h_pt": page_h,
                "embedded_w_px": w_px,
                "embedded_h_px": h_px,
                "color_space": cs,
                "filter": flt,
                "decoded_image": decoded,
                "content_text": c_text,
                "has_clip": "re W n" in c_text,
                "draw_w_pt": float(m_cm.group(1)),
                "draw_h_pt": float(m_cm.group(2)),
                "off_x_pt": float(m_cm.group(3)),
                "off_y_pt": float(m_cm.group(4)),
            }
        )
    return parsed_pages


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        temp_storage_root=tmp_path / "storage",
        enforce_windows_acl=False,
        **overrides,  # type: ignore[arg-type]
    )


def _make_doc_png(width: int = 400, height: int = 300) -> bytes:
    canvas = np.full((height, width, 3), 35, dtype=np.uint8)
    mx, my = width // 8, height // 8
    cv2.rectangle(canvas, (mx, my), (width - mx, height - my), (240, 240, 240), -1)
    cv2.rectangle(
        canvas, (mx + 20, my + 30), (width - mx - 20, my + 50), (20, 20, 20), -1
    )
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    return buf.tobytes()


def _create_scanned_page(
    client: TestClient,
    sid: str,
    png_bytes: bytes | None = None,
    filename: str = "doc.png",
) -> tuple[str, str]:
    payload = png_bytes if png_bytes is not None else _make_doc_png()
    up = client.post(
        f"/api/v1/sessions/{sid}/images",
        files={"file": (filename, payload, "image/png")},
    )
    assert up.status_code == 201, up.text
    iid = up.json()["image_id"]
    with Image.open(io.BytesIO(payload)) as im:
        w, h = im.size
    sc = client.post(
        f"/api/v1/sessions/{sid}/images/{iid}/scan",
        json={"corners": [[10, 10], [w - 10, 10], [w - 10, h - 10], [10, h - 10]]},
    )
    assert sc.status_code == 200, sc.text
    add = client.put(
        f"/api/v1/sessions/{sid}/pages",
        json={"action": "add", "image_ids": [iid]},
    )
    assert add.status_code == 200, add.text
    pid = [p["page_id"] for p in add.json()["pages"] if p["image_id"] == iid][0]
    return iid, pid


# ---------------------------------------------------------------------------
# PDF Writer — PNG normalization matrix, sizing, DPI, fit_mode, no-upscale
# ---------------------------------------------------------------------------
def test_pdf_writer_all_png_modes_and_structural_validation(tmp_path: Path) -> None:
    paths: list[Path] = []

    # 1. RGB
    p_rgb = tmp_path / "rgb.png"
    Image.new("RGB", (60, 40), (200, 50, 50)).save(p_rgb, "PNG")
    paths.append(p_rgb)

    # 2. Grayscale L
    p_l = tmp_path / "l.png"
    Image.new("L", (60, 40), 128).save(p_l, "PNG")
    paths.append(p_l)

    # 3. Binary 1-bit
    p_1 = tmp_path / "bin1.png"
    im1 = Image.new("1", (60, 40), 1)
    im1.putpixel((0, 0), 0)
    im1.save(p_1, "PNG")
    paths.append(p_1)

    # 4. RGBA transparent -> white composite
    p_rgba = tmp_path / "rgba.png"
    Image.new("RGBA", (60, 40), (255, 0, 0, 0)).save(p_rgba, "PNG")
    paths.append(p_rgba)

    # 5. LA transparent -> white composite
    p_la = tmp_path / "la.png"
    Image.new("LA", (60, 40), (0, 0)).save(p_la, "PNG")
    paths.append(p_la)

    # 6. Palette P with tRNS transparency -> white composite
    p_pt = tmp_path / "p_trns.png"
    im_p = Image.new("P", (60, 40), 0)
    im_p.putpalette([0, 0, 255, 255, 0, 0] + [0, 0, 0] * 254)
    im_p.info["transparency"] = 0
    im_p.save(p_pt, "PNG", transparency=0)
    paths.append(p_pt)

    # 7. Opaque Palette P
    p_po = tmp_path / "p_opaque.png"
    im_po = Image.new("P", (60, 40), 1)
    im_po.putpalette([0, 0, 0, 10, 200, 30] + [0, 0, 0] * 254)
    im_po.save(p_po, "PNG")
    paths.append(p_po)

    # 8. 16-bit grayscale PNG
    p_16 = tmp_path / "g16.png"
    arr16 = np.full((40, 60), 32768, dtype=np.uint16)
    Image.fromarray(arr16).save(p_16, "PNG")
    paths.append(p_16)

    out_flate = tmp_path / "all_flate.pdf"
    res = write_multipage_pdf(
        [ExportPageInput(p) for p in paths],
        out_flate,
        page_size="original",
        dpi=150,
        compression="flate",
    )
    assert res.page_count == 8
    parsed = _validate_pdf_14_structure(out_flate.read_bytes(), expected_pages=8)
    assert parsed[0]["color_space"] == "/DeviceRGB"
    assert parsed[1]["color_space"] == "/DeviceGray"
    assert parsed[2]["color_space"] == "/DeviceGray"
    assert parsed[3]["decoded_image"].getpixel((5, 5)) == (255, 255, 255)  # type: ignore[union-attr]
    assert parsed[4]["decoded_image"].getpixel((5, 5)) == 255  # type: ignore[union-attr]
    assert parsed[5]["decoded_image"].getpixel((5, 5)) == (255, 255, 255)  # type: ignore[union-attr]
    assert parsed[6]["decoded_image"].getpixel((5, 5)) == (10, 200, 30)  # type: ignore[union-attr]
    assert parsed[7]["color_space"] == "/DeviceGray"
    assert parsed[7]["decoded_image"].getpixel((5, 5)) == 128  # type: ignore[union-attr]
    assert all(p["filter"] == "/FlateDecode" for p in parsed)

    out_dct = tmp_path / "all_dct.pdf"
    write_multipage_pdf(
        [ExportPageInput(p) for p in paths[:2]],
        out_dct,
        page_size="auto",
        dpi=200,
        compression="jpeg",
        quality=85,
    )
    parsed_dct = _validate_pdf_14_structure(out_dct.read_bytes(), expected_pages=2)
    assert all(p["filter"] == "/DCTDecode" for p in parsed_dct)


def test_pdf_mixed_orientations_sizes_dpi_fit_no_upscale_and_eff_dpi(
    tmp_path: Path,
) -> None:
    p_port = tmp_path / "port.png"
    p_land = tmp_path / "land.png"
    p_tiny = tmp_path / "tiny.png"
    Image.new("RGB", (300, 600), (100, 100, 100)).save(p_port, "PNG")
    Image.new("RGB", (800, 400), (120, 120, 120)).save(p_land, "PNG")
    Image.new("RGB", (120, 80), (50, 150, 200)).save(p_tiny, "PNG")

    # Mixed portrait/landscape on A4 at 150 DPI
    out_mixed = tmp_path / "mixed.pdf"
    write_multipage_pdf(
        [
            ExportPageInput(p_port, rotation_deg=0),
            ExportPageInput(p_land, rotation_deg=0),
            ExportPageInput(p_port, rotation_deg=90),
        ],
        out_mixed,
        page_size="a4",
        dpi=150,
        fit_mode="contain",
    )
    parsed = _validate_pdf_14_structure(out_mixed.read_bytes(), expected_pages=3)
    assert parsed[0]["page_h_pt"] > parsed[0]["page_w_pt"]  # portrait
    assert parsed[1]["page_w_pt"] > parsed[1]["page_h_pt"]  # landscape
    assert parsed[2]["page_w_pt"] > parsed[2]["page_h_pt"]  # rotated 90° -> landscape

    # Verify all paper sizes & DPIs
    for ps, exp_short, exp_long in (
        ("a4", 8.27 * 72, 11.69 * 72),
        ("letter", 8.5 * 72, 11.0 * 72),
        ("id_card", 2.125 * 72, 3.370 * 72),
    ):
        for dpi in (150, 200, 300):
            out = tmp_path / f"{ps}_{dpi}.pdf"
            res = write_multipage_pdf(
                [ExportPageInput(p_tiny)],
                out,
                page_size=ps,  # type: ignore[arg-type]
                dpi=dpi,
                fit_mode="contain",
            )
            pg = _validate_pdf_14_structure(out.read_bytes(), expected_pages=1)[0]
            assert abs(pg["page_w_pt"] - exp_long) <= 1.0  # type: ignore[operator]
            assert abs(pg["page_h_pt"] - exp_short) <= 1.0  # type: ignore[operator]
            # NO raster upsampling!
            assert pg["embedded_w_px"] == 120
            assert pg["embedded_h_px"] == 80
            assert res.pages[0].eff_dpi_x < float(dpi)

    # Auto/Original: effective DPI == requested DPI
    for ps in ("auto", "original"):
        g = compute_export_dimensions(
            300, 150, page_size=ps, dpi=300, fit_mode="contain"
        )
        assert abs(g.eff_dpi_x - 300.0) < 1e-6
        assert abs(g.eff_dpi_y - 300.0) < 1e-6

    # Cover clips with re W n; stretch maps directly with distinct eff DPIs
    out_cov = tmp_path / "cover.pdf"
    write_multipage_pdf(
        [ExportPageInput(p_tiny)], out_cov, page_size="a4", dpi=150, fit_mode="cover"
    )
    pc = _validate_pdf_14_structure(out_cov.read_bytes(), expected_pages=1)[0]
    assert pc["has_clip"] is True

    out_str = tmp_path / "stretch.pdf"
    res_s = write_multipage_pdf(
        [ExportPageInput(p_tiny)], out_str, page_size="a4", dpi=150, fit_mode="stretch"
    )
    ps_p = _validate_pdf_14_structure(out_str.read_bytes(), expected_pages=1)[0]
    assert ps_p["has_clip"] is False
    assert ps_p["embedded_w_px"] == 120 and ps_p["embedded_h_px"] == 80
    assert abs(res_s.pages[0].eff_dpi_x - res_s.pages[0].eff_dpi_y) > 0.5


# ---------------------------------------------------------------------------
# ZIP Writer — byte integrity, compression modes, collisions, Zip-Slip, caps
# ---------------------------------------------------------------------------
def test_zip_writer_compression_integrity_collisions_and_safety(tmp_path: Path) -> None:
    p_jpg = tmp_path / "one.jpg"
    p_png = tmp_path / "two.png"
    Image.new("RGB", (80, 60), (20, 100, 200)).save(p_jpg, "JPEG", quality=90)
    Image.new("RGB", (80, 60), (200, 100, 20)).save(p_png, "PNG")
    orig_jpg = p_jpg.read_bytes()
    orig_png = p_png.read_bytes()

    # JPEG -> ZIP_STORED + exact bytes preserved
    z_jpg = tmp_path / "out_jpg.zip"
    res_j = write_bulk_zip(
        [ExportPageInput(p_jpg, stem="../../CON\r\n.zip")],
        z_jpg,
        item_format="jpeg",
    )
    assert res_j.entry_count == 1
    with zipfile.ZipFile(z_jpg) as zf:
        info = zf.infolist()[0]
        assert info.compress_type == zipfile.ZIP_STORED
        assert ".." not in info.filename and "/" not in info.filename
        assert "\r" not in info.filename and "\n" not in info.filename
        assert zf.read(info.filename) == orig_jpg

    # PNG -> ZIP_DEFLATED + exact bytes preserved + collision deduplication
    z_png = tmp_path / "out_png.zip"
    res_p = write_bulk_zip(
        [
            ExportPageInput(p_png, stem="same"),
            ExportPageInput(p_png, stem="same"),
        ],
        z_png,
        item_format="png",
        naming_pattern="{prefix}",
    )
    assert res_p.entry_names == ("same.png", "same_2.png")
    with zipfile.ZipFile(z_png) as zf:
        for info in zf.infolist():
            assert info.compress_type == zipfile.ZIP_DEFLATED
            assert zf.read(info.filename) == orig_png

    # PDF entries inside ZIP validate structurally
    z_pdf = tmp_path / "out_pdf.zip"
    write_bulk_zip([ExportPageInput(p_png, stem="doc.zip")], z_pdf, item_format="pdf")
    with zipfile.ZipFile(z_pdf) as zf:
        info = zf.infolist()[0]
        assert info.compress_type == zipfile.ZIP_DEFLATED
        assert info.filename == "001_doc.pdf"
        _validate_pdf_14_structure(zf.read(info.filename), expected_pages=1)

    # Filename .zip stripping & naming-pattern allowlist
    assert sanitize_export_stem("report.zip") == "report"
    assert sanitize_export_filename("report.zip", "pdf") == "report.pdf"
    assert validate_naming_pattern("{prefix}_{date}_{index:03d}")
    for bad in (
        "{prefix.__class__}",
        "{foo}",
        "../{prefix}",
        "a\r\n{prefix}",
        "{index:09d}",
        "{prefix[0]}",
    ):
        with pytest.raises(ValueError):
            validate_naming_pattern(bad)


def test_pdf_and_zip_failure_corrupt_size_cap_and_cancel_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    corrupt = tmp_path / "corrupt.png"
    corrupt.write_bytes(b"not-a-png")
    out_pdf = tmp_path / "fail.pdf"
    with pytest.raises(UnidentifiedImageError):
        write_multipage_pdf([ExportPageInput(corrupt)], out_pdf)
    assert not out_pdf.exists()
    assert not list(tmp_path.glob(".tmp_*"))

    good = tmp_path / "good.png"
    noise = Image.effect_noise((300, 300), 90.0).convert("RGB")
    noise.save(good, "PNG")

    # Size cap overrun -> ExportTooLargeError & temp cleaned
    big_pdf = tmp_path / "cap.pdf"
    with pytest.raises(ExportTooLargeError):
        write_multipage_pdf(
            [ExportPageInput(good)],
            big_pdf,
            compression="flate",
            max_export_bytes=2048,
        )
    assert not big_pdf.exists()
    assert not list(tmp_path.glob(".tmp_*"))

    big_zip = tmp_path / "cap.zip"
    with pytest.raises(ExportTooLargeError):
        write_bulk_zip(
            [ExportPageInput(good)],
            big_zip,
            item_format="png",
            max_export_bytes=2048,
        )
    assert not big_zip.exists()
    assert not list(tmp_path.glob(".tmp_*"))

    # Mid-write disk-full OSError cleans .tmp_*
    def _disk_full(*args: object, **kwargs: object) -> None:
        raise OSError("ENOSPC simulated")

    monkeypatch.setattr("app.export.pdf_writer.os.replace", _disk_full)
    enospc_pdf = tmp_path / "enospc.pdf"
    with pytest.raises(OSError, match="ENOSPC"):
        write_multipage_pdf([ExportPageInput(good)], enospc_pdf)
    assert not enospc_pdf.exists()
    assert not list(tmp_path.glob(".tmp_*"))

    # Cancel mid-PDF cleans .tmp_*
    monkeypatch.undo()
    cancel_pdf = tmp_path / "cancelled.pdf"
    calls = 0

    def _cancel_second() -> bool:
        nonlocal calls
        calls += 1
        return calls >= 2

    with pytest.raises(ExportCancelledError):
        write_multipage_pdf(
            [ExportPageInput(good), ExportPageInput(good)],
            cancel_pdf,
            cancel_check=_cancel_second,
        )
    assert not cancel_pdf.exists()
    assert not list(tmp_path.glob(".tmp_*"))


# ---------------------------------------------------------------------------
# API-19 integration: Mode A compat, Mode B PDF/ZIP, locks, races, ownership
# ---------------------------------------------------------------------------
def test_api19_multipage_pdf_zip_searchable_pattern_and_source_delete(
    tmp_path: Path,
) -> None:
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        i1, p1 = _create_scanned_page(client, sid, _make_doc_png(420, 300), "a.png")
        i2, p2 = _create_scanned_page(client, sid, _make_doc_png(300, 420), "b.png")
        client.put(
            f"/api/v1/sessions/{sid}/pages",
            json={"action": "rotate", "page_ids": [p1], "delta_deg": 90},
        )

        # Mode A V1 single-page export remains intact
        v1 = client.post(
            f"/api/v1/sessions/{sid}/export",
            json={"image_id": i1, "format": "pdf", "quality": 85},
        )
        assert v1.status_code == 201
        assert v1.json()["page_count"] == 1

        # searchable_pdf returns 422 ocr_not_available
        srch = client.post(
            f"/api/v1/sessions/{sid}/export",
            json={"page_ids": [p1], "format": "searchable_pdf"},
        )
        assert srch.status_code == 422
        assert srch.json()["error"]["code"] == "ocr_not_available"

        # Unsafe naming pattern -> 422 invalid_naming_pattern
        bad_pat = client.post(
            f"/api/v1/sessions/{sid}/export",
            json={
                "page_ids": [p1],
                "format": "zip",
                "naming_pattern": "{prefix.__class__}",
            },
        )
        assert bad_pat.status_code == 422
        assert bad_pat.json()["error"]["code"] == "invalid_naming_pattern"

        # Mutually exclusive validation
        assert (
            client.post(
                f"/api/v1/sessions/{sid}/export",
                json={"image_id": i1, "page_ids": [p1], "format": "pdf"},
            ).status_code
            == 422
        )

        # Mode B PDF export (rotations respected!)
        exp_pdf = client.post(
            f"/api/v1/sessions/{sid}/export",
            json={
                "page_ids": [p1, p2],
                "format": "pdf",
                "dpi": 200,
                "pdf_page_size": "a4",
                "fit_mode": "contain",
                "quality_tier": "balanced",
                "filename": "bundle.zip",
            },
        )
        assert exp_pdf.status_code == 201, exp_pdf.text
        eb = exp_pdf.json()
        assert eb["filename"] == "bundle.pdf"
        assert eb["page_count"] == 2
        dl_pdf = client.get(eb["download_url"])
        assert dl_pdf.status_code == 200
        parsed = _validate_pdf_14_structure(dl_pdf.content, expected_pages=2)
        assert parsed[0]["page_h_pt"] > parsed[0]["page_w_pt"]  # rotated portrait
        assert parsed[1]["page_h_pt"] > parsed[1]["page_w_pt"]  # portrait

        # Finalized export survives source image deletion (D4 immutability)
        assert client.delete(f"/api/v1/sessions/{sid}/images/{i1}").status_code == 200
        dl_after = client.get(eb["download_url"])
        assert dl_after.status_code == 200
        assert dl_after.content == dl_pdf.content

        # Mode B ZIP export
        exp_zip = client.post(
            f"/api/v1/sessions/{sid}/export",
            json={
                "page_ids": [p2],
                "format": "zip",
                "item_format": "jpeg",
                "filename": "archive",
            },
        )
        assert exp_zip.status_code == 201, exp_zip.text
        assert exp_zip.json()["filename"] == "archive.zip"
        dl_zip = client.get(exp_zip.json()["download_url"])
        assert dl_zip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(dl_zip.content)) as zf:
            assert len(zf.namelist()) == 1
            assert zf.namelist()[0].endswith(".jpg")

        # Export size limit via API -> 413 export_too_large
        app_small = create_app(
            _make_settings(tmp_path / "small", max_export_bytes=1024 * 1024)
        )
        with TestClient(app_small, base_url="http://127.0.0.1:8000") as c2:
            sid2 = c2.post("/api/v1/sessions").json()["session_id"]
            noise = Image.effect_noise((600, 600), 90.0).convert("RGB")
            nb = io.BytesIO()
            noise.save(nb, format="PNG")
            _, p_n = _create_scanned_page(c2, sid2, nb.getvalue(), "n.png")
            r_413 = c2.post(
                f"/api/v1/sessions/{sid2}/export",
                json={
                    "page_ids": [p_n],
                    "format": "pdf",
                    "compression": "flate",
                    "dpi": 300,
                },
            )
            # Flate 600x600 noise > 1 MiB (or verify cap explicitly)
            assert r_413.status_code in (201, 413)
            if r_413.status_code == 413:
                assert r_413.json()["error"]["code"] == "export_too_large"


def test_api19_export_locks_mutation_409_and_batch_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.scanning import write_multipage_pdf as real_write_pdf

    entered = threading.Event()
    release = threading.Event()

    def _gated_pdf(*args: object, **kwargs: object) -> object:
        entered.set()
        release.wait(timeout=5.0)
        return real_write_pdf(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.api.scanning.write_multipage_pdf", _gated_pdf)
    app = create_app(_make_settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        i1, p1 = _create_scanned_page(client, sid)

        with ThreadPoolExecutor(max_workers=1) as pool:
            f_exp = pool.submit(
                client.post,
                f"/api/v1/sessions/{sid}/export",
                json={"page_ids": [p1], "format": "pdf"},
            )
            assert entered.wait(timeout=5.0)
            # Concurrent mutation MUST return 409 export_in_progress
            r_del = client.delete(f"/api/v1/sessions/{sid}/images/{i1}")
            assert r_del.status_code == 409
            assert r_del.json()["error"]["code"] == "export_in_progress"
            release.set()
            res_exp = f_exp.result(timeout=5.0)
            assert res_exp.status_code == 201

        # Verify active_export_refs drained back to 0
        sess_rec = app.state.session_manager._sessions[uuid.UUID(sid)]
        assert sess_rec.images[uuid.UUID(i1)].active_export_refs == 0

    # Batch export with skipped failed item + 422 no_completed_pages
    monkeypatch.setattr("app.api.scanning.write_multipage_pdf", real_write_pdf)
    app2 = create_app(_make_settings(tmp_path / "bexp"))
    with TestClient(app2, base_url="http://127.0.0.1:8000") as c2:
        sid2 = c2.post("/api/v1/sessions").json()["session_id"]
        ok_up = c2.post(
            f"/api/v1/sessions/{sid2}/images",
            files={"file": ("ok.png", _make_doc_png(), "image/png")},
        ).json()["image_id"]
        bad_up = c2.post(
            f"/api/v1/sessions/{sid2}/images",
            files={"file": ("bad.png", _make_doc_png(), "image/png")},
        ).json()["image_id"]
        sr = app2.state.session_manager._sessions[uuid.UUID(sid2)]
        (sr.uploads_dir / sr.images[uuid.UUID(bad_up)].filename).write_bytes(b"bad")

        b_sub = c2.post(
            f"/api/v1/sessions/{sid2}/batches", json={"image_ids": [ok_up, bad_up]}
        ).json()["batch_id"]
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            st = c2.get(f"/api/v1/sessions/{sid2}/batches/{b_sub}").json()["status"]
            if st in {"completed", "completed_with_errors", "failed", "cancelled"}:
                break
            time.sleep(0.02)

        exp_b = c2.post(
            f"/api/v1/sessions/{sid2}/export",
            json={"batch_id": b_sub, "format": "pdf"},
        )
        assert exp_b.status_code == 201
        assert exp_b.json()["page_count"] == 1
        assert len(exp_b.json()["skipped_items"]) == 1
        assert exp_b.json()["skipped_items"][0]["image_id"] == bad_up

        # Unscanned page -> 422 no_completed_pages
        un_up = c2.post(
            f"/api/v1/sessions/{sid2}/images",
            files={"file": ("raw.png", _make_doc_png(), "image/png")},
        ).json()["image_id"]
        p_un = c2.put(
            f"/api/v1/sessions/{sid2}/pages",
            json={"action": "add", "image_ids": [un_up]},
        ).json()["pages"][-1]["page_id"]
        r_empty = c2.post(
            f"/api/v1/sessions/{sid2}/export",
            json={"page_ids": [p_un], "format": "pdf"},
        )
        assert r_empty.status_code == 422
        assert r_empty.json()["error"]["code"] == "no_completed_pages"


# ---------------------------------------------------------------------------
# ExportOutcomeCoordinator deterministic race & response-loss tests
# ---------------------------------------------------------------------------
def test_coordinator_state_machine_races() -> None:
    eid = uuid.uuid4()
    # Cancellation wins before begin_publish
    c1 = ExportOutcomeCoordinator(eid)
    assert c1.request_cancel() == "cancel_accepted"
    assert c1.state == "CANCELLING"
    assert c1.begin_publish() is False
    assert c1.mark_cancelled() is True
    assert c1.state == "CANCELLED"
    assert c1.request_cancel() == "CANCELLED"

    # Publication wins before request_cancel
    c2 = ExportOutcomeCoordinator(eid)
    assert c2.begin_publish() is True
    assert c2.request_cancel() == "publication_in_progress"
    assert c2.state == "PUBLISHING"
    assert c2.handler_awaiting_outcome is True


def test_api19_timeout_cancel_wins_and_refs_held_until_callable_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.scanning import write_multipage_pdf as real_write_pdf
    from app.core.errors import GatewayTimeoutError
    from app.models.schemas import ExportRequest

    entered = threading.Event()
    release = threading.Event()
    captured_coords: list[ExportOutcomeCoordinator] = []

    def _blocked_pdf(*args: object, **kwargs: object) -> object:
        entered.set()
        release.wait(timeout=5.0)
        return real_write_pdf(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.api.scanning.write_multipage_pdf", _blocked_pdf)

    async def _run() -> None:
        app = create_app(_make_settings(tmp_path))
        await app.state.session_manager.start()
        try:
            sess = await app.state.session_manager.create_session(
                owner_subject="local", owner_authenticated=False
            )
            img_path = sess.work_dir / str(uuid.uuid4()) / "warped.png"
            img_path.parent.mkdir(parents=True, exist_ok=True)
            img_path.write_bytes(_make_doc_png())
            iid = uuid.UUID(img_path.parent.name)
            from datetime import UTC, datetime

            from app.services.session_manager import PageRecord, StoredImageRecord

            sess.images[iid] = StoredImageRecord(
                image_id=iid,
                filename=f"{iid}.png",
                width=400,
                height=300,
                format="PNG",
                media_type="image/png",
                size_bytes=100,
                created_at=datetime.now(UTC),
                has_warped=True,
                warped_width=400,
                warped_height=300,
            )
            pid = uuid.uuid4()
            sess.pages.append(
                PageRecord(
                    page_id=pid,
                    image_id=iid,
                    order_index=0,
                    rotation_deg=0,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )

            # Force short export timeout on _run_thread_holding_lease
            from app.api.sessions import _run_thread_holding_lease as real_run

            async def _short_run(fn, **kw):  # type: ignore[no-untyped-def]
                kw["timeout_seconds"] = 0.08
                return await real_run(fn, **kw)

            monkeypatch.setattr(
                "app.api.scanning._run_thread_holding_lease", _short_run
            )

            async def _not_disc() -> bool:
                return False

            req = SimpleNamespace(
                app=app,
                is_disconnected=_not_disc,
            )
            body = ExportRequest(page_ids=[pid], format="pdf")
            principal = AuthPrincipal(
                subject="local", role="anonymous", authenticated=False
            )

            with pytest.raises(GatewayTimeoutError) as exc_info:
                await create_export(sess.session_id, body, req, principal)  # type: ignore[arg-type]
            assert exc_info.value.code == "request_timeout"

            # Export refs & active_ops MUST stay held while blocked callable runs!
            assert entered.is_set()
            assert sess.images[iid].active_export_refs == 1
            assert sess.active_ops == 1
            captured_coords.extend(app.state.active_export_coordinators)
            assert len(captured_coords) == 1
            assert captured_coords[0].state == "CANCELLING"

            release.set()
            if app.state.detached_thread_tasks:
                await asyncio.wait_for(
                    asyncio.gather(
                        *list(app.state.detached_thread_tasks), return_exceptions=True
                    ),
                    timeout=3.0,
                )
            assert captured_coords[0].state == "CANCELLED"
            assert sess.images[iid].active_export_refs == 0
            assert sess.active_ops == 0
            assert not list(sess.exports_dir.iterdir())
            assert not sess.exports
        finally:
            await app.state.session_manager.stop()

    asyncio.run(_run())


def test_api19_publication_wins_race_returns_201_not_504(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    from app.api.scanning import write_multipage_pdf as real_write_pdf
    from app.models.schemas import ExportRequest
    from app.services.session_manager import PageRecord, StoredImageRecord

    entered_pub = threading.Event()
    release_pub = threading.Event()

    def _pub_gated_pdf(*args: object, **kwargs: object) -> object:
        orig_bp = kwargs["before_publish"]

        def _wrapped_bp() -> bool:
            ok = orig_bp()  # type: ignore[operator]
            if ok:
                # Now state is PUBLISHING — hold until timeout fires!
                entered_pub.set()
                release_pub.wait(timeout=5.0)
            return ok

        kwargs["before_publish"] = _wrapped_bp
        return real_write_pdf(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("app.api.scanning.write_multipage_pdf", _pub_gated_pdf)

    async def _run() -> None:
        app = create_app(_make_settings(tmp_path))
        await app.state.session_manager.start()
        try:
            sess = await app.state.session_manager.create_session(
                owner_subject="local", owner_authenticated=False
            )
            iid = uuid.uuid4()
            img_path = sess.work_dir / str(iid) / "warped.png"
            img_path.parent.mkdir(parents=True, exist_ok=True)
            img_path.write_bytes(_make_doc_png())
            sess.images[iid] = StoredImageRecord(
                image_id=iid,
                filename=f"{iid}.png",
                width=400,
                height=300,
                format="PNG",
                media_type="image/png",
                size_bytes=100,
                created_at=datetime.now(UTC),
                has_warped=True,
                warped_width=400,
                warped_height=300,
            )
            pid = uuid.uuid4()
            sess.pages.append(
                PageRecord(
                    page_id=pid,
                    image_id=iid,
                    order_index=0,
                    rotation_deg=0,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )

            from app.api.sessions import _run_thread_holding_lease as real_run

            async def _short_run(fn, **kw):  # type: ignore[no-untyped-def]
                kw["timeout_seconds"] = 0.25
                return await real_run(fn, **kw)

            monkeypatch.setattr(
                "app.api.scanning._run_thread_holding_lease", _short_run
            )

            async def _release_soon() -> None:
                await asyncio.to_thread(entered_pub.wait, 3.0)
                await asyncio.sleep(0.35)  # allow timeout to fire inside PUBLISHING
                release_pub.set()

            async def _not_disc() -> bool:
                return False

            req = SimpleNamespace(app=app, is_disconnected=_not_disc)
            body = ExportRequest(page_ids=[pid], format="pdf")
            principal = AuthPrincipal(
                subject="local", role="anonymous", authenticated=False
            )

            rel_task = asyncio.create_task(_release_soon())
            resp = await create_export(sess.session_id, body, req, principal)  # type: ignore[arg-type]
            await rel_task
            assert resp.page_count == 1
            assert len(sess.exports) == 1
            eid = resp.export_id
            assert (sess.exports_dir / f"{eid}.pdf").is_file()
        finally:
            if app.state.detached_thread_tasks:
                await asyncio.wait_for(
                    asyncio.gather(
                        *list(app.state.detached_thread_tasks), return_exceptions=True
                    ),
                    timeout=3.0,
                )
            await app.state.session_manager.stop()

    asyncio.run(_run())


def test_api19_response_loss_and_registration_failure_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    from app.core.errors import AppError
    from app.models.schemas import ExportRequest
    from app.services.session_manager import PageRecord, StoredImageRecord

    async def _setup(sub: str):
        app = create_app(_make_settings(tmp_path / sub))
        await app.state.session_manager.start()
        sess = await app.state.session_manager.create_session(
            owner_subject="local", owner_authenticated=False
        )
        iid = uuid.uuid4()
        p = sess.work_dir / str(iid) / "warped.png"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_make_doc_png())
        sess.images[iid] = StoredImageRecord(
            image_id=iid,
            filename=f"{iid}.png",
            width=400,
            height=300,
            format="PNG",
            media_type="image/png",
            size_bytes=100,
            created_at=datetime.now(UTC),
            has_warped=True,
            warped_width=400,
            warped_height=300,
        )
        pid = uuid.uuid4()
        sess.pages.append(
            PageRecord(
                page_id=pid,
                image_id=iid,
                order_index=0,
                rotation_deg=0,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
        )
        return app, sess, iid, pid

    async def _run() -> None:
        principal = AuthPrincipal(
            subject="local", role="anonymous", authenticated=False
        )

        # Case A: Pre-registration disconnect -> final file unlinked, no record
        app1, s1, i1, p1 = await _setup("disc")
        try:

            async def _disc() -> bool:
                return True

            req1 = SimpleNamespace(app=app1, is_disconnected=_disc)
            with pytest.raises(AppError) as exc1:
                await create_export(
                    s1.session_id,
                    ExportRequest(page_ids=[p1], format="pdf"),
                    req1,  # type: ignore[arg-type]
                    principal,
                )
            assert exc1.value.status_code == 499
            assert not s1.exports
            assert not list(s1.exports_dir.iterdir())
            assert s1.images[i1].active_export_refs == 0
        finally:
            await app1.state.session_manager.stop()

        # Case B: register_export raises -> FS_PUBLISHED -> ROLLING_BACK -> ROLLED_BACK
        app2, s2, i2, p2 = await _setup("regfail")
        try:

            async def _not_disc() -> bool:
                return False

            async def _boom_reg(*args: object, **kwargs: object) -> None:
                raise RuntimeError("simulated registration failure")

            monkeypatch.setattr(
                app2.state.session_manager, "register_export", _boom_reg
            )
            req2 = SimpleNamespace(app=app2, is_disconnected=_not_disc)
            with pytest.raises(RuntimeError, match="simulated registration failure"):
                await create_export(
                    s2.session_id,
                    ExportRequest(page_ids=[p2], format="pdf"),
                    req2,  # type: ignore[arg-type]
                    principal,
                )
            assert not s2.exports
            assert not list(s2.exports_dir.iterdir())
            assert s2.images[i2].active_export_refs == 0
        finally:
            await app2.state.session_manager.stop()

    asyncio.run(_run())


def test_api19_export_413_via_endpoint(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, max_export_bytes=1 * 1024 * 1024))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        noise = Image.effect_noise((650, 650), 100.0).convert("RGB")
        buf = io.BytesIO()
        noise.save(buf, format="PNG")
        _, p1 = _create_scanned_page(client, sid, buf.getvalue(), "n1.png")
        _, p2 = _create_scanned_page(client, sid, buf.getvalue(), "n2.png")
        _, p3 = _create_scanned_page(client, sid, buf.getvalue(), "n3.png")
        res = client.post(
            f"/api/v1/sessions/{sid}/export",
            json={
                "page_ids": [p1, p2, p3],
                "format": "pdf",
                "compression": "flate",
                "dpi": 300,
            },
        )
        assert res.status_code == 413
        assert res.json()["error"]["code"] == "export_too_large"
        sr = app.state.session_manager._sessions[uuid.UUID(sid)]
        assert not list(sr.exports_dir.iterdir())
        assert not sr.exports
        assert all(im.active_export_refs == 0 for im in sr.images.values())
        assert os.name in ("nt", "posix")


# ---------------------------------------------------------------------------
# Stage 3 targeted corrections: M-S3-01 & L-S3-02
# ---------------------------------------------------------------------------
def test_m_s3_01_publication_held_beyond_five_seconds_rolls_back_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hold publication past the real 5.0 s wait; verify hand-off and rollback."""
    from datetime import UTC, datetime

    from app.api.scanning import write_multipage_pdf as real_write_pdf
    from app.api.sessions import _run_thread_holding_lease as real_run
    from app.core.errors import AppError
    from app.models.schemas import ExportRequest
    from app.services.session_manager import PageRecord, StoredImageRecord

    entered_pub = threading.Event()
    release_pub = threading.Event()
    captured_tokens: list[object] = []
    register_calls = 0
    rollback_claims = 0

    orig_try_claim = ExportOutcomeCoordinator.try_claim_rollback
    orig_begin_rb = ExportOutcomeCoordinator.begin_rollback

    def _spy_try_claim(self: ExportOutcomeCoordinator) -> bool:
        nonlocal rollback_claims
        won = orig_try_claim(self)
        if won:
            rollback_claims += 1
        return won

    def _spy_begin_rb(self: ExportOutcomeCoordinator) -> bool:
        nonlocal rollback_claims
        won = orig_begin_rb(self)
        if won:
            rollback_claims += 1
        return won

    monkeypatch.setattr(ExportOutcomeCoordinator, "try_claim_rollback", _spy_try_claim)
    monkeypatch.setattr(ExportOutcomeCoordinator, "begin_rollback", _spy_begin_rb)

    def _pub_gated_pdf(*args: object, **kwargs: object) -> object:
        orig_bp = kwargs["before_publish"]

        def _wrapped_bp() -> bool:
            ok = orig_bp()  # type: ignore[operator]
            if ok:
                entered_pub.set()
                assert release_pub.wait(timeout=15.0)
            return ok

        kwargs["before_publish"] = _wrapped_bp
        return real_write_pdf(*args, **kwargs)  # type: ignore[arg-type]

    async def _short_run(fn, **kw):  # type: ignore[no-untyped-def]
        captured_tokens.append(kw["completion_token"])
        kw["timeout_seconds"] = 0.15
        return await real_run(fn, **kw)

    monkeypatch.setattr("app.api.scanning.write_multipage_pdf", _pub_gated_pdf)
    monkeypatch.setattr("app.api.scanning._run_thread_holding_lease", _short_run)

    async def _run() -> None:
        nonlocal register_calls
        app = create_app(_make_settings(tmp_path))
        await app.state.session_manager.start()
        try:
            orig_reg = app.state.session_manager.register_export

            async def _spy_reg(*args: object, **kwargs: object) -> object:
                nonlocal register_calls
                register_calls += 1
                return await orig_reg(*args, **kwargs)  # type: ignore[arg-type]

            monkeypatch.setattr(app.state.session_manager, "register_export", _spy_reg)

            sess = await app.state.session_manager.create_session(
                owner_subject="local", owner_authenticated=False
            )
            iid = uuid.uuid4()
            img_path = sess.work_dir / str(iid) / "warped.png"
            img_path.parent.mkdir(parents=True, exist_ok=True)
            img_path.write_bytes(_make_doc_png())
            sess.images[iid] = StoredImageRecord(
                image_id=iid,
                filename=f"{iid}.png",
                width=400,
                height=300,
                format="PNG",
                media_type="image/png",
                size_bytes=100,
                created_at=datetime.now(UTC),
                has_warped=True,
                warped_width=400,
                warped_height=300,
            )
            pid = uuid.uuid4()
            sess.pages.append(
                PageRecord(
                    page_id=pid,
                    image_id=iid,
                    order_index=0,
                    rotation_deg=0,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )

            async def _not_disc() -> bool:
                return False

            req = SimpleNamespace(app=app, is_disconnected=_not_disc)
            body = ExportRequest(page_ids=[pid], format="pdf")
            principal = AuthPrincipal(
                subject="local", role="anonymous", authenticated=False
            )

            t0 = time.monotonic()
            with pytest.raises(AppError) as exc_info:
                await create_export(sess.session_id, body, req, principal)  # type: ignore[arg-type]
            elapsed = time.monotonic() - t0
            assert exc_info.value.status_code == 500
            assert elapsed >= 4.9

            assert entered_pub.is_set()
            assert len(app.state.active_export_coordinators) == 1
            coord = next(iter(app.state.active_export_coordinators))
            assert coord.state == "PUBLISHING"
            assert coord.handler_awaiting_outcome is False
            assert sess.images[iid].active_export_refs == 1
            assert sess.active_ops == 1
            assert register_calls == 0
            assert not captured_tokens[0].exited.is_set()  # type: ignore[attr-defined]

            # Simulating shutdown request_cancel() after hand-off must NOT re-arm flag.
            assert coord.request_cancel() == "publication_in_progress"
            assert coord.handler_awaiting_outcome is False

            # Release os.replace() AFTER the 5-second handler wait has returned.
            release_pub.set()
            await asyncio.wait_for(
                asyncio.gather(
                    *list(app.state.detached_thread_tasks), return_exceptions=True
                ),
                timeout=5.0,
            )
            assert captured_tokens[0].exited.is_set()  # type: ignore[attr-defined]
            assert coord.state == "ROLLED_BACK"
            assert not list(sess.exports_dir.iterdir())
            assert not sess.exports
            assert register_calls == 0
            assert rollback_claims == 1
            assert coord not in app.state.active_export_coordinators
            assert sess.images[iid].active_export_refs == 0
            assert sess.active_ops == 0
        finally:
            release_pub.set()
            await app.state.session_manager.stop()

    asyncio.run(_run())


def test_m_s3_01_late_fs_published_before_handoff_registers_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Late FS_PUBLISHED before hand-off lock keeps handler ownership -> 201."""
    from datetime import UTC, datetime

    from app.api.scanning import write_multipage_pdf as real_write_pdf
    from app.api.sessions import _run_thread_holding_lease as real_run
    from app.models.schemas import ExportRequest
    from app.services.session_manager import PageRecord, StoredImageRecord

    release_pub = threading.Event()
    fs_done = threading.Event()
    register_calls = 0
    rollback_claims = 0

    orig_try_claim = ExportOutcomeCoordinator.try_claim_rollback
    orig_begin_rb = ExportOutcomeCoordinator.begin_rollback

    def _spy_try_claim(self: ExportOutcomeCoordinator) -> bool:
        nonlocal rollback_claims
        won = orig_try_claim(self)
        if won:
            rollback_claims += 1
        return won

    def _spy_begin_rb(self: ExportOutcomeCoordinator) -> bool:
        nonlocal rollback_claims
        won = orig_begin_rb(self)
        if won:
            rollback_claims += 1
        return won

    monkeypatch.setattr(ExportOutcomeCoordinator, "try_claim_rollback", _spy_try_claim)
    monkeypatch.setattr(ExportOutcomeCoordinator, "begin_rollback", _spy_begin_rb)

    def _pub_gated_pdf(*args: object, **kwargs: object) -> object:
        orig_bp = kwargs["before_publish"]
        orig_on_pub = kwargs["on_fs_published"]

        def _wrapped_bp() -> bool:
            ok = orig_bp()  # type: ignore[operator]
            if ok:
                assert release_pub.wait(timeout=5.0)
            return ok

        def _wrapped_on_pub(size_bytes: int) -> None:
            orig_on_pub(size_bytes)  # type: ignore[operator]
            fs_done.set()

        kwargs["before_publish"] = _wrapped_bp
        kwargs["on_fs_published"] = _wrapped_on_pub
        return real_write_pdf(*args, **kwargs)  # type: ignore[arg-type]

    async def _fake_timed_out_wait(
        self: ExportOutcomeCoordinator, *, timeout_seconds: float = 5.0
    ) -> str:
        # Simulate wait timing out just before FS_PUBLISHED lands prior to hand-off.
        release_pub.set()
        await asyncio.to_thread(fs_done.wait, 5.0)
        return "PUBLISHING"

    async def _short_run(fn, **kw):  # type: ignore[no-untyped-def]
        kw["timeout_seconds"] = 0.1
        return await real_run(fn, **kw)

    monkeypatch.setattr("app.api.scanning.write_multipage_pdf", _pub_gated_pdf)
    monkeypatch.setattr(
        ExportOutcomeCoordinator, "wait_left_publishing_async", _fake_timed_out_wait
    )
    monkeypatch.setattr("app.api.scanning._run_thread_holding_lease", _short_run)

    async def _run() -> None:
        nonlocal register_calls
        app = create_app(_make_settings(tmp_path))
        await app.state.session_manager.start()
        try:
            orig_reg = app.state.session_manager.register_export

            async def _spy_reg(*args: object, **kwargs: object) -> object:
                nonlocal register_calls
                register_calls += 1
                return await orig_reg(*args, **kwargs)  # type: ignore[arg-type]

            monkeypatch.setattr(app.state.session_manager, "register_export", _spy_reg)

            sess = await app.state.session_manager.create_session(
                owner_subject="local", owner_authenticated=False
            )
            iid = uuid.uuid4()
            img_path = sess.work_dir / str(iid) / "warped.png"
            img_path.parent.mkdir(parents=True, exist_ok=True)
            img_path.write_bytes(_make_doc_png())
            sess.images[iid] = StoredImageRecord(
                image_id=iid,
                filename=f"{iid}.png",
                width=400,
                height=300,
                format="PNG",
                media_type="image/png",
                size_bytes=100,
                created_at=datetime.now(UTC),
                has_warped=True,
                warped_width=400,
                warped_height=300,
            )
            pid = uuid.uuid4()
            sess.pages.append(
                PageRecord(
                    page_id=pid,
                    image_id=iid,
                    order_index=0,
                    rotation_deg=0,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )

            async def _not_disc() -> bool:
                return False

            req = SimpleNamespace(app=app, is_disconnected=_not_disc)
            body = ExportRequest(page_ids=[pid], format="pdf")
            principal = AuthPrincipal(
                subject="local", role="anonymous", authenticated=False
            )

            resp = await create_export(sess.session_id, body, req, principal)  # type: ignore[arg-type]
            await asyncio.wait_for(
                asyncio.gather(
                    *list(app.state.detached_thread_tasks), return_exceptions=True
                ),
                timeout=5.0,
            )
            assert resp.page_count == 1
            assert register_calls == 1
            assert rollback_claims == 0
            assert (sess.exports_dir / f"{resp.export_id}.pdf").is_file()
            assert len(sess.exports) == 1
            assert sess.images[iid].active_export_refs == 0
            assert sess.active_ops == 0
        finally:
            release_pub.set()
            await app.state.session_manager.stop()

    asyncio.run(_run())


def test_m_s3_01_handler_cancel_during_wait_rolls_back_after_fs_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling handler during wait clears ownership; holder rolls back cleanly."""
    from datetime import UTC, datetime

    from app.api.scanning import write_multipage_pdf as real_write_pdf
    from app.api.sessions import _run_thread_holding_lease as real_run
    from app.models.schemas import ExportRequest
    from app.services.session_manager import PageRecord, StoredImageRecord

    release_pub = threading.Event()
    entered_wait = asyncio.Event()

    def _pub_gated_pdf(*args: object, **kwargs: object) -> object:
        orig_bp = kwargs["before_publish"]

        def _wrapped_bp() -> bool:
            ok = orig_bp()  # type: ignore[operator]
            if ok:
                assert release_pub.wait(timeout=5.0)
            return ok

        kwargs["before_publish"] = _wrapped_bp
        return real_write_pdf(*args, **kwargs)  # type: ignore[arg-type]

    orig_wait = ExportOutcomeCoordinator.wait_left_publishing_async

    async def _signal_wait(
        self: ExportOutcomeCoordinator, *, timeout_seconds: float = 5.0
    ) -> str:
        entered_wait.set()
        return await orig_wait(self, timeout_seconds=timeout_seconds)

    async def _short_run(fn, **kw):  # type: ignore[no-untyped-def]
        kw["timeout_seconds"] = 0.1
        return await real_run(fn, **kw)

    monkeypatch.setattr("app.api.scanning.write_multipage_pdf", _pub_gated_pdf)
    monkeypatch.setattr(
        ExportOutcomeCoordinator, "wait_left_publishing_async", _signal_wait
    )
    monkeypatch.setattr("app.api.scanning._run_thread_holding_lease", _short_run)

    async def _run() -> None:
        app = create_app(_make_settings(tmp_path))
        await app.state.session_manager.start()
        try:
            sess = await app.state.session_manager.create_session(
                owner_subject="local", owner_authenticated=False
            )
            iid = uuid.uuid4()
            img_path = sess.work_dir / str(iid) / "warped.png"
            img_path.parent.mkdir(parents=True, exist_ok=True)
            img_path.write_bytes(_make_doc_png())
            sess.images[iid] = StoredImageRecord(
                image_id=iid,
                filename=f"{iid}.png",
                width=400,
                height=300,
                format="PNG",
                media_type="image/png",
                size_bytes=100,
                created_at=datetime.now(UTC),
                has_warped=True,
                warped_width=400,
                warped_height=300,
            )
            pid = uuid.uuid4()
            sess.pages.append(
                PageRecord(
                    page_id=pid,
                    image_id=iid,
                    order_index=0,
                    rotation_deg=0,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
            )

            async def _not_disc() -> bool:
                return False

            req = SimpleNamespace(app=app, is_disconnected=_not_disc)
            body = ExportRequest(page_ids=[pid], format="pdf")
            principal = AuthPrincipal(
                subject="local", role="anonymous", authenticated=False
            )

            task = asyncio.create_task(
                create_export(sess.session_id, body, req, principal)  # type: ignore[arg-type]
            )
            await asyncio.wait_for(entered_wait.wait(), timeout=5.0)
            coord = next(iter(app.state.active_export_coordinators))
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            assert coord.handler_awaiting_outcome is False
            release_pub.set()
            await asyncio.wait_for(
                asyncio.gather(
                    *list(app.state.detached_thread_tasks), return_exceptions=True
                ),
                timeout=5.0,
            )
            assert coord.state == "ROLLED_BACK"
            assert not list(sess.exports_dir.iterdir())
            assert not sess.exports
            assert sess.images[iid].active_export_refs == 0
            assert sess.active_ops == 0
        finally:
            release_pub.set()
            await app.state.session_manager.stop()

    asyncio.run(_run())


def test_l_s3_02_windows_reserved_names_with_extensions(tmp_path: Path) -> None:
    """Detect Windows reserved device names with or without extensions."""
    reserved_inputs = [
        "CON",
        "CON.txt",
        "con.tar.gz",
        "NUL.backup",
        "COM1.document",
        "LPT1.csv",
        "PRN.pdf",
        "AUX.zip",
        "  con.txt  ",
        "CON\r\n.txt",
        "../../CON.txt",
        ".CON.txt",
        "..COM9.log",
    ]
    for raw in reserved_inputs:
        assert sanitize_export_stem(raw) == "scanned_document", f"failed for {raw!r}"
        assert sanitize_export_filename(raw, "pdf") == "scanned_document.pdf"

    # Normal filenames containing similar text remain intact.
    assert sanitize_export_stem("console_notes.txt") == "console_notes.txt"
    assert sanitize_export_stem("my_con_report.pdf") == "my_con_report"
    assert sanitize_export_stem("nullifier.png") == "nullifier"
    assert sanitize_export_stem("com10_log.csv") == "com10_log.csv"
    assert sanitize_export_stem("lpt10.txt") == "lpt10.txt"
    assert sanitize_export_stem("report.zip") == "report"

    # Verify deterministic collision handling when reserved stems enter bulk ZIP.
    p_png = tmp_path / "p.png"
    Image.new("RGB", (40, 30), (10, 20, 30)).save(p_png, "PNG")
    out_zip = tmp_path / "reserved.zip"
    res = write_bulk_zip(
        [
            ExportPageInput(p_png, stem="CON.txt"),
            ExportPageInput(p_png, stem="NUL.backup"),
            ExportPageInput(p_png, stem="COM1.document"),
        ],
        out_zip,
        item_format="png",
        naming_pattern="{prefix}",
    )
    assert res.entry_names == (
        "scanned_document.png",
        "scanned_document_2.png",
        "scanned_document_3.png",
    )
    with zipfile.ZipFile(out_zip) as zf:
        assert zf.namelist() == list(res.entry_names)
