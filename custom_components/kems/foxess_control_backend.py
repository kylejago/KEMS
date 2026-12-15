"""Bounded FoxESS control backend with staged paid-export commissioning.

The proven no-paid-export Self Use / confirmed-cheap Force Charge / MinSOC path
is retained unchanged.  Alpha9.82 additionally permits explicitly selected paid
export through Force Discharge only after the KEMS export ceiling is written and
verified, with a 1 kW first-export stage proving physical battery/grid direction
before the optimiser may request the full bounded target.

Import Power Limit is never written.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import ceil, isfinite
from typing import Any

from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration

from .commissioning_restart_proof import restart_household_ev_unplugged
from .const import (
    CONF_OHME_IDLE_HOUSE_BRIDGE_ENABLED,
    DOMAIN,
    STORAGE_NAMESPACE,
)
from .foxess_command_shadow import build_foxess_command_shadow_snapshot
from .foxess_modbus_contract import (
    FOXESS_MODBUS_REVIEWED_VERSION,
    FOXESS_MODBUS_REVIEWED_VERSIONS,
    foxess_modbus_version_is_reviewed,
)
from .kems_core.cheap_grid_policy import (
    measured_charge_shedding_candidate,
    native_min_soc_readback_verified,
    native_poll_observation,
    regular_cheap_window_expired,
)
from .kems_core.control_write_authority import (
    FoxESSControlDecision,
    assess_foxess_control_write_authority,
    repair_contaminated_min_soc_baseline,
    resolve_live_min_soc_on_grid,
    should_freeze_owned_ev_hold,
)
from .kems_core.foxess_ac_balance import paid_export_stage_ct_conflict
from .kems_core.grid_transfer_guard import (
    native_grid_recovery_verified,
    physical_grid_dispatch_blocked,
)
from .kems_core.paid_export_delivery import advance_no_delivery_watchdog
from .kems_core.paid_idle_protection import (
    bounded_paid_idle_protection_floor,
    retain_paid_idle_protection_floor,
)
from .ohme_idle_household_bridge import (
    OhmeIdleHouseholdBridge,
    household_bridge_eligible,
)
from .product_types import EXPORT_TARIFF_TYPE_AGILE, export_tariff_type_from_options

_STORAGE_VERSION = 1
_PAID_EXPORT_STAGE_KW = 1.0
# Allow a bounded Self Use CT fluctuation only for retaining existing local
# mode/floor without granting any export or new hardware write authority.
_HOUSEHOLD_ROLLBACK_EXPORT_TOLERANCE_KW = 0.15
_PAID_EXPORT_PROOF_PROTOCOL = 3
_PAID_EXPORT_PROOF_SAMPLES = 2
_PAID_EXPORT_FAILURE_SAMPLES = 3
_PAID_EXPORT_GOOD_SAMPLE_WINDOW_SECONDS = 180
_PAID_EXPORT_MAX_SOLAR_KW = 0.5
_PAID_EXPORT_MIN_GRID_EXPORT_KW = 0.2
_PAID_EXPORT_MIN_BATTERY_DISCHARGE_KW = 0.25
_LOCAL_WORK_MODES = {"Self Use", "Feed-in First", "Back-up"}
_REMOTE_WORK_MODES = {"Force Charge", "Force Discharge"}


def _number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fresh_connected_idle_household(
    snapshot: Any,
    status: Any,
    live_power: Any,
    *,
    ev_connected: bool | None,
    now: datetime,
) -> bool:
    """Qualify a connected idle EV for the ordinary 10% household floor.

    Plugged in is not a charging session. Require recent explicit status and
    matching zero power, rather than treating unknown or a planned slot as
    proof. This permits only local Self Use; it is not export, tariff or EV
    resume authority. Measured charging still uses the existing EV hold.
    """
    reported = getattr(status, "last_reported", None)
    captured = getattr(snapshot, "timestamp", None)
    power = _number(snapshot.ev_power_kw)
    age = _number(snapshot.ev_power_age_seconds)
    live_reported = getattr(live_power, "last_reported", None)
    live_kw = _number(live_power.state if live_power is not None else None)
    unit = (
        str(
            (getattr(live_power, "attributes", {}) or {}).get("unit_of_measurement", "")
        )
        .strip()
        .casefold()
    )
    if unit in {"w", "watt", "watts"} and live_kw is not None:
        live_kw /= 1000.0
    if not (
        status is not None
        and str(status.state).strip().lower()
        in {"plugged_in", "plugged in", "finished", "completed"}
        and ev_connected is True
        and snapshot.ev_connected is True
        and snapshot.ev_charging is False
        and power is not None
        and 0.0 <= power <= 0.05
        and unit in {"w", "watt", "watts", "kw", "kilowatt", "kilowatts"}
        and live_kw is not None
        and 0.0 <= live_kw <= 0.05
        and isinstance(live_reported, datetime)
        and live_reported.utcoffset() is not None
        and age is not None
        and isfinite(age)
        and age >= 0.0
        and "ev_power_kw" not in snapshot.stale_fields
        and isinstance(reported, datetime)
        and reported.utcoffset() is not None
        and isinstance(captured, datetime)
        and captured.utcoffset() is not None
    ):
        return False
    elapsed = (now - captured).total_seconds()
    return bool(
        0.0 <= (now - reported).total_seconds() <= 60.0
        and 0.0 <= (now - live_reported).total_seconds() <= 60.0
        and 0.0 <= elapsed <= 60.0
        and age + elapsed <= 60.0
    )


def _cheap_ev_restart_protective_floor(
    *,
    cheap_period_confirmed: bool,
    ev_connected: bool | None,
    observed_ev_connected: bool | None,
    battery_soc: object,
    action: str,
    commands_permitted: bool,
    active_session: bool,
) -> float | None:
    """Pre-arm FoxESS before an idle connected EV can resume on cheap power.

    A confirmed cheap/Intelligent slot can contain pauses between charger
    bursts. Releasing Force Charge into unprotected Self Use at those pauses
    lets an asynchronous Ohme restart briefly discharge the home battery.
    Guard only this confirmed cheap-period, connected-EV transition; do not
    affect expensive-period household Self Use, the 15% paid-export stop, or
    the independent 10% household floor.
    """
    soc = _number(battery_soc)
    if (
        not cheap_period_confirmed
        or not commands_permitted
        or action != "self_use"
        or ev_connected is not True
        or observed_ev_connected is not True
        or active_session
        or soc is None
        or not isfinite(soc)
        or not 0.0 <= soc <= 100.0
    ):
        return None
    # Leave a one-percent-point guard against sensor quantisation while never
    # requesting an invalid MinSOC above 100%.
    return float(min(100, ceil(soc + 1.0)))


def _paid_export_physical_observed_at(snapshot: Any) -> datetime | None:
    """Timestamp the *oldest* of the two required physical sensor reports.

    Reusing an unchanged battery/grid reading during successive KEMS scans
    must not count as two independent direction proofs. When the collector
    publishes per-source age, both meter reports must advance after the
    previous successful sample.
    """
    captured = getattr(snapshot, "timestamp", None)
    if not isinstance(captured, datetime) or captured.tzinfo is None:
        return None
    ages = getattr(snapshot, "source_age_seconds", None)
    if not isinstance(ages, dict):
        return captured
    readings = tuple(
        _number(ages.get(k)) for k in ("battery_power_kw", "grid_export_kw")
    )
    if any(age is None or not isfinite(age) or age < 0 for age in readings):
        return None
    return captured - timedelta(seconds=max(readings))


def _paid_export_native_stage_sample(
    snapshot: Any,
    *,
    stage_applied_at: datetime | None,
    previous_sample_upper_at: datetime | None,
    positive_is_discharge: bool,
) -> tuple[datetime, datetime] | None:
    """Accept only a complete, separate, post-command native acquisition.

    The provider validates the reviewed KH_133 poll, device and HA agreement.
    Its oldest possible acquisition must follow the stage acknowledgement and
    the preceding sample's upper time bound. No saved proof is replayed.
    """
    if not isinstance(stage_applied_at, datetime) or stage_applied_at.tzinfo is None:
        return None
    fields = (
        "battery_power_kw",
        "grid_export_kw",
        "grid_import_kw",
        "house_load_kw",
        "solar_power_kw",
    )
    observations = [native_poll_observation(snapshot, field) for field in fields]
    if any(item is None for item in observations):
        return None
    battery, exported, imported, house, solar = [item[0] for item in observations]
    if not positive_is_discharge:
        battery = -battery
    if (
        battery < _PAID_EXPORT_MIN_BATTERY_DISCHARGE_KW
        or exported < _PAID_EXPORT_MIN_GRID_EXPORT_KW
        or not 0 <= imported <= 0.05
        or min(house, solar) < 0
    ):
        return None
    captured = snapshot.timestamp
    age = observations[0][1]
    oldest = captured - timedelta(seconds=age)
    completed = datetime.fromisoformat(snapshot.native_poll_evidence["completed_at"])
    if oldest <= stage_applied_at or (
        previous_sample_upper_at is not None and oldest <= previous_sample_upper_at
    ):
        return None
    return oldest, completed


def _paid_export_qualification_record(
    entities: dict[str, Any], config: Any, verified_at: datetime
) -> dict[str, Any] | None:
    """Audit prior command-binding qualification; never restore live authority."""
    bindings = {}
    for key in (
        "work_mode",
        "force_discharge_power",
        "export_power_limit",
        "min_soc_on_grid",
    ):
        item = entities.get(key)
        if not isinstance(item, dict) or item.get("status") != "PASS":
            return None
        if not all(
            isinstance(item.get(field), str) and item[field]
            for field in ("device_id", "unique_id", "entity_id")
        ):
            return None
        bindings[key] = {
            field: item.get(field)
            for field in ("device_id", "unique_id", "entity_id", "readback_entity_id")
        }
    if len({item["device_id"] for item in bindings.values()}) != 1:
        return None
    limit = _number(getattr(config, "export_limit_kw", None))
    if limit is None or not isfinite(limit) or limit <= 0:
        return None
    return {
        "verified_at": verified_at.isoformat(),
        "command_bindings": bindings,
        "export_limit_kw": limit,
        "battery_positive_is_discharge": bool(
            getattr(config, "battery_power_positive_is_discharge", True)
        ),
        "proof_protocol": _PAID_EXPORT_PROOF_PROTOCOL,
        "historical_only": True,
    }


def _paid_export_no_delivery_observed_at(snapshot: Any) -> datetime | None:
    """Prove household import with absent battery delivery, not net-export lag."""
    captured = getattr(snapshot, "timestamp", None)
    ages = getattr(snapshot, "source_age_seconds", None)
    if (
        not isinstance(captured, datetime)
        or captured.tzinfo is None
        or not isinstance(ages, dict)
        or getattr(snapshot, "stale_fields", ())
    ):
        return None
    keys = ("battery_power_kw", "grid_import_kw", "house_load_kw")
    readings = [_number(ages.get(key)) for key in keys]
    if any(age is None or not isfinite(age) or not 0 <= age <= 60 for age in readings):
        return None
    if max(readings) - min(readings) > 15.0:
        return None
    battery, grid, house, solar, export = (
        _number(getattr(snapshot, key, None))
        for key in (*keys, "solar_power_kw", "grid_export_kw")
    )
    if any(
        value is None or not isfinite(value)
        for value in (battery, grid, house, solar, export)
    ):
        return None
    # Absolute near-zero power is independent of the configured sign.
    if not (
        abs(battery) <= 0.05
        and 0 <= solar <= 0.05
        and 0 <= export <= 0.05
        and house >= 0.3
        and grid >= 0.3
        and abs(grid - house) <= 0.15
    ):
        return None
    return captured - timedelta(seconds=max(readings))


def _bounded_paid_export_discharge_setpoint(
    *,
    requested_grid_export_kw: object,
    planned_total_discharge_kw: object,
    observed_house_load_kw: object,
    observed_solar_kw: object,
    max_discharge_kw: object,
    inverter_limit_kw: object,
    effective_export_limit_kw: object,
    staging: bool,
) -> float | None:
    """Translate bounded battery-export demand into FoxESS *AC-interface* power.

    FoxESS Modbus Force Discharge Power limits AC output, *not* battery
    discharge. Solar generation also contributes to that output: commanding
    1 kW AC with 3 kW PV can charge the battery instead of discharging it.

    Preserve the independent physical battery-discharge plan, inverter and
    battery limits, and the metered net grid-export ceiling. The unproven
    stage limits the incremental battery contribution to 1 kW after any
    solar deficit serving the house; solar export may add to total grid
    export, but the DNO limit still bounds the complete AC setpoint.
    """
    values = (
        requested_grid_export_kw,
        planned_total_discharge_kw,
        observed_house_load_kw,
        observed_solar_kw,
        max_discharge_kw,
        inverter_limit_kw,
        effective_export_limit_kw,
    )
    converted = tuple(_number(value) for value in values)
    if any(value is None or not isfinite(value) or value < 0.0 for value in converted):
        return None
    (
        requested,
        planned_total,
        house_load,
        solar,
        battery_limit,
        inverter_limit,
        export_limit,
    ) = converted
    if requested + 1e-6 < _PAID_EXPORT_MIN_GRID_EXPORT_KW:
        return None

    home_from_battery = max(house_load - solar, 0.0)
    incremental_battery_export = min(
        requested,
        _PAID_EXPORT_STAGE_KW if staging else requested,
    )
    battery_discharge = min(
        planned_total,
        battery_limit,
        inverter_limit - solar,
        house_load + export_limit - solar,
        home_from_battery + incremental_battery_export,
    )
    minimum_battery = max(
        _PAID_EXPORT_MIN_BATTERY_DISCHARGE_KW,
        home_from_battery + _PAID_EXPORT_MIN_GRID_EXPORT_KW,
    )
    if battery_discharge + 1e-6 < minimum_battery:
        return None
    ac_output = solar + battery_discharge
    if ac_output + 1e-6 < house_load + _PAID_EXPORT_MIN_GRID_EXPORT_KW:
        return None
    return round(ac_output, 3)


def _subthreshold_paid_export_household_plan(
    control: Any,
    snapshot: Any,
    decision: FoxESSControlDecision,
    *,
    ordinary_paid_period: bool,
    ev_connected: bool | None,
    ev_status: str,
    minimum_min_soc: float | None,
    high_rollback_floor_recovery: bool = False,
    insufficient_ac_headroom: bool = False,
    verified_no_delivery: bool = False,
) -> Any:
    """Convert a valid tiny paid export to household-only, not a release.

    A separate verified no-delivery latch may select local household use.
    This is not permission to recover from missing telemetry or a proof lockout.
    The existing Self Use/floor readback path must still succeed before claiming
    applied control.
    """
    target = _number(control.desired_battery_export_power_kw)
    bounded = _number(decision.force_discharge_power_kw)
    power = _number(snapshot.ev_power_kw)
    age = _number(snapshot.ev_power_age_seconds)
    disconnected = bool(
        ev_connected is False
        and snapshot.ev_connected is False
        and ev_status in {"unplugged", "disconnected"}
    )
    connected_recovery = bool(
        high_rollback_floor_recovery
        and ev_connected is True
        and snapshot.ev_connected is True
        and ev_status in {"plugged_in", "paused", "finished", "completed"}
    )
    if not (
        ordinary_paid_period
        and decision.commands_permitted
        and decision.action == "force_discharge"
        and target is not None
        and isfinite(target)
        and target > 0.001
        and bounded is not None
        and isfinite(bounded)
        and bounded > 0.0
        and (
            (
                target < _PAID_EXPORT_MIN_GRID_EXPORT_KW
                and bounded < _PAID_EXPORT_MIN_GRID_EXPORT_KW
            )
            or (connected_recovery and insufficient_ac_headroom)
            or verified_no_delivery
        )
        and control.data_fresh
        and control.plan_safe
        and control.grid_available
        and not control.island_mode_active
        and not control.eps_critical
        and not control.site_import_limit_exceeded
        and control.ev_grid_guard_status == "inactive"
        and snapshot.off_peak is False
        and not snapshot.saving_session_active
        and not snapshot.stale_fields
        and not snapshot.tariff_stale_fields
        and not physical_grid_dispatch_blocked(snapshot)
        and (disconnected or connected_recovery)
        and snapshot.ev_charging is False
        and power is not None
        and abs(power) <= 0.05
        and age is not None
        and 0 <= age <= 90
        and minimum_min_soc is not None
        and 0 <= minimum_min_soc <= 10.05
    ):
        return control
    # No deliberate export or charge. The independent 10% household floor
    # is applied only after the existing Self Use mode verification.
    return replace(
        control,
        desired_work_mode="Self Use",
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=control.desired_battery_to_home_power_kw,
        desired_grid_export_allowed=False,
        desired_charge_power_kw=0.0,
        desired_ev_charging_allowed=False,
        # Connected idle is NOT isolation. The existing verified pause
        # bridge must prove isolation before the 10% floor is authorised.
        desired_min_soc_percent=15.0 if connected_recovery else 10.0,
    )


def _commissioning_restore_readback_matches(
    entities: dict[str, Any],
    *,
    work_mode: str | None,
    min_soc_on_grid: float | None,
    force_discharge_power_kw: float | None,
    export_power_limit_w: float | None,
) -> bool:
    """Require the *pre-write* FoxESS binding snapshot to match the true baseline.

    Command acceptance and optimistic HA state changes are not proof that a
    physical restoration finished. In particular, MinSOC and export-limit
    must be corroborated by their dedicated FoxESS sensor readbacks before
    the manual export test may relinquish ownership.
    """
    expected = (
        ("work_mode", work_mode, None, None),
        ("min_soc_on_grid", min_soc_on_grid, 0.05, "sensor_readback"),
        ("force_discharge_power", force_discharge_power_kw, 0.05, None),
        ("export_power_limit", export_power_limit_w, 1.0, "sensor_readback"),
    )
    for key, target, tolerance, required_source in expected:
        if target is None:
            return False
        binding = entities.get(key)
        if not isinstance(binding, dict) or binding.get("status") != "PASS":
            return False
        if required_source and binding.get("observation_source") != required_source:
            return False
        observed = binding.get("normalised_observation")
        if tolerance is None:
            if observed != target:
                return False
        elif (value := _number(observed)) is None or abs(value - target) > tolerance:
            return False
    return True


def _paid_agile_contaminated_baseline_verified(
    entities: dict[str, Any],
    *,
    original_mode: str | None,
    original_min_soc: float | None,
    original_discharge_power: float | None,
    original_export_limit_w: float | None,
    last_action: str | None,
    minimum_min_soc: float | None,
    normal_export_reserve: float | None,
    ev_connected: bool | None,
    ev_charging: bool | None,
    ev_power_kw: float | None,
) -> bool:
    """Identify only the KH7 baseline accidentally recaptured on 13 October.

    This is not a generic baseline inference. The already proven local Self
    Use / 10% hardware floor is recovered only if every stored/read-back
    signature of the aborted commissioning session matches. No FoxESS write
    and no No Paid Export behaviour are changed by this predicate.
    """
    if (
        original_mode != "Feed-in First"
        or original_min_soc is None
        or abs(original_min_soc - 15.0) > 0.05
        or last_action != "self_use"
        or minimum_min_soc is None
        or abs(minimum_min_soc - 10.0) > 0.05
        or normal_export_reserve is None
        or abs(normal_export_reserve - 15.0) > 0.05
        or ev_connected is not False
        or ev_charging is not False
        or ev_power_kw is None
        or not 0.0 <= ev_power_kw <= 0.1
    ):
        return False
    expected = {
        "work_mode": ("Self Use", None, None),
        "min_soc_on_grid": (15.0, 0.05, "sensor_readback"),
        "force_discharge_power": (original_discharge_power, 0.05, None),
        "export_power_limit": (original_export_limit_w, 1.0, "sensor_readback"),
    }
    if (
        original_discharge_power is None
        or original_export_limit_w is None
        or abs(original_discharge_power - 0.666) > 0.05
        or abs(original_export_limit_w - 6400.0) > 1.0
    ):
        return False
    selected_devices: set[str] = set()
    for key, (value, tolerance, source) in expected.items():
        item = entities.get(key)
        if not isinstance(item, dict) or item.get("status") != "PASS":
            return False
        device = item.get("device_id")
        if not isinstance(device, str) or not device:
            return False
        selected_devices.add(device)
        if source is not None and item.get("observation_source") != source:
            return False
        observed = item.get("normalised_observation")
        if tolerance is None:
            if observed != value:
                return False
        elif (numeric := _number(observed)) is None or abs(numeric - value) > tolerance:
            return False
    return len(selected_devices) == 1


def _paid_agile_owned_stage_baseline_verified(
    entities: dict[str, Any],
    *,
    original_mode: str | None,
    original_min_soc: float | None,
    original_discharge_power: float | None,
    original_export_limit_w: float | None,
    last_action: str | None,
    minimum_min_soc: float | None,
    normal_export_reserve: float | None,
    ev_connected: bool | None,
    ev_charging: bool | None,
    ev_power_kw: float | None,
) -> bool:
    """Match only the separate 13 November KEMS-owned staged-export signature.

    A previous Feed-in First/15%/1 kW/7 kW snapshot can be captured while
    KEMS is already controlling the KH7. Recovery is *metadata only* and
    accepts the current independently checked Self Use/10%/7 kW rollback
    state. Missing or contradictory proof must leave paid Agile blocked.
    This predicate does not itself grant export/write authority.
    """
    originals = (
        original_min_soc,
        original_discharge_power,
        original_export_limit_w,
        minimum_min_soc,
        normal_export_reserve,
        ev_power_kw,
    )
    if any(value is None or not isfinite(value) for value in originals):
        return False
    if (
        original_mode != "Feed-in First"
        or abs(original_min_soc - 15.0) > 0.05
        or abs(original_discharge_power - 0.997) > 0.01
        or abs(original_export_limit_w - 7000.0) > 1.0
        or last_action != "self_use"
        or abs(minimum_min_soc - 10.0) > 0.05
        or abs(normal_export_reserve - 15.0) > 0.05
        or ev_connected is not False
        or ev_charging is not False
        or not 0.0 <= ev_power_kw <= 0.1
    ):
        return False

    expected = {
        "work_mode": ("Self Use", None, "command_entity"),
        "min_soc_on_grid": (10.0, 0.05, "sensor_readback"),
        "force_discharge_power": (
            original_discharge_power,
            0.01,
            "command_entity",
        ),
        "export_power_limit": (7000.0, 1.0, "sensor_readback"),
    }
    devices: set[str] = set()
    for key, (value, tolerance, required_source) in expected.items():
        item = entities.get(key)
        if not isinstance(item, dict) or item.get("status") != "PASS":
            return False
        device = item.get("device_id")
        if not isinstance(device, str) or not device:
            return False
        devices.add(device)
        if item.get("observation_source") != required_source:
            return False
        observed = item.get("normalised_observation")
        if tolerance is None:
            if observed != value:
                return False
        else:
            number = _number(observed)
            if (
                number is None
                or not isfinite(number)
                or abs(number - value) > tolerance
            ):
                return False
    return len(devices) == 1


def _paid_agile_verified_owned_baseline_recovery(
    entities: dict[str, Any],
    **evidence: Any,
) -> bool:
    """Only the two separately corroborated historical signatures may repair."""
    return _paid_agile_contaminated_baseline_verified(
        entities, **evidence
    ) or _paid_agile_owned_stage_baseline_verified(entities, **evidence)


def _idle_pending_restore_safe(
    *,
    pending: bool,
    owned: bool,
    last_action: str | None,
    commands_permitted: bool,
    decision_action: str,
    requested_export_kw: float | None,
    cheap_period_confirmed: bool,
    commissioning_export_test: bool,
    ev_hold_active: bool,
    happy_hour_active: bool,
    power_down_active: bool,
    active_policy_handoff: bool = False,
) -> bool:
    """Retry persisted FoxESS rollback only in a genuine idle Self Use window.

    Never interrupt Force Charge, Force Discharge, confirmed-cheap charging,
    EV protection or a booked reward/Power Down control action. A pending
    restore can otherwise remain latched forever after normal control resumes.
    Actual release still requires the existing distinct physical readback scan.
    """
    export = _number(requested_export_kw)
    return bool(
        pending
        and owned
        and last_action == "self_use"
        and commands_permitted
        and decision_action == "self_use"
        and export is not None
        and export <= 0.001
        and not cheap_period_confirmed
        and not commissioning_export_test
        and not ev_hold_active
        and not happy_hour_active
        and not power_down_active
        and not active_policy_handoff
    )


class FoxESSControlBackend:
    """Own only the reviewed non-Agile FoxESS command surface."""

    def __init__(self, hass: Any, entry: Any) -> None:
        self._hass = hass
        self._entry = entry
        self._store = Store(
            hass,
            _STORAGE_VERSION,
            f"{DOMAIN}.{entry.entry_id}.{STORAGE_NAMESPACE}.foxess_control",
        )
        self._owned = False
        self._previous_work_mode: str | None = None
        self._previous_min_soc_on_grid: float | None = None
        self._previous_force_discharge_power_kw: float | None = None
        self._previous_export_power_limit_w: float | None = None
        self._commissioning_restore_pending = False
        self._paid_activation_baseline_repair_at: str | None = None
        self._operational_rollback_verified_at: str | None = None
        # Historical evidence survives ownership changes but grants no authority.
        self._operational_rollback_last_qualified_at: str | None = None
        self._operational_rollback_rejection_reason = "not_evaluated"
        self._paid_export_live_proven = False
        self._paid_export_stage_samples = 0
        # Never persisted: good-stage samples must be observed again after a
        # restart, in the same physical Force Discharge session.
        self._paid_export_first_sample_at: datetime | None = None
        self._paid_export_last_physical_at: datetime | None = None
        self._paid_export_stage_applied_at: datetime | None = None
        self._paid_export_sample_upper_at: datetime | None = None
        self._paid_export_sample_basis = "not_observed"
        self._paid_export_last_qualification: dict[str, Any] | None = None
        self._paid_export_stage_failures = 0
        self._paid_export_stage_blocked = False
        self._paid_export_no_delivery_blocked = False
        self._paid_export_no_delivery_first_at: datetime | None = None
        self._paid_export_delivery_session_started_at: datetime | None = None
        self._paid_export_stage_reason: str | None = None
        self._last_applied_action: str | None = None
        self._last_verified_min_soc_on_grid: float | None = None
        self._last_verified_min_soc_at: str | None = None
        self._last_write_at: str | None = None
        self._last_write_result = "Never commanded"
        # A failed household-only readback is retried at most every 120 seconds.
        self._household_floor_retry_at: datetime | None = None
        self._household_floor_status = "not_requested"
        self._status: dict[str, Any] = {}
        self._ohme_idle_bridge = OhmeIdleHouseholdBridge(hass, entry)

    @property
    def status(self) -> dict[str, Any]:
        return dict(self._status)

    @property
    def ohme_pause_owned(self) -> bool:
        return self._ohme_idle_bridge.owned

    @property
    def ohme_outage_pause_owned(self) -> bool:
        return self._ohme_idle_bridge.outage_owned

    async def async_ohme_outage_pause(
        self,
        *,
        snapshot: Any,
        entities: Any,
        happy_hour_previous_mode: str | None,
    ) -> None:
        await self._ohme_idle_bridge.async_outage_pause(
            snapshot=snapshot,
            ev_status_entity=entities.ev_status,
            ev_power_entity=entities.ev_power_kw,
            happy_hour_previous_mode=happy_hour_previous_mode,
            resume_window_open=(
                snapshot.cheap_period_confirmed
                and not regular_cheap_window_expired(snapshot, now=datetime.now(UTC))
                and native_grid_recovery_verified(snapshot, now=datetime.now(UTC))
            ),
        )

    async def async_setup(self) -> None:
        # Existing isolated backend tests supply a partial mock, not __init__.
        bridge = getattr(self, "_ohme_idle_bridge", None)
        if bridge is not None:
            await bridge.async_setup()
        data = await self._store.async_load()
        if isinstance(data, dict):
            self._owned = bool(data.get("owned"))
            # Preserve an interrupted restore across restart. A restart
            # never upgrades optimistic readback into physical verification.
            self._commissioning_restore_pending = bool(
                self._owned and data.get("commissioning_restore_pending") is True
            )
            operational_rollback = data.get("operational_rollback")
            qualified_at = (
                operational_rollback.get("verified_at")
                if isinstance(operational_rollback, dict)
                and operational_rollback.get("work_mode") == "Self Use"
                and operational_rollback.get("min_soc_on_grid") == 10.0
                else None
            )
            self._operational_rollback_verified_at = (
                qualified_at if isinstance(qualified_at, str) else None
            )
            historical_at = data.get("operational_rollback_last_qualified_at")
            self._operational_rollback_last_qualified_at = (
                historical_at
                if isinstance(historical_at, str)
                else self._operational_rollback_verified_at
            )
            previous_mode = data.get("previous_work_mode")
            self._previous_work_mode = (
                str(previous_mode) if previous_mode in _LOCAL_WORK_MODES else None
            )
            self._previous_min_soc_on_grid = _number(
                data.get("previous_min_soc_on_grid")
            )
            self._previous_force_discharge_power_kw = _number(
                data.get("previous_force_discharge_power_kw")
            )
            self._previous_export_power_limit_w = _number(
                data.get("previous_export_power_limit_w")
            )
            # Physical paid-export proof is session-scoped.  A restart must
            # re-stage at 1 kW before full Force Discharge is allowed.
            self._paid_export_live_proven = False
            historical = data.get("paid_export_last_qualification")
            self._paid_export_last_qualification = (
                dict(historical) if isinstance(historical, dict) else None
            )
            self._paid_export_stage_blocked = bool(
                data.get("paid_export_stage_blocked", False)
            )
            self._paid_export_no_delivery_blocked = bool(
                data.get("paid_export_no_delivery_blocked", False)
            )
            stage_reason = data.get("paid_export_stage_reason")
            self._paid_export_stage_reason = str(stage_reason) if stage_reason else None
            # Alpha9.107 corrects the proof's AC-interface power basis and
            # permits measured high-solar battery direction proof. Requalify
            # any previous protocol lockout once, preserving rollback state.
            # Two new physical direction samples are still mandatory.
            proof_protocol = data.get("paid_export_proof_protocol")
            legacy_paid_export_proof = proof_protocol != _PAID_EXPORT_PROOF_PROTOCOL
            if legacy_paid_export_proof:
                self._paid_export_stage_blocked = False
                self._paid_export_stage_reason = (
                    "Solar-aware AC-interface export proof upgraded; fresh "
                    "physical direction samples still required"
                )
            last_action = data.get("last_applied_action")
            self._last_applied_action = (
                str(last_action)
                if last_action in {"self_use", "force_charge", "force_discharge"}
                else None
            )
            self._last_verified_min_soc_on_grid = _number(
                data.get("last_verified_min_soc_on_grid")
            )
            verified_at = data.get("last_verified_min_soc_at")
            self._last_verified_min_soc_at = str(verified_at) if verified_at else None
            if legacy_paid_export_proof:
                await self._async_save()

    async def _async_save(self) -> None:
        await self._store.async_save(
            {
                "owned": self._owned,
                "commissioning_restore_pending": bool(
                    getattr(self, "_commissioning_restore_pending", False)
                ),
                "previous_work_mode": self._previous_work_mode,
                "previous_min_soc_on_grid": self._previous_min_soc_on_grid,
                "operational_rollback": {
                    "work_mode": "Self Use",
                    "min_soc_on_grid": 10.0,
                    "verified_at": getattr(
                        self, "_operational_rollback_verified_at", None
                    ),
                },
                "operational_rollback_last_qualified_at": getattr(
                    self, "_operational_rollback_last_qualified_at", None
                ),
                "previous_force_discharge_power_kw": (
                    self._previous_force_discharge_power_kw
                ),
                "previous_export_power_limit_w": self._previous_export_power_limit_w,
                "paid_export_proof_protocol": _PAID_EXPORT_PROOF_PROTOCOL,
                "paid_export_last_qualification": getattr(
                    self, "_paid_export_last_qualification", None
                ),
                "paid_export_stage_blocked": self._paid_export_stage_blocked,
                "paid_export_stage_reason": self._paid_export_stage_reason,
                "paid_export_no_delivery_blocked": bool(
                    getattr(self, "_paid_export_no_delivery_blocked", False)
                ),
                "last_applied_action": self._last_applied_action,
                "last_verified_min_soc_on_grid": (self._last_verified_min_soc_on_grid),
                "last_verified_min_soc_at": self._last_verified_min_soc_at,
            }
        )

    async def _foxess_version(self) -> str | None:
        try:
            integration = await async_get_integration(self._hass, "foxess_modbus")
        except Exception:
            return None
        return str(getattr(integration, "version", "") or "") or None

    @staticmethod
    def _binding_entities(shadow: dict[str, Any]) -> dict[str, Any]:
        binding = shadow.get("entity_binding")
        if not isinstance(binding, dict):
            return {}
        entities = binding.get("entities")
        return dict(entities) if isinstance(entities, dict) else {}

    @staticmethod
    def _entity_id(
        entities: dict[str, Any],
        key: str,
    ) -> str | None:
        item = entities.get(key)
        if not isinstance(item, dict) or item.get("status") != "PASS":
            return None
        entity_id = item.get("entity_id")
        return str(entity_id) if entity_id else None

    @staticmethod
    def _observation_entity_id(
        entities: dict[str, Any],
        key: str,
    ) -> str | None:
        item = entities.get(key)
        if not isinstance(item, dict) or item.get("status") != "PASS":
            return None
        observed = item.get("readback_entity_id") or item.get("entity_id")
        return str(observed) if observed else None

    @staticmethod
    def _independent_floor_readback_entity_id(
        entities: dict[str, Any],
    ) -> str | None:
        """A writable command echo cannot prove battery protection for Ohme."""
        item = entities.get("min_soc_on_grid")
        if (
            not isinstance(item, dict)
            or item.get("status") != "PASS"
            or item.get("observation_source") != "sensor_readback"
        ):
            return None
        readback = item.get("readback_entity_id")
        if (
            not isinstance(readback, str)
            or not readback.startswith("sensor.")
            or readback == item.get("entity_id")
        ):
            return None
        return readback

    async def _async_wait_number(
        self,
        entities: dict[str, Any],
        key: str,
        expected: float,
        *,
        tolerance: float,
        attempts: int = 12,
    ) -> bool:
        entity_id = self._observation_entity_id(entities, key)
        if entity_id is None:
            return False
        for _ in range(attempts):
            state = self._hass.states.get(entity_id)
            value = _number(state.state if state is not None else None)
            if value is not None and abs(value - expected) <= tolerance:
                return True
            await asyncio.sleep(0.25)
        return False

    async def _async_wait_state(
        self,
        entity_id: str,
        expected: str,
        *,
        attempts: int = 12,
    ) -> bool:
        for _ in range(attempts):
            state = self._hass.states.get(entity_id)
            if state is not None and str(state.state) == expected:
                return True
            await asyncio.sleep(0.25)
        return False

    async def _async_select(
        self,
        entity_id: str,
        option: str,
        writes: list[str],
    ) -> bool:
        state = self._hass.states.get(entity_id)
        options = tuple(
            str(item)
            for item in ((state.attributes.get("options") if state else None) or ())
        )
        if option not in options:
            self._last_write_result = f"FoxESS option unavailable: {option}"
            return False
        if state is not None and str(state.state) == option:
            return True
        try:
            async with asyncio.timeout(15):
                await self._hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": entity_id, "option": option},
                    blocking=True,
                )
        except Exception as err:
            self._last_write_result = f"FoxESS select write failed: {err}"
            return False
        writes.append(f"{entity_id}={option}")
        self._last_write_at = datetime.now(UTC).isoformat()
        return True

    async def _async_number(
        self,
        entity_id: str,
        value: float,
        writes: list[str],
        *,
        tolerance: float = 0.0005,
        force_write: bool = False,
    ) -> bool:
        state = self._hass.states.get(entity_id)
        current = _number(state.state if state is not None else None)
        # The command entity can show 10% while the independent physical
        # register sensor still reports 15%. Verified retries must not skip
        # the write solely because the command entity appears unchanged.
        if (
            not force_write
            and current is not None
            and abs(current - value) <= tolerance
        ):
            return True
        if state is not None:
            minimum = _number(state.attributes.get("min"))
            maximum = _number(state.attributes.get("max"))
            if minimum is not None and value < minimum - tolerance:
                self._last_write_result = (
                    f"FoxESS number target {value} is below {entity_id} "
                    f"minimum {minimum}"
                )
                return False
            if maximum is not None and value > maximum + tolerance:
                self._last_write_result = (
                    f"FoxESS number target {value} exceeds {entity_id} "
                    f"maximum {maximum}"
                )
                return False
        try:
            async with asyncio.timeout(15):
                await self._hass.services.async_call(
                    "number",
                    "set_value",
                    {"entity_id": entity_id, "value": value},
                    blocking=True,
                )
        except Exception as err:
            self._last_write_result = f"FoxESS number write failed: {err}"
            return False
        writes.append(f"{entity_id}={value}")
        self._last_write_at = datetime.now(UTC).isoformat()
        return True

    async def _async_take_ownership(
        self,
        entities: dict[str, Any],
    ) -> tuple[bool, str]:
        if self._owned:
            return True, "KEMS already owns the reviewed FoxESS control surface"

        work = entities.get("work_mode") or {}
        min_soc = entities.get("min_soc_on_grid") or {}
        force_discharge = entities.get("force_discharge_power") or {}
        export_limit = entities.get("export_power_limit") or {}
        work_mode = work.get("normalised_observation")
        min_soc_value = _number(min_soc.get("normalised_observation"))
        force_discharge_value = _number(force_discharge.get("normalised_observation"))
        export_limit_value = _number(export_limit.get("normalised_observation"))

        if work_mode in _REMOTE_WORK_MODES:
            return (
                False,
                "FoxESS remote control is already active outside KEMS ownership",
            )
        if work_mode not in _LOCAL_WORK_MODES:
            return False, f"Cannot preserve pre-KEMS FoxESS work mode: {work_mode!r}"
        if min_soc_value is None:
            return False, "Cannot preserve pre-KEMS Min SoC-on-grid readback"

        self._commissioning_restore_pending = False
        self._operational_rollback_verified_at = None
        self._previous_work_mode = str(work_mode)
        self._previous_min_soc_on_grid = min_soc_value
        self._previous_force_discharge_power_kw = force_discharge_value
        self._previous_export_power_limit_w = export_limit_value
        self._last_verified_min_soc_on_grid = None
        self._last_verified_min_soc_at = None
        self._owned = True
        await self._async_save()
        return True, "KEMS ownership captured with restorable local settings"

    async def _async_complete_paid_export_baseline(
        self,
        entities: dict[str, Any],
    ) -> tuple[bool, str]:
        """Capture paid-export settings for owners created before Alpha9.82."""
        if not self._owned:
            return False, "KEMS does not own FoxESS"
        if (
            self._previous_force_discharge_power_kw is not None
            and self._previous_export_power_limit_w is not None
        ):
            return True, "Paid-export restore baseline is already complete"

        work = entities.get("work_mode") or {}
        work_mode = work.get("normalised_observation")
        if work_mode in _REMOTE_WORK_MODES:
            return False, (
                "Cannot capture paid-export baseline while FoxESS remote control "
                f"is already active: {work_mode!r}"
            )
        force_discharge = entities.get("force_discharge_power") or {}
        export_limit = entities.get("export_power_limit") or {}
        force_value = _number(force_discharge.get("normalised_observation"))
        export_value = _number(export_limit.get("normalised_observation"))
        if force_value is None or export_value is None:
            return (
                False,
                "Paid-export Force Discharge/export-limit readback unavailable",
            )

        self._previous_force_discharge_power_kw = force_value
        self._previous_export_power_limit_w = export_value
        await self._async_save()
        return True, "Paid-export restore baseline captured"

    async def _async_restore_paid_export_settings(
        self,
        entities: dict[str, Any],
        writes: list[str],
    ) -> bool:
        """Restore settings changed only by the paid-export path."""
        ok = True
        force_entity = self._entity_id(entities, "force_discharge_power")
        export_entity = self._entity_id(entities, "export_power_limit")
        if self._previous_force_discharge_power_kw is not None:
            if force_entity is None:
                ok = False
            else:
                ok = bool(
                    await self._async_number(
                        force_entity,
                        self._previous_force_discharge_power_kw,
                        writes,
                        tolerance=0.05,
                    )
                    and await self._async_wait_number(
                        entities,
                        "force_discharge_power",
                        self._previous_force_discharge_power_kw,
                        tolerance=0.05,
                    )
                    and ok
                )
        if self._previous_export_power_limit_w is not None:
            if export_entity is None:
                ok = False
            else:
                ok = bool(
                    await self._async_number(
                        export_entity,
                        self._previous_export_power_limit_w,
                        writes,
                        tolerance=1.0,
                    )
                    and await self._async_wait_number(
                        entities,
                        "export_power_limit",
                        self._previous_export_power_limit_w,
                        tolerance=1.0,
                    )
                    and ok
                )
        return ok

    async def _async_observe_paid_export_stage(
        self,
        *,
        snapshot: Any,
        entities: dict[str, Any],
        config: Any,
    ) -> None:
        """Promote the 1 kW first-export stage only after physical direction proof."""
        if self._last_applied_action != "force_discharge":
            self._paid_export_stage_applied_at = None
            # A Self Use, charge, release or restore breaks the physical proof
            # session. Never carry a good sample into a later Force Discharge.
            self._paid_export_stage_samples = 0
            self._paid_export_first_sample_at = None
            self._paid_export_last_physical_at = None
            return
        if self._paid_export_live_proven or self._paid_export_stage_blocked:
            return

        work = entities.get("work_mode") or {}
        mode = str(work.get("normalised_observation") or "")
        if mode != "Force Discharge":
            self._paid_export_stage_applied_at = None
            self._paid_export_stage_samples = 0
            self._paid_export_first_sample_at = None
            self._paid_export_last_physical_at = None
            return

        captured_at = getattr(snapshot, "timestamp", None)
        first_at = getattr(self, "_paid_export_first_sample_at", None)
        if (
            isinstance(captured_at, datetime)
            and isinstance(first_at, datetime)
            and (
                (captured_at - first_at).total_seconds() < 0
                or (captured_at - first_at).total_seconds()
                > _PAID_EXPORT_GOOD_SAMPLE_WINDOW_SECONDS
            )
        ):
            self._paid_export_stage_samples = 0
            self._paid_export_first_sample_at = None
            self._paid_export_last_physical_at = None

        stale = set(getattr(snapshot, "stale_fields", ()) or ())
        if {
            "battery_power_kw",
            "grid_export_kw",
            "solar_power_kw",
            "house_load_kw",
        } & stale:
            return
        solar = _number(getattr(snapshot, "solar_power_kw", None))
        house = _number(getattr(snapshot, "house_load_kw", None))
        battery = _number(getattr(snapshot, "battery_power_kw", None))
        grid_export = _number(getattr(snapshot, "grid_export_kw", None))
        export_limit = _number(
            (entities.get("export_power_limit") or {}).get("normalised_observation")
        )
        if None in (solar, house, battery, grid_export, export_limit):
            return
        if not all(
            isfinite(value)
            for value in (solar, house, battery, grid_export, export_limit)
        ):
            return
        if not bool(getattr(config, "battery_power_positive_is_discharge", True)):
            battery = -battery

        expected_limit_w = float(getattr(config, "export_limit_kw", 0.0)) * 1000.0
        limit_verified = abs(export_limit - expected_limit_w) <= 1.0
        direction_verified = bool(
            battery >= _PAID_EXPORT_MIN_BATTERY_DISCHARGE_KW
            and grid_export >= _PAID_EXPORT_MIN_GRID_EXPORT_KW
        )
        # Solar can export on its own without any battery discharge. Never
        # count PV-only export as a battery-direction proof or as a decisive
        # failed battery test during daytime commissioning.
        if solar > _PAID_EXPORT_MAX_SOLAR_KW and not direction_verified:
            self._paid_export_stage_samples = 0
            self._paid_export_first_sample_at = None
            self._paid_export_last_physical_at = None
            self._paid_export_stage_reason = (
                "Waiting for measured battery discharge and net grid export "
                "with active solar; PV-only export is not battery proof"
            )
            return
        # When fresh inverter-AC and battery observations indicate output
        # but the primary grid CT briefly drops ~1 kW while the reported
        # house load stays low, the physical telemetry disagrees. This does
        # NOT prove export, and it does NOT prove that Force Discharge failed.
        # Keep 1 kW staging and clear *success* progress; do not increment
        # hardware-failure strikes or promote to unproven full-power export.
        # Genuine, internally consistent missing-export samples still follow
        # the ordinary 3-strike lockout below.
        if (
            not direction_verified
            and grid_export < _PAID_EXPORT_MIN_GRID_EXPORT_KW
            and paid_export_stage_ct_conflict(
                snapshot,
                positive_is_discharge=bool(
                    getattr(config, "battery_power_positive_is_discharge", True)
                ),
            )
        ):
            self._paid_export_stage_samples = 0
            self._paid_export_first_sample_at = None
            self._paid_export_last_physical_at = None
            self._paid_export_stage_reason = (
                "1 kW export proof inconclusive: inverter AC, primary grid CT "
                "and house-load reports disagree; waiting for consistent "
                "physical grid export evidence"
            )
            return

        # A shortfall in *net* grid export is inconclusive when the house
        # consumes the staged battery output. Do not count that as a hardware
        # direction failure or persist an unjustified lockout.
        if (
            not direction_verified
            and grid_export < _PAID_EXPORT_MIN_GRID_EXPORT_KW
            and limit_verified
        ):
            home_from_battery = max(house - solar, 0.0)
            if battery < home_from_battery + _PAID_EXPORT_MIN_GRID_EXPORT_KW:
                # This sample cannot prove grid export. It also cannot
                # disprove it: the household absorbed the bounded 1 kW
                # incremental stage. Preserve only a previously valid first
                # sample, in this still-active mode and short proof window.
                # Keep two *independent* positive battery+grid reports
                # mandatory; never promote from a headroom-only sample.
                held = self._paid_export_stage_samples
                self._paid_export_stage_reason = (
                    "Waiting for physical net-export headroom above house demand"
                    + (
                        f"; retaining {held}/2 verified samples within "
                        "180-second Force Discharge window"
                        if held
                        else ""
                    )
                )
                return

        if limit_verified and direction_verified:
            physical_at = _paid_export_physical_observed_at(snapshot)
            previous_at = getattr(self, "_paid_export_last_physical_at", None)
            previous_upper = (
                getattr(self, "_paid_export_sample_upper_at", None)
                if self._paid_export_stage_samples
                else None
            )
            previous_basis = getattr(self, "_paid_export_sample_basis", None)
            native = _paid_export_native_stage_sample(
                snapshot,
                stage_applied_at=getattr(self, "_paid_export_stage_applied_at", None),
                previous_sample_upper_at=previous_upper,
                positive_is_discharge=bool(
                    getattr(config, "battery_power_positive_is_discharge", True)
                ),
            )
            sample_basis = "ha_physical_reports"
            sample_upper = captured_at
            if native is not None:
                physical_at, sample_upper = native
                sample_basis = "native_complete_poll"
            elif (
                previous_basis == "native_complete_poll"
                and previous_upper is not None
                and (physical_at is None or physical_at <= previous_upper)
            ):
                self._paid_export_stage_reason = (
                    "Waiting for an independent poll after the previous native proof"
                )
                return
            if isinstance(captured_at, datetime) and physical_at is None:
                self._paid_export_stage_reason = (
                    "Waiting for verified timestamp of fresh battery and "
                    "grid-export telemetry"
                )
                return
            if (
                previous_at is not None
                and physical_at is not None
                and physical_at <= previous_at
            ):
                self._paid_export_stage_reason = (
                    "Waiting for independently updated physical battery and "
                    "grid-export readings for second proof"
                )
                return
            if self._paid_export_stage_samples == 0:
                self._paid_export_first_sample_at = (
                    captured_at if isinstance(captured_at, datetime) else None
                )
            self._paid_export_last_physical_at = physical_at
            self._paid_export_sample_upper_at = sample_upper
            self._paid_export_sample_basis = sample_basis
            self._paid_export_stage_samples += 1
            self._paid_export_stage_failures = 0
            self._paid_export_stage_reason = (
                f"Physical paid-export proof sample "
                f"{self._paid_export_stage_samples}/{_PAID_EXPORT_PROOF_SAMPLES}"
            )
            if self._paid_export_stage_samples >= _PAID_EXPORT_PROOF_SAMPLES:
                self._paid_export_live_proven = True
                if isinstance(captured_at, datetime) and captured_at.tzinfo is not None:
                    record = _paid_export_qualification_record(
                        entities, config, captured_at
                    )
                    if record is not None:
                        self._paid_export_last_qualification = record
                self._paid_export_stage_reason = (
                    "Physical battery-discharge and grid-export directions proven"
                )
                await self._async_save()
            return

        self._paid_export_stage_samples = 0
        self._paid_export_first_sample_at = None
        self._paid_export_last_physical_at = None
        self._paid_export_stage_failures += 1
        self._paid_export_stage_reason = (
            "Staged Force Discharge did not prove battery discharge + grid export "
            f"({self._paid_export_stage_failures}/{_PAID_EXPORT_FAILURE_SAMPLES})"
        )
        if self._paid_export_stage_failures >= _PAID_EXPORT_FAILURE_SAMPLES:
            self._paid_export_stage_blocked = True
            self._paid_export_stage_reason = (
                "Paid export blocked after repeated failed 1 kW physical proof"
            )
            await self._async_save()

    def _qualified_household_rollback(
        self,
        entities: dict[str, Any],
        coordinator: Any,
        control: Any,
        snapshot: Any,
        *,
        ordinary_window: bool,
        ev_connected: bool | None,
    ) -> bool:
        """Retain an already proven local 10% state, never grant new dispatch.

        The external baseline remains available for genuine relinquishment.
        Persisted qualification is audit evidence only: current proof is
        mandatory on every use, including shutdown.
        """

        def reject(reason: str) -> bool:
            self._operational_rollback_rejection_reason = reason
            return False

        config = coordinator.settings.control
        if not ordinary_window:
            return reject("not_ordinary_household_window")
        if not self._owned or self._last_applied_action != "self_use":
            return reject("household_ownership_or_action_not_verified")
        if self._commissioning_restore_pending:
            return reject("physical_restoration_pending")
        if not (
            self._previous_work_mode in {"Self Use", "Back-up"}
            and self._previous_min_soc_on_grid == 100.0
            and config.control_enabled
            and config.commissioned
            and not config.emergency_stop
            and control.operating_mode == "control"
            and control.grid_available
            and not control.island_mode_active
            and not control.eps_critical
            and not control.site_import_limit_exceeded
            and not control.alpha969_routing_shadow_only
            and control.ev_grid_guard_status == "inactive"
            and control.desired_work_mode == "Self Use"
            and control.desired_battery_export_power_kw <= 0.001
            and control.desired_min_soc_percent == 10.0
            and snapshot.off_peak is False
            and not snapshot.tariff_stale_fields
            and not snapshot.saving_session_active
            and not physical_grid_dispatch_blocked(snapshot)
        ):
            return reject("control_policy_or_safety_gate")
        now = datetime.now(UTC)
        next_start = snapshot.next_offpeak_start
        if not (
            isinstance(next_start, datetime)
            and next_start.utcoffset() is not None
            and next_start > now + timedelta(minutes=2)
            and isinstance(snapshot.timestamp, datetime)
            and snapshot.timestamp.utcoffset() is not None
            and 0 <= (now - snapshot.timestamp).total_seconds() <= 60
        ):
            return reject("snapshot_or_tariff_boundary_not_fresh")
        status_id = getattr(coordinator.entities, "ev_status", None)
        floor_id = self._independent_floor_readback_entity_id(entities)
        mode_id = self._entity_id(entities, "work_mode")
        if not (status_id and floor_id and mode_id):
            return reject("independent_readback_binding_missing")
        status, floor, mode = (
            self._hass.states.get(entity_id)
            for entity_id in (status_id, floor_id, mode_id)
        )
        for label, state in (("ev_status", status), ("independent_floor", floor)):
            reported = getattr(state, "last_reported", None)
            if (
                isinstance(reported, datetime)
                and reported.utcoffset() is not None
                and 0 <= (now - reported).total_seconds() <= 60
            ):
                continue
            if (
                label == "independent_floor"
                and floor is not None
                and floor.attributes.get("unit_of_measurement") == "%"
                and native_min_soc_readback_verified(
                    snapshot,
                    readback_entity_id=floor_id,
                    observed_floor=floor.state,
                    last_write_at=self._last_write_at,
                    now=now,
                )
            ):
                continue
            return reject(f"{label}_report_stale")
        if not (
            mode is not None
            and mode.state == "Self Use"
            and (entities.get("work_mode") or {}).get("normalised_observation")
            == "Self Use"
            and _number(floor.state) == 10.0
            and restart_household_ev_unplugged(
                snapshot,
                ev_connected=ev_connected,
                ev_status=str(status.state).strip().lower(),
            )
        ):
            return reject("mode_floor_or_ev_not_verified")
        snapshot_elapsed = (now - snapshot.timestamp).total_seconds()
        for key in ("grid_import_kw", "grid_export_kw", "battery_power_kw"):
            age = _number(snapshot.source_age_seconds.get(key))
            power = _number(getattr(snapshot, key, None))
            if key in snapshot.stale_fields or power is None or not isfinite(power):
                return reject(f"{key}_missing_or_stale")
            if age is not None and 0 <= age <= 60 - snapshot_elapsed:
                continue
            # Reviewed native poll proof can remeasure an unchanged zero CT
            # without advancing the HA entity timestamp. Require an exact
            # snapshot match to avoid crossing the narrow export tolerance.
            native = native_poll_observation(snapshot, key)
            if (
                native is not None
                and native[1] + snapshot_elapsed <= 60
                and abs(native[0] - power) <= 0.001
            ):
                continue
            # The snapshot's raw timestamp can be older than the current HA
            # report for an unchanged zero CT. Require a fresh matching report
            # of the configured source, not just cohort freshness.
            source_id = getattr(coordinator.entities, key, None)
            state = self._hass.states.get(source_id) if source_id else None
            reported = getattr(state, "last_reported", None)
            if not (
                isinstance(reported, datetime)
                and reported.utcoffset() is not None
                and 0 <= (now - reported).total_seconds() <= 60
                and _number(state.state) == getattr(snapshot, key)
                and state.attributes.get("unit_of_measurement") == "kW"
            ):
                return reject(f"{key}_report_not_fresh_and_matching")
        limit = _number(config.site_import_limit_kw)
        if limit is None or not 0 <= snapshot.grid_import_kw <= limit:
            return reject("grid_import_outside_limit")
        if not 0 <= snapshot.grid_export_kw <= _HOUSEHOLD_ROLLBACK_EXPORT_TOLERANCE_KW:
            return reject("grid_export_outside_household_tolerance")
        if snapshot.grid_export_kw > 0.05 and snapshot.grid_import_kw > 0.05:
            return reject("conflicting_grid_directions")
        self._operational_rollback_rejection_reason = "qualified"
        return True

    async def _async_restore(
        self,
        entities: dict[str, Any],
        writes: list[str],
        *,
        verify_physical_baseline: bool = False,
        operational_household: bool = False,
    ) -> bool:
        if not self._owned:
            return True
        work_mode_entity = self._entity_id(entities, "work_mode")
        min_soc_entity = self._entity_id(entities, "min_soc_on_grid")
        if work_mode_entity is None or min_soc_entity is None:
            self._last_write_result = (
                "Cannot restore KEMS-owned FoxESS state: reviewed entities unavailable"
            )
            return False

        target_mode = self._previous_work_mode or "Self Use"
        target_floor = self._previous_min_soc_on_grid
        if target_mode not in _LOCAL_WORK_MODES:
            target_mode = "Self Use"

        if operational_household:
            # No new mode or floor write at normal shutdown. Recheck the
            # independent floor, not the optimistic number command echo.
            target_mode, target_floor = "Self Use", 10.0
            floor_id = self._independent_floor_readback_entity_id(entities)
            if not floor_id or verify_physical_baseline:
                return False
            min_soc_entity = floor_id
            mode_ok = soc_ok = True
        else:
            mode_ok = await self._async_select(work_mode_entity, target_mode, writes)
            soc_ok = True
            if target_floor is not None:
                soc_ok = await self._async_number(
                    min_soc_entity,
                    target_floor,
                    writes,
                    tolerance=0.05,
                )
        mode_state = self._hass.states.get(work_mode_entity)
        mode_verified = bool(
            mode_state is not None and str(mode_state.state) == target_mode
        )
        soc_verified = True
        if target_floor is not None:
            soc_state = self._hass.states.get(min_soc_entity)
            restored_soc = _number(soc_state.state if soc_state is not None else None)
            soc_verified = bool(
                restored_soc is not None and abs(restored_soc - target_floor) <= 0.05
            )
        if operational_household and not (mode_verified and soc_verified):
            return False

        paid_settings_ok = await self._async_restore_paid_export_settings(
            entities,
            writes,
        )
        if mode_ok and soc_ok and mode_verified and soc_verified and paid_settings_ok:
            if verify_physical_baseline and not self._commissioning_restore_pending:
                # This scan may only have optimistic HA service-call readbacks.
                # Require a distinct coordinator scan after restoration writes.
                self._commissioning_restore_pending = True
                self._last_write_result = (
                    "Export commissioning restore awaiting a separate "
                    "FoxESS physical readback scan"
                )
                await self._async_save()
                return False
            if (
                verify_physical_baseline
                and not _commissioning_restore_readback_matches(
                    entities,
                    work_mode=self._previous_work_mode,
                    min_soc_on_grid=self._previous_min_soc_on_grid,
                    force_discharge_power_kw=self._previous_force_discharge_power_kw,
                    export_power_limit_w=self._previous_export_power_limit_w,
                )
            ):
                # Keep the original persisted baseline and hardware ownership
                # across the next scan; never capture the temporary 15%/6.4 kW
                # export-test settings as a fresh no-export baseline.
                self._last_write_result = (
                    "Export commissioning restore awaiting physical FoxESS "
                    "mode/MinSOC/Force Discharge/export-limit baseline readback"
                )
                await self._async_save()
                return False
            self._commissioning_restore_pending = False
            if operational_household:
                # A normal Core stop/restart is not external relinquishment.
                # Keep ownership and the true external restore snapshot so a
                # restart cannot accidentally recapture temporary settings.
                self._last_write_result = (
                    "Normal Core shutdown: verified household Self Use/10% retained"
                )
                await self._async_save()
                return True
            self._owned = False
            self._last_applied_action = None
            self._paid_export_live_proven = False
            self._paid_export_stage_samples = 0
            self._paid_export_stage_failures = 0
            if not self._paid_export_stage_blocked:
                self._paid_export_stage_reason = None
            self._last_verified_min_soc_on_grid = None
            self._last_verified_min_soc_at = None
            self._last_write_result = "KEMS FoxESS ownership released safely"
            await self._async_save()
            return True
        if mode_ok and soc_ok:
            self._last_write_result = (
                "FoxESS restore command accepted; awaiting verified work mode, "
                "MinSOC or paid-export setting readback"
            )
            await self._async_save()
        return False

    async def async_shutdown(self, coordinator: Any) -> None:
        """Restore FoxESS protection before resuming a KEMS-paused Ohme."""
        if coordinator.data is None:
            # First refresh failed. Without a validated snapshot, neither a
            # restore command nor a charger resume is safe. Preserve persisted
            # ownership for recovery on the next successful setup.
            self._last_write_result = "Shutdown deferred: no initial KEMS snapshot"
            self._status = {
                **self._status,
                "shutdown_release_attempted": False,
                "shutdown_release_restored": False,
                "owned_by_kems": self._owned,
                "last_write_result": self._last_write_result,
            }
            return
        min_soc_entity: str | None = None
        # Unloading must not resume a charger during a latched grid transfer.
        keep_paused = physical_grid_dispatch_blocked(coordinator.data.snapshot)
        if not self._owned:
            shadow = build_foxess_command_shadow_snapshot(
                self._hass,
                coordinator,
                control_override=coordinator.data.control,
            )
            min_soc_entity = self._independent_floor_readback_entity_id(
                self._binding_entities(shadow)
            )
            await self._ohme_idle_bridge.async_restore_if_safe(
                keep_paused=keep_paused,
                min_soc_entity=min_soc_entity,
                battery_soc=coordinator.data.snapshot.battery_soc,
            )
            return
        writes: list[str] = []
        try:
            shadow = build_foxess_command_shadow_snapshot(
                self._hass,
                coordinator,
                control_override=coordinator.data.control,
            )
            entities = self._binding_entities(shadow)
            min_soc_entity = self._independent_floor_readback_entity_id(entities)
            operational_household = bool(
                self._status.get("operational_rollback_currently_qualified")
                and self._status.get("commands_permitted")
                and getattr(self._hass, "is_stopping", False) is True
                and getattr(coordinator.data, "happy_hour_active", None) is False
                and foxess_modbus_version_is_reviewed(await self._foxess_version())
                and (shadow.get("entity_binding") or {}).get("status") == "PASS"
                and self._qualified_household_rollback(
                    entities,
                    coordinator,
                    coordinator.data.control,
                    coordinator.data.snapshot,
                    ordinary_window=True,
                    ev_connected=coordinator.data.snapshot.ev_connected,
                )
            )
            keep_paused = keep_paused or operational_household
            restored = await self._async_restore(
                entities,
                writes,
                verify_physical_baseline=bool(
                    self._commissioning_restore_pending
                    or self._last_applied_action == "force_discharge"
                ),
                operational_household=operational_household,
            )
            self._status = {
                **self._status,
                "shutdown_release_attempted": True,
                "shutdown_operational_household_retained": (
                    operational_household and restored
                ),
                "shutdown_release_restored": restored,
                "shutdown_release_writes": writes,
                "owned_by_kems": self._owned,
                "last_write_result": self._last_write_result,
            }
        except Exception as err:
            self._last_write_result = f"FoxESS shutdown restore failed: {err}"
            self._status = {
                **self._status,
                "shutdown_release_attempted": True,
                "shutdown_release_restored": False,
                "shutdown_release_writes": writes,
                "owned_by_kems": self._owned,
                "last_write_result": self._last_write_result,
                "upstream_watchdog_fallback": True,
            }
        await self._ohme_idle_bridge.async_restore_if_safe(
            keep_paused=keep_paused,
            min_soc_entity=min_soc_entity,
            battery_soc=coordinator.data.snapshot.battery_soc,
        )

    async def async_update(
        self,
        *,
        coordinator: Any,
        control: Any,
        snapshot: Any,
        technical_ready: bool,
        no_paid_export_mode: bool,
        cheap_period_confirmed: bool,
        ev_hold_floor_percent: float | None = None,
        ev_connected: bool | None = None,
        paid_agile_ev_hold_eligible: bool = False,
        ev_hold_source_grace_active: bool = False,
        pending_intelligent_ev_hold_active: bool = False,
        observed_ohme_hold_active: bool = False,
        commissioning_export_test: bool = False,
        force_restore: bool = False,
        restart_local_recovery_ready: bool = False,
        power_down_export_authorised: bool = False,
        happy_hour_charge_authorised: bool = False,
        happy_hour_house_grid_hold_authorised: bool = False,
    ) -> dict[str, Any]:
        """Apply the authoritative bounded command for this scan."""
        # Both non-cheap holds use the EXISTING reviewed Self Use / MinSOC route.
        # Measured Ohme activity is only protection, never cheap-rate authority.
        hold_only_ev_active = bool(
            pending_intelligent_ev_hold_active or observed_ohme_hold_active
        )
        shadow = build_foxess_command_shadow_snapshot(
            self._hass,
            coordinator,
            control_override=control,
        )
        binding = shadow.get("entity_binding")
        binding_root = dict(binding) if isinstance(binding, dict) else {}
        entities = self._binding_entities(shadow)
        export_authority_active = bool(
            commissioning_export_test or not no_paid_export_mode
        )
        required_keys = ["work_mode", "force_charge_power", "min_soc_on_grid"]
        if export_authority_active:
            required_keys.extend(("force_discharge_power", "export_power_limit"))
        binding_ready = bool(
            binding_root.get("status") == "PASS"
            and all(
                isinstance(entities.get(key), dict)
                and entities[key].get("status") == "PASS"
                for key in required_keys
            )
        )
        observed_version = await self._foxess_version()
        version_matches = foxess_modbus_version_is_reviewed(observed_version)
        effective_export_limit_kw = _number(shadow.get("effective_export_limit_kw"))

        if no_paid_export_mode and not commissioning_export_test:
            reset_needed = bool(
                self._paid_export_live_proven
                or self._paid_export_stage_samples
                or self._paid_export_stage_failures
                or self._paid_export_stage_blocked
            )
            self._paid_export_live_proven = False
            self._paid_export_stage_samples = 0
            self._paid_export_first_sample_at = None
            self._paid_export_last_physical_at = None
            self._paid_export_stage_failures = 0
            self._paid_export_stage_blocked = False
            self._paid_export_stage_reason = None
            if reset_needed:
                await self._async_save()
        elif export_authority_active:
            await self._async_observe_paid_export_stage(
                snapshot=snapshot,
                entities=entities,
                config=coordinator.settings.control,
            )

        min_soc_item = entities.get("min_soc_on_grid")
        observed_min_soc = _number(
            min_soc_item.get("normalised_observation")
            if isinstance(min_soc_item, dict)
            else None
        )
        min_soc_entity_id = self._entity_id(entities, "min_soc_on_grid")
        independent_floor_entity = self._independent_floor_readback_entity_id(entities)
        min_soc_state = (
            self._hass.states.get(min_soc_entity_id) if min_soc_entity_id else None
        )
        minimum_min_soc_on_grid = _number(
            min_soc_state.attributes.get("min") if min_soc_state is not None else None
        )
        baseline_before_repair = self._previous_min_soc_on_grid
        baseline_repair_applied = False
        if (
            not cheap_period_confirmed
            and ev_hold_floor_percent is None
            and not ev_hold_source_grace_active
            and not pending_intelligent_ev_hold_active
            and not observed_ohme_hold_active
            and no_paid_export_mode
            and not commissioning_export_test
            and control.operating_mode == "control"
            and bool(coordinator.settings.control.control_enabled)
            and bool(coordinator.settings.control.commissioned)
        ):
            repaired_baseline = repair_contaminated_min_soc_baseline(
                self._previous_min_soc_on_grid,
                observed_min_soc_on_grid=observed_min_soc,
                last_verified_min_soc_on_grid=self._last_verified_min_soc_on_grid,
                minimum_min_soc_on_grid=minimum_min_soc_on_grid,
                requested_noncheap_min_soc=control.desired_min_soc_percent,
            )
            if (
                repaired_baseline is not None
                and self._previous_min_soc_on_grid is not None
                and abs(repaired_baseline - self._previous_min_soc_on_grid) > 0.05
            ):
                self._previous_min_soc_on_grid = repaired_baseline
                self._last_verified_min_soc_on_grid = None
                self._last_verified_min_soc_at = None
                baseline_repair_applied = True
                await self._async_save()
        if (
            self._owned
            and self._last_applied_action == "self_use"
            and ev_hold_floor_percent is not None
            and (not observed_ohme_hold_active or independent_floor_entity is not None)
            and observed_min_soc is not None
            and observed_min_soc + 0.05 >= float(ev_hold_floor_percent)
            and self._last_verified_min_soc_on_grid != observed_min_soc
        ):
            self._last_verified_min_soc_on_grid = observed_min_soc
            self._last_verified_min_soc_at = datetime.now(UTC).isoformat()
            await self._async_save()

        # Alpha9.92: repair only the uniquely corroborated *already stored*
        # 13 October commissioning rollback signature, and only after the
        # customer explicitly selects paid Agile. Do not change the No Paid
        # Export control route or the 15% export reserve/10% protection floor.
        paid_activation_baseline_repair_applied = False
        paid_activation_baseline_blocked = False
        if (
            not no_paid_export_mode
            and export_tariff_type_from_options(coordinator.entry.options)
            == EXPORT_TARIFF_TYPE_AGILE
            and not commissioning_export_test
            and not force_restore
            and self._owned
            and self._previous_work_mode == "Feed-in First"
            and self._last_applied_action == "self_use"
        ):
            eligible = bool(
                not cheap_period_confirmed
                and ev_hold_floor_percent is None
                and not ev_hold_source_grace_active
                and not pending_intelligent_ev_hold_active
                and not observed_ohme_hold_active
                and not self._commissioning_restore_pending
                and binding_ready
                and technical_ready
                and version_matches
                and control.operating_mode == "control"
                and bool(coordinator.settings.control.control_enabled)
                and bool(coordinator.settings.control.commissioned)
                and bool(control.data_fresh)
                and bool(control.plan_safe)
                and not bool(coordinator.settings.control.emergency_stop)
                and bool(control.grid_available)
                and not bool(control.island_mode_active)
                and _paid_agile_verified_owned_baseline_recovery(
                    entities,
                    original_mode=self._previous_work_mode,
                    original_min_soc=self._previous_min_soc_on_grid,
                    original_discharge_power=self._previous_force_discharge_power_kw,
                    original_export_limit_w=self._previous_export_power_limit_w,
                    last_action=self._last_applied_action,
                    minimum_min_soc=minimum_min_soc_on_grid,
                    normal_export_reserve=_number(
                        coordinator.settings.control.normal_reserve_percent
                    ),
                    ev_connected=ev_connected,
                    ev_charging=getattr(snapshot, "ev_charging", None),
                    ev_power_kw=_number(getattr(snapshot, "ev_power_kw", None)),
                )
            )
            if eligible:
                # Metadata only. Keep 6.4 kW as the safe restored export cap;
                # never restore the old observed 14.5 kW value into FoxESS.
                self._previous_work_mode = "Self Use"
                self._previous_min_soc_on_grid = 10.0
                self._last_verified_min_soc_on_grid = None
                self._last_verified_min_soc_at = None
                self._paid_activation_baseline_repair_at = datetime.now(UTC).isoformat()
                paid_activation_baseline_repair_applied = True
                await self._async_save()
            else:
                # No release into the corrupt Feed-in First baseline and no
                # deliberate export unless the physical recovery is proven.
                paid_activation_baseline_blocked = True

        decision = assess_foxess_control_write_authority(
            control,
            technical_ready=technical_ready,
            binding_ready=binding_ready,
            reviewed_version_matches=version_matches,
            no_paid_export_mode=bool(
                no_paid_export_mode and not commissioning_export_test
            ),
            cheap_period_confirmed=cheap_period_confirmed,
            user_commissioned=bool(coordinator.settings.control.commissioned),
            master_control_enabled=bool(coordinator.settings.control.control_enabled),
            emergency_stop=bool(coordinator.settings.control.emergency_stop),
            effective_export_limit_kw=effective_export_limit_kw,
            power_down_export_authorised=power_down_export_authorised,
            happy_hour_charge_authorised=happy_hour_charge_authorised,
            happy_hour_house_grid_hold_authorised=(
                happy_hour_house_grid_hold_authorised
            ),
        )

        # Export-stage lockout forbids forced dispatch, not independently
        # authorised local Self Use. Keep the original authority decision
        # available only for the bounded, separately proven local fallback.
        stage_export_lockout = bool(
            export_authority_active
            and decision.action == "force_discharge"
            and self._paid_export_stage_blocked
        )

        # A separate delivery watchdog also observes already-proven exports.
        # Never turn a repeated zero CT reading into a hardware-failure latch.
        # Require two distinct coherent readings spanning 30–180 seconds.
        ordinary_delivery_window = bool(
            not no_paid_export_mode
            and not cheap_period_confirmed
            and not commissioning_export_test
            and not force_restore
            and not power_down_export_authorised
            and not happy_hour_charge_authorised
            and not happy_hour_house_grid_hold_authorised
            and not hold_only_ev_active
            and not ev_hold_source_grace_active
            and ev_hold_floor_percent is None
            and snapshot.off_peak is False
            and not snapshot.saving_session_active
            and not snapshot.tariff_stale_fields
        )
        if (cheap_period_confirmed or no_paid_export_mode) and getattr(
            self, "_paid_export_no_delivery_blocked", False
        ):
            self._paid_export_no_delivery_blocked = False
            self._paid_export_live_proven = False
            await self._async_save()
        if (
            ordinary_delivery_window
            and decision.commands_permitted
            and decision.action == "force_discharge"
            and self._owned
            and self._last_applied_action == "force_discharge"
            and (entities.get("work_mode") or {}).get("normalised_observation")
            == "Force Discharge"
            and not getattr(self, "_paid_export_no_delivery_blocked", False)
        ):
            observed_at = _paid_export_no_delivery_observed_at(snapshot)
            session_started_at = getattr(
                self, "_paid_export_delivery_session_started_at", None
            )
            if session_started_at is None:
                # A restart has no trustworthy in-memory command timestamp.
                # Start a new witness window at the current mode observation.
                session_started_at = snapshot.timestamp
                self._paid_export_delivery_session_started_at = session_started_at
            first_at, delivery_failed = advance_no_delivery_watchdog(
                session_started_at=session_started_at,
                first_at=getattr(self, "_paid_export_no_delivery_first_at", None),
                observed_at=observed_at,
            )
            self._paid_export_no_delivery_first_at = first_at
            if delivery_failed:
                self._paid_export_no_delivery_blocked = True
                self._paid_export_live_proven = False
                await self._async_save()
        else:
            self._paid_export_no_delivery_first_at = None
            self._paid_export_delivery_session_started_at = None
        delivery_fallback_requested = bool(
            ordinary_delivery_window
            and decision.commands_permitted
            and decision.action == "force_discharge"
            and getattr(self, "_paid_export_no_delivery_blocked", False)
        )

        if force_restore:
            decision = FoxESSControlDecision(
                backend_available=decision.backend_available,
                commands_permitted=False,
                action="release",
                reason="Export commissioning requested verified FoxESS restoration",
                min_soc_on_grid_percent=decision.min_soc_on_grid_percent,
            )

        ev_status_id = getattr(
            getattr(coordinator, "entities", None), "ev_status", None
        )
        ev_status_state = (
            self._hass.states.get(ev_status_id)
            if isinstance(ev_status_id, str) and ev_status_id
            else None
        )
        original_control = control
        # A captured external Back-up/100% baseline is rollback evidence,
        # not an active daytime target. Use the already opted-in pause
        # bridge earlier when it would otherwise prevent household supply.
        high_rollback_baseline = bool(
            self._previous_min_soc_on_grid == 100.0
            and self._previous_work_mode in {"Back-up", "Self Use"}
        )
        high_rollback_floor_recovery = bool(
            self._entry.options.get(CONF_OHME_IDLE_HOUSE_BRIDGE_ENABLED, False)
            and high_rollback_baseline
        )
        restart_unplugged_proven = restart_household_ev_unplugged(
            snapshot,
            ev_connected=ev_connected,
            ev_status=(
                str(ev_status_state.state).strip().lower()
                if ev_status_state is not None
                else ""
            ),
        )
        planned_discharge = None
        if decision.action == "force_discharge" and not {
            "house_load_kw",
            "solar_power_kw",
        } & set(snapshot.stale_fields):
            planned_discharge = _bounded_paid_export_discharge_setpoint(
                requested_grid_export_kw=decision.force_discharge_power_kw,
                planned_total_discharge_kw=control.desired_total_discharge_power_kw,
                observed_house_load_kw=snapshot.house_load_kw,
                observed_solar_kw=snapshot.solar_power_kw,
                max_discharge_kw=coordinator.settings.control.max_discharge_kw,
                inverter_limit_kw=coordinator.settings.control.inverter_limit_kw,
                effective_export_limit_kw=decision.export_power_limit_kw,
                staging=not self._paid_export_live_proven,
            )
        control = _subthreshold_paid_export_household_plan(
            control,
            snapshot,
            decision,
            ordinary_paid_period=bool(
                not no_paid_export_mode
                and not cheap_period_confirmed
                and not commissioning_export_test
                and not force_restore
                and not power_down_export_authorised
                and not happy_hour_charge_authorised
                and not happy_hour_house_grid_hold_authorised
                and not hold_only_ev_active
                and not ev_hold_source_grace_active
                and ev_hold_floor_percent is None
                and not paid_activation_baseline_blocked
                and (not stage_export_lockout or delivery_fallback_requested)
            ),
            ev_connected=ev_connected,
            ev_status=(
                str(ev_status_state.state).strip().lower()
                if ev_status_state is not None
                else ""
            ),
            minimum_min_soc=minimum_min_soc_on_grid,
            high_rollback_floor_recovery=high_rollback_floor_recovery,
            verified_no_delivery=delivery_fallback_requested,
            insufficient_ac_headroom=bool(
                planned_discharge is None
                and all(
                    value is not None and isfinite(value) and value >= 0.0
                    for value in map(
                        _number,
                        (
                            snapshot.house_load_kw,
                            snapshot.solar_power_kw,
                            control.desired_total_discharge_power_kw,
                            decision.export_power_limit_kw,
                            coordinator.settings.control.max_discharge_kw,
                            coordinator.settings.control.inverter_limit_kw,
                        ),
                    )
                )
            ),
        )
        subthreshold_export_household_fallback = control is not original_control
        if subthreshold_export_household_fallback:
            # The original export authority already passed all common gates.
            # Reassess the less permissive household plan through the same
            # reviewed authority instead of manufacturing a hardware grant.
            decision = assess_foxess_control_write_authority(
                control,
                technical_ready=technical_ready,
                binding_ready=binding_ready,
                reviewed_version_matches=version_matches,
                no_paid_export_mode=False,
                cheap_period_confirmed=False,
                user_commissioned=bool(coordinator.settings.control.commissioned),
                master_control_enabled=bool(
                    coordinator.settings.control.control_enabled
                ),
                emergency_stop=bool(coordinator.settings.control.emergency_stop),
                effective_export_limit_kw=effective_export_limit_kw,
            )

        if stage_export_lockout and decision.action == "force_discharge":
            # No export lockout can be bypassed by a recovery attempt.
            # If the independent local path did not replace the action,
            # retain the original release and rollback contract.
            decision = FoxESSControlDecision(
                backend_available=decision.backend_available,
                commands_permitted=False,
                action="release",
                reason=self._paid_export_stage_reason
                or "Paid export physical proof is blocked",
                min_soc_on_grid_percent=decision.min_soc_on_grid_percent,
            )
        elif delivery_fallback_requested and not subthreshold_export_household_fallback:
            decision = FoxESSControlDecision(
                backend_available=decision.backend_available,
                commands_permitted=False,
                action="release",
                reason="Paid export delivery failed; safe fallback unavailable",
                min_soc_on_grid_percent=decision.min_soc_on_grid_percent,
            )

        # A matching prior proof with fresh balanced telemetry permits only
        # local household recovery, never Force Charge or Force Discharge.
        # An independently verified Ohme pause is required before lowering SOC.
        restart_household_control = None
        restart_household_decision = None

        def restart_household_daytime_window_open() -> bool:
            # Leave time for the existing mode/number readback operations and
            # never start this recovery when the regular cheap window is near.
            next_start = getattr(snapshot, "next_offpeak_start", None)
            return bool(
                isinstance(next_start, datetime)
                and next_start.tzinfo is not None
                and next_start > datetime.now(UTC) + timedelta(minutes=2)
            )

        if (
            restart_local_recovery_ready
            and not technical_ready
            and decision.reason
            == "Control-critical commissioning evidence is not ready"
            and restart_household_daytime_window_open()
            and high_rollback_baseline
            and (high_rollback_floor_recovery or restart_unplugged_proven)
            and not no_paid_export_mode
            and not cheap_period_confirmed
            and snapshot.off_peak is False
            and not snapshot.tariff_stale_fields
            and not snapshot.saving_session_active
            and not commissioning_export_test
            and not force_restore
            and not power_down_export_authorised
            and not happy_hour_charge_authorised
            and not happy_hour_house_grid_hold_authorised
            and not hold_only_ev_active
            and not ev_hold_source_grace_active
            and ev_hold_floor_percent is None
            and control.ev_grid_guard_status == "inactive"
            and control.grid_available
            and not control.island_mode_active
            and not control.eps_critical
            and not control.site_import_limit_exceeded
            and not physical_grid_dispatch_blocked(snapshot)
            and control.operating_reason
            in {"agile_rolling_price_optimised", "agile_rolling_target_reached"}
            and minimum_min_soc_on_grid is not None
            and minimum_min_soc_on_grid <= 10.05
            and effective_export_limit_kw is not None
            and effective_export_limit_kw > 0.0
            and self._previous_export_power_limit_w is not None
            and 0.0
            <= self._previous_export_power_limit_w
            <= effective_export_limit_kw * 1000.0
        ):
            restart_household_control = replace(
                control,
                desired_work_mode="Self Use",
                desired_charge_power_kw=0.0,
                desired_battery_export_power_kw=0.0,
                desired_total_discharge_power_kw=0.0,
                desired_grid_export_allowed=False,
                desired_ev_charging_allowed=False,
                desired_min_soc_percent=10.0,
            )
            restart_household_decision = assess_foxess_control_write_authority(
                restart_household_control,
                technical_ready=restart_local_recovery_ready,
                binding_ready=binding_ready,
                reviewed_version_matches=version_matches,
                no_paid_export_mode=False,
                cheap_period_confirmed=False,
                user_commissioned=bool(coordinator.settings.control.commissioned),
                master_control_enabled=bool(
                    coordinator.settings.control.control_enabled
                ),
                emergency_stop=bool(coordinator.settings.control.emergency_stop),
                effective_export_limit_kw=effective_export_limit_kw,
            )
            if not (
                restart_household_decision.commands_permitted
                and restart_household_decision.action == "self_use"
            ):
                restart_household_decision = None
                restart_household_control = None

        # A fresh, explicitly idle connected EV can use ordinary Self Use.
        # Keep the old pause ownership/restart paths until their safe handover
        # has been proven; do not acquire a new idle pause for this case.
        bridge_control = restart_household_control or control
        bridge_decision = restart_household_decision or decision
        connected_idle_status_id = getattr(coordinator.entities, "ev_status", None)
        connected_idle_power_id = getattr(coordinator.entities, "ev_power_kw", None)

        def fresh_connected_idle():
            status = (
                self._hass.states.get(connected_idle_status_id)
                if connected_idle_status_id
                else None
            )
            live_power = (
                self._hass.states.get(connected_idle_power_id)
                if connected_idle_power_id
                else None
            )
            return _fresh_connected_idle_household(
                snapshot,
                status,
                live_power,
                ev_connected=ev_connected,
                now=datetime.now(UTC),
            )

        connected_idle_floor_candidate = bool(
            not no_paid_export_mode
            and not self._commissioning_restore_pending
            and decision.commands_permitted
            and decision.action == "self_use"
            and decision.reason
            == "Paid-export idle Self Use is inside the bounded live scope"
            and decision.min_soc_on_grid_percent is not None
            and 10.0 <= decision.min_soc_on_grid_percent <= 15.0
            and snapshot.off_peak is False
            and not snapshot.tariff_stale_fields
            and not cheap_period_confirmed
            and not snapshot.saving_session_active
            and not force_restore
            and not commissioning_export_test
            and not hold_only_ev_active
            and not ev_hold_source_grace_active
            and ev_hold_floor_percent is None
            and not power_down_export_authorised
            and not happy_hour_charge_authorised
            and not happy_hour_house_grid_hold_authorised
            and control.plan_safe
            and control.data_fresh
            and control.grid_available
            and not control.island_mode_active
            and not control.eps_critical
            and not control.site_import_limit_exceeded
            and not control.alpha969_routing_shadow_only
            and control.ev_grid_guard_status == "inactive"
            and control.desired_work_mode == "Self Use"
            and control.desired_charge_power_kw <= 0.001
            and control.desired_battery_export_power_kw <= 0.001
            and minimum_min_soc_on_grid is not None
            and minimum_min_soc_on_grid <= 10.05
            and independent_floor_entity is not None
            and fresh_connected_idle()
        )
        if connected_idle_floor_candidate and self._ohme_idle_bridge.owned:
            await self._ohme_idle_bridge.async_reconcile_idle_ownership()
            connected_idle_floor_candidate = bool(
                not self._ohme_idle_bridge.owned and fresh_connected_idle()
            )
        bridge_candidate = household_bridge_eligible(
            opted_in=bool(
                self._entry.options.get(CONF_OHME_IDLE_HOUSE_BRIDGE_ENABLED, False)
            ),
            control_authorised=bool(
                bridge_decision.commands_permitted
                and bridge_decision.action == "self_use"
                and bridge_decision.reason
                == "Paid-export idle Self Use is inside the bounded live scope"
                and not connected_idle_floor_candidate
                and bridge_control.plan_safe
                and bridge_control.data_fresh
                and not force_restore
                and not commissioning_export_test
                and not ev_hold_source_grace_active
                and not pending_intelligent_ev_hold_active
                and not observed_ohme_hold_active
                and ev_hold_floor_percent is None
                and control.ev_grid_guard_status == "inactive"
                and not power_down_export_authorised
                and not happy_hour_charge_authorised
                and not happy_hour_house_grid_hold_authorised
                and control.grid_available
                and not control.island_mode_active
            ),
            paid_agile_selected=bool(
                not no_paid_export_mode
                and export_tariff_type_from_options(self._entry.options)
                == EXPORT_TARIFF_TYPE_AGILE
            ),
            cheap_period=cheap_period_confirmed,
            active_session=bool(snapshot.saving_session_active),
            ev_connected=ev_connected,
            ev_charging=snapshot.ev_charging,
            ev_power_kw=snapshot.ev_power_kw,
            ev_power_age_seconds=snapshot.ev_power_age_seconds,
            battery_soc=snapshot.battery_soc,
            desired_export_kw=bridge_control.desired_battery_export_power_kw,
            normal_reserve_percent=coordinator.settings.control.normal_reserve_percent,
            # At the 10% cutoff, only an already KEMS-owned charger pause may
            # stay eligible; async_prepare re-checks fresh physical proof.
            owned_paused_at_floor=self._ohme_idle_bridge.owned,
            high_rollback_floor_recovery=high_rollback_floor_recovery,
        )
        bridge_paused_verified = await self._ohme_idle_bridge.async_prepare(
            snapshot=snapshot,
            eligible=bridge_candidate,
            ev_status_entity=getattr(coordinator.entities, "ev_status", None),
            ev_power_entity=getattr(coordinator.entities, "ev_power_kw", None),
            safe_rearm_floor_entity=(
                independent_floor_entity if high_rollback_floor_recovery else None
            ),
        )
        restart_household_fallback = bool(
            restart_household_decision is not None
            and (
                restart_unplugged_proven
                or (bridge_paused_verified and bridge_candidate)
            )
            and restart_household_daytime_window_open()
        )
        if restart_household_fallback:
            control = restart_household_control
            decision = restart_household_decision
            planned_discharge = None
        # A resolved regular tariff snapshot can expire while reporting,
        # commissioning and the charger bridge await I/O.

        def regular_window_expired():
            return bool(
                cheap_period_confirmed
                and not happy_hour_charge_authorised
                and not happy_hour_house_grid_hold_authorised
                and regular_cheap_window_expired(snapshot, now=datetime.now(UTC))
            )

        expired_regular_window = regular_window_expired()
        household_floor_authorised = False
        connected_idle_floor_authorised = False
        regular_daytime_floor_authorised = False
        daytime_reserve_transition = False
        daytime_reserve_mode_verified = False
        daytime_reserve_readback_pending = False
        paid_idle_protection_floor: float | None = None
        paid_idle_protection_retained = False
        ev_restart_floor_target: float | None = None
        ev_restart_floor_verified = False
        observed_hold_floor_verified = False
        observed_hold_readback_pending = False
        household_floor_transition = False
        household_floor_verified = False
        household_mode_verified = False
        household_floor_retry_throttled = False
        self._household_floor_status = "not_requested"

        writes: list[str] = []
        applied = False
        reason = decision.reason
        frozen_ev_hold = False

        # Preserve a verified EV reserve in owned Self Use or Force Charge
        # across transient EV data/readiness loss, without new hardware writes.
        # Genuine emergency, grid/island, site import and EPS faults still release.
        # A verified EV floor is a fail-closed fallback, not a permanent
        # operating mode. Resume the reviewed charge/Self Use decision when
        # control authority and EV telemetry have recovered. Preserve the
        # existing no-write freeze while authority or EV state is uncertain.
        write_authority_recovered = bool(
            decision.commands_permitted
            and not ev_hold_source_grace_active
            and ev_connected is not None
            and not pending_intelligent_ev_hold_active
            and not observed_ohme_hold_active
        )
        frozen_ev_hold = should_freeze_owned_ev_hold(
            owned_by_kems=self._owned,
            latched_min_soc_percent=ev_hold_floor_percent,
            last_applied_action=self._last_applied_action,
            observed_min_soc_on_grid_percent=(
                None
                if observed_ohme_hold_active and independent_floor_entity is None
                else observed_min_soc
            ),
            last_verified_min_soc_on_grid_percent=(self._last_verified_min_soc_on_grid),
            cheap_period_confirmed=cheap_period_confirmed,
            source_uncertainty_grace_active=ev_hold_source_grace_active,
            no_paid_export_mode=(
                no_paid_export_mode
                or (
                    paid_agile_ev_hold_eligible
                    and control.desired_battery_export_power_kw <= 0.001
                )
            ),
            ev_connected=ev_connected,
            operating_mode=control.operating_mode,
            master_control_enabled=bool(coordinator.settings.control.control_enabled),
            user_commissioned=bool(coordinator.settings.control.commissioned),
            emergency_stop=bool(coordinator.settings.control.emergency_stop),
            island_mode_active=bool(control.island_mode_active),
            grid_available=bool(control.grid_available),
            pending_intelligent_ev_hold_active=hold_only_ev_active,
            write_authority_recovered=write_authority_recovered,
            ev_hold_guard_active=(
                control.ev_grid_guard_status
                in {
                    "ev_battery_hold_prearmed",
                    "ev_battery_hold",
                    "ev_battery_hold_conservative_scope",
                    "ev_battery_hold_with_cheap_charge",
                    "ev_battery_hold_with_cheap_charge_conservative_scope",
                    "battery_hold_ev_or_site_unverified",
                    "ev_battery_hold_source_grace",
                    "ev_battery_hold_pending_intelligent_window",
                    "ev_battery_hold_ohme_measured",
                    "ev_battery_hold_ohme_brief_pause",
                }
            ),
            # Preserve the existing no-write EV protection on genuine
            # readiness loss. Expiry must not itself release a protected
            # charger to an old lower floor without a safe command path.
            force_charge_hold_authorised=True,
            site_import_limit_exceeded=bool(control.site_import_limit_exceeded),
            eps_critical=bool(control.eps_critical),
            force_restore_requested=force_restore,
        )
        # Regular overnight protection is not owned by an EV session.
        # A no-write freeze is safe only for an already verified Self Use
        # hold, not an unattended Force Charge or a real overload.
        frozen_regular_overnight = bool(
            not decision.commands_permitted
            and self._owned
            and self._last_applied_action == "self_use"
            and self._last_verified_min_soc_on_grid == 100.0
            and observed_min_soc == 100.0
            and (entities.get("work_mode") or {}).get("normalised_observation")
            == "Self Use"
            and cheap_period_confirmed
            and snapshot.off_peak is True
            and not expired_regular_window
            and "off_peak" not in snapshot.tariff_stale_fields
            and not snapshot.saving_session_active
            and not happy_hour_charge_authorised
            and not happy_hour_house_grid_hold_authorised
            and not power_down_export_authorised
            and not commissioning_export_test
            and not force_restore
            and not self._commissioning_restore_pending
            and binding_ready
            and version_matches
            and control.operating_mode == "control"
            and bool(coordinator.settings.control.control_enabled)
            and bool(coordinator.settings.control.commissioned)
            and not bool(coordinator.settings.control.emergency_stop)
            and control.grid_available
            and not control.island_mode_active
            and not control.eps_critical
            and not control.alpha969_routing_shadow_only
            and control.desired_battery_export_power_kw <= 0.001
            and (
                not control.site_import_limit_exceeded
                or control.blocked_reason
                == "Regular cheap-period replacement demand unverified"
            )
            and _number(snapshot.grid_import_kw) is not None
            and coordinator.settings.control.site_import_limit_kw is not None
            and 0
            <= snapshot.grid_import_kw
            <= coordinator.settings.control.site_import_limit_kw
            and "grid_import_kw" not in snapshot.stale_fields
            and _number(snapshot.battery_power_kw) is not None
            and abs(snapshot.battery_power_kw) <= 0.25
            and "battery_power_kw" not in snapshot.stale_fields
        )
        # A temporary commissioning/data failure is not a request to restore
        # an external 100% baseline. Retain only an already protective,
        # independently observed local Self Use floor, with no new writes.
        # Never use this exception to retain Force Charge/Discharge or bypass
        # explicit release, outage, overload, event or version/binding gates.
        frozen_paid_idle_floor = None
        if (
            not decision.commands_permitted
            and decision.reason
            in {
                "Control-critical commissioning evidence is not ready",
                "Current KEMS control plan is not fresh and safe",
                "KEMS preflight suite is not fully passing",
            }
            and high_rollback_floor_recovery
            and ordinary_delivery_window
            and self._owned
            and self._last_applied_action == "self_use"
            and not self._commissioning_restore_pending
            and binding_ready
            and version_matches
            and not paid_activation_baseline_blocked
            and control.operating_mode == "control"
            and coordinator.settings.control.control_enabled
            and coordinator.settings.control.commissioned
            and not coordinator.settings.control.emergency_stop
            and control.grid_available
            and not control.island_mode_active
            and not control.eps_critical
            and not control.site_import_limit_exceeded
            and not control.alpha969_routing_shadow_only
            and control.desired_work_mode == "Self Use"
            and control.desired_battery_export_power_kw <= 0.001
            and control.ev_grid_guard_status == "inactive"
            and not physical_grid_dispatch_blocked(snapshot)
            and (entities.get("work_mode") or {}).get("normalised_observation")
            == "Self Use"
            and independent_floor_entity is not None
        ):
            floor_state = self._hass.states.get(independent_floor_entity)
            floor_reported_at = getattr(floor_state, "last_reported", None)
            now = datetime.now(UTC)
            if (
                isinstance(floor_reported_at, datetime)
                and floor_reported_at.utcoffset() is not None
                and 0 <= (now - floor_reported_at).total_seconds() <= 120
            ):
                config = coordinator.settings.control
                frozen_paid_idle_floor = retain_paid_idle_protection_floor(
                    snapshot,
                    observed_floor=_number(floor_state.state),
                    site_limit_kw=config.site_import_limit_kw,
                    positive_is_discharge=config.battery_power_positive_is_discharge,
                )
        self._operational_rollback_rejection_reason = (
            "binding_or_version_or_baseline_not_ready"
        )
        operational_rollback_qualified = bool(
            binding_ready
            and version_matches
            and not paid_activation_baseline_blocked
            and self._qualified_household_rollback(
                entities,
                coordinator,
                control,
                snapshot,
                ordinary_window=ordinary_delivery_window,
                ev_connected=ev_connected,
            )
        )
        if (
            operational_rollback_qualified
            and decision.commands_permitted
            and decision.action == "self_use"
            and (
                not getattr(self, "_operational_rollback_verified_at", None)
                or not self._status.get("operational_rollback_currently_qualified")
            )
        ):
            qualified_at = datetime.now(UTC).isoformat()
            self._operational_rollback_verified_at = qualified_at
            self._operational_rollback_last_qualified_at = qualified_at
            await self._async_save()
        frozen_operational_rollback = bool(
            operational_rollback_qualified
            and not decision.commands_permitted
            and decision.reason
            in {
                "Control-critical commissioning evidence is not ready",
                "Current KEMS control plan is not fresh and safe",
                "KEMS preflight suite is not fully passing",
            }
        )
        hold_grace_unverified = bool(
            ev_hold_source_grace_active
            and ev_hold_floor_percent is not None
            and not frozen_ev_hold
            and self._owned
            and self._last_applied_action == "self_use"
            and no_paid_export_mode
            and ev_connected is not False
            and control.operating_mode == "control"
            and bool(coordinator.settings.control.control_enabled)
            and bool(coordinator.settings.control.commissioned)
            and not bool(coordinator.settings.control.emergency_stop)
            and not bool(control.island_mode_active)
            and bool(control.grid_available)
        )

        # A normal paid-policy handover is not a relinquishment of ownership.
        # In the field, an old Back-up/100% restore target was replayed after
        # preparation export even though live paid idle Self Use was authorised.
        # Keep that original external baseline for a genuine release, but do
        # not reapply it while the current reviewed daytime policy owns control.
        ev_status_id = getattr(
            getattr(coordinator, "entities", None), "ev_status", None
        )
        ev_status_state = (
            self._hass.states.get(ev_status_id)
            if isinstance(ev_status_id, str) and ev_status_id
            else None
        )
        active_policy_handoff = bool(
            self._commissioning_restore_pending
            and self._owned
            and self._last_applied_action == "self_use"
            and (
                self._previous_work_mode == "Back-up"
                or self._previous_work_mode == "Self Use"
            )
            and _number(self._previous_min_soc_on_grid) is not None
            and 10.0 <= self._previous_min_soc_on_grid <= 100.0
            and not no_paid_export_mode
            and not commissioning_export_test
            and not force_restore
            and not cheap_period_confirmed
            and not power_down_export_authorised
            and not snapshot.saving_session_active
            and not happy_hour_charge_authorised
            and not happy_hour_house_grid_hold_authorised
            and not hold_only_ev_active
            and not ev_hold_source_grace_active
            and ev_hold_floor_percent is None
            and decision.commands_permitted
            and decision.action == "self_use"
            and decision.reason
            == "Paid-export idle Self Use is inside the bounded live scope"
            and decision.min_soc_on_grid_percent is not None
            and 10.0 <= decision.min_soc_on_grid_percent <= 15.0
            and control.plan_safe
            and control.data_fresh
            and control.grid_available
            and not control.island_mode_active
            and not control.eps_critical
            and not control.site_import_limit_exceeded
            and control.ev_grid_guard_status == "inactive"
            and control.desired_battery_export_power_kw <= 0.001
            and ev_status_state is not None
            and (
                (
                    str(ev_status_state.state).strip().lower()
                    in {"unplugged", "disconnected"}
                    and ev_connected is False
                    and snapshot.ev_connected is False
                )
                or (bridge_paused_verified and ev_connected is True)
                or (
                    str(ev_status_state.state).strip().lower()
                    in {"finished", "completed"}
                    and ev_connected is True
                    and snapshot.ev_connected is True
                    and decision.min_soc_on_grid_percent == 15.0
                )
            )
            and snapshot.ev_charging is False
            and _number(snapshot.ev_power_kw) is not None
            and abs(float(snapshot.ev_power_kw)) <= 0.05
            and snapshot.ev_power_age_seconds is not None
            and 0 <= snapshot.ev_power_age_seconds <= 90
            and "ev_power_kw" not in snapshot.stale_fields
            and minimum_min_soc_on_grid is not None
            and minimum_min_soc_on_grid <= 10.05
            and effective_export_limit_kw is not None
            and self._previous_export_power_limit_w is not None
            and 0.0
            <= self._previous_export_power_limit_w
            <= effective_export_limit_kw * 1000.0
            and self._previous_force_discharge_power_kw is not None
            and 0.0
            <= self._previous_force_discharge_power_kw
            <= coordinator.settings.control.max_discharge_kw
        )
        active_policy_handoff_verified = False
        overload_charge_stop_attempted = False
        overload_charge_stop_mode_acknowledged = False
        # An actual overload veto remains active. The only exceptional
        # operation is stopping an already-owned Force Charge while keeping
        # the independently proven overnight 100% floor unchanged.
        overload_stop_at = datetime.now(UTC)
        overload_floor = (
            self._hass.states.get(independent_floor_entity)
            if independent_floor_entity
            else None
        )
        overload_floor_reported = getattr(overload_floor, "last_reported", None)
        overload_floor_fresh = bool(
            overload_floor is not None
            and _number(overload_floor.state) == 100.0
            and overload_floor.attributes.get("unit_of_measurement") == "%"
            and (
                (
                    isinstance(overload_floor_reported, datetime)
                    and overload_floor_reported.utcoffset() is not None
                    and 0
                    <= (overload_stop_at - overload_floor_reported).total_seconds()
                    <= 60
                )
                or native_min_soc_readback_verified(
                    snapshot,
                    readback_entity_id=independent_floor_entity,
                    observed_floor=overload_floor.state,
                    last_write_at=self._last_write_at,
                    now=overload_stop_at,
                    expected_floor=100.0,
                )
            )
        )
        overload_mode_entity = self._entity_id(entities, "work_mode")
        overload_mode_state = (
            self._hass.states.get(overload_mode_entity)
            if overload_mode_entity
            else None
        )
        overload_stop_candidate = bool(
            not decision.commands_permitted
            and decision.reason == "Current KEMS control plan is not fresh and safe"
            and self._owned
            and self._last_applied_action == "force_charge"
            and self._last_verified_min_soc_on_grid == 100.0
            and observed_min_soc == 100.0
            and overload_floor_fresh
            and overload_mode_state is not None
            and overload_mode_state.state == "Force Charge"
            and (entities.get("work_mode") or {}).get("normalised_observation")
            == "Force Charge"
            and binding_ready
            and version_matches
            and technical_ready
            and control.data_fresh
            and control.preflight_total > 0
            and control.preflight_passed == control.preflight_total
            and control.operating_mode == "control"
            and coordinator.settings.control.control_enabled
            and coordinator.settings.control.commissioned
            and not coordinator.settings.control.emergency_stop
            and not control.island_mode_active
            and control.grid_available
            and not control.eps_critical
            and not control.alpha969_routing_shadow_only
            and not physical_grid_dispatch_blocked(snapshot)
            and native_grid_recovery_verified(snapshot, now=overload_stop_at)
            and control.site_import_limit_exceeded
            and control.operating_reason
            in {
                "awaiting_export_tariff_charge",
                "confirmed_cheap_charge",
                "agile_rolling_cheap_charge",
            }
            and control.desired_work_mode == "No change"
            and control.blocked_reason
            == "Regular cheap-period physical site-import safety veto"
            and control.desired_charge_power_kw == 0.0
            and not control.desired_grid_export_allowed
            and control.desired_battery_export_power_kw == 0.0
            and cheap_period_confirmed
            and snapshot.cheap_period_confirmed
            and snapshot.off_peak is True
            and isinstance(snapshot.offpeak_end, datetime)
            and snapshot.offpeak_end.utcoffset() is not None
            and snapshot.offpeak_end > overload_stop_at + timedelta(seconds=30)
            and not snapshot.tariff_stale_fields
            and not snapshot.saving_session_active
            and not happy_hour_charge_authorised
            and not happy_hour_house_grid_hold_authorised
            and not power_down_export_authorised
            and not commissioning_export_test
            and not force_restore
            and not self._commissioning_restore_pending
            and measured_charge_shedding_candidate(
                snapshot,
                site_limit_kw=coordinator.settings.control.site_import_limit_kw,
                positive_is_discharge=(
                    coordinator.settings.control.battery_power_positive_is_discharge
                ),
                now=overload_stop_at,
            )
        )

        # End a KEMS-owned grid charge before attempting a lower floor,
        # export dispatch or the potentially delayed EV-hold readback.
        # This narrow stop-only handover retains the independently verified
        # 100% floor; it does not grant general dispatch authority.
        boundary_stop_candidate = bool(
            self._owned
            and self._last_applied_action == "force_charge"
            and observed_min_soc == 100.0
            and overload_floor_fresh
            and overload_mode_state is not None
            and overload_mode_state.state == "Force Charge"
            and (entities.get("work_mode") or {}).get("normalised_observation")
            == "Force Charge"
            and binding_ready
            and version_matches
            and technical_ready
            and control.operating_mode == "control"
            and coordinator.settings.control.control_enabled
            and coordinator.settings.control.commissioned
            and not coordinator.settings.control.emergency_stop
            and control.grid_available
            and not control.island_mode_active
            and not control.eps_critical
            and not control.alpha969_routing_shadow_only
            and not physical_grid_dispatch_blocked(snapshot)
            and native_grid_recovery_verified(snapshot, now=overload_stop_at)
            and not happy_hour_charge_authorised
            and not happy_hour_house_grid_hold_authorised
            and not power_down_export_authorised
            and not snapshot.saving_session_active
            and not force_restore
            and not commissioning_export_test
            and not self._commissioning_restore_pending
            and (
                regular_window_expired()
                or (
                    snapshot.off_peak is False
                    and not cheap_period_confirmed
                    and not snapshot.cheap_period_confirmed
                    and "off_peak" not in snapshot.tariff_stale_fields
                )
            )
        )
        boundary_stop_attempted = False
        boundary_stop_mode_acknowledged = False
        if boundary_stop_candidate:
            boundary_stop_attempted = True
            boundary_stop_mode_acknowledged = bool(
                await self._async_select(overload_mode_entity, "Self Use", writes)
                and await self._async_wait_state(overload_mode_entity, "Self Use")
            )
            if boundary_stop_mode_acknowledged:
                self._last_applied_action = "self_use"
                applied = True
                await self._async_save()
            reason = (
                "Cheap-period exit: Self Use acknowledged, 100% floor retained; "
                "fresh physical delivery scan required"
                if boundary_stop_mode_acknowledged
                else "Cheap-period exit: stop-only mode change pending retry"
            )
            self._last_write_result = reason
            decision = FoxESSControlDecision(
                backend_available=decision.backend_available,
                commands_permitted=False,
                action="none",
                reason=reason,
                min_soc_on_grid_percent=100.0,
            )
        elif paid_activation_baseline_blocked:
            self._last_write_result = (
                "Paid Agile blocked: stored Feed-in First rollback baseline "
                "cannot be safely verified against the live KH7"
            )
            reason = self._last_write_result
            decision = FoxESSControlDecision(
                backend_available=decision.backend_available,
                commands_permitted=False,
                action="none",
                reason=reason,
            )
        elif (
            regular_window_expired()
            and decision.commands_permitted
            and decision.action in {"self_use", "force_charge"}
            and not force_restore
            and not commissioning_export_test
            and not power_down_export_authorised
        ):
            # Do not start a new command from the expired plan, or restore
            # an old lower EV-protective floor. Stop only a currently observed,
            # KEMS-owned Force Charge, then ask for a fresh normal policy.
            expired_regular_window = True
            work_mode_entity = self._entity_id(entities, "work_mode")
            if (
                self._owned
                and work_mode_entity is not None
                and (entities.get("work_mode") or {}).get("normalised_observation")
                == "Force Charge"
            ):
                applied = bool(
                    await self._async_select(work_mode_entity, "Self Use", writes)
                    and await self._async_wait_state(work_mode_entity, "Self Use")
                )
                if applied:
                    self._last_applied_action = "self_use"
                    await self._async_save()
            reason = "Regular cheap window expired; fresh policy required"
            self._last_write_result = reason
            decision = FoxESSControlDecision(
                backend_available=decision.backend_available,
                commands_permitted=False,
                action="none",
                reason=reason,
            )
        elif frozen_operational_rollback:
            self._last_write_result = (
                "Temporary authority loss: retaining verified household Self Use/10% "
                "without writes or external rollback"
            )
            reason = self._last_write_result
        elif frozen_paid_idle_floor is not None:
            self._last_write_result = (
                "Temporary authority loss: retaining independently observed "
                "paid idle Self Use floor without hardware writes"
            )
            reason = self._last_write_result
        elif frozen_regular_overnight:
            self._last_write_result = (
                "Regular overnight: preserving verified 100% Self Use hold "
                "without new writes during temporary loss of charge authority"
            )
            reason = self._last_write_result
        elif frozen_ev_hold:
            self._last_write_result = (
                "Alpha9.75 transient readiness loss: preserving only a "
                "physically verified EV MinSOC hold without new writes"
            )
            reason = (
                f"{reason}; verified "
                + (
                    "observed Ohme "
                    if observed_ohme_hold_active
                    else (
                        "pending Intelligent "
                        if pending_intelligent_ev_hold_active
                        else ""
                    )
                )
                + f"EV hold frozen at {float(ev_hold_floor_percent):.1f}% "
                "until telemetry recovers or release authority becomes explicit"
            )
        elif hold_grace_unverified:
            self._last_write_result = (
                "Alpha9.75 source uncertainty grace: EV hold is not physically "
                "verified, so KEMS is issuing no write and claiming no protection"
            )
            reason = (
                f"{reason}; source uncertainty grace retained without writes "
                "because the latched EV hold is not physically verified"
            )
        elif _idle_pending_restore_safe(
            pending=self._commissioning_restore_pending,
            owned=self._owned,
            last_action=self._last_applied_action,
            commands_permitted=decision.commands_permitted,
            decision_action=decision.action,
            requested_export_kw=control.desired_battery_export_power_kw,
            cheap_period_confirmed=cheap_period_confirmed,
            commissioning_export_test=commissioning_export_test,
            ev_hold_active=bool(
                ev_hold_floor_percent is not None
                or ev_hold_source_grace_active
                or hold_only_ev_active
            ),
            happy_hour_active=bool(
                happy_hour_charge_authorised or happy_hour_house_grid_hold_authorised
            ),
            power_down_active=bool(
                power_down_export_authorised
                or getattr(snapshot, "saving_session_active", False)
            ),
            active_policy_handoff=active_policy_handoff,
        ):
            # Restoration previously started (e.g. at the end of a physical
            # Force Discharge), but commissioning resumed normal Self Use before
            # a second distinct readback scan. Complete that original rollback
            # safely instead of indefinitely blocking the update orchestrator.
            # Do not take new ownership or issue the next planned command in
            # the same scan, even if the existing restoration succeeds.
            restored = await self._async_restore(
                entities,
                writes,
                verify_physical_baseline=True,
            )
            applied = restored
            reason = (
                "Pending FoxESS restoration verified; defer new control until "
                "the next scan"
                if restored
                else "Pending FoxESS restoration awaits physical baseline readback"
            )
            decision = FoxESSControlDecision(
                backend_available=decision.backend_available,
                commands_permitted=False,
                action="release",
                reason=reason,
                min_soc_on_grid_percent=decision.min_soc_on_grid_percent,
            )
        elif overload_stop_candidate:
            overload_charge_stop_attempted = True
            # Use the reviewed mode writer, never an import-limit or floor
            # write. Do not grant normal dispatch authority or resume Ohme.
            stopped = bool(
                not regular_window_expired()
                and await self._async_select(overload_mode_entity, "Self Use", writes)
                and await self._async_wait_state(overload_mode_entity, "Self Use")
            )
            floor_after = self._hass.states.get(independent_floor_entity)
            overload_charge_stop_mode_acknowledged = bool(
                stopped
                and floor_after is not None
                and _number(floor_after.state) == 100.0
            )
            if overload_charge_stop_mode_acknowledged:
                self._last_applied_action = "self_use"
                applied = True
                reason = (
                    "Site import overload: Self Use acknowledged, retained "
                    "100% overnight floor; fresh physical scan required"
                )
                self._last_write_result = reason
                await self._async_save()
            else:
                # Unverified stop must retain the original safe release path.
                applied = await self._async_restore(entities, writes)
                reason = "Site import overload: stop-only transition not verified"
            decision = FoxESSControlDecision(
                backend_available=decision.backend_available,
                commands_permitted=False,
                action=(
                    "none" if overload_charge_stop_mode_acknowledged else "release"
                ),
                reason=reason,
                min_soc_on_grid_percent=100.0,
            )
        elif not decision.commands_permitted:
            if self._owned:
                applied = await self._async_restore(
                    entities,
                    writes,
                    verify_physical_baseline=bool(
                        commissioning_export_test
                        or force_restore
                        or self._commissioning_restore_pending
                        or self._last_applied_action == "force_discharge"
                    ),
                )
                if not applied:
                    reason = f"{reason}; KEMS-owned state restore is pending"
        else:
            owned, ownership_reason = await self._async_take_ownership(entities)
            if owned and export_authority_active:
                owned, ownership_reason = (
                    await self._async_complete_paid_export_baseline(entities)
                )
            if not owned:
                decision = FoxESSControlDecision(
                    backend_available=decision.backend_available,
                    commands_permitted=False,
                    action="none",
                    reason=ownership_reason,
                    min_soc_on_grid_percent=decision.min_soc_on_grid_percent,
                )
                reason = ownership_reason
                if self._owned:
                    await self._async_restore(
                        entities,
                        writes,
                        verify_physical_baseline=bool(
                            commissioning_export_test
                            or force_restore
                            or self._commissioning_restore_pending
                            or self._last_applied_action == "force_discharge"
                        ),
                    )
            else:
                work_mode_entity = self._entity_id(entities, "work_mode")
                charge_power_entity = self._entity_id(
                    entities,
                    "force_charge_power",
                )
                min_soc_entity = self._entity_id(entities, "min_soc_on_grid")
                force_discharge_entity = self._entity_id(
                    entities,
                    "force_discharge_power",
                )
                export_limit_entity = self._entity_id(
                    entities,
                    "export_power_limit",
                )
                paid_entities_missing = bool(
                    export_authority_active
                    and (force_discharge_entity is None or export_limit_entity is None)
                )
                if (
                    work_mode_entity is None
                    or charge_power_entity is None
                    or min_soc_entity is None
                    or paid_entities_missing
                ):
                    reason = "Reviewed FoxESS write entities disappeared before write"
                    decision = FoxESSControlDecision(
                        backend_available=False,
                        commands_permitted=False,
                        action="none",
                        reason=reason,
                    )
                    await self._async_restore(
                        entities,
                        writes,
                        verify_physical_baseline=bool(
                            commissioning_export_test
                            or force_restore
                            or self._commissioning_restore_pending
                            or self._last_applied_action == "force_discharge"
                        ),
                    )
                else:
                    # Hardware floor may be 10% for ordinary household
                    # Self Use only when the EV sensor explicitly says
                    # unplugged. Unknown/unavailable must NOT lower the floor,
                    # even though those statuses do not block paid export.
                    ev_status_id = getattr(
                        getattr(coordinator, "entities", None), "ev_status", None
                    )
                    ev_status_state = (
                        self._hass.states.get(ev_status_id)
                        if isinstance(ev_status_id, str) and ev_status_id
                        else None
                    )
                    ev_confirmed_unplugged = bool(
                        ev_status_state is not None
                        and str(ev_status_state.state).strip().lower()
                        in {"unplugged", "disconnected"}
                    )
                    household_floor_authorised = bool(
                        not no_paid_export_mode
                        and not cheap_period_confirmed
                        and not power_down_export_authorised
                        and not happy_hour_charge_authorised
                        and not happy_hour_house_grid_hold_authorised
                        and not pending_intelligent_ev_hold_active
                        and not observed_ohme_hold_active
                        and not ev_hold_source_grace_active
                        and ev_hold_floor_percent is None
                        and ev_connected is False
                        and snapshot.ev_connected is False
                        and snapshot.ev_charging is False
                        and _number(snapshot.ev_power_kw) is not None
                        and abs(float(snapshot.ev_power_kw)) <= 0.05
                        and control.ev_grid_guard_status == "inactive"
                        and ev_confirmed_unplugged
                        and minimum_min_soc_on_grid is not None
                        and minimum_min_soc_on_grid <= 10.05
                        and control.desired_battery_export_power_kw <= 0.001
                    )
                    if bridge_paused_verified:
                        # Pause/readback may pre-arm earlier, but the physical
                        # 10% household floor is only requested near 15%.
                        soc_for_house_floor = _number(snapshot.battery_soc)
                        household_floor_authorised = bool(
                            soc_for_house_floor is not None
                            and (
                                high_rollback_floor_recovery
                                or soc_for_house_floor
                                <= float(
                                    coordinator.settings.control.normal_reserve_percent
                                )
                                + 0.5
                            )
                        )
                    # Recheck after the asynchronous bridge preparation. A
                    # changed or stale charger observation cannot lower a floor.
                    connected_idle_floor_authorised = bool(
                        connected_idle_floor_candidate and fresh_connected_idle()
                    )
                    household_floor_authorised = (
                        household_floor_authorised or connected_idle_floor_authorised
                    )
                    # Keep the legacy handoff for other explicitly non-charging
                    # cases until their restart/ownership migration is qualified.
                    regular_daytime_floor_authorised = bool(
                        not connected_idle_floor_authorised
                        and not no_paid_export_mode
                        and not cheap_period_confirmed
                        and not power_down_export_authorised
                        and not happy_hour_charge_authorised
                        and not happy_hour_house_grid_hold_authorised
                        and not hold_only_ev_active
                        and not ev_hold_source_grace_active
                        and ev_hold_floor_percent is None
                        and control.ev_grid_guard_status == "inactive"
                        and ev_status_state is not None
                        and str(ev_status_state.state).strip().lower()
                        in {"finished", "completed", "unplugged", "disconnected"}
                        and snapshot.ev_charging is False
                        and _number(snapshot.ev_power_kw) is not None
                        and abs(float(snapshot.ev_power_kw)) <= 0.05
                        and snapshot.ev_power_age_seconds is not None
                        and 0 <= snapshot.ev_power_age_seconds <= 90
                        and "ev_power_kw" not in snapshot.stale_fields
                        and minimum_min_soc_on_grid is not None
                        and minimum_min_soc_on_grid <= 10.05
                        and control.desired_battery_export_power_kw <= 0.001
                        and decision.action == "self_use"
                    )
                    if (
                        high_rollback_floor_recovery
                        and not no_paid_export_mode
                        and not cheap_period_confirmed
                        and not force_restore
                        and not commissioning_export_test
                        and not power_down_export_authorised
                        and not happy_hour_charge_authorised
                        and not happy_hour_house_grid_hold_authorised
                        and not snapshot.saving_session_active
                        and not hold_only_ev_active
                        and not ev_hold_source_grace_active
                        and ev_hold_floor_percent is None
                        and decision.commands_permitted
                        and decision.action == "self_use"
                        and control.plan_safe
                        and control.data_fresh
                        and control.grid_available
                        and not control.island_mode_active
                        and not control.eps_critical
                        and not control.site_import_limit_exceeded
                        and control.ev_grid_guard_status == "inactive"
                        and control.desired_battery_export_power_kw <= 0.001
                        and not bridge_paused_verified
                        and not regular_daytime_floor_authorised
                        and not household_floor_authorised
                        and minimum_min_soc_on_grid is not None
                        and minimum_min_soc_on_grid <= 15.0
                        and independent_floor_entity is not None
                    ):
                        floor_state = self._hass.states.get(independent_floor_entity)
                        floor_reported_at = getattr(floor_state, "last_reported", None)
                        now = datetime.now(UTC)
                        if (
                            isinstance(floor_reported_at, datetime)
                            and floor_reported_at.utcoffset() is not None
                            and 0 <= (now - floor_reported_at).total_seconds() <= 120
                        ):
                            config = coordinator.settings.control
                            discharge_positive = (
                                config.battery_power_positive_is_discharge
                            )
                            physical_floor = _number(floor_state.state)
                            # New targets require confirmed idle EV evidence.
                            if (
                                ev_connected is True
                                and ev_status_state is not None
                                and str(ev_status_state.state).strip().lower()
                                in {"plugged_in", "plugged in", "paused"}
                            ):
                                paid_idle_protection_floor = (
                                    bounded_paid_idle_protection_floor(
                                        snapshot,
                                        observed_floor=physical_floor,
                                        site_limit_kw=config.site_import_limit_kw,
                                        positive_is_discharge=discharge_positive,
                                    )
                                )
                            # Loss of Ohme evidence does not invalidate a
                            # currently protective, physically proven bus hold.
                            # This branch cannot authorise a new floor target.
                            if (
                                paid_idle_protection_floor is None
                                and self._owned
                                and self._last_applied_action == "self_use"
                                and not self._commissioning_restore_pending
                                and (entities.get("work_mode") or {}).get(
                                    "normalised_observation"
                                )
                                == "Self Use"
                            ):
                                paid_idle_protection_floor = (
                                    retain_paid_idle_protection_floor(
                                        snapshot,
                                        observed_floor=physical_floor,
                                        site_limit_kw=config.site_import_limit_kw,
                                        positive_is_discharge=discharge_positive,
                                    )
                                )
                                paid_idle_protection_retained = (
                                    paid_idle_protection_floor is not None
                                )
                    effective_min_soc = resolve_live_min_soc_on_grid(
                        decision,
                        cheap_period_confirmed=cheap_period_confirmed,
                        previous_min_soc_on_grid=self._previous_min_soc_on_grid,
                        paid_idle_protection_floor_percent=paid_idle_protection_floor,
                        paid_idle_household_10_percent_authorised=(
                            household_floor_authorised
                        ),
                        pending_intelligent_ev_hold_active=(hold_only_ev_active),
                        regular_daytime_floor_authorised=(
                            regular_daytime_floor_authorised
                        ),
                        happy_hour_house_grid_hold_authorised=(
                            happy_hour_house_grid_hold_authorised
                        ),
                    )
                    ev_restart_floor_target = _cheap_ev_restart_protective_floor(
                        cheap_period_confirmed=cheap_period_confirmed,
                        ev_connected=ev_connected,
                        observed_ev_connected=snapshot.ev_connected,
                        battery_soc=snapshot.battery_soc,
                        action=decision.action,
                        commands_permitted=decision.commands_permitted,
                        active_session=bool(
                            snapshot.saving_session_active
                            or power_down_export_authorised
                            or happy_hour_charge_authorised
                            or happy_hour_house_grid_hold_authorised
                        ),
                    )
                    if (
                        cheap_period_confirmed
                        and snapshot.off_peak is True
                        and decision.action in {"self_use", "force_charge"}
                        and decision.min_soc_on_grid_percent == 100.0
                        and control.operating_reason
                        in {
                            "awaiting_export_tariff_charge",
                            "confirmed_cheap_charge",
                            "agile_rolling_cheap_charge",
                        }
                    ):
                        # Reuse the existing independent floor-readback and
                        # no-rollback handover path even with no EV connected.
                        ev_restart_floor_target = 100.0
                    if (
                        happy_hour_house_grid_hold_authorised
                        and decision.action in {"self_use", "force_charge"}
                        and decision.min_soc_on_grid_percent == 100.0
                    ):
                        # Use the same independently verified 100% floor path
                        # for both whole-home cheap periods, including full SOC.
                        ev_restart_floor_target = 100.0
                    if ev_restart_floor_target is not None:
                        effective_min_soc = max(
                            float(effective_min_soc or 0.0),
                            ev_restart_floor_target,
                        )
                    # Return from paid export to Self Use BEFORE lowering the
                    # hardware reserve to 10%. Lowering it in Force Discharge
                    # would temporarily remove the 15% paid-export protection.
                    household_floor_transition = bool(
                        (household_floor_authorised or regular_daytime_floor_authorised)
                        and not cheap_period_confirmed
                        and decision.commands_permitted
                        and decision.action == "self_use"
                        and effective_min_soc is not None
                        and abs(float(effective_min_soc) - 10.0) <= 0.05
                        and control.desired_battery_export_power_kw <= 0.001
                    )
                    if paid_idle_protection_retained:
                        # The existing physical hold is the entire authority:
                        # do not issue a new number command on stale EV data.
                        daytime_reserve_transition = True
                        daytime_reserve_mode_verified = True
                        min_soc_ok = True
                    elif household_floor_transition:
                        household_mode_verified = await self._async_select(
                            work_mode_entity, "Self Use", writes
                        )
                        if household_mode_verified:
                            household_mode_verified = await self._async_wait_state(
                                work_mode_entity, "Self Use"
                            )
                        if not household_mode_verified:
                            self._household_floor_status = "self_use_not_verified"
                            self._last_write_result = (
                                "Household 10% withheld: FoxESS Self Use "
                                "not verified; preserve export reserve"
                            )
                            min_soc_ok = False
                        elif (
                            connected_idle_floor_authorised
                            and not fresh_connected_idle()
                        ):
                            min_soc_ok = False
                            self._household_floor_status = "ev_idle_proof_changed"
                            self._last_write_result = (
                                "Household 10% withheld: fresh EV idle proof changed"
                            )
                        else:
                            readback_entity = self._observation_entity_id(
                                entities, "min_soc_on_grid"
                            )
                            readback_state = (
                                self._hass.states.get(readback_entity)
                                if readback_entity is not None
                                else None
                            )
                            readback = _number(
                                readback_state.state
                                if readback_state is not None
                                else None
                            )
                            if readback is not None and abs(readback - 10.0) <= 0.05:
                                min_soc_ok = True
                                household_floor_verified = True
                                self._household_floor_retry_at = None
                                self._household_floor_status = "verified_10_percent"
                            elif (
                                getattr(self, "_household_floor_retry_at", None)
                                is not None
                                and datetime.now(UTC) < self._household_floor_retry_at
                            ):
                                min_soc_ok = False
                                household_floor_retry_throttled = True
                                self._household_floor_status = "retry_throttled"
                                self._last_write_result = (
                                    "Household 10% readback unverified; "
                                    "retry rate-limited in Self Use"
                                )
                            else:
                                min_soc_ok = await self._async_number(
                                    min_soc_entity,
                                    10.0,
                                    writes,
                                    tolerance=0.05,
                                    force_write=True,
                                )
                                if min_soc_ok:
                                    min_soc_ok = await self._async_wait_number(
                                        entities,
                                        "min_soc_on_grid",
                                        10.0,
                                        tolerance=0.05,
                                    )
                                household_floor_verified = bool(min_soc_ok)
                                if household_floor_verified:
                                    self._household_floor_retry_at = None
                                    self._household_floor_status = "verified_10_percent"
                                else:
                                    self._household_floor_retry_at = datetime.now(
                                        UTC
                                    ) + timedelta(seconds=120)
                                    self._household_floor_status = "readback_unverified"
                                    self._last_write_result = (
                                        "Household 10% requested after verified "
                                        "Self Use, but independent FoxESS "
                                        "Min SoC (On Grid) sensor did not "
                                        "confirm 10%; retry in 120 seconds"
                                    )
                    elif (
                        regular_daytime_floor_authorised and effective_min_soc == 15.0
                    ) or paid_idle_protection_floor is not None:
                        # The ordinary daytime reserve is a policy handover,
                        # not a request to relinquish ownership. A delayed
                        # register readback must not restore Back-up/100%.
                        daytime_reserve_transition = True
                        floor_target = float(effective_min_soc)
                        daytime_reserve_mode_verified = await self._async_select(
                            work_mode_entity, "Self Use", writes
                        )
                        if daytime_reserve_mode_verified:
                            daytime_reserve_mode_verified = (
                                await self._async_wait_state(
                                    work_mode_entity, "Self Use"
                                )
                            )
                        min_soc_ok = False
                        if daytime_reserve_mode_verified and independent_floor_entity:
                            physical_state = self._hass.states.get(
                                independent_floor_entity
                            )
                            physical_floor = _number(
                                physical_state.state
                                if physical_state is not None
                                else None
                            )
                            if physical_floor is not None:
                                min_soc_ok = await self._async_number(
                                    min_soc_entity,
                                    floor_target,
                                    writes,
                                    tolerance=0.05,
                                    force_write=abs(physical_floor - floor_target)
                                    > 0.05,
                                )
                                if min_soc_ok:
                                    min_soc_ok = await self._async_wait_number(
                                        entities,
                                        "min_soc_on_grid",
                                        floor_target,
                                        tolerance=0.05,
                                    )
                        daytime_reserve_readback_pending = bool(
                            daytime_reserve_mode_verified and not min_soc_ok
                        )
                        if daytime_reserve_readback_pending:
                            self._last_write_result = (
                                "Daytime reserve awaits independent readback; "
                                "retain Self Use ownership and retry"
                            )
                    elif (
                        observed_ohme_hold_active
                        and not cheap_period_confirmed
                        and decision.action == "self_use"
                        and effective_min_soc is not None
                    ):
                        # Extra EV sessions reuse Self Use and the existing
                        # latched floor, never Force Charge. A command echo
                        # is not physical proof of battery protection.
                        observed_hold_floor_verified = False
                        if independent_floor_entity is not None:
                            physical_state = self._hass.states.get(
                                independent_floor_entity
                            )
                            physical_floor = _number(
                                physical_state.state
                                if physical_state is not None
                                else None
                            )
                            if physical_floor is not None:
                                observed_hold_floor_verified = bool(
                                    await self._async_number(
                                        min_soc_entity,
                                        effective_min_soc,
                                        writes,
                                        tolerance=0.05,
                                        force_write=abs(
                                            physical_floor - effective_min_soc
                                        )
                                        > 0.05,
                                    )
                                    and await self._async_wait_number(
                                        entities,
                                        "min_soc_on_grid",
                                        effective_min_soc,
                                        tolerance=0.05,
                                    )
                                )
                        min_soc_ok = observed_hold_floor_verified
                        observed_hold_readback_pending = not min_soc_ok
                        if observed_hold_readback_pending:
                            self._last_write_result = (
                                "Measured EV hold awaits independent MinSOC "
                                "readback; no physical isolation claim"
                            )
                    elif (
                        decision.action == "force_discharge"
                        and planned_discharge is None
                    ):
                        # Reject an infeasible export before touching MinSOC.
                        # Do not write 15% only to immediately roll back to 100%.
                        min_soc_ok = False
                        self._last_write_result = (
                            "Paid export held: insufficient verified physical "
                            "headroom for net grid-export direction proof"
                        )
                    elif effective_min_soc is None:
                        self._last_write_result = (
                            "Cannot preserve pre-KEMS Min SoC-on-grid "
                            "outside cheap period"
                        )
                        min_soc_ok = False
                    else:
                        min_soc_ok = await self._async_number(
                            min_soc_entity,
                            effective_min_soc,
                            writes,
                            tolerance=0.05,
                        )
                    # A successful service call is not evidence that FoxESS
                    # actually raised the floor. Verify physical readback before
                    # leaving Force Charge for connected-EV Self Use.
                    if min_soc_ok and ev_restart_floor_target is not None:
                        min_soc_ok = await self._async_wait_number(
                            entities,
                            "min_soc_on_grid",
                            effective_min_soc,
                            tolerance=0.05,
                        )
                        ev_restart_floor_verified = bool(min_soc_ok)
                        if not min_soc_ok:
                            self._last_write_result = (
                                "Connected EV restart MinSOC not verified: "
                                "retaining existing FoxESS work mode"
                            )
                    action_ok = False
                    if min_soc_ok and decision.action == "self_use":
                        action_ok = (
                            True
                            if paid_idle_protection_retained
                            else (
                                household_mode_verified
                                if household_floor_transition
                                else await self._async_select(
                                    work_mode_entity, "Self Use", writes
                                )
                            )
                        )
                    elif (
                        min_soc_ok
                        and decision.action == "force_charge"
                        and decision.force_charge_power_kw is not None
                    ):
                        power_ok = False
                        if not regular_window_expired():
                            power_ok = await self._async_number(
                                charge_power_entity,
                                float(decision.force_charge_power_kw),
                                writes,
                            )
                        if power_ok and not regular_window_expired():
                            action_ok = await self._async_select(
                                work_mode_entity,
                                "Force Charge",
                                writes,
                            )
                        if regular_window_expired():
                            # A number/mode service or floor readback may have
                            # crossed the boundary. Keep the protective floor
                            # and leave Force Charge before replanning.
                            expired_regular_window = True
                            action_ok = bool(
                                await self._async_select(
                                    work_mode_entity, "Self Use", writes
                                )
                                and await self._async_wait_state(
                                    work_mode_entity, "Self Use"
                                )
                            )
                            reason = (
                                "Regular cheap window expired; fresh policy required"
                            )
                            decision = FoxESSControlDecision(
                                backend_available=decision.backend_available,
                                commands_permitted=action_ok,
                                action="self_use",
                                reason=reason,
                                min_soc_on_grid_percent=effective_min_soc,
                            )
                            self._last_write_result = reason
                    elif (
                        min_soc_ok
                        and decision.action == "force_discharge"
                        and decision.force_discharge_power_kw is not None
                        and decision.export_power_limit_kw is not None
                        and force_discharge_entity is not None
                        and export_limit_entity is not None
                    ):
                        # FoxESS Force Discharge commands AC-interface output,
                        # including solar generation, not battery-only power.
                        # Bound battery contribution by the upstream plan and
                        # total AC/grid export by the physical inverter/DNO caps.
                        stale_fields = set(getattr(snapshot, "stale_fields", ()) or ())
                        requested_discharge = (
                            None
                            if {"house_load_kw", "solar_power_kw"} & stale_fields
                            else _bounded_paid_export_discharge_setpoint(
                                requested_grid_export_kw=(
                                    decision.force_discharge_power_kw
                                ),
                                planned_total_discharge_kw=(
                                    control.desired_total_discharge_power_kw
                                ),
                                observed_house_load_kw=getattr(
                                    snapshot, "house_load_kw", None
                                ),
                                observed_solar_kw=getattr(
                                    snapshot, "solar_power_kw", None
                                ),
                                max_discharge_kw=(
                                    coordinator.settings.control.max_discharge_kw
                                ),
                                inverter_limit_kw=(
                                    coordinator.settings.control.inverter_limit_kw
                                ),
                                effective_export_limit_kw=(
                                    decision.export_power_limit_kw
                                ),
                                staging=not self._paid_export_live_proven,
                            )
                        )
                        export_limit_w = float(decision.export_power_limit_kw) * 1000.0
                        export_limit_ok = False
                        if requested_discharge is None:
                            self._last_write_result = (
                                "Paid export held: insufficient verified physical "
                                "headroom for net grid-export direction proof"
                            )
                        else:
                            export_limit_ok = await self._async_number(
                                export_limit_entity,
                                export_limit_w,
                                writes,
                                tolerance=1.0,
                            )
                        if export_limit_ok:
                            export_limit_ok = await self._async_wait_number(
                                entities,
                                "export_power_limit",
                                export_limit_w,
                                tolerance=1.0,
                            )
                        discharge_ok = False
                        if export_limit_ok:
                            discharge_ok = await self._async_number(
                                force_discharge_entity,
                                requested_discharge,
                                writes,
                                tolerance=0.05,
                            )
                        if discharge_ok:
                            discharge_ok = await self._async_wait_number(
                                entities,
                                "force_discharge_power",
                                requested_discharge,
                                tolerance=0.05,
                            )
                        if discharge_ok:
                            mode_ok = await self._async_select(
                                work_mode_entity,
                                "Force Discharge",
                                writes,
                            )
                            if mode_ok:
                                action_ok = await self._async_wait_state(
                                    work_mode_entity,
                                    "Force Discharge",
                                )
                        if action_ok and not self._paid_export_live_proven:
                            if (
                                getattr(self, "_paid_export_stage_applied_at", None)
                                is None
                                or self._last_applied_action != "force_discharge"
                            ):
                                self._paid_export_stage_applied_at = datetime.now(UTC)
                            self._paid_export_stage_reason = (
                                "Solar-aware 1.0 kW incremental battery-export "
                                "stage applied; awaiting two physical direction samples"
                            )
                    applied = bool(min_soc_ok and action_ok)
                    if (
                        applied
                        and no_paid_export_mode
                        and not commissioning_export_test
                        and decision.action == "self_use"
                    ):
                        paid_restore_ok = (
                            await self._async_restore_paid_export_settings(
                                entities,
                                writes,
                            )
                        )
                        applied = bool(applied and paid_restore_ok)
                    if applied:
                        if self._last_applied_action != decision.action:
                            self._last_applied_action = decision.action
                            self._paid_export_no_delivery_first_at = None
                            self._paid_export_delivery_session_started_at = (
                                datetime.now(UTC)
                                if decision.action == "force_discharge"
                                else None
                            )
                            await self._async_save()
                        if ev_restart_floor_verified and effective_min_soc == 100.0:
                            self._last_verified_min_soc_on_grid = 100.0
                            self._last_verified_min_soc_at = datetime.now(
                                UTC
                            ).isoformat()
                            await self._async_save()
                        if (
                            decision.action == "self_use"
                            and ev_hold_floor_percent is not None
                        ):
                            floor_readback_id = (
                                independent_floor_entity
                                if observed_ohme_hold_active
                                else min_soc_entity
                            )
                            current_state = (
                                self._hass.states.get(floor_readback_id)
                                if floor_readback_id is not None
                                else None
                            )
                            current_min_soc = _number(
                                current_state.state
                                if current_state is not None
                                else None
                            )
                            if (
                                current_min_soc is not None
                                and current_min_soc + 0.05
                                >= float(ev_hold_floor_percent)
                                and (
                                    not observed_ohme_hold_active
                                    or observed_hold_floor_verified
                                )
                            ):
                                self._last_verified_min_soc_on_grid = current_min_soc
                                self._last_verified_min_soc_at = datetime.now(
                                    UTC
                                ).isoformat()
                                await self._async_save()
                        if active_policy_handoff:
                            # Complete only a policy handover, never replace
                            # the original external rollback baseline. Require
                            # the separate pre-write physical readback cycle.
                            paid_settings_ok = (
                                await self._async_restore_paid_export_settings(
                                    entities, writes
                                )
                            )
                            active_policy_handoff_verified = bool(
                                paid_settings_ok
                                and effective_min_soc is not None
                                and _commissioning_restore_readback_matches(
                                    entities,
                                    work_mode="Self Use",
                                    min_soc_on_grid=effective_min_soc,
                                    force_discharge_power_kw=(
                                        self._previous_force_discharge_power_kw
                                    ),
                                    export_power_limit_w=(
                                        self._previous_export_power_limit_w
                                    ),
                                )
                            )
                            if active_policy_handoff_verified:
                                self._commissioning_restore_pending = False
                                await self._async_save()
                        if active_policy_handoff:
                            self._last_write_result = (
                                "Active daytime Self Use handover physically verified"
                                if active_policy_handoff_verified
                                else "Active daytime Self Use handover awaits "
                                "separate physical readback"
                            )
                        elif household_floor_transition and household_floor_verified:
                            self._last_write_result = (
                                "Alpha9.188 household-only 10% Min SoC "
                                "(On Grid) physically verified in Self Use"
                            )
                        elif hold_only_ev_active:
                            hold_label = (
                                "Alpha9.233 observed Ohme EV MinSOC hold"
                                if observed_ohme_hold_active
                                else "Alpha9.76 pending Intelligent EV MinSOC hold"
                            )
                            self._last_write_result = f"{hold_label} " + (
                                "applied" if writes else "already matched"
                            )
                        else:
                            self._last_write_result = (
                                (
                                    "Alpha9.82 bounded paid-export command applied"
                                    if decision.action == "force_discharge"
                                    else "Alpha9.67 bounded FoxESS command applied"
                                )
                                if writes
                                else (
                                    (
                                        "Alpha9.82 bounded paid-export command "
                                        "already matched"
                                    )
                                    if decision.action == "force_discharge"
                                    else (
                                        "Alpha9.67 bounded FoxESS command "
                                        "already matched"
                                    )
                                )
                            )
                    else:
                        decision = FoxESSControlDecision(
                            backend_available=decision.backend_available,
                            commands_permitted=False,
                            action="release",
                            reason=self._last_write_result,
                        )
                        reason = self._last_write_result
                        # If Self Use was independently observed, do not
                        # restore the higher pre-KEMS baseline just because
                        # a 10% readback is pending. This is safe and avoids
                        # erasing an asynchronously accepted 10% command.
                        # Mode verification failures still use safe rollback.
                        if ev_restart_floor_target is None and not (
                            expired_regular_window
                            or (household_floor_transition and household_mode_verified)
                            or (
                                daytime_reserve_transition
                                and daytime_reserve_mode_verified
                            )
                            or (
                                observed_hold_readback_pending
                                and self._owned
                                and self._last_applied_action == "self_use"
                                and (entities.get("work_mode") or {}).get(
                                    "normalised_observation"
                                )
                                == "Self Use"
                            )
                        ):
                            await self._async_restore(
                                entities,
                                writes,
                                verify_physical_baseline=bool(
                                    commissioning_export_test
                                    or force_restore
                                    or self._commissioning_restore_pending
                                    or self._last_applied_action == "force_discharge"
                                ),
                            )
                        # An unsuccessful connected-EV handover must not undo
                        # its protective floor, even when the MinSOC write
                        # succeeded but the mode write did not. Retain the
                        # current hardware state and retry on a later scan.

        # Hardware floor must be raised and read back BEFORE resuming Ohme.
        # An outage-owned pause has a stronger release gate than idle bridging.
        outage_resume_allowed = bool(
            cheap_period_confirmed
            and not regular_cheap_window_expired(snapshot, now=datetime.now(UTC))
            and control.grid_available
            and not control.island_mode_active
            and native_grid_recovery_verified(snapshot, now=datetime.now(UTC))
            and control.data_fresh
            and control.plan_safe
            and control.desired_ev_charging_allowed
            and not snapshot.saving_session_active
            and not power_down_export_authorised
            and not coordinator.settings.control.emergency_stop
            and decision.commands_permitted
            and applied
            and decision.action in {"self_use", "force_charge"}
            and observed_min_soc == 100.0
            and self._last_verified_min_soc_on_grid == 100.0
            and (
                self._ohme_idle_bridge.status.get("outage_pause_verified") is True
                or self._ohme_idle_bridge.status.get("outage_resume_pending") is True
            )
        )
        await self._ohme_idle_bridge.async_restore_if_safe(
            keep_paused=(
                bridge_candidate
                or paid_idle_protection_retained
                or frozen_paid_idle_floor is not None
                or frozen_operational_rollback
                or overload_charge_stop_attempted
                or boundary_stop_attempted
                or not control.grid_available
                or control.island_mode_active
                or bool(coordinator.settings.control.emergency_stop)
            ),
            min_soc_entity=independent_floor_entity,
            battery_soc=snapshot.battery_soc,
            outage_resume_allowed=outage_resume_allowed,
        )

        if decision.action != "force_discharge" or not applied:
            self._paid_export_stage_applied_at = None
        if not self._paid_export_live_proven and (
            decision.action != "force_discharge" or not applied
        ):
            # A new export session cannot inherit a preceding session's
            # partial proof. The full, physically proven latch remains scoped
            # to this HA Core session as before.
            self._paid_export_stage_samples = 0
            self._paid_export_first_sample_at = None
            self._paid_export_last_physical_at = None

        payload = {
            "paid_export_no_delivery_blocked": bool(
                getattr(self, "_paid_export_no_delivery_blocked", False)
            ),
            "paid_export_no_delivery_fallback": bool(
                delivery_fallback_requested and subthreshold_export_household_fallback
            ),
            "high_rollback_floor_recovery": high_rollback_floor_recovery,
            "high_rollback_baseline": high_rollback_baseline,
            "daytime_reserve_readback_pending": daytime_reserve_readback_pending,
            "paid_idle_protection_floor_percent": paid_idle_protection_floor,
            "paid_idle_floor_frozen_during_authority_loss": frozen_paid_idle_floor,
            "paid_idle_protection_retained_without_ev_proof": (
                paid_idle_protection_retained
            ),
            "independent_ohme_floor_readback_available": (
                independent_floor_entity is not None
            ),
            "paid_export_stage_lockout_local_fallback": bool(
                stage_export_lockout
                and delivery_fallback_requested
                and subthreshold_export_household_fallback
                and decision.commands_permitted
                and decision.action == "self_use"
            ),
            "restart_household_ev_unplugged_proven": restart_unplugged_proven,
            "restart_household_fallback": restart_household_fallback,
            "restart_household_fallback_candidate": (
                restart_household_decision is not None
            ),
            "subthreshold_export_household_fallback": (
                subthreshold_export_household_fallback
            ),
            "subthreshold_original_export_kw": (
                original_control.desired_battery_export_power_kw
                if subthreshold_export_household_fallback
                else None
            ),
            "regular_overnight_hold_frozen": frozen_regular_overnight,
            "overload_charge_stop_attempted": overload_charge_stop_attempted,
            "overload_charge_stop_mode_acknowledged": (
                overload_charge_stop_mode_acknowledged
            ),
            "overload_charge_stop_physical_delivery_verified": False,
            "scope": "alpha9.83_bounded_control_with_export_commissioning",
            "reviewed_foxess_modbus_version": FOXESS_MODBUS_REVIEWED_VERSION,
            "reviewed_foxess_modbus_versions": list(FOXESS_MODBUS_REVIEWED_VERSIONS),
            "observed_foxess_modbus_version": observed_version,
            "reviewed_version_matches": version_matches,
            "binding_ready": binding_ready,
            "technical_commissioning_ready": technical_ready,
            "operating_mode": control.operating_mode,
            "master_control_enabled": bool(
                coordinator.settings.control.control_enabled
            ),
            "user_commissioned": bool(coordinator.settings.control.commissioned),
            "no_paid_export_mode": bool(no_paid_export_mode),
            "commissioning_export_test": bool(commissioning_export_test),
            "force_restore_requested": bool(force_restore),
            "export_authority_active": export_authority_active,
            "cheap_period_confirmed": bool(
                cheap_period_confirmed and not regular_window_expired()
            ),
            "regular_cheap_window_expired": bool(
                expired_regular_window or regular_window_expired()
            ),
            "cheap_boundary_stop_attempted": boundary_stop_attempted,
            "cheap_boundary_stop_mode_acknowledged": boundary_stop_mode_acknowledged,
            "cheap_boundary_stop_physical_delivery_verified": False,
            "ev_restart_protective_floor_target": ev_restart_floor_target,
            "ev_restart_protective_floor_verified": ev_restart_floor_verified,
            "household_only_floor_requested": household_floor_transition,
            "household_only_floor_verified": household_floor_verified,
            "household_only_mode_verified": household_mode_verified,
            "household_only_floor_status": self._household_floor_status,
            "household_only_retry_throttled": household_floor_retry_throttled,
            "household_only_retry_after": (
                self._household_floor_retry_at.isoformat()
                if self._household_floor_retry_at is not None
                else None
            ),
            "power_down_export_authorised": bool(power_down_export_authorised),
            "happy_hour_charge_authorised": bool(happy_hour_charge_authorised),
            "happy_hour_house_grid_hold_authorised": bool(
                happy_hour_house_grid_hold_authorised
            ),
            "happy_hour_house_grid_hold_requested": bool(
                happy_hour_house_grid_hold_authorised
                and decision.action == "self_use"
                and decision.reason
                == "Verified Happy Hour household battery discharge hold"
            ),
            "happy_hour_charge_setpoint_kw": (
                decision.force_charge_power_kw
                if happy_hour_charge_authorised and decision.action == "force_charge"
                else 0.0
            ),
            "backend_available": bool(decision.backend_available),
            "commands_permitted": bool(decision.commands_permitted and applied),
            "decision_action": (
                "freeze_ev_hold"
                if frozen_ev_hold
                else (
                    "hold_grace_unverified"
                    if hold_grace_unverified
                    else (
                        "observed_ohme_ev_hold"
                        if observed_ohme_hold_active and decision.action == "self_use"
                        else (
                            "pending_intelligent_ev_hold"
                            if pending_intelligent_ev_hold_active
                            and decision.action == "self_use"
                            else decision.action
                        )
                    )
                )
            ),
            "decision_reason": reason,
            "ev_hold_frozen_on_transient_loss": frozen_ev_hold,
            "ev_hold_source_grace_active": ev_hold_source_grace_active,
            "pending_intelligent_ev_hold_active": pending_intelligent_ev_hold_active,
            "observed_ohme_hold_active": observed_ohme_hold_active,
            "observed_ohme_hold_floor_readback_verified": observed_hold_floor_verified,
            "observed_ohme_hold_readback_pending": observed_hold_readback_pending,
            "ev_hold_grace_unverified": hold_grace_unverified,
            "latched_ev_hold_min_soc_percent": ev_hold_floor_percent,
            "observed_min_soc_on_grid": observed_min_soc,
            "last_verified_min_soc_on_grid": self._last_verified_min_soc_on_grid,
            "last_verified_min_soc_at": self._last_verified_min_soc_at,
            "owned_by_kems": self._owned,
            "commissioning_restore_pending": self._commissioning_restore_pending,
            "paid_activation_baseline_repair_applied": (
                paid_activation_baseline_repair_applied
            ),
            "paid_activation_baseline_repair_at": (
                self._paid_activation_baseline_repair_at
            ),
            "paid_activation_baseline_blocked": paid_activation_baseline_blocked,
            "previous_work_mode": self._previous_work_mode,
            "previous_min_soc_on_grid": self._previous_min_soc_on_grid,
            "baseline_repair_applied": baseline_repair_applied,
            "operational_rollback_work_mode": "Self Use",
            "operational_rollback_min_soc_on_grid": 10.0,
            "operational_rollback_verified_at": getattr(
                self, "_operational_rollback_verified_at", None
            ),
            "operational_rollback_last_qualified_at": getattr(
                self, "_operational_rollback_last_qualified_at", None
            ),
            "operational_rollback_rejection_reason": (
                self._operational_rollback_rejection_reason
            ),
            "operational_rollback_currently_qualified": operational_rollback_qualified,
            "operational_rollback_retained_without_writes": (
                frozen_operational_rollback
            ),
            "external_rollback_work_mode": self._previous_work_mode,
            "external_rollback_min_soc_on_grid": self._previous_min_soc_on_grid,
            "active_daytime_policy_handoff": active_policy_handoff,
            "active_daytime_policy_handoff_verified": active_policy_handoff_verified,
            "baseline_repair_from_min_soc_on_grid": (
                baseline_before_repair if baseline_repair_applied else None
            ),
            "baseline_repair_to_min_soc_on_grid": (
                self._previous_min_soc_on_grid if baseline_repair_applied else None
            ),
            "baseline_repair_number_minimum": minimum_min_soc_on_grid,
            "last_applied_action": self._last_applied_action,
            "effective_min_soc_on_grid": (
                100.0
                if frozen_regular_overnight
                else (
                    float(ev_hold_floor_percent)
                    if frozen_ev_hold and ev_hold_floor_percent is not None
                    else (
                        resolve_live_min_soc_on_grid(
                            decision,
                            cheap_period_confirmed=cheap_period_confirmed,
                            previous_min_soc_on_grid=self._previous_min_soc_on_grid,
                            paid_idle_protection_floor_percent=paid_idle_protection_floor,
                            pending_intelligent_ev_hold_active=(hold_only_ev_active),
                            regular_daytime_floor_authorised=(
                                regular_daytime_floor_authorised
                            ),
                            happy_hour_house_grid_hold_authorised=(
                                happy_hour_house_grid_hold_authorised
                            ),
                            paid_idle_household_10_percent_authorised=(
                                household_floor_authorised
                            ),
                        )
                        if decision.commands_permitted
                        else None
                    )
                )
            ),
            "non_cheap_min_soc_policy": (
                "observed_ohme_hold_only"
                if observed_ohme_hold_active
                else (
                    "pending_intelligent_ev_hold_only"
                    if pending_intelligent_ev_hold_active
                    else (
                        "bounded_paid_idle_ev_protection"
                        if paid_idle_protection_floor is not None
                        else (
                            "verified_paused_ohme_household_10_percent"
                            if bridge_paused_verified and household_floor_authorised
                            else (
                                "confirmed_connected_idle_household_10_percent"
                                if connected_idle_floor_authorised
                                else (
                                    "confirmed_unplugged_household_10_percent"
                                    if household_floor_authorised
                                    else (
                                        "normal_active_daytime_floor"
                                        if regular_daytime_floor_authorised
                                        else "preserve_pre_kems_baseline"
                                    )
                                )
                            )
                        )
                    )
                )
            ),
            "ohme_idle_household_bridge": self._ohme_idle_bridge.status,
            "writes_this_cycle": writes,
            "last_write_at": self._last_write_at,
            "last_write_result": self._last_write_result,
            "normal_non_cheap_mode": "Self Use",
            "deliberate_force_discharge": (
                "manual_export_commissioning"
                if commissioning_export_test
                else (
                    "bounded_live_when_paid_export_selected"
                    if not no_paid_export_mode
                    else "blocked_by_no_paid_export"
                )
            ),
            "paid_or_agile_export_control": (
                "commissioning_test_only_real_tariff_still_no_paid_export"
                if commissioning_export_test
                else (
                    "bounded_live"
                    if not no_paid_export_mode
                    else "blocked_by_no_paid_export"
                )
            ),
            "effective_export_limit_kw": effective_export_limit_kw,
            "paid_export_live_proven": self._paid_export_live_proven,
            "paid_export_stage_kw": _PAID_EXPORT_STAGE_KW,
            "paid_export_stage_samples": self._paid_export_stage_samples,
            "paid_export_stage_required_samples": _PAID_EXPORT_PROOF_SAMPLES,
            "paid_export_stage_first_sample_at": (
                self._paid_export_first_sample_at.isoformat()
                if self._paid_export_first_sample_at is not None
                else None
            ),
            "paid_export_stage_last_physical_at": (
                self._paid_export_last_physical_at.isoformat()
                if self._paid_export_last_physical_at is not None
                else None
            ),
            "paid_export_stage_failures": self._paid_export_stage_failures,
            "paid_export_stage_sample_basis": getattr(
                self, "_paid_export_sample_basis", "not_observed"
            ),
            "paid_export_last_qualification": getattr(
                self, "_paid_export_last_qualification", None
            ),
            "paid_export_stage_blocked": self._paid_export_stage_blocked,
            "paid_export_stage_reason": self._paid_export_stage_reason,
            "previous_force_discharge_power_kw": (
                self._previous_force_discharge_power_kw
            ),
            "previous_export_power_limit_w": self._previous_export_power_limit_w,
            "export_power_limit_write": (
                "temporary_bounded_commissioning_ceiling"
                if commissioning_export_test
                else (
                    "bounded_to_effective_ceiling_when_paid_export_is_active"
                    if not no_paid_export_mode
                    else "restored_or_untouched"
                )
            ),
            "import_power_limit_write": "never_written_by_alpha9.83",
            "safety_release": (
                "restore pre-KEMS local mode, Min SoC-on-grid, Force Discharge "
                "setpoint and Export Power Limit when owned; an already-applied "
                "confirmed-cheap Self Use EV hold is frozen without writes "
                "across transient telemetry/readiness loss"
            ),
        }
        if frozen_operational_rollback:
            payload["effective_min_soc_on_grid"] = 10.0
            payload["non_cheap_min_soc_policy"] = "verified_operational_rollback"
        self._status = payload
        return dict(payload)
