"""Modular API router aggregating all endpoint routers."""

from fastapi import APIRouter

from app.api.briefs import router as briefs_router
from app.api.health import router as health_router
from app.api.parse import router as parse_router

api_router = APIRouter(prefix="/api")
api_router.include_router(health_router)
api_router.include_router(parse_router)
api_router.include_router(briefs_router)
