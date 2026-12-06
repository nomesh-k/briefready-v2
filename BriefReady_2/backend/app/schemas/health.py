"""Pydantic schema for backend health check responses."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Structured availability payload returned by GET /api/health."""

    status: Literal["ok"] = Field(description="Overall backend readiness indicator.")
    service: str = Field(description="Service display name.")
    version: str = Field(description="Application semantic version.")
    environment: str = Field(description="Active runtime environment name.")
    database: Literal["connected"] = Field(description="SQLite connectivity status.")
    timestamp: datetime = Field(description="UTC timestamp of the health check.")
