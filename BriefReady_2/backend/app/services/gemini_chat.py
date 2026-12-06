"""Gemini-powered brief follow-up chat with strict suggestion validation."""

import json
from typing import Any

from fastapi import status

from app.models.brief import Brief
from app.schemas.brief import BriefChatHistoryTurn, BriefChatResponse, BriefChatSuggestion
from app.services.gemini_parser import DEFAULT_GEMINI_MODEL, call_gemini_json
from app.utils.exceptions import AppException

CHAT_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "required": ["answer", "suggestions"],
    "properties": {
        "answer": {"type": "STRING"},
        "suggestions": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["field_id", "proposed_value", "reason"],
                "properties": {
                    "field_id": {"type": "STRING"},
                    "proposed_value": {"type": "STRING"},
                    "reason": {"type": "STRING"},
                },
            },
        },
    },
}

CHAT_SYSTEM_PROMPT = (
    "You are a concise freelance project-brief advisor helping a freelancer review an open brief.\n"
    "Answer the freelancer's question in plain, practical language.\n"
    "You may also include field value suggestions in `suggestions`, strictly following these rules:\n"
    "1. NEVER create or invent a new field_id. You may ONLY target existing fields in the brief whose current state is MISSING or ASSUMED.\n"
    "2. NEVER target a field whose current state is CONFIRMED.\n"
    "3. Every suggestion is an unconfirmed AI proposal (never a confirmed fact). Keep `proposed_value` concise and ready to place in the brief field, and explain why in `reason`.\n"
    "4. Only include suggestions when directly helpful for answering the user's question; otherwise return an empty `suggestions` list.\n"
)


def validate_chat_suggestions(
    raw_suggestions: Any,
    brief_fields: list[dict[str, Any]],
) -> list[BriefChatSuggestion]:
    """Keep only suggestions targeting existing MISSING or ASSUMED fields with non-empty values."""
    if not isinstance(raw_suggestions, list):
        return []

    eligible_ids = {
        str(field["id"])
        for field in brief_fields
        if field.get("id") and field.get("state") in ("MISSING", "ASSUMED")
    }

    validated: list[BriefChatSuggestion] = []
    seen_ids: set[str] = set()

    for item in raw_suggestions:
        if not isinstance(item, dict):
            continue
        field_id = str(item.get("field_id") or "").strip()
        proposed_value = str(item.get("proposed_value") or "").strip()
        reason = str(item.get("reason") or "").strip()

        if not field_id or field_id not in eligible_ids or field_id in seen_ids:
            continue
        if not proposed_value:
            continue

        seen_ids.add(field_id)
        validated.append(
            BriefChatSuggestion(
                field_id=field_id,
                proposed_value=proposed_value,
                reason=reason or "AI-suggested option — confirm with the client before treating as fact.",
            )
        )

    return validated


def _build_brief_context_prompt(
    brief: Brief,
    message: str,
    history: list[BriefChatHistoryTurn],
) -> str:
    """Format brief fields, score, open questions, and chat history into a structured prompt."""
    open_questions = [
        {"field_id": field.get("id"), "label": field.get("label"), "question": field.get("question")}
        for field in brief.fields
        if field.get("state") == "MISSING" and str(field.get("question") or "").strip()
    ]
    eligible_ids = [
        str(field.get("id"))
        for field in brief.fields
        if field.get("id") and field.get("state") in ("MISSING", "ASSUMED")
    ]
    brief_context = {
        "title": brief.title,
        "request_text": brief.request_text,
        "score": brief.score,
        "questions_left": brief.questions_left,
        "fields": brief.fields,
        "open_questions": open_questions,
        "eligible_suggestion_field_ids": eligible_ids,
    }
    parts = [f"Brief context (JSON):\n{json.dumps(brief_context, ensure_ascii=False)}"]
    if history:
        formatted_history = "\n".join(
            f"{'Freelancer' if turn.role == 'user' else 'Advisor'}: {turn.text.strip()}"
            for turn in history[-8:]
            if turn.text.strip()
        )
        if formatted_history:
            parts.append(f"Prior conversation:\n{formatted_history}")
    parts.append(f"Freelancer question:\n{message}")
    return "\n\n".join(parts)


async def chat_about_brief(
    brief: Brief,
    message: str,
    api_key: str | None,
    model: str = DEFAULT_GEMINI_MODEL,
    history: list[BriefChatHistoryTurn] | None = None,
) -> BriefChatResponse:
    """Send brief context and user question to Gemini and validate returned suggestions."""
    prompt_text = _build_brief_context_prompt(brief, message, history or [])
    parsed_json = await call_gemini_json(
        system_prompt=CHAT_SYSTEM_PROMPT,
        user_text=prompt_text,
        response_schema=CHAT_RESPONSE_SCHEMA,
        api_key=api_key,
        model=model,
    )

    answer = str(parsed_json.get("answer") or "").strip()
    if not answer:
        raise AppException(
            message="Gemini returned an empty chat answer.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gemini_unavailable",
        )

    suggestions = validate_chat_suggestions(parsed_json.get("suggestions"), brief.fields)
    return BriefChatResponse(answer=answer, suggestions=suggestions)
