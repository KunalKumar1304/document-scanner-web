"""Comprehensive tests for subprocess security & bounded I/O (F4-01, F4-02, F4-10)."""

from __future__ import annotations

import asyncio
import os
import sys
import time
import venv
from collections.abc import Sequence
from pathlib import Path

import pytest

from app.core.errors import (
    BadRequestError,
    GatewayTimeoutError,
    OutputLimitExceededError,
    ServiceUnavailableError,
)
from app.core.subprocess_runner import (
    ALLOWED_EXTRA_ENV_KEYS,
    ExecutableSpec,
    build_minimal_env,
    get_default_executable_registry,
    run_safe_subprocess,
    run_safe_subprocess_async,
    validate_positional_arg,
    validate_safe_arg_token,
)


def _python_registry(
    *,
    exe_path: Path | None = None,
    allowed_env_keys: frozenset[str] = ALLOWED_EXTRA_ENV_KEYS,
    allow_c_flag: bool = True,
) -> dict[Path, ExecutableSpec]:
    resolved = (exe_path or Path(sys.executable)).resolve(strict=True)

    def _validate(args: Sequence[str]) -> list[str]:
        items = [str(a) for a in args]
        if allow_c_flag and items and items[0] == "-c":
            return items
        if not items or items[0].startswith("-"):
            raise BadRequestError(
                message="Disallowed option for test executable.",
                code="disallowed_subprocess_args",
            )
        return items

    return {
        resolved: ExecutableSpec(
            name="python-test",
            canonical_path=resolved,
            arg_validator=_validate,
            allowed_env_keys=allowed_env_keys,
        )
    }


def test_normal_output_and_nonzero_exit_code() -> None:
    reg = _python_registry()
    ok = run_safe_subprocess(
        sys.executable,
        ["-c", "import sys; print('hello'); print('warn', file=sys.stderr)"],
        timeout_seconds=5.0,
        allowed_executables=reg,
    )
    assert ok.returncode == 0
    assert b"hello" in ok.stdout
    assert b"warn" in ok.stderr

    nz = run_safe_subprocess(
        sys.executable,
        ["-c", "import sys; sys.exit(7)"],
        timeout_seconds=5.0,
        allowed_executables=reg,
    )
    assert nz.returncode == 7


def test_large_stdout_stderr_and_simultaneous_within_limit() -> None:
    reg = _python_registry()
    # Both stdout and stderr emit > 64KB simultaneously without deadlock
    res = run_safe_subprocess(
        sys.executable,
        [
            "-c",
            (
                "import sys; "
                "sys.stdout.write('A' * 70000); sys.stdout.flush(); "
                "sys.stderr.write('B' * 70000); sys.stderr.flush()"
            ),
        ],
        timeout_seconds=10.0,
        max_output_bytes=200_000,
        allowed_executables=reg,
    )
    assert res.returncode == 0
    assert len(res.stdout) == 70_000
    assert len(res.stderr) == 70_000


def test_output_limit_terminates_and_returns_502_distinct_from_timeout() -> None:
    reg = _python_registry()
    with pytest.raises(OutputLimitExceededError) as exc_out:
        run_safe_subprocess(
            sys.executable,
            [
                "-c",
                (
                    "import sys\nwhile True:\n"
                    " sys.stdout.write('X' * 32768); sys.stdout.flush()"
                ),
            ],
            timeout_seconds=10.0,
            max_output_bytes=64 * 1024,
            allowed_executables=reg,
        )
    assert exc_out.value.status_code == 502
    assert exc_out.value.code == "subprocess_output_limit_exceeded"

    # Large stderr alone triggers output limit too
    with pytest.raises(OutputLimitExceededError):
        run_safe_subprocess(
            sys.executable,
            [
                "-c",
                (
                    "import sys\nwhile True:\n"
                    " sys.stderr.write('E' * 32768); sys.stderr.flush()"
                ),
            ],
            timeout_seconds=10.0,
            max_output_bytes=64 * 1024,
            allowed_executables=reg,
        )


def test_timeout_terminates_child_and_returns_504() -> None:
    reg = _python_registry()
    with pytest.raises(GatewayTimeoutError) as exc:
        run_safe_subprocess(
            sys.executable,
            ["-c", "import time; time.sleep(10)"],
            timeout_seconds=0.3,
            allowed_executables=reg,
        )
    assert exc.value.status_code == 504
    assert exc.value.code == "subprocess_timeout"


def test_async_subprocess_wrapper_and_stdin() -> None:
    reg = _python_registry()

    async def scenario() -> None:
        res = await run_safe_subprocess_async(
            sys.executable,
            ["-c", "import sys; data = sys.stdin.read(); print('ECHO:' + data)"],
            timeout_seconds=5.0,
            stdin_bytes=b"payload-123",
            allowed_executables=reg,
        )
        assert res.returncode == 0
        assert b"ECHO:payload-123" in res.stdout

    asyncio.run(scenario())


def test_executable_allowlist_and_argument_validation(tmp_path: Path) -> None:
    empty_reg: dict[Path, ExecutableSpec] = {}
    # Unapproved executable rejected
    with pytest.raises(BadRequestError) as exc:
        run_safe_subprocess(
            sys.executable,
            ["-c", "print(1)"],
            timeout_seconds=5.0,
            allowed_executables=empty_reg,
        )
    assert exc.value.code == "disallowed_executable"

    # Relative path rejected
    with pytest.raises(BadRequestError):
        run_safe_subprocess(
            "python.exe",
            ["-c", "print(1)"],
            timeout_seconds=5.0,
            allowed_executables=_python_registry(),
        )

    # Traversal rejected
    with pytest.raises(BadRequestError):
        run_safe_subprocess(
            str(tmp_path / ".." / "python.exe"),
            ["-c", "print(1)"],
            timeout_seconds=5.0,
            allowed_executables=_python_registry(),
        )

    # Null byte in executable or arg rejected
    with pytest.raises(BadRequestError):
        run_safe_subprocess(
            sys.executable + "\x00evil",
            ["-c", "print(1)"],
            timeout_seconds=5.0,
            allowed_executables=_python_registry(),
        )
    with pytest.raises(BadRequestError):
        run_safe_subprocess(
            sys.executable,
            ["-c", "print(1)\x00bad"],
            timeout_seconds=5.0,
            allowed_executables=_python_registry(),
        )

    # Unexpected option rejected by executable-specific validator
    strict_reg = _python_registry(allow_c_flag=False)
    with pytest.raises(BadRequestError) as opt_exc:
        run_safe_subprocess(
            sys.executable,
            ["--unexpected-flag"],
            timeout_seconds=5.0,
            allowed_executables=strict_reg,
        )
    assert opt_exc.value.code == "disallowed_subprocess_args"

    # Invalid working directory rejected
    with pytest.raises(BadRequestError):
        run_safe_subprocess(
            sys.executable,
            ["-c", "print(1)"],
            timeout_seconds=5.0,
            cwd=tmp_path / "does_not_exist",
            allowed_executables=_python_registry(),
        )

    # Positional arg and token validators
    assert validate_positional_arg("input.png", label="file") == "input.png"
    with pytest.raises(BadRequestError):
        validate_positional_arg("-rf", label="file")
    assert validate_safe_arg_token("eng+hin", label="lang") == "eng+hin"
    with pytest.raises(BadRequestError):
        validate_safe_arg_token("eng;rm -rf /", label="lang")


def test_executable_path_with_spaces(tmp_path: Path) -> None:
    # Verify an executable whose resolved path genuinely contains spaces.
    exe_with_spaces = Path(sys.executable).resolve(strict=True)

    if " " not in str(exe_with_spaces):
        # Create a complete virtual environment in a space-containing
        # directory instead of copying python.exe without its configuration.
        space_dir = tmp_path / "dir with spaces"
        test_venv = space_dir / "test-venv"

        venv.EnvBuilder(with_pip=False).create(test_venv)

        if os.name == "nt":
            exe_with_spaces = test_venv / "Scripts" / "python.exe"
        else:
            exe_with_spaces = test_venv / "bin" / "python"

        exe_with_spaces = exe_with_spaces.resolve(strict=True)

    reg = _python_registry(exe_path=exe_with_spaces)
    res = run_safe_subprocess(
        exe_with_spaces,
        ["-c", "print('spaces-ok')"],
        timeout_seconds=5.0,
        allowed_executables=reg,
    )

    assert res.returncode == 0
    assert res.stdout.strip() == b"spaces-ok"


def test_startup_failure_returns_service_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.name == "nt":
        from app.core.subprocess_runner import _get_win32_kernel32

        real_k32 = _get_win32_kernel32()

        class _FailCreateProcess:
            def __getattr__(self, name: str) -> object:
                if name == "CreateProcessW":
                    return lambda *a, **kw: 0
                return getattr(real_k32, name)

        monkeypatch.setattr(
            "app.core.subprocess_runner._get_win32_kernel32",
            lambda: _FailCreateProcess(),
        )
    else:

        def _fail_popen(*args: object, **kwargs: object) -> None:
            raise OSError("cannot launch binary")

        monkeypatch.setattr("app.core.subprocess_runner.subprocess.Popen", _fail_popen)

    with pytest.raises(ServiceUnavailableError) as exc:
        run_safe_subprocess(
            sys.executable,
            ["-c", "print(1)"],
            timeout_seconds=5.0,
            allowed_executables=_python_registry(),
        )
    assert exc.value.code == "subprocess_start_failed"


def _pid_alive_windows(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFO
    if not handle:
        return False
    try:
        code = ctypes.c_ulong(0)
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return bool(ok and code.value == 259)  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


@pytest.mark.skipif(os.name != "nt", reason="Windows-only Job Object tree termination")
def test_windows_grandchild_timeout_and_output_limit_killed(tmp_path: Path) -> None:
    reg = _python_registry()
    pid_file = tmp_path / "grandchild.pid"
    child_code = (
        "import subprocess, sys, time; "
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        f"open({str(pid_file)!r}, 'w').write(str(p.pid)); "
        "time.sleep(30)"
    )
    t0 = time.monotonic()
    with pytest.raises(GatewayTimeoutError):
        run_safe_subprocess(
            sys.executable,
            ["-c", child_code],
            timeout_seconds=0.8,
            allowed_executables=reg,
        )
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0
    if pid_file.exists():
        gc_pid = int(pid_file.read_text().strip())
        time.sleep(0.1)
        assert not _pid_alive_windows(gc_pid)

    # Grandchild flooding stdout must trigger 502 and terminate entire tree promptly
    flood_pid_file = tmp_path / "flood_gc.pid"
    flood_code = (
        "import subprocess, sys, time; "
        "gc = \"import sys\\nwhile True:\\n sys.stdout.write('Z'*32768); "
        'sys.stdout.flush()"; '
        "p = subprocess.Popen([sys.executable, '-c', gc]); "
        f"open({str(flood_pid_file)!r}, 'w').write(str(p.pid)); "
        "time.sleep(30)"
    )
    t1 = time.monotonic()
    with pytest.raises(OutputLimitExceededError) as exc_out:
        run_safe_subprocess(
            sys.executable,
            ["-c", flood_code],
            timeout_seconds=10.0,
            max_output_bytes=64 * 1024,
            allowed_executables=reg,
        )
    elapsed_out = time.monotonic() - t1
    assert exc_out.value.status_code == 502
    assert elapsed_out < 3.0
    if flood_pid_file.exists():
        gc_pid2 = int(flood_pid_file.read_text().strip())
        time.sleep(0.1)
        assert not _pid_alive_windows(gc_pid2)


@pytest.mark.skipif(os.name != "nt", reason="Windows-only Job Object fault injection")
@pytest.mark.parametrize(
    "fail_step,expected_code",
    [
        ("CreateJobObjectW", "subprocess_start_failed"),
        ("SetInformationJobObject", "subprocess_start_failed"),
        ("AssignProcessToJobObject", "subprocess_job_assign_failed"),
        ("ResumeThread", "subprocess_resume_failed"),
    ],
)
def test_windows_job_object_fault_injection_fails_closed(
    fail_step: str, expected_code: str
) -> None:
    from app.core.subprocess_runner import (
        _DWORD_ERROR,
        _get_win32_kernel32,
        _spawn_windows_contained_process,
    )

    real_k32 = _get_win32_kernel32()
    events: list[str] = []

    class _FaultyK32:
        def CreateJobObjectW(self, *args: object) -> object:
            events.append("CreateJobObjectW")
            if fail_step == "CreateJobObjectW":
                return 0
            return real_k32.CreateJobObjectW(*args)

        def SetInformationJobObject(self, *args: object) -> object:
            events.append("SetInformationJobObject")
            if fail_step == "SetInformationJobObject":
                return 0
            return real_k32.SetInformationJobObject(*args)

        def AssignProcessToJobObject(self, *args: object) -> object:
            events.append("AssignProcessToJobObject")
            if fail_step == "AssignProcessToJobObject":
                return 0
            return real_k32.AssignProcessToJobObject(*args)

        def ResumeThread(self, *args: object) -> object:
            events.append("ResumeThread")
            if fail_step == "ResumeThread":
                return _DWORD_ERROR
            return real_k32.ResumeThread(*args)

        def TerminateProcess(self, *args: object) -> object:
            events.append("TerminateProcess")
            return real_k32.TerminateProcess(*args)

        def CloseHandle(self, *args: object) -> object:
            events.append("CloseHandle")
            return real_k32.CloseHandle(*args)

        def __getattr__(self, name: str) -> object:
            return getattr(real_k32, name)

    with pytest.raises(ServiceUnavailableError) as exc:
        _spawn_windows_contained_process(
            Path(sys.executable).resolve(strict=True),
            ["-c", "print('should-not-run')"],
            cwd=None,
            env={"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows")},
            use_stdin_pipe=False,
            kernel32=_FaultyK32(),
        )
    assert exc.value.code == expected_code
    if fail_step == "AssignProcessToJobObject":
        assert "TerminateProcess" in events
        assert "ResumeThread" not in events
    if fail_step == "ResumeThread":
        assert "TerminateProcess" in events
    if fail_step != "CreateJobObjectW":
        assert "CloseHandle" in events


def test_windows_simultaneous_timeout_and_overflow_race() -> None:
    reg = _python_registry()
    with pytest.raises((OutputLimitExceededError, GatewayTimeoutError)):
        run_safe_subprocess(
            sys.executable,
            [
                "-c",
                (
                    "import sys, time\n"
                    "for _ in range(1000):\n"
                    " sys.stdout.write('R' * 16384); sys.stdout.flush(); "
                    "time.sleep(0.01)"
                ),
            ],
            timeout_seconds=0.08,
            max_output_bytes=32 * 1024,
            allowed_executables=reg,
        )


def test_icacls_remove_arg_validation() -> None:
    from app.core.subprocess_runner import _validate_icacls_args

    target = str(Path("C:/Temp/sample") if os.name == "nt" else Path("/tmp/sample"))
    assert _validate_icacls_args(
        [target, "/remove:g", "*S-1-5-32-545", "/remove:d", "*S-1-5-32-546"]
    ) == [target, "/remove:g", "*S-1-5-32-545", "/remove:d", "*S-1-5-32-546"]
    with pytest.raises(BadRequestError):
        _validate_icacls_args([target, "/remove:g", "Everyone"])
    with pytest.raises(BadRequestError):
        _validate_icacls_args([target, "/remove:d", "*not-a-sid"])
    with pytest.raises(BadRequestError):
        _validate_icacls_args([target, "/remove:g"])


def test_env_override_allowlist_and_secret_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCANNER_OPERATOR_TOKENS", "super-secret-value")
    env = build_minimal_env({"OMP_THREAD_LIMIT": "2"})
    assert env["OMP_THREAD_LIMIT"] == "2"
    assert "SCANNER_OPERATOR_TOKENS" not in env

    # Disallowed overrides rejected
    for bad_key in ("LD_PRELOAD", "SCANNER_OPERATOR_TOKENS", "PATH", "CUSTOM_SECRET"):
        with pytest.raises(BadRequestError) as exc:
            build_minimal_env({bad_key: "evil"})
        assert exc.value.code == "disallowed_env_var"

    # Invalid numeric thread limit rejected
    with pytest.raises(BadRequestError):
        build_minimal_env({"OMP_THREAD_LIMIT": "not-a-number"})

    # Confirm default production registry contains NO hypothetical OCR binary
    default_names = {spec.name for spec in get_default_executable_registry().values()}
    assert "tesseract" not in default_names
    assert "tesseract.exe" not in default_names
