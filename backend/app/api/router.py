"""Centralized API v1 router aggregating Phase 4 foundation endpoints."""

from fastapi import APIRouter

from app.api.health import router as health_router
from app.api.jobs import router as jobs_router
from app.api.scanning import router as scanning_router
from app.api.sessions import router as sessions_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(sessions_router)
api_v1_router.include_router(scanning_router)
api_v1_router.include_router(jobs_router)
