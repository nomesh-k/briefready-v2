"""Pydantic schemas for AI ambiguity simulation on project briefs."""

from pydantic import BaseModel, Field

from app.schemas.parse import ParsedField


class AmbiguityItem(BaseModel):
    """Single ambiguity identified from the client message and brief fields."""

    unclear_point: str = Field(..., min_length=1)
    if_correct: str = Field(..., min_length=1)
    if_wrong: str = Field(..., min_length=1)
    clarify_question: str = Field(..., min_length=1)
    related_field_id: str | None = Field(default=None)


class AmbiguityRequest(BaseModel):
    """Payload accepted by POST /api/ambiguities."""

    request_text: str | None = Field(default=None)
    fields: list[ParsedField] = Field(default_factory=list)
    title: str | None = Field(default=None)


class AmbiguityResponse(BaseModel):
    """Response returned by ambiguity simulator endpoints."""

    available: bool
    message: str | None = None
    ambiguities: list[AmbiguityItem] = Field(default_factory=list)
