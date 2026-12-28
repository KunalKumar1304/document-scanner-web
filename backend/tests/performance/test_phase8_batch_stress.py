"""Phase 8 Stage 6 stress, characterization & mandatory 20-page RSS tests.

Covers PHASE8_IMPLEMENTATION_PLAN.md v2.3 §9.1 scenarios 4, 10, 13 and §9.2
(20-page 12 MP Suite B 2-cycle memory/RSS/temp-disk acceptance protocol, D8).
Reuses `_read_process_rss_bytes()` from `scripts/benchmark/stage_benchmark.py`.
"""

from __future__ import annotations

import gc
import importlib.util
import json
import os
import sys
import time
import tracemalloc
import uuid
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import Settings
from app.export import ExportPageInput, write_multipage_pdf
from app.main import create_app
from tests.integration.test_phase8_batch_multipage import (
    _dir_size_bytes,
    _find_tmp_files,
    validate_pdf_14_structure,
)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_BENCH_HELPER_PATH = _REPO_ROOT / "scripts" / "benchmark" / "stage_benchmark.py"
_ONE_POINT_FIVE_GB = 1_610_612_736  # Exact §9.2 threshold (1.5 GiB)
_LEAK_TOLERANCE_BYTES = 64 * 1024 * 1024  # +64 MiB post-delete tolerance
_EXPORT_TIMEOUT_SECONDS = 120.0  # D4 production sync export deadline


def _load_rss_reader() -> Callable[[], tuple[int | None, int | None, str]]:
    name = "stage_benchmark"
    spec = importlib.util.spec_from_file_location(name, _BENCH_HELPER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod._read_process_rss_bytes


_read_process_rss_bytes = _load_rss_reader()


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        temp_storage_root=tmp_path / "storage",
        enforce_windows_acl=False,
        **overrides,  # type: ignore[arg-type]
    )


def _record_metrics(key: str, payload: dict[str, object]) -> None:
    print(f"[STAGE6_METRICS] {key}={json.dumps(payload, sort_keys=True)}")
    metrics_path = os.environ.get("STAGE6_METRICS_JSON")
    if not metrics_path:
        return
    dest = Path(metrics_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, object] = {}
    if dest.exists():
        existing = json.loads(dest.read_text(encoding="utf-8"))
    existing[key] = payload
    dest.write_text(json.dumps(existing, indent=2, sort_keys=True), encoding="utf-8")


def _make_large_valid_png_bytes(target_bytes: int) -> bytes:
    """Create a valid RGB PNG whose compressed size is close to `target_bytes`."""
    # Random noise is incompressible, so ~2400x1024 RGB ~= 7.3 MB PNG.
    rng = np.random.default_rng(42)
    pixels = target_bytes // 3 + 1024
    width = 1600
    height = max(64, pixels // width)
    arr = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", arr, [cv2.IMWRITE_PNG_COMPRESSION, 0])
    assert ok
    data = buf.tobytes()
    if len(data) > target_bytes:
        # Step down height once using uncompressed PNG predictability.
        ratio = target_bytes / len(data)
        h2 = max(64, int(height * ratio * 0.99))
        ok2, buf2 = cv2.imencode(".png", arr[:h2], [cv2.IMWRITE_PNG_COMPRESSION, 0])
        assert ok2
        data = buf2.tobytes()
    return data


def _make_suite_a_pages(out_dir: Path, count: int) -> list[ExportPageInput]:
    """Generate `count` synthetic 1440x1080 pages (Suite A)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pages: list[ExportPageInput] = []
    # Base canvas built once; vary tint/label slightly per page.
    base = np.full((1080, 1440, 3), 32, dtype=np.uint8)
    cv2.rectangle(base, (120, 90), (1320, 990), (242, 244, 246), -1)
    cv2.rectangle(base, (220, 180), (1220, 250), (40, 48, 60), -1)
    for y in range(320, 900, 75):
        cv2.rectangle(base, (220, y), (1160, y + 28), (110, 118, 128), -1)
    for idx in range(count):
        p = out_dir / f"suite_a_{idx:03d}.png"
        arr = base.copy()
        if idx % 2 == 1:
            arr = cv2.rotate(arr, cv2.ROTATE_90_CLOCKWISE)
        cv2.putText(
            arr,
            f"Page {idx + 1}",
            (220, 240),
            cv2.FONT_HERSHEY_SIMPLEX,
            2.0,
            (255, 255, 255),
            4,
        )
        ok, buf = cv2.imencode(".png", arr)
        assert ok
        p.write_bytes(buf.tobytes())
        pages.append(ExportPageInput(source_path=p, rotation_deg=0, stem=f"a_{idx}"))
    return pages


def _build_suite_b_fixtures(out_dir: Path) -> list[tuple[str, bytes, str]]:
    """Build exact §9.2 Suite B: 20 pages at 12 MP (4000x3000 / 3000x4000).

    Orientations: 12 portrait, 8 landscape.
    Formats: 8 JPEG, 4 RGB PNG, 2 L PNG, 2 RGBA PNG, 2 16-bit PNG, 2 WEBP.
    """
    specs: list[tuple[str, str, str, bool]] = [
        *[("jpg", "image/jpeg", "JPEG", i < 5) for i in range(8)],
        *[("png_rgb", "image/png", "PNG", i < 2) for i in range(4)],
        *[("png_l", "image/png", "PNG", i < 1) for i in range(2)],
        *[("png_rgba", "image/png", "PNG", i < 2) for i in range(2)],
        *[("png_16", "image/png", "PNG", i < 1) for i in range(2)],
        *[("webp", "image/webp", "WEBP", i < 1) for i in range(2)],
    ]
    assert len(specs) == 20
    assert sum(1 for _, _, _, is_port in specs if is_port) == 12

    out_dir.mkdir(parents=True, exist_ok=True)
    fixtures: list[tuple[str, bytes, str]] = []
    for idx, (kind, mime, _fmt, is_portrait) in enumerate(specs):
        w, h = (3000, 4000) if is_portrait else (4000, 3000)
        mx, my = w // 10, h // 10
        ext = "jpg" if kind == "jpg" else "webp" if kind == "webp" else "png"
        fname = f"b_{idx:02d}_{kind}.{ext}"
        path = out_dir / fname

        if kind == "png_l":
            arr = np.full((h, w), 35, dtype=np.uint8)
            cv2.rectangle(arr, (mx, my), (w - mx, h - my), 240, -1)
            cv2.rectangle(arr, (mx + 120, my + 160), (w - mx - 120, my + 240), 30, -1)
            Image.fromarray(arr, mode="L").save(path, format="PNG")
            del arr
        elif kind == "png_rgba":
            arr = np.full((h, w, 4), (35, 35, 35, 255), dtype=np.uint8)
            cv2.rectangle(arr, (mx, my), (w - mx, h - my), (242, 242, 242, 230), -1)
            cv2.rectangle(
                arr,
                (mx + 120, my + 160),
                (w - mx - 120, my + 240),
                (20, 40, 80, 200),
                -1,
            )
            Image.fromarray(arr, mode="RGBA").save(path, format="PNG")
            del arr
        elif kind == "png_16":
            arr = np.full((h, w), 8000, dtype=np.uint16)
            cv2.rectangle(arr, (mx, my), (w - mx, h - my), 62000, -1)
            cv2.rectangle(arr, (mx + 120, my + 160), (w - mx - 120, my + 240), 4000, -1)
            Image.fromarray(arr).save(path, format="PNG")
            del arr
        else:
            arr = np.full((h, w, 3), 32, dtype=np.uint8)
            cv2.rectangle(arr, (mx, my), (w - mx, h - my), (244, 244, 242), -1)
            cv2.rectangle(
                arr, (mx + 120, my + 160), (w - mx - 120, my + 240), (28, 28, 28), -1
            )
            if kind == "jpg":
                Image.fromarray(arr, mode="RGB").save(path, format="JPEG", quality=88)
            elif kind == "webp":
                Image.fromarray(arr, mode="RGB").save(path, format="WEBP", quality=85)
            else:
                Image.fromarray(arr, mode="RGB").save(path, format="PNG")
            del arr

        fixtures.append((fname, path.read_bytes(), mime))
        path.unlink()
    return fixtures


# ---------------------------------------------------------------------------
# Scenario 4: Large batch upload (20 x ~7 MiB ~= 140 MiB & > 150 MiB -> 413)
# ---------------------------------------------------------------------------
def test_s04_large_batch_upload_140mb_and_150mb_overflow(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path))
    # Build one ~7.0 MiB valid PNG and reuse across 20 multipart entries (~140 MiB).
    one_7mb = _make_large_valid_png_bytes(7_000_000)
    one_8mb = _make_large_valid_png_bytes(8_100_000)
    total_under = len(one_7mb) * 20
    total_over = len(one_8mb) * 20
    assert total_under < 150 * 1024 * 1024
    assert total_over > 150 * 1024 * 1024

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]

        t0 = time.perf_counter()
        ok_resp = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[
                ("files", (f"big_{i:02d}.png", one_7mb, "image/png")) for i in range(20)
            ],
        )
        elapsed_ok = time.perf_counter() - t0
        assert ok_resp.status_code == 200, ok_resp.text
        assert ok_resp.json()["succeeded_count"] == 20
        assert ok_resp.json()["failed_count"] == 0

        # Overflow > 150 MiB must be rejected with HTTP 413 cleanly.
        over_resp = client.post(
            f"/api/v1/sessions/{sid}/images/batch",
            files=[
                ("files", (f"ovr_{i:02d}.png", one_8mb, "image/png")) for i in range(20)
            ],
        )
        assert over_resp.status_code == 413, over_resp.text

        curr_rss, peak_rss, rss_status = _read_process_rss_bytes()
        _record_metrics(
            "scenario_4_large_upload",
            {
                "under_cap_file_bytes": len(one_7mb),
                "under_cap_total_bytes": total_under,
                "under_cap_elapsed_s": round(elapsed_ok, 3),
                "overflow_total_bytes": total_over,
                "overflow_status": over_resp.status_code,
                "rss_status": rss_status,
                "current_rss_bytes": curr_rss,
                "process_lifetime_peak_rss_bytes": peak_rss,
                "s6_r07_server_upload_memory_note": (
                    "TestClient builds multipart request bodies in-process; "
                    "server-side upload streaming memory is not isolated from "
                    "client-side memory in this test."
                ),
            },
        )
        sess_dir = app.state.session_manager._sessions[uuid.UUID(sid)].session_dir
        assert not _find_tmp_files(sess_dir)


# ---------------------------------------------------------------------------
# Scenario 10: Suite A 20-page PDF (150/200/300 + Flate) & 50/100 characterization
# ---------------------------------------------------------------------------
def test_s10_suite_a_pdf_dpi_flate_and_50_100_characterization(tmp_path: Path) -> None:
    pages_20 = _make_suite_a_pages(tmp_path / "suite_a", 20)
    results: list[dict[str, object]] = []

    for dpi, comp in ((150, "jpeg"), (200, "jpeg"), (300, "jpeg"), (150, "flate")):
        out = tmp_path / f"suite_a_20_{dpi}_{comp}.pdf"
        t0 = time.perf_counter()
        res = write_multipage_pdf(
            pages_20,
            out,
            page_size="a4",
            dpi=dpi,
            fit_mode="contain",
            compression=comp,  # type: ignore[arg-type]
            quality=82,
        )
        dt = time.perf_counter() - t0
        passed_timeout = dt < _EXPORT_TIMEOUT_SECONDS
        pdf_bytes = out.read_bytes()
        parsed = validate_pdf_14_structure(pdf_bytes, expected_pages=20)
        eff_dpis = [round(float(p["eff_dpi_x"]), 1) for p in parsed]  # type: ignore[arg-type]
        results.append(
            {
                "pages": 20,
                "dpi": dpi,
                "compression": comp,
                "elapsed_s": round(dt, 3),
                "size_bytes": res.size_bytes,
                "eff_dpi_x_min": min(eff_dpis),
                "eff_dpi_x_max": max(eff_dpis),
                "characterization_only": False,
                "passed_120s_timeout": passed_timeout,
            }
        )
        assert passed_timeout, (
            f"20-page PDF ({dpi} DPI, {comp}) took {dt:.3f}s >= "
            f"{_EXPORT_TIMEOUT_SECONDS}s"
        )
        # Optionally persist one real PDF for external PDFium viewer QA.
        artifact_path = os.environ.get("STAGE6_PDF_ARTIFACT_PATH")
        if artifact_path and dpi == 150 and comp == "jpeg":
            dest = Path(artifact_path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(pdf_bytes)

    # Characterization-only 50-page and 100-page runs (not guaranteed sync SLAs per D4).
    for count in (50, 100):
        expanded = [pages_20[i % 20] for i in range(count)]
        out = tmp_path / f"char_{count}.pdf"
        t0 = time.perf_counter()
        res = write_multipage_pdf(
            expanded,
            out,
            page_size="a4",
            dpi=150,
            fit_mode="contain",
            compression="jpeg",
            quality=82,
        )
        dt = time.perf_counter() - t0
        validate_pdf_14_structure(out.read_bytes(), expected_pages=count)
        results.append(
            {
                "pages": count,
                "dpi": 150,
                "compression": "jpeg",
                "elapsed_s": round(dt, 3),
                "size_bytes": res.size_bytes,
                "characterization_only": True,
                "under_120s_timeout": dt < 120.0,
            }
        )

    assert not _find_tmp_files(tmp_path)
    _record_metrics("scenario_10_suite_a_and_char", {"runs": results})


# ---------------------------------------------------------------------------
# Scenario 13: Mandatory §9.2 20-page 12 MP 2-cycle RSS & disk acceptance gate
# ---------------------------------------------------------------------------
def test_s13_mandatory_20_page_12mp_two_cycle_rss_and_disk_gate(tmp_path: Path) -> None:
    fixtures = _build_suite_b_fixtures(tmp_path / "suite_b_src")
    app = create_app(_make_settings(tmp_path))

    gc.collect()
    tracemalloc.start()
    try:
        idle_rss, idle_peak, rss_status = _read_process_rss_bytes()
        assert rss_status == "available", f"RSS API unavailable: {rss_status}"
        assert idle_rss is not None and idle_peak is not None
        idle_py_cur, _ = tracemalloc.get_traced_memory()

        cycle_metrics: list[dict[str, object]] = []
        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            for cycle in (1, 2):
                gc.collect()
                tracemalloc.reset_peak()
                cycle_base_rss, _, _ = _read_process_rss_bytes()
                cycle_base_py_cur, _ = tracemalloc.get_traced_memory()
                assert cycle_base_rss is not None

                t_cycle = time.perf_counter()
                sid = client.post("/api/v1/sessions").json()["session_id"]
                sess_dir = app.state.session_manager._sessions[
                    uuid.UUID(sid)
                ].session_dir
                disk_before = _dir_size_bytes(sess_dir)

                # Upload 20 x 12 MP fixtures in one API-04b call.
                t_up = time.perf_counter()
                up = client.post(
                    f"/api/v1/sessions/{sid}/images/batch",
                    files=[
                        ("files", (fname, data, mime)) for fname, data, mime in fixtures
                    ],
                )
                up_s = time.perf_counter() - t_up
                assert up.status_code == 200, up.text
                assert up.json()["succeeded_count"] == 20, up.text
                image_ids = [r["image"]["image_id"] for r in up.json()["results"]]

                # Batch scan with add_to_pages=True (poll at 1.0s cadence per D2).
                t_scan = time.perf_counter()
                sub = client.post(
                    f"/api/v1/sessions/{sid}/batches",
                    json={"image_ids": image_ids, "add_to_pages": True},
                )
                assert sub.status_code == 202, sub.text
                bid = sub.json()["batch_id"]
                terminal = {"completed", "completed_with_errors", "failed", "cancelled"}
                deadline = time.monotonic() + 180.0
                final: dict | None = None
                while time.monotonic() < deadline:
                    pr = client.get(f"/api/v1/sessions/{sid}/batches/{bid}")
                    assert pr.status_code == 200, pr.text
                    data = pr.json()
                    if data["status"] in terminal:
                        final = data
                        break
                    time.sleep(1.0)
                assert final is not None, f"Batch {bid} timed out after 180s"
                scan_s = time.perf_counter() - t_scan
                assert final["status"] in {"completed", "completed_with_errors"}
                item_timings = [
                    it["timings_ms"]["total"]
                    for it in final["items"]
                    if it.get("timings_ms") and "total" in it["timings_ms"]
                ]

                # PDF export (150 DPI, balanced JPEG, A4 contain).
                t_pdf = time.perf_counter()
                pdf_exp = client.post(
                    f"/api/v1/sessions/{sid}/export",
                    json={
                        "batch_id": bid,
                        "format": "pdf",
                        "dpi": 150,
                        "pdf_page_size": "a4",
                        "fit_mode": "contain",
                        "quality_tier": "balanced",
                    },
                )
                pdf_s = time.perf_counter() - t_pdf
                assert pdf_exp.status_code == 201, pdf_exp.text
                pdf_passed_timeout = pdf_s < _EXPORT_TIMEOUT_SECONDS
                assert pdf_passed_timeout, (
                    f"Suite B cycle {cycle} PDF export took {pdf_s:.3f}s >= "
                    f"{_EXPORT_TIMEOUT_SECONDS}s"
                )
                pdf_bytes_len = pdf_exp.json()["size_bytes"]
                pdf_pages = pdf_exp.json()["page_count"]
                assert pdf_pages == 20

                # ZIP export (JPEG STORED).
                t_zip = time.perf_counter()
                zip_exp = client.post(
                    f"/api/v1/sessions/{sid}/export",
                    json={
                        "batch_id": bid,
                        "format": "zip",
                        "item_format": "jpeg",
                        "quality_tier": "balanced",
                    },
                )
                zip_s = time.perf_counter() - t_zip
                assert zip_exp.status_code == 201, zip_exp.text

                disk_peak = _dir_size_bytes(sess_dir)
                assert not _find_tmp_files(sess_dir)
                stage_cur_rss, proc_peak_at_stage, _ = _read_process_rss_bytes()
                stage_py_cur, stage_py_peak = tracemalloc.get_traced_memory()
                assert stage_cur_rss is not None and proc_peak_at_stage is not None

                # Delete session & verify temp disk returns to 0 bytes.
                del_resp = client.delete(f"/api/v1/sessions/{sid}")
                assert del_resp.status_code == 200, del_resp.text
                disk_post = _dir_size_bytes(sess_dir)
                assert disk_post == 0, f"Expected 0 bytes post-delete, got {disk_post}"

                gc.collect()
                post_rss, post_proc_peak, _ = _read_process_rss_bytes()
                post_py_cur, cycle_py_peak = tracemalloc.get_traced_memory()
                assert post_rss is not None and post_proc_peak is not None

                cycle_metrics.append(
                    {
                        "cycle": cycle,
                        "elapsed_s": round(time.perf_counter() - t_cycle, 3),
                        "upload_s": round(up_s, 3),
                        "batch_scan_s": round(scan_s, 3),
                        "item_total_ms_max": round(max(item_timings), 2)
                        if item_timings
                        else None,
                        "pdf_export_s": round(pdf_s, 3),
                        "pdf_passed_120s_timeout": pdf_passed_timeout,
                        "pdf_size_bytes": pdf_bytes_len,
                        "zip_export_s": round(zip_s, 3),
                        "zip_size_bytes": zip_exp.json()["size_bytes"],
                        "disk_before_bytes": disk_before,
                        "disk_peak_bytes": disk_peak,
                        "disk_post_delete_bytes": disk_post,
                        "cycle_baseline_rss_bytes": cycle_base_rss,
                        "cycle_baseline_py_current_bytes": cycle_base_py_cur,
                        "stage_current_rss_bytes": stage_cur_rss,
                        "stage_py_current_bytes": stage_py_cur,
                        "stage_py_peak_bytes": stage_py_peak,
                        "cycle_py_peak_bytes": max(stage_py_peak, cycle_py_peak),
                        "post_delete_rss_bytes": post_rss,
                        "post_delete_py_current_bytes": post_py_cur,
                        "estimated_non_python_rss_bytes": post_rss - post_py_cur,
                        "process_lifetime_peak_rss_bytes": post_proc_peak,
                    }
                )
    finally:
        tracemalloc.stop()

    process_lifetime_peak = max(
        int(c["process_lifetime_peak_rss_bytes"])
        for c in cycle_metrics  # type: ignore[arg-type]
    )
    c1_post = int(cycle_metrics[0]["post_delete_rss_bytes"])  # type: ignore[arg-type]
    c2_post = int(cycle_metrics[1]["post_delete_rss_bytes"])  # type: ignore[arg-type]
    rss_growth = c2_post - c1_post

    _record_metrics(
        "scenario_13_suite_b_12mp_2_cycle",
        {
            "rss_status": rss_status,
            "idle_rss_bytes": idle_rss,
            "idle_py_current_bytes": idle_py_cur,
            "idle_estimated_non_python_rss_bytes": idle_rss - idle_py_cur,
            "native_estimate_note": (
                "Estimated as process WorkingSetSize minus tracemalloc current "
                "bytes; includes native C/OpenCV/Pillow heaps, shared libraries, "
                "and allocator retention — not a direct native-allocation probe."
            ),
            "process_lifetime_peak_rss_bytes": process_lifetime_peak,
            "process_peak_scope": (
                "entire_pytest_process_including_prior_tests"
                " (not an isolated Suite B-only peak)"
            ),
            "peak_limit_bytes": _ONE_POINT_FIVE_GB,
            "cycle2_minus_cycle1_post_delete_bytes": rss_growth,
            "leak_tolerance_bytes": _LEAK_TOLERANCE_BYTES,
            "cycles": cycle_metrics,
        },
    )

    assert process_lifetime_peak <= _ONE_POINT_FIVE_GB, (
        f"Process peak RSS {process_lifetime_peak} bytes exceeded "
        f"1.5 GiB ({_ONE_POINT_FIVE_GB})"
    )
    assert rss_growth <= _LEAK_TOLERANCE_BYTES, (
        f"Monotonic RSS growth {rss_growth} bytes exceeded +64 MiB tolerance"
    )
