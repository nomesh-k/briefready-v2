"""Tests for SQLite brief persistence CRUD endpoints."""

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
from app.models.brief import BriefVersion


@pytest.fixture()
def db_client(tmp_path) -> Generator[TestClient, None, None]:
    """Provide a TestClient backed by an isolated temporary SQLite database."""
    db_path = tmp_path / "test_briefs.db"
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
        client = TestClient(app)
        client.session_local = TestSessionLocal  # type: ignore[attr-defined]
        yield client
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def test_save_list_get_and_delete_briefs(db_client: TestClient) -> None:
    """Save boutique + logo briefs, list newest first, reopen each, and delete one."""
    boutique_payload = {
        "request_text": "I need a website for my boutique, something premium, with online booking.",
        "score": 62,
        "questions_left": 5,
        "fields": [
            {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "website", "state": "CONFIRMED", "source": "website"},
            {"id": "business", "section": "Business", "label": "Business", "value": "boutique", "state": "CONFIRMED", "source": "boutique"},
            {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "question": "Who are your target customers?"},
            {"id": "booking", "section": "Features", "label": "Feature", "value": "online booking", "state": "CONFIRMED", "source": "online booking"},
            {"id": "bookingDetails", "section": "Features", "label": "Booking details", "value": "", "state": "MISSING", "question": "What does booking involve?"},
            {"id": "pages", "section": "Pages & content", "label": "Pages needed", "value": "", "state": "MISSING", "question": "Which pages do you need?"},
            {"id": "style", "section": "Style direction", "label": "Style", "value": "premium", "state": "ASSUMED", "source": "premium", "note": "Unclear"},
            {"id": "budget", "section": "Budget", "label": "Budget", "value": "", "state": "MISSING", "question": "What is your budget?"},
            {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "", "state": "MISSING", "question": "Launch date?"},
        ],
    }

    logo_payload = {
        "request_text": "Make a logo for my cafe. Budget 5000 rupees. Need it by next month.",
        "score": 79,
        "questions_left": 3,
        "fields": [
            {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Logo", "state": "CONFIRMED", "source": "logo"},
            {"id": "business", "section": "Business", "label": "Business", "value": "Cafe", "state": "CONFIRMED", "source": "for my cafe"},
            {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "question": "Who are your target customers?"},
            {"id": "deliverables", "section": "Pages & content", "label": "Usage & deliverables", "value": "", "state": "MISSING", "question": "Where will it be used?"},
            {"id": "style", "section": "Style direction", "label": "Style", "value": "", "state": "MISSING", "question": "Style?"},
            {"id": "budget", "section": "Budget", "label": "Budget", "value": "5000 rupees", "state": "CONFIRMED", "source": "Budget 5000 rupees"},
            {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "By next month", "state": "CONFIRMED", "source": "by next month"},
        ],
    }

    r1 = db_client.post("/api/briefs", json=boutique_payload)
    assert r1.status_code == 201
    b1 = r1.json()
    assert b1["title"] == "Boutique Website"
    assert b1["score"] == 62
    assert b1["questions_left"] == 5

    r2 = db_client.post("/api/briefs", json=logo_payload)
    assert r2.status_code == 201
    b2 = r2.json()
    assert b2["title"] == "Cafe Logo"
    assert b2["score"] == 79
    assert b2["questions_left"] == 3

    listing = db_client.get("/api/briefs")
    assert listing.status_code == 200
    items = listing.json()
    assert [item["id"] for item in items] == [b2["id"], b1["id"]]
    assert [item["title"] for item in items] == ["Cafe Logo", "Boutique Website"]

    g1 = db_client.get(f"/api/briefs/{b1['id']}")
    assert g1.status_code == 200
    assert g1.json()["fields"] == b1["fields"]
    assert g1.json()["score"] == 62
    assert g1.json()["questions_left"] == 5

    g2 = db_client.get(f"/api/briefs/{b2['id']}")
    assert g2.status_code == 200
    assert g2.json()["fields"] == b2["fields"]
    assert g2.json()["score"] == 79
    assert g2.json()["questions_left"] == 3

    d1 = db_client.delete(f"/api/briefs/{b1['id']}")
    assert d1.status_code == 200
    assert d1.json() == {"deleted": True, "id": b1["id"]}

    missing = db_client.get(f"/api/briefs/{b1['id']}")
    assert missing.status_code == 404


def _sample_boutique_payload() -> dict:
    return {
        "request_text": "I need a website for my boutique, something premium, with online booking.",
        "score": 62,
        "questions_left": 5,
        "fields": [
            {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "website", "state": "CONFIRMED", "source": "website"},
            {"id": "business", "section": "Business", "label": "Business", "value": "boutique", "state": "CONFIRMED", "source": "boutique"},
            {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "question": "Who are your target customers?"},
            {"id": "booking", "section": "Features", "label": "Feature", "value": "online booking", "state": "CONFIRMED", "source": "online booking"},
            {"id": "bookingDetails", "section": "Features", "label": "Booking details", "value": "", "state": "MISSING", "question": "What does booking involve?"},
            {"id": "pages", "section": "Pages & content", "label": "Pages needed", "value": "", "state": "MISSING", "question": "Which pages do you need?"},
            {"id": "style", "section": "Style direction", "label": "Style", "value": "premium", "state": "ASSUMED", "source": "premium", "note": "Unclear"},
            {"id": "budget", "section": "Budget", "label": "Budget", "value": "", "state": "MISSING", "question": "What is your budget?"},
            {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "", "state": "MISSING", "question": "Launch date?"},
        ],
    }


def test_get_brief_questions_and_submit_answers(db_client: TestClient) -> None:
    """GET /questions lists open questions and POST /answers confirms field, adds 7, and updates questions_left."""
    created = db_client.post("/api/briefs", json=_sample_boutique_payload())
    assert created.status_code == 201
    brief = created.json()
    brief_id = brief["id"]

    q_resp = db_client.get(f"/api/briefs/{brief_id}/questions")
    assert q_resp.status_code == 200
    q_data = q_resp.json()
    assert q_data["brief_id"] == brief_id
    assert q_data["title"] == "Boutique Website"
    assert q_data["questions_left"] == 5
    assert [q["field_id"] for q in q_data["questions"]] == [
        "customers",
        "bookingDetails",
        "pages",
        "budget",
        "launchDate",
    ]
    assert q_data["questions"][0]["question"] == "Who are your target customers?"

    ans_resp = db_client.post(
        f"/api/briefs/{brief_id}/answers",
        json={
            "score": 100,  # Must be ignored by server
            "answers": [{"field_id": "customers", "answer": "Working women aged 25-40"}],
        },
    )
    assert ans_resp.status_code == 200
    updated = ans_resp.json()
    assert updated["score"] == 69
    assert updated["questions_left"] == 4

    customers_field = next(f for f in updated["fields"] if f["id"] == "customers")
    assert customers_field["state"] == "CONFIRMED"
    assert customers_field["value"] == "Working women aged 25-40"
    assert customers_field["source"] == "Working women aged 25-40"
    assert customers_field["question"] is None

    reopened = db_client.get(f"/api/briefs/{brief_id}")
    assert reopened.status_code == 200
    assert reopened.json()["score"] == 69
    assert reopened.json()["questions_left"] == 4
    assert next(f for f in reopened.json()["fields"] if f["id"] == "customers")["state"] == "CONFIRMED"

    q_after = db_client.get(f"/api/briefs/{brief_id}/questions")
    assert q_after.status_code == 200
    assert q_after.json()["questions_left"] == 4
    assert "customers" not in [q["field_id"] for q in q_after.json()["questions"]]


def test_submit_answers_rejects_empty_answer(db_client: TestClient) -> None:
    """POST /answers rejects empty or whitespace-only answers without altering the brief."""
    brief_id = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()["id"]

    for bad_answer in ("", "   "):
        resp = db_client.post(
            f"/api/briefs/{brief_id}/answers",
            json={"answers": [{"field_id": "customers", "answer": bad_answer}]},
        )
        assert resp.status_code == 422

    empty_list_resp = db_client.post(f"/api/briefs/{brief_id}/answers", json={"answers": []})
    assert empty_list_resp.status_code == 422

    unchanged = db_client.get(f"/api/briefs/{brief_id}").json()
    assert unchanged["score"] == 62
    assert unchanged["questions_left"] == 5


def test_submit_answers_rejects_non_missing_fields(db_client: TestClient) -> None:
    """POST /answers rejects CONFIRMED, ASSUMED, unknown, and questionless MISSING fields atomically."""
    payload = _sample_boutique_payload()
    payload["fields"].append(
        {"id": "extraMissing", "section": "Timeline", "label": "Extra", "value": "", "state": "MISSING", "question": ""}
    )
    brief_id = db_client.post("/api/briefs", json=payload).json()["id"]

    for target_id in ("projectType", "style", "doesNotExist", "extraMissing"):
        resp = db_client.post(
            f"/api/briefs/{brief_id}/answers",
            json={"answers": [{"field_id": target_id, "answer": "Some answer"}]},
        )
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "invalid_answer_target"

    # Mixed batch (one valid MISSING, one CONFIRMED) must fail atomically
    mixed_resp = db_client.post(
        f"/api/briefs/{brief_id}/answers",
        json={
            "answers": [
                {"field_id": "customers", "answer": "Local shoppers"},
                {"field_id": "projectType", "answer": "Mobile app"},
            ]
        },
    )
    assert mixed_resp.status_code == 400

    unchanged = db_client.get(f"/api/briefs/{brief_id}").json()
    assert unchanged["score"] == 62
    assert next(f for f in unchanged["fields"] if f["id"] == "customers")["state"] == "MISSING"


def test_client_endpoints_return_404_for_unknown_brief(db_client: TestClient) -> None:
    """GET /questions and POST /answers return 404 when the brief id does not exist."""
    q_resp = db_client.get("/api/briefs/999999/questions")
    assert q_resp.status_code == 404
    assert q_resp.json()["error"]["code"] == "brief_not_found"

    a_resp = db_client.post(
        "/api/briefs/999999/answers",
        json={"answers": [{"field_id": "customers", "answer": "Anyone"}]},
    )
    assert a_resp.status_code == 404
    assert a_resp.json()["error"]["code"] == "brief_not_found"


def test_brief_chat_filters_suggestions_and_does_not_mutate_brief(db_client: TestClient) -> None:
    """POST /chat returns answer + only valid MISSING/ASSUMED suggestions without altering brief."""
    brief_id = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()["id"]

    gemini_payload = {
        "answer": "Ask who the boutique serves and clarify the pages needed.",
        "suggestions": [
            {"field_id": "customers", "proposed_value": "Women aged 25-40", "reason": "Typical boutique audience"},
            {"field_id": "style", "proposed_value": "Premium editorial with warm neutrals", "reason": "Narrows down premium"},
            {"field_id": "projectType", "proposed_value": "Mobile app", "reason": "Must be dropped because CONFIRMED"},
            {"field_id": "inventedField", "proposed_value": "SEO", "reason": "Must be dropped because nonexistent"},
            {"field_id": "budget", "proposed_value": "   ", "reason": "Must be dropped because blank"},
        ],
    }
    mock_response = httpx.Response(
        status_code=200,
        json={"candidates": [{"content": {"parts": [{"text": json.dumps(gemini_payload)}]}}]},
    )

    app.dependency_overrides[get_settings] = lambda: Settings(gemini_api_key="test-key-placeholder")
    try:
        with patch(
            "app.services.gemini_parser.httpx.AsyncClient.post",
            new=AsyncMock(return_value=mock_response),
        ):
            resp = db_client.post(
                f"/api/briefs/{brief_id}/chat",
                json={"message": "What should I suggest for the missing customer info?"},
            )
    finally:
        app.dependency_overrides.pop(get_settings, None)

    assert resp.status_code == 200
    data = resp.json()
    assert data["answer"] == gemini_payload["answer"]
    assert [s["field_id"] for s in data["suggestions"]] == ["customers", "style"]
    assert data["suggestions"][0]["proposed_value"] == "Women aged 25-40"

    # Chat must never mutate the persisted brief
    reopened = db_client.get(f"/api/briefs/{brief_id}").json()
    assert reopened["score"] == 62
    assert reopened["questions_left"] == 5
    assert next(f for f in reopened["fields"] if f["id"] == "customers")["state"] == "MISSING"


def test_brief_chat_rejects_empty_message_and_unknown_brief(db_client: TestClient) -> None:
    """POST /chat rejects blank messages with 422 and unknown brief ids with 404."""
    brief_id = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()["id"]

    for bad_msg in ("", "   "):
        resp = db_client.post(f"/api/briefs/{brief_id}/chat", json={"message": bad_msg})
        assert resp.status_code == 422

    missing_resp = db_client.post("/api/briefs/999999/chat", json={"message": "Any gaps?"})
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "brief_not_found"


def test_update_brief_accepts_ai_suggestion_as_assumed_and_recomputes_score(db_client: TestClient) -> None:
    """PATCH /briefs/{id} updates a MISSING field to ASSUMED and recomputes server score (+4 net)."""
    created = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()
    brief_id = created["id"]

    updated_fields = []
    for field in created["fields"]:
        f = dict(field)
        if f["id"] == "customers":
            f["value"] = "Women aged 25-40"
            f["state"] = "ASSUMED"
            f["source"] = "AI suggestion"
            f["question"] = None
            f["note"] = "AI-suggested — not confirmed."
        updated_fields.append(f)

    patch_resp = db_client.patch(f"/api/briefs/{brief_id}", json={"fields": updated_fields})
    assert patch_resp.status_code == 200
    body = patch_resp.json()
    assert body["score"] == 66  # 4 missing (28) + 2 assumed (6) => 100 - 34 = 66
    assert body["questions_left"] == 4
    customers = next(f for f in body["fields"] if f["id"] == "customers")
    assert customers["state"] == "ASSUMED"
    assert customers["value"] == "Women aged 25-40"


def test_delete_brief_removes_from_list_and_subsequent_get_returns_404(db_client: TestClient) -> None:
    """DELETE /briefs/{id} deletes the targeted brief, keeps others, and later GET returns 404."""
    first = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()
    second_payload = _sample_boutique_payload()
    second_payload["title"] = "Second Boutique"
    second = db_client.post("/api/briefs", json=second_payload).json()

    del_resp = db_client.delete(f"/api/briefs/{first['id']}")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": True, "id": first["id"]}

    gone_resp = db_client.get(f"/api/briefs/{first['id']}")
    assert gone_resp.status_code == 404
    assert gone_resp.json()["error"]["code"] == "brief_not_found"

    listing = db_client.get("/api/briefs").json()
    assert [item["id"] for item in listing] == [second["id"]]

    kept_resp = db_client.get(f"/api/briefs/{second['id']}")
    assert kept_resp.status_code == 200
    assert kept_resp.json()["title"] == "Second Boutique"


def test_delete_nonexistent_brief_returns_404(db_client: TestClient) -> None:
    """DELETE /briefs/{id} returns a structured 404 error when the brief does not exist."""
    resp = db_client.delete("/api/briefs/999999")
    assert resp.status_code == 404
    payload = resp.json()
    assert payload["error"]["code"] == "brief_not_found"
    assert payload["error"]["message"] == "Brief not found."


def test_saving_brief_creates_version_1_and_viewing_does_not_add_version(db_client: TestClient) -> None:
    """POST /briefs creates v1 at computed score, and GET /briefs/{id} + GET /versions do not add versions."""
    created = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()
    brief_id = created["id"]

    # Re-open / view brief multiple times
    assert db_client.get(f"/api/briefs/{brief_id}").status_code == 200
    assert db_client.get(f"/api/briefs/{brief_id}").status_code == 200

    versions_resp = db_client.get(f"/api/briefs/{brief_id}/versions")
    assert versions_resp.status_code == 200
    versions = versions_resp.json()
    assert len(versions) == 1
    assert versions[0]["version_number"] == 1
    assert versions[0]["score"] == 62
    assert versions[0]["questions_left"] == 5
    assert versions[0]["change_note"] == "Initial brief saved"
    assert len(versions[0]["fields"]) == len(_sample_boutique_payload()["fields"])


def test_answers_edit_and_ai_accept_create_ordered_versions_and_restore_appends_new_version(
    db_client: TestClient,
) -> None:
    """Client answers, field edits, and AI accepts record versions newest-first; restore appends a new version."""
    created = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()
    brief_id = created["id"]

    # v2: client answers a question (62 -> 69)
    ans_resp = db_client.post(
        f"/api/briefs/{brief_id}/answers",
        json={"answers": [{"field_id": "pages", "answer": "Home, About, Booking, Contact"}]},
    )
    assert ans_resp.status_code == 200
    assert ans_resp.json()["score"] == 69

    # v3: AI chat suggestion accepted on a MISSING field (69 -> 73)
    fields_v3 = []
    for field in ans_resp.json()["fields"]:
        copy = dict(field)
        if copy["id"] == "budget":
            copy["value"] = "₹40,000 – ₹60,000"
            copy["state"] = "ASSUMED"
            copy["source"] = "AI suggestion"
            copy["question"] = None
            copy["note"] = "AI-suggested — not confirmed."
        fields_v3.append(copy)
    ai_resp = db_client.patch(
        f"/api/briefs/{brief_id}",
        json={"fields": fields_v3, "change_note": "AI suggestion accepted: Budget"},
    )
    assert ai_resp.status_code == 200
    assert ai_resp.json()["score"] == 73

    # v4: freelancer edits Budget value
    fields_v4 = [dict(f) for f in ai_resp.json()["fields"]]
    for f in fields_v4:
        if f["id"] == "budget":
            f["value"] = "₹50,000 – ₹75,000"
    edit_resp = db_client.patch(
        f"/api/briefs/{brief_id}",
        json={"fields": fields_v4, "change_note": "Field edited: Budget"},
    )
    assert edit_resp.status_code == 200
    assert edit_resp.json()["score"] == 73

    versions = db_client.get(f"/api/briefs/{brief_id}/versions").json()
    assert [v["version_number"] for v in versions] == [4, 3, 2, 1]
    assert [v["score"] for v in versions] == [73, 73, 69, 62]
    assert [v["change_note"] for v in versions] == [
        "Field edited: Budget",
        "AI suggestion accepted: Budget",
        "Client answered: Pages needed",
        "Initial brief saved",
    ]

    # Restore v1 (62%) -> creates v5 without removing v1..v4
    v1 = next(v for v in versions if v["version_number"] == 1)
    restore_resp = db_client.post(f"/api/briefs/{brief_id}/versions/{v1['id']}/restore")
    assert restore_resp.status_code == 200
    restored_brief = restore_resp.json()
    assert restored_brief["score"] == 62
    assert restored_brief["questions_left"] == 5
    assert next(f for f in restored_brief["fields"] if f["id"] == "pages")["state"] == "MISSING"
    assert next(f for f in restored_brief["fields"] if f["id"] == "budget")["state"] == "MISSING"

    versions_after_restore = db_client.get(f"/api/briefs/{brief_id}/versions").json()
    assert [v["version_number"] for v in versions_after_restore] == [5, 4, 3, 2, 1]
    assert versions_after_restore[0]["score"] == 62
    assert versions_after_restore[0]["change_note"] == "Restored from v1"


def test_deleting_brief_deletes_all_its_versions(db_client: TestClient) -> None:
    """DELETE /briefs/{id} removes all associated BriefVersion rows from SQLite."""
    b1 = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()
    b2 = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()

    db_client.post(
        f"/api/briefs/{b1['id']}/answers",
        json={"answers": [{"field_id": "customers", "answer": "Local shoppers"}]},
    )

    assert len(db_client.get(f"/api/briefs/{b1['id']}/versions").json()) == 2
    assert len(db_client.get(f"/api/briefs/{b2['id']}/versions").json()) == 1

    del_resp = db_client.delete(f"/api/briefs/{b1['id']}")
    assert del_resp.status_code == 200
    assert db_client.get(f"/api/briefs/{b1['id']}/versions").status_code == 404

    with db_client.session_local() as session:  # type: ignore[attr-defined]
        remaining_b1_versions = session.query(BriefVersion).filter(BriefVersion.brief_id == b1["id"]).all()
        remaining_b2_versions = session.query(BriefVersion).filter(BriefVersion.brief_id == b2["id"]).all()
        assert remaining_b1_versions == []
        assert len(remaining_b2_versions) == 1


def test_versions_endpoints_return_404_for_missing_brief_or_version(db_client: TestClient) -> None:
    """GET /versions and POST /restore return structured 404 errors for unknown ids."""
    created = db_client.post("/api/briefs", json=_sample_boutique_payload()).json()
    brief_id = created["id"]

    assert db_client.get("/api/briefs/999999/versions").status_code == 404
    missing_ver = db_client.post(f"/api/briefs/{brief_id}/versions/999999/restore")
    assert missing_ver.status_code == 404
    assert missing_ver.json()["error"]["code"] == "brief_version_not_found"

    missing_brief_restore = db_client.post("/api/briefs/999999/versions/1/restore")
    assert missing_brief_restore.status_code == 404
    assert missing_brief_restore.json()["error"]["code"] == "brief_not_found"

    missing_patch = db_client.patch(
        "/api/briefs/999999",
        json={"fields": _sample_boutique_payload()["fields"]},
    )
    assert missing_patch.status_code == 404
    assert missing_patch.json()["error"]["code"] == "brief_not_found"

    missing_est = db_client.get("/api/briefs/999999/estimate")
    assert missing_est.status_code == 404
    assert missing_est.json()["error"]["code"] == "brief_not_found"


def test_create_brief_rejects_empty_and_oversized_request_text(db_client: TestClient) -> None:
    """POST /api/briefs rejects empty, blank, and oversized request_text cleanly with 422."""
    base = _sample_boutique_payload()
    for bad_text in ("", "   ", "x" * 10_001):
        payload = dict(base)
        payload["request_text"] = bad_text
        resp = db_client.post("/api/briefs", json=payload)
        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "validation_error"
