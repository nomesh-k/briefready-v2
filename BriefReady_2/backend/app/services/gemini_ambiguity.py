"""Gemini-powered ambiguity simulator identifying scope risks in client briefs."""

import asyncio
import json
import logging
from typing import Any

from fastapi import status

from app.schemas.ambiguity import AmbiguityItem, AmbiguityResponse
from app.schemas.parse import ParsedField
from app.services.gemini_parser import DEFAULT_GEMINI_MODEL, call_gemini_json
from app.utils.exceptions import AppException

logger = logging.getLogger("briefready.services.gemini_ambiguity")

AMBIGUITY_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "required": ["ambiguities"],
    "properties": {
        "ambiguities": {
            "type": "ARRAY",
            "minItems": 3,
            "description": (
                "3 to 5 specific ambiguities found in the original client message and assumed/open brief fields."
            ),
            "items": {
                "type": "OBJECT",
                "required": [
                    "unclear_point",
                    "if_correct",
                    "if_wrong",
                    "clarify_question",
                    "related_field_id",
                ],
                "properties": {
                    "unclear_point": {"type": "STRING"},
                    "if_correct": {"type": "STRING"},
                    "if_wrong": {"type": "STRING"},
                    "clarify_question": {"type": "STRING"},
                    "related_field_id": {"type": "STRING", "nullable": True},
                },
            },
        }
    },
}

AMBIGUITY_SYSTEM_PROMPT = (
    "You are an experienced freelance project scoping advisor.\n"
    "Analyze the client's original message alongside the extracted brief fields (especially ASSUMED and MISSING fields).\n"
    "Identify 3 to 5 specific, high-impact ambiguities — unclear words, subjective adjectives, or unstated details "
    "in THIS specific client request that could significantly change the scope, design, or effort if guessed wrong.\n\n"
    "Rules:\n"
    "1. Every ambiguity MUST be grounded in THIS client message and brief (project type, business, features, style words, budget, or timeline). Never produce generic boilerplate.\n"
    "2. Write in clear, plain English for a freelancer:\n"
    "   - `unclear_point`: Name/quote the unclear phrase or open gap and explain why it can mean multiple things.\n"
    "   - `if_correct`: Describe what the work looks like and the positive outcome if the assumption is right.\n"
    "   - `if_wrong`: Describe the rework, mismatch, or scope problem if the assumption turns out wrong.\n"
    "   - `clarify_question`: Write the exact, concise question the freelancer should ask the client before starting.\n"
    "   - `related_field_id`: The matching field `id` from the brief if one applies, otherwise null.\n"
    "3. Return at least 3 distinct ambiguities when analyzing a real client request.\n"
)


AMBIGUITY_RETRY_DELAYS = (0.5, 1.0)


def _validate_ambiguities(
    raw_items: Any,
    known_field_ids: set[str],
) -> list[AmbiguityItem]:
    """Filter and validate AI-returned ambiguity items, dropping incomplete entries."""
    if not isinstance(raw_items, list):
        return []

    validated: list[AmbiguityItem] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        unclear_point = str(item.get("unclear_point") or "").strip()
        if_correct = str(item.get("if_correct") or "").strip()
        if_wrong = str(item.get("if_wrong") or "").strip()
        clarify_question = str(item.get("clarify_question") or "").strip()
        raw_field_id = item.get("related_field_id")
        related_field_id = str(raw_field_id).strip() if raw_field_id else None
        if related_field_id and related_field_id not in known_field_ids:
            related_field_id = None

        if not (unclear_point and if_correct and if_wrong and clarify_question):
            continue

        validated.append(
            AmbiguityItem(
                unclear_point=unclear_point,
                if_correct=if_correct,
                if_wrong=if_wrong,
                clarify_question=clarify_question,
                related_field_id=related_field_id,
            )
        )

    return validated[:6]


def _build_ambiguity_prompt(
    request_text: str,
    fields: list[ParsedField],
    title: str | None = None,
) -> str:
    """Build structured JSON context of the original message and brief fields for Gemini."""
    assumed_fields = [
        {"id": f.id, "label": f.label, "value": f.value, "source": f.source, "note": f.note}
        for f in fields
        if f.state == "ASSUMED"
    ]
    missing_fields = [
        {"id": f.id, "label": f.label, "question": f.question}
        for f in fields
        if f.state == "MISSING"
    ]
    confirmed_fields = [
        {"id": f.id, "label": f.label, "value": f.value, "source": f.source}
        for f in fields
        if f.state == "CONFIRMED"
    ]
    payload = {
        "title": title or "Project Brief",
        "original_client_message": request_text,
        "assumed_fields": assumed_fields,
        "missing_fields": missing_fields,
        "confirmed_fields": confirmed_fields,
    }
    return f"Analyze this brief for scope ambiguities:\n{json.dumps(payload, ensure_ascii=False)}"


async def simulate_ambiguities(
    request_text: str | None,
    fields: list[ParsedField],
    api_key: str | None,
    model: str = DEFAULT_GEMINI_MODEL,
    title: str | None = None,
) -> AmbiguityResponse:
    """Use Gemini to analyze the client message and assumed/open fields for ambiguities."""
    cleaned_text = (request_text or "").strip()
    if not cleaned_text:
        return AmbiguityResponse(
            available=False,
            message="Client message is missing — paste a request first to check ambiguities.",
            ambiguities=[],
        )

    prompt_text = _build_ambiguity_prompt(cleaned_text, fields, title=title)
    has_key = bool(api_key and api_key.strip())
    parsed_json: dict[str, Any] | None = None
    last_exc: AppException | None = None

    for attempt in range(len(AMBIGUITY_RETRY_DELAYS) + 1):
        try:
            parsed_json = await call_gemini_json(
                system_prompt=AMBIGUITY_SYSTEM_PROMPT,
                user_text=prompt_text,
                response_schema=AMBIGUITY_RESPONSE_SCHEMA,
                api_key=api_key,
                model=model,
            )
            break
        except AppException as exc:
            last_exc = exc
            if not has_key or exc.code != "gemini_unavailable" or attempt >= len(AMBIGUITY_RETRY_DELAYS):
                raise
            delay = AMBIGUITY_RETRY_DELAYS[attempt]
            logger.info("Retrying Gemini ambiguity check (attempt %d) after %.1fs", attempt + 2, delay)
            await asyncio.sleep(delay)

    if parsed_json is None:
        assert last_exc is not None
        raise last_exc

    known_ids = {f.id for f in fields if f.id}
    items = _validate_ambiguities(parsed_json.get("ambiguities"), known_ids)
    if not items:
        logger.warning("Gemini returned no valid ambiguities")
        raise AppException(
            message="AI ambiguity simulator returned no valid items.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gemini_unavailable",
        )

    return AmbiguityResponse(available=True, ambiguities=items)
