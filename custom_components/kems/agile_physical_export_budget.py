"""Final physical AC export allowance for price-ranked Agile dispatch.

Preserves the independent FoxESS command guard and protected home reserve.
The 15% SOC arrival target is aspirational, never an export entitlement.
"""

from __future__ import annotations

from datetime import UTC, datetime
from math import isfinite
from typing import Any


def _num(value: object) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(number, 0.0) if isfinite(number) else 0.0


def _time(value: object) -> datetime | None:
    try:
        value = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return value.astimezone(UTC) if value.tzinfo else None


def _finite_number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


def replay_final_forecast_path(
    basis: dict[str, Any], rows: list[dict[str, Any]], *, now: datetime
) -> dict[str, Any]:
    """Replay only the final published allocations, never optimise or write."""
    result: dict[str, Any] = {
        "status": "unavailable",
        "reporting_only": True,
        "hardware_writes": "forbidden",
        "dispatch_authority": "unchanged",
        "arrival_guaranteed": False,
    }

    def withheld(reason: str) -> dict[str, Any]:
        return {**result, "reason": reason}

    start = _time(basis.get("generated_at"))
    deadline = _time(basis.get("deadline"))
    if (
        now.tzinfo is None
        or start != now.astimezone(UTC)
        or deadline is None
        or deadline <= now.astimezone(UTC)
    ):
        return withheld("missing_or_mismatched_scan")
    if basis.get("excluded_event_window") is not False:
        return withheld("reserved_event_discharge_requires_separate_path")
    keys = (
        "capacity_kwh",
        "initial_soc_percent",
        "house_floor_percent",
        "export_floor_percent",
        "charge_efficiency",
        "discharge_efficiency",
        "max_charge_kw",
        "export_limit_kw",
        "fallback_house_kw",
    )
    values = [_finite_number(basis.get(key)) for key in keys]
    if any(value is None for value in values):
        return withheld("invalid_model_parameters")
    capacity, soc, house_floor, export_floor, ce, de, charge, limit, house = values
    if not (
        0 < capacity <= 300
        and 10 <= house_floor <= export_floor <= 100
        and 15 <= export_floor
        and house_floor <= soc <= 100
        and 0 < ce <= 1
        and 0 < de <= 1
        and min(charge, limit, house) >= 0
    ):
        return withheld("invalid_model_parameters")

    segments = []
    raw = basis.get("segments")
    if not isinstance(raw, list) or not raw or len(raw) > 600:
        return withheld("missing_or_unbounded_segments")
    for item in raw:
        if not isinstance(item, dict):
            return withheld("invalid_segment")
        left, right = _time(item.get("start")), _time(item.get("end"))
        solar = _finite_number(item.get("solar_kw"))
        battery = _finite_number(item.get("battery_kw"))
        load = _finite_number(item.get("house_kw"))
        if load is None:
            load = house
        if (
            left is None
            or right is None
            or right <= left
            or solar is None
            or battery is None
            or min(solar, battery, load) < 0
        ):
            return withheld("invalid_segment")
        left, right = max(left, start), min(right, deadline)
        if right > left:
            segments.append((left, right, solar, battery, load))
    segments.sort()
    cursor = start
    for left, right, *_ in segments:
        if left != cursor:
            return withheld("segment_gap_or_overlap")
        cursor = right
    if cursor != deadline:
        return withheld("incomplete_deadline_coverage")

    slots = []
    for row in rows:
        if not isinstance(row, dict):
            return withheld("invalid_final_slot")
        left, right = _time(row.get("valid_from")), _time(row.get("valid_to"))
        amount = _finite_number(row.get("planned_battery_export_kwh"))
        if (
            left is None
            or right is None
            or right <= left
            or amount is None
            or amount < 0
        ):
            return withheld("invalid_final_slot")
        left, right = max(left, start), min(right, deadline)
        if right <= left:
            return withheld("final_slot_outside_horizon")
        slots.append((left, right, amount))
    slots.sort()
    if any(a[1] > b[0] for a, b in zip(slots, slots[1:], strict=False)):
        return withheld("overlapping_final_slots")

    # Allocate each fixed slot by the same shared-inverter segment capacity
    # weighting used by the original chronological scheduler.
    scheduled = [0.0] * len(segments)
    for left, right, amount in slots:
        shares = []
        for a, b, solar, battery, load in segments:
            hours = max((min(b, right) - max(a, left)).total_seconds(), 0) / 3600
            house_kw = min(max(load - solar, 0.0), battery)
            shares.append(min(max(battery - house_kw, 0.0), limit) * hours)
        available = sum(shares)
        if amount > available + 1e-7:
            return withheld("final_slot_exceeds_model_capacity")
        if amount > 0:
            if available <= 0:
                return withheld("final_slot_exceeds_model_capacity")
            for i, share in enumerate(shares):
                scheduled[i] += amount * share / available

    stored = capacity * soc / 100
    minimum = stored
    house_ac = stored_solar = solar_spill = 0.0
    for (left, right, solar, battery, load), exported in zip(
        segments, scheduled, strict=True
    ):
        hours = (right - left).total_seconds() / 3600
        home = min(max(load - solar, 0.0), battery) * hours
        house_ac += home
        stored -= home / de
        if stored < capacity * house_floor / 100 - 1e-7:
            return withheld("house_floor_not_met_in_model")
        if exported > 1e-9 and stored - exported / de < (
            capacity * export_floor / 100 - 1e-7
        ):
            return withheld("export_floor_not_met_in_model")
        stored -= exported / de
        minimum = min(minimum, stored)
        surplus = max(solar - load, 0.0) * hours
        gain = min(min(surplus, charge * hours) * ce, max(capacity - stored, 0.0))
        stored += gain
        stored_solar += gain
        solar_spill += max(surplus - gain / ce, 0.0)
    return {
        **result,
        "status": "guarded_chronological_forecast_replay",
        "basis": "fixed_final_ac_allocations_and_same_scan_forecast",
        "guarded_conditional_ending_soc_percent": round(100 * stored / capacity, 3),
        "minimum_model_soc_percent": round(100 * minimum / capacity, 3),
        "forecast_house_battery_ac_kwh": round(house_ac, 3),
        "guarded_battery_export_ac_kwh": round(sum(scheduled), 3),
        "forecast_solar_stored_kwh": round(stored_solar, 3),
        "forecast_solar_spill_kwh": round(solar_spill, 3),
        "segments_replayed": len(segments),
        "future_solar_borrowing": False,
    }


def reconcile_guarded_arrival_soc(
    plan: dict[str, Any], *, final_export_ac_kwh: float
) -> dict[str, Any]:
    """Read-only conditional SOC forecast *after* the verified physical cap.

    The forecast-path scheduler's 10% endpoint represents its uncapped
    theoretical discharge path. It is not evidence that the final protected
    export allocation will reach that value. Do not change any dispatch
    target, original forecast or controller authority here.
    """
    result: dict[str, Any] = {
        "status": "unavailable",
        "reporting_only": True,
        "hardware_writes": "forbidden",
        "dispatch_authority": "unchanged",
        "theoretical_model_ending_soc_percent": None,
        "guarded_conditional_ending_soc_percent": None,
    }
    path = plan.get("forecast_path_scheduler")
    proof = plan.get("physical_planning_evidence")
    budget = plan.get("physical_house_budget_evidence")
    if (
        not isinstance(path, dict)
        or not path.get("available")
        or not isinstance(proof, dict)
        or not proof.get("available")
        or not isinstance(budget, dict)
        or not budget.get("available")
    ):
        result["reason"] = "same_scan_physical_planning_or_path_unavailable"
        return result

    # No-solar model only: the path scheduler has not established a
    # chronological reconciliation when stored future solar is nonzero.
    if _num(path.get("forecast_solar_stored_kwh")) > 1e-6:
        result["reason"] = "solar_chronology_requires_full_path_replay"
        return result

    soc = _num(plan.get("planning_soc_percent"))
    physical_energy = _num(proof.get("physical_energy_lower_bound_kwh"))
    exported_stored = _num(budget.get("exportable_stored_kwh"))
    exported_ac = _num(budget.get("exportable_ac_kwh"))
    house_ac = _num(plan.get("predicted_house_battery_discharge_kwh"))
    theoretical_export_ac = _num(path.get("planned_battery_export_kwh"))
    if (
        soc <= 0.0
        or physical_energy <= 0.0
        or exported_stored <= 0.0
        or exported_ac <= 0.0
    ):
        result["reason"] = "no_verified_capacity_or_efficiency_basis"
        return result
    capacity_kwh = physical_energy / (soc / 100.0)
    discharge_efficiency = exported_ac / exported_stored
    if not (
        isfinite(capacity_kwh)
        and 0 < capacity_kwh <= 300
        and 0 < discharge_efficiency <= 1.0
    ):
        result["reason"] = "invalid_physical_capacity_or_efficiency"
        return result

    guarded_ac = min(_num(final_export_ac_kwh), exported_ac)
    stored_discharge = (house_ac + guarded_ac) / discharge_efficiency
    unbounded_soc = soc - 100.0 * stored_discharge / capacity_kwh
    floor = max(_num(plan.get("household_hard_floor_soc_percent")), 10.0)
    projected = max(floor, min(unbounded_soc, 100.0))
    theoretical_soc = _num(path.get("ending_soc_percent"))
    result.update(
        {
            "status": "guarded_physical_budget_projection",
            "basis": (
                "verified physical planning SOC less forecast house AC discharge "
                "and final guarded export AC; no future solar credited"
            ),
            "theoretical_model_ending_soc_percent": round(theoretical_soc, 3),
            "guarded_conditional_ending_soc_percent": round(projected, 3),
            "physical_planning_soc_percent": round(soc, 3),
            "forecast_house_battery_ac_kwh": round(house_ac, 3),
            "theoretical_model_battery_export_ac_kwh": round(theoretical_export_ac, 3),
            "guarded_battery_export_ac_kwh": round(guarded_ac, 3),
            "theoretical_export_above_guarded_budget_ac_kwh": round(
                max(theoretical_export_ac - guarded_ac, 0.0), 3
            ),
            "capacity_kwh": round(capacity_kwh, 3),
            "discharge_efficiency": round(discharge_efficiency, 5),
            "arrival_guaranteed": False,
            "note": (
                "A conditional remaining-day house-demand projection, not a "
                "guaranteed arrival SOC or an instruction to discharge to 10%. "
                "The independent 15% deliberate-export/10% home floor still wins."
            ),
        }
    )
    return result


def cap_physical_ac_export(
    state: dict[str, Any], plan: dict[str, Any], *, now: datetime
) -> dict[str, Any]:
    """Limit final paid export, after all ledger, path and deadline planners."""
    replay_basis = plan.pop("_guarded_forecast_replay_input", None)
    proof = plan.get("physical_planning_evidence")
    evidence = plan.get("physical_house_budget_evidence")
    rows = plan.get("selected_slots")
    if (
        not plan.get("available")
        or not isinstance(proof, dict)
        or not proof.get("available")
        or not isinstance(evidence, dict)
        or not evidence.get("available")
        or not isinstance(rows, list)
    ):
        return plan

    # No verified budget means no intentional export. The independent guard
    # continues to own the physical hardware floor.
    ac = _num(evidence.get("exportable_ac_kwh"))
    ranked = sorted(
        (row for row in rows if isinstance(row, dict)),
        key=lambda row: (
            -_num(row.get("rate_pence")),
            _time(row.get("valid_from")) or now.astimezone(UTC),
        ),
    )
    remaining = ac
    grants = {}
    for row in ranked:
        start = _time(row.get("valid_from"))
        end = _time(row.get("valid_to"))
        if start is None or end is None or end <= now.astimezone(UTC):
            continue
        amount = min(_num(row.get("planned_battery_export_kwh")), remaining)
        grants[start] = round(amount, 3)
        remaining = max(remaining - amount, 0.0)

    selected = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        start = _time(row.get("valid_from"))
        grant = grants.get(start, 0.0)
        if grant <= 0:
            continue
        updated = dict(row)
        updated["planned_battery_export_kwh"] = grant
        house = _num(updated.get("planned_battery_to_home_kwh"))
        updated["planned_total_battery_discharge_kwh"] = round(house + grant, 3)
        selected.append(updated)
    selected.sort(key=lambda row: _time(row.get("valid_from")) or now.astimezone(UTC))

    for group in (plan.get("total_discharge_selected_slots"), state.get("today_slots")):
        if not isinstance(group, list):
            continue
        for row in group:
            if not isinstance(row, dict):
                continue
            start = _time(row.get("valid_from"))
            if start not in grants:
                continue
            grant = grants[start]
            house = _num(row.get("planned_battery_to_home_kwh"))
            row["planned_total_battery_discharge_kwh"] = round(house + grant, 3)
            row["planned_battery_export_kwh"] = grant
            if group is state.get("today_slots"):
                row["rolling_planned_battery_export_kwh"] = grant
                row["battery_export_kwh"] = grant
                if grant <= 0:
                    row["rolling_action"] = "house first — physical export budget"
                    row["actions"] = [row["rolling_action"]]

    current = now.astimezone(UTC)
    active = next(
        (
            row
            for row in selected
            if (_time(row.get("valid_from")) or current)
            <= current
            < (_time(row.get("valid_to")) or current)
        ),
        None,
    )
    export_kw = 0.0
    if active:
        end = _time(active.get("valid_to"))
        hours = max((end - current).total_seconds() / 3600, 1e-6)
        export_kw = min(
            _num(plan.get("current_battery_export_target_kw")),
            _num(active.get("planned_battery_export_kwh")) / hours,
        )

    total = round(sum(_num(row["planned_battery_export_kwh"]) for row in selected), 3)
    original = _num(plan.get("planned_battery_export_kwh"))
    house_kw = _num(plan.get("current_house_battery_kw"))
    plan.update(
        {
            "selected_slots": selected,
            "next_export_slot": next(
                (
                    dict(row)
                    for row in selected
                    if (_time(row.get("valid_to")) or current) > current
                ),
                None,
            ),
            "planned_battery_export_kwh": total,
            "exportable_battery_energy_kwh": total,
            "current_battery_export_target_kw": round(export_kw, 3),
            "current_battery_discharge_target_kw": round(house_kw + export_kw, 3),
            "physical_ac_export_budget_applied": True,
            "physical_ac_export_budget_kwh": round(ac, 3),
            "physical_ac_export_budget_removed_kwh": round(max(original - total, 0), 3),
        }
    )
    house_total = plan.get("predicted_house_battery_discharge_kwh")
    if house_total is not None:
        plan["planned_total_battery_discharge_kwh"] = round(
            _num(house_total) + total, 3
        )
    # This must be the last projection: all physical AC export cuts are final.
    projection = reconcile_guarded_arrival_soc(plan, final_export_ac_kwh=total)
    if isinstance(replay_basis, dict):
        replay = replay_final_forecast_path(replay_basis, selected, now=now)
        path = plan.get("forecast_path_scheduler")
        replay["theoretical_model_ending_soc_percent"] = (
            path.get("ending_soc_percent") if isinstance(path, dict) else None
        )
        # Retain the original no-solar projection for comparison, but publish
        # only the fixed-path result when chronological evidence is supplied.
        projection = replay
    plan["forecast_path_budget_reconciliation"] = projection
    plan["forecast_path_reconciled_ending_soc_percent"] = projection.get(
        "guarded_conditional_ending_soc_percent"
    )
    plan["forecast_path_theoretical_ending_soc_percent"] = projection.get(
        "theoretical_model_ending_soc_percent"
    )
    return plan
