"""Deterministic project estimation and proposal draft builder from confirmed brief fields."""

import math
import re
from typing import Literal

from app.schemas.estimate import EstimateResponse, ProposalDraft
from app.schemas.parse import ParsedField

FEATURE_HOURS: dict[str, tuple[int, int]] = {
    "booking": (14, 22),
    "payment": (16, 24),
    "auth": (14, 22),
    "chat": (12, 20),
    "search": (8, 14),
    "blog": (8, 14),
    "gallery": (6, 10),
    "contactForm": (4, 8),
    "map": (4, 8),
}

FEATURE_SKILL_LABELS: dict[str, str] = {
    "booking": "Scheduling & Booking Flow Logic",
    "payment": "Payment Gateway Integration",
    "auth": "Authentication & User Accounts",
    "chat": "Real-time / Chat Messaging Integration",
    "search": "Search & Filtering Implementation",
    "blog": "CMS & Blog Content Publishing",
    "gallery": "Media & Gallery Optimization",
    "contactForm": "Form Validation & Email Notifications",
    "map": "Maps & Location Integration",
}

FEATURE_KEYWORD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("booking", re.compile(r"\b(?:booking|appointment|schedul|reservation)s?\b", re.IGNORECASE)),
    ("payment", re.compile(r"\b(?:payment|checkout|stripe|razorpay|upi|billing)s?\b", re.IGNORECASE)),
    ("auth", re.compile(r"\b(?:auth|login|log\s*in|sign\s*up|signup|accounts?)\b", re.IGNORECASE)),
    ("chat", re.compile(r"\b(?:chat|chatbot|messaging)\b", re.IGNORECASE)),
    ("search", re.compile(r"\bsearch\b", re.IGNORECASE)),
    ("blog", re.compile(r"\bblog\b", re.IGNORECASE)),
    ("gallery", re.compile(r"\b(?:gallery|portfolio|photos?)\b", re.IGNORECASE)),
    ("contactForm", re.compile(r"\b(?:contact\s+form|enquiry|inquiry)\b", re.IGNORECASE)),
    ("map", re.compile(r"\b(?:map|maps|location)\b", re.IGNORECASE)),
]

COMPLEX_FEATURES = {"booking", "payment", "auth", "chat"}


def format_inr(amount: int) -> str:
    """Format an integer amount using Indian rupee grouping (e.g. ₹1,17,000)."""
    sign = "-" if amount < 0 else ""
    digits = str(abs(amount))
    if len(digits) <= 3:
        return f"{sign}₹{digits}"
    last_three = digits[-3:]
    rest = digits[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    grouped = ",".join(reversed(groups)) + "," + last_three
    return f"{sign}₹{grouped}"


def _classify_project_type(project_type_value: str) -> tuple[str, tuple[int, int]]:
    """Map a confirmed project type label to a canonical category and base hours range."""
    lower = project_type_value.strip().lower()
    if any(tok in lower for tok in ("e-commerce", "ecommerce", "online store")):
        return "ecommerce", (64, 90)
    if "mobile app" in lower or "ios" in lower or "android" in lower:
        return "mobile_app", (88, 128)
    if "web app" in lower or "webapp" in lower or "saas" in lower or "dashboard" in lower or "portal" in lower:
        return "web_app", (72, 104)
    if "landing page" in lower:
        return "landing_page", (16, 26)
    if "website" in lower or "web site" in lower:
        return "website", (36, 52)
    if "logo" in lower:
        return "logo", (8, 14)
    if any(tok in lower for tok in ("poster", "flyer", "banner", "brochure")):
        return "poster", (6, 12)
    if "app" in lower:
        return "app", (76, 112)
    return "custom", (28, 44)


def _split_list_items(raw: str) -> list[str]:
    """Split a comma/and/newline-separated string into non-empty cleaned items."""
    normalized = re.sub(r"\s+(?:and|&)\s+", ",", raw.strip(), flags=re.IGNORECASE)
    parts = [part.strip(" .;-") for part in re.split(r"[,/\n]+", normalized)]
    return [part for part in parts if part]


def _count_pages(raw: str) -> int:
    """Count pages/screens from an explicit number or list of page names."""
    num_match = re.search(r"\b(\d{1,2})\s*(?:pages?|screens?|sections?)\b", raw, re.IGNORECASE)
    if num_match:
        return max(1, min(30, int(num_match.group(1))))
    items = _split_list_items(raw)
    return max(1, min(30, len(items)))


def _parse_budget_inr(raw: str) -> int | None:
    """Best-effort parse of an INR numeric budget for risk comparison."""
    cleaned = raw.strip().lower().replace(",", "")
    if "$" in cleaned or "usd" in cleaned or "dollar" in cleaned:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)\s*(k|lakh|lakhs|cr|crore|crores)?", cleaned)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2) or ""
    if unit == "k":
        number *= 1_000
    elif unit in ("lakh", "lakhs"):
        number *= 100_000
    elif unit in ("cr", "crore", "crores"):
        number *= 10_000_000
    return int(round(number)) if number > 0 else None


def _is_tight_timeline(launch_text: str, weeks_min: int) -> bool:
    """Return True if a confirmed launch target looks significantly tighter than weeks_min."""
    lower = launch_text.strip().lower()
    if any(tok in lower for tok in ("tomorrow", "tonight", "this week", "2 days", "3 days", "few days")):
        return weeks_min >= 2
    if any(tok in lower for tok in ("next week", "1 week", "one week", "in a week")):
        return weeks_min >= 3
    week_match = re.search(r"\b(\d+)\s*weeks?\b", lower)
    if week_match and int(week_match.group(1)) < weeks_min:
        return True
    return False


def _skills_for_project(category: str, confirmed_feature_ids: list[str]) -> list[str]:
    """Derive required skills from the confirmed project type and confirmed features."""
    base_by_category: dict[str, list[str]] = {
        "logo": [
            "Brand & Visual Identity Design",
            "Typography & Iconography",
            "Vector Illustration (SVG / Print-Ready Exports)",
        ],
        "poster": [
            "Graphic & Print Layout Design",
            "Typography & Visual Hierarchy",
            "High-Resolution Print & Social Export",
        ],
        "landing_page": [
            "UI/UX & Conversion Layout Design",
            "Responsive HTML & CSS",
            "Frontend JavaScript & Performance",
        ],
        "website": [
            "UI/UX & Responsive Web Design",
            "Frontend Development (HTML, CSS, JavaScript)",
            "Backend / CMS Integration & SEO Basics",
        ],
        "ecommerce": [
            "E-commerce Architecture & Catalog UX",
            "Frontend Storefront Development",
            "Checkout, Payment & Order Management",
        ],
        "web_app": [
            "Full-Stack Web Application Engineering",
            "Interactive Frontend UI & State Management",
            "REST API, Database & QA Testing",
        ],
        "mobile_app": [
            "Mobile UI/UX Design (iOS / Android)",
            "Cross-Platform Mobile App Development",
            "Backend API Integration & Device QA",
        ],
        "app": [
            "Application UI/UX Design",
            "Frontend & Client App Engineering",
            "Backend API, Data Persistence & QA Testing",
        ],
        "custom": [
            "Solution Scoping & UX Design",
            "Core Implementation & Integration",
            "Testing & Launch Handoff",
        ],
    }

    skills = list(base_by_category.get(category, base_by_category["custom"]))
    for feat_id in confirmed_feature_ids:
        label = FEATURE_SKILL_LABELS.get(feat_id)
        if label and label not in skills:
            skills.append(label)
    return skills


def estimate_from_fields(
    fields: list[ParsedField],
    hourly_rate: int = 1000,
    title: str | None = None,
) -> EstimateResponse:
    """Compute a deterministic project estimate and proposal draft from CONFIRMED brief fields."""
    total_fields = len(fields)
    confirmed_fields = [f for f in fields if f.state == "CONFIRMED" and f.value.strip()]
    assumed_fields = [f for f in fields if f.state == "ASSUMED"]
    missing_fields = [f for f in fields if f.state == "MISSING"]

    confirmed_by_id: dict[str, ParsedField] = {f.id: f for f in confirmed_fields}
    project_type_field = confirmed_by_id.get("projectType")

    if not confirmed_fields or project_type_field is None:
        reason = (
            "No fields are confirmed yet — confirm at least the project type to calculate an estimate."
            if not confirmed_fields
            else "Project type is not confirmed yet — confirm or answer the project type to calculate an estimate."
        )
        return EstimateResponse(
            can_estimate=False,
            unavailable_reason=reason,
            hourly_rate=hourly_rate,
            confirmed_count=len(confirmed_fields),
            assumed_count=len(assumed_fields),
            missing_count=len(missing_fields),
        )

    category, (hours_min, hours_max) = _classify_project_type(project_type_field.value)
    is_design_only = category in ("logo", "poster")

    # Track confirmed features cleanly without double-counting
    confirmed_feature_ids: list[str] = []
    confirmed_feature_names: list[str] = []

    for f in confirmed_fields:
        if f.id in FEATURE_HOURS:
            if f.id not in confirmed_feature_ids:
                confirmed_feature_ids.append(f.id)
            confirmed_feature_names.append(f.value.strip())
            f_min, f_max = FEATURE_HOURS[f.id]
            hours_min += f_min
            hours_max += f_max
        elif f.section == "Features" and f.id not in ("bookingDetails", "featureDetails"):
            # Generic 'features' field or custom feature entry
            items = _split_list_items(f.value)
            matched_any_item = False
            for item in items[:6]:
                confirmed_feature_names.append(item)
                matched_kw = None
                for feat_id, pattern in FEATURE_KEYWORD_PATTERNS:
                    if pattern.search(item):
                        matched_kw = feat_id
                        break
                if matched_kw:
                    if matched_kw not in confirmed_feature_ids:
                        confirmed_feature_ids.append(matched_kw)
                        f_min, f_max = FEATURE_HOURS[matched_kw]
                        hours_min += f_min
                        hours_max += f_max
                    matched_any_item = True
                else:
                    hours_min += 8
                    hours_max += 14
                    matched_any_item = True
            if not matched_any_item and f.value.strip():
                confirmed_feature_names.append(f.value.strip())
                hours_min += 8
                hours_max += 14

    # Confirmed platform (e.g. generic app clarified as mobile / web / both)
    if "platform" in confirmed_by_id:
        plat = confirmed_by_id["platform"].value.lower()
        if "both" in plat or ("ios" in plat and "android" in plat) or ("mobile" in plat and "web" in plat):
            hours_min += 32
            hours_max += 48
        elif any(tok in plat for tok in ("mobile", "ios", "android")):
            hours_min += 16
            hours_max += 24
        else:
            hours_min += 8
            hours_max += 12

    # Confirmed booking details
    if "bookingDetails" in confirmed_by_id:
        bd = confirmed_by_id["bookingDetails"].value.lower()
        hours_min += 6
        hours_max += 10
        if any(tok in bd for tok in ("sync", "calendar", "reminder", "sms", "whatsapp", "payment", "deposit", "trainer", "staff", "multi")):
            hours_min += 4
            hours_max += 6

    # Confirmed generic feature details
    if "featureDetails" in confirmed_by_id:
        fd_items = _split_list_items(confirmed_by_id["featureDetails"].value)
        extra_clauses = max(0, min(3, len(fd_items) - 1))
        hours_min += 6 + extra_clauses * 2
        hours_max += 10 + extra_clauses * 3

    # Confirmed pages / screens
    confirmed_pages_count = 0
    if "pages" in confirmed_by_id:
        confirmed_pages_count = _count_pages(confirmed_by_id["pages"].value)
        hours_min += confirmed_pages_count * 3
        hours_max += confirmed_pages_count * 5

    # Confirmed design deliverables
    confirmed_deliverables_count = 0
    if "deliverables" in confirmed_by_id:
        deliv_items = _split_list_items(confirmed_by_id["deliverables"].value)
        confirmed_deliverables_count = max(1, min(8, len(deliv_items)))
        hours_min += confirmed_deliverables_count * 2
        hours_max += confirmed_deliverables_count * 3

    # Confirmed style direction
    if "style" in confirmed_by_id:
        style_lower = confirmed_by_id["style"].value.lower()
        if is_design_only:
            hours_min += 3
            hours_max += 5
        elif any(tok in style_lower for tok in ("premium", "luxury", "editorial", "bold", "custom")):
            hours_min += 8
            hours_max += 12
        else:
            hours_min += 5
            hours_max += 8

    # Confirmed business & target customers context
    if "business" in confirmed_by_id:
        hours_min += 1 if is_design_only else 2
        hours_max += 2 if is_design_only else 4
    if "customers" in confirmed_by_id:
        hours_min += 1 if is_design_only else 2
        hours_max += 2 if is_design_only else 4

    hours_min = max(1, hours_min)
    hours_max = max(hours_min + 1, hours_max)

    # Timeline in weeks (~25 billable freelancer hours/week)
    weeks_min = max(1, round(hours_min / 25))
    weeks_max = max(weeks_min + 1, math.ceil(hours_max / 25))

    # Cost range = hours range * hourly_rate
    cost_min = hours_min * hourly_rate
    cost_max = hours_max * hourly_rate

    # Complexity classification
    midpoint_hours = (hours_min + hours_max) / 2
    complex_feature_count = sum(1 for fid in confirmed_feature_ids if fid in COMPLEX_FEATURES)
    complexity: Literal["Low", "Medium", "High"]
    if midpoint_hours >= 95 or complex_feature_count >= 3 or (category in ("mobile_app", "web_app", "ecommerce") and midpoint_hours >= 80):
        complexity = "High"
    elif midpoint_hours >= 35 or complex_feature_count >= 1:
        complexity = "Medium"
    else:
        complexity = "Low"

    # Risk evaluation + single-line explanation
    missing_labels = [f.label for f in missing_fields]
    assumed_labels = [f.label for f in assumed_fields]
    missing_ids = {f.id for f in missing_fields}

    budget_too_low = False
    if "budget" in confirmed_by_id:
        parsed_budget = _parse_budget_inr(confirmed_by_id["budget"].value)
        if parsed_budget is not None and parsed_budget < int(cost_min * 0.75):
            budget_too_low = True

    tight_deadline = False
    if "launchDate" in confirmed_by_id:
        tight_deadline = _is_tight_timeline(confirmed_by_id["launchDate"].value, weeks_min)

    risk_level: Literal["Low", "Medium", "High"]
    if budget_too_low:
        risk_level = "High"
        risk_reason = (
            f"Confirmed budget ({confirmed_by_id['budget'].value.strip()}) is below the estimated "
            f"{format_inr(cost_min)}–{format_inr(cost_max)} range."
        )
    elif tight_deadline:
        risk_level = "High"
        risk_reason = (
            f"Requested launch timeline ({confirmed_by_id['launchDate'].value.strip()}) is tighter than "
            f"the estimated {weeks_min}–{weeks_max} weeks."
        )
    elif len(missing_fields) >= 4 or ("booking" in confirmed_feature_ids and "bookingDetails" in missing_ids):
        risk_level = "High"
        sample_gaps = ", ".join(missing_labels[:3])
        extra = f" and {len(missing_labels) - 3} more" if len(missing_labels) > 3 else ""
        risk_reason = (
            f"{len(missing_fields)} fields are still missing ({sample_gaps}{extra}), "
            "so final scope and effort may shift once clarified."
        )
    elif len(missing_fields) >= 2 or len(assumed_fields) >= 1:
        risk_level = "Medium"
        parts: list[str] = []
        if missing_fields:
            parts.append(f"{len(missing_fields)} missing field" + ("s" if len(missing_fields) != 1 else ""))
        if assumed_fields:
            parts.append(f"{len(assumed_fields)} unconfirmed assumption" + ("s" if len(assumed_fields) != 1 else ""))
        risk_reason = " and ".join(parts).capitalize() + " could adjust scope or design revisions."
    else:
        risk_level = "Low"
        risk_reason = "Core scope, requirements, and direction are confirmed with minimal open questions."

    skills_required = _skills_for_project(category, confirmed_feature_ids)

    # Plain-words assumptions behind the estimate
    pt_label = project_type_field.value.strip()
    feature_count = len(confirmed_feature_names)
    feature_phrase = (
        f" with {', '.join(confirmed_feature_names).lower()}"
        if confirmed_feature_names
        else ""
    )
    assumptions_summary = (
        f"Based on {total_fields} brief fields ({len(confirmed_fields)} confirmed, "
        f"{feature_count} confirmed feature{'s' if feature_count != 1 else ''}), "
        f"and a {pt_label.lower()}{feature_phrase}."
    )

    assumptions: list[str] = [
        f"Calculated strictly from {len(confirmed_fields)} confirmed field{'s' if len(confirmed_fields) != 1 else ''}; unconfirmed or missing details are not priced in yet."
    ]
    if missing_labels or assumed_labels:
        pending_names = missing_labels + [f"{lbl} (assumed)" for lbl in assumed_labels]
        shown = ", ".join(pending_names[:4])
        suffix = f", +{len(pending_names) - 4} more" if len(pending_names) > 4 else ""
        assumptions.append(f"Open or unconfirmed items still pending confirmation: {shown}{suffix}.")
    if confirmed_pages_count:
        assumptions.append(f"Includes layout and build for {confirmed_pages_count} confirmed page{'s' if confirmed_pages_count != 1 else ''}/screen{'s' if confirmed_pages_count != 1 else ''}.")
    elif not is_design_only:
        assumptions.append("Assumes a standard starter structure until exact page/screen count is confirmed.")
    assumptions.append(
        f"Budget uses {format_inr(hourly_rate)}/hour; timeline assumes ~25 focused project hours per week."
    )

    # Proposal draft built from confirmed fields
    business_val = confirmed_by_id["business"].value.strip() if "business" in confirmed_by_id else ""
    customers_val = confirmed_by_id["customers"].value.strip() if "customers" in confirmed_by_id else ""

    scope_parts = [f"Design and deliver a {pt_label}"]
    if business_val:
        scope_parts.append(f"for {business_val}")
    if customers_val:
        scope_parts.append(f"tailored for {customers_val}")
    scope_summary = " ".join(scope_parts)
    if confirmed_feature_names:
        scope_summary += f", including {', '.join(confirmed_feature_names)}"
    scope_summary += "."

    deliverables: list[str] = []
    if is_design_only:
        deliverables.append(f"Custom {pt_label} concepts and final production artwork")
    else:
        deliverables.append(f"Responsive {pt_label} build, QA tested across desktop and mobile")
    for feat_name in confirmed_feature_names:
        deliverables.append(f"{feat_name} feature setup and verification")
    if "bookingDetails" in confirmed_by_id:
        deliverables.append(f"Booking workflow configured: {confirmed_by_id['bookingDetails'].value.strip()}")
    if "featureDetails" in confirmed_by_id:
        deliverables.append(f"Feature specifications implemented: {confirmed_by_id['featureDetails'].value.strip()}")
    if "pages" in confirmed_by_id:
        deliverables.append(f"Pages / screens included: {confirmed_by_id['pages'].value.strip()}")
    if "deliverables" in confirmed_by_id:
        deliverables.append(f"Files & usage formats: {confirmed_by_id['deliverables'].value.strip()}")
    if "style" in confirmed_by_id:
        deliverables.append(f"Confirmed visual direction: {confirmed_by_id['style'].value.strip()}")
    if "platform" in confirmed_by_id:
        deliverables.append(f"Target platform support: {confirmed_by_id['platform'].value.strip()}")
    deliverables.append("Final handoff documentation and launch support")

    timeline_text = f"{weeks_min}–{weeks_max} weeks from kickoff and deposit"
    if "launchDate" in confirmed_by_id:
        timeline_text += f" (client target: {confirmed_by_id['launchDate'].value.strip()})"

    budget_text = f"{format_inr(cost_min)} – {format_inr(cost_max)} ({hours_min}–{hours_max} hours at {format_inr(hourly_rate)}/hour)"

    if complexity == "High":
        payment_milestones = [
            "40% upfront at project kickoff",
            "30% on core build and feature milestone review",
            "30% on final delivery and launch handoff",
        ]
    else:
        payment_milestones = [
            "50% upfront at project kickoff",
            "50% on final delivery and approval",
        ]

    exclusions: list[str] = [
        "Domain registration, web hosting, and paid third-party SaaS or transaction fees",
        "Professional copywriting, photography, or paid stock media licenses unless provided",
        "Ongoing monthly maintenance, SEO retainers, or post-launch feature additions",
    ]
    if missing_labels:
        exclusions.append(
            f"Items not yet confirmed ({', '.join(missing_labels[:4])}) until scoped and agreed"
        )

    proposal = ProposalDraft(
        scope_summary=scope_summary,
        deliverables=deliverables,
        timeline=timeline_text,
        budget=budget_text,
        payment_milestones=payment_milestones,
        exclusions=exclusions,
    )

    return EstimateResponse(
        can_estimate=True,
        complexity=complexity,
        hours_min=hours_min,
        hours_max=hours_max,
        weeks_min=weeks_min,
        weeks_max=weeks_max,
        hourly_rate=hourly_rate,
        cost_min=cost_min,
        cost_max=cost_max,
        skills_required=skills_required,
        risk_level=risk_level,
        risk_reason=risk_reason,
        assumptions_summary=assumptions_summary,
        assumptions=assumptions,
        confirmed_count=len(confirmed_fields),
        assumed_count=len(assumed_fields),
        missing_count=len(missing_fields),
        proposal=proposal,
    )
