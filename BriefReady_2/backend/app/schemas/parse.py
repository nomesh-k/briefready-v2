"""Pydantic schemas for POST /api/parse requests and responses."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


MAX_REQUEST_TEXT_LENGTH = 10_000


class ParseRequest(BaseModel):
    """Incoming payload containing the raw client message to parse."""

    request_text: str = Field(
        ...,
        min_length=1,
        max_length=15_000,
        description="Raw client message pasted by the user.",
    )

    @field_validator("request_text")
    @classmethod
    def require_non_blank_text(cls, value: str) -> str:
        """Reject whitespace-only or oversized request strings."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("request_text must not be blank.")
        if len(cleaned) > MAX_REQUEST_TEXT_LENGTH:
            raise ValueError(f"request_text must be {MAX_REQUEST_TEXT_LENGTH} characters or fewer.")
        return cleaned


class ParsedField(BaseModel):
    """Single extracted brief field following the three-state rule."""

    id: str = Field(..., min_length=1)
    section: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    value: str = Field(default="")
    state: Literal["CONFIRMED", "ASSUMED", "MISSING"]
    source: str | None = Field(default=None)
    question: str | None = Field(default=None)
    note: str | None = Field(default=None)


class ParseResponse(BaseModel):
    """Structured brief payload returned by POST /api/parse."""

    fields: list[ParsedField]
    score: int = Field(..., ge=0, le=100)
    questions_left: int = Field(..., ge=0)
