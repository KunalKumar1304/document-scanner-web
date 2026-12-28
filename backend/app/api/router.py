"""Centralized API v1 router aggregating Phase 4 foundation endpoints."""

from fastapi import APIRouter

from app.api.batches import router as batches_router
from app.api.classification import router as classification_router
from app.api.health import router as health_router
from app.api.jobs import router as jobs_router
from app.api.pages import router as pages_router
from app.api.quality import router as quality_router
from app.api.scanning import router as scanning_router
from app.api.sessions import router as sessions_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(sessions_router)
api_v1_router.include_router(pages_router)
api_v1_router.include_router(batches_router)
api_v1_router.include_router(scanning_router)
api_v1_router.include_router(quality_router)
api_v1_router.include_router(classification_router)
api_v1_router.include_router(jobs_router)
