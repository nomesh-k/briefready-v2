"""Pydantic schemas for saved briefs CRUD endpoints."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.parse import ParsedField


def _cap_first(value: str) -> str:
    cleaned = value.strip()
    return cleaned[:1].upper() + cleaned[1:] if cleaned else ""


def derive_brief_title(fields: list[ParsedField]) -> str:
    """Derive a concise title (e.g. 'Boutique Website', 'Cafe Logo', 'Gym App') from fields."""
    biz = next((f.value for f in fields if f.id == "business" and f.state != "MISSING" and f.value.strip()), "")
    pt = next((f.value for f in fields if f.id == "projectType" and f.state != "MISSING" and f.value.strip()), "")
    parts = [_cap_first(part) for part in (biz, pt) if part.strip()]
    return " ".join(parts) if parts else "Untitled brief"


class BriefCreate(BaseModel):
    """Payload accepted by POST /api/briefs."""

    request_text: str = Field(..., min_length=1)
    fields: list[ParsedField]
    score: int = Field(..., ge=0, le=100)
    questions_left: int = Field(..., ge=0)
    title: str | None = Field(default=None)

    @field_validator("request_text")
    @classmethod
    def require_non_blank_request_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("request_text must not be blank.")
        return cleaned


class BriefSummary(BaseModel):
    """Compact brief item returned by GET /api/briefs."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    score: int
    questions_left: int
    created_at: datetime


class BriefDetail(BaseModel):
    """Full saved brief returned by POST /api/briefs and GET /api/briefs/{id}."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    request_text: str
    fields: list[ParsedField]
    score: int
    questions_left: int
    created_at: datetime
    updated_at: datetime


class OpenQuestion(BaseModel):
    """Single unanswered question exposed for a shared client brief link."""

    field_id: str
    label: str
    question: str


class BriefQuestionsResponse(BaseModel):
    """Public payload returned by GET /api/briefs/{id}/questions."""

    brief_id: int
    title: str
    questions_left: int
    questions: list[OpenQuestion]


class ClientAnswerItem(BaseModel):
    """Single answer submitted by a client for a missing brief field."""

    field_id: str = Field(..., min_length=1)
    answer: str = Field(..., min_length=1)

    @field_validator("field_id", "answer")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        """Reject empty or whitespace-only field ids and answers."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be blank.")
        return cleaned


class ClientAnswersRequest(BaseModel):
    """Payload accepted by POST /api/briefs/{id}/answers."""

    answers: list[ClientAnswerItem] = Field(..., min_length=1)


class BriefUpdate(BaseModel):
    """Payload accepted by PATCH /api/briefs/{id} to update fields with server-side rescoring."""

    fields: list[ParsedField]
    title: str | None = Field(default=None)
    change_note: str | None = Field(default=None, max_length=255)


class BriefVersionDetail(BaseModel):
    """Single immutable version snapshot returned by GET /api/briefs/{id}/versions."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    brief_id: int
    version_number: int
    title: str
    request_text: str
    fields: list[ParsedField]
    score: int
    questions_left: int
    change_note: str
    created_at: datetime


class BriefChatHistoryTurn(BaseModel):
    """Optional prior turn included for conversational context in brief chat."""

    role: Literal["user", "assistant"]
    text: str = Field(..., min_length=1)


class BriefChatRequest(BaseModel):
    """Payload accepted by POST /api/briefs/{id}/chat."""

    message: str = Field(..., min_length=1)
    history: list[BriefChatHistoryTurn] = Field(default_factory=list)

    @field_validator("message")
    @classmethod
    def require_non_blank_message(cls, value: str) -> str:
        """Reject empty or whitespace-only chat messages."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("message must not be blank.")
        return cleaned


class BriefChatSuggestion(BaseModel):
    """Single AI-suggested value targeting an existing MISSING or ASSUMED brief field."""

    field_id: str
    proposed_value: str
    reason: str


class BriefChatResponse(BaseModel):
    """Response returned by POST /api/briefs/{id}/chat."""

    answer: str
    suggestions: list[BriefChatSuggestion]


class BriefPdfRequest(BaseModel):
    """Payload accepted by POST /api/briefs/pdf for exporting an unsaved draft brief."""

    title: str | None = Field(default=None)
    request_text: str = Field(default="")
    fields: list[ParsedField]
    hourly_rate: int = Field(default=1000, ge=1, le=1_000_000)
