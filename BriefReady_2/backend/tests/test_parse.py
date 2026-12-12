"""Tests for POST /api/parse, Gemini validation layer, 429/503 fallback, and score consistency."""

import json
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from app.schemas.parse import ParsedField
from app.services.gemini_parser import compute_score, validate_and_score_fields

client = TestClient(app)


def _settings_with_key(api_key: str | None) -> Settings:
    return Settings(gemini_api_key=api_key)


def test_parse_returns_503_when_api_key_missing() -> None:
    """POST /api/parse returns 503 when GEMINI_API_KEY is not configured."""
    app.dependency_overrides[get_settings] = lambda: _settings_with_key(None)
    try:
        response = client.post(
            "/api/parse",
            json={"request_text": "I need a website for my boutique, something premium, with online booking."},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    payload = response.json()
    assert payload["error"]["code"] == "gemini_unavailable"


def test_parse_returns_503_when_gemini_call_fails() -> None:
    """POST /api/parse returns 503 when the Gemini HTTP request raises."""
    app.dependency_overrides[get_settings] = lambda: _settings_with_key("test-key-placeholder")
    try:
        with patch(
            "app.services.gemini_parser.httpx.AsyncClient.post",
            new=AsyncMock(side_effect=httpx.ConnectError("simulated network error")),
        ):
            response = client.post(
                "/api/parse",
                json={"request_text": "I need a website for my boutique."},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "gemini_unavailable"


def test_parse_returns_503_when_gemini_rate_limited() -> None:
    """POST /api/parse returns 503 when Gemini responds with HTTP 429 rate limit."""
    app.dependency_overrides[get_settings] = lambda: _settings_with_key("test-key-placeholder")
    try:
        rate_limit_resp = httpx.Response(status_code=429, json={"error": {"message": "Quota exceeded"}})
        with patch(
            "app.services.gemini_parser.httpx.AsyncClient.post",
            new=AsyncMock(return_value=rate_limit_resp),
        ):
            response = client.post(
                "/api/parse",
                json={"request_text": "I need a website for my boutique."},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "gemini_unavailable"


def test_validation_downgrades_confirmed_without_verbatim_source() -> None:
    """CONFIRMED fields whose source is missing or not verbatim in request_text are downgraded to ASSUMED."""
    request_text = "I need a website for my boutique, something premium, with online booking."
    raw_fields = [
        ParsedField(
            id="projectType",
            section="Project goal",
            label="Project type",
            value="Website",
            state="CONFIRMED",
            source="website",
        ),
        ParsedField(
            id="invented",
            section="Features",
            label="Feature",
            value="E-commerce checkout",
            state="CONFIRMED",
            source="online checkout",  # Not in request_text!
        ),
        ParsedField(
            id="noSource",
            section="Business",
            label="Business",
            value="Fashion Boutique",
            state="CONFIRMED",
            source=None,
        ),
        ParsedField(
            id="budget",
            section="Budget",
            label="Budget",
            value="",
            state="MISSING",
            question="What is your budget?",
        ),
    ]

    result = validate_and_score_fields(raw_fields, request_text)

    assert result.fields[0].state == "CONFIRMED"
    assert result.fields[0].source == "website"

    assert result.fields[1].state == "ASSUMED"
    assert result.fields[1].note

    assert result.fields[2].state == "ASSUMED"
    assert result.fields[2].note

    assert result.fields[3].state == "MISSING"
    # 1 MISSING (7) + 2 ASSUMED (6) => 100 - 13 = 87
    assert result.questions_left == 1
    assert result.score == 87


def test_parse_endpoint_three_messages_and_ignores_model_score() -> None:
    """POST /api/parse validates all 3 test messages from Gemini output and computes score server-side."""
    cases = [
        {
            "text": "I need a website for my boutique, something premium, with online booking.",
            "expected_score": 62,  # 5 missing, 1 assumed
            "expected_left": 5,
            "model_fields": [
                {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Website", "state": "CONFIRMED", "source": "website", "question": None, "note": None},
                {"id": "business", "section": "Business", "label": "Business", "value": "Boutique", "state": "CONFIRMED", "source": "for my boutique", "question": None, "note": None},
                {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "source": None, "question": "What kind of boutique is it, and who are your target customers?", "note": None},
                {"id": "booking", "section": "Features", "label": "Feature", "value": "Online booking", "state": "CONFIRMED", "source": "online booking", "question": None, "note": None},
                {"id": "bookingDetails", "section": "Features", "label": "Booking details", "value": "", "state": "MISSING", "source": None, "question": "What does online booking involve?", "note": None},
                {"id": "pages", "section": "Pages & content", "label": "Pages needed", "value": "", "state": "MISSING", "source": None, "question": "Which pages do you need?", "note": None},
                {"id": "style", "section": "Style direction", "label": "Style", "value": "Premium — minimal, elegant layout", "state": "ASSUMED", "source": "premium", "question": None, "note": "Premium is subjective — reference sites needed."},
                {"id": "budget", "section": "Budget", "label": "Budget", "value": "", "state": "MISSING", "source": None, "question": "What is your budget?", "note": None},
                {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "", "state": "MISSING", "source": None, "question": "By when do you want it live?", "note": None},
            ],
        },
        {
            "text": "Make a logo for my cafe. Budget 5000 rupees. Need it by next month.",
            "expected_score": 79,  # 3 missing, 0 assumed
            "expected_left": 3,
            "model_fields": [
                {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Logo", "state": "CONFIRMED", "source": "logo", "question": None, "note": None},
                {"id": "business", "section": "Business", "label": "Business", "value": "Cafe", "state": "CONFIRMED", "source": "for my cafe", "question": None, "note": None},
                {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "source": None, "question": "Who are your target customers?", "note": None},
                {"id": "deliverables", "section": "Pages & content", "label": "Usage & deliverables", "value": "", "state": "MISSING", "source": None, "question": "Where will the logo be used and which formats do you need?", "note": None},
                {"id": "style", "section": "Style direction", "label": "Style", "value": "", "state": "MISSING", "source": None, "question": "What look and feel do you want?", "note": None},
                {"id": "budget", "section": "Budget", "label": "Budget", "value": "5000 rupees", "state": "CONFIRMED", "source": "Budget 5000 rupees", "question": None, "note": None},
                {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "By next month", "state": "CONFIRMED", "source": "by next month", "question": None, "note": None},
            ],
        },
        {
            "text": "I want an app for my gym with class bookings and payment. Modern look.",
            "expected_score": 55,  # 6 missing, 1 assumed
            "expected_left": 6,
            "model_fields": [
                {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "App", "state": "CONFIRMED", "source": "app", "question": None, "note": None},
                {"id": "platform", "section": "Project goal", "label": "App platform", "value": "", "state": "MISSING", "source": None, "question": "Mobile app, web app, or both?", "note": None},
                {"id": "business", "section": "Business", "label": "Business", "value": "Gym", "state": "CONFIRMED", "source": "for my gym", "question": None, "note": None},
                {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "source": None, "question": "Who are your target customers?", "note": None},
                {"id": "booking", "section": "Features", "label": "Feature", "value": "Class bookings", "state": "CONFIRMED", "source": "class bookings", "question": None, "note": None},
                {"id": "bookingDetails", "section": "Features", "label": "Booking details", "value": "", "state": "MISSING", "source": None, "question": "What does class booking involve?", "note": None},
                {"id": "payment", "section": "Features", "label": "Feature", "value": "Payment", "state": "CONFIRMED", "source": "payment", "question": None, "note": None},
                {"id": "pages", "section": "Pages & content", "label": "Screens needed", "value": "", "state": "MISSING", "source": None, "question": "Which main screens do you need?", "note": None},
                {"id": "style", "section": "Style direction", "label": "Style", "value": "Modern — clean layout", "state": "ASSUMED", "source": "Modern look", "question": None, "note": "Modern is subjective."},
                {"id": "budget", "section": "Budget", "label": "Budget", "value": "", "state": "MISSING", "source": None, "question": "What is your budget?", "note": None},
                {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "", "state": "MISSING", "source": None, "question": "When do you want it ready?", "note": None},
            ],
        },
    ]

    app.dependency_overrides[get_settings] = lambda: _settings_with_key("test-key-placeholder")
    try:
        for case in cases:
            mock_response = httpx.Response(
                status_code=200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {
                                                "fields": case["model_fields"],
                                                "score": 99,  # Must be ignored by server
                                            }
                                        )
                                    }
                                ],
                                "role": "model",
                            }
                        }
                    ]
                },
            )
            with patch(
                "app.services.gemini_parser.httpx.AsyncClient.post",
                new=AsyncMock(return_value=mock_response),
            ):
                resp = client.post("/api/parse", json={"request_text": case["text"]})

            assert resp.status_code == 200
            data = resp.json()
            assert data["score"] == case["expected_score"]
            assert data["questions_left"] == case["expected_left"]
            assert compute_score([ParsedField.model_validate(f) for f in data["fields"]]) == (
                case["expected_score"],
                case["expected_left"],
            )
    finally:
        app.dependency_overrides.clear()


def test_parse_rejects_empty_and_oversized_request_text() -> None:
    """POST /api/parse rejects blank and oversized (>10,000 chars) request_text with 422."""
    for bad_text in ("", "   \n\t  ", "a" * 10_001, " " * 15_001):
        resp = client.post("/api/parse", json={"request_text": bad_text})
        assert resp.status_code == 422
        payload = resp.json()
        assert payload["error"]["code"] == "validation_error"


def test_parse_accepts_5000_chars_and_special_characters() -> None:
    """POST /api/parse handles 5,000-char text, emojis, quotes, <script> tags, and line breaks cleanly."""
    tricky_text = (
        'I need a "website" for my boutique\n'
        "<script>alert('xss')</script>\n"
        "🚀🔥💡 " + ("extra detail " * 400)
    )[:5000]
    assert len(tricky_text) == 5000

    mock_fields = [
        {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Website", "state": "CONFIRMED", "source": "website", "question": None, "note": None},
        {"id": "business", "section": "Business", "label": "Business", "value": "Boutique", "state": "CONFIRMED", "source": "for my boutique", "question": None, "note": None},
        {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "source": None, "question": "Who are your target customers?", "note": None},
        {"id": "features", "section": "Features", "label": "Features needed", "value": "", "state": "MISSING", "source": None, "question": "What features do you need?", "note": None},
        {"id": "featureDetails", "section": "Features", "label": "Feature details", "value": "", "state": "MISSING", "source": None, "question": "Any feature details?", "note": None},
        {"id": "pages", "section": "Pages & content", "label": "Pages needed", "value": "", "state": "MISSING", "source": None, "question": "Which pages do you need?", "note": None},
        {"id": "style", "section": "Style direction", "label": "Style", "value": "", "state": "MISSING", "source": None, "question": "What style do you want?", "note": None},
        {"id": "budget", "section": "Budget", "label": "Budget", "value": "", "state": "MISSING", "source": None, "question": "What is your budget?", "note": None},
        {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "", "state": "MISSING", "source": None, "question": "Launch date?", "note": None},
    ]
    mock_response = httpx.Response(
        status_code=200,
        json={"candidates": [{"content": {"parts": [{"text": json.dumps({"fields": mock_fields})}]}}]},
    )

    app.dependency_overrides[get_settings] = lambda: _settings_with_key("test-key-placeholder")
    try:
        with patch(
            "app.services.gemini_parser.httpx.AsyncClient.post",
            new=AsyncMock(return_value=mock_response),
        ):
            resp = client.post("/api/parse", json={"request_text": tricky_text})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    data = resp.json()
    assert data["score"] == 51  # 7 missing * 7 = 49 -> 51
    assert data["questions_left"] == 7
