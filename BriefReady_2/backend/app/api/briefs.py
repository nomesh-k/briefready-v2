"""CRUD and client-link endpoints for persisted briefs in SQLite."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db
from app.models.brief import Brief, BriefVersion
from app.schemas.ambiguity import AmbiguityResponse
from app.schemas.brief import (
    BriefChatRequest,
    BriefChatResponse,
    BriefCreate,
    BriefDetail,
    BriefPdfRequest,
    BriefQuestionsResponse,
    BriefSummary,
    BriefUpdate,
    BriefVersionDetail,
    ClientAnswersRequest,
    OpenQuestion,
    ScopeBaselineRequest,
    ScopeCreepRequest,
    ScopeCreepResponse,
    derive_brief_title,
)
from app.schemas.estimate import EstimateResponse
from app.schemas.parse import ParsedField
from app.services.estimator import estimate_from_fields
from app.services.gemini_ambiguity import simulate_ambiguities
from app.services.gemini_chat import chat_about_brief
from app.services.gemini_parser import compute_score
from app.services.pdf_exporter import build_brief_pdf, build_pdf_filename
from app.services.scope_creep import detect_scope_creep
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


def _next_version_number(brief_id: int, db: Session) -> int:
    """Return the next sequential 1-based version number for a brief."""
    latest = (
        db.query(func.max(BriefVersion.version_number))
        .filter(BriefVersion.brief_id == brief_id)
        .scalar()
    )
    return int(latest or 0) + 1


def _record_brief_version(brief: Brief, change_note: str, db: Session) -> BriefVersion:
    """Append an immutable version snapshot for the current brief state."""
    version = BriefVersion(
        brief_id=brief.id,
        version_number=_next_version_number(brief.id, db),
        title=brief.title,
        request_text=brief.request_text,
        fields=[dict(field) for field in brief.fields],
        score=brief.score,
        questions_left=brief.questions_left,
        change_note=(change_note.strip() or "Brief updated")[:255],
    )
    db.add(version)
    return version


def _infer_change_note(
    old_fields: list[dict],
    new_fields: list[dict],
    old_title: str,
    new_title: str,
) -> str:
    """Derive a concise change summary when PATCH /briefs/{id} omits change_note."""
    old_by_id = {str(f.get("id")): f for f in old_fields}
    new_by_id = {str(f.get("id")): f for f in new_fields}

    for fid, old_f in old_by_id.items():
        if fid not in new_by_id:
            return f"Assumption removed: {old_f.get('label') or fid}"

    for fid, new_f in new_by_id.items():
        old_f = old_by_id.get(fid)
        label = str(new_f.get("label") or fid)
        if old_f is None:
            return f"Field added: {label}"
        if old_f != new_f:
            old_state = old_f.get("state")
            new_state = new_f.get("state")
            new_source = str(new_f.get("source") or "").strip().lower()
            if old_state != "ASSUMED" and new_state == "ASSUMED" and new_source == "ai suggestion":
                return f"AI suggestion accepted: {label}"
            if old_state == "ASSUMED" and new_state == "CONFIRMED":
                return f"Assumption confirmed: {label}"
            if old_state == "MISSING" and new_state == "CONFIRMED":
                return f"Client answered: {label}"
            return f"Field edited: {label}"

    if new_title != old_title:
        return "Title updated"
    return "Brief updated"


@router.post(
    "/briefs",
    response_model=BriefDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Save a brief",
)
def create_brief(payload: BriefCreate, db: Session = Depends(get_db)) -> Brief:
    """Persist a structured brief in SQLite, record version 1, and return it."""
    resolved_title = (
        payload.title.strip()[:255]
        if payload.title and payload.title.strip()
        else derive_brief_title(payload.fields)
    )
    baseline_fields_data = None
    baseline_h_min = None
    baseline_h_max = None
    baseline_rate = None
    baseline_set_at = None
    if payload.baseline is not None and payload.baseline.fields:
        base_est = estimate_from_fields(
            fields=payload.baseline.fields,
            hourly_rate=payload.baseline.hourly_rate,
            title=resolved_title,
        )
        if base_est.can_estimate and base_est.hours_min is not None and base_est.hours_max is not None:
            baseline_fields_data = [field.model_dump() for field in payload.baseline.fields]
            baseline_h_min = base_est.hours_min
            baseline_h_max = base_est.hours_max
            baseline_rate = payload.baseline.hourly_rate
            baseline_set_at = payload.baseline.set_at or datetime.now(timezone.utc)

    brief = Brief(
        title=resolved_title,
        request_text=payload.request_text,
        fields=[field.model_dump() for field in payload.fields],
        score=payload.score,
        questions_left=payload.questions_left,
        baseline_fields=baseline_fields_data,
        baseline_hours_min=baseline_h_min,
        baseline_hours_max=baseline_h_max,
        baseline_hourly_rate=baseline_rate,
        baseline_set_at=baseline_set_at,
    )
    db.add(brief)
    db.flush()
    _record_brief_version(brief, "Initial brief saved", db)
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


@router.post(
    "/scope-creep",
    response_model=ScopeCreepResponse,
    status_code=status.HTTP_200_OK,
    summary="Detect scope creep between baseline fields and current fields",
)
def check_scope_creep_stateless(payload: ScopeCreepRequest) -> ScopeCreepResponse:
    """Compare current brief fields against a draft/offline baseline deterministically."""
    return detect_scope_creep(
        baseline_fields=payload.baseline_fields,
        current_fields=payload.current_fields,
        hourly_rate=payload.hourly_rate,
        title=payload.title,
        baseline_set_at=payload.baseline_set_at,
    )


@router.get(
    "/briefs/{brief_id}/scope-creep",
    response_model=ScopeCreepResponse,
    status_code=status.HTTP_200_OK,
    summary="Check scope creep for a saved brief against its stored baseline",
)
def get_brief_scope_creep(
    brief_id: int,
    hourly_rate: int = Query(default=1000, ge=1, le=1_000_000),
    db: Session = Depends(get_db),
) -> ScopeCreepResponse:
    """Compare a saved brief's current fields against its persisted scope baseline."""
    brief = _get_brief_or_404(brief_id, db)
    current_fields = [ParsedField.model_validate(item) for item in brief.fields]
    baseline_fields = (
        [ParsedField.model_validate(item) for item in brief.baseline_fields]
        if brief.baseline_fields
        else None
    )
    return detect_scope_creep(
        baseline_fields=baseline_fields,
        current_fields=current_fields,
        hourly_rate=hourly_rate,
        title=brief.title,
        baseline_set_at=brief.baseline_set_at,
    )


@router.post(
    "/briefs/{brief_id}/baseline",
    response_model=ScopeCreepResponse,
    status_code=status.HTTP_200_OK,
    summary="Set or reset the scope baseline for a saved brief",
)
def set_or_reset_brief_baseline(
    brief_id: int,
    payload: ScopeBaselineRequest,
    db: Session = Depends(get_db),
) -> ScopeCreepResponse:
    """Set the initial baseline (if unset) or explicitly reset it to the current brief state."""
    brief = _get_brief_or_404(brief_id, db)
    current_fields = [ParsedField.model_validate(item) for item in brief.fields]

    if payload.reset or not brief.baseline_fields:
        est = estimate_from_fields(
            fields=current_fields,
            hourly_rate=payload.hourly_rate,
            title=brief.title,
        )
        if not est.can_estimate or est.hours_min is None or est.hours_max is None:
            if payload.reset:
                raise AppException(
                    message=est.unavailable_reason or "Generate an estimate first to set the scope baseline.",
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code="baseline_requires_estimate",
                )
            return detect_scope_creep(
                baseline_fields=None,
                current_fields=current_fields,
                hourly_rate=payload.hourly_rate,
                title=brief.title,
            )

        brief.baseline_fields = [field.model_dump() for field in current_fields]
        brief.baseline_hours_min = est.hours_min
        brief.baseline_hours_max = est.hours_max
        brief.baseline_hourly_rate = payload.hourly_rate
        brief.baseline_set_at = datetime.now(timezone.utc)
        db.add(brief)
        db.commit()
        db.refresh(brief)

    baseline_fields = [ParsedField.model_validate(item) for item in (brief.baseline_fields or [])]
    return detect_scope_creep(
        baseline_fields=baseline_fields,
        current_fields=current_fields,
        hourly_rate=payload.hourly_rate,
        title=brief.title,
        baseline_set_at=brief.baseline_set_at,
    )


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
    "/briefs/{brief_id}/pdf",
    status_code=status.HTTP_200_OK,
    summary="Export a saved brief as a downloadable PDF",
)
def export_saved_brief_pdf(
    brief_id: int,
    hourly_rate: int = Query(default=1000, ge=1, le=1_000_000),
    db: Session = Depends(get_db),
) -> Response:
    """Render and return a clean PDF document for the saved brief's current state."""
    brief = _get_brief_or_404(brief_id, db)
    parsed_fields = [ParsedField.model_validate(item) for item in brief.fields]
    estimate = estimate_from_fields(fields=parsed_fields, hourly_rate=hourly_rate, title=brief.title)
    pdf_bytes = build_brief_pdf(
        title=brief.title,
        request_text=brief.request_text,
        fields=parsed_fields,
        score=brief.score,
        questions_left=brief.questions_left,
        estimate=estimate,
        created_at=brief.updated_at or brief.created_at,
    )
    filename = build_pdf_filename(brief.title)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/briefs/pdf",
    status_code=status.HTTP_200_OK,
    summary="Export an unsaved draft brief as a downloadable PDF",
)
def export_draft_brief_pdf(payload: BriefPdfRequest) -> Response:
    """Render and return a clean PDF document for an unsaved draft brief."""
    resolved_title = (
        payload.title.strip()
        if payload.title and payload.title.strip()
        else derive_brief_title(payload.fields)
    )
    score, questions_left = compute_score(payload.fields)
    estimate = estimate_from_fields(
        fields=payload.fields,
        hourly_rate=payload.hourly_rate,
        title=resolved_title,
    )
    pdf_bytes = build_brief_pdf(
        title=resolved_title,
        request_text=payload.request_text,
        fields=payload.fields,
        score=score,
        questions_left=questions_left,
        estimate=estimate,
    )
    filename = build_pdf_filename(resolved_title)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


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
    answered_labels: list[str] = []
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
            answered_labels.append(str(field_copy.get("label") or field_id))
        updated_fields.append(ParsedField.model_validate(field_copy))

    new_score, new_questions_left = compute_score(updated_fields)
    brief.fields = [field.model_dump() for field in updated_fields]
    brief.score = new_score
    brief.questions_left = new_questions_left

    db.add(brief)
    _record_brief_version(brief, f"Client answered: {', '.join(answered_labels)}", db)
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
    """Update a saved brief's fields, recompute score, and record a version when changed."""
    brief = _get_brief_or_404(brief_id, db)
    old_fields = [dict(field) for field in brief.fields]
    old_title = brief.title
    new_fields_dicts = [field.model_dump() for field in payload.fields]
    new_title = payload.title.strip()[:255] if payload.title and payload.title.strip() else brief.title

    new_score, new_questions_left = compute_score(payload.fields)
    brief.title = new_title
    brief.fields = new_fields_dicts
    brief.score = new_score
    brief.questions_left = new_questions_left

    db.add(brief)
    if new_fields_dicts != old_fields or new_title != old_title:
        note = (
            payload.change_note.strip()
            if payload.change_note and payload.change_note.strip()
            else _infer_change_note(old_fields, new_fields_dicts, old_title, new_title)
        )
        _record_brief_version(brief, note, db)
    db.commit()
    db.refresh(brief)
    return brief


@router.get(
    "/briefs/{brief_id}/versions",
    response_model=list[BriefVersionDetail],
    status_code=status.HTTP_200_OK,
    summary="List version snapshots for a saved brief",
)
def list_brief_versions(brief_id: int, db: Session = Depends(get_db)) -> list[BriefVersion]:
    """Return all saved versions for a brief ordered newest first."""
    _get_brief_or_404(brief_id, db)
    return (
        db.query(BriefVersion)
        .filter(BriefVersion.brief_id == brief_id)
        .order_by(BriefVersion.version_number.desc(), BriefVersion.id.desc())
        .all()
    )


@router.post(
    "/briefs/{brief_id}/versions/{version_id}/restore",
    response_model=BriefDetail,
    status_code=status.HTTP_200_OK,
    summary="Restore a saved brief to an earlier version",
)
def restore_brief_version(
    brief_id: int,
    version_id: int,
    db: Session = Depends(get_db),
) -> Brief:
    """Copy a historical version's fields into the current brief and record a new version."""
    brief = _get_brief_or_404(brief_id, db)
    version = (
        db.query(BriefVersion)
        .filter(BriefVersion.brief_id == brief_id, BriefVersion.id == version_id)
        .first()
    )
    if version is None:
        raise AppException(
            message="Version not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            code="brief_version_not_found",
        )

    restored_fields = [ParsedField.model_validate(item) for item in version.fields]
    new_score, new_questions_left = compute_score(restored_fields)
    brief.title = version.title
    brief.fields = [field.model_dump() for field in restored_fields]
    brief.score = new_score
    brief.questions_left = new_questions_left

    db.add(brief)
    _record_brief_version(brief, f"Restored from v{version.version_number}", db)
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
