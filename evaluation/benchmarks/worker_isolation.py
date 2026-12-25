"""D3 killable worker-process timeout isolation, timing instrumentation, and env capture.

Thread/future timeouts alone are disallowed by D3 because they cannot reliably stop
running native/OpenCV calls. This module enforces timeouts via killable spawned
child processes (`multiprocessing.get_context("spawn")`).
"""

from __future__ import annotations

import math
import multiprocessing
import os
import platform
import statistics
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable

from evaluation.contracts import (
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
    RuntimeEnvironment,
)

DEFAULT_TIMEOUT_SECONDS: float = 10.0
DEFAULT_WARMUP_RUNS: int = 3
DEFAULT_MEASUREMENT_REPETITIONS: int = 5


@dataclass(frozen=True)
class WorkerExecutionResult:
    """Result from executing one callable in an isolated killable worker process."""

    succeeded: bool
    timed_out: bool
    value: Any = None
    elapsed_ms: float = 0.0
    worker_pid: int | None = None
    error: EvaluationError | None = None


@dataclass(frozen=True)
class TimingSummary:
    """High-resolution `time.perf_counter()` summary excluding warm-up runs."""

    warmup_runs: int
    measurement_repetitions: int
    samples_ms: tuple[float, ...]
    mean_ms: float
    median_ms: float
    min_ms: float
    max_ms: float
    p05_ms: float
    p95_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "warmup_runs": self.warmup_runs,
            "measurement_repetitions": self.measurement_repetitions,
            "samples_ms": list(self.samples_ms),
            "mean_ms": self.mean_ms,
            "median_ms": self.median_ms,
            "min_ms": self.min_ms,
            "max_ms": self.max_ms,
            "p05_ms": self.p05_ms,
            "p95_ms": self.p95_ms,
        }


def _spawn_worker_target(
    fn: Callable[[Any], Any],
    payload: Any,
    result_queue: Any,
) -> None:
    """Top-level picklable entry point for Windows-compatible spawned workers."""
    t0 = time.perf_counter()
    try:
        out = fn(payload)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        result_queue.put(("ok", out, elapsed_ms, None))
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        result_queue.put(("err", None, elapsed_ms, f"{type(exc).__name__}: {exc}"))


def run_in_killable_worker(
    fn: Callable[[Any], Any],
    payload: Any,
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    grace_seconds: float = 1.0,
) -> WorkerExecutionResult:
    """Execute `fn(payload)` in a fresh killable child process with hard timeout.

    `fn` must be a top-level picklable callable (required by Windows `spawn` context).
    On timeout, the process is terminated (and force-killed if still alive) and joined
    so zero orphaned worker processes remain.
    """
    if isinstance(timeout_seconds, bool) or timeout_seconds <= 0.0:
        raise ValueError(f"timeout_seconds must be > 0, got {timeout_seconds!r}.")

    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue(maxsize=1)
    proc = ctx.Process(target=_spawn_worker_target, args=(fn, payload, q))
    t_wall_start = time.perf_counter()
    proc.start()
    pid = proc.pid
    proc.join(timeout=timeout_seconds)

    if proc.is_alive():
        proc.terminate()
        proc.join(timeout=grace_seconds)
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=grace_seconds)
        wall_ms = (time.perf_counter() - t_wall_start) * 1000.0
        q.close()
        return WorkerExecutionResult(
            succeeded=False,
            timed_out=True,
            elapsed_ms=wall_ms,
            worker_pid=pid,
            error=EvaluationError(
                category=ErrorCategory.TIMEOUT,
                code="WORKER_TIMEOUT",
                message=f"Worker PID {pid} exceeded timeout budget of {timeout_seconds:.3f}s and was terminated.",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"timeout_seconds": float(timeout_seconds), "worker_pid": pid},
            ),
        )

    wall_ms = (time.perf_counter() - t_wall_start) * 1000.0
    if not q.empty():
        status, value, worker_ms, err_msg = q.get_nowait()
        q.close()
        if status == "ok":
            return WorkerExecutionResult(
                succeeded=True,
                timed_out=False,
                value=value,
                elapsed_ms=float(worker_ms),
                worker_pid=pid,
            )
        return WorkerExecutionResult(
            succeeded=False,
            timed_out=False,
            elapsed_ms=float(worker_ms),
            worker_pid=pid,
            error=EvaluationError(
                category=ErrorCategory.PIPELINE_EXECUTION,
                code="WORKER_EXCEPTION",
                message=f"Worker raised exception: {err_msg}",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"worker_pid": pid},
            ),
        )

    q.close()
    return WorkerExecutionResult(
        succeeded=False,
        timed_out=False,
        elapsed_ms=wall_ms,
        worker_pid=pid,
        error=EvaluationError(
            category=ErrorCategory.PIPELINE_EXECUTION,
            code="WORKER_EXITED_WITHOUT_RESULT",
            message=f"Worker PID {pid} exited with code {proc.exitcode} without returning a result.",
            recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
            context={"worker_pid": pid, "exitcode": proc.exitcode},
        ),
    )


def _pct(sorted_vals: list[float], p: float) -> float:
    n = len(sorted_vals)
    idx = (n - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def measure_with_warmups(
    fn: Callable[[], Any],
    *,
    warmup_runs: int = DEFAULT_WARMUP_RUNS,
    measurement_repetitions: int = DEFAULT_MEASUREMENT_REPETITIONS,
) -> TimingSummary:
    """Measure execution latency using `time.perf_counter()` excluding warm-ups."""
    if isinstance(warmup_runs, bool) or warmup_runs < DEFAULT_WARMUP_RUNS:
        raise ValueError(
            f"D3 requires at least {DEFAULT_WARMUP_RUNS} warm-up runs, got {warmup_runs!r}."
        )
    if isinstance(measurement_repetitions, bool) or measurement_repetitions < 1:
        raise ValueError(
            f"measurement_repetitions must be >= 1, got {measurement_repetitions!r}."
        )

    for _ in range(warmup_runs):
        fn()

    samples_ms: list[float] = []
    for _ in range(measurement_repetitions):
        t0 = time.perf_counter()
        fn()
        samples_ms.append((time.perf_counter() - t0) * 1000.0)

    s = sorted(samples_ms)
    return TimingSummary(
        warmup_runs=warmup_runs,
        measurement_repetitions=measurement_repetitions,
        samples_ms=tuple(samples_ms),
        mean_ms=statistics.fmean(s),
        median_ms=_pct(s, 0.50),
        min_ms=s[0],
        max_ms=s[-1],
        p05_ms=_pct(s, 0.05),
        p95_ms=_pct(s, 0.95),
    )


def _dist_version(dist_names: tuple[str, ...]) -> str | None:
    """Read installed distribution version without importing the library module."""
    from importlib import metadata as importlib_metadata

    for name in dist_names:
        try:
            return str(importlib_metadata.version(name))
        except importlib_metadata.PackageNotFoundError:
            continue
        except Exception:
            continue
    return None


def capture_runtime_environment(*, probe_cuda: bool = False) -> RuntimeEnvironment:
    """Capture current CPU/software runtime metadata without importing PyTorch by default.

    Uses `importlib.metadata` for package versions. Only imports `torch` when
    `probe_cuda=True` is explicitly requested (or if `torch` is already imported).
    """
    cv_ver = _dist_version(("opencv-python", "opencv-contrib-python", "opencv-python-headless"))
    np_ver = _dist_version(("numpy",))
    pil_ver = _dist_version(("Pillow", "pillow"))

    cv_threads: int | None = None
    cv_opt: bool | None = None
    cv_mod = sys.modules.get("cv2")
    if cv_mod is not None:
        try:
            cv_ver = cv_ver or str(cv_mod.__version__)
            cv_threads = int(cv_mod.getNumThreads())
            cv_opt = bool(cv_mod.useOptimized())
        except Exception:
            pass

    cuda_avail = False
    if probe_cuda or "torch" in sys.modules:
        try:
            torch_mod = sys.modules.get("torch")
            if torch_mod is None and probe_cuda:
                import torch as torch_mod  # type: ignore[import-not-found]
            if torch_mod is not None:
                cuda_avail = bool(torch_mod.cuda.is_available())
        except Exception:
            cuda_avail = False

    return RuntimeEnvironment(
        python_version=sys.version.split()[0],
        os_platform=platform.platform(),
        cpu_model=platform.processor() or "unknown",
        cpu_core_count=os.cpu_count() or 1,
        cuda_available=cuda_avail,
        opencv_version=cv_ver,
        numpy_version=np_ver,
        pillow_version=pil_ver,
        opencv_threads=cv_threads,
        opencv_optimized=cv_opt,
    )
