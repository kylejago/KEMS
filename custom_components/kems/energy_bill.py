"""Canonical Live Data vs KEMS bill-equivalent energy-cost contract."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from typing import Any
from zoneinfo import ZoneInfo

from .kems_core import KEMSData, ScenarioSummary, Snapshot
from .product_types import (
    EXPORT_TARIFF_TYPE_AGILE,
    EXPORT_TARIFF_TYPE_FIXED,
    EXPORT_TARIFF_TYPE_NONE,
    kems_strategy_label,
)

PERIODS = {
    "today": (0, "Today"),
    "yesterday": (1, "Yesterday"),
    "this_week": (0, "This Week"),
    "last_week": (0, "Last Week"),
    "7_days": (7, "Last 7 days"),
    "this_month": (0, "This Month"),
    "last_month": (0, "Last Month"),
    "30_days": (30, "Last 30 days"),
    "year": (-1, "This Year"),
    "365_days": (365, "Rolling 365 evidence"),
    "all_time": (0, "All tracked evidence"),
}


def _f(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _daily(
    closed: Mapping[str, Mapping[str, Any]],
    tracking_date: date | None,
    tracking: Mapping[str, Any] | None,
) -> dict[date, dict[str, float]]:
    output: dict[date, dict[str, float]] = {}
    for key, values in closed.items():
        try:
            day = date.fromisoformat(str(key))
        except ValueError:
            continue
        output[day] = {
            str(name): float(value)
            for name, value in values.items()
            if isinstance(value, (int, float))
        }
    if tracking_date is not None and tracking:
        output[tracking_date] = {
            str(name): float(value)
            for name, value in tracking.items()
            if isinstance(value, (int, float))
        }
    return output


def _bounds(key: str, today: date, days: set[date]) -> tuple[date, date]:
    if key == "today":
        return today, today
    if key == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    week_start = today - timedelta(days=today.weekday())
    if key == "this_week":
        return week_start, today
    if key == "last_week":
        end = week_start - timedelta(days=1)
        return end - timedelta(days=6), end
    if key == "7_days":
        return today - timedelta(days=6), today
    if key == "this_month":
        return today.replace(day=1), today
    if key == "last_month":
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    if key == "30_days":
        return today - timedelta(days=29), today
    if key == "year":
        return today.replace(month=1, day=1), today
    if key == "365_days":
        return today - timedelta(days=364), today
    return (min(days), today) if days else (today, today)


def _period_evidence(
    daily: Mapping[date, Mapping[str, float]],
    start: date,
    end: date,
    today: date,
) -> dict[str, Any]:
    """Expose only independently saved closed-day completion evidence."""
    included = [day for day in daily if start <= day <= end]
    expected = (end - start).days + 1
    complete_days = sum(
        1
        for day in included
        if day < today and _f(daily[day].get("__data_complete", 1.0)) >= 0.5
    )
    return {
        "days_expected": expected,
        "complete_days": complete_days,
        "incomplete_days": len(included) - complete_days,
        "data_complete": bool(
            end < today and len(included) == expected and complete_days == expected
        ),
        "evidence_source": "persisted_daily_financial_ledger",
    }


def _standing_maps(
    records: list[Snapshot],
) -> tuple[dict[date, float], dict[date, float]]:
    electricity: dict[date, float] = {}
    gas: dict[date, float] = {}
    for item in sorted(records, key=lambda row: row.timestamp):
        day = item.timestamp.date()
        if item.electricity_standing_charge is not None:
            electricity[day] = max(float(item.electricity_standing_charge), 0.0)
        if item.gas_standing_charge is not None:
            gas[day] = max(float(item.gas_standing_charge), 0.0)
    return electricity, gas


def _standing(
    days: set[date], known: Mapping[date, float], fallback: float | None
) -> tuple[float, int]:
    default = max(_f(fallback), 0.0)
    total = 0.0
    estimated = 0
    for day in days:
        if day in known:
            total += known[day]
        else:
            total += default
            estimated += 1
    return round(total, 2), estimated


def _sum(rows: list[Mapping[str, Any]], field: str) -> float:
    return sum(_f(row.get(field)) for row in rows)


def _gas(
    rows: list[Mapping[str, Any]],
    days: set[date],
    standing_by_day: Mapping[date, float],
    fallback: float | None,
    available: bool,
) -> dict[str, Any]:
    if not available:
        return {
            "gas_available": False,
            "gas_usage_cost_pence": None,
            "gas_standing_charge_pence": None,
            "gas_total_cost_pence": None,
            "gas_usage_kwh": None,
        }
    total = round(_sum(rows, "gas_cost_pence"), 2)
    standing, estimated = _standing(days, standing_by_day, fallback)
    return {
        "gas_available": True,
        "gas_usage_cost_pence": round(total - standing, 2),
        "gas_standing_charge_pence": standing,
        "gas_total_cost_pence": total,
        "gas_usage_kwh": round(_sum(rows, "gas_consumption_kwh"), 3),
        "gas_standing_estimated_days": estimated,
    }


def _settled_power_down_reward(
    data: KEMSData,
    start: date,
    end: date,
    now: datetime,
) -> float | None:
    """Return the retained completed Power Down reward for this bill period."""
    result = data.last_power_down
    if (
        not result.available
        or result.completed_successfully is not True
        or result.session_start is None
        or result.bonus_pence is None
    ):
        return None

    event_at = result.session_start
    if event_at.tzinfo is not None and now.tzinfo is not None:
        event_at = event_at.astimezone(now.tzinfo)
    if not start <= event_at.date() <= end:
        return None
    return round(max(_f(result.bonus_pence), 0.0), 2)


_LONDON = ZoneInfo("Europe/London")


def _nonnegative(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if isfinite(n) and n >= 0 else None


def _aware(value: Any) -> datetime | None:
    try:
        dt = (
            value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        )
        return dt.astimezone(UTC) if dt.utcoffset() is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def _power_down_by_day(receipts, now):
    """Use one retained receipt per event; never count normal export again."""
    days = {}
    windows = {}
    for receipt in receipts.values():
        if not isinstance(receipt, Mapping):
            continue
        pence = _nonnegative(receipt.get("pence"))
        try:
            day = date.fromisoformat(receipt.get("day", ""))
        except (TypeError, ValueError):
            continue
        if pence is None or day > now.astimezone(_LONDON).date():
            continue
        awarded = (
            receipt.get("supplier_settled") is True
            and receipt.get("basis") == "supplier_awarded_octopoints"
        )
        estimate = receipt.get("supplier_settled") is False and receipt.get(
            "basis"
        ) in (
            "meter_supported_modelled_power_down_bonus",
            "meter_supported_supplier_interval_power_down_bonus",
        )
        if not awarded and not estimate:
            continue
        start, end = _aware(receipt.get("start")), _aware(receipt.get("end"))
        if start is not None and end is not None:
            if not start < end <= now or end.astimezone(_LONDON).date() != day:
                continue
            key = (start, end)
            prior = windows.get(key)
            # Supplier award replaces the modelled estimate. Conflicting
            # awards for the same event window are not additive.
            if prior is not None and (prior[1] or not awarded):
                continue
            windows[key] = (day, awarded, pence)
        else:
            # Older meter-supported receipts are already keyed by event ID.
            # The recorder rejects ambiguous same-day provider aliases.
            if awarded:
                continue
            totals = days.setdefault(day, [0.0, 0.0])
            totals[1] += pence
    for day, awarded, pence in windows.values():
        days.setdefault(day, [0.0, 0.0])[0 if awarded else 1] += pence
    return days


def _ev_discount_by_day(
    actual,
    records,
    buckets,
    now,
    *,
    paid_export,
    happy_hour_receipts=(),
    matched_baseline_discounts=None,
):
    """Match sampled EV discounts to the gross native day-rate replay.

    The existing trace proves only bounded candidate intervals, not supplier
    settlement. Require matching whole-day gross replay and same-price
    half-hour grid capacity; do not deduct an unsupported trace estimate
    from a supplier-adjusted bill or extrapolate missing intervals.
    """
    candidates = {}
    pending = {}
    for key, row in buckets.items():
        if not isinstance(row, Mapping):
            continue
        start = _aware(key)
        end = _aware(row.get("last_end"))
        energy = _nonnegative(row.get("estimated_candidate_ev_kwh"))
        gross = _nonnegative(row.get("day_rate_comparison_pence"))
        cheap = _nonnegative(row.get("estimated_ev_charge_pence"))
        seconds = _nonnegative(row.get("covered_seconds"))
        if (
            start is None
            or end is None
            or start.timestamp() % 1800
            or not start < end < start + timedelta(minutes=30)
            or end > now
            or energy is None
            or energy <= 0
            or gross is None
            or cheap is None
            or not 0 <= cheap < gross
            or seconds is None
            or not 0 < seconds <= (end - start).total_seconds()
        ):
            continue
        day = start.astimezone(_LONDON).date()
        if day not in actual:
            continue
        if start in candidates:
            continue
        candidates[start] = (day, energy, gross, cheap)
        pending[day] = pending.get(day, 0.0) + gross - cheap
    if not candidates or not paid_export:
        return {}, pending

    # Reconstruct the gross CT-based replay using the same left-observation
    # interval limit as the native simulation. Missing/fallback telemetry
    # cannot prove the gross basis. Cross-day boundary uncertainty stays pending.
    wanted_days = set(pending)
    daily_gross = {}
    invalid_days = set()
    slots = {}
    baseline_gross = {}
    baseline_invalid = set()
    baseline_ev_slots = {}
    ordered = sorted(records, key=lambda item: item.timestamp)
    for left, right in zip(ordered, ordered[1:], strict=False):
        a, b = _aware(left.timestamp), _aware(right.timestamp)
        if a is None or b is None or b <= a:
            continue
        day = a.astimezone(_LONDON).date()
        if day not in wanted_days:
            continue
        if b.astimezone(_LONDON).date() != day:
            continue
        hours = min((b - a).total_seconds() / 3600, 0.5)
        rate = _nonnegative(getattr(left, "current_import_rate", None))
        grid = _nonnegative(getattr(left, "grid_import_kw", None))
        if (
            rate is None
            or grid is None
            or "current_import_rate" in getattr(left, "tariff_stale_fields", ())
            or "grid_import_kw" in getattr(left, "stale_fields", ())
            or (
                getattr(left, "house_load_kw", None) is None
                and getattr(left, "grid_import_kw", None) is None
            )
            or (
                getattr(right, "house_load_kw", None) is None
                and getattr(right, "grid_import_kw", None) is None
            )
        ):
            invalid_days.add(day)
            continue
        daily_gross[day] = daily_gross.get(day, 0.0) + grid * hours * rate
        load = _nonnegative(getattr(left, "house_load_kw", None))
        if load is None or "house_load_kw" in getattr(left, "stale_fields", ()):
            baseline_invalid.add(day)
        else:
            baseline_gross[day] = baseline_gross.get(day, 0.0) + load * hours * rate
        if (
            getattr(left, "off_peak", None) is not False
            or getattr(left, "cheap_period_confirmed", False)
            or getattr(left, "saving_session_active", False)
        ):
            continue
        # Only count the part of a priced interval in its own half-hour.
        slot = datetime.fromtimestamp(int(a.timestamp() // 1800) * 1800, UTC)
        if slot not in candidates:
            continue
        expected_rate = candidates[slot][2] / candidates[slot][1]
        if abs(expected_rate - rate) > 0.01:
            continue
        overlap = min(hours, (slot + timedelta(minutes=30) - a).total_seconds() / 3600)
        slots[slot] = slots.get(slot, 0.0) + grid * max(overlap, 0.0)
        bus = getattr(left, "shared_bus_ev_audit", {}) or {}
        ev = _nonnegative(getattr(left, "ev_power_kw", None))
        ev_age = _nonnegative(getattr(left, "ev_power_age_seconds", None))
        site = _nonnegative(bus.get("site_load_kw"))
        witnessed_ev = _nonnegative(bus.get("ev_power_kw"))
        if (
            (
                bus.get("status") in ("net_allocation_consistent", "deviation")
                or getattr(left, "ev_load_in_house_load", None) is True
            )
            and getattr(left, "ev_charging", None) is True
            and ev is not None
            and ev_age is not None
            and ev_age <= 90
            and load is not None
            and (
                getattr(left, "ev_load_in_house_load", None) is True
                or (
                    witnessed_ev is not None
                    and site is not None
                    and abs(site - load) <= 0.05
                    and abs(witnessed_ev - ev) <= 0.05
                )
            )
            and load >= ev
            and "ev_power_kw" not in getattr(left, "stale_fields", ())
        ):
            baseline_ev_slots[slot] = baseline_ev_slots.get(slot, 0.0) + ev * max(
                overlap, 0.0
            )

    # On mixed reward days, require the complete credited value to be
    # explained by non-overlapping retained completed Happy Hour receipts.
    reward_windows = {}
    for receipt in happy_hour_receipts:
        if not isinstance(receipt, Mapping) or receipt.get("completed") is not True:
            continue
        a, b = _aware(receipt.get("start")), _aware(receipt.get("end"))
        amount = _nonnegative(receipt.get("credit_pence"))
        if a is None or b is None or not a < b <= now or amount is None:
            continue
        day = a.astimezone(_LONDON).date()
        if b.astimezone(_LONDON).date() != day:
            continue
        reward_windows.setdefault(day, {})[(a, b)] = amount

    applied = {}
    for start, (day, energy, gross, cheap) in candidates.items():
        row = actual[day]
        native = _nonnegative(row.get("import_cost_pence"))
        windows = reward_windows.get(day, {})
        hh_credit = max(_f(row.get("happy_hour_estimated_credit_pence")), 0.0)
        hh_matched = hh_credit <= 0 or abs(sum(windows.values()) - hh_credit) <= 0.05
        overlaps_reward = any(
            a < start + timedelta(minutes=30) and start < b for a, b in windows
        )
        if (
            day in invalid_days
            or native is None
            or day not in daily_gross
            or abs(native - daily_gross[day]) > 0.05
            or slots.get(start, 0.0) + 0.001 < energy
            or not hh_matched
            or overlaps_reward
        ):
            continue
        discount = gross - cheap
        if applied.get(day, 0.0) + discount + hh_credit > native + 0.001:
            continue
        applied[day] = applied.get(day, 0.0) + discount
        pending[day] -= discount
        avoided = row.get("actual_avoided_import_value_pence")
        if (
            matched_baseline_discounts is not None
            and isinstance(avoided, (int, float))
            and isfinite(avoided)
            and day not in baseline_invalid
            and day in baseline_gross
            and abs(baseline_gross[day] - (native + avoided)) <= 0.05
            and baseline_ev_slots.get(start, 0.0) + 0.001 >= energy
        ):
            matched_baseline_discounts[day] = (
                matched_baseline_discounts.get(day, 0.0) + discount
            )
    return applied, {day: max(value, 0.0) for day, value in pending.items()}


def _live(
    rows: list[Mapping[str, Any]],
    days: set[date],
    elec_standing: Mapping[date, float],
    gas_standing: Mapping[date, float],
    data: KEMSData,
    gas_available: bool,
    *,
    power_down_awarded_pence: float = 0.0,
    power_down_estimated_pence: float = 0.0,
    ev_discount_pence: float = 0.0,
    ev_discount_pending_pence: float = 0.0,
) -> dict[str, Any]:
    if not rows:
        return {"ready": False, "total_energy_cost_pence": None}
    imported = round(_sum(rows, "import_cost_pence"), 2)
    exported = round(_sum(rows, "export_income_pence"), 2)
    standing, estimated = _standing(
        days,
        elec_standing,
        data.snapshot.electricity_standing_charge,
    )
    gas = _gas(rows, days, gas_standing, data.gas.standing_charge_pence, gas_available)
    electricity_total = round(imported + standing - exported, 2)
    gas_total = gas["gas_total_cost_pence"]
    total = round(electricity_total + gas_total, 2) if gas_total is not None else None

    # Preserve the metered/gross bill and the separate estimated Octopus
    # account refund. A reward is not a zero-priced meter import: Octopus
    # bills the day-rate energy and later credits eligible verified kWh.
    # Each persisted daily row already includes at most one verified credit
    # per individually booked hour; never reprice old hours at today's rate.
    credit = round(
        min(
            max(_sum(rows, "happy_hour_estimated_credit_pence"), 0.0),
            max(imported, 0.0),
        ),
        2,
    )
    credited_energy = round(max(_sum(rows, "happy_hour_credited_import_kwh"), 0.0), 3)
    ev_discount = round(
        min(max(ev_discount_pence, 0.0), max(imported - credit, 0.0)), 2
    )
    awarded = round(max(power_down_awarded_pence, 0.0), 2)
    estimated_bonus = round(max(power_down_estimated_pence, 0.0), 2)
    reward = round(awarded + estimated_bonus, 2)
    effective_import = round(imported - credit - ev_discount, 2)
    effective_electricity = round(effective_import + standing - exported - reward, 2)
    effective_total = (
        round(effective_electricity + gas_total, 2) if total is not None else None
    )
    return {
        "ready": total is not None,
        "electricity_import_cost_pence": imported,
        "happy_hour_estimated_credit_pence": credit,
        "happy_hour_credited_import_kwh": credited_energy,
        "happy_hour_supplier_settled": False,
        "happy_hour_credit_basis": "verified hourly rate, unsettled Octopus estimate",
        "electricity_effective_import_cost_pence": effective_import,
        "electricity_effective_total_cost_pence": effective_electricity,
        "total_energy_effective_cost_pence": effective_total,
        "electricity_standing_charge_pence": standing,
        "electricity_export_income_pence": exported,
        "power_down_reward_pence": reward,
        "power_down_awarded_pence": awarded,
        "power_down_estimated_pence": estimated_bonus,
        "power_down_awards_are_octopoints_not_cash_settlement": True,
        "supplier_energy_credit_pence": awarded,
        "ev_estimated_discount_pence": ev_discount,
        "ev_discount_pending_pence": round(max(ev_discount_pending_pence, 0.0), 2),
        "ev_discount_supplier_confirmed": False,
        "ev_discount_complete_session_coverage": False,
        "net_cost_basis": "gross ledger less supported estimated credits and awards",
        "net_cost_supplier_settled": False,
        "electricity_total_cost_pence": electricity_total,
        **gas,
        "total_energy_cost_pence": total,
        "home_energy_kwh": round(_sum(rows, "house_consumption_kwh"), 3),
        "grid_import_kwh": round(_sum(rows, "grid_import_kwh"), 3),
        "grid_export_kwh": round(_sum(rows, "grid_export_kwh"), 3),
        "battery_wear_included": False,
        "electricity_standing_estimated_days": estimated,
        "evidence": "Measured KEMS daily billing ledger",
    }


def _scenario(
    scenario: ScenarioSummary | None,
    gas: Mapping[str, Any],
    settled_power_down_reward_pence: float | None = None,
) -> dict[str, Any]:
    if scenario is None or not scenario.ready:
        return {"ready": False, "total_energy_cost_pence": None}

    reward = (
        round(max(settled_power_down_reward_pence, 0.0), 2)
        if settled_power_down_reward_pence is not None
        else round(scenario.power_down_income_pence, 2)
    )
    if settled_power_down_reward_pence is None:
        electric = round(scenario.total_cost_pence, 2)
        reward_source = "scenario_estimate"
    else:
        electric = round(
            scenario.import_cost_pence
            + scenario.standing_charge_pence
            - scenario.export_income_pence
            - reward,
            2,
        )
        reward_source = "settled_power_down_event"

    gas_total = gas.get("gas_total_cost_pence")
    return {
        "ready": gas_total is not None,
        "electricity_import_cost_pence": round(scenario.import_cost_pence, 2),
        "electricity_standing_charge_pence": round(scenario.standing_charge_pence, 2),
        "electricity_export_income_pence": round(scenario.export_income_pence, 2),
        "power_down_reward_pence": reward,
        "power_down_reward_source": reward_source,
        "supplier_energy_credit_pence": reward,
        "electricity_total_cost_pence": electric,
        **gas,
        "total_energy_cost_pence": (
            round(electric + gas_total, 2) if gas_total is not None else None
        ),
        "home_energy_kwh": round(scenario.house_consumption_kwh, 3),
        "grid_import_kwh": round(scenario.grid_import_kwh, 3),
        "grid_export_kwh": round(scenario.grid_export_kwh, 3),
        "battery_wear_included": False,
        "evidence": "Canonical KEMS scenario replay",
    }


def _strategy_days(
    closed: Mapping[str, Mapping[str, Any]],
    state: Mapping[str, Any],
    strategy: str,
    today: date,
) -> dict[date, Mapping[str, Any]]:
    output: dict[date, Mapping[str, Any]] = {}
    for key, value in closed.items():
        try:
            day = date.fromisoformat(str(key))
        except ValueError:
            continue
        row = value.get(strategy) if isinstance(value, Mapping) else None
        if isinstance(row, Mapping) and row.get("ready") is not False:
            output[day] = row
    current = ((state.get("periods") or {}).get("today") or {}).get(strategy)
    if isinstance(current, Mapping) and current.get("ready") is not False:
        output[today] = current
    return output


def _strategy(
    rows: list[Mapping[str, Any]],
    days: set[date],
    gas: Mapping[str, Any],
    standing_by_day: Mapping[date, float],
    fallback_standing: float | None,
    label: str,
    settled_power_down_reward_pence: float | None = None,
) -> dict[str, Any]:
    if not rows:
        return {"ready": False, "total_energy_cost_pence": None}
    imported = round(_sum(rows, "import_cost_pence"), 2)
    exported = round(_sum(rows, "export_income_pence"), 2)
    produced = round(_sum(rows, "energy_net_cost_pence"), 2)
    standing, estimated = _standing(days, standing_by_day, fallback_standing)

    # Older retained producers can have a reward folded into their net result.
    # Prefer the explicit completed Power Down settlement when it is available,
    # replacing (rather than adding to) that legacy reconciliation.
    inferred_reward = round(max(imported + standing - exported - produced, 0.0), 2)
    reward = (
        round(max(settled_power_down_reward_pence, 0.0), 2)
        if settled_power_down_reward_pence is not None
        else inferred_reward
    )
    electric = round(imported + standing - exported - reward, 2)
    gas_total = gas.get("gas_total_cost_pence")
    return {
        "ready": gas_total is not None,
        "electricity_import_cost_pence": imported,
        "electricity_standing_charge_pence": standing,
        "electricity_export_income_pence": exported,
        "power_down_reward_pence": reward,
        "power_down_reward_source": (
            "settled_power_down_event"
            if settled_power_down_reward_pence is not None
            else "legacy_reconciliation"
        ),
        "supplier_energy_credit_pence": reward,
        "electricity_total_cost_pence": electric,
        **gas,
        "total_energy_cost_pence": (
            round(electric + gas_total, 2) if gas_total is not None else None
        ),
        "home_energy_kwh": round(_sum(rows, "house_load_kwh"), 3),
        "grid_import_kwh": round(_sum(rows, "grid_import_kwh"), 3),
        "grid_export_kwh": round(_sum(rows, "grid_export_kwh"), 3),
        "battery_wear_included": False,
        "electricity_standing_estimated_days": estimated,
        "evidence": f"{label} retained replay",
    }


_MATCH_FIELDS = (
    "house_consumption_kwh",
    "import_cost_pence",
    "export_income_pence",
    "actual_avoided_import_value_pence",
    "actual_system_value_pence",
    "gas_cost_pence",
    "grid_import_kwh",
    "grid_export_kwh",
)


def _recover_history(actual, meters, today):
    """Fill only missing evidence on closed days in the private bill copy."""
    recovered = {}
    for day, row in actual.items():
        if (
            day >= today
            or row.get("__data_complete", 1) != 1
            or not 0 < row.get("__data_coverage_percent", 100) <= 100
        ):
            continue
        label = day.isoformat()
        evidence = {}
        for kind in ("import", "export"):
            field = f"grid_{kind}_kwh"
            amount = meters.get(f"electricity_{kind}", {}).get(label)
            if (
                field not in row
                and amount is not None
                and isfinite(amount)
                and amount >= 0
            ):
                row[field] = amount
                evidence[field] = "complete_supplier_intervals"
        # Native system value excludes rewards. Never use a repriced bill
        # or a supplier reward to infer a missing native component.
        total = "actual_system_value_pence"
        avoided = "actual_avoided_import_value_pence"
        export = "export_income_pence"
        for field, left, right, sign in (
            (total, avoided, export, 1),
            (avoided, total, export, -1),
            (export, total, avoided, -1),
        ):
            if field not in row and left in row and right in row:
                value = row[left] + sign * row[right]
                if (
                    isfinite(value)
                    and value >= 0
                    and (field != export or row.get("grid_export_kwh", 0) > 0)
                ):
                    row[field] = value
                    evidence[field] = "native_value_identity"
        if evidence:
            recovered[label] = evidence
    return recovered


def _history_comparison(rows, expected, live, *, ongoing):
    """Reconstruct the ROI no-system counterfactual from matching native days.

    Native import plus avoided import is household load at the original
    interval rates. Supplier repricing changes Live only. The matched EV
    adjustment already includes the whole-home baseline correction.
    """
    if not rows or len(rows) != expected:
        return {"status": "partial"}
    fields = _MATCH_FIELDS
    for row in rows:
        if (
            row.get("__data_complete", 1) != 1
            or not (0 < row.get("__data_coverage_percent", 100) <= 100)
            or any(row.get(k) is None or not isfinite(row[k]) for k in fields)
        ):
            return {"status": "partial"}
        if (
            abs(
                row["actual_system_value_pence"]
                - row["actual_avoided_import_value_pence"]
                - row["export_income_pence"]
            )
            > 0.025
        ):
            return {"status": "unverified"}
    gross = live.get("total_energy_cost_pence")
    net = live.get("total_energy_effective_cost_pence")
    if (
        gross is None
        or net is None
        or not isfinite(gross)
        or not isfinite(net)
        or live.get("ev_unmatched_baseline_discount_pence", 0) > 0.01
    ):
        return {"status": "unverified"}
    baseline = round(
        sum(
            r["import_cost_pence"] + r["actual_avoided_import_value_pence"]
            for r in rows
        )
        + live["electricity_standing_charge_pence"]
        + live["gas_total_cost_pence"],
        2,
    )
    adjusted = round(baseline - live["ev_matched_no_system_discount_pence"], 2)
    if not isfinite(adjusted):
        return {"status": "unverified"}
    return {
        "status": "to_date" if ongoing else "matched",
        "gross_pence": baseline,
        "effective_pence": adjusted,
        "grid_import_kwh": round(sum(r["house_consumption_kwh"] for r in rows), 3),
        "grid_export_kwh": 0.0,
        "gross_saving_pence": round(baseline - gross, 2),
        "total_saving_pence": round(adjusted - net, 2),
    }


def build_energy_cost_comparison(
    *,
    data: KEMSData,
    agile_state: Mapping[str, Any],
    agile_daily: Mapping[str, Mapping[str, Any]],
    daily_records: Mapping[str, Mapping[str, Any]],
    tracking_date: date | None,
    tracking_values: Mapping[str, Any] | None,
    history_records: list[Snapshot],
    export_tariff_type: str,
    now: datetime,
    power_down_receipts: Mapping[str, Any] | None = None,
    ev_cost_buckets: Mapping[str, Any] | None = None,
    happy_hour_receipts=(),
    complete_meter_days=None,
    history_audit=None,
) -> dict[str, Any]:
    """Return the one financial payload used by Home Assistant and KEMS Web."""
    actual = _daily(daily_records, tracking_date, tracking_values)
    recovered = _recover_history(actual, complete_meter_days or {}, now.date())
    if history_audit is not None:
        history_audit.update(
            recovered_fields=recovered,
            periods={},
            basis=(
                "Savings compare matched dates. Effective costs include EV and "
                "Happy Hour estimates and Power Down awards or estimates. "
                "Estimates are not settlement."
            ),
        )
    actual_days = set(actual)
    elec_standing, gas_standing = _standing_maps(history_records)
    gas_available = bool(
        data.gas.available
        or any(_f(row.get("gas_cost_pence")) for row in actual.values())
    )
    strategy_label = kems_strategy_label(export_tariff_type)
    retained_key = (
        "agile_smart_export"
        if export_tariff_type == EXPORT_TARIFF_TYPE_AGILE
        else "full_kems_forecast"
    )
    retained = _strategy_days(agile_daily, agile_state, retained_key, now.date())

    rewards = _power_down_by_day(power_down_receipts or {}, now)
    review = getattr(
        getattr(data, "roi", None), "historical_financial_reconciliation", {}
    )
    corrected_slots = set(review.get("whole_home_corrected_slots", []))
    supplier_bill_days = {
        date.fromisoformat(day)
        for day, fields in review.get("supplier_bill_pairs", {}).items()
        if (
            date.fromisoformat(day) in actual
            and "import_cost_pence" in fields
            and abs(
                _f(actual[date.fromisoformat(day)].get("import_cost_pence"))
                - fields["import_cost_pence"][0]
            )
            <= 0.000001
        )
    }
    # A supplier-priced day already includes the evidenced tariff; never
    # deduct an EV-only estimate from it. Unmatched historical estimates are
    # retained in diagnostics rather than deducted a second time.
    remaining_ev_buckets = {
        key: value
        for key, value in (ev_cost_buckets or {}).items()
        if key not in corrected_slots
        and (
            (stamp := _aware(key)) is None
            or stamp.astimezone(_LONDON).date() not in supplier_bill_days
        )
    }
    baseline_ev_discounts = {}
    ev_applied, ev_pending = _ev_discount_by_day(
        actual,
        history_records,
        remaining_ev_buckets,
        now,
        paid_export=export_tariff_type == EXPORT_TARIFF_TYPE_AGILE,
        happy_hour_receipts=happy_hour_receipts,
        matched_baseline_discounts=baseline_ev_discounts,
    )
    native_actual = actual
    if review.get("reviewed_pairs") or review.get("supplier_bill_pairs"):
        from .kems_core.roi_history_reconciliation import project_bill_rows

        actual = project_bill_rows(native_actual, review)
    periods: dict[str, Any] = {}

    def live_for(dates):
        rows = [actual[day] for day in sorted(dates)]
        live = _live(
            rows,
            dates,
            elec_standing,
            gas_standing,
            data,
            gas_available,
            power_down_awarded_pence=sum(rewards.get(day, (0, 0))[0] for day in dates),
            power_down_estimated_pence=sum(
                rewards.get(day, (0, 0))[1] for day in dates
            ),
            ev_discount_pence=sum(ev_applied.get(day, 0.0) for day in dates),
            ev_discount_pending_pence=sum(ev_pending.get(day, 0.0) for day in dates),
        )
        if rows:
            live["supplier_repriced_import_days"] = len(dates & supplier_bill_days)
            live["supplier_repriced_import_settled"] = False
            if dates & supplier_bill_days:
                live["evidence"] = (
                    "Mixed native ledger and matched supplier import estimates"
                )
            live["ev_matched_no_system_discount_pence"] = round(
                sum(
                    baseline_ev_discounts.get(day, 0.0)
                    - review.get("whole_home_baseline_delta_by_day", {}).get(
                        day.isoformat(), 0.0
                    )
                    for day in dates
                ),
                2,
            )
            live["ev_unmatched_baseline_discount_pence"] = round(
                max(
                    live["ev_estimated_discount_pence"]
                    - live["ev_matched_no_system_discount_pence"],
                    0.0,
                ),
                2,
            )
            live["historical_import_correction_pence"] = round(
                sum(
                    actual[day]["import_cost_pence"]
                    - native_actual[day]["import_cost_pence"]
                    for day in dates
                    if "import_cost_pence" in actual[day]
                    and "import_cost_pence" in native_actual[day]
                ),
                2,
            )
            live["historical_export_correction_pence"] = round(
                sum(
                    actual[day]["export_income_pence"]
                    - native_actual[day]["export_income_pence"]
                    for day in dates
                    if "export_income_pence" in actual[day]
                    and "export_income_pence" in native_actual[day]
                ),
                2,
            )
        return live

    # Build the same live bill (including tariff corrections and rewards)
    # for both sides of a subset. Never subtract it from the full period.
    eligible = {}

    def matched_day(day):
        if day not in eligible:
            eligible[day] = "gross_pence" in _history_comparison(
                [native_actual[day]], 1, live_for({day}), ongoing=False
            )
        return eligible[day]

    for key, (_, label) in PERIODS.items():
        start, end = _bounds(key, now.date(), actual_days)
        dates = {day for day in actual_days if start <= day <= end}
        live = live_for(dates)
        comparison = _history_comparison(
            [native_actual[day] for day in sorted(dates)],
            (end - start).days + 1,
            live,
            ongoing=end == now.date(),
        )
        matched = dates
        if "gross_pence" not in comparison:
            matched = {day for day in dates if matched_day(day)}
            if matched:
                subset = live_for(matched)
                values = _history_comparison(
                    [native_actual[day] for day in sorted(matched)],
                    len(matched),
                    subset,
                    ongoing=now.date() in matched,
                )
                if "gross_pence" in values:
                    comparison["matched_subset"] = {
                        "days": len(matched),
                        "live": subset,
                        "no_kems": values,
                    }
        if history_audit is not None:
            excluded = {}
            for offset in range((end - start).days + 1):
                day = start + timedelta(days=offset)
                if day in matched:
                    continue
                row = native_actual.get(day)
                if row is None:
                    reason = "missing_day"
                elif (
                    row.get("__data_complete", 1) != 1
                    or not 0 < row.get("__data_coverage_percent", 100) <= 100
                ):
                    reason = "incomplete_coverage"
                else:
                    missing = [
                        field
                        for field in _MATCH_FIELDS
                        if field not in row or not isfinite(row[field])
                    ]
                    reason = (
                        "missing_or_invalid_" + ",".join(missing)
                        if missing
                        else "unverified_value_or_ev_baseline"
                    )
                excluded[day.isoformat()] = reason
            missing_live = sorted(
                {
                    field
                    for day in dates
                    for field in (
                        "import_cost_pence",
                        "export_income_pence",
                        "gas_cost_pence",
                        "grid_import_kwh",
                        "grid_export_kwh",
                    )
                    if actual[day].get(field) is None
                    or not isfinite(actual[day][field])
                }
            )
            history_audit["periods"][key] = dict(
                coverage=_period_evidence(actual, start, end, now.date()),
                missing_live_fields=missing_live,
                start=start.isoformat(),
                end=end.isoformat(),
                matched_dates=sorted(d.isoformat() for d in matched),
                excluded_dates=excluded,
                live=(
                    live
                    if not missing_live
                    else {"ready": False, "status": "missing_live_fields"}
                ),
                no_kems=comparison,
            )
        gas = {name: value for name, value in live.items() if name.startswith("gas_")}
        settled_reward = _settled_power_down_reward(data, start, end, now)

        if export_tariff_type == EXPORT_TARIFF_TYPE_NONE and key in {
            "today",
            "yesterday",
            "7_days",
            "30_days",
        }:
            period = data.scenarios.period(key)
            kems = _scenario(
                period.scenario("kems_no_export") if period else None,
                gas,
                settled_reward,
            )
        elif export_tariff_type in {
            EXPORT_TARIFF_TYPE_FIXED,
            EXPORT_TARIFF_TYPE_AGILE,
        }:
            strategy_dates = {
                day
                for day in retained
                if start <= day <= end and (not dates or day in dates)
            }
            strategy_rows = [retained[day] for day in sorted(strategy_dates)]
            if (
                not strategy_rows
                and export_tariff_type == EXPORT_TARIFF_TYPE_FIXED
                and key in {"today", "yesterday", "7_days", "30_days"}
            ):
                period = data.scenarios.period(key)
                kems = _scenario(
                    period.scenario("kems_forecast") if period else None,
                    gas,
                    settled_reward,
                )
            else:
                kems = _strategy(
                    strategy_rows,
                    strategy_dates,
                    gas,
                    elec_standing,
                    data.snapshot.electricity_standing_charge,
                    strategy_label,
                    settled_reward,
                )
        else:
            kems = {
                "ready": False,
                "total_energy_cost_pence": None,
                "evidence": "Matching long-range no-export replay is still building",
            }

        kems["strategy"] = export_tariff_type
        kems["strategy_label"] = strategy_label
        live_total = live.get("total_energy_cost_pence")
        kems_total = kems.get("total_energy_cost_pence")
        saving = (
            round(float(live_total) - float(kems_total), 2)
            if live_total is not None and kems_total is not None
            else None
        )
        periods[key] = {
            "label": label,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "days_included": len(dates),
            **_period_evidence(actual, start, end, now.date()),
            "no_kems": comparison,
            "live_data": live,
            "kems": kems,
            "saving_pence": saving,
            "comparable": bool(live.get("ready") and kems.get("ready")),
        }

    today = periods["today"]
    return {
        "contract_version": 2,
        "headline": "Total energy cost",
        "basis": "bill_equivalent",
        "formula": (
            "gross electricity import + electricity standing charge - electricity "
            "export income + gas usage + gas standing charge; effective cost "
            "deducts supported Happy Hour and EV-only estimates and additional "
            "Power Down awards/estimates, not supplier settlement"
        ),
        "battery_wear_included": False,
        "gas_included": True,
        "standing_charges_included": True,
        "selected_kems_strategy": export_tariff_type,
        "selected_kems_strategy_label": strategy_label,
        "products": ["live_data", "kems"],
        "periods": periods,
        "today_live_total_energy_cost_pence": today["live_data"].get(
            "total_energy_cost_pence"
        ),
        "today_live_effective_total_energy_cost_pence": today["live_data"].get(
            "total_energy_effective_cost_pence"
        ),
        "today_happy_hour_estimated_credit_pence": today["live_data"].get(
            "happy_hour_estimated_credit_pence"
        ),
        "today_kems_total_energy_cost_pence": today["kems"].get(
            "total_energy_cost_pence"
        ),
        "today_saving_pence": today.get("saving_pence"),
        "historical_roi_adjustment_pence": review.get("actual_value_delta_pence", 0.0),
        "historical_roi_reviewed_days": len(review.get("applied", {})),
        "historical_roi_withheld_days": len(review.get("withheld", {})),
        "historical_roi_supplier_settled": False,
        "supplier_repriced_import_days": len(supplier_bill_days),
        "generated_at": now.isoformat(),
        "reporting_only": True,
        "hardware_writes": "blocked",
    }
