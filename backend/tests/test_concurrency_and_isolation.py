"""Tests for artifact confinement, session drain, isolation, Pillow & cookie auth.

Covers F4-03, F4-04, F4-09, F4-13, F4-15, F4-16, F4-17, F4-19.
"""

from __future__ import annotations

import asyncio
import io
import threading
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.errors import BadRequestError, ConflictError
from app.core.security import build_auth_cookie_options, build_csrf_cookie_options
from app.main import create_app
from app.models.schemas import JobScope, JobStatus
from app.services.job_manager import JobContext, JobManager


def _png_bytes(size: tuple[int, int] = (20, 20), color: str = "green") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_job_artifact_confinement_and_cleanup(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"keep-me")
    subdir = ws / "subdir"
    subdir.mkdir()

    ctx = JobContext(
        job_id=uuid.uuid4(),
        cancellation_token=asyncio.Event(),  # type: ignore[arg-type]
        _progress_cb=lambda _: None,
        allowed_workspace=ws,
    )

    # Valid artifact inside workspace succeeds
    valid_file = ws / "tmp_result.bin"
    valid_file.write_bytes(b"ok")
    assert ctx.register_temp_artifact(valid_file) == valid_file.resolve()

    # Outside workspace rejected
    with pytest.raises(BadRequestError):
        ctx.register_temp_artifact(outside)

    # Parent traversal rejected
    with pytest.raises(BadRequestError):
        ctx.register_temp_artifact(Path("../outside.txt"))

    # Workspace root rejected
    with pytest.raises(BadRequestError):
        ctx.register_temp_artifact(ws)

    # Directory rejected
    with pytest.raises(BadRequestError):
        ctx.register_temp_artifact(subdir)

    # Symlink escape rejected when OS permits creating symlinks
    link = ws / "escape_link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pass
    else:
        with pytest.raises(BadRequestError):
            ctx.register_temp_artifact(link)

    # Missing file inside workspace cleans up safely without failing
    missing = ws / "already_deleted.tmp"
    ctx.register_temp_artifact(missing)

    from app.services.job_manager import _cleanup_artifacts

    _cleanup_artifacts(ctx.artifacts, ws)
    assert not valid_file.exists()
    assert outside.exists()
    assert subdir.is_dir()


def test_session_deletion_waits_for_active_ops_and_jobs_never_premature(
    tmp_path: Path,
) -> None:
    settings = Settings(
        temp_storage_root=tmp_path,
        session_cleanup_grace_seconds=0.15,
        worker_concurrency=1,
    )
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid_str = client.post("/api/v1/sessions").json()["session_id"]
        sid = uuid.UUID(sid_str)
        session_dir = tmp_path / "sessions" / sid_str
        assert session_dir.is_dir()

        # Upload an image so we can test active image retrieval lease blocking
        up = client.post(
            f"/api/v1/sessions/{sid_str}/images",
            files={"file": ("doc.png", _png_bytes(), "image/png")},
        )
        assert up.status_code == 201
        img_id = up.json()["image_id"]

        # Simulate active image retrieval holding a session op lease
        client.portal.call(
            lambda: app.state.session_manager.acquire_operation(
                sid, owner_subject="local"
            )
        )
        # Deletion must return 409 session_cleanup_pending and keep workspace intact!
        pending = client.delete(f"/api/v1/sessions/{sid_str}")
        assert pending.status_code == 409
        assert pending.json()["error"]["code"] == "session_cleanup_pending"
        assert session_dir.is_dir()

        # New upload, image retrieval, and image delete rejected while closing
        assert (
            client.post(
                f"/api/v1/sessions/{sid_str}/images",
                files={"file": ("doc2.png", _png_bytes(), "image/png")},
            ).status_code
            == 409
        )
        assert (
            client.get(f"/api/v1/sessions/{sid_str}/images/{img_id}").status_code == 409
        )
        assert (
            client.delete(f"/api/v1/sessions/{sid_str}/images/{img_id}").status_code
            == 409
        )

        # Release simulated active operation -> retry delete succeeds!
        client.portal.call(lambda: app.state.session_manager.release_operation(sid))
        assert (
            client.portal.call(lambda: app.state.session_manager.get_active_ops(sid))
            == 0
        )

        # Also verify active_ops never goes negative on repeated release
        client.portal.call(lambda: app.state.session_manager.release_operation(sid))
        assert (
            client.portal.call(lambda: app.state.session_manager.get_active_ops(sid))
            == 0
        )

        final = client.delete(f"/api/v1/sessions/{sid_str}")
        assert final.status_code == 200
        assert final.json()["deleted"] is True
        assert not session_dir.exists()


def test_session_op_lease_released_on_exception_and_thread_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        temp_storage_root=tmp_path,
        request_timeout_seconds=0.1,
        session_cleanup_grace_seconds=0.1,
    )
    app = create_app(settings)
    thread_started = threading.Event()
    allow_thread_exit = threading.Event()

    def _slow_validate(*args: object, **kwargs: object) -> object:
        thread_started.set()
        allow_thread_exit.wait(timeout=3.0)
        raise RuntimeError("done")

    monkeypatch.setattr("app.api.sessions.validate_and_normalize_image", _slow_validate)

    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid_str = client.post("/api/v1/sessions").json()["session_id"]
        sid = uuid.UUID(sid_str)
        session_dir = tmp_path / "sessions" / sid_str

        # Upload hits HTTP 504 while worker thread continues running
        resp = client.post(
            f"/api/v1/sessions/{sid_str}/images",
            files={"file": ("slow.png", _png_bytes(), "image/png")},
        )
        assert resp.status_code == 504
        assert resp.json()["error"]["code"] == "request_timeout"
        assert thread_started.is_set()

        # Session workspace must NOT be deleted while worker thread is still active
        pending = client.delete(f"/api/v1/sessions/{sid_str}")
        assert pending.status_code == 409
        assert pending.json()["error"]["code"] == "session_cleanup_pending"
        assert session_dir.is_dir()

        # Let worker thread exit -> lease released -> delete retry succeeds
        allow_thread_exit.set()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            ops = client.portal.call(
                lambda: app.state.session_manager.get_active_ops(sid)
            )
            if ops == 0:
                break
            time.sleep(0.02)
        assert ops == 0

        ok_del = client.delete(f"/api/v1/sessions/{sid_str}")
        assert ok_del.status_code == 200
        assert not session_dir.exists()


def test_job_retention_reaper_prunes_terminal_only(tmp_path: Path) -> None:
    settings = Settings(
        temp_storage_root=tmp_path,
        job_retention_seconds=10,
        job_reaper_interval_seconds=0.05,
    )

    async def scenario() -> None:
        jm = JobManager(settings)
        await jm.start()
        try:
            gate = asyncio.Event()

            async def quick(ctx: JobContext) -> str:
                return "ok"

            async def long_running(ctx: JobContext) -> str:
                await gate.wait()
                return "still-here"

            done_job = await jm.submit_job(
                kind="quick",
                work=quick,
                scope=JobScope.OPERATOR,
                session_id=None,
                owner_subject="op",
                owner_authenticated=True,
            )
            active_job = await jm.submit_job(
                kind="long",
                work=long_running,
                scope=JobScope.OPERATOR,
                session_id=None,
                owner_subject="op",
                owner_authenticated=True,
            )
            await asyncio.sleep(0.05)
            # Backdate both records; only terminal job must be pruned!
            async with jm._lock:
                jm._jobs[done_job.job_id].updated_mono -= 20.0
                jm._jobs[active_job.job_id].updated_mono -= 20.0

            await asyncio.sleep(0.15)
            assert done_job.job_id not in jm._jobs
            assert active_job.job_id in jm._jobs
            assert jm._jobs[active_job.job_id].status == JobStatus.RUNNING
            gate.set()
        finally:
            await jm.stop()

    asyncio.run(scenario())


def test_same_role_user_isolation_bearer_and_principal_mapping(
    tmp_path: Path,
) -> None:
    settings = Settings(
        deployment_mode="remote",
        host="0.0.0.0",
        auth_mode="bearer",
        api_bearer_tokens=(SecretStr("tok-user-a"), SecretStr("tok-user-b")),
        api_principal_tokens={
            "alice": SecretStr("tok-alice-v1"),
            "bob": SecretStr("tok-bob-v1"),
        },
        operator_tokens=(SecretStr("tok-operator"),),
        allowed_hosts=("api.example.com",),
        allowed_origins=("https://ui.example.com",),
        temp_storage_root=tmp_path,
    )
    app = create_app(settings)
    with TestClient(app, base_url="https://api.example.com") as client:
        # User A creates session + image + job
        ha = {"Authorization": "Bearer tok-user-a"}
        hb = {"Authorization": "Bearer tok-user-b"}
        hop = {"Authorization": "Bearer tok-operator"}

        sid_a = client.post("/api/v1/sessions", headers=ha).json()["session_id"]
        img_a = client.post(
            f"/api/v1/sessions/{sid_a}/images",
            headers=ha,
            files={"file": ("a.png", _png_bytes(), "image/png")},
        ).json()["image_id"]

        async def _submit() -> uuid.UUID:
            async def work(ctx: JobContext) -> str:
                return "done"

            from app.core.security import _full_sha256_subject

            rec = await app.state.job_manager.submit_job(
                kind="scan",
                work=work,
                scope=JobScope.SESSION,
                session_id=uuid.UUID(sid_a),
                owner_subject=_full_sha256_subject("user", "tok-user-a"),
                owner_authenticated=True,
            )
            return rec.job_id

        job_a = client.portal.call(_submit)

        # User B (same 'user' role!) CANNOT access User A's session, image, or job
        assert client.delete(f"/api/v1/sessions/{sid_a}", headers=hb).status_code == 403
        assert (
            client.get(
                f"/api/v1/sessions/{sid_a}/images/{img_a}", headers=hb
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/v1/sessions/{sid_a}/images/{img_a}", headers=hb
            ).status_code
            == 403
        )
        assert (
            client.get(f"/api/v1/sessions/{sid_a}/jobs/{job_a}", headers=hb).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/sessions/{sid_a}/jobs/{job_a}/cancel", headers=hb
            ).status_code
            == 403
        )

        # Explicit principal mappings also isolate alice vs bob
        h_alice = {"Authorization": "Bearer tok-alice-v1"}
        h_bob = {"Authorization": "Bearer tok-bob-v1"}
        sid_alice = client.post("/api/v1/sessions", headers=h_alice).json()[
            "session_id"
        ]
        assert (
            client.delete(f"/api/v1/sessions/{sid_alice}", headers=h_bob).status_code
            == 403
        )
        # Operator can manage sessions across users
        assert (
            client.delete(f"/api/v1/sessions/{sid_alice}", headers=hop).status_code
            == 200
        )

    # Duplicate token across roles must fail fast at startup
    with pytest.raises(ValidationError):
        Settings(
            api_bearer_tokens=(SecretStr("same-tok"),),
            operator_tokens=(SecretStr("same-tok"),),
            temp_storage_root=tmp_path,
        )


def test_pillow_no_global_mutation_across_app_instances(tmp_path: Path) -> None:
    original_cap = Image.MAX_IMAGE_PIXELS
    app_strict = create_app(
        Settings(temp_storage_root=tmp_path / "strict", max_image_pixels=400)
    )
    app_loose = create_app(
        Settings(temp_storage_root=tmp_path / "loose", max_image_pixels=10_000)
    )
    assert Image.MAX_IMAGE_PIXELS == original_cap

    img_30x30 = _png_bytes(size=(30, 30))  # 900 px
    with TestClient(app_strict, base_url="http://127.0.0.1") as c_strict:
        s1 = c_strict.post("/api/v1/sessions").json()["session_id"]
        assert (
            c_strict.post(
                f"/api/v1/sessions/{s1}/images",
                files={"file": ("big.png", img_30x30, "image/png")},
            ).status_code
            == 413
        )

    with TestClient(app_loose, base_url="http://127.0.0.1") as c_loose:
        s2 = c_loose.post("/api/v1/sessions").json()["session_id"]
        assert (
            c_loose.post(
                f"/api/v1/sessions/{s2}/images",
                files={"file": ("ok.png", img_30x30, "image/png")},
            ).status_code
            == 201
        )
    assert Image.MAX_IMAGE_PIXELS == original_cap


def test_remote_cookie_auth_separated_from_bearer_and_attributes(
    tmp_path: Path,
) -> None:
    # Remote cookie mode with empty cookie creds fails startup
    with pytest.raises(ValidationError):
        Settings(
            deployment_mode="remote",
            host="0.0.0.0",
            auth_mode="cookie",
            api_bearer_tokens=(SecretStr("bearer-only"),),
            cookie_auth_tokens=(),
            allowed_hosts=("api.example.com",),
            allowed_origins=("https://ui.example.com",),
            temp_storage_root=tmp_path,
        )

    # Remote cookie mode with insecure cookie flags fails startup
    with pytest.raises(ValidationError):
        Settings(
            deployment_mode="remote",
            host="0.0.0.0",
            auth_mode="cookie",
            cookie_auth_tokens=(SecretStr("cookie-tok"),),
            cookie_secure=False,
            allowed_hosts=("api.example.com",),
            allowed_origins=("https://ui.example.com",),
            temp_storage_root=tmp_path,
        )
    with pytest.raises(ValidationError):
        Settings(
            deployment_mode="remote",
            host="0.0.0.0",
            auth_mode="cookie",
            cookie_auth_tokens=(SecretStr("cookie-tok"),),
            cookie_httponly=False,
            allowed_hosts=("api.example.com",),
            allowed_origins=("https://ui.example.com",),
            temp_storage_root=tmp_path,
        )

    settings = Settings(
        deployment_mode="remote",
        host="0.0.0.0",
        auth_mode="cookie",
        api_bearer_tokens=(SecretStr("bearer-tok-only"),),
        cookie_auth_tokens=(SecretStr("cookie-user-1"), SecretStr("cookie-user-2")),
        cookie_operator_tokens=(SecretStr("cookie-op"),),
        allowed_hosts=("api.example.com",),
        allowed_origins=("https://ui.example.com",),
        temp_storage_root=tmp_path,
    )
    auth_opts = build_auth_cookie_options(settings)
    csrf_opts = build_csrf_cookie_options(settings)
    assert auth_opts["secure"] is True
    assert auth_opts["httponly"] is True
    assert auth_opts["samesite"] == "lax"
    assert csrf_opts["secure"] is True
    assert csrf_opts["httponly"] is False

    app = create_app(settings)
    with TestClient(app, base_url="https://api.example.com") as client:
        # Bearer token presented inside cookie must be rejected!
        client.cookies.set("scanner_auth", "bearer-tok-only")
        client.cookies.set("scanner_csrf", "csrf-1")
        assert (
            client.post(
                "/api/v1/sessions",
                headers={"Origin": "https://ui.example.com", "X-CSRF-Token": "csrf-1"},
            ).status_code
            == 401
        )

        # Cookie user 1 creates session
        client.cookies.set("scanner_auth", "cookie-user-1")
        r1 = client.post(
            "/api/v1/sessions",
            headers={"Origin": "https://ui.example.com", "X-CSRF-Token": "csrf-1"},
        )
        assert r1.status_code == 201
        sid = r1.json()["session_id"]

        # Cookie user 2 cannot delete cookie user 1's session (403)
        client.cookies.set("scanner_auth", "cookie-user-2")
        assert (
            client.delete(
                f"/api/v1/sessions/{sid}",
                headers={"Origin": "https://ui.example.com", "X-CSRF-Token": "csrf-1"},
            ).status_code
            == 403
        )

        # Missing CSRF rejected (403)
        assert (
            client.delete(
                f"/api/v1/sessions/{sid}",
                headers={"Origin": "https://ui.example.com"},
            ).status_code
            == 403
        )

        # Operator cookie allowed (200)
        client.cookies.set("scanner_auth", "cookie-op")
        assert (
            client.delete(
                f"/api/v1/sessions/{sid}",
                headers={"Origin": "https://ui.example.com", "X-CSRF-Token": "csrf-1"},
            ).status_code
            == 200
        )


def test_concurrent_session_close_idempotent_and_rejects_new_ops(
    tmp_path: Path,
) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path))

    async def scenario() -> None:
        sm = app.state.session_manager
        await sm.start()
        try:
            rec = await sm.create_session(
                owner_subject="local", owner_authenticated=False
            )
            results = await asyncio.gather(
                sm.begin_session_close(rec.session_id, owner_subject="local"),
                sm.begin_session_close(rec.session_id, owner_subject="local"),
            )
            assert all(r.state == "closing" for r in results)
            with pytest.raises(ConflictError):
                await sm.acquire_operation(rec.session_id, owner_subject="local")
        finally:
            await sm.stop()

    asyncio.run(scenario())


@pytest.mark.parametrize("exc_factory", [RuntimeError, asyncio.CancelledError])
def test_file_response_releases_lease_on_send_failure_and_cancel(
    tmp_path: Path, exc_factory: type[BaseException]
) -> None:
    from starlette.background import BackgroundTask

    from app.api.sessions import _LeaseReleasingFileResponse

    sample = tmp_path / "img.png"
    sample.write_bytes(_png_bytes())

    async def scenario() -> None:
        releases = 0
        detached: set[asyncio.Task[None]] = set()

        async def _release() -> None:
            nonlocal releases
            releases += 1

        resp = _LeaseReleasingFileResponse(
            sample,
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
            release_cb=_release,
            detached_tasks=detached,
        )

        async def _receive() -> dict[str, object]:
            await asyncio.sleep(3600)
            return {"type": "http.disconnect"}

        async def _failing_send(message: dict[str, object]) -> None:
            if message["type"] == "http.response.body":
                raise exc_factory("client disconnected")

        if exc_factory is RuntimeError:
            with pytest.raises(RuntimeError):
                await resp(
                    {"type": "http", "method": "GET", "headers": []},
                    _receive,
                    _failing_send,
                )
        else:
            # Starlette's anyio task group may absorb inner CancelledError; ensure
            # lease is still released, AND verify real outer task cancellation below.
            try:
                await resp(
                    {"type": "http", "method": "GET", "headers": []},
                    _receive,
                    _failing_send,
                )
            except asyncio.CancelledError:
                pass
        if detached:
            await asyncio.gather(*detached)
        assert releases == 1

        if exc_factory is asyncio.CancelledError:
            releases_outer = 0
            send_started = asyncio.Event()

            async def _release_outer() -> None:
                nonlocal releases_outer
                await asyncio.sleep(0)
                releases_outer += 1

            async def _hanging_send(message: dict[str, object]) -> None:
                if message["type"] == "http.response.body":
                    send_started.set()
                    await asyncio.sleep(3600)

            resp_outer = _LeaseReleasingFileResponse(
                sample,
                media_type="image/png",
                headers={"Cache-Control": "no-store"},
                release_cb=_release_outer,
                detached_tasks=detached,
            )
            outer_task = asyncio.create_task(
                resp_outer(
                    {"type": "http", "method": "GET", "headers": []},
                    _receive,
                    _hanging_send,
                )
            )
            await send_started.wait()
            outer_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await outer_task
            if detached:
                await asyncio.gather(*detached)
            assert releases_outer == 1

        # Background-task failure also releases lease exactly once
        releases_bg = 0

        async def _release_bg() -> None:
            nonlocal releases_bg
            releases_bg += 1

        def _boom() -> None:
            raise RuntimeError("background boom")

        resp_bg = _LeaseReleasingFileResponse(
            sample,
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
            release_cb=_release_bg,
            detached_tasks=detached,
            background=BackgroundTask(_boom),
        )

        async def _ok_send(message: dict[str, object]) -> None:
            return None

        with pytest.raises(RuntimeError, match="background boom"):
            await resp_bg(
                {"type": "http", "method": "GET", "headers": []},
                _receive,
                _ok_send,
            )
        assert releases_bg == 1

    asyncio.run(scenario())


def test_file_response_disconnect_allows_subsequent_session_delete(
    tmp_path: Path,
) -> None:
    from app.api.sessions import _LeaseReleasingFileResponse

    settings = Settings(temp_storage_root=tmp_path)
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid_str = client.post("/api/v1/sessions").json()["session_id"]
        sid = uuid.UUID(sid_str)
        up = client.post(
            f"/api/v1/sessions/{sid_str}/images",
            files={"file": ("a.png", _png_bytes(), "image/png")},
        )
        assert up.status_code == 201
        session_dir = tmp_path / "sessions" / sid_str
        img_file = next((session_dir / "uploads").iterdir())

        async def _simulate_aborted_download() -> None:
            sm = app.state.session_manager
            await sm.acquire_operation(sid, owner_subject="local")
            resp = _LeaseReleasingFileResponse(
                img_file,
                media_type="image/png",
                headers={"Cache-Control": "no-store"},
                release_cb=lambda: sm.release_operation(sid),
                detached_tasks=app.state.detached_thread_tasks,
            )

            async def _recv() -> dict[str, object]:
                await asyncio.sleep(3600)
                return {"type": "http.disconnect"}

            async def _abort_send(message: dict[str, object]) -> None:
                if message["type"] == "http.response.body":
                    raise RuntimeError("socket closed mid-stream")

            with pytest.raises(RuntimeError, match="socket closed"):
                await resp(
                    {"type": "http", "method": "GET", "headers": []},
                    _recv,
                    _abort_send,
                )
            assert await sm.get_active_ops(sid) == 0

        client.portal.call(_simulate_aborted_download)
        del_resp = client.delete(f"/api/v1/sessions/{sid_str}")
        assert del_resp.status_code == 200
        assert not session_dir.exists()


def test_upload_cancellation_during_atomic_write_holds_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from starlette.datastructures import UploadFile
    from starlette.requests import Request

    from app.api.sessions import upload_image
    from app.core.security import AuthPrincipal

    settings = Settings(
        temp_storage_root=tmp_path,
        session_cleanup_grace_seconds=0.1,
    )
    app = create_app(settings)
    write_started = threading.Event()
    allow_write_exit = threading.Event()

    def _blocked_write(*args: object, **kwargs: object) -> None:
        write_started.set()
        allow_write_exit.wait(timeout=3.0)

    monkeypatch.setattr("app.api.sessions.atomic_write_bytes", _blocked_write)

    async def scenario() -> None:
        sm = app.state.session_manager
        await sm.start()
        try:
            rec = await sm.create_session(
                owner_subject="local", owner_authenticated=False
            )
            sid = rec.session_id
            req = Request(
                {
                    "type": "http",
                    "method": "POST",
                    "path": f"/api/v1/sessions/{sid}/images",
                    "headers": [],
                    "app": app,
                }
            )
            upload = UploadFile(filename="x.png", file=io.BytesIO(_png_bytes()))
            principal = AuthPrincipal(
                subject="local", role="anonymous", authenticated=False
            )
            task = asyncio.create_task(upload_image(sid, req, upload, principal))

            # Wait until atomic_write_bytes is actually blocked inside worker thread
            await asyncio.to_thread(write_started.wait, 2.0)
            assert write_started.is_set()

            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            # Lease MUST remain active (1) while write thread is still executing
            assert await sm.get_active_ops(sid) == 1
            with pytest.raises(ConflictError) as exc:
                await sm.delete_session(sid, owner_subject="local")
            assert exc.value.code == "session_cleanup_pending"
            assert rec.session_dir.is_dir()

            # Allow write thread to finish -> detached holder releases lease to 0
            allow_write_exit.set()
            if app.state.detached_thread_tasks:
                await asyncio.gather(*list(app.state.detached_thread_tasks))
            assert await sm.get_active_ops(sid) == 0

            await sm.delete_session(sid, owner_subject="local")
            assert not rec.session_dir.exists()
        finally:
            await sm.stop()

    asyncio.run(scenario())


def test_concurrent_session_create_respects_capacity_outside_lock(
    tmp_path: Path,
) -> None:
    from app.core.errors import RateLimitError

    settings = Settings(temp_storage_root=tmp_path, max_active_sessions=2)
    app = create_app(settings)

    async def scenario() -> None:
        sm = app.state.session_manager
        await sm.start()
        try:
            outcomes = await asyncio.gather(
                *[
                    sm.create_session(owner_subject="local", owner_authenticated=False)
                    for _ in range(5)
                ],
                return_exceptions=True,
            )
            created = [o for o in outcomes if not isinstance(o, BaseException)]
            errors = [o for o in outcomes if isinstance(o, RateLimitError)]
            assert len(created) == 2
            assert len(errors) == 3
            # Orphan dirs created while racing capacity must be cleaned up
            session_dirs = list((tmp_path / "sessions").iterdir())
            assert len(session_dirs) == 2
        finally:
            await sm.stop()

    asyncio.run(scenario())


def test_cookie_mode_rejects_bearer_only_header(tmp_path: Path) -> None:
    settings = Settings(
        deployment_mode="remote",
        host="0.0.0.0",
        auth_mode="cookie",
        api_bearer_tokens=(SecretStr("valid-bearer-tok"),),
        cookie_auth_tokens=(SecretStr("valid-cookie-tok"),),
        allowed_hosts=("api.example.com",),
        allowed_origins=("https://ui.example.com",),
        temp_storage_root=tmp_path,
    )
    app = create_app(settings)
    with TestClient(app, base_url="https://api.example.com") as client:
        client.cookies.set("scanner_csrf", "csrf-1")
        resp = client.post(
            "/api/v1/sessions",
            headers={
                "Origin": "https://ui.example.com",
                "X-CSRF-Token": "csrf-1",
                "Authorization": "Bearer valid-bearer-tok",
            },
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "auth_required"
