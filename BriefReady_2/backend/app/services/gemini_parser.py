"""Gemini-powered brief extraction with strict server-side validation and scoring."""

import json
import logging
from typing import Any

import httpx
from fastapi import status

from app.schemas.parse import ParsedField, ParseResponse
from app.utils.exceptions import AppException

logger = logging.getLogger("briefready.services.gemini_parser")

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

GEMINI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "required": ["fields"],
    "properties": {
        "fields": {
            "type": "ARRAY",
            "minItems": 7,
            "description": (
                "Complete fixed list of brief fields for the detected project type. "
                "For website/landing page/e-commerce: MUST include ALL 9 slots — projectType, business, "
                "customers, feature(s) (or features), bookingDetails/featureDetails, pages, style, budget, launchDate. "
                "For generic app: include platform + screens (pages) + feature details. "
                "For logo/poster: MUST include all 7 slots — projectType, business, customers, deliverables, style, budget, launchDate."
            ),
            "items": {
                "type": "OBJECT",
                "required": [
                    "id",
                    "section",
                    "label",
                    "value",
                    "state",
                    "source",
                    "question",
                    "note",
                ],
                "properties": {
                    "id": {
                        "type": "STRING",
                        "enum": [
                            "projectType",
                            "platform",
                            "business",
                            "customers",
                            "booking",
                            "payment",
                            "contactForm",
                            "gallery",
                            "blog",
                            "auth",
                            "search",
                            "map",
                            "chat",
                            "features",
                            "bookingDetails",
                            "featureDetails",
                            "pages",
                            "deliverables",
                            "style",
                            "budget",
                            "launchDate",
                        ],
                    },
                    "section": {
                        "type": "STRING",
                        "enum": [
                            "Project goal",
                            "Business",
                            "Features",
                            "Pages & content",
                            "Style direction",
                            "Budget",
                            "Timeline",
                        ],
                    },
                    "label": {"type": "STRING"},
                    "value": {"type": "STRING"},
                    "state": {
                        "type": "STRING",
                        "enum": ["CONFIRMED", "ASSUMED", "MISSING"],
                    },
                    "source": {"type": "STRING", "nullable": True},
                    "question": {"type": "STRING", "nullable": True},
                    "note": {"type": "STRING", "nullable": True},
                },
            },
        }
    },
}

SYSTEM_PROMPT = (
    "You extract a structured freelancer project brief from a raw client message.\n"
    "You MUST return the complete fixed field list for the detected project type — NEVER drop fields, "
    "NEVER merge separate fields, and NEVER invent extra field IDs outside the schema.\n\n"
    "Fixed field lists by project type (every field MUST be present with a state, even when MISSING):\n"
    "A) Website / Web app / Landing page / E-commerce store (at least 9 fields):\n"
    "  1. id='projectType', section='Project goal', label='Project type' (e.g. Website, Landing page, Web app, E-commerce store)\n"
    "  2. id='business', section='Business', label='Business' (ONLY the business/organization type, e.g. Boutique — NEVER merge into projectType)\n"
    "  3. id='customers', section='Business', label='Target customers'\n"
    "  4. Features (section='Features', label='Feature'): output one CONFIRMED field per mentioned feature "
    "(booking, payment, contactForm, gallery, blog, auth, search, map, chat); if NO feature is mentioned, output id='features', label='Features needed' as MISSING.\n"
    "  5. Feature details (section='Features'): if booking is mentioned, ALWAYS output id='bookingDetails', label='Booking details' "
    "(MISSING unless exact booking flow/rules are stated); if other features lack scope details or no feature details are stated, output id='featureDetails', label='Feature details' as MISSING.\n"
    "  6. id='pages', section='Pages & content', label='Pages needed' (or 'Screens needed' for an app)\n"
    "  7. id='style', section='Style direction', label='Style'\n"
    "  8. id='budget', section='Budget', label='Budget'\n"
    "  9. id='launchDate', section='Timeline', label='Launch date'\n"
    "B) Generic 'app' (when mobile vs web is not specified): include all fields in A PLUS id='platform', section='Project goal', label='App platform' as MISSING.\n"
    "C) Logo / Poster (7 fields): projectType, business, customers, id='deliverables' (section='Pages & content', label='Usage & deliverables'), style, budget, launchDate.\n\n"
    "Three-state rules:\n"
    "1. CONFIRMED: ONLY when exact words support the field. `source` MUST be an exact verbatim substring copied from the input text (no extra quotes).\n"
    "2. ASSUMED: for subjective or inferred interpretations. Any style word (premium, modern, minimal, bold, elegant, colourful, traditional) is ALWAYS ASSUMED, never CONFIRMED. Set `source` to the exact style phrase and provide a concise `note` explaining what is unclear.\n"
    "3. MISSING: for every field in the fixed list not stated in the input. Set `value` to \"\", `source` to null, `note` to null, and provide one plain-language `question` for the client.\n"
    "4. Never invent facts. Never output a score."
)


def _strip_outer_quotes(text: str | None) -> str | None:
    """Remove decorative outer quotes if present around a source phrase."""
    if text is None:
        return None
    cleaned = text.strip()
    if len(cleaned) >= 2 and (
        (cleaned[0] == "\u201c" and cleaned[-1] == "\u201d")
        or (cleaned[0] == '"' and cleaned[-1] == '"')
        or (cleaned[0] == "'" and cleaned[-1] == "'")
    ):
        cleaned = cleaned[1:-1].strip()
    return cleaned or None


def compute_score(fields: list[ParsedField]) -> tuple[int, int]:
    """Compute completeness score and questions_left using the canonical frontend rule."""
    missing_count = sum(1 for field in fields if field.state == "MISSING")
    assumed_count = sum(1 for field in fields if field.state == "ASSUMED")
    score = max(0, min(100, 100 - (missing_count * 7) - (assumed_count * 3)))
    return score, missing_count


def validate_and_score_fields(
    raw_fields: list[ParsedField],
    request_text: str,
) -> ParseResponse:
    """Enforce verbatim-source validation on CONFIRMED fields and compute score server-side."""
    validated: list[ParsedField] = []

    for field in raw_fields:
        cleaned_source = _strip_outer_quotes(field.source)

        if field.state == "CONFIRMED":
            # A CONFIRMED field is only valid when its source phrase appears verbatim in request_text.
            if cleaned_source and cleaned_source in request_text:
                validated.append(
                    ParsedField(
                        id=field.id,
                        section=field.section,
                        label=field.label,
                        value=field.value,
                        state="CONFIRMED",
                        source=cleaned_source,
                        question=None,
                        note=field.note,
                    )
                )
            else:
                downgrade_note = (
                    field.note.strip()
                    if field.note and field.note.strip()
                    else "Downgraded from CONFIRMED: source phrase was not found verbatim in the original request."
                )
                validated.append(
                    ParsedField(
                        id=field.id,
                        section=field.section,
                        label=field.label,
                        value=field.value,
                        state="ASSUMED",
                        source=cleaned_source,
                        question=None,
                        note=downgrade_note,
                    )
                )
        elif field.state == "ASSUMED":
            assumed_note = (
                field.note.strip()
                if field.note and field.note.strip()
                else "Inferred from the client message — please confirm."
            )
            validated.append(
                ParsedField(
                    id=field.id,
                    section=field.section,
                    label=field.label,
                    value=field.value,
                    state="ASSUMED",
                    source=cleaned_source,
                    question=None,
                    note=assumed_note,
                )
            )
        else:
            missing_question = (
                field.question.strip()
                if field.question and field.question.strip()
                else f"Could you clarify {field.label.lower()}?"
            )
            validated.append(
                ParsedField(
                    id=field.id,
                    section=field.section,
                    label=field.label,
                    value="",
                    state="MISSING",
                    source=None,
                    question=missing_question,
                    note=None,
                )
            )

    score, questions_left = compute_score(validated)
    return ParseResponse(fields=validated, score=score, questions_left=questions_left)


async def call_gemini_json(
    system_prompt: str,
    user_text: str,
    response_schema: dict[str, Any],
    api_key: str | None,
    model: str = DEFAULT_GEMINI_MODEL,
    contents: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Call Google Gemini generateContent with structured JSON schema and return parsed JSON."""
    if not api_key or not api_key.strip():
        raise AppException(
            message="Gemini API key is not configured.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gemini_unavailable",
        )

    endpoint = f"{GEMINI_API_BASE}/{model}:generateContent"
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents if contents is not None else [{"parts": [{"text": user_text}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": response_schema,
        },
    }

    headers = {
        "x-goog-api-key": api_key.strip(),
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(endpoint, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("Gemini request failed: %s", exc.__class__.__name__)
        raise AppException(
            message="Gemini parsing service is temporarily unreachable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gemini_unavailable",
        ) from exc

    if response.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        logger.warning("Gemini rate limit reached (429)")
        raise AppException(
            message="Gemini parsing service rate limit reached.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gemini_unavailable",
        )

    if response.status_code != status.HTTP_200_OK:
        logger.warning("Gemini returned non-200 status: %s", response.status_code)
        raise AppException(
            message="Gemini parsing service returned an error.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gemini_unavailable",
        )

    try:
        body = response.json()
        content = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed_json = json.loads(content)
        if not isinstance(parsed_json, dict):
            raise ValueError("Expected JSON object from Gemini.")
        return parsed_json
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        logger.warning("Gemini response payload could not be parsed: %s", exc.__class__.__name__)
        raise AppException(
            message="Gemini parsing service returned an invalid response.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gemini_unavailable",
        ) from exc


async def parse_with_gemini(
    request_text: str,
    api_key: str | None,
    model: str = DEFAULT_GEMINI_MODEL,
) -> ParseResponse:
    """Call Google Gemini generateContent with structured JSON schema and validate the brief."""
    parsed_json = await call_gemini_json(
        system_prompt=SYSTEM_PROMPT,
        user_text=request_text,
        response_schema=GEMINI_RESPONSE_SCHEMA,
        api_key=api_key,
        model=model,
    )
    try:
        raw_fields = [ParsedField.model_validate(item) for item in parsed_json["fields"]]
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("Gemini response fields could not be validated: %s", exc.__class__.__name__)
        raise AppException(
            message="Gemini parsing service returned an invalid response.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="gemini_unavailable",
        ) from exc

    return validate_and_score_fields(raw_fields, request_text)
