"""Pydantic schemas for saved briefs CRUD endpoints."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.parse import MAX_REQUEST_TEXT_LENGTH, ParsedField


def _cap_first(value: str) -> str:
    cleaned = value.strip()
    return cleaned[:1].upper() + cleaned[1:] if cleaned else ""


def derive_brief_title(fields: list[ParsedField]) -> str:
    """Derive a concise title (e.g. 'Boutique Website', 'Cafe Logo', 'Gym App') from fields."""
    biz = next((f.value for f in fields if f.id == "business" and f.state != "MISSING" and f.value.strip()), "")
    pt = next((f.value for f in fields if f.id == "projectType" and f.state != "MISSING" and f.value.strip()), "")
    parts = [_cap_first(part) for part in (biz, pt) if part.strip()]
    joined = " ".join(parts)
    return joined[:255] if joined else "Untitled brief"


class BriefBaselineInput(BaseModel):
    """Optional baseline snapshot passed when saving a draft brief that already ran an estimate."""

    fields: list[ParsedField]
    hours_min: int | None = Field(default=None, ge=0)
    hours_max: int | None = Field(default=None, ge=0)
    hourly_rate: int = Field(default=1000, ge=1, le=1_000_000)
    set_at: datetime | None = Field(default=None)


class BriefCreate(BaseModel):
    """Payload accepted by POST /api/briefs."""

    request_text: str = Field(..., min_length=1, max_length=15_000)
    fields: list[ParsedField]
    score: int = Field(..., ge=0, le=100)
    questions_left: int = Field(..., ge=0)
    title: str | None = Field(default=None)
    baseline: BriefBaselineInput | None = Field(default=None)

    @field_validator("request_text")
    @classmethod
    def require_non_blank_request_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("request_text must not be blank.")
        if len(cleaned) > MAX_REQUEST_TEXT_LENGTH:
            raise ValueError(f"request_text must be {MAX_REQUEST_TEXT_LENGTH} characters or fewer.")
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
    baseline_fields: list[ParsedField] | None = None
    baseline_hours_min: int | None = None
    baseline_hours_max: int | None = None
    baseline_hourly_rate: int | None = None
    baseline_set_at: datetime | None = None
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

    field_id: str = Field(..., min_length=1, max_length=100)
    answer: str = Field(..., min_length=1, max_length=5000)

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

    message: str = Field(..., min_length=1, max_length=4000)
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


class ScopeBaselineRequest(BaseModel):
    """Payload accepted by POST /api/briefs/{id}/baseline."""

    reset: bool = Field(default=False)
    hourly_rate: int = Field(default=1000, ge=1, le=1_000_000)


class ScopeCreepRequest(BaseModel):
    """Payload accepted by POST /api/scope-creep for draft or offline comparison."""

    baseline_fields: list[ParsedField] | None = Field(default=None)
    current_fields: list[ParsedField]
    hourly_rate: int = Field(default=1000, ge=1, le=1_000_000)
    title: str | None = Field(default=None)
    baseline_set_at: datetime | None = Field(default=None)


class ScopeCreepItem(BaseModel):
    """Single detected scope creep change with deterministic hours and cost delta."""

    field_id: str
    field_label: str
    change_type: Literal["changed", "confirmed_new", "added", "estimate_increase"]
    summary: str
    old_value: str | None = None
    new_value: str | None = None
    extra_hours_min: int
    extra_hours_max: int
    extra_cost_min: int
    extra_cost_max: int


class ScopeCreepResponse(BaseModel):
    """Scope Creep Detector summary and flagged items comparing current brief to baseline."""

    has_baseline: bool
    status_label: str
    has_scope_creep: bool = False
    hourly_rate: int = 1000
    baseline_hours_min: int | None = None
    baseline_hours_max: int | None = None
    baseline_cost_min: int | None = None
    baseline_cost_max: int | None = None
    baseline_set_at: datetime | None = None
    current_hours_min: int | None = None
    current_hours_max: int | None = None
    current_cost_min: int | None = None
    current_cost_max: int | None = None
    extra_hours_min: int = 0
    extra_hours_max: int = 0
    extra_cost_min: int = 0
    extra_cost_max: int = 0
    items: list[ScopeCreepItem] = Field(default_factory=list)
