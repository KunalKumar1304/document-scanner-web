"""Document Scanner App V2 FastAPI application entrypoint and factory."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.security import SecurityMiddleware, configure_cors
from app.services.job_manager import JobManager
from app.services.readiness import ReadinessProbes
from app.services.session_manager import SessionManager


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

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await session_manager.start()
        await job_manager.start()
        try:
            yield
        finally:
            await job_manager.stop()
            if detached_thread_tasks:
                await asyncio.gather(
                    *list(detached_thread_tasks), return_exceptions=True
                )
            await session_manager.stop()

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
