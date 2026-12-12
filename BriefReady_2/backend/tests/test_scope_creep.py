"""Tests for deterministic Scope Creep Detector service and API endpoints."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, ensure_schema_migrations, get_db
from app.main import app


def _boutique_fields() -> list[dict]:
    return [
        {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Website", "state": "CONFIRMED", "source": "website"},
        {"id": "business", "section": "Business", "label": "Business", "value": "Boutique", "state": "CONFIRMED", "source": "for my boutique"},
        {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "question": "Who are your target customers?"},
        {"id": "booking", "section": "Features", "label": "Feature", "value": "Online booking", "state": "CONFIRMED", "source": "online booking"},
        {"id": "bookingDetails", "section": "Features", "label": "Booking details", "value": "", "state": "MISSING", "question": "What does booking involve?"},
        {"id": "pages", "section": "Pages & content", "label": "Pages needed", "value": "", "state": "MISSING", "question": "Which pages do you need?"},
        {"id": "style", "section": "Style direction", "label": "Style", "value": "Premium — minimal, elegant layout", "state": "ASSUMED", "source": "premium", "note": "Unclear"},
        {"id": "budget", "section": "Budget", "label": "Budget", "value": "", "state": "MISSING", "question": "What is your budget?"},
        {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "", "state": "MISSING", "question": "Launch date?"},
    ]


def _boutique_payload() -> dict:
    return {
        "title": "Boutique Website",
        "request_text": "I need a website for my boutique, something premium, with online booking.",
        "score": 62,
        "questions_left": 5,
        "fields": _boutique_fields(),
    }


@pytest.fixture()
def db_client(tmp_path) -> Generator[TestClient, None, None]:
    """Provide a TestClient backed by an isolated temporary SQLite database."""
    db_path = tmp_path / "test_scope_creep.db"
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


def test_no_estimate_baseline_shows_prompt_and_no_fake_warnings(db_client: TestClient) -> None:
    """Before any estimate/baseline exists (or when projectType is MISSING), return has_baseline=False cleanly."""
    vague_payload = {
        "title": "Untitled brief",
        "request_text": "Need something nice soon.",
        "score": 86,
        "questions_left": 2,
        "fields": [
            {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "", "state": "MISSING", "question": "What are we building?"},
            {"id": "business", "section": "Business", "label": "Business", "value": "", "state": "MISSING", "question": "What business is this for?"},
        ],
    }
    brief_id = db_client.post("/api/briefs", json=vague_payload).json()["id"]

    res = db_client.get(f"/api/briefs/{brief_id}/scope-creep")
    assert res.status_code == 200
    data = res.json()
    assert data["has_baseline"] is False
    assert data["has_scope_creep"] is False
    assert data["status_label"] == "Generate an estimate first to set the scope baseline"
    assert data["items"] == []

    # Explicit reset when no estimate is possible returns 400 clearly
    bad_reset = db_client.post(f"/api/briefs/{brief_id}/baseline", json={"reset": True, "hourly_rate": 1000})
    assert bad_reset.status_code == 400
    assert bad_reset.json()["error"]["code"] == "baseline_requires_estimate"


def test_no_changes_after_baseline_reports_no_scope_creep(db_client: TestClient) -> None:
    """Boutique baseline (52-78 hrs, ₹52,000-₹78,000) with no subsequent changes reports No scope creep."""
    brief_id = db_client.post("/api/briefs", json=_boutique_payload()).json()["id"]

    base_resp = db_client.post(f"/api/briefs/{brief_id}/baseline", json={"reset": False, "hourly_rate": 1000})
    assert base_resp.status_code == 200
    data = base_resp.json()
    assert data["has_baseline"] is True
    assert data["has_scope_creep"] is False
    assert data["status_label"] == "No scope creep"
    assert data["baseline_hours_min"] == 52
    assert data["baseline_hours_max"] == 78
    assert data["baseline_cost_min"] == 52_000
    assert data["baseline_cost_max"] == 78_000
    assert data["current_hours_min"] == 52
    assert data["current_hours_max"] == 78
    assert data["items"] == []


def test_answering_missing_pages_question_flags_scope_creep_with_exact_math(db_client: TestClient) -> None:
    """Client answering Pages needed raises hours (+15-25) and cost (+₹15,000-₹25,000) against baseline."""
    brief_id = db_client.post("/api/briefs", json=_boutique_payload()).json()["id"]
    db_client.post(f"/api/briefs/{brief_id}/baseline", json={"reset": False, "hourly_rate": 1000})

    # Client answers Pages needed with 5 pages
    ans = db_client.post(
        f"/api/briefs/{brief_id}/answers",
        json={"answers": [{"field_id": "pages", "answer": "Home, About, Services, Booking, Contact"}]},
    )
    assert ans.status_code == 200

    # Check at default ₹1,000/hr
    res = db_client.get(f"/api/briefs/{brief_id}/scope-creep", params={"hourly_rate": 1000})
    assert res.status_code == 200
    data = res.json()
    assert data["has_scope_creep"] is True
    assert data["baseline_hours_min"] == 52
    assert data["baseline_hours_max"] == 78
    assert data["current_hours_min"] == 67
    assert data["current_hours_max"] == 103
    assert data["extra_hours_min"] == 15
    assert data["extra_hours_max"] == 25
    assert data["extra_cost_min"] == 15_000
    assert data["extra_cost_max"] == 25_000
    assert "Scope creep detected" in data["status_label"]
    assert len(data["items"]) == 1
    item = data["items"][0]
    assert item["field_id"] == "pages"
    assert item["field_label"] == "Pages needed"
    assert item["change_type"] == "confirmed_new"
    assert item["extra_hours_min"] == 15
    assert item["extra_hours_max"] == 25
    assert item["extra_cost_min"] == 15_000
    assert item["extra_cost_max"] == 25_000

    # At edited hourly rate ₹1,500/hr, all costs equal hours * 1500
    res_1500 = db_client.get(f"/api/briefs/{brief_id}/scope-creep", params={"hourly_rate": 1500})
    data_1500 = res_1500.json()
    assert data_1500["baseline_cost_min"] == 52 * 1500
    assert data_1500["current_cost_min"] == 67 * 1500
    assert data_1500["extra_cost_min"] == 15 * 1500
    assert data_1500["extra_cost_max"] == 25 * 1500


def test_confirmed_field_edit_and_added_field_flagged_and_reset_clears_flags(db_client: TestClient) -> None:
    """Changing a confirmed field shows old -> new; adding a confirmed field flags it; reset clears flags."""
    created = db_client.post("/api/briefs", json=_boutique_payload()).json()
    brief_id = created["id"]
    db_client.post(f"/api/briefs/{brief_id}/baseline", json={"reset": False, "hourly_rate": 1000})

    # Edit confirmed projectType Website -> E-commerce store AND add payment feature by hand
    edited_fields = []
    for f in created["fields"]:
        copy = dict(f)
        if copy["id"] == "projectType":
            copy["value"] = "E-commerce store"
        edited_fields.append(copy)
    edited_fields.append(
        {
            "id": "payment",
            "section": "Features",
            "label": "Payment integration",
            "value": "Online payments",
            "state": "CONFIRMED",
            "source": "Added manually",
        }
    )

    patch_resp = db_client.patch(f"/api/briefs/{brief_id}", json={"fields": edited_fields})
    assert patch_resp.status_code == 200

    creep = db_client.get(f"/api/briefs/{brief_id}/scope-creep").json()
    assert creep["has_scope_creep"] is True
    by_id = {item["field_id"]: item for item in creep["items"]}
    assert "projectType" in by_id
    assert by_id["projectType"]["change_type"] == "changed"
    assert "Website \u2192 E-commerce store" in by_id["projectType"]["summary"]
    assert by_id["projectType"]["extra_hours_min"] == 28
    assert by_id["projectType"]["extra_hours_max"] == 38
    assert "payment" in by_id
    assert by_id["payment"]["change_type"] == "added"
    assert by_id["payment"]["extra_hours_min"] == 16
    assert by_id["payment"]["extra_hours_max"] == 24

    # Reset baseline clears flags
    reset_resp = db_client.post(f"/api/briefs/{brief_id}/baseline", json={"reset": True, "hourly_rate": 1000})
    assert reset_resp.status_code == 200
    reset_data = reset_resp.json()
    assert reset_data["has_baseline"] is True
    assert reset_data["has_scope_creep"] is False
    assert reset_data["status_label"] == "No scope creep"
    assert reset_data["items"] == []
    assert reset_data["baseline_hours_min"] == reset_data["current_hours_min"]

    # Further change after reset is flagged against the NEW baseline
    ans = db_client.post(
        f"/api/briefs/{brief_id}/answers",
        json={"answers": [{"field_id": "pages", "answer": "Home, Shop, Cart, Checkout"}]},
    )
    assert ans.status_code == 200
    after_reset = db_client.get(f"/api/briefs/{brief_id}/scope-creep").json()
    assert after_reset["has_scope_creep"] is True
    assert [item["field_id"] for item in after_reset["items"]] == ["pages"]
    assert after_reset["extra_hours_min"] == 12
    assert after_reset["extra_hours_max"] == 20


def test_schema_migration_adds_baseline_columns_to_legacy_sqlite(tmp_path) -> None:
    """ensure_schema_migrations safely adds baseline_* columns to an older briefs table."""
    db_path = tmp_path / "legacy.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    with eng.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE briefs ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "title VARCHAR(255) NOT NULL, "
                "request_text TEXT NOT NULL, "
                "fields JSON NOT NULL, "
                "score INTEGER NOT NULL, "
                "questions_left INTEGER NOT NULL, "
                "created_at DATETIME NOT NULL, "
                "updated_at DATETIME NOT NULL)"
            )
        )
    ensure_schema_migrations(eng)
    with eng.connect() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(briefs)")).fetchall()}
    assert {
        "baseline_fields",
        "baseline_hours_min",
        "baseline_hours_max",
        "baseline_hourly_rate",
        "baseline_set_at",
    }.issubset(cols)
    eng.dispose()


def test_scope_creep_and_baseline_return_404_for_missing_brief(db_client: TestClient) -> None:
    """GET /scope-creep and POST /baseline return structured 404 when the brief does not exist."""
    creep_resp = db_client.get("/api/briefs/999999/scope-creep")
    assert creep_resp.status_code == 404
    assert creep_resp.json()["error"]["code"] == "brief_not_found"

    base_resp = db_client.post("/api/briefs/999999/baseline", json={"reset": False, "hourly_rate": 1000})
    assert base_resp.status_code == 404
    assert base_resp.json()["error"]["code"] == "brief_not_found"
