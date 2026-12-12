"""Tests for BriefReady PDF export endpoints and document content."""

from collections.abc import Generator
import re
import zlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, get_db
from app.main import app


def _extract_fpdf_text(pdf_bytes: bytes) -> str:
    """Decode text rendered with embedded ToUnicode CID fonts from an fpdf2 PDF."""
    streams: list[bytes] = []
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.S):
        raw = match.group(1)
        try:
            streams.append(zlib.decompress(raw))
        except zlib.error:
            streams.append(raw)

    # Collect per-font glyph->char tables by scanning ToUnicode CMaps in object order.
    cmaps: list[dict[int, str]] = []
    for stream in streams:
        txt = stream.decode("latin1", "ignore")
        if "beginbfchar" in txt:
            table: dict[int, str] = {}
            for m in re.finditer(r"<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4})>", txt):
                table[int(m.group(1), 16)] = chr(int(m.group(2), 16))
            cmaps.append(table)

    merged_cmap: dict[int, str] = {}
    for table in cmaps:
        merged_cmap.update(table)

    # Note: each embedded font subset has its own glyph IDs; decode per /F<n> active font!
    # Map /F1 -> cmaps[0], /F2 -> cmaps[1], etc. when present, else fallback to merged_cmap.
    decoded_chunks: list[str] = []
    active_font_idx = 0
    for stream in streams:
        if b"Tj" not in stream:
            continue
        i = 0
        n = len(stream)
        while i < n:
            if stream[i : i + 2] == b"/F":
                j = i + 2
                while j < n and 48 <= stream[j] <= 57:
                    j += 1
                if j > i + 2:
                    active_font_idx = int(stream[i + 2 : j]) - 1
                i = j
                continue
            if stream[i : i + 1] == b"(":
                i += 1
                buf = bytearray()
                while i < n and stream[i : i + 1] != b")":
                    if stream[i : i + 1] == b"\\" and i + 1 < n:
                        i += 1
                        esc = {
                            ord("n"): 10,
                            ord("r"): 13,
                            ord("t"): 9,
                            ord("b"): 8,
                            ord("f"): 12,
                        }.get(stream[i], stream[i])
                        buf.append(esc)
                    else:
                        buf.append(stream[i])
                    i += 1
                table = cmaps[active_font_idx] if 0 <= active_font_idx < len(cmaps) else merged_cmap
                for k in range(0, len(buf) - 1, 2):
                    gid = (buf[k] << 8) | buf[k + 1]
                    decoded_chunks.append(table.get(gid, ""))
                decoded_chunks.append("\n")
            i += 1

    return "".join(decoded_chunks)


def _boutique_payload() -> dict:
    return {
        "title": "Boutique Website",
        "request_text": "I need a website for my boutique, something premium, with online booking.",
        "score": 62,
        "questions_left": 5,
        "fields": [
            {"id": "projectType", "section": "Project goal", "label": "Project type", "value": "Website", "state": "CONFIRMED", "source": "“website”"},
            {"id": "business", "section": "Business", "label": "Business", "value": "Boutique", "state": "CONFIRMED", "source": "“for my boutique”"},
            {"id": "customers", "section": "Business", "label": "Target customers", "value": "", "state": "MISSING", "question": "Who are your target customers?"},
            {"id": "booking", "section": "Features", "label": "Feature", "value": "Online booking", "state": "CONFIRMED", "source": "“online booking”"},
            {"id": "bookingDetails", "section": "Features", "label": "Booking details", "value": "", "state": "MISSING", "question": "What does booking involve?"},
            {"id": "pages", "section": "Pages & content", "label": "Pages needed", "value": "", "state": "MISSING", "question": "Which pages do you need?"},
            {"id": "style", "section": "Style direction", "label": "Style", "value": "Premium — minimal, elegant layout", "state": "ASSUMED", "source": "“premium”", "note": "Unclear subjective style word"},
            {"id": "budget", "section": "Budget", "label": "Budget", "value": "", "state": "MISSING", "question": "What is your budget?"},
            {"id": "launchDate", "section": "Timeline", "label": "Launch date", "value": "", "state": "MISSING", "question": "When do you want to launch?"},
        ],
    }


@pytest.fixture()
def db_client(tmp_path) -> Generator[TestClient, None, None]:
    """Provide a TestClient backed by an isolated temporary SQLite database."""
    db_path = tmp_path / "test_pdf.db"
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


def test_saved_brief_pdf_contains_fields_questions_and_estimate(db_client: TestClient) -> None:
    """GET /api/briefs/{id}/pdf returns a valid PDF with title, 62%, all fields, 5 questions, and estimate."""
    created = db_client.post("/api/briefs", json=_boutique_payload()).json()
    brief_id = created["id"]

    resp = db_client.get(f"/api/briefs/{brief_id}/pdf")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    assert 'filename="briefready-boutique-website.pdf"' in resp.headers.get("content-disposition", "")
    assert resp.content.startswith(b"%PDF-")
    assert len(resp.content) > 2000

    text = _extract_fpdf_text(resp.content)
    assert "Boutique Website" in text
    assert "62% complete" in text
    assert "5 questions left" in text
    assert "CONFIRMED" in text
    assert "ASSUMED" in text
    assert "MISSING" in text
    assert "“website”" in text
    assert "Who are your target customers?" in text
    assert "When do you want to launch?" in text
    assert "Medium" in text
    assert "52–78 hours" in text
    assert "2–4 weeks" in text
    assert "₹52,000–₹78,000" in text
    assert "hackathon" not in text.lower()
    assert "ai-tools" not in text.lower()


def test_pdf_reflects_updated_brief_after_client_answer(db_client: TestClient) -> None:
    """GET /api/briefs/{id}/pdf builds from current brief state (69%) after a client answer, not a stale copy."""
    brief_id = db_client.post("/api/briefs", json=_boutique_payload()).json()["id"]

    ans_resp = db_client.post(
        f"/api/briefs/{brief_id}/answers",
        json={"answers": [{"field_id": "pages", "answer": "Home, About, Services, Booking, Contact"}]},
    )
    assert ans_resp.status_code == 200
    assert ans_resp.json()["score"] == 69

    pdf_resp = db_client.get(f"/api/briefs/{brief_id}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-")

    text = _extract_fpdf_text(pdf_resp.content)
    assert "69% complete" in text
    assert "4 questions left" in text
    assert "Home, About, Services, Booking, Contact" in text
    assert "Which pages do you need?" not in text


def test_pdf_returns_404_for_unknown_brief(db_client: TestClient) -> None:
    """GET /api/briefs/{id}/pdf returns a structured 404 when brief does not exist."""
    resp = db_client.get("/api/briefs/999999/pdf")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "brief_not_found"


def test_draft_pdf_endpoint_returns_valid_pdf(db_client: TestClient) -> None:
    """POST /api/briefs/pdf generates a valid PDF for an unsaved draft brief."""
    payload = _boutique_payload()
    resp = db_client.post(
        "/api/briefs/pdf",
        json={
            "title": payload["title"],
            "request_text": payload["request_text"],
            "fields": payload["fields"],
            "hourly_rate": 1000,
        },
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.content.startswith(b"%PDF-")
    text = _extract_fpdf_text(resp.content)
    assert "Boutique Website" in text
    assert "62% complete" in text
    assert "₹52,000–₹78,000" in text


def test_pdf_handles_very_long_content_and_special_characters(db_client: TestClient) -> None:
    """PDF export succeeds cleanly for 5,000-char request_text, very long field values, emojis, and <script>."""
    long_val = ("Very long scope detail without breaks " + "X" * 120 + " 🚀 <script>alert(1)</script> ") * 12
    long_req = ('"Quoted" request\n<script>alert(1)</script>\n🚀🔥 ' + ("details " * 600))[:5000]
    payload = _boutique_payload()
    payload["title"] = "Very Long Brief Title " + ("Z" * 140)
    payload["request_text"] = long_req
    payload["fields"][1]["value"] = long_val

    created = db_client.post("/api/briefs", json=payload)
    assert created.status_code == 201
    brief_id = created.json()["id"]

    pdf_resp = db_client.get(f"/api/briefs/{brief_id}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"].startswith("application/pdf")
    assert pdf_resp.content.startswith(b"%PDF-")
    assert len(pdf_resp.content) > 2000
