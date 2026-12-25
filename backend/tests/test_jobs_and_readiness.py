"""Tests for readiness capability states, background workers, API-25 & API-26."""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import NotFoundError, RateLimitError
from app.main import create_app
from app.models.schemas import CapabilityState, CapabilityStatus, JobScope, JobStatus
from app.services.job_manager import JobContext, JobManager
from app.services.readiness import (
    ReadinessProbes,
    _default_cuda_probe,
    _default_dl_probe,
    _default_ocr_probe,
    evaluate_readiness,
)


def test_readiness_200_when_mandatory_operational_and_optional_missing(
    tmp_path: Path,
) -> None:
    probes = ReadinessProbes(
        check_storage=lambda: True,
        check_classical_cv=lambda: CapabilityStatus(
            available=True, mandatory=True, state=CapabilityState.OPERATIONAL
        ),
        check_cpu=lambda: CapabilityStatus(
            available=True, mandatory=True, state=CapabilityState.OPERATIONAL
        ),
        check_dl=lambda: CapabilityStatus(
            available=False,
            mandatory=False,
            state=CapabilityState.INSTALLED,
            reason="model_not_verified",
        ),
        check_cuda=lambda: CapabilityStatus(
            available=False,
            mandatory=False,
            state=CapabilityState.UNINITIALIZED,
            reason="lazy_uninitialized",
        ),
        check_ocr=lambda: CapabilityStatus(
            available=False,
            mandatory=False,
            state=CapabilityState.UNAVAILABLE,
            reason="not_installed",
        ),
    )
    app = create_app(Settings(temp_storage_root=tmp_path), readiness_probes=probes)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        resp = client.get("/api/v1/ready")
        assert resp.status_code == 200
        data = resp.json()
        assert data["ready"] is True
        assert data["storage_ok"] is True
        assert data["ocr_available"] is False
        assert data["external_ai_enabled"] is False
        assert data["engines"]["classical_cv"]["state"] == "operational"
        assert data["engines"]["deep_learning"]["state"] == "installed"
        assert data["devices"]["cuda"]["state"] == "uninitialized"
        assert data["engines"]["ocr"]["state"] == "unavailable"
        assert str(tmp_path) not in resp.text


@pytest.mark.parametrize("failing_dep", ["storage", "classical_cv", "cpu"])
def test_readiness_503_when_mandatory_dependency_missing_or_importable_only(
    tmp_path: Path, failing_dep: str
) -> None:
    probes = ReadinessProbes(
        check_storage=lambda: failing_dep != "storage",
        check_classical_cv=lambda: CapabilityStatus(
            available=(failing_dep != "classical_cv"),
            mandatory=True,
            # Confirm importable-only is NOT treated as operational
            state=(
                CapabilityState.OPERATIONAL
                if failing_dep != "classical_cv"
                else CapabilityState.IMPORTABLE
            ),
            reason=None if failing_dep != "classical_cv" else "sanity_check_failed",
        ),
        check_cpu=lambda: CapabilityStatus(
            available=(failing_dep != "cpu"),
            mandatory=True,
            state=(
                CapabilityState.OPERATIONAL
                if failing_dep != "cpu"
                else CapabilityState.UNAVAILABLE
            ),
            reason=None if failing_dep != "cpu" else "cpu_unavailable",
        ),
    )
    app = create_app(Settings(temp_storage_root=tmp_path), readiness_probes=probes)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        resp = client.get("/api/v1/ready")
        assert resp.status_code == 503
        assert resp.json()["ready"] is False


def test_readiness_probe_exceptions_isolated_and_presence_not_operational(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Presence of torch or tesseract MUST NOT falsely report operational
    monkeypatch.setattr("app.services.readiness._module_installed", lambda _: True)
    monkeypatch.setattr(
        "app.services.readiness.shutil.which", lambda _: r"C:\tesseract.exe"
    )
    dl = _default_dl_probe()
    cuda = _default_cuda_probe()
    ocr = _default_ocr_probe()
    assert dl.state == CapabilityState.INSTALLED and dl.available is False
    assert cuda.state == CapabilityState.UNINITIALIZED and cuda.available is False
    assert ocr.state == CapabilityState.INSTALLED and ocr.available is False

    # Probe exception must be isolated safely without leaking secret text
    def _explode() -> CapabilityStatus:
        raise RuntimeError(r"SECRET_PATH C:\Users\alice\weights.pt")

    report = evaluate_readiness(
        Settings(temp_storage_root=tmp_path),
        probes=ReadinessProbes(
            check_storage=lambda: True,
            check_classical_cv=_explode,
            check_cpu=_explode,
            check_dl=_explode,
        ),
    )
    assert report.ready is False
    assert report.engines["classical_cv"].state == CapabilityState.FAILED
    assert report.engines["classical_cv"].reason == "probe_error"
    assert report.devices.cpu.state == CapabilityState.FAILED
    assert report.engines["deep_learning"].state == CapabilityState.FAILED
    assert "SECRET_PATH" not in report.model_dump_json()


def test_job_lifecycle_progress_and_result_withholding(tmp_path: Path) -> None:
    app = create_app(Settings(temp_storage_root=tmp_path, worker_concurrency=1))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        other_sid = client.post("/api/v1/sessions").json()["session_id"]
        gate = asyncio.Event()

        async def work(ctx: JobContext) -> str:
            ctx.set_progress(45.0)
            await gate.wait()
            ctx.set_progress(90.0)
            return f"artifact-{ctx.job_id}"

        async def scenario() -> uuid.UUID:
            rec = await app.state.job_manager.submit_job(
                kind="demo_scan",
                work=work,
                scope=JobScope.SESSION,
                session_id=uuid.UUID(sid),
                owner_subject="local",
                owner_authenticated=False,
            )
            return rec.job_id

        job_id = client.portal.call(scenario)
        assert job_id.version == 4

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            st = client.get(f"/api/v1/sessions/{sid}/jobs/{job_id}").json()
            if st["status"] == "running" and st["progress_pct"] >= 45.0:
                break
            time.sleep(0.02)
        assert st["status"] == "running"
        assert st["result_ref"] is None

        assert (
            client.get(f"/api/v1/sessions/{other_sid}/jobs/{job_id}").status_code == 404
        )
        assert (
            client.post(
                f"/api/v1/sessions/{other_sid}/jobs/{job_id}/cancel"
            ).status_code
            == 404
        )
        assert client.get("/api/v1/health").status_code == 200

        client.portal.call(lambda: asyncio.sleep(0, result=gate.set()))
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            done = client.get(f"/api/v1/sessions/{sid}/jobs/{job_id}").json()
            if done["status"] == "completed":
                break
            time.sleep(0.02)
        assert done["status"] == "completed"
        assert done["progress_pct"] == 100.0
        assert done["result_ref"] == f"artifact-{job_id}"


def test_queued_cancel_running_cancel_timeout_failure_and_cleanup(
    tmp_path: Path,
) -> None:
    app = create_app(
        Settings(
            temp_storage_root=tmp_path,
            worker_concurrency=1,
            worker_queue_max_size=2,
        )
    )
    with TestClient(app, base_url="http://127.0.0.1") as client:
        sid = client.post("/api/v1/sessions").json()["session_id"]
        session_uuid = uuid.UUID(sid)
        work_dir = tmp_path / "sessions" / sid / "work"
        artifact_cancel = work_dir / "cancel_artifact.tmp"
        artifact_fail = work_dir / "fail_artifact.tmp"
        artifact_timeout = work_dir / "timeout_artifact.tmp"
        started = asyncio.Event()

        async def blocking_job(ctx: JobContext) -> str | None:
            artifact_cancel.write_bytes(b"partial")
            ctx.register_temp_artifact(artifact_cancel)
            started.set()
            while not ctx.cancellation_token.is_cancelled:
                await asyncio.sleep(0.02)
            return None

        async def quick_job(ctx: JobContext) -> str:
            return "never-runs"

        async def submit_batch() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
            j1 = await app.state.job_manager.submit_job(
                kind="slow",
                work=blocking_job,
                scope=JobScope.SESSION,
                session_id=session_uuid,
                owner_subject="local",
                owner_authenticated=False,
                workspace=work_dir,
            )
            await started.wait()
            j2 = await app.state.job_manager.submit_job(
                kind="queued_1",
                work=quick_job,
                scope=JobScope.SESSION,
                session_id=session_uuid,
                owner_subject="local",
                owner_authenticated=False,
                workspace=work_dir,
            )
            j3 = await app.state.job_manager.submit_job(
                kind="queued_2",
                work=quick_job,
                scope=JobScope.SESSION,
                session_id=session_uuid,
                owner_subject="local",
                owner_authenticated=False,
                workspace=work_dir,
            )
            with pytest.raises(RateLimitError):
                await app.state.job_manager.submit_job(
                    kind="overflow",
                    work=quick_job,
                    scope=JobScope.SESSION,
                    session_id=session_uuid,
                    owner_subject="local",
                    owner_authenticated=False,
                    workspace=work_dir,
                )
            return j1.job_id, j2.job_id, j3.job_id

        j1_id, j2_id, j3_id = client.portal.call(submit_batch)

        c2 = client.post(f"/api/v1/sessions/{sid}/jobs/{j2_id}/cancel")
        assert c2.status_code == 200
        assert c2.json()["status"] == "cancelled"

        c1 = client.post(f"/api/v1/sessions/{sid}/jobs/{j1_id}/cancel")
        assert c1.status_code == 200
        assert c1.json()["status"] in ("cancelling", "cancelled")

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            s1 = client.get(f"/api/v1/sessions/{sid}/jobs/{j1_id}").json()
            if s1["status"] == "cancelled":
                break
            time.sleep(0.02)
        assert s1["status"] == "cancelled"
        assert s1["result_ref"] is None
        assert not artifact_cancel.exists()

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            s3 = client.get(f"/api/v1/sessions/{sid}/jobs/{j3_id}").json()
            if s3["status"] == "completed":
                break
            time.sleep(0.02)
        assert s3["status"] == "completed"

        async def failing_job(ctx: JobContext) -> str:
            artifact_fail.write_bytes(b"temp")
            ctx.register_temp_artifact(artifact_fail)
            raise RuntimeError("SECRET_INTERNAL_PATH_DO_NOT_LEAK")

        fail_id = client.portal.call(
            lambda: app.state.job_manager.submit_job(
                kind="fail_test",
                work=failing_job,
                scope=JobScope.SESSION,
                session_id=session_uuid,
                owner_subject="local",
                owner_authenticated=False,
                workspace=work_dir,
            )
        ).job_id
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            sf = client.get(f"/api/v1/sessions/{sid}/jobs/{fail_id}").json()
            if sf["status"] == "failed":
                break
            time.sleep(0.02)
        assert sf["status"] == "failed"
        assert sf["result_ref"] is None
        assert "SECRET_INTERNAL_PATH" not in (sf["error"] or "")
        assert not artifact_fail.exists()

        async def timeout_job(ctx: JobContext) -> str:
            artifact_timeout.write_bytes(b"temp")
            ctx.register_temp_artifact(artifact_timeout)
            await asyncio.sleep(5.0)
            return "too-late"

        timeout_id = client.portal.call(
            lambda: app.state.job_manager.submit_job(
                kind="timeout_test",
                work=timeout_job,
                scope=JobScope.SESSION,
                session_id=session_uuid,
                owner_subject="local",
                owner_authenticated=False,
                workspace=work_dir,
                timeout_seconds=0.15,
            )
        ).job_id
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            st_to = client.get(f"/api/v1/sessions/{sid}/jobs/{timeout_id}").json()
            if st_to["status"] == "timed_out":
                break
            time.sleep(0.02)
        assert st_to["status"] == "timed_out"
        assert st_to["result_ref"] is None
        assert not artifact_timeout.exists()

        assert (
            client.post(f"/api/v1/sessions/{sid}/jobs/{timeout_id}/cancel").status_code
            == 409
        )


def test_operator_routes_fail_closed_and_require_operator_role(tmp_path: Path) -> None:
    default_app = create_app(Settings(temp_storage_root=tmp_path))
    fake_id = uuid.uuid4()
    with TestClient(default_app, base_url="http://127.0.0.1") as client:
        assert client.get(f"/api/v1/jobs/{fake_id}").status_code == 403
        assert client.post(f"/api/v1/jobs/{fake_id}/cancel").status_code == 403

    op_settings = Settings(
        temp_storage_root=tmp_path,
        api_bearer_tokens=(SecretStr("regular-user"),),
        operator_tokens=(SecretStr("op-secret"),),
    )
    op_app = create_app(op_settings)
    with TestClient(op_app, base_url="http://127.0.0.1") as client:

        async def submit_op() -> uuid.UUID:
            async def work(ctx: JobContext) -> str:
                return "op-ok"

            rec = await op_app.state.job_manager.submit_job(
                kind="operator_maintenance",
                work=work,
                scope=JobScope.OPERATOR,
                session_id=None,
                owner_subject="operator",
                owner_authenticated=True,
            )
            return rec.job_id

        op_job_id = client.portal.call(submit_op)
        assert client.get(f"/api/v1/jobs/{op_job_id}").status_code == 401
        assert (
            client.get(
                f"/api/v1/jobs/{op_job_id}",
                headers={"Authorization": "Bearer regular-user"},
            ).status_code
            == 403
        )
        ok = client.get(
            f"/api/v1/jobs/{op_job_id}",
            headers={"Authorization": "Bearer op-secret"},
        )
        assert ok.status_code == 200
        assert ok.json()["scope"] == "operator"


def test_in_memory_queue_not_durable_across_restart(tmp_path: Path) -> None:
    settings = Settings(temp_storage_root=tmp_path, worker_concurrency=1)

    async def scenario() -> None:
        m1 = JobManager(settings)
        await m1.start()

        async def noop(ctx: JobContext) -> str:
            await asyncio.sleep(0.5)
            return "done"

        rec = await m1.submit_job(
            kind="ephemeral",
            work=noop,
            scope=JobScope.OPERATOR,
            session_id=None,
            owner_subject="operator",
            owner_authenticated=True,
        )
        await m1.stop()
        m2 = JobManager(settings)
        await m2.start()
        try:
            assert m2.pending_count() == 0
            with pytest.raises(NotFoundError):
                await m2.get_job(
                    rec.job_id,
                    expected_scope=JobScope.OPERATOR,
                    is_operator=True,
                )
        finally:
            await m2.stop()

    asyncio.run(scenario())
    assert JobStatus.CANCELLED.value == "cancelled"
