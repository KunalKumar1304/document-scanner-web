"""Document Scanner App V2 FastAPI application entrypoint and factory."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from app.api.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.security import SecurityMiddleware, configure_cors
from app.services.job_manager import JobManager
from app.services.readiness import ReadinessProbes
from app.services.session_manager import SessionManager

logger = logging.getLogger("app.shutdown")


def create_app(
    settings: Settings | None = None,
    *,
    readiness_probes: ReadinessProbes | None = None,
) -> FastAPI:
    """Create and configure a FastAPI application instance.

    NOTE (F4-17): Intentionally avoids mutating process-global
    PIL.Image.MAX_IMAGE_PIXELS so multiple instances cannot interfere.
    """
    active_settings = settings or get_settings()
    configure_logging(active_settings.log_level)

    session_manager = SessionManager(active_settings)
    job_manager = JobManager(active_settings)
    detached_thread_tasks: set[asyncio.Task[None]] = set()
    active_export_coordinators: set[Any] = set()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await session_manager.start()
        await job_manager.start()
        try:
            yield
        finally:
            # 1-2. Stop accepting new jobs and signal cancellation to active work.
            await job_manager.stop()
            for coordinator in list(active_export_coordinators):
                cancel_fn = getattr(coordinator, "request_cancel", None)
                if callable(cancel_fn):
                    cancel_fn()

            # 3-6. Bounded wait on detached holders WITHOUT cancelling pending
            # holders or releasing ownership when grace period expires (§5.7).
            pending_holders = [t for t in list(detached_thread_tasks) if not t.done()]
            pending_after_wait: set[asyncio.Task[None]] = set()
            if pending_holders:
                _, pending_after_wait = await asyncio.wait(
                    pending_holders,
                    timeout=active_settings.worker_shutdown_grace_seconds,
                )

            # 7-8. Clean only sessions with active_ops == 0 (never touch dirs
            # potentially accessed by still-running native executor threads).
            await session_manager.stop()

            # 9. Fail-closed incomplete shutdown reporting (opaque IDs only).
            skipped_sessions: list[dict[str, object]] = [
                {"session_id": str(sid), "active_ops": rec.active_ops}
                for sid, rec in list(session_manager._sessions.items())
                if rec.active_ops > 0
            ]
            if pending_after_wait or skipped_sessions:
                app.state.incomplete_shutdown = True
                app.state.incomplete_shutdown_details = {
                    "pending_holder_count": len(pending_after_wait),
                    "skipped_session_count": len(skipped_sessions),
                    "skipped_sessions": skipped_sessions,
                }
                logger.warning(
                    "Application shutdown incomplete; retaining active leases "
                    "and session directories",
                    extra={
                        "pending_holder_count": len(pending_after_wait),
                        "skipped_session_count": len(skipped_sessions),
                    },
                )
            else:
                app.state.incomplete_shutdown = False
                app.state.incomplete_shutdown_details = None

    docs_enabled = active_settings.docs_enabled
    application = FastAPI(
        title=active_settings.app_name,
        description=active_settings.app_description,
        version=active_settings.app_version,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )

    application.state.settings = active_settings
    application.state.session_manager = session_manager
    application.state.job_manager = job_manager
    application.state.readiness_probes = readiness_probes
    application.state.detached_thread_tasks = detached_thread_tasks
    application.state.active_export_coordinators = active_export_coordinators
    application.state.incomplete_shutdown = False
    application.state.incomplete_shutdown_details = None

    # Middleware order: Starlette executes last-added first (outermost).
    # Keep SecurityMiddleware outermost so Host/DNS-rebinding protection also
    # blocks malformed OPTIONS preflights while valid preflights reach CORS.
    configure_cors(application, active_settings)
    application.add_middleware(SecurityMiddleware, settings=active_settings)
    register_exception_handlers(application)

    @application.get("/", tags=["Root"])
    async def root() -> dict[str, str]:
        return {
            "message": active_settings.app_name,
            "version": active_settings.app_version,
            "status": "running",
        }

    application.include_router(api_v1_router, prefix=active_settings.api_v1_prefix)
    return application


app = create_app()
