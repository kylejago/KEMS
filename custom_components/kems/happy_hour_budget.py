"""Strict per-reward-hour Weekend Happy Hour budgeting.

Each Octopus Happy Hour reward owns an independent 16 kWh import bucket.
Unused allowance never carries into the next reward hour and future reward
allowance can never be borrowed early. Battery charging is reserved first,
unavoidable home import is protected next, and the EV may use only the
remaining allowance. Once the current reward-hour cap is exhausted KEMS
immediately falls back to the normal tariff/dispatch logic.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from .happy_hour import HAPPY_HOUR_FAIR_USE_KWH_PER_REWARD
from .happy_hour_auto_join import booked_happy_hour_matches_plan
from .happy_hour_soc_continuity import HappyHourChargeHeadroomContinuity
from .kems_core.cheap_grid_policy import (
    apply_verified_cheap_grid_hold,
    bounded_reward_charge_kw,
    native_poll_observation,
    observed_battery_power,
    physical_source_age,
    shared_cheap_charge_kw,
)
from .kems_core.control_write_authority import assess_happy_hour_charge_authority

_EPSILON = 1e-6
_MAX_LEDGER_GAP = timedelta(minutes=10)
# A 30-second raw value-change age is too tight for normal HA/Modbus scans.
# The physical tracker already permits a 90-second directly measured interval.
_HAPPY_HOUR_CORRELATED_POWER_MAX_AGE_SECONDS = 90.0


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def reward_hour_windows(
    start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """Return independent one-hour reward windows, capped at two rewards."""
    start = start.astimezone(UTC)
    end = end.astimezone(UTC)
    windows: list[tuple[datetime, datetime]] = []
    cursor = start
    while cursor < end and len(windows) < 2:
        window_end = min(cursor + timedelta(hours=1), end)
        windows.append((cursor, window_end))
        cursor = window_end
    return windows


def integrate_power_kwh(
    records: Iterable[Any],
    *,
    start: datetime,
    end: datetime,
    field: str,
    cap_kwh: float | None = None,
) -> tuple[float, bool, datetime | None]:
    """Integrate one observed kW field and report ledger coverage/cap time."""
    start = start.astimezone(UTC)
    end = end.astimezone(UTC)
    if end <= start:
        return 0.0, True, None

    samples: list[tuple[datetime, float]] = []
    for record in records:
        timestamp = _dt(getattr(record, "timestamp", None))
        power = _number(getattr(record, field, None))
        if timestamp is None or power is None:
            continue
        samples.append((timestamp, max(power, 0.0)))
    samples.sort(key=lambda item: item[0])
    if not samples:
        return 0.0, False, None

    seed = next((item for item in reversed(samples) if item[0] <= start), None)
    coverage = bool(seed is not None and start - seed[0] <= _MAX_LEDGER_GAP)
    if seed is not None:
        cursor = start
        current_power = seed[1]
    else:
        first = next((item for item in samples if start < item[0] <= end), None)
        if first is None:
            return 0.0, False, None
        cursor = first[0]
        current_power = first[1]

    energy = 0.0
    cap_at: datetime | None = None
    for timestamp, power in samples:
        if timestamp <= cursor or timestamp <= start:
            continue
        if timestamp > end:
            break
        gap = timestamp - cursor
        if gap > _MAX_LEDGER_GAP:
            coverage = False
        increment = current_power * gap.total_seconds() / 3600.0
        if (
            cap_kwh is not None
            and cap_at is None
            and current_power > _EPSILON
            and energy + increment >= cap_kwh
        ):
            cap_at = cursor + timedelta(
                hours=max(cap_kwh - energy, 0.0) / current_power
            )
        energy += increment
        cursor = timestamp
        current_power = power

    if cursor < end:
        gap = end - cursor
        if gap > _MAX_LEDGER_GAP:
            coverage = False
        increment = current_power * gap.total_seconds() / 3600.0
        if (
            cap_kwh is not None
            and cap_at is None
            and current_power > _EPSILON
            and energy + increment >= cap_kwh
        ):
            cap_at = cursor + timedelta(
                hours=max(cap_kwh - energy, 0.0) / current_power
            )
        energy += increment

    return round(max(energy, 0.0), 4), coverage, cap_at


def reward_hour_ledger(
    records: Iterable[Any],
    *,
    start: datetime,
    end: datetime,
    now: datetime,
) -> list[dict[str, Any]]:
    """Return independent 16 kWh ledgers; allowance is never pooled."""
    now_utc = now.astimezone(UTC)
    output: list[dict[str, Any]] = []
    cap = float(HAPPY_HOUR_FAIR_USE_KWH_PER_REWARD)
    for index, (bucket_start, bucket_end) in enumerate(
        reward_hour_windows(start, end), start=1
    ):
        cutoff = min(max(now_utc, bucket_start), bucket_end)
        if cutoff <= bucket_start:
            used, coverage, cap_at = 0.0, False, None
        else:
            used, coverage, cap_at = integrate_power_kwh(
                records,
                start=bucket_start,
                end=cutoff,
                field="grid_import_kw",
                cap_kwh=cap,
            )
        cap_reached = used >= cap - 0.001
        authority_end = (
            cap_at
            if coverage and cap_at is not None
            else cutoff if coverage else bucket_start
        )
        output.append(
            {
                "index": index,
                "start": bucket_start.isoformat(),
                "end": bucket_end.isoformat(),
                "cap_kwh": cap,
                "import_kwh": round(used, 3),
                "remaining_kwh": round(max(cap - used, 0.0), 3),
                "coverage_complete": coverage,
                "cap_reached": cap_reached,
                "cap_reached_at": cap_at.isoformat() if cap_at else None,
                "authority_end": authority_end.isoformat(),
                "authority_duration_hours": round(
                    max(
                        (authority_end - bucket_start).total_seconds() / 3600.0,
                        0.0,
                    ),
                    4,
                ),
            }
        )
    return output


def restore_completed_financial_reward_receipts(
    *,
    confirmed_windows: Iterable[dict[str, Any]],
    physical_samples: Iterable[Any],
    historical_snapshots: Iterable[Any],
    now: datetime,
) -> list[dict[str, Any]]:
    """Recover previous-day receipts from independently verified physical proof.

    Financial reporting ONLY. Old windows and samples never authorise an
    Octopus booking, grid import, charge or FoxESS write. Never fabricate
    missing physical coverage or a historical import rate from today's tariff.
    A merged two-hour confirmation is not an independent 16 kWh allowance.
    """
    now_utc = now.astimezone(UTC)
    samples = list(physical_samples)
    history = list(historical_snapshots)
    receipts: dict[tuple[datetime, datetime], dict[str, Any]] = {}
    witnessed = {
        _dt(getattr(item, "timestamp", None)): _number(
            getattr(item, "import_rate_pence", None)
        )
        for item in samples
    }
    for raw in list(confirmed_windows)[:64]:
        if not isinstance(raw, dict):
            continue
        start, end = _dt(raw.get("start")), _dt(raw.get("end"))
        if (
            start is None
            or end is None
            or abs((end - start).total_seconds() - 3600.0) > 60.0
            or end > now_utc
            or end < now_utc - timedelta(days=7)
        ):
            continue
        hour = reward_hour_ledger(samples, start=start, end=end, now=now_utc)[0]
        if not hour.get("coverage_complete"):
            continue
        energy = _number(hour.get("import_kwh"))
        if energy is None or energy < 0 or energy > 16.0:
            continue
        historical_rates: list[float] = []
        for item in history:
            timestamp = _dt(getattr(item, "timestamp", None))
            if timestamp is None or not start <= timestamp < end:
                continue
            if "current_import_rate" in (getattr(item, "stale_fields", ()) or ()):
                continue
            rate = _number(getattr(item, "current_import_rate", None))
            if rate is not None and rate >= 0:
                historical_rates.append(rate)
        # Persisted, fresh physical samples retain their own observed rate
        # even when the longer-term snapshot history has rolled off.
        rates = [
            rate
            for at, rate in witnessed.items()
            if at is not None
            and start <= at < end
            and rate is not None
            and 0 <= rate <= 200
        ]
        if len(rates) >= 2 or len(historical_rates) >= 2:
            historical_rates.extend(rates)
        # A single stale observation or mixed Intelligent dispatch tariff is
        # insufficient to infer a completed hour's financial credit.
        if (
            len(historical_rates) < 2
            or max(historical_rates) - min(historical_rates) > 0.01
        ):
            continue
        rate = float(median(historical_rates))
        receipts[(start, end)] = {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "import_kwh": energy,
            "credit_pence": round(energy * rate, 6),
            "rate_pence": rate,
            "completed": True,
            "source": "persisted_confirmed_physical_hour_historical_rate",
        }
    return [receipts[key] for key in sorted(receipts)]


def allocate_reward_hour(
    *,
    remaining_kwh: float,
    hours_remaining: float,
    home_grid_kw: float,
    battery_headroom_stored_kwh: float,
    charge_efficiency: float,
    max_charge_kw: float,
    inverter_limit_kw: float,
    site_import_limit_kw: float | None,
) -> dict[str, float]:
    """Request battery first, protect non-curtailable home, then expose EV remainder."""
    remaining = max(float(remaining_kwh), 0.0)
    hours = max(float(hours_remaining), 0.0)
    home_kw = max(float(home_grid_kw), 0.0)
    efficiency = max(float(charge_efficiency), 0.01)
    battery_power_limit = min(
        max(float(max_charge_kw), 0.0),
        max(float(inverter_limit_kw), 0.0),
    )
    if site_import_limit_kw is not None and float(site_import_limit_kw) > 0:
        battery_power_limit = min(
            battery_power_limit,
            max(float(site_import_limit_kw) - home_kw, 0.0),
        )
    battery_input_headroom = max(float(battery_headroom_stored_kwh), 0.0) / efficiency
    battery_requested = min(
        battery_input_headroom,
        battery_power_limit * hours,
    )

    # Battery is the first controllable request. Household demand cannot be
    # curtailed, so the admitted battery reservation is clipped only when
    # required to keep battery + home inside this reward hour's hard cap.
    projected_home = min(home_kw * hours, remaining)
    battery_reserved = min(
        battery_requested,
        max(remaining - projected_home, 0.0),
    )
    battery_target_kw = (
        min(battery_power_limit, battery_reserved / hours) if hours > _EPSILON else 0.0
    )
    ev_allowance = max(
        remaining - projected_home - battery_reserved,
        0.0,
    )
    return {
        "projected_home_import_kwh_remaining": round(projected_home, 3),
        "battery_reserved_input_kwh_remaining": round(battery_reserved, 3),
        "battery_charge_target_kw": round(battery_target_kw, 3),
        "ev_allowance_kwh_remaining": round(ev_allowance, 3),
    }


def _latest_record(self: Any, now: datetime) -> Any | None:
    records = list(getattr(self, "_panel_today_records", []) or [])
    now_utc = now.astimezone(UTC)
    candidates = [
        record
        for record in records
        if (_dt(getattr(record, "timestamp", None)) or now_utc) <= now_utc
    ]
    return candidates[-1] if candidates else (records[-1] if records else None)


def _home_grid_kw(
    self: Any, context: dict[str, Any], now: datetime
) -> tuple[float, float, float, float]:
    latest = getattr(self, "_latest_live_happy_hour_snapshot", None)
    timestamp = _dt(getattr(latest, "timestamp", None))
    if (
        timestamp is None
        or abs((now.astimezone(UTC) - timestamp).total_seconds()) > 60.0
    ):
        latest = _latest_record(self, now)
    house = _number(getattr(latest, "house_load_kw", None)) if latest else None
    ev = _number(getattr(latest, "ev_power_kw", None)) if latest else None
    solar = _number(getattr(latest, "solar_power_kw", None)) if latest else None
    grid = _number(getattr(latest, "grid_import_kw", None)) if latest else None
    if house is None:
        house = _number(context.get("expected_house_import_kw")) or 0.0
    ev = max(ev or 0.0, 0.0)
    solar = max(solar or 0.0, 0.0)
    non_ev_house = max(house - ev, 0.0)
    home_grid = max(non_ev_house - solar, 0.0)
    return home_grid, max(house, 0.0), ev, max(grid or 0.0, 0.0)


def _bounded_happy_hour_charge_headroom(
    snapshot: Any,
    *,
    capacity: float,
    max_charge: float,
    continuous_upper_kwh: float | None = None,
) -> tuple[float, str] | None:
    """Prove remaining charge space using a worst-case upper SOC bound.

    FoxESS SOC may not emit another report until its integer percentage
    changes. During a brief reporting gap, assume the battery could have
    charged at the *maximum configured rate* for the entire gap. Require
    current independent physical battery, house and grid metering. The
    result is a conservative capacity bound, never a fabricated fresh SOC.
    """
    soc = _number(getattr(snapshot, "battery_soc", None))
    soc_age = physical_source_age(snapshot, "battery_soc")
    stale = set(getattr(snapshot, "stale_fields", ()) or ())
    if (
        soc is None
        or not 0.0 <= soc <= 100.0
        or soc_age is None
        or soc_age < 0.0
        or (soc_age > 3600.0 and continuous_upper_kwh is None)
        or capacity <= 0.0
        or max_charge <= 0.0
        or "battery_soc" in stale
    ):
        return None
    if soc_age > 180.0:
        # A FoxESS zero-import register can remain unchanged throughout a
        # healthy export session. A fresh export register corroborates the
        # same grid interface without requiring the zero register to change.
        # Continue to require fresh battery and household power evidence.
        if observed_battery_power(snapshot) is None:
            return None
        house = _number(getattr(snapshot, "house_load_kw", None))
        house_age = physical_source_age(snapshot, "house_load_kw")
        if (
            house is None
            or house_age is None
            or not 0.0 <= house_age <= _HAPPY_HOUR_CORRELATED_POWER_MAX_AGE_SECONDS
            or "house_load_kw" in stale
        ):
            return None
        grid_fresh = any(
            field not in stale
            and _number(getattr(snapshot, field, None)) is not None
            and (age := physical_source_age(snapshot, field)) is not None
            and 0.0 <= age <= _HAPPY_HOUR_CORRELATED_POWER_MAX_AGE_SECONDS
            for field in ("grid_import_kw", "grid_export_kw")
        )
        if not grid_fresh:
            return None
        # No source timestamp is refreshed by repeated KEMS scans.
    if continuous_upper_kwh is not None:
        upper = _number(continuous_upper_kwh)
        if upper is None or not 0.0 <= upper <= capacity:
            return None
        return (
            max(capacity - upper - 0.5, 0.0),
            "session-local worst-case upper battery energy from continuous "
            "FoxESS battery, house and grid power, not refreshed SOC",
        )
    headroom = max(
        capacity * (100.0 - soc) / 100.0 - max_charge * soc_age / 3600.0 - 0.5,
        0.0,
    )
    basis = (
        "fresh FoxESS SOC and worst-case unobserved charging"
        if soc_age <= 180.0
        else "bounded FoxESS SOC gap, worst-case 100% charging since last report "
        "and fresh independent power meters"
    )
    return headroom, basis


def verified_happy_hour_physical_headroom(
    manager: Any, *, now: datetime, config: Any
) -> dict[str, Any]:
    """Report fresh, conservative FoxESS charging space without altering Agile.

    SOC lower bounds are suitable for export reserves, not for charging
    headroom: charge headroom must instead account for the *highest* SOC
    consistent with the last physical report and any unobserved charging.
    """
    from .agile_physical_planning import physical_planning_soc

    physical_lower, evidence = physical_planning_soc(manager, now=now, config=config)
    scan = getattr(manager, "_kems_physical_planning_context", None)
    scan = scan if isinstance(scan, dict) else {}
    snapshot = scan.get("snapshot")
    control = scan.get("control")
    report = _number(getattr(snapshot, "battery_soc", None))
    capacity = _number(getattr(config, "battery_capacity_kwh", None))
    soc_age = physical_source_age(snapshot, "battery_soc")
    native_soc = native_poll_observation(snapshot, "battery_soc")
    max_charge = _number(getattr(control, "max_charge_kw", None))
    continuity_upper = None
    continuity_status = "not_evaluated"
    if snapshot is not None and capacity is not None and max_charge is not None:
        tracker = getattr(manager, "_happy_hour_charge_headroom_continuity", None)
        if tracker is None:
            tracker = HappyHourChargeHeadroomContinuity()
            manager._happy_hour_charge_headroom_continuity = tracker
        continuity_upper, continuity_status = tracker.observe(
            snapshot,
            now=now,
            capacity=capacity,
            max_charge=max(
                max_charge, _number(getattr(config, "max_charge_kw", None)) or 0.0
            ),
            positive_is_discharge=bool(
                getattr(config, "battery_power_positive_is_discharge", True)
            ),
        )
    bounded = (
        _bounded_happy_hour_charge_headroom(
            snapshot,
            capacity=capacity,
            max_charge=max_charge,
            continuous_upper_kwh=continuity_upper,
        )
        if snapshot is not None and capacity is not None and max_charge is not None
        else None
    )
    if bounded is None or (
        soc_age is not None
        and soc_age <= 180.0
        and native_soc is None
        and (physical_lower is None or not evidence.get("available"))
    ):
        return {
            "physical_soc_verified": False,
            "physical_charge_headroom_verified": False,
            "physical_soc_unavailable_reason": evidence.get(
                "reason", "verified physical charging headroom unavailable"
            ),
            "current_physical_soc_percent": None,
            "physical_battery_headroom_kwh": None,
            "physical_headroom_basis": "unavailable — simulation is not live SOC",
        }
    headroom, headroom_basis = bounded
    return {
        # Export preparation still needs its independent lower energy proof.
        # Native polling provides upper charge headroom, not export authority.
        "physical_soc_verified": bool(
            physical_lower is not None and evidence.get("available")
        ),
        "physical_charge_headroom_verified": True,
        "current_physical_soc_percent": round(report, 2),
        "physical_soc_lower_bound_percent": (
            round(physical_lower, 2) if physical_lower is not None else None
        ),
        "physical_battery_headroom_kwh": round(headroom, 3),
        "physical_headroom_basis": headroom_basis,
        "physical_soc_report_age_seconds": _number(
            (getattr(snapshot, "source_age_seconds", None) or {}).get("battery_soc")
        ),
        "physical_soc_evidence_age_seconds": round(soc_age, 1),
        "physical_soc_native_poll_verified": native_soc is not None,
        "physical_headroom_continuity_status": continuity_status,
        "physical_headroom_continuity_upper_kwh": (
            round(continuity_upper, 3) if continuity_upper is not None else None
        ),
        "physical_headroom_continuity_snapshot_at": (
            snapshot.timestamp.isoformat() if continuity_upper is not None else None
        ),
    }


def _adjusted_headroom(
    state: dict[str, Any], context: dict[str, Any], config: Any
) -> float:
    """Active reward allocation must not infer charging space from twin SOC."""
    if context.get("physical_charge_headroom_verified") is not True:
        return 0.0
    return max(_number(context.get("physical_battery_headroom_kwh")) or 0.0, 0.0)


def _sampled_restart_reserve_kwh(
    records: Iterable[Any], *, start: datetime, now: datetime, limit: float
) -> float:
    """Control estimate from dense physical samples, not a financial receipt.

    Charge leading, trailing and long gaps at the full declared site limit.
    Only adjacent valid retained physical observations within two minutes
    reduce that reserve, using the larger endpoint plus a 0.5 kW margin.
    Short sampled intervals still assume no unseen larger transient.
    """
    samples: dict[datetime, float] = {}
    for record in records:
        at = _dt(getattr(record, "timestamp", None))
        power = _number(getattr(record, "grid_import_kw", None))
        if at is not None and start <= at <= now:
            if power is None or not 0.0 <= power <= limit:
                return limit * (now - start).total_seconds() / 3600.0
            samples[at] = max(samples.get(at, 0.0), power)
    points = sorted(samples.items())
    if not points:
        return limit * (now - start).total_seconds() / 3600.0
    reserve = (
        limit
        * (
            (points[0][0] - start).total_seconds()
            + (now - points[-1][0]).total_seconds()
        )
        / 3600.0
    )
    for (left, left_kw), (right, right_kw) in zip(points, points[1:], strict=False):
        seconds = (right - left).total_seconds()
        kw = min(limit, max(left_kw, right_kw) + 0.5) if seconds <= 120.0 else limit
        reserve += kw * seconds / 3600.0
    return reserve


def _bounded_restart_remaining_kwh(
    manager: Any,
    config: Any,
    *,
    start: datetime,
    now: datetime,
    records: Iterable[Any],
    observed_kwh: float,
    retained_meter: Iterable[Any] = (),
) -> float | None:
    """Control-only fallback using dense retained samples and gap reserves.

    The declared site ceiling and sampled estimates are not meter proof.
    Never turn the estimate into historical energy, tariff or ROI evidence.
    """
    scan = getattr(manager, "_kems_physical_planning_context", None)
    if not isinstance(scan, dict):
        return None
    control = scan.get("control")
    snapshot = scan.get("snapshot")
    limit = _number(getattr(control, "site_import_limit_kw", None))
    approved = _number(getattr(control, "approved_dynamic_site_import_limit_kw", None))
    configured = _number(getattr(config, "site_import_limit_kw", None))
    timestamp = _dt(getattr(snapshot, "timestamp", None))
    age = physical_source_age(snapshot, "grid_import_kw")
    grid = _number(getattr(snapshot, "grid_import_kw", None))
    elapsed = (now - start).total_seconds()
    if (
        limit is None
        or approved is None
        or configured is None
        or not 0.0 < limit <= approved
        or abs(limit - configured) > _EPSILON
        or getattr(control, "operating_mode", None) != "control"
        or getattr(control, "emergency_stop", False)
        or timestamp is None
        or not 0.0 <= (now - timestamp).total_seconds() <= 60.0
        or age is None
        or not 0.0 <= age <= 90.0
        or grid is None
        or not 0.0 <= grid <= limit
        or "grid_import_kw" in (getattr(snapshot, "stale_fields", ()) or ())
        or not 0.0 <= elapsed < 3600.0
    ):
        return None
    for record in records:
        at = _dt(getattr(record, "timestamp", None))
        if at is not None and start <= at <= now:
            power = _number(getattr(record, "grid_import_kw", None))
            if power is not None and power > limit:
                return None
    reserve = max(
        observed_kwh,
        _sampled_restart_reserve_kwh(retained_meter, start=start, now=now, limit=limit),
    )
    # Round remaining down so rounding never increases control authority.
    cap = float(HAPPY_HOUR_FAIR_USE_KWH_PER_REWARD)
    return math.floor(max(cap - reserve, 0.0) * 1000.0) / 1000.0


def decorate_happy_hour_context(
    self: Any,
    state: dict[str, Any],
    context: dict[str, Any],
    *,
    now: datetime,
    config: Any,
    power_down: dict[str, Any],
) -> dict[str, Any]:
    """Attach the strict hourly ledger and current battery/EV allocation."""
    start = _dt(context.get("start"))
    end = _dt(context.get("end"))
    if start is None or end is None or end <= start:
        return context
    records = list(getattr(self, "_panel_today_records", []) or [])
    retained_meter = list(getattr(self, "_verified_happy_hour_grid_samples", []) or [])
    historical_ledgers = reward_hour_ledger(records, start=start, end=end, now=now)
    retained_ledgers = reward_hour_ledger(retained_meter, start=start, end=end, now=now)
    # A retained scan-by-scan physical meter trace bridges a normal HA
    # restart that would otherwise lose KEMS' 15-minute history checkpoint.
    # Neither series can fill an unverifiable gap in the other; accept only
    # a *complete* independent series for each 16kWh reward hour.
    ledger_sources = [
        (
            "persisted_physical_import"
            if dense["coverage_complete"]
            else "kems_historical_import"
        )
        for dense in retained_ledgers
    ]
    ledgers = [
        (dense if dense["coverage_complete"] else historical)
        for dense, historical in zip(retained_ledgers, historical_ledgers, strict=True)
    ]
    if not retained_meter:
        ledger_sources = ["kems_historical_import" for _ in ledgers]
    context["reward_cap_kwh_per_hour"] = float(HAPPY_HOUR_FAIR_USE_KWH_PER_REWARD)
    context["reward_hour_count"] = len(ledgers)
    context["reward_hours"] = ledgers
    context["reward_hour_ledger_sources"] = ledger_sources
    context["retained_physical_import_samples"] = len(retained_meter)
    context["reward_allowance_is_pooled"] = False
    context["unused_reward_allowance_carries_forward"] = False
    context["future_reward_allowance_can_be_borrowed"] = False
    context["base_happy_hour_charge_target_kw"] = max(
        _number(context.get("charge_target_kw")) or 0.0, 0.0
    )
    # The historical/digital-twin forecast remains independent. Publish a
    # separately labelled physical estimate, never the replayed SOC as live.
    physical = verified_happy_hour_physical_headroom(self, now=now, config=config)
    context.update(physical)
    context["headroom_forecast_basis"] = (
        "physical FoxESS verified"
        if physical["physical_soc_verified"]
        else (
            "native charge headroom only; export lower bound unavailable"
            if physical.get("physical_soc_native_poll_verified")
            else "physical estimate unavailable; simulated forecast separate"
        )
    )
    context["physical_required_headroom_export_kwh"] = None
    context["physical_event_entry_soc_percent"] = None
    # A physical entry forecast cannot cross an overnight grid recharge using
    # today's current SOC; do not silently assume a 100% charge will happen.
    start_after_now = now.astimezone(UTC) < start
    if (
        physical["physical_soc_verified"]
        and start_after_now
        and context.get("preparation_in_current_horizon") is True
    ):
        efficiency = max(
            _number(getattr(config, "discharge_efficiency", None)) or 0.0, 0.01
        )
        stored_charging = max(
            _number(context.get("desired_stored_charge_kwh")) or 0.0, 0.0
        )
        live_headroom = max(
            _number(physical.get("physical_battery_headroom_kwh")) or 0.0, 0.0
        )
        # A forecast future household discharge (or a not-yet-realised
        # Power Down) cannot be treated as already-created battery space.
        # The previous estimate could mask the shortage and withhold every
        # pre-event preparation slot even when physical SOC was too high.
        # The existing protected household export budget still caps intent,
        # and downstream EV/SOC/DNO/commissioning gates own actual writes.
        required = max(stored_charging - live_headroom, 0.0) * efficiency
        context["physical_required_headroom_export_kwh"] = round(required, 3)
        context["physical_headroom_future_discharge_credit_kwh"] = 0.0
        context["physical_headroom_forecast_policy"] = (
            "no unobserved future home or Power Down discharge credited"
        )

    now_utc = now.astimezone(UTC)
    current = next(
        (
            item
            for item in ledgers
            if (_dt(item["start"]) or start) <= now_utc < (_dt(item["end"]) or end)
        ),
        None,
    )
    if current is None:
        context["happy_hour_import_authority_active"] = False
        context["ev_happy_hour_allowed"] = False
        return context

    bucket_start = _dt(current["start"]) or start
    bucket_end = _dt(current["end"]) or end
    bounded_remaining = (
        _bounded_restart_remaining_kwh(
            self,
            config,
            start=bucket_start,
            now=now_utc,
            records=[*records, *retained_meter],
            observed_kwh=float(current["import_kwh"]),
            retained_meter=retained_meter,
        )
        if not current["coverage_complete"]
        and bucket_end - bucket_start == timedelta(hours=1)
        else None
    )
    control_remaining = (
        float(current["remaining_kwh"])
        if current["coverage_complete"]
        else bounded_remaining if bounded_remaining is not None else 0.0
    )
    hours_remaining = max((bucket_end - now_utc).total_seconds() / 3600.0, 0.0)
    home_grid_kw, house_kw, ev_kw, observed_grid_kw = _home_grid_kw(self, context, now)
    allocation = allocate_reward_hour(
        remaining_kwh=control_remaining,
        hours_remaining=hours_remaining,
        home_grid_kw=home_grid_kw,
        battery_headroom_stored_kwh=_adjusted_headroom(state, context, config),
        charge_efficiency=float(config.charge_efficiency),
        max_charge_kw=float(config.max_charge_kw),
        inverter_limit_kw=float(config.inverter_limit_kw),
        site_import_limit_kw=config.site_import_limit_kw,
    )
    context.update(
        {
            "current_reward_hour_index": int(current["index"]),
            "current_reward_hour_start": current["start"],
            "current_reward_hour_end": current["end"],
            "current_reward_hour_import_kwh": current["import_kwh"],
            "current_reward_hour_remaining_kwh": current["remaining_kwh"],
            "current_reward_hour_cap_reached": current["cap_reached"],
            "current_reward_hour_ledger_complete": current["coverage_complete"],
            "current_reward_hour_control_remaining_kwh": control_remaining,
            "current_reward_hour_control_budget_basis": (
                "observed_ledger"
                if current["coverage_complete"]
                else (
                    "declared_site_limit_elapsed_reserve"
                    if bounded_remaining is not None
                    else "unavailable"
                )
            ),
            "current_reward_hour_control_budget_at": now_utc.isoformat(),
            "current_reward_hour_control_site_limit_kw": config.site_import_limit_kw,
            "current_reward_hour_control_gap_policy": (
                "dense samples with margin; uncovered intervals at site ceiling"
            ),
            "current_reward_hour_ledger_source": ledger_sources[
                int(current["index"]) - 1
            ],
            "current_reward_hour_cap_reached_at": current["cap_reached_at"],
            "hours_remaining_in_reward_hour": round(hours_remaining, 4),
            "projected_non_ev_home_grid_kw": round(home_grid_kw, 3),
            "observed_house_load_kw": round(house_kw, 3),
            "observed_ev_power_kw": round(ev_kw, 3),
            "observed_grid_import_kw": round(observed_grid_kw, 3),
            **allocation,
        }
    )

    if power_down.get("active") or context.get("mode") == "power_down_override":
        context["happy_hour_import_authority_active"] = False
        context["ev_happy_hour_allowed"] = False
        return context

    if not current["coverage_complete"] and bounded_remaining is None:
        context.update(
            {
                "mode": "budget_wait",
                "status": (
                    "Waiting for a complete reward-hour import ledger — "
                    "normal tariff logic"
                ),
                "charge_target_kw": 0.0,
                "happy_hour_import_authority_active": False,
                "ev_happy_hour_allowed": False,
            }
        )
        return context

    if current["cap_reached"] or control_remaining <= 0.5:
        context.update(
            {
                "mode": "cap_reached",
                "status": (
                    f"Reward hour {current['index']} allowance exhausted or reserved — "
                    "normal tariff logic"
                ),
                "charge_target_kw": 0.0,
                "happy_hour_import_authority_active": False,
                "ev_happy_hour_allowed": False,
            }
        )
        return context

    context.update(
        {
            "mode": "charging",
            "charge_target_kw": allocation["battery_charge_target_kw"],
            "happy_hour_import_authority_active": True,
            "ev_happy_hour_allowed": (
                current["coverage_complete"]
                and context.get("physical_charge_headroom_verified") is True
                and allocation["ev_allowance_kwh_remaining"] > 0.10
            ),
            "status": (
                f"Reward hour {current['index']}: "
                f"{control_remaining:.2f} kWh control budget remaining; "
                f"battery {allocation['battery_charge_target_kw']:.2f} kW first"
            ),
        }
    )
    return context


def _corrected_soc_with_hourly_budget(
    runtime: Any,
    self: Any,
    state: dict[str, Any],
    context: dict[str, Any],
    *,
    now: datetime,
    config: Any,
    power_down: dict[str, Any],
) -> float | None:
    """Correct SOC only across reward-hour intervals with free-import authority."""
    base_soc = runtime._base_soc(state)
    start = _dt(context.get("start"))
    if base_soc is None or start is None or now.astimezone(UTC) < start:
        return None
    if context.get("power_down_overlap") and power_down.get("active"):
        return None

    intervals: list[tuple[datetime, datetime]] = []
    for bucket in context.get("reward_hours", []):
        if not isinstance(bucket, dict) or not bucket.get("coverage_complete"):
            continue
        bucket_start = _dt(bucket.get("start"))
        authority_end = _dt(bucket.get("authority_end"))
        if (
            bucket_start is None
            or authority_end is None
            or authority_end <= bucket_start
        ):
            continue
        intervals.append((bucket_start, authority_end))
    if not intervals:
        return None

    active_hours = sum(
        (finish - begin).total_seconds() / 3600.0 for begin, finish in intervals
    )
    charge_kw = max(
        _number(context.get("base_happy_hour_charge_target_kw")) or 0.0,
        0.0,
    )
    free_stored = charge_kw * active_hours * max(float(config.charge_efficiency), 0.01)

    replay_discharge_ac = 0.0
    for slot in state.get("today_slots", []):
        if not isinstance(slot, dict):
            continue
        slot_start = _dt(slot.get("valid_from"))
        slot_end = _dt(slot.get("valid_to"))
        if slot_start is None or slot_end is None or slot_end <= slot_start:
            continue
        slot_hours = (slot_end - slot_start).total_seconds() / 3600.0
        overlap = 0.0
        for begin, finish in intervals:
            overlap += max(
                (min(slot_end, finish) - max(slot_start, begin)).total_seconds()
                / 3600.0,
                0.0,
            )
        if overlap <= _EPSILON:
            continue
        fraction = min(overlap / max(slot_hours, _EPSILON), 1.0)
        replay_discharge_ac += fraction * max(
            _number(slot.get("battery_to_home_kwh")) or 0.0, 0.0
        )
        replay_discharge_ac += fraction * max(
            _number(slot.get("battery_export_kwh")) or 0.0, 0.0
        )

    capacity = max(float(config.battery_capacity_kwh), 0.1)
    base_stored = capacity * min(max(base_soc, 0.0), 100.0) / 100.0
    corrected = min(
        base_stored
        + replay_discharge_ac / max(float(config.discharge_efficiency), 0.01)
        + free_stored,
        capacity,
    )
    return round(100.0 * corrected / capacity, 2)


def _verified_current_reward_hour(
    booking: dict[str, Any],
    context: dict[str, Any],
    now: datetime,
    *,
    power_down_active: bool,
    allow_bounded_control: bool = False,
    bounded_boundary_recheck: bool = False,
) -> tuple[datetime, datetime, float] | None:
    """One independent joined-hour gate for all cheap reward actions."""
    if (
        now.tzinfo is None
        or booking.get("status") != "booked"
        or power_down_active
        or context.get("mode") != "charging"
        or context.get("happy_hour_import_authority_active") is not True
        or context.get("current_reward_hour_cap_reached") is True
        or not booked_happy_hour_matches_plan(booking, context, now)
    ):
        return None
    begin = _dt(context.get("current_reward_hour_start"))
    end = _dt(context.get("current_reward_hour_end"))
    if context.get("current_reward_hour_ledger_complete") is True:
        remaining = _number(context.get("current_reward_hour_remaining_kwh"))
    elif (
        allow_bounded_control
        and context.get("current_reward_hour_control_budget_basis")
        == "declared_site_limit_elapsed_reserve"
    ):
        at = _dt(context.get("current_reward_hour_control_budget_at"))
        if at is None:
            return None
        age = (now.astimezone(UTC) - at).total_seconds()
        remaining = _number(context.get("current_reward_hour_control_remaining_kwh"))
        limit = _number(context.get("current_reward_hour_control_site_limit_kw"))
        if age != 0.0:
            if (
                not bounded_boundary_recheck
                or not 0.0 < age <= 30.0
                or remaining is None
                or limit is None
                or limit <= 0.0
            ):
                return None
            remaining -= limit * age / 3600.0
    else:
        return None
    if (
        begin is None
        or end is None
        or (end - begin).total_seconds() != 3600
        or not begin <= now.astimezone(UTC) < end
        or remaining is None
        or not 0.5 < remaining <= float(HAPPY_HOUR_FAIR_USE_KWH_PER_REWARD)
    ):
        return None
    joined_hours = booking.get("bookings")
    if not isinstance(joined_hours, list) or not any(
        isinstance(item, dict)
        and item.get("booking_source") == "octopus_joined_events"
        and _dt(item.get("start")) == begin
        and _dt(item.get("end")) == end
        for item in joined_hours
    ):
        return None
    return begin, end, remaining


def verified_live_happy_hour_charge_kw(
    *,
    booking: dict[str, Any],
    context: dict[str, Any],
    snapshot: Any,
    simulation_config: Any,
    control_config: Any,
    now: datetime,
    power_down_active: bool,
    grid_available: bool,
) -> float:
    """Fail closed before granting physical grid charging for a booked event."""
    reward_hour = _verified_current_reward_hour(
        booking,
        context,
        now,
        power_down_active=(
            power_down_active or bool(getattr(snapshot, "saving_session_active", False))
        ),
        allow_bounded_control=True,
    )
    if reward_hour is None:
        return 0.0
    bucket_start, bucket_end, remaining = reward_hour
    if "battery_soc" in (getattr(snapshot, "stale_fields", ()) or ()):
        return 0.0
    soc_age = physical_source_age(snapshot, "battery_soc")
    house_age = physical_source_age(snapshot, "house_load_kw")
    ev_age = _number(getattr(snapshot, "ev_power_age_seconds", None))
    site_limit = _number(getattr(control_config, "site_import_limit_kw", None))
    higher_profile = site_limit is not None and site_limit > 14.5
    # The shared higher-capacity physical policy proves coherent native
    # power and reserves a full EV ramp for bounded delayed unplugged zero.
    # Keep the old preconditions on the legacy capacity profile.
    if (
        house_age is None
        or house_age > 180.0
        or house_age < 0.0
        or ev_age is None
        or not 0.0 <= ev_age <= (90.0 if higher_profile else 60.0)
        or getattr(snapshot, "ev_connected", None) is None
        or "house_load_kw" in (getattr(snapshot, "stale_fields", ()) or ())
        or "ev_power_kw" in (getattr(snapshot, "stale_fields", ()) or ())
    ):
        return 0.0
    soc = _number(getattr(snapshot, "battery_soc", None))
    capacity = _number(getattr(simulation_config, "battery_capacity_kwh", None))
    max_charge = _number(getattr(control_config, "max_charge_kw", None))
    inverter = _number(getattr(control_config, "inverter_limit_kw", None))
    house = _number(getattr(snapshot, "house_load_kw", None))
    ev = _number(getattr(snapshot, "ev_power_kw", None))
    grid = _number(getattr(snapshot, "grid_import_kw", None))
    target = _number(context.get("charge_target_kw"))
    if any(
        value is None
        for value in (
            soc_age,
            soc,
            capacity,
            max_charge,
            inverter,
            site_limit,
            house,
            ev,
            grid,
            target,
            remaining,
            bucket_start,
            bucket_end,
        )
    ):
        return 0.0
    continuous_upper = (
        _number(context.get("physical_headroom_continuity_upper_kwh"))
        if (
            context.get("physical_soc_verified") is True
            or native_poll_observation(snapshot, "battery_soc") is not None
        )
        and context.get("physical_charge_headroom_verified") is True
        and context.get("physical_headroom_continuity_snapshot_at")
        == (
            timestamp.isoformat()
            if (timestamp := getattr(snapshot, "timestamp", None)) is not None
            else None
        )
        else None
    )
    bounded = _bounded_happy_hour_charge_headroom(
        snapshot,
        capacity=capacity,
        max_charge=max_charge,
        continuous_upper_kwh=continuous_upper,
    )
    if bounded is None:
        return 0.0
    if not bucket_start <= now < bucket_end:
        return 0.0
    if min(capacity, max_charge, inverter, site_limit) <= 0.0:
        return 0.0
    if min(house, ev, grid) < 0.0 or target <= 0.0:
        return 0.0
    # Never credit charging headroom that may have been consumed after the
    # reported SOC. Reserve extra space for delayed FoxESS/meter feedback.
    headroom, _headroom_basis = bounded
    hours_left = max((bucket_end - now).total_seconds() / 3600.0, 0.001)
    # Only the legacy profile needs its original independent CT bound.
    # The approved higher-capacity path now uses the shared coherent
    # whole-bus calculation, so do not compute a second competing bound.
    base_grid_demand = grid
    if not higher_profile:
        stale = set(getattr(snapshot, "stale_fields", ()) or ())
        battery_evidence = observed_battery_power(snapshot)
        battery_power, battery_age = battery_evidence or (None, None)
        grid_age = physical_source_age(snapshot, "grid_import_kw")
        if (
            battery_power is not None
            and battery_age is not None
            and grid_age is not None
            and house_age is not None
            and 0.0 <= battery_age <= 90.0
            and 0.0 <= grid_age <= 90.0
            and 0.0 <= house_age <= 90.0
            and abs(battery_age - grid_age) <= 30.0
            and abs(house_age - grid_age) <= 30.0
            and not {"battery_power_kw", "grid_import_kw", "house_load_kw"} & stale
        ):
            positive_is_discharge = bool(
                getattr(simulation_config, "battery_power_positive_is_discharge", True)
            )
            measured_battery_charge = max(
                -battery_power if positive_is_discharge else battery_power, 0.0
            )
            base_grid_demand = max(grid - measured_battery_charge, 0.0)
    # Use the larger of measured non-charge import and observed household/EV
    # demand, then leave a further 0.5 kW for telemetry lag and losses.
    # A positive allocation is permission to consider charging, not a
    # requirement to stretch that energy over the entire hour.
    approved_limit = (
        _number(getattr(control_config, "approved_dynamic_site_import_limit_kw", 0.0))
        or 0.0
    )
    measured_non_charge = (
        house
        if approved_limit > 14.5
        and getattr(snapshot, "ev_load_in_house_load", None) is True
        else house + ev
    )
    site_charge_kw = shared_cheap_charge_kw(
        snapshot,
        requested_kw=max_charge,
        max_charge_kw=min(max_charge, inverter),
        site_limit_kw=site_limit,
        non_charge_demand_kw=(
            measured_non_charge
            if higher_profile
            else max(base_grid_demand, measured_non_charge)
        ),
        observed_grid_kw=grid,
        ev_active=ev > 0.25,
        reserve_kw=0.5,
        approved_site_limit_kw=approved_limit,
        approved_ev_max_kw=(
            _number(getattr(control_config, "approved_ev_max_charge_kw", 0.0)) or 0.0
        ),
        positive_is_discharge=bool(
            getattr(simulation_config, "battery_power_positive_is_discharge", True)
        ),
        verified_reward_hour=True,
    )
    # Reserve the remaining non-controllable demand without counting on
    # unobserved solar generation. The next scan re-evaluates the independent
    # hour ledger and physical headroom; the local BMS still owns its limits.
    noncharge_reserve = max(
        measured_non_charge * hours_left,
        _number(context.get("projected_home_import_kwh_remaining")) or 0.0,
    )
    safe_target = bounded_reward_charge_kw(
        site_charge_kw, headroom, remaining, noncharge_reserve
    )
    safe = assess_happy_hour_charge_authority(
        joined_event_active=True,
        reward_ledger_complete=True,
        remaining_reward_kwh=remaining,
        battery_headroom_kwh=headroom,
        charge_target_kw=safe_target,
        power_down_active=power_down_active,
        grid_available=grid_available,
        emergency_stop=bool(getattr(control_config, "emergency_stop", False)),
    )
    return round(safe_target, 3) if safe else 0.0


def verified_live_happy_hour_house_grid_hold(
    *,
    booking: dict[str, Any],
    context: dict[str, Any],
    snapshot: Any,
    control: Any,
    now: datetime,
    power_down_active: bool,
) -> bool:
    """Allow a bounded *battery-discharge hold*, independently of charge space.

    A full battery must not turn a verified free reward hour into daytime
    Self Use discharge. This is not grid-charge authority: only the existing
    physical charge guard may command Force Charge. The ordinary site, EV,
    island, commissioning and FoxESS gates still own every actual write.
    """
    reward_hour = _verified_current_reward_hour(
        booking,
        context,
        now,
        power_down_active=(
            power_down_active or bool(getattr(snapshot, "saving_session_active", False))
        ),
        allow_bounded_control=True,
    )
    if reward_hour is None:
        return False
    if (
        getattr(control, "operating_mode", None) != "control"
        or not getattr(control, "grid_available", False)
        or getattr(control, "island_mode_active", False)
        or getattr(control, "site_import_limit_exceeded", False)
        or not getattr(control, "data_fresh", False)
        or not getattr(control, "plan_safe", False)
        or getattr(control, "alpha969_routing_shadow_only", False)
    ):
        return False
    stale = set(getattr(snapshot, "stale_fields", ()) or ())
    ages = getattr(snapshot, "source_age_seconds", None)
    if not isinstance(ages, dict) or {"house_load_kw", "solar_power_kw"} & stale:
        return False
    # An unchanged zero PV power register may have last changed yesterday;
    # this does not mean the integrated FoxESS telemetry has stopped. Require
    # a fresh house power reading and a valid, non-stale PV value first.
    house_age = physical_source_age(snapshot, "house_load_kw")
    house_kw = _number(getattr(snapshot, "house_load_kw", None))
    pv_age = _number(ages.get("solar_power_kw"))
    pv_kw = _number(getattr(snapshot, "solar_power_kw", None))
    if (
        house_age is None
        or not 0.0 <= house_age <= 90.0
        or house_kw is None
        or house_kw < 0.0
        or pv_age is None
        or pv_age < 0.0
        or pv_kw is None
        or pv_kw < 0.0
    ):
        return False
    if pv_age <= 90.0:
        return True
    # A silent PV register needs independent corroboration from the same
    # FoxESS site: live battery and import/export direction power, not a
    # fabricated new PV reading. Any stale/missing corroboration fails shut.
    if observed_battery_power(snapshot) is None:
        return False
    return any(
        field not in stale
        and (age := physical_source_age(snapshot, field)) is not None
        and 0.0 <= age <= 90.0
        and (value := _number(getattr(snapshot, field, None))) is not None
        and value >= 0.0
        for field in ("grid_import_kw", "grid_export_kw")
    )


def verified_happy_hour_automation_active(
    *,
    booking: dict[str, Any],
    context: dict[str, Any],
    now: datetime,
    physical_charge_target_kw: float,
    physical_house_grid_hold: bool,
    power_down_active: bool,
) -> bool:
    """True only for the current supplier-joined, KEMS-authorised free hour.

    This is a read-only automation signal, not a grid-import command. It
    drops to Off if physical free-import authority, independent reward-hour
    evidence or the hourly allowance is lost. A full battery can still
    expose On while the separately verified household hold prevents discharge.
    """
    return bool(
        (physical_house_grid_hold or physical_charge_target_kw > 0.001)
        and _verified_current_reward_hour(
            booking,
            context,
            now,
            power_down_active=power_down_active,
            allow_bounded_control=True,
            bounded_boundary_recheck=True,
        )
        is not None
    )


def verified_reward_shadow_outcome(
    simulation: Any,
    *,
    booking: dict[str, Any],
    context: dict[str, Any],
    now: datetime,
    config: Any,
    power_down_active: bool,
) -> Any:
    """Model the joined reward separately from physical control and settlement.

    The verified meter allowance is a shared external constraint. The model
    uses its own SOC, house load and PV, not the live FoxESS headroom or target.
    Update only the current battery comparison fields consumed by the shadow
    recorder; do not rewrite historical or daily energy/SOC totals.
    """
    hour = _verified_current_reward_hour(
        booking, context, now, power_down_active=power_down_active
    )
    if hour is None or getattr(simulation, "saving_session_active", False):
        return simulation

    soc = _number(getattr(simulation, "simulated_battery_soc", None))
    house = _number(getattr(simulation, "current_simulated_house_load_kw", None))
    solar = _number(getattr(simulation, "current_simulated_solar_power_kw", None))
    capacity = _number(getattr(config, "battery_capacity_kwh", None))
    efficiency = _number(getattr(config, "charge_efficiency", None))
    max_charge = _number(getattr(config, "max_charge_kw", None))
    inverter = _number(getattr(config, "inverter_limit_kw", None))
    site = _number(getattr(config, "site_import_limit_kw", None))
    if (
        soc is None
        or not 0.0 <= soc <= 100.0
        or house is None
        or house < 0.0
        or solar is None
        or solar < 0.0
        or capacity is None
        or capacity <= 0.0
        or efficiency is None
        or not 0.0 < efficiency <= 1.0
        or max_charge is None
        or max_charge < 0.0
        or inverter is None
        or inverter <= 0.0
        or site is None
        or site <= 0.0
    ):
        # Never settle a missing reward model as normal paid-period discharge.
        charge = None
    else:
        _, end, remaining = hour
        allocation = allocate_reward_hour(
            remaining_kwh=remaining,
            hours_remaining=(end - now.astimezone(UTC)).total_seconds() / 3600.0,
            home_grid_kw=max(house - solar, 0.0),
            battery_headroom_stored_kwh=capacity * (100.0 - soc) / 100.0,
            charge_efficiency=efficiency,
            max_charge_kw=max_charge,
            inverter_limit_kw=inverter,
            site_import_limit_kw=site,
        )
        charge = allocation["battery_charge_target_kw"]

    return replace(
        simulation,
        current_simulated_battery_power_kw=-charge if charge is not None else None,
        current_simulated_battery_charge_power_kw=charge,
        current_simulated_battery_to_home_power_kw=0.0 if charge is not None else None,
        current_simulated_battery_export_power_kw=0.0 if charge is not None else None,
    )


def apply_happy_hour_control(control: Any, snapshot: Any, context: dict[str, Any]):
    """Overlay Happy Hour EV permission without widening normal cheap authority."""
    if not context.get("happy_hour_import_authority_active"):
        return control
    live_charge_kw = _number(context.get("physical_charge_target_kw")) or 0.0
    hold = context.get("physical_house_grid_hold_authorised") is True
    if not hold and live_charge_kw <= 0.001:
        # Never replace the normal paid-period policy with an unverified
        # forecast charge, EV permission or apparent battery discharge hold.
        return control
    ev_allowed = bool(
        getattr(snapshot, "ev_connected", False)
        and context.get("ev_happy_hour_allowed")
    )
    if hold:
        return replace(
            apply_verified_cheap_grid_hold(
                control, charge_kw=live_charge_kw, hold_authorised=True
            ),
            operating_reason="happy_hour_reward_hour",
            desired_ev_charging_allowed=ev_allowed,
        )
    return replace(
        control,
        operating_reason="happy_hour_reward_hour",
        desired_work_mode=(
            "Force Charge"
            if live_charge_kw > 0.001
            else ("Self Use" if hold else control.desired_work_mode)
        ),
        # In Self Use, FoxESS otherwise discharges the battery into house
        # loads, regardless of this plan's zero battery-to-home target.
        # The backend may honour 100% only with a separately verified,
        # currently active Happy Hour household hold.
        desired_min_soc_percent=(100.0 if hold else control.desired_min_soc_percent),
        desired_charge_power_kw=max(live_charge_kw, 0.0),
        desired_ev_charging_allowed=ev_allowed,
        desired_battery_to_home_power_kw=0.0,
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=0.0,
        desired_grid_export_allowed=False,
    )


def install_happy_hour_budget() -> None:
    """Install strict hourly budgeting after automatic/retained HH discovery."""
    from . import agile_event_priority_runtime as runtime

    original_context = runtime._happy_hour_context
    if getattr(original_context, "_kems_hourly_happy_hour_budget", False):
        return

    def context_with_hourly_budget(
        self,
        state,
        *,
        now,
        config,
        tariff,
        power_down,
        safe_available_kwh=None,
    ):
        context = original_context(
            self,
            state,
            now=now,
            config=config,
            tariff=tariff,
            power_down=power_down,
            safe_available_kwh=safe_available_kwh,
        )
        return decorate_happy_hour_context(
            self,
            state,
            context,
            now=now,
            config=config,
            power_down=power_down,
        )

    context_with_hourly_budget._kems_hourly_happy_hour_budget = True
    runtime._happy_hour_context = context_with_hourly_budget

    original_corrected = runtime._corrected_happy_hour_soc

    def corrected_with_hourly_budget(
        self,
        state,
        context,
        *,
        now,
        config,
        power_down,
    ):
        if context.get("reward_hours"):
            return _corrected_soc_with_hourly_budget(
                runtime,
                self,
                state,
                context,
                now=now,
                config=config,
                power_down=power_down,
            )
        return original_corrected(
            self,
            state,
            context,
            now=now,
            config=config,
            power_down=power_down,
        )

    corrected_with_hourly_budget._kems_hourly_happy_hour_budget = True
    runtime._corrected_happy_hour_soc = corrected_with_hourly_budget
