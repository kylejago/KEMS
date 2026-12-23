"""Shared cheap-period intent and power limits, independent of tariff authority.

Callers must independently establish the current window, physical telemetry,
site safety and permission to charge or hold. A zero charging target does not
end an authorised household grid hold. This module performs no hardware I/O.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from math import isfinite
from typing import Any

EV_CHEAP_BATTERY_CHARGE_CAP_KW = 5.0
EV_CHEAP_GRID_IMPORT_RESERVE_KW = 0.75
# Bounded observation deviation, not a new charger setting or circuit rating.
EV_NOMINAL_POWER_OBSERVATION_TOLERANCE_KW = 0.075
EV_CORROBORATED_RETENTION_TOLERANCE_KW = 0.090
LEGACY_SITE_IMPORT_CEILING_KW = 14.5
# Only a small included-meter mismatch can use the bounded retention path.
EV_INCLUDED_LOAD_RETENTION_TOLERANCE_KW = 0.35


def effective_site_import_limit_kw(
    configured_kw: float,
    approved_site_limit_kw: float,
    approved_ev_max_kw: float,
) -> float | None:
    """Resolve a single runtime ceiling for planning and physical protection.

    Zero/unconfigured remains unconfigured. A lower requested ceiling is
    never raised. A higher ceiling requires a complete approved profile.
    """
    if not isfinite(configured_kw) or configured_kw <= 0.0:
        return None
    if configured_kw <= LEGACY_SITE_IMPORT_CEILING_KW:
        return configured_kw
    if (
        isfinite(approved_site_limit_kw)
        and approved_site_limit_kw >= configured_kw
        and isfinite(approved_ev_max_kw)
        and 0.0 < approved_ev_max_kw < configured_kw
    ):
        return configured_kw
    return LEGACY_SITE_IMPORT_CEILING_KW


def site_capacity_profile_diagnostic(
    configured_kw: Any,
    approved_site_limit_kw: Any,
    approved_ev_max_kw: Any,
    *,
    active_limit_kw: Any,
) -> dict[str, Any]:
    """Distinguish requested, declared-approved and effective power limits.

    A configuration declaration is not independent electrical commissioning.
    This reporting helper never changes settings or enables a charge request.
    """
    requested = _finite_number(configured_kw)
    approved = _finite_number(approved_site_limit_kw)
    ev_max = _finite_number(approved_ev_max_kw)
    active = _finite_number(active_limit_kw)
    expected = (
        effective_site_import_limit_kw(requested, approved or 0.0, ev_max or 0.0)
        if requested is not None
        else None
    )
    if requested is None or requested <= 0.0:
        status = "not_configured"
    elif active != expected:
        status = "effective_limit_mismatch"
    elif requested <= LEGACY_SITE_IMPORT_CEILING_KW:
        status = "legacy_or_lower_limit_selected"
    elif expected != requested:
        status = "higher_capacity_approval_incomplete"
    else:
        status = "higher_capacity_profile_selected"
    return {
        "requested_site_import_limit_kw": requested,
        "declared_approved_site_import_limit_kw": approved,
        "declared_approved_ev_max_charge_kw": ev_max,
        "effective_site_import_limit_kw": active,
        "expected_effective_site_import_limit_kw": expected,
        "status": status,
        "independent_electrical_capacity_verified_by_kems": False,
        "hardware_write_authorised": False,
    }


def confirmed_whole_home_tariff(snapshot: Any) -> bool:
    """Accept resolved overnight or qualified whole-home Intelligent authority."""
    return bool(
        getattr(snapshot, "off_peak", None) is True
        and getattr(snapshot, "cheap_period_confirmed", False)
        and not getattr(snapshot, "saving_session_active", False)
        and "off_peak" not in getattr(snapshot, "tariff_stale_fields", ())
    )


def regular_cheap_window_expired(snapshot: Any, *, now: datetime) -> bool:
    """Reject an elapsed resolved whole-home tariff window.

    The resolver supplies either the regular overnight end or the bounded
    Intelligent extra-slot lease end for off_peak=True. Happy Hour retains
    its independent joined reward-hour authority and expiry.
    """
    end = getattr(snapshot, "offpeak_end", None)
    return bool(
        getattr(snapshot, "off_peak", None) is True
        and isinstance(end, datetime)
        and end.tzinfo is not None
        and end.utcoffset() is not None
        and now.tzinfo is not None
        and now.utcoffset() is not None
        and now.timestamp() >= end.timestamp()
    )


def limited_cheap_charge_kw(
    requested_kw: float,
    max_charge_kw: float,
    site_limit_kw: float,
    non_charge_demand_kw: float,
    *,
    observed_grid_kw: float,
    ev_active: bool,
    reserve_kw: float,
) -> float:
    """Bound a new charge request; never add existing charge to CT demand."""
    values = (
        requested_kw,
        max_charge_kw,
        site_limit_kw,
        non_charge_demand_kw,
        observed_grid_kw,
        reserve_kw,
    )
    if any(not isfinite(value) or value < 0.0 for value in values):
        return 0.0
    if observed_grid_kw > site_limit_kw + 0.001:
        return 0.0
    if ev_active:
        max_charge_kw = min(max_charge_kw, EV_CHEAP_BATTERY_CHARGE_CAP_KW)
        reserve_kw = max(reserve_kw, EV_CHEAP_GRID_IMPORT_RESERVE_KW)
    return min(
        requested_kw,
        max_charge_kw,
        max(site_limit_kw - non_charge_demand_kw - reserve_kw, 0.0),
    )


def qualified_dynamic_ev_charge_kw(
    snapshot: Any,
    *,
    requested_kw: float,
    max_charge_kw: float,
    site_limit_kw: float,
    approved_site_limit_kw: float,
    maximum_ev_kw: float,
    non_charge_demand_kw: float,
    reserve_kw: float,
    positive_is_discharge: bool,
    regular_overnight: bool = False,
    verified_reward_hour: bool = False,
    ev_added_to_non_charge_demand_kw: float = 0.0,
    reason_out: dict[str, str] | None = None,
) -> float | None:
    """Candidate charge ceiling for an explicitly approved higher-capacity site.

    None means evidence is insufficient; callers must keep the conservative
    legacy policy. A result is a ceiling, not tariff or hardware authority.
    The approved site limit must already account for actual supply current,
    voltage range, circuit and independent protective-device constraints.
    """

    def reject(reason: str) -> None:
        if reason_out is not None:
            reason_out["reason"] = reason

    values = (
        requested_kw,
        max_charge_kw,
        site_limit_kw,
        approved_site_limit_kw,
        maximum_ev_kw,
        non_charge_demand_kw,
        reserve_kw,
        ev_added_to_non_charge_demand_kw,
    )
    if any(not isfinite(value) or value < 0.0 for value in values):
        return reject("invalid_limit_inputs")
    if (
        site_limit_kw <= 14.5
        or site_limit_kw > approved_site_limit_kw
        or maximum_ev_kw <= 0.0
        or not isinstance(positive_is_discharge, bool)
    ):
        return reject("higher_capacity_profile_unapproved")
    grid = _finite_number(getattr(snapshot, "grid_import_kw", None))
    house = _finite_number(getattr(snapshot, "house_load_kw", None))
    ev = _finite_number(getattr(snapshot, "ev_power_kw", None))
    ev_age = _finite_number(getattr(snapshot, "ev_power_age_seconds", None))
    grid_age = physical_source_age(snapshot, "grid_import_kw")
    house_age = physical_source_age(snapshot, "house_load_kw")
    battery = observed_battery_power(snapshot, max_age_seconds=30.0)
    membership = getattr(snapshot, "ev_load_in_house_load", None)
    connected = getattr(snapshot, "ev_connected", None)
    charging = getattr(snapshot, "ev_charging", None)
    stale = set(getattr(snapshot, "stale_fields", ()) or ())
    if any(value is None or value < 0.0 for value in (grid, house, ev)):
        return reject("missing_or_invalid_power")
    # Reward-hour qualification is supplied only by the caller's
    # independent joined-event ledger gate. It does not change tariff state
    # or grant any hardware authority here.
    whole_bus_cheap = bool(
        not getattr(snapshot, "saving_session_active", False)
        and (
            verified_reward_hour is True
            or (regular_overnight and confirmed_whole_home_tariff(snapshot))
        )
    )
    # A complete, matching native acquisition is stronger evidence than
    # comparing unrelated HA change/report timestamps. Use one coherent
    # KH7 acquisition for all three physical operands, not a mixture of
    # separately refreshed timestamps. Keep the existing native 60-second
    # witness bound and reserve a full additional EV ramp when using it.
    native_coherent = False
    if whole_bus_cheap:
        native_grid = native_poll_observation(snapshot, "grid_import_kw")
        native_house = native_poll_observation(snapshot, "house_load_kw")
        native_battery = native_poll_observation(snapshot, "battery_power_kw")
        if (
            native_grid is not None
            and native_house is not None
            and native_battery is not None
            and (
                grid_age is None
                or house_age is None
                or battery is None
                or grid_age > 30.0
                or house_age > 30.0
                or max(grid_age, house_age, battery[1])
                - min(grid_age, house_age, battery[1])
                > 5.0
            )
        ):
            grid_age = native_grid[1]
            house_age = native_house[1]
            battery = native_battery
            native_coherent = True
    physical_max_age = 60.0 if native_coherent else 30.0
    # An unplugged, idle Ohme may report independently of the KH7. A
    # bounded delayed zero is not proof that the EV cannot start. Reserve
    # its entire declared maximum in that case, without taking any credit
    # for its old zero reading. Never relax the physical CT, house or
    # battery freshness checks, or accept unavailable/contradictory EV data.
    delayed_idle_ev = bool(
        whole_bus_cheap
        and connected is False
        and charging is False
        and ev <= 0.05
        and ev_age is not None
        and 30.0 < ev_age <= 90.0
        and "ev_power_kw" not in stale
    )
    if (
        any(
            age is None or not 0.0 <= age <= physical_max_age
            for age in (grid_age, house_age)
        )
        or ev_age is None
        or (not 0.0 <= ev_age <= 30.0 and not delayed_idle_ev)
        or battery is None
        or stale
        & {"grid_import_kw", "house_load_kw", "battery_power_kw", "ev_power_kw"}
    ):
        return reject("stale_or_unverified_power")
    regular_whole_bus = regular_overnight and confirmed_whole_home_tariff(snapshot)
    nominal_deviation = ev > maximum_ev_kw
    # An excursion beyond the usual observation band can only retain
    # existing delivery when both independent meters cover the entire EV.
    retention_only = ev > maximum_ev_kw + EV_NOMINAL_POWER_OBSERVATION_TOLERANCE_KW
    if retention_only:
        signed_power = battery[0] if positive_is_discharge else -battery[0]
        ct_demand = grid + signed_power
        ages = (grid_age, house_age, battery[1], ev_age)
        if (
            not regular_whole_bus
            or verified_reward_hour
            or getattr(snapshot, "intelligent_slot", False)
            or connected is not True
            or charging is not True
            or membership is not True
            or ev > maximum_ev_kw + EV_CORROBORATED_RETENTION_TOLERANCE_KW
            or stale & {"ev_status", "grid_export_kw"}
            or getattr(snapshot, "grid_export_kw", None) != 0.0
            or max(ages) > 15.0
            or max(ages) - min(ages) > 5.0
            or signed_power >= -0.25
            or min(ct_demand, house) < ev + 0.05
            or abs(ct_demand - house) > 0.35
        ):
            return reject("ev_above_declared_maximum")
        max_charge_kw = min(max_charge_kw, -signed_power)
    elif nominal_deviation and not (
        regular_whole_bus and connected is True and charging is True
    ):
        return reject("ev_above_declared_maximum")
    # Account for the entire observed draw; never clamp it to the nominal
    # rating or increase the configured charger/site limit.
    effective_ev_kw = max(maximum_ev_kw, ev)
    contradictory_ev = not (
        (connected is True and charging is True and 0.25 < ev <= effective_ev_kw)
        or (
            (connected is True or connected is False)
            and charging is False
            and ev <= 0.05
        )
    )
    included_mismatch = membership is True and ev > house + 0.05
    if contradictory_ev:
        return reject("contradictory_ev_state")
    # A small included-meter disagreement can retain some ALREADY measured
    # charging, but never start or increase a charge. Both independent load
    # bounds reserve the full EV maximum without subtracting ambiguous EV.
    if included_mismatch:
        retain_reason = "ev_exceeds_reported_house_load"
        coherent_inverter = (
            max(grid_age, house_age, battery[1]) - min(grid_age, house_age, battery[1])
            <= 5.0
        )
        power = battery[0] if positive_is_discharge else -battery[0]
        if (
            not regular_whole_bus
            or connected is not True
            or charging is not True
            or "ev_status" in stale
            or not coherent_inverter
            or max(grid_age, house_age, battery[1]) > 30.0
            or power >= -0.25
        ):
            return reject(retain_reason)
        if grid > site_limit_kw + 0.001:
            reject("measured_site_overload")
            return 0.0
        # For a larger discrepancy require independent CT demand covering
        # the observed EV plus margin. Reserve the entire EV again AND
        # deduct the disagreement. Never infer inclusion from this check.
        extra_reserve = 0.0
        if ev > house + EV_INCLUDED_LOAD_RETENTION_TOLERANCE_KW:
            ct_demand = grid + power
            if (
                max(grid_age, house_age, battery[1], ev_age) > 15.0
                or ct_demand < ev + 0.05
                or ct_demand - house > EV_CHEAP_GRID_IMPORT_RESERVE_KW
                or getattr(snapshot, "grid_export_kw", None) != 0.0
                or "grid_export_kw" in stale
                or verified_reward_hour
            ):
                return reject(retain_reason)
            extra_reserve = ct_demand - house
            retain_reason += "_ct_corroborated"
        # Never assume the EV is included in house or current CT. If the
        # caller already added it, conservatively replace that term by the
        # maximum. Keep the independent CT + full ramp bound as well.
        explicitly_added_ev = (
            ev_added_to_non_charge_demand_kw
            if ev_added_to_non_charge_demand_kw == ev and non_charge_demand_kw >= ev
            else 0.0
        )
        load_bound = (
            max(house, non_charge_demand_kw - explicitly_added_ev) + effective_ev_kw
        )
        ct_bound = max(grid + power, 0.0) + effective_ev_kw
        retained = min(
            requested_kw,
            max_charge_kw,
            -power,
            max(
                site_limit_kw
                - max(load_bound, ct_bound)
                - extra_reserve
                - max(reserve_kw, EV_CHEAP_GRID_IMPORT_RESERVE_KW),
                0.0,
            ),
        )
        if reason_out is not None:
            reason_out["reason"] = retain_reason + "_bounded_existing_charge_retention"
        return retained
    # A separately fresh, explicitly idle EV zero need not share the
    # inverter poll timestamp. A connected EV still reserves its full
    # prospective draw; a confirmed disconnected EV has no current draw.
    # Require tight alignment of all three inverter observations instead.
    idle_coherent_inverter = bool(
        whole_bus_cheap
        and (connected is True or connected is False)
        and charging is False
        and ev <= 0.05
        and max(grid_age, house_age, battery[1]) - min(grid_age, house_age, battery[1])
        <= 5.0
    )
    report_skew = (
        max(grid_age, house_age, ev_age, battery[1])
        - min(grid_age, house_age, ev_age, battery[1])
        > 15.0
    )
    conservative_active_skew = bool(
        whole_bus_cheap
        and connected is True
        and charging is True
        and report_skew
        and max(grid_age, house_age, battery[1]) - min(grid_age, house_age, battery[1])
        <= 5.0
    )
    if delayed_idle_ev and not idle_coherent_inverter:
        return reject("power_report_skew")
    if report_skew and not (idle_coherent_inverter or conservative_active_skew):
        return reject("power_report_skew")
    # The current CT is the independent overload veto, including existing
    # charging. Never increase charge against an actual overload.
    if grid > site_limit_kw + 0.001:
        reject("measured_site_overload")
        return 0.0
    power = battery[0] if positive_is_discharge else -battery[0]
    if power > 0.15:
        return reject("battery_discharging")
    if membership is True:
        measured_load = house
    elif membership is False or ev <= 0.05 or whole_bus_cheap:
        # Unknown membership is never treated as included. The worst-case
        # load includes both meters, even if this double-counts the EV.
        measured_load = house + ev
    else:
        return reject("unknown_ev_load_membership")
    # A native poll can use incremental EV reserve only when the entire
    # acquisition and independent EV report satisfy the existing 15s bound.
    # Otherwise retain the full ramp; do not subtract asynchronous EV from CT.
    native_ev_aligned = False
    if native_coherent and regular_whole_bus and connected is True and charging is True:
        completed = datetime.fromisoformat(
            snapshot.native_poll_evidence["completed_at"]
        )
        completed_age = (snapshot.timestamp - completed).total_seconds()
        native_ev_aligned = (
            max(grid_age, ev_age, completed_age) - min(grid_age, ev_age, completed_age)
            <= 15.0
        )
    full_ramp = (
        conservative_active_skew
        or delayed_idle_ev
        or (native_coherent and not native_ev_aligned)
    )
    ramp = (
        effective_ev_kw
        if full_ramp
        else (max(effective_ev_kw - ev, 0.0) if connected is True else 0.0)
    )
    # The CT bound is independent of the planned/load bound. For asynchronous
    # EV reports the CT always reserves a full additional ramp. A load bound
    # with an explicitly added EV operand instead needs the maximum EV once,
    # not the current EV plus its full maximum. Never infer meter membership.
    separated_load_bound = bool(
        regular_whole_bus
        and full_ramp
        and connected is True
        and charging is True
        and membership is not True
        and ev_added_to_non_charge_demand_kw == ev
        and non_charge_demand_kw >= ev
    )
    if separated_load_bound:
        load_bound = (
            max(non_charge_demand_kw - ev_added_to_non_charge_demand_kw, house)
            + effective_ev_kw
        )
        prospective_demand = max(load_bound, grid + power + ramp)
    else:
        prospective_demand = (
            max(non_charge_demand_kw, measured_load, grid + power) + ramp
        )
    ceiling = min(
        requested_kw,
        max_charge_kw,
        max(
            site_limit_kw
            - prospective_demand
            - max(reserve_kw, EV_CHEAP_GRID_IMPORT_RESERVE_KW),
            0.0,
        ),
    )
    if reason_out is not None:
        reason_out["reason"] = (
            "site_import_headroom"
            if ceiling < min(requested_kw, max_charge_kw) - 0.001
            else "requested_or_hardware_ceiling"
        )
        if delayed_idle_ev:
            reason_out["reason"] += "_delayed_idle_ev_full_ramp_reserved"
        if native_coherent:
            reason_out["reason"] += (
                "_native_poll_incremental_ramp_reserved"
                if native_ev_aligned and not full_ramp
                else "_native_poll_full_ramp_reserved"
            )
        if conservative_active_skew:
            reason_out["reason"] += "_active_ev_full_ramp_reserved"
        if separated_load_bound:
            reason_out["reason"] += "_independent_load_bound"
        if retention_only:
            reason_out["reason"] += "_corroborated_existing_charge_only"
        if nominal_deviation:
            reason_out["reason"] += "_measured_ev_nominal_deviation"
    return ceiling


def shared_cheap_charge_kw(
    snapshot: Any,
    *,
    requested_kw: float,
    max_charge_kw: float,
    site_limit_kw: float,
    non_charge_demand_kw: float,
    observed_grid_kw: float,
    ev_active: bool,
    reserve_kw: float,
    approved_site_limit_kw: float = 0.0,
    approved_ev_max_kw: float = 0.0,
    positive_is_discharge: bool = True,
    regular_overnight: bool = False,
    verified_reward_hour: bool = False,
    ev_added_to_non_charge_demand_kw: float = 0.0,
    reason_out: dict[str, str] | None = None,
) -> float:
    """Keep the legacy ceiling unless a higher-capacity profile is approved.

    All callers retain their tariff, protection and readback gates. Connected
    idle EVs reserve their prospective draw before the first ramp. Missing
    physical evidence never grants a higher-capacity charging setpoint.
    """
    evidence = getattr(snapshot, "intelligent_slot_evidence", None) or {}
    if evidence.get("whole_home_extra_start_transition") is True:
        if reason_out is not None:
            reason_out["reason"] = "supplier_confirmed_ev_start_power_pending"
        return 0.0
    profile_requested = site_limit_kw > LEGACY_SITE_IMPORT_CEILING_KW
    if profile_requested:
        if (
            effective_site_import_limit_kw(
                site_limit_kw, approved_site_limit_kw, approved_ev_max_kw
            )
            != site_limit_kw
        ):
            if reason_out is not None:
                reason_out["reason"] = "higher_capacity_profile_unapproved"
            return 0.0
        candidate = qualified_dynamic_ev_charge_kw(
            snapshot,
            requested_kw=requested_kw,
            max_charge_kw=max_charge_kw,
            site_limit_kw=site_limit_kw,
            approved_site_limit_kw=approved_site_limit_kw,
            maximum_ev_kw=approved_ev_max_kw,
            non_charge_demand_kw=non_charge_demand_kw,
            reserve_kw=reserve_kw,
            positive_is_discharge=positive_is_discharge,
            regular_overnight=regular_overnight,
            verified_reward_hour=verified_reward_hour,
            ev_added_to_non_charge_demand_kw=ev_added_to_non_charge_demand_kw,
            reason_out=reason_out,
        )
        return candidate if candidate is not None else 0.0
    legacy_charge = limited_cheap_charge_kw(
        requested_kw,
        max_charge_kw,
        site_limit_kw,
        non_charge_demand_kw,
        observed_grid_kw=observed_grid_kw,
        ev_active=ev_active,
        reserve_kw=reserve_kw,
    )
    # A legacy EV-active session can also use coherent CT and measured
    # battery power to tighten its existing ceiling, never increase it.
    # DC charge subtracted from AC grid import conservatively leaves
    # conversion losses in non-charge demand. Keep the actual overload
    # veto and do not use this correction to grant any new write authority.
    if legacy_charge <= 0.0 or not ev_active:
        return legacy_charge
    grid = _finite_number(getattr(snapshot, "grid_import_kw", None))
    grid_age = physical_source_age(snapshot, "grid_import_kw")
    battery = observed_battery_power(snapshot, max_age_seconds=30.0)
    if (
        grid is None
        or grid < 0.0
        or abs(grid - observed_grid_kw) > 0.001
        or grid_age is None
        or not 0 <= grid_age <= 30.0
        or "grid_import_kw" in (getattr(snapshot, "stale_fields", ()) or ())
        or battery is None
        or abs(grid_age - battery[1]) > 5.0
    ):
        return legacy_charge
    signed_power = battery[0] if positive_is_discharge else -battery[0]
    if signed_power > 0.0:
        return legacy_charge
    conservative_demand = max(non_charge_demand_kw, grid + signed_power)
    return min(
        legacy_charge,
        limited_cheap_charge_kw(
            requested_kw,
            max_charge_kw,
            site_limit_kw,
            conservative_demand,
            observed_grid_kw=observed_grid_kw,
            ev_active=ev_active,
            reserve_kw=reserve_kw,
        ),
    )


def apply_verified_cheap_grid_hold(
    control: Any, *, charge_kw: float, hold_authorised: bool
) -> Any:
    """Project common whole-bus intent, without granting write authority."""
    if not hold_authorised:
        return control
    charge = max(charge_kw, 0.0) if isfinite(charge_kw) else 0.0
    return replace(
        control,
        desired_min_soc_percent=100.0,
        desired_work_mode="Force Charge" if charge > 0.001 else "Self Use",
        desired_charge_power_kw=charge,
        desired_battery_to_home_power_kw=0.0,
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=0.0,
        desired_grid_export_allowed=False,
    )


def _finite_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if isfinite(result) else None


def native_poll_observation(snapshot: Any, field: str) -> tuple[float, float] | None:
    """Use only the explicitly reviewed, matching native telemetry proof."""
    evidence = getattr(snapshot, "native_poll_evidence", None)
    if (
        not isinstance(evidence, dict)
        or evidence.get("source") != "foxess_modbus_1.16.0_KH_133"
        or field in (getattr(snapshot, "stale_fields", ()) or ())
    ):
        return None
    values = evidence.get("values")
    timestamp = getattr(snapshot, "timestamp", None)
    try:
        completed = datetime.fromisoformat(evidence.get("completed_at", ""))
    except (TypeError, ValueError):
        return None
    if (
        not isinstance(values, dict)
        or not isinstance(timestamp, datetime)
        or timestamp.tzinfo is None
        or completed.tzinfo is None
    ):
        return None
    value = _finite_number(values.get(field))
    actual = _finite_number(getattr(snapshot, field, None))
    age = _finite_number(evidence.get("oldest_observation_age_seconds"))
    if (
        value is None
        or actual is None
        or age is None
        or not 0 <= age <= 60
        or not 0 <= (timestamp - completed).total_seconds() <= age + 0.001
        or abs(value - actual) > (0.0 if field == "battery_soc" else 0.05)
    ):
        return None
    return value, age


def native_min_soc_readback_verified(
    snapshot: Any,
    *,
    readback_entity_id: str,
    observed_floor: Any,
    last_write_at: str | None,
    now: datetime,
    expected_floor: float = 10.0,
) -> bool:
    """Accept an unchanged independent floor only after a fresh full poll.

    The entire acquisition window must postdate the last KEMS write. This
    is evidence for retention of an existing household or cheap-period
    hold, never permission to lower a floor, discharge or ignore a veto.
    """
    evidence = getattr(snapshot, "native_poll_evidence", None)
    if not isinstance(evidence, dict):
        return False
    floor = evidence.get("independent_min_soc_on_grid")
    if (
        evidence.get("source") != "foxess_modbus_1.16.0_KH_133"
        or not isinstance(floor, dict)
        or floor.get("entity_id") != readback_entity_id
        or expected_floor not in (10.0, 100.0)
        or _finite_number(floor.get("value")) != expected_floor
        or _finite_number(observed_floor) != expected_floor
    ):
        return False
    age = _finite_number(evidence.get("oldest_observation_age_seconds"))
    timestamp = getattr(snapshot, "timestamp", None)
    try:
        completed = datetime.fromisoformat(evidence.get("completed_at", ""))
        written = datetime.fromisoformat(last_write_at or "")
        if (
            age is None
            or not 0 <= age <= 60
            or not isinstance(timestamp, datetime)
            or any(
                value.utcoffset() is None
                for value in (timestamp, completed, written, now)
            )
        ):
            return False
        elapsed = (now - timestamp).total_seconds()
        return bool(
            elapsed >= 0
            and age + elapsed <= 60
            and 0 <= (timestamp - completed).total_seconds() <= age + 0.001
            and (timestamp - written).total_seconds() > age
        )
    except (TypeError, ValueError, OverflowError):
        return False


def measured_charge_shedding_candidate(
    snapshot: Any,
    *,
    site_limit_kw: float | None,
    positive_is_discharge: bool,
    now: datetime,
) -> bool:
    """Prove a fresh overload while battery charging could reduce import.

    This is a stop-only candidate, not evidence that the site is safe or
    that future charging is permitted. Keep a conservative demand margin.
    """
    grid = _finite_number(getattr(snapshot, "grid_import_kw", None))
    export = _finite_number(getattr(snapshot, "grid_export_kw", None))
    limit = _finite_number(site_limit_kw)
    captured = getattr(snapshot, "timestamp", None)
    if not isinstance(captured, datetime) or captured.utcoffset() is None:
        return False
    if now.utcoffset() is None:
        return False
    elapsed = (now - captured).total_seconds()
    age = physical_source_age(snapshot, "grid_import_kw")
    battery = observed_battery_power(snapshot, max_age_seconds=30.0)
    if (
        limit is None
        or limit <= 0
        or grid is None
        or grid <= limit + 0.001
        or export is None
        or not 0 <= export <= 0.05
        or not 0 <= elapsed <= 30
        or age is None
        or not 0 <= age <= 30 - elapsed
        or battery is None
        or battery[1] + elapsed > 30
        or abs(age - battery[1]) > 5
        or {"grid_import_kw", "grid_export_kw", "battery_power_kw"}
        & set(getattr(snapshot, "stale_fields", ()) or ())
    ):
        return False
    signed = battery[0] if positive_is_discharge else -battery[0]
    return bool(
        signed < -0.25 and 0 <= grid + signed <= limit - EV_CHEAP_GRID_IMPORT_RESERVE_KW
    )


def physical_source_age(snapshot: Any, field: str) -> float | None:
    """Actual source report or a separately bounded native poll observation."""
    ages = getattr(snapshot, "source_age_seconds", None)
    raw = _finite_number(ages.get(field)) if isinstance(ages, dict) else None
    native = native_poll_observation(snapshot, field)
    if native is not None:
        return min(raw, native[1]) if raw is not None and raw >= 0 else native[1]
    return raw


def observed_battery_power(
    snapshot: Any, *, max_age_seconds: float = 90.0
) -> tuple[float, float] | None:
    """Return direct power evidence or a matching fresh native V/I pair.

    The second element is the oldest actual report contributing to this
    observation, not a replacement invbatpower timestamp. The provider checks
    same-device/config-entry provenance and unit identity before publishing
    the pair. A sibling heartbeat alone is insufficient for this calculation.
    """
    stale = set(getattr(snapshot, "stale_fields", ()) or ())
    ages = getattr(snapshot, "source_age_seconds", None)
    if "battery_power_kw" in stale or not isinstance(ages, dict):
        return None
    power = _finite_number(getattr(snapshot, "battery_power_kw", None))
    raw_age = _finite_number(ages.get("battery_power_kw"))
    if power is None:
        return None
    native = native_poll_observation(snapshot, "battery_power_kw")
    if (
        native is not None
        and native[1] <= max_age_seconds
        and (raw_age is None or raw_age < 0.0 or native[1] < raw_age)
    ):
        return native
    if raw_age is None or raw_age < 0.0:
        return None
    if raw_age <= max_age_seconds:
        return power, raw_age
    pair = getattr(snapshot, "battery_power_corroboration", None)
    if not isinstance(pair, dict):
        return None
    component = _finite_number(pair.get("component_power_kw"))
    voltage_age = _finite_number(pair.get("voltage_report_age_seconds"))
    current_age = _finite_number(pair.get("current_report_age_seconds"))
    if (
        component is None
        or voltage_age is None
        or current_age is None
        or not 0.0 <= voltage_age <= max_age_seconds
        or not 0.0 <= current_age <= max_age_seconds
        or abs(voltage_age - current_age) > 30.0
        or abs(component - power) > max(0.1, abs(power) * 0.05)
        or component * power < 0.0
    ):
        return None
    return component, max(voltage_age, current_age)


def bounded_reward_charge_kw(
    site_charge_kw: float,
    physical_headroom_kwh: float,
    reward_remaining_kwh: float,
    reserved_home_and_ev_kwh: float,
) -> float:
    """Use the cheap-period ceiling until the next conservative energy guard.

    A reward hour is a kWh budget, not an instruction to spread battery
    charging evenly over every remaining minute. Retain 0.25 kWh of meter
    margin, the non-charge reserve, and at least three minutes of physical
    headroom. No credit for future discharge or optimistic battery efficiency.
    """
    values = (
        site_charge_kw,
        physical_headroom_kwh,
        reward_remaining_kwh,
        reserved_home_and_ev_kwh,
    )
    if any(not isfinite(value) or value < 0.0 for value in values):
        return 0.0
    guard_hours = 0.05
    return min(
        site_charge_kw,
        physical_headroom_kwh / guard_hours,
        max(reward_remaining_kwh - reserved_home_and_ev_kwh - 0.25, 0.0) / guard_hours,
    )


def prospective_ev_site_import_kw(
    snapshot: Any,
    *,
    battery_charge_target_kw: float,
    maximum_ev_kw: float,
    projected_home_kw: float,
) -> float | None:
    """Conservative bound before starting or continuing a discretionary EV boost.

    The current CT already includes current EV and battery import. Test
    incremental EV demand against CT independently of the projected load
    sum. Subtract existing EV from house load only if its membership has
    been independently established. No optimistic credit for future solar
    generation, and no inferred charging power from a stale report.
    """
    stale = set(getattr(snapshot, "stale_fields", ()) or ())
    if {"house_load_kw", "grid_import_kw", "ev_power_kw"} & stale:
        return None
    house = _finite_number(getattr(snapshot, "house_load_kw", None))
    grid = _finite_number(getattr(snapshot, "grid_import_kw", None))
    ev = _finite_number(getattr(snapshot, "ev_power_kw", None))
    ev_age = _finite_number(getattr(snapshot, "ev_power_age_seconds", None))
    house_age = physical_source_age(snapshot, "house_load_kw")
    grid_age = physical_source_age(snapshot, "grid_import_kw")
    battery = observed_battery_power(snapshot, max_age_seconds=30.0)
    values = (
        house,
        grid,
        ev,
        battery_charge_target_kw,
        maximum_ev_kw,
        projected_home_kw,
    )
    if (
        any(v is None or not isfinite(v) or v < 0.0 for v in values)
        or any(a is None or not 0 <= a <= 30.0 for a in (house_age, grid_age, ev_age))
        or battery is None
        or battery[0] > 0.15
    ):
        return None
    if (
        max(house_age, grid_age, ev_age, battery[1])
        - min(house_age, grid_age, ev_age, battery[1])
        > 15.0
    ):
        return None
    if getattr(snapshot, "ev_load_in_house_load", None) is True:
        if ev > house + 0.05:
            return None
        house = max(house - ev, 0.0)
    ev_max = max(maximum_ev_kw, ev)
    charge = max(battery_charge_target_kw, -battery[0], 0.0)
    return (
        max(
            grid + max(ev_max - ev, 0.0),
            max(house, projected_home_kw) + charge + ev_max,
        )
        + EV_CHEAP_GRID_IMPORT_RESERVE_KW
    )
