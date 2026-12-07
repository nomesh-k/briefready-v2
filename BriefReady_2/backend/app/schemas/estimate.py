"""Pydantic schemas for project estimation and proposal draft generation."""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.parse import ParsedField


class EstimateRequest(BaseModel):
    """Payload accepted by POST /api/estimate."""

    fields: list[ParsedField]
    hourly_rate: int = Field(default=1000, ge=1, le=1_000_000)
    title: str | None = Field(default=None)


class ProposalDraft(BaseModel):
    """Structured short proposal draft derived from confirmed brief fields."""

    scope_summary: str
    deliverables: list[str]
    timeline: str
    budget: str
    payment_milestones: list[str]
    exclusions: list[str]


class EstimateResponse(BaseModel):
    """Project estimate and proposal draft returned by estimation endpoints."""

    can_estimate: bool
    unavailable_reason: str | None = None
    complexity: Literal["Low", "Medium", "High"] | None = None
    hours_min: int | None = None
    hours_max: int | None = None
    weeks_min: int | None = None
    weeks_max: int | None = None
    hourly_rate: int
    cost_min: int | None = None
    cost_max: int | None = None
    skills_required: list[str] = Field(default_factory=list)
    risk_level: Literal["Low", "Medium", "High"] | None = None
    risk_reason: str | None = None
    assumptions_summary: str = ""
    assumptions: list[str] = Field(default_factory=list)
    confirmed_count: int = 0
    assumed_count: int = 0
    missing_count: int = 0
    proposal: ProposalDraft | None = None
