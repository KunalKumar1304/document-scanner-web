"""Safe subprocess execution with allowlists, env filtering & bounded I/O.

Covers SRS SEC-06, SEC-07, SEC-08, F4-01, F4-02, F4-10.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.errors import (
    BadRequestError,
    GatewayTimeoutError,
    OutputLimitExceededError,
    ServiceUnavailableError,
)

logger = logging.getLogger("app.subprocess")

_TOKEN_ALLOWLIST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_+\-]{0,31}$")
_THREAD_LIMIT_RE = re.compile(r"^[1-9][0-9]{0,3}$")
_SID_RE = re.compile(r"^S-1-[0-9]+(?:-[0-9]+)+$")
_ICACLS_GRANT_RE = re.compile(r"^\*(S-1-[0-9]+(?:-[0-9]+)+):(?:\(OI\)\(CI\))?F$")
_ICACLS_REMOVE_RE = re.compile(r"^\*(S-1-[0-9]+(?:-[0-9]+)+)$")

# Win32 Job Object and suspended process-creation constants (F4-01).
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_CREATE_SUSPENDED = 0x00000004
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_NO_WINDOW = 0x08000000
_STARTF_USESTDHANDLES = 0x00000100
_HANDLE_FLAG_INHERIT = 0x00000001
_WAIT_OBJECT_0 = 0x00000000
_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_NORMAL = 0x00000080
_DWORD_ERROR = 0xFFFFFFFF

_SAFE_ENV_KEYS: tuple[str, ...] = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
)

# Strictly approved optional environment override keys (F4-10).
# Future OCR integrations may pass TESSDATA_PREFIX / OMP_THREAD_LIMIT, etc.
# Application secrets (SCANNER_*, tokens, PATH) are never permitted.
ALLOWED_EXTRA_ENV_KEYS: frozenset[str] = frozenset(
    {
        "TESSDATA_PREFIX",
        "OMP_THREAD_LIMIT",
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "LC_NUMERIC",
    }
)
_NUMERIC_ENV_KEYS: frozenset[str] = frozenset(
    {"OMP_THREAD_LIMIT", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"}
)
_READ_CHUNK_BYTES = 16 * 1024
_MAX_ENV_VALUE_LEN = 512


@dataclass(frozen=True)
class SubprocessResult:
    """Result of a safely executed bounded subprocess."""

    returncode: int
    stdout: bytes
    stderr: bytes


@dataclass(frozen=True)
class ExecutableSpec:
    """Approved executable and its per-executable argument contract (F4-02)."""

    name: str
    canonical_path: Path
    arg_validator: Callable[[Sequence[str]], list[str]]
    allowed_env_keys: frozenset[str] = field(
        default_factory=lambda: ALLOWED_EXTRA_ENV_KEYS
    )
    require_cwd_exists: bool = True


def validate_safe_arg_token(token: str, *, label: str = "argument") -> str:
    """Allow only strict alphanumeric/safe punctuation tokens (e.g., lang codes)."""
    if not token or not _TOKEN_ALLOWLIST_RE.match(token):
        raise BadRequestError(
            message=f"Invalid {label} value.",
            code="invalid_subprocess_arg",
        )
    return token


def validate_positional_arg(value: str, *, label: str = "argument") -> str:
    """Validate a positional argument rejecting null bytes and option injection."""
    if not value or "\x00" in value or "\r" in value or "\n" in value:
        raise BadRequestError(
            message=f"Invalid {label} value.",
            code="invalid_subprocess_arg",
        )
    if value.startswith("-"):
        raise BadRequestError(
            message=f"Positional {label} must not start with an option prefix.",
            code="invalid_subprocess_arg",
        )
    return value


def _validate_whoami_args(args: Sequence[str]) -> list[str]:
    expected = ["/user", "/fo", "csv", "/nh"]
    actual = [str(item) for item in args]
    if actual != expected:
        raise BadRequestError(
            message="Disallowed arguments for whoami executable.",
            code="disallowed_subprocess_args",
        )
    return actual


def _validate_icacls_args(args: Sequence[str]) -> list[str]:
    actual = [str(item) for item in args]
    if not actual:
        raise BadRequestError(
            message="icacls requires a target path argument.",
            code="disallowed_subprocess_args",
        )
    target = actual[0]
    if (
        not target
        or "\x00" in target
        or "\r" in target
        or "\n" in target
        or target.startswith("-")
        or target.startswith("/")
    ):
        raise BadRequestError(
            message="Invalid target path argument for icacls.",
            code="invalid_subprocess_arg",
        )
    target_path = Path(target)
    if not target_path.is_absolute() or ".." in target_path.parts:
        raise BadRequestError(
            message="icacls target path must be absolute without traversal.",
            code="invalid_subprocess_arg",
        )

    rest = actual[1:]
    if not rest:
        return [target]
    if rest == ["/reset"]:
        return [target, "/reset"]
    if rest[0] == "/inheritance:r":
        idx = 1
        while idx < len(rest):
            flag = rest[idx]
            if flag == "/grant:r" and idx + 1 < len(rest):
                grant_spec = rest[idx + 1]
                match = _ICACLS_GRANT_RE.match(grant_spec)
                if match is None or _SID_RE.match(match.group(1)) is None:
                    raise BadRequestError(
                        message="Disallowed SID grant specification for icacls.",
                        code="disallowed_subprocess_args",
                    )
                idx += 2
            else:
                raise BadRequestError(
                    message="Disallowed flag for icacls.",
                    code="disallowed_subprocess_args",
                )
        return actual

    if rest[0] in ("/remove:g", "/remove:d"):
        idx = 0
        while idx < len(rest):
            flag = rest[idx]
            if flag in ("/remove:g", "/remove:d") and idx + 1 < len(rest):
                remove_spec = rest[idx + 1]
                match = _ICACLS_REMOVE_RE.match(remove_spec)
                if match is None or _SID_RE.match(match.group(1)) is None:
                    raise BadRequestError(
                        message="Disallowed SID removal specification for icacls.",
                        code="disallowed_subprocess_args",
                    )
                idx += 2
            else:
                raise BadRequestError(
                    message="Disallowed flag for icacls.",
                    code="disallowed_subprocess_args",
                )
        return actual

    raise BadRequestError(
        message="Disallowed icacls option sequence.",
        code="disallowed_subprocess_args",
    )


def get_default_executable_registry() -> dict[Path, ExecutableSpec]:
    """Return approved executable specs required by current project code only.

    OCR (tesseract) is intentionally omitted until OCR integration begins.
    """
    registry: dict[Path, ExecutableSpec] = {}
    if os.name == "nt":
        system_root = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
        for exe_name, validator in (
            ("whoami.exe", _validate_whoami_args),
            ("icacls.exe", _validate_icacls_args),
        ):
            candidate = system_root / "System32" / exe_name
            if candidate.is_file():
                resolved = candidate.resolve(strict=True)
                registry[resolved] = ExecutableSpec(
                    name=exe_name,
                    canonical_path=resolved,
                    arg_validator=validator,
                    allowed_env_keys=frozenset(),
                )
    return registry


def validate_executable(
    executable: str | Path,
    registry: Mapping[Path, ExecutableSpec],
) -> ExecutableSpec:
    """Resolve and verify an executable strictly against the approved registry."""
    raw = str(executable)
    if not raw or "\x00" in raw or "\r" in raw or "\n" in raw:
        raise BadRequestError(
            message="Invalid executable path.",
            code="invalid_executable",
        )
    candidate = Path(raw)
    if not candidate.is_absolute() or ".." in candidate.parts:
        raise BadRequestError(
            message="Executable path must be absolute without traversal.",
            code="disallowed_executable",
        )
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise ServiceUnavailableError(
            message="Approved executable could not be located.",
            code="executable_not_found",
        ) from exc

    spec = registry.get(resolved)
    if spec is None or not resolved.is_file():
        raise BadRequestError(
            message="Executable is not in the approved allowlist.",
            code="disallowed_executable",
        )
    return spec


def build_minimal_env(
    extra: Mapping[str, str] | None = None,
    *,
    allowed_extra_keys: frozenset[str] = ALLOWED_EXTRA_ENV_KEYS,
) -> dict[str, str]:
    """Build a minimal sanitized environment dictionary for child processes."""
    env = {key: os.environ[key] for key in _SAFE_ENV_KEYS if key in os.environ}
    if extra:
        for key, value in extra.items():
            if key not in allowed_extra_keys:
                raise BadRequestError(
                    message=f"Environment override '{key}' is not permitted.",
                    code="disallowed_env_var",
                )
            if (
                not isinstance(value, str)
                or "\x00" in value
                or "\r" in value
                or "\n" in value
                or len(value) > _MAX_ENV_VALUE_LEN
            ):
                raise BadRequestError(
                    message=f"Invalid value for environment override '{key}'.",
                    code="invalid_env_value",
                )
            if key in _NUMERIC_ENV_KEYS and not _THREAD_LIMIT_RE.match(value):
                raise BadRequestError(
                    message=f"Environment override '{key}' must be a positive integer.",
                    code="invalid_env_value",
                )
            env[key] = value
    return env


def _get_win32_kernel32() -> Any:
    """Return configured ctypes handle to kernel32.dll on Windows."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel32.ResumeThread.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CreatePipe.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.CreatePipe.restype = wintypes.BOOL
    kernel32.SetHandleInformation.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    kernel32.SetHandleInformation.restype = wintypes.BOOL
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    kernel32.CreateProcessW.restype = wintypes.BOOL
    return kernel32


def _build_windows_env_block(env: Mapping[str, str]) -> ctypes.Array[ctypes.c_char]:
    """Build a UTF-16LE double-NUL-terminated environment block for CreateProcessW."""
    if not env:
        raw = "\x00\x00".encode("utf-16-le")
    else:
        raw = ("".join(f"{k}={v}\x00" for k, v in env.items()) + "\x00").encode(
            "utf-16-le"
        )
    return ctypes.create_string_buffer(raw, len(raw))


def _safe_close_handle(kernel32: Any, handle: int | None) -> None:
    if handle is not None and handle not in (0, -1, 0xFFFFFFFFFFFFFFFF):
        try:
            kernel32.CloseHandle(handle)
        except Exception:
            pass


def _make_win32_job_structures() -> tuple[type, type, type, type, type]:
    from ctypes import wintypes

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", ctypes.c_void_p),
            ("bInheritHandle", wintypes.BOOL),
        ]

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    return (
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        SECURITY_ATTRIBUTES,
        STARTUPINFOW,
        PROCESS_INFORMATION,
        wintypes.DWORD,
    )


class _WindowsContainedProcess:
    """Single-owner handle manager for a Job-Object-contained Windows process."""

    def __init__(
        self,
        *,
        kernel32: Any,
        job_handle: int,
        process_handle: int,
        pid: int,
        stdin: Any,
        stdout: Any,
        stderr: Any,
    ) -> None:
        self._kernel32 = kernel32
        self._job_handle: int | None = job_handle
        self._process_handle: int | None = process_handle
        self.pid = pid
        self.stdin = stdin
        self.stdout = stdout
        self.stderr = stderr
        self.returncode: int | None = None
        self._state_lock = threading.Lock()
        self._terminated = False
        self._closing = False

    def poll(self) -> int | None:
        from ctypes import wintypes

        with self._state_lock:
            if self.returncode is not None:
                return self.returncode
            if self._closing or self._process_handle is None:
                return self.returncode
            wait_res = self._kernel32.WaitForSingleObject(self._process_handle, 0)
            if wait_res == _WAIT_OBJECT_0:
                code = wintypes.DWORD(0)
                if self._kernel32.GetExitCodeProcess(
                    self._process_handle, ctypes.byref(code)
                ):
                    self.returncode = int(code.value)
                else:
                    self.returncode = -1
            return self.returncode

    def terminate_tree(self, exit_code: int = 1) -> None:
        """Atomically terminate the entire Job Object at most once before close."""
        from ctypes import wintypes

        with self._state_lock:
            if self._closing or self._terminated or self.returncode is not None:
                return
            self._terminated = True
            if self._job_handle is not None:
                self._kernel32.TerminateJobObject(self._job_handle, exit_code)
            if self._process_handle is not None:
                self._kernel32.WaitForSingleObject(self._process_handle, 2000)
                code = wintypes.DWORD(exit_code)
                if self._kernel32.GetExitCodeProcess(
                    self._process_handle, ctypes.byref(code)
                ):
                    self.returncode = int(code.value)
                else:
                    self.returncode = exit_code

    def close_pipes(self) -> None:
        for attr in ("stdout", "stderr", "stdin"):
            pipe = getattr(self, attr)
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
                setattr(self, attr, None)

    def close(self) -> None:
        """Reliably close job and process handles exactly once."""
        self.close_pipes()
        with self._state_lock:
            self._closing = True
            job_h = self._job_handle
            proc_h = self._process_handle
            self._job_handle = None
            self._process_handle = None
        # Closing job handle with KILL_ON_JOB_CLOSE acts as backstop cleanup.
        _safe_close_handle(self._kernel32, job_h)
        _safe_close_handle(self._kernel32, proc_h)


def _spawn_windows_contained_process(
    executable: Path,
    args: Sequence[str],
    *,
    cwd: str | None,
    env: Mapping[str, str],
    use_stdin_pipe: bool,
    kernel32: Any | None = None,
) -> _WindowsContainedProcess:
    """Create a Windows subprocess contained in a Job Object BEFORE execution.

    Mandatory 7-step suspended-creation sequence (F4-01):
      1. CreateJobObjectW
      2. Configure JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
      3. CreateProcessW with CREATE_SUSPENDED
      4. AssignProcessToJobObject before resuming execution
      5. ResumeThread only after successful assignment
      6. TerminateJobObject on timeout/output overflow (on returned object)
      7. Close all process, thread, Job Object, and pipe handles reliably
    """
    import msvcrt
    from ctypes import wintypes

    k32 = kernel32 if kernel32 is not None else _get_win32_kernel32()
    ext_limit_cls, sec_attr_cls, startup_info_cls, proc_info_cls, _ = (
        _make_win32_job_structures()
    )

    job_handle: int | None = None
    proc_handle: int | None = None
    thread_handle: int | None = None
    raw_handles_to_close: list[int] = []
    parent_stdin_h: int | None = None
    parent_stdout_h: int | None = None
    parent_stderr_h: int | None = None
    child_stdin_h: int | None = None
    child_stdout_h: int | None = None
    child_stderr_h: int | None = None
    wrapped_stdin: Any = None
    wrapped_stdout: Any = None
    wrapped_stderr: Any = None

    def _cleanup_on_failure(*, terminate_suspended: bool) -> None:
        if terminate_suspended and proc_handle is not None:
            try:
                k32.TerminateProcess(proc_handle, 1)
                k32.WaitForSingleObject(proc_handle, 2000)
            except Exception:
                pass
        for fobj in (wrapped_stdin, wrapped_stdout, wrapped_stderr):
            if fobj is not None:
                try:
                    fobj.close()
                except OSError:
                    pass
        for h in (
            child_stdin_h,
            child_stdout_h,
            child_stderr_h,
            parent_stdin_h,
            parent_stdout_h,
            parent_stderr_h,
            *raw_handles_to_close,
            thread_handle,
            proc_handle,
            job_handle,
        ):
            _safe_close_handle(k32, h)

    def _create_pipe(*, child_reads: bool) -> tuple[int, int]:
        sa = sec_attr_cls()
        sa.nLength = ctypes.sizeof(sa)
        sa.lpSecurityDescriptor = None
        sa.bInheritHandle = False
        r_h = wintypes.HANDLE()
        w_h = wintypes.HANDLE()
        if not k32.CreatePipe(
            ctypes.byref(r_h), ctypes.byref(w_h), ctypes.byref(sa), 0
        ):
            raise ServiceUnavailableError(
                message="Failed to allocate subprocess pipe.",
                code="subprocess_start_failed",
            )
        r_val = int(r_h.value) if r_h.value is not None else 0
        w_val = int(w_h.value) if w_h.value is not None else 0
        child_end = r_val if child_reads else w_val
        if not k32.SetHandleInformation(
            child_end, _HANDLE_FLAG_INHERIT, _HANDLE_FLAG_INHERIT
        ):
            _safe_close_handle(k32, r_val)
            _safe_close_handle(k32, w_val)
            raise ServiceUnavailableError(
                message="Failed to configure subprocess pipe inheritance.",
                code="subprocess_start_failed",
            )
        return r_val, w_val

    try:
        # Step 1: Create anonymous Windows Job Object.
        raw_job = k32.CreateJobObjectW(None, None)
        if not raw_job:
            err = ctypes.get_last_error()
            logger.error("CreateJobObjectW failed", extra={"win_error": err})
            raise ServiceUnavailableError(
                message="Failed to create subprocess Job Object.",
                code="subprocess_start_failed",
            )
        job_handle = int(raw_job)

        # Step 2: Configure JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (no breakaway flags).
        info = ext_limit_cls()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(
            job_handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info),
            ctypes.sizeof(info),
        ):
            err = ctypes.get_last_error()
            logger.error("SetInformationJobObject failed", extra={"win_error": err})
            raise ServiceUnavailableError(
                message="Failed to configure subprocess Job Object limits.",
                code="subprocess_start_failed",
            )

        # Allocate explicit anonymous pipes (only child ends inheritable).
        child_stdout_h_pair = _create_pipe(child_reads=False)
        parent_stdout_h, child_stdout_h = child_stdout_h_pair
        child_stderr_h_pair = _create_pipe(child_reads=False)
        parent_stderr_h, child_stderr_h = child_stderr_h_pair

        if use_stdin_pipe:
            child_stdin_h, parent_stdin_h = _create_pipe(child_reads=True)
        else:
            sa_nul = sec_attr_cls()
            sa_nul.nLength = ctypes.sizeof(sa_nul)
            sa_nul.lpSecurityDescriptor = None
            sa_nul.bInheritHandle = True
            nul_h = k32.CreateFileW(
                "NUL",
                _GENERIC_READ,
                _FILE_SHARE_READ | _FILE_SHARE_WRITE,
                ctypes.byref(sa_nul),
                _OPEN_EXISTING,
                _FILE_ATTRIBUTE_NORMAL,
                None,
            )
            if not nul_h or int(nul_h) in (-1, 0xFFFFFFFFFFFFFFFF):
                raise ServiceUnavailableError(
                    message="Failed to open NUL device for subprocess stdin.",
                    code="subprocess_start_failed",
                )
            child_stdin_h = int(nul_h)

        # Step 3: Create subprocess in SUSPENDED state (strictly shell=False).
        si = startup_info_cls()
        si.cb = ctypes.sizeof(si)
        si.dwFlags = _STARTF_USESTDHANDLES
        si.hStdInput = child_stdin_h
        si.hStdOutput = child_stdout_h
        si.hStdError = child_stderr_h

        pi = proc_info_cls()
        cmdline_str = subprocess.list2cmdline([str(executable), *args])
        cmdline_buf = ctypes.create_unicode_buffer(cmdline_str)
        env_block = _build_windows_env_block(env)
        creation_flags = (
            _CREATE_SUSPENDED
            | _CREATE_NEW_PROCESS_GROUP
            | _CREATE_UNICODE_ENVIRONMENT
            | _CREATE_NO_WINDOW
        )
        ok = k32.CreateProcessW(
            str(executable),
            cmdline_buf,
            None,
            None,
            True,
            creation_flags,
            env_block,
            cwd,
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        if not ok:
            err = ctypes.get_last_error()
            logger.error("CreateProcessW failed", extra={"win_error": err})
            raise ServiceUnavailableError(
                message="Failed to start approved subprocess.",
                code="subprocess_start_failed",
            )

        proc_handle = int(pi.hProcess)
        thread_handle = int(pi.hThread)
        pid = int(pi.dwProcessId)

        # Close child-side pipe copies in parent immediately so EOF arrives reliably.
        _safe_close_handle(k32, child_stdin_h)
        child_stdin_h = None
        _safe_close_handle(k32, child_stdout_h)
        child_stdout_h = None
        _safe_close_handle(k32, child_stderr_h)
        child_stderr_h = None

        # Step 4: Assign suspended process to Job Object BEFORE allowing execution.
        if not k32.AssignProcessToJobObject(job_handle, proc_handle):
            err = ctypes.get_last_error()
            logger.error(
                "AssignProcessToJobObject failed; terminating suspended process",
                extra={"win_error": err},
            )
            _cleanup_on_failure(terminate_suspended=True)
            job_handle = proc_handle = thread_handle = None
            parent_stdin_h = parent_stdout_h = parent_stderr_h = None
            raise ServiceUnavailableError(
                message="Failed to contain subprocess in Windows Job Object.",
                code="subprocess_job_assign_failed",
            )

        # Step 5: Resume primary thread ONLY after successful Job Object assignment.
        resume_res = k32.ResumeThread(thread_handle)
        if resume_res == _DWORD_ERROR:
            err = ctypes.get_last_error()
            logger.error(
                "ResumeThread failed; terminating suspended process",
                extra={"win_error": err},
            )
            _cleanup_on_failure(terminate_suspended=True)
            job_handle = proc_handle = thread_handle = None
            parent_stdin_h = parent_stdout_h = parent_stderr_h = None
            raise ServiceUnavailableError(
                message="Failed to resume contained subprocess.",
                code="subprocess_resume_failed",
            )

        # Thread handle is no longer needed once primary thread is resumed.
        _safe_close_handle(k32, thread_handle)
        thread_handle = None

        # Transfer parent pipe-handle ownership to Python file objects.
        out_fd = msvcrt.open_osfhandle(parent_stdout_h, os.O_RDONLY)
        parent_stdout_h = None
        wrapped_stdout = os.fdopen(out_fd, "rb", buffering=0)

        err_fd = msvcrt.open_osfhandle(parent_stderr_h, os.O_RDONLY)
        parent_stderr_h = None
        wrapped_stderr = os.fdopen(err_fd, "rb", buffering=0)

        if parent_stdin_h is not None:
            in_fd = msvcrt.open_osfhandle(parent_stdin_h, os.O_WRONLY)
            parent_stdin_h = None
            wrapped_stdin = os.fdopen(in_fd, "wb", buffering=0)

        return _WindowsContainedProcess(
            kernel32=k32,
            job_handle=job_handle,
            process_handle=proc_handle,
            pid=pid,
            stdin=wrapped_stdin,
            stdout=wrapped_stdout,
            stderr=wrapped_stderr,
        )
    except BaseException:
        _cleanup_on_failure(terminate_suspended=(proc_handle is not None))
        raise


def _terminate_process(proc: Any) -> None:
    """Terminate a child process tree (Job Object on Windows, killpg on POSIX)."""
    if isinstance(proc, _WindowsContainedProcess):
        proc.terminate_tree(exit_code=1)
        return
    if proc.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        else:
            proc.terminate()
    except OSError:
        return
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "posix":
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            else:
                proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass


def _validate_cwd(cwd: Path | None, *, require_exists: bool) -> str | None:
    if cwd is None:
        return None
    raw = str(cwd)
    if "\x00" in raw or "\r" in raw or "\n" in raw:
        raise BadRequestError(
            message="Invalid working directory.",
            code="invalid_cwd",
        )
    resolved = cwd.resolve(strict=False)
    if require_exists and not resolved.is_dir():
        raise BadRequestError(
            message="Working directory does not exist.",
            code="invalid_cwd",
        )
    return str(resolved)


def run_safe_subprocess(
    executable: str | Path,
    args: Sequence[str] = (),
    *,
    timeout_seconds: float,
    cwd: Path | None = None,
    stdin_bytes: bytes | None = None,
    extra_env: Mapping[str, str] | None = None,
    max_output_bytes: int = 10 * 1024 * 1024,
    allowed_executables: Mapping[Path, ExecutableSpec] | None = None,
) -> SubprocessResult:
    """Execute an allowlisted binary with shell=False and genuinely bounded I/O.

    Raises:
        OutputLimitExceededError (502): Combined stdout+stderr exceeded limit.
        GatewayTimeoutError (504): Execution exceeded timeout_seconds.
        ServiceUnavailableError (503): Subprocess failed to start.
    """
    if timeout_seconds <= 0:
        raise BadRequestError(
            message="Subprocess timeout must be positive.",
            code="invalid_timeout",
        )
    if max_output_bytes < 1:
        raise BadRequestError(
            message="max_output_bytes must be positive.",
            code="invalid_output_limit",
        )

    registry = (
        allowed_executables
        if allowed_executables is not None
        else get_default_executable_registry()
    )
    spec = validate_executable(executable, registry)
    validated_args = spec.arg_validator(args)
    if any("\x00" in item for item in validated_args):
        raise BadRequestError(
            message="Subprocess arguments must not contain null bytes.",
            code="invalid_subprocess_arg",
        )
    safe_cwd = _validate_cwd(cwd, require_exists=spec.require_cwd_exists)
    env = build_minimal_env(extra_env, allowed_extra_keys=spec.allowed_env_keys)

    proc: Any
    if os.name == "nt":
        proc = _spawn_windows_contained_process(
            spec.canonical_path,
            validated_args,
            cwd=safe_cwd,
            env=env,
            use_stdin_pipe=(stdin_bytes is not None),
        )
    else:
        argv = [str(spec.canonical_path), *validated_args]
        try:
            proc = subprocess.Popen(  # type: ignore[call-overload]
                argv,
                shell=False,
                stdin=subprocess.PIPE
                if stdin_bytes is not None
                else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=safe_cwd,
                env=env,
                start_new_session=True,
            )
        except OSError as exc:
            raise ServiceUnavailableError(
                message="Failed to start approved subprocess.",
                code="subprocess_start_failed",
            ) from exc

    stdout_buf = bytearray()
    stderr_buf = bytearray()
    total_bytes = 0
    buf_lock = threading.Lock()
    overflow_event = threading.Event()
    stop_event = threading.Event()

    def _drain_stream(stream: object, target: bytearray) -> None:
        nonlocal total_bytes
        if stream is None:
            return
        try:
            while not stop_event.is_set():
                chunk = stream.read(_READ_CHUNK_BYTES)  # type: ignore[attr-defined]
                if not chunk:
                    break
                with buf_lock:
                    remaining = max_output_bytes - total_bytes
                    if len(chunk) > remaining:
                        if remaining > 0:
                            target.extend(chunk[:remaining])
                        total_bytes = max_output_bytes + 1
                        overflow_event.set()
                        stop_event.set()
                        break
                    target.extend(chunk)
                    total_bytes += len(chunk)
        except (OSError, ValueError):
            pass

    def _write_stdin() -> None:
        if proc.stdin is None or stdin_bytes is None:
            return
        try:
            view = memoryview(stdin_bytes)
            offset = 0
            while offset < len(view) and not stop_event.is_set():
                end = min(offset + _READ_CHUNK_BYTES, len(view))
                written = proc.stdin.write(view[offset:end])
                if not written:
                    break
                offset += written
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    stdout_thread = threading.Thread(
        target=_drain_stream, args=(proc.stdout, stdout_buf), daemon=True
    )
    stderr_thread = threading.Thread(
        target=_drain_stream, args=(proc.stderr, stderr_buf), daemon=True
    )
    stdin_thread = (
        threading.Thread(target=_write_stdin, daemon=True)
        if stdin_bytes is not None
        else None
    )

    stdout_thread.start()
    stderr_thread.start()
    if stdin_thread is not None:
        stdin_thread.start()

    timed_out = False
    try:
        # Poll cleanly so output overflow triggers immediate termination.
        deadline = time.monotonic() + timeout_seconds
        while proc.poll() is None:
            if overflow_event.is_set():
                _terminate_process(proc)
                break
            remaining_t = deadline - time.monotonic()
            if remaining_t <= 0:
                timed_out = True
                stop_event.set()
                _terminate_process(proc)
                break
            overflow_event.wait(timeout=min(0.02, remaining_t))
        # Final check: overflow may have been set right as the child exited.
        if not timed_out and overflow_event.is_set():
            _terminate_process(proc)
    except BaseException:
        stop_event.set()
        _terminate_process(proc)
        raise
    finally:
        if timed_out or overflow_event.is_set():
            stop_event.set()
        if isinstance(proc, _WindowsContainedProcess):
            proc.close_pipes()
        else:
            for pipe in (proc.stdout, proc.stderr, proc.stdin):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        stdout_thread.join(timeout=1.0)
        stderr_thread.join(timeout=1.0)
        if stdin_thread is not None:
            stdin_thread.join(timeout=1.0)
        if isinstance(proc, _WindowsContainedProcess):
            proc.close()

    if overflow_event.is_set():
        raise OutputLimitExceededError(
            message="Subprocess output exceeded the configured memory limit.",
            code="subprocess_output_limit_exceeded",
        )
    if timed_out:
        raise GatewayTimeoutError(
            message="Subprocess exceeded its execution timeout.",
            code="subprocess_timeout",
        )

    return SubprocessResult(
        returncode=proc.returncode if proc.returncode is not None else -1,
        stdout=bytes(stdout_buf),
        stderr=bytes(stderr_buf),
    )


async def run_safe_subprocess_async(
    executable: str | Path,
    args: Sequence[str] = (),
    *,
    timeout_seconds: float,
    cwd: Path | None = None,
    stdin_bytes: bytes | None = None,
    extra_env: Mapping[str, str] | None = None,
    max_output_bytes: int = 10 * 1024 * 1024,
    allowed_executables: Mapping[Path, ExecutableSpec] | None = None,
) -> SubprocessResult:
    """Async wrapper keeping bounded subprocess execution off the event loop."""
    return await asyncio.to_thread(
        run_safe_subprocess,
        executable,
        args,
        timeout_seconds=timeout_seconds,
        cwd=cwd,
        stdin_bytes=stdin_bytes,
        extra_env=extra_env,
        max_output_bytes=max_output_bytes,
        allowed_executables=allowed_executables,
    )
