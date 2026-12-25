"""Readiness capability probes with 6 distinct lifecycle states (F4-11, F4-12).

Covers SRS API-02, F173, NFR-10.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.config import Settings
from app.core.storage import probe_storage_writable
from app.models.schemas import (
    CapabilityState,
    CapabilityStatus,
    DeviceStatus,
    ReadinessResponse,
)


def _module_installed(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False


@dataclass(frozen=True)
class ReadinessProbes:
    """Injectable probe callables enabling deterministic unit/integration testing."""

    check_storage: Callable[[], bool] | None = None
    check_classical_cv: Callable[[], CapabilityStatus] | None = None
    check_cpu: Callable[[], CapabilityStatus] | None = None
    check_dl: Callable[[], CapabilityStatus] | None = None
    check_cuda: Callable[[], CapabilityStatus] | None = None
    check_ocr: Callable[[], CapabilityStatus] | None = None


def _run_probe_safely(
    fn: Callable[[], CapabilityStatus],
    *,
    mandatory: bool,
) -> CapabilityStatus:
    """Isolate probe exceptions without leaking paths, tracebacks, or secrets."""
    try:
        return fn()
    except Exception:
        return CapabilityStatus(
            available=False,
            mandatory=mandatory,
            state=CapabilityState.FAILED,
            reason="probe_error",
        )


def _default_classical_cv_probe() -> CapabilityStatus:
    """Distinguish unavailable, failed, importable, and operational for Classical CV."""
    required = ("cv2", "numpy", "PIL")
    missing = [name for name in required if not _module_installed(name)]
    if missing:
        return CapabilityStatus(
            available=False,
            mandatory=True,
            state=CapabilityState.UNAVAILABLE,
            reason=f"missing:{','.join(missing)}",
        )

    modules: dict[str, object] = {}
    for name in required:
        try:
            modules[name] = importlib.import_module(name)
        except Exception:
            return CapabilityStatus(
                available=False,
                mandatory=True,
                state=CapabilityState.FAILED,
                reason=f"import_failed:{name}",
            )

    # Minimal in-memory functionality check confirming operational readiness.
    try:
        np_mod = modules["numpy"]
        cv2_mod = modules["cv2"]
        arr = np_mod.zeros((4, 4), dtype=np_mod.uint8)  # type: ignore[attr-defined]
        out = cv2_mod.GaussianBlur(arr, (3, 3), 0)  # type: ignore[attr-defined]
        if tuple(out.shape) != (4, 4):
            return CapabilityStatus(
                available=False,
                mandatory=True,
                state=CapabilityState.IMPORTABLE,
                reason="sanity_check_mismatch",
            )
    except Exception:
        return CapabilityStatus(
            available=False,
            mandatory=True,
            state=CapabilityState.IMPORTABLE,
            reason="sanity_check_failed",
        )

    return CapabilityStatus(
        available=True,
        mandatory=True,
        state=CapabilityState.OPERATIONAL,
        reason=None,
    )


def _default_cpu_probe() -> CapabilityStatus:
    cores = os.cpu_count()
    if cores is None or cores < 1:
        return CapabilityStatus(
            available=False,
            mandatory=True,
            state=CapabilityState.UNAVAILABLE,
            reason="cpu_unavailable",
        )
    # Lightweight arithmetic sanity check.
    if sum(range(4)) != 6:
        return CapabilityStatus(
            available=False,
            mandatory=True,
            state=CapabilityState.FAILED,
            reason="cpu_check_failed",
        )
    return CapabilityStatus(
        available=True,
        mandatory=True,
        state=CapabilityState.OPERATIONAL,
        reason=None,
    )


def _default_dl_probe() -> CapabilityStatus:
    # Presence of torch alone never establishes model readiness.
    if not _module_installed("torch"):
        return CapabilityStatus(
            available=False,
            mandatory=False,
            state=CapabilityState.UNAVAILABLE,
            reason="not_installed",
        )
    return CapabilityStatus(
        available=False,
        mandatory=False,
        state=CapabilityState.INSTALLED,
        reason="model_not_verified",
    )


def _default_cuda_probe() -> CapabilityStatus:
    # Never initialize CUDA drivers during a readiness probe.
    if not _module_installed("torch"):
        return CapabilityStatus(
            available=False,
            mandatory=False,
            state=CapabilityState.UNAVAILABLE,
            reason="not_installed",
        )
    return CapabilityStatus(
        available=False,
        mandatory=False,
        state=CapabilityState.UNINITIALIZED,
        reason="lazy_uninitialized",
    )


def _default_ocr_probe() -> CapabilityStatus:
    # PATH presence alone never establishes working OCR execution.
    if shutil.which("tesseract") is None:
        return CapabilityStatus(
            available=False,
            mandatory=False,
            state=CapabilityState.UNAVAILABLE,
            reason="not_installed",
        )
    return CapabilityStatus(
        available=False,
        mandatory=False,
        state=CapabilityState.INSTALLED,
        reason="execution_not_verified",
    )


def evaluate_readiness(
    settings: Settings,
    *,
    storage_root: Path | None = None,
    probes: ReadinessProbes | None = None,
) -> ReadinessResponse:
    """Evaluate mandatory core and optional capability readiness safely."""
    active_probes = probes or ReadinessProbes()
    target_root = storage_root or settings.temp_storage_root

    try:
        storage_ok = bool(
            active_probes.check_storage()
            if active_probes.check_storage is not None
            else probe_storage_writable(
                target_root,
                enforce_windows_acl=settings.enforce_windows_acl,
            )
        )
    except Exception:
        storage_ok = False

    classical_cv = _run_probe_safely(
        active_probes.check_classical_cv or _default_classical_cv_probe,
        mandatory=True,
    )
    cpu = _run_probe_safely(
        active_probes.check_cpu or _default_cpu_probe,
        mandatory=True,
    )
    dl = _run_probe_safely(
        active_probes.check_dl or _default_dl_probe,
        mandatory=False,
    )
    cuda = _run_probe_safely(
        active_probes.check_cuda or _default_cuda_probe,
        mandatory=False,
    )
    ocr = _run_probe_safely(
        active_probes.check_ocr or _default_ocr_probe,
        mandatory=False,
    )

    storage_check = storage_ok
    classical_cv_ok = (
        classical_cv.available and classical_cv.state == CapabilityState.OPERATIONAL
    )
    cpu_ok = cpu.available and cpu.state == CapabilityState.OPERATIONAL

    checks = {
        "storage": storage_check,
        "classical_cv": classical_cv_ok,
        "cpu": cpu_ok,
    }
    ready = all(checks.values())

    return ReadinessResponse(
        ready=ready,
        status="ready" if ready else "not_ready",
        storage_ok=storage_ok,
        engines={
            "classical_cv": classical_cv,
            "deep_learning": dl,
            "ocr": ocr,
        },
        devices=DeviceStatus(cpu=cpu, cuda=cuda),
        ocr_available=(ocr.available and ocr.state == CapabilityState.OPERATIONAL),
        external_ai_enabled=settings.allow_external_ai_services,
        checks=checks,
    )
