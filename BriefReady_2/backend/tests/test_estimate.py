"""Tests for project estimation logic, cost math, and estimate API endpoints."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, get_db
from app.main import app
from app.schemas.parse import ParsedField
from app.services.estimator import estimate_from_fields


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


def _logo_fields() -> list[dict]:
    return [
        {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Logo", "state": "CONFIRMED", "source": "logo"},
        {"id": "business", "section": "Business", "label": "Business", "value": "Cafe", "state": "CONFIRMED", "source": "for my cafe"},
        {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "question": "Who are your target customers?"},
        {"id": "deliverables", "section": "Pages & content", "label": "Usage & deliverables", "value": "", "state": "MISSING", "question": "Where will it be used?"},
        {"id": "style", "section": "Style direction", "label": "Style", "value": "", "state": "MISSING", "question": "Style?"},
        {"id": "budget", "section": "Budget", "label": "Budget", "value": "5000 rupees", "state": "CONFIRMED", "source": "Budget 5000 rupees"},
        {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "By next month", "state": "CONFIRMED", "source": "by next month"},
    ]


def _large_ecommerce_fields() -> list[dict]:
    return [
        {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "E-commerce store", "state": "CONFIRMED", "source": "e-commerce store"},
        {"id": "business", "section": "Business", "label": "Business", "value": "Boutique", "state": "CONFIRMED", "source": "for my boutique"},
        {"id": "customers", "section": "Business", "label": "Target customers", "value": "Women aged 22-45 across India", "state": "CONFIRMED", "source": "client answer"},
        {"id": "booking", "section": "Features", "label": "Feature", "value": "Online booking", "state": "CONFIRMED", "source": "online booking"},
        {"id": "payment", "section": "Features", "label": "Feature", "value": "Payment", "state": "CONFIRMED", "source": "payment"},
        {"id": "auth", "section": "Features", "label": "Feature", "value": "User accounts", "state": "CONFIRMED", "source": "user accounts"},
        {"id": "pages", "section": "Pages & content", "label": "Pages needed", "value": "Home, Shop, Product, Booking, Cart, Account, About, Contact", "state": "CONFIRMED", "source": "client answer"},
        {"id": "style", "section": "Style direction", "label": "Style", "value": "Premium — minimal, elegant layout", "state": "CONFIRMED", "source": "Confirmed by freelancer"},
        {"id": "budget", "section": "Budget", "label": "Budget", "value": "₹2,00,000", "state": "CONFIRMED", "source": "client answer"},
        {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "In 8 weeks", "state": "CONFIRMED", "source": "client answer"},
    ]


@pytest.fixture()
def db_client(tmp_path) -> Generator[TestClient, None, None]:
    """Provide a TestClient backed by an isolated temporary SQLite database."""
    db_path = tmp_path / "test_estimate.db"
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


def test_website_brief_returns_range_and_proposal(db_client: TestClient) -> None:
    """A website brief returns valid hours, timeline, and cost ranges plus a complete proposal draft."""
    resp = db_client.post("/api/estimate", json={"fields": _boutique_fields(), "hourly_rate": 1000})
    assert resp.status_code == 200
    data = resp.json()

    assert data["can_estimate"] is True
    assert data["complexity"] in ("Low", "Medium", "High")
    assert data["hours_min"] > 0
    assert data["hours_max"] > data["hours_min"]
    assert data["weeks_min"] >= 1
    assert data["weeks_max"] > data["weeks_min"]
    assert data["cost_min"] == data["hours_min"] * 1000
    assert data["cost_max"] == data["hours_max"] * 1000
    assert len(data["skills_required"]) >= 3
    assert data["risk_level"] in ("Low", "Medium", "High")
    assert data["risk_reason"]
    assert "website" in data["assumptions_summary"].lower()

    proposal = data["proposal"]
    assert proposal is not None
    assert "Website" in proposal["scope_summary"]
    assert any("Online booking" in item for item in proposal["deliverables"])
    assert proposal["timeline"]
    assert "₹" in proposal["budget"]
    assert len(proposal["payment_milestones"]) >= 2
    assert len(proposal["exclusions"]) >= 2


def test_larger_brief_returns_larger_estimate_than_smaller_one() -> None:
    """Larger confirmed briefs produce strictly larger hours and cost estimates than smaller ones."""
    logo_est = estimate_from_fields([ParsedField.model_validate(f) for f in _logo_fields()], hourly_rate=1000)
    website_est = estimate_from_fields([ParsedField.model_validate(f) for f in _boutique_fields()], hourly_rate=1000)
    ecom_est = estimate_from_fields([ParsedField.model_validate(f) for f in _large_ecommerce_fields()], hourly_rate=1000)

    assert logo_est.can_estimate and website_est.can_estimate and ecom_est.can_estimate
    assert logo_est.hours_min < website_est.hours_min < ecom_est.hours_min
    assert logo_est.hours_max < website_est.hours_max < ecom_est.hours_max
    assert logo_est.cost_min < website_est.cost_min < ecom_est.cost_min
    assert logo_est.cost_max < website_est.cost_max < ecom_est.cost_max


def test_cost_equals_hours_multiplied_by_rate(db_client: TestClient) -> None:
    """Cost range always equals hours_min * hourly_rate and hours_max * hourly_rate."""
    fields = _boutique_fields()
    baseline = db_client.post("/api/estimate", json={"fields": fields, "hourly_rate": 1000}).json()

    for rate in (500, 1250, 2000):
        res = db_client.post("/api/estimate", json={"fields": fields, "hourly_rate": rate})
        assert res.status_code == 200
        data = res.json()
        assert data["hours_min"] == baseline["hours_min"]
        assert data["hours_max"] == baseline["hours_max"]
        assert data["hourly_rate"] == rate
        assert data["cost_min"] == data["hours_min"] * rate
        assert data["cost_max"] == data["hours_max"] * rate


def test_confirming_assumption_and_answering_questions_updates_estimate() -> None:
    """Accepting an assumption and confirming missing fields increases hours and lowers risk."""
    initial_fields = [ParsedField.model_validate(f) for f in _boutique_fields()]
    initial_est = estimate_from_fields(initial_fields, hourly_rate=1000)

    updated_fields = []
    for f in initial_fields:
        copy = f.model_copy()
        if copy.id == "style":
            copy.state = "CONFIRMED"
            copy.source = "Confirmed by freelancer"
            copy.note = None
        elif copy.id == "pages":
            copy.value = "Home, About, Services, Booking, Contact"
            copy.state = "CONFIRMED"
            copy.source = "Client answer"
            copy.question = None
        elif copy.id == "bookingDetails":
            copy.value = "Appointments with calendar sync and SMS reminders"
            copy.state = "CONFIRMED"
            copy.source = "Client answer"
            copy.question = None
        elif copy.id == "customers":
            copy.value = "Local women aged 25-40"
            copy.state = "CONFIRMED"
            copy.source = "Client answer"
            copy.question = None
        updated_fields.append(copy)

    updated_est = estimate_from_fields(updated_fields, hourly_rate=1000)
    assert updated_est.hours_min > initial_est.hours_min
    assert updated_est.hours_max > initial_est.hours_max
    assert updated_est.confirmed_count > initial_est.confirmed_count
    assert updated_est.risk_level != "High"


def test_unconfirmed_project_type_does_not_invent_estimate(db_client: TestClient) -> None:
    """When projectType is MISSING, the endpoint refuses to invent numbers."""
    vague_fields = [
        {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "", "state": "MISSING", "question": "What do you need?"},
        {"id": "business", "section": "Business", "label": "Business", "value": "Salon", "state": "CONFIRMED", "source": "for my salon"},
    ]
    resp = db_client.post("/api/estimate", json={"fields": vague_fields, "hourly_rate": 1000})
    assert resp.status_code == 200
    data = resp.json()
    assert data["can_estimate"] is False
    assert data["unavailable_reason"]
    assert data["hours_min"] is None
    assert data["cost_min"] is None


def test_saved_brief_estimate_endpoint_and_validation(db_client: TestClient) -> None:
    """GET /api/briefs/{id}/estimate estimates a saved brief and validates hourly_rate and brief id."""
    created = db_client.post(
        "/api/briefs",
        json={
            "request_text": "I need a website for my boutique, something premium, with online booking.",
            "score": 62,
            "questions_left": 5,
            "fields": _boutique_fields(),
        },
    ).json()
    brief_id = created["id"]

    est_resp = db_client.get(f"/api/briefs/{brief_id}/estimate", params={"hourly_rate": 1500})
    assert est_resp.status_code == 200
    est = est_resp.json()
    assert est["can_estimate"] is True
    assert est["hourly_rate"] == 1500
    assert est["cost_min"] == est["hours_min"] * 1500
    assert est["cost_max"] == est["hours_max"] * 1500

    bad_rate = db_client.get(f"/api/briefs/{brief_id}/estimate", params={"hourly_rate": 0})
    assert bad_rate.status_code == 422

    missing = db_client.get("/api/briefs/999999/estimate")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "brief_not_found"
