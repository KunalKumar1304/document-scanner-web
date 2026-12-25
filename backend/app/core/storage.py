"""Secure temporary storage, OS permissions, Windows DACL hardening & confinement.

Covers SRS SEC-03, F4-05.
"""

from __future__ import annotations

import csv
import ctypes
import io
import json
import logging
import os
import re
import shutil
import tempfile
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.errors import BadRequestError, StoragePermissionError
from app.core.subprocess_runner import run_safe_subprocess

logger = logging.getLogger("app.storage")

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SID_RE = re.compile(r"^S-1-[0-9]+(?:-[0-9]+)+$")
_FORMAT_TO_EXTENSION: dict[str, str] = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
}

_SYSTEM_SID = "S-1-5-18"
_ADMINS_SID = "S-1-5-32-544"
_FILE_ALL_ACCESS = 0x001F01FF
_DIR_INHERIT_FLAGS = 0x03  # OBJECT_INHERIT_ACE (0x01) | CONTAINER_INHERIT_ACE (0x02)
_BROAD_GROUP_SIDS: frozenset[str] = frozenset(
    {
        "S-1-1-0",  # Everyone
        "S-1-5-11",  # Authenticated Users
        "S-1-5-32-545",  # Users
    }
)


def validate_safe_segment(segment: str) -> str:
    """Validate a single path component and reject traversal/separator chars."""
    if (
        not segment
        or ".." in segment
        or "/" in segment
        or "\\" in segment
        or "\x00" in segment
        or not _SAFE_SEGMENT_RE.match(segment)
    ):
        raise BadRequestError(
            message="Invalid path identifier.",
            code="invalid_path_segment",
        )
    return segment


def resolve_confined_path(root: Path, *segments: str) -> Path:
    """Resolve child path under root and enforce strict containment."""
    resolved_root = root.resolve(strict=False)
    safe_segments = [validate_safe_segment(seg) for seg in segments]
    candidate = resolved_root.joinpath(*safe_segments).resolve(strict=False)
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise BadRequestError(
            message="Path escapes allowed storage boundary.",
            code="path_traversal_blocked",
        ) from exc
    return candidate


@lru_cache(maxsize=1)
def _get_windows_user_sid() -> str:
    """Resolve the current Windows user SID via approved whoami.exe (locale-safe)."""
    system_root = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
    whoami_exe = system_root / "System32" / "whoami.exe"
    result = run_safe_subprocess(
        whoami_exe,
        ["/user", "/fo", "csv", "/nh"],
        timeout_seconds=5.0,
        max_output_bytes=4096,
    )
    if result.returncode != 0:
        raise StoragePermissionError(
            message="Unable to resolve Windows user SID.",
            code="storage_permission_error",
        )
    text = result.stdout.decode("utf-8", errors="replace").strip()
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or len(rows[0]) < 2:
        raise StoragePermissionError(
            message="Unexpected whoami SID output format.",
            code="storage_permission_error",
        )
    sid = rows[0][1].strip()
    if not _SID_RE.match(sid):
        raise StoragePermissionError(
            message="Resolved Windows user SID is malformed.",
            code="storage_permission_error",
        )
    return sid


def inspect_windows_dacl_detailed(
    path: Path,
) -> tuple[bool, list[tuple[int, int, int, str]]]:
    """Read (is_protected, [(ace_type, ace_flags, ace_mask, sid_str), ...]) via Win32.

    Checks header.AceType in (0, 1) BEFORE reading Mask/SID offsets so exotic
    ACE types cannot cause invalid offset reads (F4-05).
    """
    from ctypes import wintypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    se_file_object = 1
    dacl_security_information = 4
    se_dacl_protected = 0x1000
    acl_size_information = 2

    class ACL_SIZE_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("AceCount", wintypes.DWORD),
            ("AclBytesInUse", wintypes.DWORD),
            ("AclBytesFree", wintypes.DWORD),
        ]

    class ACE_HEADER(ctypes.Structure):
        _fields_ = [
            ("AceType", ctypes.c_ubyte),
            ("AceFlags", ctypes.c_ubyte),
            ("AceSize", wintypes.WORD),
        ]

    p_dacl = ctypes.c_void_p()
    p_sd = ctypes.c_void_p()

    advapi32.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD

    advapi32.GetSecurityDescriptorControl.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.WORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetSecurityDescriptorControl.restype = wintypes.BOOL

    advapi32.GetAclInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_int,
    ]
    advapi32.GetAclInformation.restype = wintypes.BOOL

    advapi32.GetAce.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetAce.restype = wintypes.BOOL

    advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    err = advapi32.GetNamedSecurityInfoW(
        str(path),
        se_file_object,
        dacl_security_information,
        None,
        None,
        ctypes.byref(p_dacl),
        None,
        ctypes.byref(p_sd),
    )
    if err != 0 or not p_sd.value:
        raise StoragePermissionError(
            message="Failed to inspect Windows security descriptor.",
            code="storage_permission_error",
        )
    try:
        control = wintypes.WORD(0)
        revision = wintypes.DWORD(0)
        if not advapi32.GetSecurityDescriptorControl(
            p_sd, ctypes.byref(control), ctypes.byref(revision)
        ):
            raise StoragePermissionError(
                message="Failed to read Windows security descriptor control flags.",
                code="storage_permission_error",
            )
        is_protected = bool(control.value & se_dacl_protected)
        aces: list[tuple[int, int, int, str]] = []
        if not p_dacl.value:
            # NULL DACL grants Everyone full access -> strictly fail verification.
            return is_protected, [(0, 0, 0, "S-1-1-0")]

        info = ACL_SIZE_INFORMATION()
        if not advapi32.GetAclInformation(
            p_dacl,
            ctypes.byref(info),
            ctypes.sizeof(info),
            acl_size_information,
        ):
            raise StoragePermissionError(
                message="Failed to read Windows DACL information.",
                code="storage_permission_error",
            )

        for idx in range(info.AceCount):
            p_ace = ctypes.c_void_p()
            if not advapi32.GetAce(p_dacl, idx, ctypes.byref(p_ace)):
                raise StoragePermissionError(
                    message="Failed to enumerate Windows DACL entries.",
                    code="storage_permission_error",
                )
            header = ACE_HEADER.from_address(p_ace.value)  # type: ignore[arg-type]
            ace_type = int(header.AceType)
            ace_flags = int(header.AceFlags)
            # Validate ACE type BEFORE reading Mask/SID offsets.
            if ace_type not in (0, 1):
                aces.append((ace_type, ace_flags, 0, ""))
                continue

            mask_offset = ctypes.sizeof(ACE_HEADER)
            ace_mask = int(wintypes.DWORD.from_address(p_ace.value + mask_offset).value)  # type: ignore[operator]
            sid_offset = mask_offset + ctypes.sizeof(wintypes.DWORD)
            p_sid = ctypes.c_void_p(p_ace.value + sid_offset)  # type: ignore[operator]
            sid_ptr = wintypes.LPWSTR()
            if not advapi32.ConvertSidToStringSidW(p_sid, ctypes.byref(sid_ptr)):
                raise StoragePermissionError(
                    message="Failed to convert Windows ACE SID.",
                    code="storage_permission_error",
                )
            try:
                aces.append((ace_type, ace_flags, ace_mask, sid_ptr.value or ""))
            finally:
                kernel32.LocalFree(sid_ptr)

        return is_protected, aces
    finally:
        kernel32.LocalFree(p_sd)


def inspect_windows_dacl(path: Path) -> tuple[bool, list[tuple[int, str]]]:
    """Read (is_protected, [(ace_type, sid_str), ...]) via Win32 advapi32 APIs."""
    is_protected, detailed = inspect_windows_dacl_detailed(path)
    return is_protected, [(ace_type, sid) for ace_type, _flags, _mask, sid in detailed]


def verify_windows_dacl(
    path: Path,
    allowed_sids: frozenset[str],
    *,
    is_dir: bool = True,
) -> bool:
    """Verify protected DACL, Allow-only ACEs, exact SIDs, mask & (OI)(CI) flags."""
    is_protected, aces = inspect_windows_dacl_detailed(path)
    if not is_protected or not aces:
        return False
    found_sids: set[str] = set()
    for ace_type, ace_flags, ace_mask, sid in aces:
        # Must be ACCESS_ALLOWED_ACE_TYPE (0) — no Deny or non-standard ACEs.
        if ace_type != 0:
            return False
        if not sid or sid in _BROAD_GROUP_SIDS or sid not in allowed_sids:
            return False
        if (ace_mask & _FILE_ALL_ACCESS) != _FILE_ALL_ACCESS:
            return False
        if is_dir and (ace_flags & _DIR_INHERIT_FLAGS) != _DIR_INHERIT_FLAGS:
            return False
        found_sids.add(sid)
    return found_sids == allowed_sids


def _apply_and_verify_windows_acl(path: Path, *, is_dir: bool) -> str:
    """Deterministic Windows ACL hardening without /reset exposure window (F4-05)."""
    resolved = path.resolve(strict=True)
    user_sid = _get_windows_user_sid()
    allowed_sids = frozenset({user_sid, _SYSTEM_SID, _ADMINS_SID})
    system_root = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
    icacls_exe = system_root / "System32" / "icacls.exe"

    # Step 1: Disable inheritance FIRST (no /reset window re-exposing parent ACEs)
    # and grant full control strictly to current user, SYSTEM, and Administrators.
    inh = "(OI)(CI)" if is_dir else ""
    grant_result = run_safe_subprocess(
        icacls_exe,
        [
            str(resolved),
            "/inheritance:r",
            "/grant:r",
            f"*{user_sid}:{inh}F",
            "/grant:r",
            f"*{_SYSTEM_SID}:{inh}F",
            "/grant:r",
            f"*{_ADMINS_SID}:{inh}F",
        ],
        timeout_seconds=10.0,
        max_output_bytes=64 * 1024,
    )
    if grant_result.returncode != 0:
        raise StoragePermissionError(
            message="Failed to apply hardened Windows ACL entries.",
            code="storage_permission_error",
        )

    # Step 2: Inspect DACL and remove any remaining unexpected Allow/Deny ACEs.
    _, current_aces = inspect_windows_dacl_detailed(resolved)
    remove_args: list[str] = []
    seen_removals: set[tuple[str, str]] = set()
    for ace_type, _flags, _mask, sid in current_aces:
        if ace_type not in (0, 1):
            raise StoragePermissionError(
                message="Unexpected non-standard ACE encountered during ACL hardening.",
                code="storage_permission_error",
            )
        if sid in allowed_sids and ace_type == 0:
            continue
        if not sid or not _SID_RE.match(sid):
            raise StoragePermissionError(
                message="Unexpected invalid SID encountered during ACL hardening.",
                code="storage_permission_error",
            )
        flag = "/remove:g" if ace_type == 0 else "/remove:d"
        key = (flag, sid)
        if key not in seen_removals:
            seen_removals.add(key)
            remove_args.extend([flag, f"*{sid}"])

    if remove_args:
        remove_result = run_safe_subprocess(
            icacls_exe,
            [str(resolved), *remove_args],
            timeout_seconds=10.0,
            max_output_bytes=64 * 1024,
        )
        if remove_result.returncode != 0:
            raise StoragePermissionError(
                message="Failed to remove unexpected Windows ACL entries.",
                code="storage_permission_error",
            )

    # Step 3: Verify resulting DACL (protected, Allow-only, exact SIDs, mask, flags).
    if not verify_windows_dacl(resolved, allowed_sids, is_dir=is_dir):
        raise StoragePermissionError(
            message="Windows DACL verification failed after hardening.",
            code="storage_permission_error",
        )
    return "windows_acl_verified"


def apply_owner_only_permissions(
    path: Path,
    *,
    is_dir: bool = False,
    enforce_windows_acl: bool = True,
) -> str:
    """Apply and verify owner-only permissions where supported by the OS.

    Returns one of:
      "posix_0700", "posix_0600", "windows_acl_verified",
      "windows_acl_skipped", "unsupported_platform".
    Raises StoragePermissionError on Windows ACL failure when enforced.
    """
    if os.name == "posix":
        mode = 0o700 if is_dir else 0o600
        os.chmod(path, mode)
        return "posix_0700" if is_dir else "posix_0600"
    if os.name == "nt":
        if not enforce_windows_acl:
            return "windows_acl_skipped"
        try:
            return _apply_and_verify_windows_acl(path, is_dir=is_dir)
        except StoragePermissionError:
            raise
        except Exception as exc:
            logger.error(
                "Windows ACL hardening failed",
                extra={"error_type": type(exc).__name__},
            )
            raise StoragePermissionError(
                message="Windows storage permission hardening failed.",
                code="storage_permission_error",
            ) from exc
    return "unsupported_platform"


def ensure_secure_directory(
    path: Path,
    *,
    enforce_windows_acl: bool = True,
) -> str:
    """Create directory if missing and apply verified owner-only permissions."""
    path.mkdir(parents=True, exist_ok=True)
    return apply_owner_only_permissions(
        path,
        is_dir=True,
        enforce_windows_acl=enforce_windows_acl,
    )


def generate_safe_filename(image_format: str) -> str:
    """Generate a UUIDv4-based safe filename using a verified format extension."""
    ext = _FORMAT_TO_EXTENSION.get(image_format.upper())
    if ext is None:
        raise BadRequestError(
            message="Unsupported format for filename generation.",
            code="unsupported_format",
        )
    return f"{uuid.uuid4()}{ext}"


def atomic_write_bytes(
    target_path: Path,
    data: bytes,
    *,
    enforce_windows_acl: bool = True,
    harden_parent: bool = False,
) -> None:
    """Atomically write bytes via same-directory temp file + os.replace."""
    if harden_parent or not target_path.parent.exists():
        ensure_secure_directory(
            target_path.parent,
            enforce_windows_acl=enforce_windows_acl,
        )
    fd, tmp_name = tempfile.mkstemp(
        prefix=".tmp_",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            apply_owner_only_permissions(tmp_path, is_dir=False)
        # On Windows, files created inside an ACL-hardened session directory inherit
        # strictly owner-only ACEs (avoiding spawning icacls per uploaded file).
        os.replace(tmp_path, target_path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_json(
    target_path: Path,
    payload: dict[str, Any],
    *,
    enforce_windows_acl: bool = True,
) -> None:
    """Atomically write a JSON object encoded as UTF-8."""
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    atomic_write_bytes(
        target_path,
        encoded,
        enforce_windows_acl=enforce_windows_acl,
    )


def remove_tree_safe(root: Path, target: Path) -> int:
    """Safely remove a confined directory tree and return the count of removed files."""
    resolved_root = root.resolve(strict=False)
    resolved_target = target.resolve(strict=False)
    try:
        rel = resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise BadRequestError(
            message="Refusing to remove path outside storage root.",
            code="path_traversal_blocked",
        ) from exc

    if str(rel) == ".":
        raise BadRequestError(
            message="Refusing to remove storage root itself.",
            code="path_traversal_blocked",
        )

    if not resolved_target.exists():
        return 0

    files_removed = 0
    for _, _, filenames in os.walk(resolved_target):
        files_removed += len(filenames)
    shutil.rmtree(resolved_target, ignore_errors=False)
    return files_removed


def probe_storage_writable(
    root: Path,
    *,
    enforce_windows_acl: bool = True,
) -> bool:
    """Perform a lightweight atomic write/read/delete probe inside root."""
    probe_dir = root / ".probes"
    probe_file = probe_dir / f"ready_{uuid.uuid4().hex}.tmp"
    token = b"ok"
    try:
        ensure_secure_directory(
            probe_dir,
            enforce_windows_acl=enforce_windows_acl,
        )
        atomic_write_bytes(
            probe_file,
            token,
            enforce_windows_acl=enforce_windows_acl,
        )
        content = probe_file.read_bytes()
        return content == token
    except (OSError, StoragePermissionError) as exc:
        logger.warning(
            "Storage readiness probe failed",
            extra={"error_type": type(exc).__name__},
        )
        return False
    finally:
        try:
            probe_file.unlink(missing_ok=True)
        except OSError:
            pass
