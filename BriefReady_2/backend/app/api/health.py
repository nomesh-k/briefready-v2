"""Health check API endpoint."""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import check_database_connection, get_db
from app.schemas.health import HealthResponse
from app.utils.exceptions import AppException

logger = logging.getLogger("briefready.api.health")

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Backend health check",
    description="Confirms FastAPI availability and SQLite database connectivity.",
)
def get_health(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    """Return service readiness and SQLite database connectivity status."""
    try:
        check_database_connection(db)
    except SQLAlchemyError as exc:
        logger.error("Health check database failure: %s", exc)
        raise AppException(
            message="Database connection check failed.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="database_unavailable",
        ) from exc

    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        database="connected",
        timestamp=datetime.now(timezone.utc),
    )
