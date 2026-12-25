"""Tests for session lifecycle, UUIDv4 validation, storage, and Windows ACLs."""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import BadRequestError, StoragePermissionError
from app.core.storage import (
    _ADMINS_SID,
    _BROAD_GROUP_SIDS,
    _DIR_INHERIT_FLAGS,
    _FILE_ALL_ACCESS,
    _SYSTEM_SID,
    _apply_and_verify_windows_acl,
    _get_windows_user_sid,
    apply_owner_only_permissions,
    atomic_write_bytes,
    inspect_windows_dacl,
    inspect_windows_dacl_detailed,
    remove_tree_safe,
    resolve_confined_path,
    verify_windows_dacl,
)
from app.main import create_app


def test_storage_path_confinement_and_atomic_write(tmp_path: Path) -> None:
    root = tmp_path / "store"
    root.mkdir()
    safe = resolve_confined_path(root, "session1", "file.png")
    assert safe.is_relative_to(root.resolve())

    with pytest.raises(BadRequestError):
        resolve_confined_path(root, "..", "escape.txt")
    with pytest.raises(BadRequestError):
        resolve_confined_path(root, "a/b")
    with pytest.raises(BadRequestError):
        resolve_confined_path(root, "a\\b")
    with pytest.raises(BadRequestError):
        remove_tree_safe(root, tmp_path)

    target = root / "nested" / "data.bin"
    atomic_write_bytes(target, b"hello-world")
    assert target.read_bytes() == b"hello-world"
    assert not list(target.parent.glob(".tmp_*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows-only live NTFS ACL verification")
def test_live_windows_acl_hardening_removes_allow_deny_and_checks_mask(
    tmp_path: Path,
) -> None:
    protected_dir = tmp_path / "acl_protected"
    protected_dir.mkdir()
    user_sid = _get_windows_user_sid()
    allowed_sids = frozenset({user_sid, _SYSTEM_SID, _ADMINS_SID})

    # Pre-pollute with explicit Users Allow + Guests Deny (no /reset allowed!)
    import subprocess

    system_root = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
    icacls = system_root / "System32" / "icacls.exe"
    subprocess.run(
        [
            str(icacls),
            str(protected_dir),
            "/grant",
            "*S-1-5-32-545:(OI)(CI)R",
            "/deny",
            "*S-1-5-32-546:(OI)(CI)W",
        ],
        check=True,
        capture_output=True,
    )
    assert verify_windows_dacl(protected_dir, allowed_sids, is_dir=True) is False

    status = apply_owner_only_permissions(
        protected_dir, is_dir=True, enforce_windows_acl=True
    )
    assert status == "windows_acl_verified"

    is_protected, detailed = inspect_windows_dacl_detailed(protected_dir)
    assert is_protected is True
    assert {t for t, _, _, _ in detailed} == {0}  # zero Deny or exotic ACEs
    ace_sids = {s for _, _, _, s in detailed}
    assert ace_sids.isdisjoint(_BROAD_GROUP_SIDS)
    assert ace_sids == allowed_sids
    for _, ace_flags, ace_mask, _ in detailed:
        assert (ace_mask & _FILE_ALL_ACCESS) == _FILE_ALL_ACCESS
        assert (ace_flags & _DIR_INHERIT_FLAGS) == _DIR_INHERIT_FLAGS

    # Also verify individual file ACL (is_dir=False does not require OI|CI flags)
    single_file = protected_dir / "item.bin"
    single_file.write_bytes(b"secret")
    assert (
        apply_owner_only_permissions(
            single_file, is_dir=False, enforce_windows_acl=True
        )
        == "windows_acl_verified"
    )
    assert verify_windows_dacl(single_file, allowed_sids, is_dir=False) is True

    # Backward-compatible thin wrapper still matches
    p2, legacy_aces = inspect_windows_dacl(protected_dir)
    assert p2 is True
    assert {s for _, s in legacy_aces} == allowed_sids


def test_windows_acl_never_calls_reset_and_rejects_exotic_mask_or_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "no_reset_dir"
    target.mkdir()
    user_sid = "S-1-5-21-1000-2000-3000-1001"
    allowed = frozenset({user_sid, _SYSTEM_SID, _ADMINS_SID})

    # Exotic ACE type (9), insufficient mask (0x120089), and missing (OI)(CI) rejected
    monkeypatch.setattr(
        "app.core.storage.inspect_windows_dacl_detailed",
        lambda _p: (True, [(9, 0x03, _FILE_ALL_ACCESS, "")]),
    )
    assert verify_windows_dacl(target, allowed, is_dir=True) is False

    monkeypatch.setattr(
        "app.core.storage.inspect_windows_dacl_detailed",
        lambda _p: (True, [(0, 0x03, 0x120089, s) for s in allowed]),
    )
    assert verify_windows_dacl(target, allowed, is_dir=True) is False

    monkeypatch.setattr(
        "app.core.storage.inspect_windows_dacl_detailed",
        lambda _p: (True, [(0, 0x00, _FILE_ALL_ACCESS, s) for s in allowed]),
    )
    assert verify_windows_dacl(target, allowed, is_dir=True) is False
    assert verify_windows_dacl(target, allowed, is_dir=False) is True

    # Confirm _apply_and_verify_windows_acl never invokes /reset
    recorded_args: list[list[str]] = []

    def _fake_run(_exe: object, args: list[str], **_kw: object) -> object:
        recorded_args.append(list(args))

        class _Res:
            returncode = 0

        return _Res()

    monkeypatch.setattr("app.core.storage._get_windows_user_sid", lambda: user_sid)
    monkeypatch.setattr("app.core.storage.run_safe_subprocess", _fake_run)
    monkeypatch.setattr(
        "app.core.storage.inspect_windows_dacl_detailed",
        lambda _p: (True, [(0, 0x03, _FILE_ALL_ACCESS, s) for s in allowed]),
    )
    assert _apply_and_verify_windows_acl(target, is_dir=True) == "windows_acl_verified"
    assert all("/reset" not in call for call in recorded_args)
    assert "/inheritance:r" in recorded_args[0]


def test_permission_failure_fails_closed_and_platform_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "perm_test"
    target.mkdir()

    # Unsupported platform
    monkeypatch.setattr("app.core.storage.os.name", "java")
    assert apply_owner_only_permissions(target, is_dir=True) == "unsupported_platform"

    # POSIX branch
    called: list[tuple[Path, int]] = []
    monkeypatch.setattr("app.core.storage.os.name", "posix")
    monkeypatch.setattr(
        "app.core.storage.os.chmod", lambda p, m: called.append((Path(p), m))
    )
    assert apply_owner_only_permissions(target, is_dir=True) == "posix_0700"
    assert called[-1][1] == 0o700

    # Windows failure fails closed with StoragePermissionError
    monkeypatch.setattr("app.core.storage.os.name", "nt")

    def _boom(*args: object, **kwargs: object) -> str:
        raise RuntimeError("acl failed")

    monkeypatch.setattr("app.core.storage._apply_and_verify_windows_acl", _boom)
    with pytest.raises(StoragePermissionError) as exc:
        apply_owner_only_permissions(target, is_dir=True, enforce_windows_acl=True)
    assert exc.value.status_code == 503


def test_session_create_delete_and_uuid4_validation(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        resp = client.post("/api/v1/sessions")
        assert resp.status_code == 201
        data = resp.json()
        sid = uuid.UUID(data["session_id"])
        assert sid.version == 4

        session_dir = tmp_path / "sessions" / str(sid)
        assert session_dir.is_dir()
        assert (session_dir / "uploads").is_dir()

        v1 = uuid.uuid1()
        bad = client.delete(f"/api/v1/sessions/{v1}")
        assert bad.status_code == 422

        deleted = client.delete(f"/api/v1/sessions/{sid}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert deleted.json()["files_removed"] >= 1
        assert not session_dir.exists()

        assert client.delete(f"/api/v1/sessions/{sid}").status_code == 404


def test_session_capacity_limit_returns_429(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path, max_active_sessions=2))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post("/api/v1/sessions").status_code == 201
        assert client.post("/api/v1/sessions").status_code == 201
        third = client.post("/api/v1/sessions")
        assert third.status_code == 429
        assert "Retry-After" in third.headers


def test_session_expiration_and_cleanup(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        created = client.post("/api/v1/sessions").json()
        sid = uuid.UUID(created["session_id"])
        session_dir = tmp_path / "sessions" / str(sid)
        assert session_dir.is_dir()

        asyncio.run(app.state.session_manager.expire_session_for_testing(sid))
        reaped = asyncio.run(app.state.session_manager.reap_expired())
        assert reaped == 1
        assert not session_dir.exists()
        assert client.delete(f"/api/v1/sessions/{sid}").status_code == 404


def test_session_ownership_enforced_in_remote_mode(tmp_path: Path) -> None:
    settings = Settings(
        deployment_mode="remote",
        host="0.0.0.0",
        auth_mode="bearer",
        api_bearer_tokens=(SecretStr("user-token-a"),),
        operator_tokens=(SecretStr("operator-token-z"),),
        allowed_hosts=("api.example.com",),
        allowed_origins=("https://ui.example.com",),
        temp_storage_root=tmp_path,
    )
    app = create_app(settings)
    with TestClient(app, base_url="https://api.example.com") as client:
        assert client.post("/api/v1/sessions").status_code == 401

        r = client.post(
            "/api/v1/sessions",
            headers={"Authorization": "Bearer user-token-a"},
        )
        assert r.status_code == 201
        sid = r.json()["session_id"]

        bad = client.delete(
            f"/api/v1/sessions/{sid}",
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert bad.status_code == 401

        op_sess = client.post(
            "/api/v1/sessions",
            headers={"Authorization": "Bearer operator-token-z"},
        ).json()["session_id"]
        forbidden = client.delete(
            f"/api/v1/sessions/{op_sess}",
            headers={"Authorization": "Bearer user-token-a"},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["error"]["code"] == "session_ownership_violation"


def test_ttl_exceeding_max_lifetime_rejected(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            temp_storage_root=tmp_path,
            session_idle_ttl_seconds=60,
            session_max_lifetime_seconds=120,
        )
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        resp = client.post("/api/v1/sessions", json={"ttl_seconds": 300})
        assert resp.status_code == 422
