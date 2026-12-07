"""CRUD and client-link endpoints for persisted briefs in SQLite."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db
from app.models.brief import Brief
from app.schemas.ambiguity import AmbiguityResponse
from app.schemas.brief import (
    BriefChatRequest,
    BriefChatResponse,
    BriefCreate,
    BriefDetail,
    BriefQuestionsResponse,
    BriefSummary,
    BriefUpdate,
    ClientAnswersRequest,
    OpenQuestion,
    derive_brief_title,
)
from app.schemas.estimate import EstimateResponse
from app.schemas.parse import ParsedField
from app.services.estimator import estimate_from_fields
from app.services.gemini_ambiguity import simulate_ambiguities
from app.services.gemini_chat import chat_about_brief
from app.services.gemini_parser import compute_score
from app.utils.exceptions import AppException

router = APIRouter(tags=["briefs"])


def _get_brief_or_404(brief_id: int, db: Session) -> Brief:
    """Fetch a persisted brief or raise a structured 404 AppException."""
    brief = db.get(Brief, brief_id)
    if brief is None:
        raise AppException(
            message="Brief not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="brief_not_found",
        )
    return brief


@router.post(
    "/briefs",
    response_model=BriefDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Save a brief",
)
def create_brief(payload: BriefCreate, db: Session = Depends(get_db)) -> Brief:
    """Persist a structured brief in SQLite and return it with its generated id."""
    resolved_title = payload.title.strip() if payload.title and payload.title.strip() else derive_brief_title(payload.fields)
    brief = Brief(
        title=resolved_title,
        request_text=payload.request_text,
        fields=[field.model_dump() for field in payload.fields],
        score=payload.score,
        questions_left=payload.questions_left,
    )
    db.add(brief)
    db.commit()
    db.refresh(brief)
    return brief


@router.get(
    "/briefs",
    response_model=list[BriefSummary],
    status_code=status.HTTP_200_OK,
    summary="List saved briefs",
)
def list_briefs(db: Session = Depends(get_db)) -> list[Brief]:
    """Return saved briefs ordered newest first."""
    return db.query(Brief).order_by(Brief.created_at.desc(), Brief.id.desc()).all()


@router.get(
    "/briefs/{brief_id}",
    response_model=BriefDetail,
    status_code=status.HTTP_200_OK,
    summary="Get one saved brief",
)
def get_brief(brief_id: int, db: Session = Depends(get_db)) -> Brief:
    """Return a single saved brief including its full fields list."""
    return _get_brief_or_404(brief_id, db)


@router.get(
    "/briefs/{brief_id}/estimate",
    response_model=EstimateResponse,
    status_code=status.HTTP_200_OK,
    summary="Estimate a saved brief",
)
def get_brief_estimate(
    brief_id: int,
    hourly_rate: int = Query(default=1000, ge=1, le=1_000_000),
    db: Session = Depends(get_db),
) -> EstimateResponse:
    """Compute a project estimate and proposal draft for a persisted brief."""
    brief = _get_brief_or_404(brief_id, db)
    parsed_fields = [ParsedField.model_validate(item) for item in brief.fields]
    return estimate_from_fields(fields=parsed_fields, hourly_rate=hourly_rate, title=brief.title)


@router.get(
    "/briefs/{brief_id}/ambiguities",
    response_model=AmbiguityResponse,
    status_code=status.HTTP_200_OK,
    summary="Identify ambiguities for a saved brief",
)
async def get_brief_ambiguities(
    brief_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AmbiguityResponse:
    """Analyze a saved brief's client message and fields via Gemini for scope ambiguities."""
    brief = _get_brief_or_404(brief_id, db)
    parsed_fields = [ParsedField.model_validate(item) for item in brief.fields]
    return await simulate_ambiguities(
        request_text=brief.request_text,
        fields=parsed_fields,
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        title=brief.title,
    )


@router.get(
    "/briefs/{brief_id}/questions",
    response_model=BriefQuestionsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get open client questions for a saved brief",
)
def get_brief_questions(brief_id: int, db: Session = Depends(get_db)) -> BriefQuestionsResponse:
    """Return the brief's currently unanswered MISSING questions without requiring auth."""
    brief = _get_brief_or_404(brief_id, db)
    questions = [
        OpenQuestion(
            field_id=str(field["id"]),
            label=str(field.get("label") or field["id"]),
            question=str(field["question"]).strip(),
        )
        for field in brief.fields
        if field.get("state") == "MISSING" and str(field.get("question") or "").strip()
    ]
    return BriefQuestionsResponse(
        brief_id=brief.id,
        title=brief.title,
        questions_left=len(questions),
        questions=questions,
    )


@router.post(
    "/briefs/{brief_id}/answers",
    response_model=BriefDetail,
    status_code=status.HTTP_200_OK,
    summary="Submit client answers for open brief questions",
)
def submit_brief_answers(
    brief_id: int,
    payload: ClientAnswersRequest,
    db: Session = Depends(get_db),
) -> Brief:
    """Validate client answers, confirm matching MISSING fields, and recompute score server-side."""
    brief = _get_brief_or_404(brief_id, db)

    answers_by_field: dict[str, str] = {}
    for item in payload.answers:
        if item.field_id in answers_by_field:
            raise AppException(
                message=f"Duplicate answer provided for field '{item.field_id}'.",
                status_code=status.HTTP_400_BAD_REQUEST,
                code="duplicate_field_id",
            )
        answers_by_field[item.field_id] = item.answer

    fields_by_id = {str(field.get("id")): field for field in brief.fields}
    for field_id in answers_by_field:
        target = fields_by_id.get(field_id)
        if target is None:
            raise AppException(
                message=f"Field '{field_id}' does not exist in this brief.",
                status_code=status.HTTP_400_BAD_REQUEST,
                code="invalid_answer_target",
            )
        if target.get("state") != "MISSING" or not str(target.get("question") or "").strip():
            raise AppException(
                message=f"Field '{field_id}' is not an open question.",
                status_code=status.HTTP_400_BAD_REQUEST,
                code="invalid_answer_target",
            )

    updated_fields: list[ParsedField] = []
    for raw_field in brief.fields:
        field_copy = dict(raw_field)
        field_id = str(field_copy.get("id"))
        if field_id in answers_by_field:
            answer_text = answers_by_field[field_id]
            field_copy["value"] = answer_text
            field_copy["state"] = "CONFIRMED"
            field_copy["source"] = answer_text
            field_copy["question"] = None
            field_copy["note"] = None
        updated_fields.append(ParsedField.model_validate(field_copy))

    new_score, new_questions_left = compute_score(updated_fields)
    brief.fields = [field.model_dump() for field in updated_fields]
    brief.score = new_score
    brief.questions_left = new_questions_left

    db.add(brief)
    db.commit()
    db.refresh(brief)
    return brief


@router.patch(
    "/briefs/{brief_id}",
    response_model=BriefDetail,
    status_code=status.HTTP_200_OK,
    summary="Update a saved brief and recompute score server-side",
)
def update_brief(
    brief_id: int,
    payload: BriefUpdate,
    db: Session = Depends(get_db),
) -> Brief:
    """Update a saved brief's fields and recompute completeness score and questions_left."""
    brief = _get_brief_or_404(brief_id, db)
    new_score, new_questions_left = compute_score(payload.fields)
    if payload.title and payload.title.strip():
        brief.title = payload.title.strip()
    brief.fields = [field.model_dump() for field in payload.fields]
    brief.score = new_score
    brief.questions_left = new_questions_left

    db.add(brief)
    db.commit()
    db.refresh(brief)
    return brief


@router.post(
    "/briefs/{brief_id}/chat",
    response_model=BriefChatResponse,
    status_code=status.HTTP_200_OK,
    summary="Ask follow-up AI questions about a saved brief",
)
async def chat_with_brief(
    brief_id: int,
    payload: BriefChatRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BriefChatResponse:
    """Ask Gemini about a brief and return validated unconfirmed suggestions without mutating the brief."""
    brief = _get_brief_or_404(brief_id, db)
    return await chat_about_brief(
        brief=brief,
        message=payload.message,
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        history=payload.history,
    )


@router.delete(
    "/briefs/{brief_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete a saved brief",
)
def delete_brief(brief_id: int, db: Session = Depends(get_db)) -> dict[str, int | bool]:
    """Delete a saved brief by id."""
    brief = _get_brief_or_404(brief_id, db)
    db.delete(brief)
    db.commit()
    return {"deleted": True, "id": brief_id}
