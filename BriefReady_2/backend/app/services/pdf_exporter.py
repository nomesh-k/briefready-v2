"""Clean, Doquo-inspired PDF generator for BriefReady project briefs."""

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Iterable

from fpdf import FPDF
from fontTools.ttLib import TTFont

from app.schemas.estimate import EstimateResponse
from app.schemas.parse import ParsedField
from app.services.estimator import format_inr

FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
INTER_REGULAR_PATH = FONTS_DIR / "Inter-Regular.ttf"
INTER_BOLD_PATH = FONTS_DIR / "Inter-Bold.ttf"

SECTION_ORDER = [
    "Project goal",
    "Business",
    "Features",
    "Pages & content",
    "Style direction",
    "Budget",
    "Timeline",
]

INDIGO = (79, 70, 229)       # #4F46E5
DARK_TEXT = (17, 24, 39)     # #111827
BODY_TEXT = (55, 65, 81)     # #374151
MUTED_TEXT = (107, 114, 128) # #6B7280
BORDER_COLOR = (229, 231, 235)  # #E5E7EB
LIGHT_BG = (249, 250, 251)      # #F9FAFB
INDIGO_TINT = (238, 242, 255)   # #EEF2FF
INDIGO_BORDER = (199, 210, 254) # #C7D2FE

STATE_COLORS: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    "CONFIRMED": ((220, 252, 231), (21, 128, 61)),   # #DCFCE7 / #15803D
    "ASSUMED": ((254, 243, 199), (180, 83, 9)),      # #FEF3C7 / #B45309
    "MISSING": ((255, 228, 230), (190, 18, 60)),     # #FFE4E6 / #BE123C
}


def build_pdf_filename(title: str | None) -> str:
    """Return a safe, human-readable .pdf filename derived from the brief title."""
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "").strip().lower()).strip("-")
    return f"briefready-{slug}.pdf" if slug else "briefready-brief.pdf"


def _load_supported_codepoints(font_path: Path) -> set[int] | None:
    """Read supported Unicode codepoints from a TrueType font cmap table."""
    if not font_path.is_file():
        return None
    cmap = TTFont(str(font_path)).getBestCmap()
    return set(cmap.keys()) if cmap else None


_INTER_CODEPOINTS = _load_supported_codepoints(INTER_REGULAR_PATH)


def _sanitize_text(text: str | None, unicode_enabled: bool) -> str:
    """Normalize text for PDF rendering so unsupported glyphs never break layout."""
    raw = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return ""
    if not unicode_enabled:
        replaced = (
            raw.replace("₹", "Rs. ")
            .replace("\u2014", "-")
            .replace("\u2013", "-")
            .replace("\u201c", '"')
            .replace("\u201d", '"')
            .replace("\u2018", "'")
            .replace("\u2019", "'")
        )
        return replaced.encode("latin-1", "replace").decode("latin-1")

    if _INTER_CODEPOINTS is None:
        return raw
    return "".join(ch if (ch == "\n" or ord(ch) in _INTER_CODEPOINTS) else " " for ch in raw)


def _format_pdf_date(dt: datetime | None) -> str:
    """Format a UTC/aware timestamp into a clean human-readable date string."""
    target = dt or datetime.now(timezone.utc)
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    return target.strftime("%d %b %Y, %H:%M UTC")


class _BriefPDF(FPDF):
    """Custom FPDF subclass with clean top/bottom margins and minimal page footer."""

    def __init__(self, doc_title: str, unicode_enabled: bool) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.doc_title = doc_title
        self.unicode_enabled = unicode_enabled
        self.font_family_name = "Inter" if unicode_enabled else "Helvetica"
        if unicode_enabled:
            self.add_font("Inter", "", str(INTER_REGULAR_PATH))
            self.add_font("Inter", "B", str(INTER_BOLD_PATH))
        self.set_margins(16, 16, 16)
        self.set_auto_page_break(auto=True, margin=16)

    def footer(self) -> None:
        """Render a clean minimal footer with the brief title and page number."""
        self.set_y(-12)
        self.set_draw_color(*BORDER_COLOR)
        self.set_line_width(0.25)
        self.line(16, self.get_y(), 194, self.get_y())
        self.ln(2)
        self.set_font(self.font_family_name, "", 8.5)
        self.set_text_color(*MUTED_TEXT)
        short_doc = self.doc_title if len(self.doc_title) <= 65 else (self.doc_title[:62].rstrip() + "...")
        left_label = _sanitize_text(f"BriefReady  |  {short_doc}", self.unicode_enabled)
        self.cell(140, 4, left_label)
        self.cell(0, 4, f"Page {self.page_no()}", align="R")

    def ensure_space(self, needed_mm: float) -> None:
        """Add a page break cleanly when remaining vertical space is below needed_mm."""
        if self.get_y() + needed_mm > self.page_break_trigger:
            self.add_page()


def _estimate_lines(pdf: _BriefPDF, text: str, width_mm: float) -> int:
    """Estimate wrapped line count for a string inside width_mm."""
    if not text:
        return 1
    lines = 0
    for paragraph in text.split("\n"):
        if not paragraph:
            lines += 1
            continue
        words = paragraph.split(" ")
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if pdf.get_string_width(candidate) <= max(width_mm - 2, 10):
                current = candidate
            else:
                if current:
                    lines += 1
                    current = word
                else:
                    # Single long token; approximate splits
                    word_w = max(pdf.get_string_width(word), 1)
                    extra = max(1, int(word_w // max(width_mm - 2, 10)) + 1)
                    lines += extra
                    current = ""
        if current:
            lines += 1
    return max(1, lines)


def _group_fields_by_section(fields: Iterable[ParsedField]) -> list[tuple[str, list[ParsedField]]]:
    """Order brief fields by canonical SECTION_ORDER while preserving any custom sections."""
    buckets: dict[str, list[ParsedField]] = {}
    for field in fields:
        sec = (field.section or "Details").strip()
        buckets.setdefault(sec, []).append(field)

    ordered: list[tuple[str, list[ParsedField]]] = []
    seen: set[str] = set()
    for sec in SECTION_ORDER:
        if sec in buckets:
            ordered.append((sec, buckets[sec]))
            seen.add(sec)
    for sec, sec_fields in buckets.items():
        if sec not in seen:
            ordered.append((sec, sec_fields))
    return ordered


def _render_header(
    pdf: _BriefPDF,
    title: str,
    date_label: str,
    score: int,
    questions_left: int,
    request_text: str,
) -> None:
    """Draw brand bar, brief title, date, score progress bar, and original request."""
    # Indigo top accent strip
    pdf.set_fill_color(*INDIGO)
    pdf.rect(0, 0, 210, 3, style="F")

    # Wordmark + eyebrow
    pdf.set_y(13)
    pdf.set_font(pdf.font_family_name, "B", 11)
    pdf.set_text_color(*DARK_TEXT)
    brief_w = pdf.get_string_width("Brief")
    pdf.cell(brief_w, 6, "Brief")
    pdf.set_text_color(*INDIGO)
    pdf.cell(25, 6, "Ready")
    pdf.set_font(pdf.font_family_name, "B", 8.5)
    pdf.cell(0, 6, "PROJECT BRIEF", align="R")
    pdf.ln(8)

    # Document title
    pdf.set_font(pdf.font_family_name, "B", 20)
    pdf.set_text_color(*DARK_TEXT)
    pdf.multi_cell(0, 8.5, _sanitize_text(title, pdf.unicode_enabled))
    pdf.ln(1)

    # Date line
    pdf.set_font(pdf.font_family_name, "", 9.5)
    pdf.set_text_color(*MUTED_TEXT)
    pdf.cell(0, 5, _sanitize_text(f"Date: {date_label}", pdf.unicode_enabled))
    pdf.ln(7)

    # Completeness score card
    card_x = 16.0
    card_w = 178.0
    card_y = pdf.get_y()
    pdf.set_fill_color(*LIGHT_BG)
    pdf.set_draw_color(*BORDER_COLOR)
    pdf.set_line_width(0.3)
    pdf.rect(card_x, card_y, card_w, 19, style="FD")

    pdf.set_xy(card_x + 5, card_y + 3.5)
    pdf.set_font(pdf.font_family_name, "B", 13)
    pdf.set_text_color(*INDIGO)
    pdf.cell(22, 6, f"{score}%")
    pdf.set_font(pdf.font_family_name, "B", 10)
    pdf.set_text_color(*DARK_TEXT)
    q_word = "question" if questions_left == 1 else "questions"
    score_msg = _sanitize_text(
        f"Completeness: {score}% complete — {questions_left} {q_word} left",
        pdf.unicode_enabled,
    )
    pdf.cell(0, 6, score_msg)

    # Progress bar track & fill
    bar_x = card_x + 5
    bar_y = card_y + 12
    bar_w = card_w - 10
    bar_h = 3.2
    pdf.set_fill_color(*BORDER_COLOR)
    pdf.rect(bar_x, bar_y, bar_w, bar_h, style="F")
    clamped = max(0, min(100, score))
    if clamped > 0:
        pdf.set_fill_color(*INDIGO)
        pdf.rect(bar_x, bar_y, bar_w * (clamped / 100.0), bar_h, style="F")

    pdf.set_y(card_y + 23)

    # Original request callout
    cleaned_req = _sanitize_text(request_text, pdf.unicode_enabled)
    if cleaned_req:
        quoted = f'"{cleaned_req}"' if not pdf.unicode_enabled else f"\u201c{cleaned_req}\u201d"
        pdf.set_font(pdf.font_family_name, "", 9.5)
        req_lines = _estimate_lines(pdf, quoted, card_w - 12)
        box_h = 11 + req_lines * 4.8
        usable_h = pdf.h - 36.0
        if box_h <= usable_h:
            pdf.ensure_space(box_h + 4)
            box_y = pdf.get_y()
            pdf.set_fill_color(*LIGHT_BG)
            pdf.set_draw_color(*BORDER_COLOR)
            pdf.rect(card_x, box_y, card_w, box_h, style="FD")
            pdf.set_fill_color(*INDIGO)
            pdf.rect(card_x, box_y, 1.5, box_h, style="F")

            pdf.set_xy(card_x + 5, box_y + 3)
            pdf.set_font(pdf.font_family_name, "B", 8)
            pdf.set_text_color(*INDIGO)
            pdf.cell(0, 4, "ORIGINAL REQUEST")
            pdf.set_xy(card_x + 5, box_y + 8)
            pdf.set_font(pdf.font_family_name, "", 9.5)
            pdf.set_text_color(*BODY_TEXT)
            pdf.multi_cell(card_w - 10, 4.8, quoted)
            pdf.set_y(box_y + box_h + 5)
        else:
            pdf.ensure_space(18)
            pdf.set_x(card_x)
            pdf.set_font(pdf.font_family_name, "B", 8)
            pdf.set_text_color(*INDIGO)
            pdf.cell(0, 4.5, "ORIGINAL REQUEST")
            pdf.ln(5)
            pdf.set_x(card_x)
            pdf.set_font(pdf.font_family_name, "", 9.5)
            pdf.set_text_color(*BODY_TEXT)
            pdf.multi_cell(card_w, 4.8, quoted)
            pdf.ln(4)


def _render_section_heading(pdf: _BriefPDF, title: str) -> None:
    """Render an indigo section heading with an accent rule."""
    pdf.ensure_space(14)
    pdf.set_font(pdf.font_family_name, "B", 11.5)
    pdf.set_text_color(*INDIGO)
    pdf.cell(0, 6.5, _sanitize_text(title, pdf.unicode_enabled))
    pdf.ln(6.5)
    pdf.set_draw_color(*INDIGO_BORDER)
    pdf.set_line_width(0.35)
    pdf.line(16, pdf.get_y(), 194, pdf.get_y())
    pdf.ln(3)


def _render_fields_section(pdf: _BriefPDF, fields: list[ParsedField]) -> None:
    """Render every field grouped by section with Confirmed/Assumed/Missing badges and source phrases."""
    _render_section_heading(pdf, "Brief Details")

    card_x = 16.0
    card_w = 178.0

    for sec_name, sec_fields in _group_fields_by_section(fields):
        pdf.ensure_space(16)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.set_text_color(*MUTED_TEXT)
        pdf.cell(0, 5, _sanitize_text(sec_name.upper(), pdf.unicode_enabled))
        pdf.ln(5.5)

        for field in sec_fields:
            state = field.state if field.state in STATE_COLORS else "MISSING"
            bg_rgb, fg_rgb = STATE_COLORS[state]
            label_txt = _sanitize_text(field.label, pdf.unicode_enabled)
            val_txt = (
                "Not stated yet"
                if state == "MISSING"
                else _sanitize_text(field.value or "-", pdf.unicode_enabled)
            )
            src_txt = _sanitize_text(field.source, pdf.unicode_enabled)
            note_txt = _sanitize_text(field.note, pdf.unicode_enabled)
            q_txt = _sanitize_text(field.question, pdf.unicode_enabled)

            inner_w = card_w - 10
            pdf.set_font(pdf.font_family_name, "B", 10)
            val_lines = _estimate_lines(pdf, val_txt, inner_w - 30)

            extra_lines = 0
            pdf.set_font(pdf.font_family_name, "", 8.5)
            if src_txt:
                extra_lines += _estimate_lines(pdf, f"Source: {src_txt}", inner_w)
            if note_txt and state == "ASSUMED":
                extra_lines += _estimate_lines(pdf, f"Note: {note_txt}", inner_w)
            if q_txt and state == "MISSING":
                extra_lines += _estimate_lines(pdf, f"Question: {q_txt}", inner_w)

            card_h = 10 + val_lines * 4.8 + (extra_lines * 4.2 + (2 if extra_lines else 0)) + 2
            usable_h = pdf.h - 36.0

            pdf.set_font(pdf.font_family_name, "B", 7.5)
            badge_w = max(23.0, pdf.get_string_width(state) + 6.0)

            if card_h <= usable_h:
                pdf.ensure_space(card_h + 3)
                box_y = pdf.get_y()
                pdf.set_fill_color(255, 255, 255)
                pdf.set_draw_color(*BORDER_COLOR)
                pdf.set_line_width(0.25)
                pdf.rect(card_x, box_y, card_w, card_h, style="FD")

                # State badge at top-right
                badge_x = card_x + card_w - badge_w - 4
                badge_y = box_y + 3.2
                pdf.set_fill_color(*bg_rgb)
                pdf.set_text_color(*fg_rgb)
                pdf.rect(badge_x, badge_y, badge_w, 5.2, style="F")
                pdf.set_xy(badge_x, badge_y + 0.5)
                pdf.cell(badge_w, 4.2, state, align="C")

                # Field label + value
                pdf.set_xy(card_x + 5, box_y + 3)
                pdf.set_font(pdf.font_family_name, "B", 8.5)
                pdf.set_text_color(*MUTED_TEXT)
                pdf.cell(inner_w - badge_w - 4, 4.2, label_txt)

                pdf.set_xy(card_x + 5, box_y + 7.5)
                pdf.set_font(pdf.font_family_name, "B", 10)
                pdf.set_text_color(*(STATE_COLORS["MISSING"][1] if state == "MISSING" else DARK_TEXT))
                pdf.multi_cell(inner_w - badge_w - 4, 4.8, val_txt)

                cur_y = box_y + 7.5 + val_lines * 4.8 + 1
                pdf.set_font(pdf.font_family_name, "", 8.5)
                if src_txt:
                    pdf.set_xy(card_x + 5, cur_y)
                    pdf.set_text_color(*MUTED_TEXT)
                    pdf.multi_cell(inner_w, 4.2, f"Source: {src_txt}")
                    cur_y = pdf.get_y()
                if note_txt and state == "ASSUMED":
                    pdf.set_xy(card_x + 5, cur_y)
                    pdf.set_text_color(*STATE_COLORS["ASSUMED"][1])
                    pdf.multi_cell(inner_w, 4.2, f"Note: {note_txt}")
                    cur_y = pdf.get_y()
                if q_txt and state == "MISSING":
                    pdf.set_xy(card_x + 5, cur_y)
                    pdf.set_text_color(*BODY_TEXT)
                    pdf.multi_cell(inner_w, 4.2, f"Question: {q_txt}")

                pdf.set_y(box_y + card_h + 2.5)
            else:
                # Multi-page flow for extra-long field content so boxes never overflow a page
                pdf.ensure_space(18)
                top_y = pdf.get_y()
                badge_x = card_x + card_w - badge_w
                pdf.set_fill_color(*bg_rgb)
                pdf.set_text_color(*fg_rgb)
                pdf.rect(badge_x, top_y, badge_w, 5.2, style="F")
                pdf.set_xy(badge_x, top_y + 0.5)
                pdf.cell(badge_w, 4.2, state, align="C")

                pdf.set_xy(card_x, top_y)
                pdf.set_font(pdf.font_family_name, "B", 8.5)
                pdf.set_text_color(*MUTED_TEXT)
                pdf.cell(card_w - badge_w - 4, 4.2, label_txt)
                pdf.ln(5.5)

                pdf.set_x(card_x)
                pdf.set_font(pdf.font_family_name, "B", 10)
                pdf.set_text_color(*(STATE_COLORS["MISSING"][1] if state == "MISSING" else DARK_TEXT))
                pdf.multi_cell(card_w, 4.8, val_txt)

                pdf.set_font(pdf.font_family_name, "", 8.5)
                if src_txt:
                    pdf.set_x(card_x)
                    pdf.set_text_color(*MUTED_TEXT)
                    pdf.multi_cell(card_w, 4.2, f"Source: {src_txt}")
                if note_txt and state == "ASSUMED":
                    pdf.set_x(card_x)
                    pdf.set_text_color(*STATE_COLORS["ASSUMED"][1])
                    pdf.multi_cell(card_w, 4.2, f"Note: {note_txt}")
                if q_txt and state == "MISSING":
                    pdf.set_x(card_x)
                    pdf.set_text_color(*BODY_TEXT)
                    pdf.multi_cell(card_w, 4.2, f"Question: {q_txt}")
                pdf.ln(3)


def _render_missing_questions(pdf: _BriefPDF, fields: list[ParsedField]) -> None:
    """Render numbered plain-language client questions for all MISSING fields."""
    missing = [f for f in fields if f.state == "MISSING" and (f.question or "").strip()]
    pdf.ln(2)
    _render_section_heading(pdf, "Open Questions for Client")

    if not missing:
        pdf.set_font(pdf.font_family_name, "", 9.5)
        pdf.set_text_color(*STATE_COLORS["CONFIRMED"][1])
        pdf.cell(0, 6, "All client questions have been answered.")
        pdf.ln(8)
        return

    card_x = 16.0
    card_w = 178.0
    for idx, field in enumerate(missing, start=1):
        label_txt = _sanitize_text(field.label, pdf.unicode_enabled)
        q_txt = _sanitize_text(field.question, pdf.unicode_enabled)
        line = f"Q{idx}. {label_txt}: {q_txt}"
        pdf.set_font(pdf.font_family_name, "", 9.5)
        q_lines = _estimate_lines(pdf, line, card_w - 10)
        box_h = 6 + q_lines * 4.8
        pdf.ensure_space(box_h + 3)

        box_y = pdf.get_y()
        pdf.set_fill_color(*LIGHT_BG)
        pdf.set_draw_color(*BORDER_COLOR)
        pdf.set_line_width(0.25)
        pdf.rect(card_x, box_y, card_w, box_h, style="FD")
        pdf.set_xy(card_x + 5, box_y + 3)
        pdf.set_text_color(*DARK_TEXT)
        pdf.multi_cell(card_w - 10, 4.8, line)
        pdf.set_y(box_y + box_h + 2.5)


def _render_estimate_summary(pdf: _BriefPDF, estimate: EstimateResponse) -> None:
    """Render the Estimate Summary block when an estimate is available."""
    if not estimate.can_estimate:
        return

    pdf.ln(2)
    _render_section_heading(pdf, "Estimate Summary")

    hours_txt = f"{estimate.hours_min}-{estimate.hours_max} hours" if not pdf.unicode_enabled else f"{estimate.hours_min}\u2013{estimate.hours_max} hours"
    weeks_txt = f"{estimate.weeks_min}-{estimate.weeks_max} weeks" if not pdf.unicode_enabled else f"{estimate.weeks_min}\u2013{estimate.weeks_max} weeks"
    cost_min_str = format_inr(estimate.cost_min or 0)
    cost_max_str = format_inr(estimate.cost_max or 0)
    cost_txt = _sanitize_text(
        f"{cost_min_str}\u2013{cost_max_str}" if pdf.unicode_enabled else f"{cost_min_str} - {cost_max_str}",
        pdf.unicode_enabled,
    )
    rate_txt = _sanitize_text(f"At {format_inr(estimate.hourly_rate)}/hour", pdf.unicode_enabled)

    metrics = [
        ("COMPLEXITY", str(estimate.complexity or "-"), str(estimate.risk_level or "") + " risk" if estimate.risk_level else ""),
        ("ESTIMATED HOURS", hours_txt, f"{estimate.confirmed_count} confirmed fields"),
        ("TIMELINE", weeks_txt, "Estimated delivery window"),
        ("COST ESTIMATE", cost_txt, rate_txt),
    ]

    grid_x = 16.0
    gap = 4.0
    col_w = (178.0 - gap) / 2.0
    row_h = 20.0

    pdf.ensure_space(row_h * 2 + 24)
    start_y = pdf.get_y()
    for idx, (m_label, m_val, m_sub) in enumerate(metrics):
        col = idx % 2
        row = idx // 2
        x = grid_x + col * (col_w + gap)
        y = start_y + row * (row_h + gap)
        pdf.set_fill_color(*INDIGO_TINT if idx == 3 else LIGHT_BG)
        pdf.set_draw_color(*INDIGO_BORDER if idx == 3 else BORDER_COLOR)
        pdf.set_line_width(0.3)
        pdf.rect(x, y, col_w, row_h, style="FD")

        pdf.set_xy(x + 4.5, y + 3)
        pdf.set_font(pdf.font_family_name, "B", 7.5)
        pdf.set_text_color(*INDIGO if idx == 3 else MUTED_TEXT)
        pdf.cell(col_w - 9, 4, m_label)

        pdf.set_xy(x + 4.5, y + 7.8)
        val_font_size = 12
        pdf.set_font(pdf.font_family_name, "B", val_font_size)
        while val_font_size > 8 and pdf.get_string_width(m_val) > (col_w - 9):
            val_font_size -= 1
            pdf.set_font(pdf.font_family_name, "B", val_font_size)
        pdf.set_text_color(*DARK_TEXT)
        pdf.cell(col_w - 9, 5.5, m_val)

        if m_sub:
            pdf.set_xy(x + 4.5, y + 14.2)
            pdf.set_font(pdf.font_family_name, "", 8)
            pdf.set_text_color(*MUTED_TEXT)
            pdf.cell(col_w - 9, 4, _sanitize_text(m_sub, pdf.unicode_enabled))

    pdf.set_y(start_y + row_h * 2 + gap + 3)

    if estimate.risk_reason:
        risk_line = _sanitize_text(
            f"Risk ({estimate.risk_level}): {estimate.risk_reason}",
            pdf.unicode_enabled,
        )
        pdf.set_font(pdf.font_family_name, "", 9)
        pdf.ensure_space(_estimate_lines(pdf, risk_line, 178) * 4.5 + 4)
        pdf.set_text_color(*BODY_TEXT)
        pdf.multi_cell(0, 4.5, risk_line)
        pdf.ln(2)

    if estimate.proposal and estimate.proposal.scope_summary:
        scope_line = _sanitize_text(f"Scope summary: {estimate.proposal.scope_summary}", pdf.unicode_enabled)
        pdf.set_font(pdf.font_family_name, "", 9)
        pdf.ensure_space(_estimate_lines(pdf, scope_line, 178) * 4.5 + 4)
        pdf.set_text_color(*BODY_TEXT)
        pdf.multi_cell(0, 4.5, scope_line)


def build_brief_pdf(
    title: str,
    request_text: str,
    fields: list[ParsedField],
    score: int,
    questions_left: int,
    estimate: EstimateResponse | None = None,
    created_at: datetime | None = None,
) -> bytes:
    """Generate a clean, readable BriefReady PDF document as raw bytes."""
    unicode_enabled = INTER_REGULAR_PATH.is_file() and INTER_BOLD_PATH.is_file()
    safe_title = (title or "Project Brief").strip() or "Project Brief"
    pdf = _BriefPDF(doc_title=safe_title, unicode_enabled=unicode_enabled)
    pdf.add_page()

    _render_header(
        pdf=pdf,
        title=safe_title,
        date_label=_format_pdf_date(created_at),
        score=score,
        questions_left=questions_left,
        request_text=request_text,
    )
    _render_fields_section(pdf, fields)
    _render_missing_questions(pdf, fields)
    if estimate is not None:
        _render_estimate_summary(pdf, estimate)

    return bytes(pdf.output())
