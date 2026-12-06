"""Tests for Phase 1 backend foundation, health check, CORS, and error handling."""

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.database import get_db
from app.main import app


client = TestClient(app)


def test_health_endpoint_returns_ok() -> None:
    """GET /api/health returns 200 and confirms backend and database readiness."""
    response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "BriefReady API"
    assert payload["database"] == "connected"
    assert "version" in payload
    assert "environment" in payload
    assert "timestamp" in payload


def test_cors_allows_local_frontend_origin() -> None:
    """CORS headers permit configured local frontend origins."""
    origin = "http://127.0.0.1:5500"
    response = client.get("/api/health", headers={"Origin": origin})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == origin


def test_cors_allows_vercel_frontend_origin() -> None:
    """CORS headers permit deployed *.vercel.app frontend origins."""
    origin = "https://briefready-demo.vercel.app"
    response = client.options(
        "/api/parse",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == origin


def test_not_found_uses_centralized_error_envelope() -> None:
    """Unknown routes return a standardized 404 JSON error response."""
    response = client.get("/api/does-not-exist")

    assert response.status_code == 404
    payload = response.json()
    assert "error" in payload
    assert payload["error"]["code"] == "http_error"
    assert isinstance(payload["error"]["message"], str)


def test_health_returns_503_when_database_fails() -> None:
    """Database connectivity errors return 503 with structured error payload."""

    class BrokenSession:
        def execute(self, *_args: object, **_kwargs: object) -> None:
            raise SQLAlchemyError("simulated database outage")

    def override_get_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = override_get_db
    try:
        response = client.get("/api/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    payload = response.json()
    assert payload["error"]["code"] == "database_unavailable"
    assert payload["error"]["message"] == "Database connection check failed."
