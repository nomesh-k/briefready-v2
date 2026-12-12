"""Deterministic Scope Creep Detector comparing current brief fields against baseline."""

from datetime import datetime

from app.schemas.brief import ScopeCreepItem, ScopeCreepResponse
from app.schemas.parse import ParsedField
from app.services.estimator import estimate_from_fields, format_inr


def _format_hours_delta(h_min: int, h_max: int) -> str:
    if h_min == h_max:
        return f"+{h_min} hours"
    return f"+{h_min}\u2013{h_max} hours"


def _format_cost_delta(c_min: int, c_max: int) -> str:
    if c_min == c_max:
        return f"+{format_inr(c_min)}"
    return f"+{format_inr(c_min)}\u2013{format_inr(c_max)}"


def detect_scope_creep(
    baseline_fields: list[ParsedField] | None,
    current_fields: list[ParsedField],
    hourly_rate: int = 1000,
    title: str | None = None,
    baseline_set_at: datetime | None = None,
) -> ScopeCreepResponse:
    """Detect scope-expanding changes from CONFIRMED fields only against the baseline."""
    if not baseline_fields:
        return ScopeCreepResponse(
            has_baseline=False,
            status_label="Generate an estimate first to set the scope baseline",
            hourly_rate=hourly_rate,
        )

    baseline_est = estimate_from_fields(baseline_fields, hourly_rate=hourly_rate, title=title)
    if not baseline_est.can_estimate or baseline_est.hours_min is None or baseline_est.hours_max is None:
        return ScopeCreepResponse(
            has_baseline=False,
            status_label="Generate an estimate first to set the scope baseline",
            hourly_rate=hourly_rate,
        )

    current_est = estimate_from_fields(current_fields, hourly_rate=hourly_rate, title=title)
    base_h_min = baseline_est.hours_min
    base_h_max = baseline_est.hours_max
    base_c_min = base_h_min * hourly_rate
    base_c_max = base_h_max * hourly_rate

    curr_h_min = current_est.hours_min if current_est.can_estimate and current_est.hours_min is not None else 0
    curr_h_max = current_est.hours_max if current_est.can_estimate and current_est.hours_max is not None else 0
    curr_c_min = curr_h_min * hourly_rate
    curr_c_max = curr_h_max * hourly_rate

    total_extra_h_min = max(0, curr_h_min - base_h_min)
    total_extra_h_max = max(0, curr_h_max - base_h_max)
    total_extra_c_min = total_extra_h_min * hourly_rate
    total_extra_c_max = total_extra_h_max * hourly_rate

    base_by_id = {f.id: f for f in baseline_fields}
    items: list[ScopeCreepItem] = []

    for curr_f in current_fields:
        if curr_f.state != "CONFIRMED" or not curr_f.value.strip():
            continue

        base_f = base_by_id.get(curr_f.id)
        curr_val = curr_f.value.strip()

        if base_f is not None:
            if base_f.state == "CONFIRMED" and base_f.value.strip() == curr_val:
                continue
            with_curr = [curr_f if bf.id == curr_f.id else bf for bf in baseline_fields]
        else:
            with_curr = [*baseline_fields, curr_f]

        cf_est = estimate_from_fields(with_curr, hourly_rate=hourly_rate, title=title)
        cf_h_min = cf_est.hours_min or 0
        cf_h_max = cf_est.hours_max or 0
        delta_h_min = max(0, cf_h_min - base_h_min)
        delta_h_max = max(0, cf_h_max - base_h_max)

        if delta_h_min == 0 and delta_h_max == 0:
            continue

        delta_c_min = delta_h_min * hourly_rate
        delta_c_max = delta_h_max * hourly_rate

        if base_f is None:
            items.append(
                ScopeCreepItem(
                    field_id=curr_f.id,
                    field_label=curr_f.label,
                    change_type="added",
                    summary=f"Added field: {curr_val}",
                    old_value=None,
                    new_value=curr_val,
                    extra_hours_min=delta_h_min,
                    extra_hours_max=delta_h_max,
                    extra_cost_min=delta_c_min,
                    extra_cost_max=delta_c_max,
                )
            )
        elif base_f.state == "MISSING":
            items.append(
                ScopeCreepItem(
                    field_id=curr_f.id,
                    field_label=curr_f.label,
                    change_type="confirmed_new",
                    summary=f"Missing \u2192 Confirmed: {curr_val}",
                    old_value="Missing",
                    new_value=curr_val,
                    extra_hours_min=delta_h_min,
                    extra_hours_max=delta_h_max,
                    extra_cost_min=delta_c_min,
                    extra_cost_max=delta_c_max,
                )
            )
        elif base_f.state == "CONFIRMED":
            old_val = base_f.value.strip()
            items.append(
                ScopeCreepItem(
                    field_id=curr_f.id,
                    field_label=curr_f.label,
                    change_type="changed",
                    summary=f"{old_val} \u2192 {curr_val}",
                    old_value=old_val,
                    new_value=curr_val,
                    extra_hours_min=delta_h_min,
                    extra_hours_max=delta_h_max,
                    extra_cost_min=delta_c_min,
                    extra_cost_max=delta_c_max,
                )
            )
        else:
            old_val = base_f.value.strip()
            items.append(
                ScopeCreepItem(
                    field_id=curr_f.id,
                    field_label=curr_f.label,
                    change_type="estimate_increase",
                    summary=f"Assumed ({old_val}) \u2192 Confirmed: {curr_val}",
                    old_value=old_val,
                    new_value=curr_val,
                    extra_hours_min=delta_h_min,
                    extra_hours_max=delta_h_max,
                    extra_cost_min=delta_c_min,
                    extra_cost_max=delta_c_max,
                )
            )

    has_scope_creep = (total_extra_h_min > 0 or total_extra_h_max > 0)
    if has_scope_creep and not items:
        items.append(
            ScopeCreepItem(
                field_id="estimate",
                field_label="Confirmed scope",
                change_type="estimate_increase",
                summary="Confirmed changes push the current estimate above the baseline",
                old_value=None,
                new_value=None,
                extra_hours_min=total_extra_h_min,
                extra_hours_max=total_extra_h_max,
                extra_cost_min=total_extra_c_min,
                extra_cost_max=total_extra_c_max,
            )
        )

    if not has_scope_creep:
        items = []
        status_label = "No scope creep"
    else:
        status_label = (
            f"Scope creep detected: {_format_hours_delta(total_extra_h_min, total_extra_h_max)}, "
            f"{_format_cost_delta(total_extra_c_min, total_extra_c_max)}"
        )

    return ScopeCreepResponse(
        has_baseline=True,
        status_label=status_label,
        has_scope_creep=has_scope_creep,
        hourly_rate=hourly_rate,
        baseline_hours_min=base_h_min,
        baseline_hours_max=base_h_max,
        baseline_cost_min=base_c_min,
        baseline_cost_max=base_c_max,
        baseline_set_at=baseline_set_at,
        current_hours_min=curr_h_min,
        current_hours_max=curr_h_max,
        current_cost_min=curr_c_min,
        current_cost_max=curr_c_max,
        extra_hours_min=total_extra_h_min,
        extra_hours_max=total_extra_h_max,
        extra_cost_min=total_extra_c_min,
        extra_cost_max=total_extra_c_max,
        items=items,
    )
