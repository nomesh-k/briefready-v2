"""Tests for AI ambiguity simulator service and API endpoints."""

from collections.abc import Generator
import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.database import Base, get_db
from app.main import app


def _boutique_payload() -> dict:
    return {
        "title": "Boutique Website",
        "request_text": "I need a website for my boutique, something premium, with online booking.",
        "fields": [
            {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Website", "state": "CONFIRMED", "source": "website"},
            {"id": "business", "section": "Business", "label": "Business", "value": "Boutique", "state": "CONFIRMED", "source": "for my boutique"},
            {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "question": "Who are your target customers?"},
            {"id": "booking", "section": "Features", "label": "Feature", "value": "Online booking", "state": "CONFIRMED", "source": "online booking"},
            {"id": "bookingDetails", "section": "Features", "label": "Booking details", "value": "", "state": "MISSING", "question": "What does booking involve?"},
            {"id": "pages", "section": "Pages & content", "label": "Pages needed", "value": "", "state": "MISSING", "question": "Which pages do you need?"},
            {"id": "style", "section": "Style direction", "label": "Style", "value": "Premium — minimal, elegant layout", "state": "ASSUMED", "source": "premium", "note": "Subjective"},
            {"id": "budget", "section": "Budget", "label": "Budget", "value": "", "state": "MISSING", "question": "What is your budget?"},
            {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "", "state": "MISSING", "question": "Launch date?"},
        ],
    }


def _logo_payload() -> dict:
    return {
        "title": "Cafe Logo",
        "request_text": "Make a logo for my cafe. Budget 5000 rupees. Need it by next month.",
        "fields": [
            {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Logo", "state": "CONFIRMED", "source": "logo"},
            {"id": "business", "section": "Business", "label": "Business", "value": "Cafe", "state": "CONFIRMED", "source": "for my cafe"},
            {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "question": "Who are your target customers?"},
            {"id": "deliverables", "section": "Pages & content", "label": "Usage & deliverables", "value": "", "state": "MISSING", "question": "Where will the logo be used?"},
            {"id": "style", "section": "Style direction", "label": "Style", "value": "", "state": "MISSING", "question": "What look and feel do you want?"},
            {"id": "budget", "section": "Budget", "label": "Budget", "value": "5000 rupees", "state": "CONFIRMED", "source": "Budget 5000 rupees"},
            {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "By next month", "state": "CONFIRMED", "source": "by next month"},
        ],
    }


def _gemini_response(ambiguities: list[dict]) -> httpx.Response:
    return httpx.Response(
        status_code=200,
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": json.dumps({"ambiguities": ambiguities})}],
                        "role": "model",
                    }
                }
            ]
        },
    )


@pytest.fixture()
def db_client(tmp_path) -> Generator[TestClient, None, None]:
    """Provide a TestClient backed by an isolated temporary SQLite database."""
    db_path = tmp_path / "test_ambiguity.db"
    test_engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    def override_get_db() -> Generator[Session, None, None]:
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def test_website_brief_returns_at_least_three_ambiguities(db_client: TestClient) -> None:
    """Website brief returns >= 3 ambiguities, each with all 4 required fields."""
    mock_items = [
        {
            "unclear_point": "\"Premium\" — could mean dark luxury editorial or warm minimalist design.",
            "if_correct": "Design uses refined serif typography and generous whitespace that delights the boutique owner.",
            "if_wrong": "If they wanted bold high-fashion luxury instead of clean minimal, the layout feels off-brand and needs a redesign.",
            "clarify_question": "Can you share 2 or 3 boutique websites whose look and feel you love?",
            "related_field_id": "style",
        },
        {
            "unclear_point": "\"Online booking\" — could be a simple appointment request form or full calendar + payment sync.",
            "if_correct": "A lightweight slot picker with confirmation emails satisfies appointment bookings cleanly.",
            "if_wrong": "If they expected staff calendars, automated SMS reminders, and deposits, scope doubles mid-project.",
            "clarify_question": "Does online booking need live calendar sync and advance payment, or just appointment requests?",
            "related_field_id": "bookingDetails",
        },
        {
            "unclear_point": "Page count and store catalogue are unstated — unclear if products are browsable online.",
            "if_correct": "A 4–5 page showcase site with services and booking fits expectations.",
            "if_wrong": "If they also expect product catalog filtering and lookbooks, extra templates and hours are needed.",
            "clarify_question": "Which exact pages do you want on the site, and will you showcase products or just services?",
            "related_field_id": "pages",
        },
        {
            "unclear_point": "Incomplete item with blank if_wrong must be dropped.",
            "if_correct": "Some text",
            "if_wrong": "   ",
            "clarify_question": "Some question",
            "related_field_id": "nonexistentField",
        },
    ]

    app.dependency_overrides[get_settings] = lambda: Settings(gemini_api_key="test-key-placeholder")
    try:
        with patch(
            "app.services.gemini_parser.httpx.AsyncClient.post",
            new=AsyncMock(return_value=_gemini_response(mock_items)),
        ):
            resp = db_client.post("/api/ambiguities", json=_boutique_payload())
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is True
    assert len(data["ambiguities"]) == 3
    for item in data["ambiguities"]:
        assert item["unclear_point"].strip()
        assert item["if_correct"].strip()
        assert item["if_wrong"].strip()
        assert item["clarify_question"].strip()
    assert [item["related_field_id"] for item in data["ambiguities"]] == ["style", "bookingDetails", "pages"]


def test_different_brief_type_returns_different_ambiguities(db_client: TestClient) -> None:
    """A logo brief sends different context to Gemini and yields different ambiguities than a website brief."""
    boutique_items = [
        {
            "unclear_point": "\"Premium\" website aesthetic is subjective.",
            "if_correct": "Clean editorial boutique site matches client taste.",
            "if_wrong": "Client wants dramatic luxury styling and requests revisions.",
            "clarify_question": "Share 2 reference websites you like.",
            "related_field_id": "style",
        },
        {
            "unclear_point": "\"Online booking\" workflow depth is unspecified.",
            "if_correct": "Simple slot booking fits boutique needs.",
            "if_wrong": "Client needs multi-stylist scheduling and deposits.",
            "clarify_question": "Do clients pick specific staff or pay when booking?",
            "related_field_id": "bookingDetails",
        },
        {
            "unclear_point": "Website pages and product listings are unconfirmed.",
            "if_correct": "Standard 5-page informational site works.",
            "if_wrong": "Client expects dozens of dress listings.",
            "clarify_question": "Which pages and content sections do you need?",
            "related_field_id": "pages",
        },
    ]
    logo_items = [
        {
            "unclear_point": "Where the cafe logo will be used (cup sleeves, signage, social) is unstated.",
            "if_correct": "A versatile mark that works on signage and Instagram fits well.",
            "if_wrong": "Detailed artwork fails when stamped small on coffee cups or embroidered on aprons.",
            "clarify_question": "Where will you use the logo (shop signboard, coffee cups, packaging, social media)?",
            "related_field_id": "deliverables",
        },
        {
            "unclear_point": "Cafe visual style and vibe (cozy rustic vs. modern minimalist) are missing.",
            "if_correct": "Warm cafe typography appeals to local coffee lovers.",
            "if_wrong": "Client imagined a sleek specialty-roaster monochrome look and rejects warm concepts.",
            "clarify_question": "What mood should the logo convey — cozy, modern, vintage, or playful?",
            "related_field_id": "style",
        },
        {
            "unclear_point": "Number of concepts and revision rounds within the ₹5,000 budget is unstated.",
            "if_correct": "Two initial concepts with two revision rounds keeps work profitable.",
            "if_wrong": "Client expects unlimited concepts and full brand guidelines for ₹5,000.",
            "clarify_question": "Are you expecting just the primary logo files or also colour/font guidelines?",
            "related_field_id": "budget",
        },
    ]

    captured_prompts: list[str] = []

    async def fake_post(_self, _url: str, **kwargs) -> httpx.Response:
        body = kwargs.get("json") or {}
        prompt_text = body["contents"][0]["parts"][0]["text"]
        captured_prompts.append(prompt_text)
        if "Make a logo for my cafe" in prompt_text:
            return _gemini_response(logo_items)
        return _gemini_response(boutique_items)

    app.dependency_overrides[get_settings] = lambda: Settings(gemini_api_key="test-key-placeholder")
    try:
        with patch("app.services.gemini_parser.httpx.AsyncClient.post", new=fake_post):
            web_resp = db_client.post("/api/ambiguities", json=_boutique_payload())
            logo_resp = db_client.post("/api/ambiguities", json=_logo_payload())
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert web_resp.status_code == 200
    assert logo_resp.status_code == 200
    web_points = [a["unclear_point"] for a in web_resp.json()["ambiguities"]]
    logo_points = [a["unclear_point"] for a in logo_resp.json()["ambiguities"]]
    assert web_points != logo_points
    assert any("cafe" in p.lower() or "cup" in p.lower() for p in logo_points)
    assert len(captured_prompts) == 2
    assert "website for my boutique" in captured_prompts[0]
    assert "logo for my cafe" in captured_prompts[1]


def test_missing_or_empty_client_message_handled_without_inventing_ambiguities(db_client: TestClient) -> None:
    """Empty or missing request_text returns available=False and [] without calling Gemini or inventing items."""
    with patch("app.services.gemini_parser.httpx.AsyncClient.post", new=AsyncMock()) as mock_post:
        for empty_text in ("", "   ", None):
            resp = db_client.post(
                "/api/ambiguities",
                json={"request_text": empty_text, "fields": _boutique_payload()["fields"]},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["available"] is False
            assert data["ambiguities"] == []
            assert data["message"]
        mock_post.assert_not_called()


def test_ambiguities_returns_503_when_ai_unavailable(db_client: TestClient) -> None:
    """Missing API key or Gemini outage returns 503 so frontend never shows fake ambiguities."""
    app.dependency_overrides[get_settings] = lambda: Settings(gemini_api_key=None)
    try:
        no_key_resp = db_client.post("/api/ambiguities", json=_boutique_payload())
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert no_key_resp.status_code == 503
    assert no_key_resp.json()["error"]["code"] == "gemini_unavailable"

    app.dependency_overrides[get_settings] = lambda: Settings(gemini_api_key="test-key-placeholder")
    try:
        with patch(
            "app.services.gemini_parser.httpx.AsyncClient.post",
            new=AsyncMock(side_effect=httpx.ConnectError("simulated outage")),
        ):
            outage_resp = db_client.post("/api/ambiguities", json=_boutique_payload())
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert outage_resp.status_code == 503
    assert outage_resp.json()["error"]["code"] == "gemini_unavailable"


def test_saved_brief_ambiguities_endpoint(db_client: TestClient) -> None:
    """GET /api/briefs/{id}/ambiguities analyzes a persisted brief and 404s on unknown ids."""
    boutique = _boutique_payload()
    created = db_client.post(
        "/api/briefs",
        json={
            "request_text": boutique["request_text"],
            "fields": boutique["fields"],
            "score": 62,
            "questions_left": 5,
        },
    ).json()
    brief_id = created["id"]

    mock_items = [
        {
            "unclear_point": "Unclear 1",
            "if_correct": "Right 1",
            "if_wrong": "Wrong 1",
            "clarify_question": "Question 1?",
            "related_field_id": "style",
        },
        {
            "unclear_point": "Unclear 2",
            "if_correct": "Right 2",
            "if_wrong": "Wrong 2",
            "clarify_question": "Question 2?",
            "related_field_id": "bookingDetails",
        },
        {
            "unclear_point": "Unclear 3",
            "if_correct": "Right 3",
            "if_wrong": "Wrong 3",
            "clarify_question": "Question 3?",
            "related_field_id": "pages",
        },
    ]

    app.dependency_overrides[get_settings] = lambda: Settings(gemini_api_key="test-key-placeholder")
    try:
        with patch(
            "app.services.gemini_parser.httpx.AsyncClient.post",
            new=AsyncMock(return_value=_gemini_response(mock_items)),
        ):
            ok_resp = db_client.get(f"/api/briefs/{brief_id}/ambiguities")
            not_found = db_client.get("/api/briefs/999999/ambiguities")
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert ok_resp.status_code == 200
    assert ok_resp.json()["available"] is True
    assert len(ok_resp.json()["ambiguities"]) == 3
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "brief_not_found"


def test_transient_503_recovers_on_retry_with_increasing_delays(db_client: TestClient) -> None:
    """Transient Gemini 503 responses trigger increasing backoff retries and succeed when a retry returns 200."""
    mock_items = [
        {
            "unclear_point": "\"Premium\" boutique styling is subjective.",
            "if_correct": "Clean editorial layout delights the owner.",
            "if_wrong": "Luxury dark theme feels off-brand.",
            "clarify_question": "Share 2 reference sites you love.",
            "related_field_id": "style",
        },
        {
            "unclear_point": "\"Online booking\" rules are missing.",
            "if_correct": "Simple appointment slots suffice.",
            "if_wrong": "Staff calendars and deposits double scope.",
            "clarify_question": "Do customers pay a deposit when booking?",
            "related_field_id": "bookingDetails",
        },
        {
            "unclear_point": "Page count is unspecified.",
            "if_correct": "5-page brochure site fits.",
            "if_wrong": "Full catalog adds extra templates.",
            "clarify_question": "Which exact pages do you need?",
            "related_field_id": "pages",
        },
    ]

    transient_503 = httpx.Response(status_code=503, json={"error": {"message": "Temporary outage"}})
    call_sequence = AsyncMock(side_effect=[transient_503, transient_503, _gemini_response(mock_items)])
    sleep_delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleep_delays.append(delay)

    app.dependency_overrides[get_settings] = lambda: Settings(gemini_api_key="test-key-placeholder")
    try:
        with (
            patch("app.services.gemini_parser.httpx.AsyncClient.post", new=call_sequence),
            patch("app.services.gemini_ambiguity.asyncio.sleep", new=fake_sleep),
        ):
            resp = db_client.post("/api/ambiguities", json=_boutique_payload())
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert resp.status_code == 200
    data = resp.json()
    assert data["available"] is True
    assert len(data["ambiguities"]) == 3
    assert call_sequence.await_count == 3
    assert sleep_delays == [0.5, 1.0]
