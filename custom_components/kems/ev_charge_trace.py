"""Persistent read-only event trace for Ohme / FoxESS shared-bus tests.

This recorder consumes KEMS's existing observations. It neither controls the
charger nor changes inverter work mode, power, reserve or tariff settings.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from json import loads
from math import isfinite
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_NAMESPACE
from .kems_core.cheap_grid_policy import (
    observed_battery_power,
    physical_source_age,
    qualified_dynamic_ev_charge_kw,
)
from .kems_core.models import ControlConfig, Snapshot
from .kems_core.shared_bus_balance import candidate_extra_slot_house_routing

STORAGE_VERSION = 1
MAX_RECORDS = 960
MAX_OVERNIGHT_RECORDS = 960
MAX_EXCEPTION_RECORDS = 64
MAX_COST_BUCKETS = 4320
COST_RETENTION_DAYS = 90
RETENTION_HOURS = 72
PRELUDE_MINUTES = 15
POSTLUDE_MINUTES = 15
SAVE_EVERY = 3
MIN_INTERVAL_SECONDS = 45
_READBACK_KEYS = (
    "work_mode",
    "force_charge_power",
    "force_discharge_power",
    "min_soc_on_grid",
    "export_power_limit",
)


def _manifest_version_at_setup() -> str | None:
    """Read packaged identity once in the executor; not a live code checksum."""
    try:
        version = loads(Path(__file__).with_name("manifest.json").read_text("utf-8"))[
            "version"
        ]
        return version if isinstance(version, str) else None
    except (OSError, KeyError, TypeError, ValueError):
        return None


def _cheap_trace_scope(row):
    """Separate normalized extra authority from the regular schedule.

    Older compact rows lack provenance and must not be relabelled as proven
    regular observations. Full historic extra rows retain their confirmation.
    """
    if row.get("cheap_period_confirmed") is not True or row.get("off_peak") is not True:
        return "not_confirmed"
    if (
        row.get("intelligent_slot_confirmation") == "qualified_sampled_whole_home_cheap"
        or row.get("cheap_trace_scope") == "intelligent_extra"
    ):
        return "intelligent_extra"
    if row.get("cheap_trace_scope") == "regular":
        return "regular"
    return "legacy_unspecified"


def build_ev_trace_sample(
    snapshot: Snapshot,
    *,
    event: str,
    foxess_control: dict[str, Any] | None = None,
    command_shadow: dict[str, Any] | None = None,
    planned_control: Any = None,
    control_config: ControlConfig | None = None,
    extra_slot_policy: dict[str, Any] | None = None,
    reward_event_active: bool = False,
    manifest_version_at_setup: str | None = None,
) -> dict[str, Any]:
    """Create one compact observation, with labelled *observed* readbacks."""
    command_shadow = command_shadow or {}
    binding = command_shadow.get("entity_binding") or {}
    entities = binding.get("entities") or {}
    readbacks = {
        key: {
            "value": entities[key].get("normalised_observation"),
            "source": entities[key].get("observation_source"),
            "status": entities[key].get("status"),
        }
        for key in _READBACK_KEYS
        if isinstance(entities.get(key), dict)
    }
    control = foxess_control or {}
    confirmed_ev_cheap = bool(
        snapshot.cheap_period_confirmed
        and (snapshot.ev_charging is True or (snapshot.ev_power_kw or 0.0) > 0.25)
    )
    charge_target = getattr(planned_control, "desired_charge_power_kw", None)
    config = control_config or ControlConfig()
    dynamic_profile = bool(
        config.site_import_limit_kw is not None
        and config.site_import_limit_kw > 14.5
        and config.approved_dynamic_site_import_limit_kw > 14.5
    )
    charge_cap = 5.0 if confirmed_ev_cheap else None
    cap_basis = "legacy_fixed" if confirmed_ev_cheap else "not_applicable"
    if confirmed_ev_cheap and dynamic_profile:
        cap = qualified_dynamic_ev_charge_kw(
            snapshot,
            requested_kw=max(config.max_charge_kw, 0.0),
            max_charge_kw=min(config.max_charge_kw, config.inverter_limit_kw),
            site_limit_kw=config.site_import_limit_kw,
            approved_site_limit_kw=config.approved_dynamic_site_import_limit_kw,
            maximum_ev_kw=config.approved_ev_max_charge_kw,
            non_charge_demand_kw=0.0,
            reserve_kw=0.75,
            positive_is_discharge=config.battery_power_positive_is_discharge,
            regular_overnight=(
                getattr(planned_control, "ev_grid_guard_status", None)
                == "regular_overnight_grid_supply"
            ),
        )
        charge_cap = cap if cap is not None else 0.0
        cap_basis = (
            "dynamic_physical_upper_bound" if cap is not None else "dynamic_unverified"
        )
    battery_discharge = snapshot.battery_power_kw
    if battery_discharge is not None and not config.battery_power_positive_is_discharge:
        battery_discharge = -battery_discharge
    observed = observed_battery_power(snapshot, max_age_seconds=30.0)
    observed_charge = None
    if observed is not None:
        signed = (
            observed[0] if config.battery_power_positive_is_discharge else -observed[0]
        )
        observed_charge = max(-signed, 0.0)
    evidence = snapshot.intelligent_slot_evidence or {}
    extra = (
        snapshot.intelligent_slot_confirmation == "qualified_sampled_whole_home_cheap"
    )
    charging_audit = {
        "confirmed_cheap_ev_charging": confirmed_ev_cheap,
        "fresh_observed_battery_charge_kw": observed_charge,
        "desired_battery_charge_power_kw": charge_target,
        "desired_min_soc_percent": getattr(
            planned_control, "desired_min_soc_percent", None
        ),
        "desired_total_discharge_power_kw": getattr(
            planned_control, "desired_total_discharge_power_kw", None
        ),
        "desired_grid_export_allowed": getattr(
            planned_control, "desired_grid_export_allowed", None
        ),
        "desired_work_mode": getattr(planned_control, "desired_work_mode", None),
        "operating_reason": getattr(planned_control, "operating_reason", None),
        "backend_observed_min_soc_percent": control.get("observed_min_soc_on_grid"),
        "backend_commands_permitted": control.get("commands_permitted"),
        "control_next_action": getattr(planned_control, "next_action", None),
        "control_blocked_reason": getattr(planned_control, "blocked_reason", None),
        "ev_grid_guard_status": getattr(planned_control, "ev_grid_guard_status", None),
        "site_import_limit_kw": getattr(planned_control, "site_import_limit_kw", None),
        "site_import_headroom_kw": getattr(
            planned_control, "site_import_headroom_kw", None
        ),
        "charge_cap_kw_when_ev_charging": charge_cap,
        "charge_cap_basis": cap_basis,
        "cap_target_exceeded": bool(
            confirmed_ev_cheap
            and charge_cap is not None
            and isinstance(charge_target, (int, float))
            and charge_target > charge_cap + 0.001
        ),
        "battery_discharging_during_ev_charge": bool(
            confirmed_ev_cheap
            and battery_discharge is not None
            and battery_discharge > 0.3
        ),
        "source_note": (
            "KEMS desired target and time-aligned sampled physical power; "
            "not proof of independent EV circuit isolation or the actual "
            "FoxESS charge-power setpoint readback."
        ),
        "reporting_only": True,
    }
    return {
        "timestamp": snapshot.timestamp.isoformat(),
        "event": event,
        "manifest_version_at_setup": manifest_version_at_setup,
        "cheap_trace_scope": (
            "intelligent_extra"
            if extra
            else (
                "regular"
                if snapshot.off_peak is True and snapshot.cheap_period_confirmed
                else "not_confirmed"
            )
        ),
        "whole_home_extra_source": evidence.get("whole_home_extra_source"),
        "primary_slot_reason": evidence.get("primary_slot_reason"),
        "reward_event_active": reward_event_active,
        "ev_connected": snapshot.ev_connected,
        "ev_charging": snapshot.ev_charging,
        "ev_power_kw": snapshot.ev_power_kw,
        "ev_power_age_seconds": snapshot.ev_power_age_seconds,
        "ev_load_in_house_load": snapshot.ev_load_in_house_load,
        "house_load_kw": snapshot.house_load_kw,
        "solar_power_kw": snapshot.solar_power_kw,
        "battery_power_kw": snapshot.battery_power_kw,
        "battery_soc": snapshot.battery_soc,
        "grid_import_kw": snapshot.grid_import_kw,
        "grid_export_kw": snapshot.grid_export_kw,
        "off_peak": snapshot.off_peak,
        "intelligent_slot": snapshot.intelligent_slot,
        "cheap_period_confirmed": snapshot.cheap_period_confirmed,
        "offpeak_end": (
            snapshot.offpeak_end.isoformat()
            if snapshot.offpeak_end is not None
            else None
        ),
        "next_offpeak_start": (
            snapshot.next_offpeak_start.isoformat()
            if snapshot.next_offpeak_start is not None
            else None
        ),
        "intelligent_slot_confirmation": snapshot.intelligent_slot_confirmation,
        "saving_session_active": snapshot.saving_session_active,
        "source_data_age_seconds": snapshot.source_data_age_seconds,
        "tariff_source_data_age_seconds": snapshot.tariff_source_data_age_seconds,
        "source_age_seconds": dict(snapshot.source_age_seconds),
        "stale_fields": list(snapshot.stale_fields),
        "tariff_source_age_seconds": dict(snapshot.tariff_source_age_seconds),
        "tariff_stale_fields": list(snapshot.tariff_stale_fields),
        "shared_bus_audit": dict(snapshot.shared_bus_ev_audit),
        "binding_status": binding.get("status"),
        "foxess_readback": readbacks,
        "ev_cheap_charge_cap_audit": charging_audit,
        "outside_cheap_ev_startup_risk": bool(
            not snapshot.cheap_period_confirmed
            and snapshot.ev_charging is True
            and snapshot.ev_power_kw is not None
            and snapshot.grid_import_kw is not None
            and battery_discharge is not None
            and snapshot.ev_power_kw - snapshot.grid_import_kw > 0.3
            and battery_discharge > 0.3
        ),
        "extra_slot_house_routing_candidate": candidate_extra_slot_house_routing(
            snapshot,
            site_import_limit_kw=getattr(planned_control, "site_import_limit_kw", None),
            battery_positive_is_discharge=config.battery_power_positive_is_discharge,
            inverter_limit_kw=config.inverter_limit_kw,
            max_discharge_kw=config.max_discharge_kw,
        ),
        "extra_slot_cost_sample": extra_slot_cost_sample(
            snapshot,
            extra_slot_policy,
            reward_event_active=reward_event_active,
            positive_is_discharge=config.battery_power_positive_is_discharge,
        ),
        "existing_live_control": {
            "decision_action": control.get("decision_action"),
            "commands_permitted": control.get("commands_permitted"),
            "owned_by_kems": control.get("owned_by_kems"),
            "writes_this_cycle": list(control.get("writes_this_cycle") or ()),
            "last_write_at": control.get("last_write_at"),
            "last_write_result": control.get("last_write_result"),
        },
        "new_ev_routing_hardware_authorised": False,
    }


def outside_cheap_ev_diagnostic_evidence(records):
    """Bounded view of retained observations, not continuous session proof.

    Preserve explicit outside-cheap charging observations and the adjacent
    transition samples even when the normal diagnostic tail has rolled on.
    Do not infer an Octopus discount or independent circuit isolation.
    """

    def active(row):
        return (
            isinstance(row, dict)
            and row.get("ev_charging") is True
            and row.get("cheap_period_confirmed") is False
            and row.get("saving_session_active") is False
        )

    observations = []
    transitions = []
    previous = None
    for row in records:
        if not isinstance(row, dict):
            previous = None
            continue
        if active(row):
            observations.append(row)
        if (
            previous is not None
            and active(row) != active(previous)
            and (
                active(row)
                or row.get("ev_charging") is False
                or row.get("cheap_period_confirmed") is True
                or row.get("saving_session_active") is True
            )
        ):
            # Store the two actual samples, not a synthetic transition time.
            transitions.append({"before": previous, "after": row})
        previous = row
    return {
        "scope": "retained_observations_outside_confirmed_cheap",
        "active_samples": len(observations),
        "recent_active_samples": observations[-16:],
        "active_samples_omitted": max(len(observations) - 16, 0),
        "observed_boundary_pairs": len(transitions),
        "recent_boundary_pairs": transitions[-8:],
        "boundary_pairs_omitted": max(len(transitions) - 8, 0),
        "continuous_session_proven": False,
        "supplier_discount_confirmed": False,
        "independent_ev_isolation_proven": False,
        "hardware_write_authorised": False,
        "note": "Adjacent retained samples may span gaps; not exact slot boundaries.",
    }


def _is_ev_trace_exception(row: dict[str, Any]) -> bool:
    audit = row.get("ev_cheap_charge_cap_audit")
    return row.get("outside_cheap_ev_startup_risk") is True or (
        isinstance(audit, dict)
        and (
            audit.get("battery_discharging_during_ev_charge") is True
            or audit.get("cap_target_exceeded") is True
        )
    )


def _discharge_exception_context(records):
    """Attribute sample context without inferring duration or cause."""
    actions = Counter()
    modes = Counter()
    writes_after_sample = 0
    samples = 0
    for row in records:
        audit = row.get("ev_cheap_charge_cap_audit")
        if not isinstance(audit, dict) or not audit.get(
            "battery_discharging_during_ev_charge"
        ):
            continue
        samples += 1
        control = row.get("existing_live_control") or {}
        readback = row.get("foxess_readback") or {}
        mode = readback.get("work_mode") or {}
        actions[str(control.get("decision_action"))] += 1
        modes[str(mode.get("value"))] += 1
        try:
            sampled = datetime.fromisoformat(row["timestamp"])
            written = datetime.fromisoformat(control["last_write_at"])
            if sampled.tzinfo is not None and written.tzinfo is not None:
                writes_after_sample += written > sampled
        except (KeyError, TypeError, ValueError):
            pass
    return {
        "samples": samples,
        "control_action_counts": dict(actions),
        "work_mode_readback_counts": dict(modes),
        "command_written_after_physical_sample": writes_after_sample,
        "persistent_discharge_proven": False,
        "hardware_write_authorised": False,
    }


def _finite_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    )


def _static_zero_financially_corroborated(snapshot, field, *, battery):
    """Accept only balanced static zero with the provider's fresh cohort.

    This is a reporting-only use of the provider's effective freshness.
    """
    if field not in ("solar_power_kw", "grid_export_kw"):
        return False
    if getattr(snapshot, field, None) != 0.0:
        return False
    ages = snapshot.source_age_seconds
    effective = snapshot.source_data_age_seconds
    if (
        not _finite_number(effective)
        or not 0 <= effective <= 120
        or snapshot.ev_load_in_house_load is not True
    ):
        return False
    for name in ("grid_import_kw", "battery_power_kw", "house_load_kw"):
        age = ages.get(name)
        if (
            name in snapshot.stale_fields
            or not _finite_number(age)
            or not 0 <= age <= 30
        ):
            return False
    load = snapshot.house_load_kw
    grid = snapshot.grid_import_kw
    solar = snapshot.solar_power_kw
    export = snapshot.grid_export_kw
    if not all(_finite_number(v) for v in (load, grid, solar, export, battery)):
        return False
    return (
        load >= snapshot.ev_power_kw
        and abs(grid + solar + battery - export - load) <= 0.2
    )


def extra_slot_cost_sample(
    snapshot, policy, *, reward_event_active=False, positive_is_discharge=True
):
    """Conservative, non-authoritative price and power evidence for one scan."""
    if not policy or policy.get("estimated_ev_only_discount_candidate") is not True:
        return {"status": "not_qualified"}
    if (
        reward_event_active
        or snapshot.saving_session_active
        or snapshot.off_peak is not False
        or snapshot.cheap_period_confirmed
        or snapshot.ev_charging is not True
    ):
        return {"status": "other_event_or_tariff"}
    ev = snapshot.ev_power_kw
    grid = snapshot.grid_import_kw
    battery = snapshot.battery_power_kw
    solar = snapshot.solar_power_kw
    export = snapshot.grid_export_kw
    if not all(_finite_number(value) for value in (ev, grid, battery, solar, export)):
        return {"status": "incomplete_power"}
    ev_age = snapshot.ev_power_age_seconds
    if (
        not _finite_number(ev_age)
        or not 0 <= ev_age <= 90
        or "ev_power_kw" in snapshot.stale_fields
        or snapshot.timestamp.utcoffset() is None
    ):
        return {"status": "stale_ev_power"}
    battery = battery if positive_is_discharge else -battery
    for field in (
        "grid_import_kw",
        "grid_export_kw",
        "battery_power_kw",
        "solar_power_kw",
    ):
        age = physical_source_age(snapshot, field)
        if (
            field in snapshot.stale_fields
            or not _finite_number(age)
            or age < 0
            or (
                age > 120
                and not _static_zero_financially_corroborated(
                    snapshot, field, battery=battery
                )
            )
        ):
            return {"status": "stale_power"}
    # Require grid supply at least as large as measured EV demand, no material
    # battery discharge, PV or export. This is not independent circuit metering.
    if (
        ev < 0.25
        or grid < ev
        or battery > 0.1
        or not 0 <= solar <= 0.1
        or not 0 <= export <= 0.1
    ):
        return {"status": "ambiguous_grid_allocation"}
    day = snapshot.current_import_rate
    cheap = snapshot.intelligent_slot_evidence.get(
        "effective_fallback_offpeak_rate_pence"
    )
    next_rate = snapshot.next_import_rate
    for field in ("current_import_rate", "next_import_rate", "off_peak"):
        age = snapshot.tariff_source_age_seconds.get(field)
        if (
            field in snapshot.tariff_stale_fields
            or not _finite_number(age)
            or not 0 <= age <= 120
        ):
            return {"status": "stale_tariff"}
    if (
        not all(_finite_number(value) for value in (day, cheap, next_rate))
        or not 0 <= cheap < day
        or abs(next_rate - cheap) > 0.01
    ):
        return {"status": "price_not_corroborated"}
    return {
        "status": "candidate",
        "ev_kw": ev,
        "ev_observed_at": (snapshot.timestamp - timedelta(seconds=ev_age)).isoformat(),
        "day_rate_pence": day,
        "estimated_ev_rate_pence": cheap,
        "supplier_discount_confirmed": False,
    }


def extra_slot_interval(left, right):
    """Return a short, qualified UTC half-hour segment or no evidence."""
    a = left.get("extra_slot_cost_sample") or {}
    b = right.get("extra_slot_cost_sample") or {}
    if a.get("status") != "candidate" or b.get("status") != "candidate":
        return None
    if right.get("event") not in ("scan", None):
        return None
    try:
        start = datetime.fromisoformat(left["timestamp"])
        end = datetime.fromisoformat(right["timestamp"])
        if start.tzinfo is None or end.tzinfo is None:
            return None
        elapsed = (end - start).total_seconds()
        if not 0 < elapsed <= 90:
            return None
        # A repeated charger report is not a second independent observation.
        observed_a = datetime.fromisoformat(a["ev_observed_at"])
        observed_b = datetime.fromisoformat(b["ev_observed_at"])
        if (
            observed_a.utcoffset() is None
            or observed_b.utcoffset() is None
            or not observed_a < observed_b <= end
            or observed_a > start
        ):
            return None
        slot = int(start.timestamp() // 1800)
        if slot != int(end.timestamp() // 1800):
            return None
        rates = ("day_rate_pence", "estimated_ev_rate_pence")
        if any(a.get(key) != b.get(key) for key in rates):
            return None
        if not all(
            _finite_number(row.get(key)) for row in (a, b) for key in (*rates, "ev_kw")
        ):
            return None
        kwh = min(a["ev_kw"], b["ev_kw"]) * elapsed / 3600
        if kwh <= 0 or not 0 <= a[rates[1]] < a[rates[0]]:
            return None
        return {
            "slot": datetime.fromtimestamp(slot * 1800, UTC).isoformat(),
            "start": start.astimezone(UTC).isoformat(),
            "end": end.astimezone(UTC).isoformat(),
            "covered_seconds": elapsed,
            "estimated_candidate_ev_kwh": kwh,
            "day_rate_comparison_pence": kwh * a[rates[0]],
            "estimated_ev_charge_pence": kwh * a[rates[1]],
        }
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


_COST_TOTAL_FIELDS = (
    "covered_seconds",
    "estimated_candidate_ev_kwh",
    "day_rate_comparison_pence",
    "estimated_ev_charge_pence",
)


def _extra_slot_qualification_summary(records):
    """Report bounded sample evidence, never declare physical qualification."""
    groups = {}
    for row in records:
        if _cheap_trace_scope(row) != "intelligent_extra":
            continue
        if (
            row.get("saving_session_active") is True
            or row.get("reward_event_active") is True
        ):
            continue
        version = row.get("manifest_version_at_setup")
        source = row.get("whole_home_extra_source")
        key = (
            version if isinstance(version, str) else "unknown",
            (
                source
                if source in ("octopus_intelligent_tariff", "kems_ohme_plan_fallback")
                else "unknown"
            ),
        )
        group = groups.setdefault(
            key,
            {
                "manifest_version_at_setup": key[0],
                "source": key[1],
                "samples": 0,
                "zero_target_samples": 0,
                "hold_intent_samples": 0,
                "backend_observed_100_percent_samples": 0,
                "reported_discharge_samples": 0,
                "reduced_target_reasons": Counter(),
            },
        )
        group["samples"] += 1
        audit = row.get("ev_cheap_charge_cap_audit") or {}
        if not isinstance(audit, dict):
            continue
        target = audit.get("desired_battery_charge_power_kw")
        if _finite_number(target) and target <= 0.001:
            group["zero_target_samples"] += 1
            reason = audit.get("control_next_action") or audit.get(
                "control_blocked_reason"
            )
            group["reduced_target_reasons"][str(reason or "not_recorded")] += 1
        if (
            audit.get("desired_min_soc_percent") == 100.0
            and audit.get("desired_total_discharge_power_kw") == 0.0
            and audit.get("desired_grid_export_allowed") is False
        ):
            group["hold_intent_samples"] += 1
        if audit.get("backend_observed_min_soc_percent") == 100.0:
            group["backend_observed_100_percent_samples"] += 1
        if audit.get("battery_discharging_during_ev_charge") is True:
            group["reported_discharge_samples"] += 1
    return {
        "groups": [
            {**group, "reduced_target_reasons": dict(group["reduced_target_reasons"])}
            for _, group in sorted(groups.items())
        ],
        "continuous_grid_supply_verified": False,
        "supplier_settlement_verified": False,
        "hardware_write_authorised": False,
        "note": (
            "Physical power is sampled before backend writes; observed MinSOC "
            "is the backend's separate readback. Older records lack release "
            "or source attribution. No continuous qualification inferred."
        ),
    }


def _regular_capture_anchor(records, now):
    """Find a known regular observation, not an extra slot or reward event."""
    for row in reversed(records):
        if (
            _cheap_trace_scope(row) != "regular"
            or row.get("saving_session_active") is True
            or row.get("reward_event_active") is True
        ):
            continue
        try:
            at = datetime.fromisoformat(row["timestamp"])
            if at.utcoffset() is None:
                continue
            elapsed = now.astimezone(UTC) - at.astimezone(UTC)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if timedelta(0) <= elapsed <= timedelta(minutes=90):
            return at
        # Older records cannot extend the current regular exit window.
        if elapsed > timedelta(minutes=90):
            break
    return None


def _ev_connection_scope(row):
    connected = row.get("ev_connected")
    charging = row.get("ev_charging")
    if connected is True and charging is True:
        return "connected_charging"
    if connected is True and charging is False:
        return "connected_idle"
    if connected is False and charging is False:
        return "disconnected_idle"
    return "unknown_or_conflicting"


def _charge_stop(row, audit, reason):
    """Preserve decision-time observations without claiming a physical stop."""
    fields = (
        "timestamp",
        "ev_connected",
        "ev_charging",
        "ev_power_kw",
        "ev_power_age_seconds",
        "ev_load_in_house_load",
        "house_load_kw",
        "grid_import_kw",
        "grid_export_kw",
        "battery_power_kw",
        "battery_soc",
        "stale_fields",
    )
    ages = row.get("source_age_seconds")
    return {
        **{key: row.get(key) for key in fields},
        "reason": reason,
        "source_age_seconds": {
            key: ages.get(key) if isinstance(ages, dict) else None
            for key in ("grid_import_kw", "house_load_kw", "battery_power_kw")
        },
        "fresh_observed_battery_charge_kw": audit.get(
            "fresh_observed_battery_charge_kw"
        ),
        "site_import_limit_kw": audit.get("site_import_limit_kw"),
        "site_import_headroom_kw": audit.get("site_import_headroom_kw"),
    }


def _regular_exit_evidence(records):
    """Time fresh readings against a recorded deadline, never an assumed clock hour."""
    result = {"status": "no_verified_boundary", "reporting_only": True}
    end = None
    for row in records:
        try:
            at = datetime.fromisoformat(row["timestamp"])
            if at.utcoffset() is None:
                continue
            at = at.astimezone(UTC)
            if row.get("capture_scope") == "regular":
                end = None
                result = {"status": "no_verified_boundary", "reporting_only": True}
                candidate = datetime.fromisoformat(row.get("offpeak_end"))
                if (
                    candidate.utcoffset() is not None
                    and 0 < (candidate.astimezone(UTC) - at).total_seconds() <= 120
                    and _cheap_trace_scope(row) == "regular"
                ):
                    end = candidate.astimezone(UTC)
                    result.update(
                        status="awaiting_fresh_exit", deadline=end.isoformat()
                    )
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (
            row.get("capture_scope") != "regular_exit"
            or row.get("cheap_period_confirmed") is not False
            or row.get("reward_event_active")
            or row.get("saving_session_active")
        ):
            end = None
            continue
        if end is None:
            continue
        age = row.get("ev_power_age_seconds")
        power = row.get("ev_power_kw")
        elapsed = (at - end).total_seconds()
        if not (
            _finite_number(age)
            and 0 <= age <= min(elapsed, 35)
            and elapsed <= 300
            and _finite_number(power)
            and power >= 0
        ):
            continue
        if power <= 0.1:
            result.update(
                first_idle_observed_seconds=round(elapsed, 1),
                status=(
                    "idle_observed"
                    if "last_active_seconds" not in result
                    else (
                        "tail_ended"
                        if result["last_active_seconds"] <= 90
                        else "extended_then_idle"
                    )
                ),
            )
            end = None
        else:
            result.update(
                last_active_seconds=round(elapsed - age, 1),
                status=(
                    "extended_activity" if elapsed - age > 90 else "active_after_exit"
                ),
            )
    return result


def _overnight_charge_summary(records):
    """Bounded sampled target/delivery evidence, not integrated energy."""
    slots = defaultdict(list)
    for row in records:
        if (
            row.get("off_peak") is not True
            or row.get("cheap_period_confirmed") is not True
            or _cheap_trace_scope(row) == "intelligent_extra"
            or row.get("saving_session_active") is True
            or row.get("reward_event_active") is True
        ):
            continue
        try:
            at = datetime.fromisoformat(row["timestamp"])
            if at.tzinfo is None:
                continue
            utc_at = at.astimezone(UTC)
            slot = utc_at.replace(
                minute=(utc_at.minute // 30) * 30, second=0, microsecond=0
            ).isoformat()
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        slots[slot].append(row)
    result = []
    for slot in sorted(slots)[-12:]:
        rows = slots[slot]
        targets = []
        observed = []
        socs = []
        soc_sample_times = []
        reasons = Counter()
        exceptions = []
        full = 0
        zero_delivery = Counter()
        for row in rows:
            audit = row.get("ev_cheap_charge_cap_audit") or {}
            if not isinstance(audit, dict):
                continue
            target = audit.get("desired_battery_charge_power_kw")
            delivered = audit.get("fresh_observed_battery_charge_kw")
            if _finite_number(target):
                targets.append(target)
                if target < 6.999:
                    reason = audit.get("control_next_action") or audit.get(
                        "control_blocked_reason"
                    )
                    reasons[str(reason or "not_recorded")] += 1
                    if target <= 0.001:
                        if "physical_battery_full" in str(reason):
                            full += 1
                        else:
                            exceptions.append(_charge_stop(row, audit, reason))
                            if not _finite_number(delivered) or delivered < 0:
                                zero_delivery["unknown"] += 1
                            elif delivered > 0.001:
                                zero_delivery["charging"] += 1
                            else:
                                zero_delivery["idle"] += 1
            if _finite_number(delivered):
                observed.append(delivered)
            if _finite_number(row.get("battery_soc")):
                socs.append(row["battery_soc"])
                soc_sample_times.append(row["timestamp"])
        result.append(
            {
                "slot": slot,
                "samples": len(rows),
                "legacy_unspecified_samples": sum(
                    _cheap_trace_scope(row) == "legacy_unspecified" for row in rows
                ),
                "manifest_version_counts": dict(
                    Counter(
                        str(row.get("manifest_version_at_setup") or "unknown")
                        for row in rows
                    )
                ),
                "ev_charging_samples": sum(
                    row.get("ev_charging") is True for row in rows
                ),
                "ev_connection_scope_counts": dict(
                    Counter(_ev_connection_scope(row) for row in rows)
                ),
                "target_samples": len(targets),
                "zero_target_samples": sum(v <= 0.001 for v in targets),
                "reduced_target_action_counts": dict(reasons),
                "full_hold_samples": full,
                "other_zero_target_samples": len(exceptions),
                "zero_while_charging_samples": zero_delivery["charging"],
                "zero_without_charge_samples": zero_delivery["idle"],
                "zero_delivery_unknown_samples": zero_delivery["unknown"],
                "recent_other_zero_targets": exceptions[-5:],
                "mean_target_kw": (
                    round(sum(targets) / len(targets), 3) if targets else None
                ),
                "fresh_delivery_samples": len(observed),
                "mean_observed_charge_kw": (
                    round(sum(observed) / len(observed), 3) if observed else None
                ),
                "first_observed_soc_percent": socs[0] if socs else None,
                "last_observed_soc_percent": socs[-1] if socs else None,
                "first_soc_sample_at": (
                    soc_sample_times[0] if soc_sample_times else None
                ),
                "last_soc_sample_at": (
                    soc_sample_times[-1] if soc_sample_times else None
                ),
            }
        )
    return {
        "scope": "retained_regular_cheap_sampled_targets_and_physical_observations",
        "half_hours": result,
        "exit_timing": _regular_exit_evidence(records),
        "post_window_samples": [
            row
            for row in records
            if row.get("off_peak") is False
            and row.get("cheap_period_confirmed") is False
            and row.get("capture_scope") in (None, "regular_exit")
            and row.get("saving_session_active") is not True
            and row.get("reward_event_active") is not True
        ][-90:],
        "legacy_exit_scope_note": (
            "Older exit rows have no capture scope and are retained as "
            "unattributed historical observations."
        ),
        "continuous_energy_verified": False,
        "reporting_only": True,
    }


def _cost_summary(buckets, records):
    counts = Counter(
        str((row.get("extra_slot_cost_sample") or {}).get("status", "not_recorded"))
        for row in records
    )
    totals = {
        key: sum(row[key] for row in buckets.values()) for key in _COST_TOTAL_FIELDS
    }
    return {
        "scope": "persistent_sampled_ev_only_estimate",
        "sample_status_counts_recent_trace": dict(counts),
        "retained_half_hours": len(buckets),
        "retention_days": COST_RETENTION_DAYS,
        "qualified_sample_interval_seconds": round(totals["covered_seconds"], 3),
        "estimated_candidate_ev_kwh": round(totals["estimated_candidate_ev_kwh"], 6),
        "day_rate_comparison_pence": round(totals["day_rate_comparison_pence"], 4),
        "estimated_ev_charge_pence": round(totals["estimated_ev_charge_pence"], 4),
        "estimated_discount_pence": round(
            totals["day_rate_comparison_pence"] - totals["estimated_ev_charge_pence"],
            4,
        ),
        "recent_half_hours": [dict(buckets[key]) for key in sorted(buckets)[-64:]],
        "complete_session_energy_verified": False,
        "supplier_discount_confirmed": False,
        "household_tariff_changed": False,
        "roi_or_ledger_write_authorised": False,
    }


def _restore_cost_buckets(payload, *, now):
    """Accept only bounded, nonnegative, internally consistent saved estimates."""
    result = {}
    if not isinstance(payload, dict):
        return result
    for key, row in payload.items():
        if not isinstance(key, str) or not isinstance(row, dict):
            continue
        try:
            start = datetime.fromisoformat(key)
            last_end = datetime.fromisoformat(row["last_end"])
            if (
                start.tzinfo is None
                or last_end.tzinfo is None
                or key != start.astimezone(UTC).isoformat()
                or start.timestamp() % 1800 != 0
                or not now - timedelta(days=COST_RETENTION_DAYS) <= start <= now
                or not start < last_end < start + timedelta(minutes=30)
                or last_end > now
                or not all(
                    _finite_number(row.get(field)) and row[field] >= 0
                    for field in _COST_TOTAL_FIELDS
                )
                or not 0 < row["covered_seconds"] <= 1800
                or row["covered_seconds"] > (last_end - start).total_seconds() + 1e-6
                or row["estimated_candidate_ev_kwh"] <= 0
                or row["estimated_ev_charge_pence"] > row["day_rate_comparison_pence"]
            ):
                continue
        except (TypeError, ValueError, KeyError, OverflowError, OSError):
            continue
        result[key] = {
            "slot": key,
            "last_end": last_end.astimezone(UTC).isoformat(),
            **{field: row[field] for field in _COST_TOTAL_FIELDS},
        }
    return {key: result[key] for key in sorted(result)[-MAX_COST_BUCKETS:]}


def _append_cost_segment(buckets, segment):
    """Accumulate disjoint evidence only, even across repeated timestamps."""
    key = segment["slot"]
    prior = buckets.get(key)
    if prior is not None and segment["start"] < prior["last_end"]:
        return False
    new = {
        "slot": key,
        "last_end": segment["end"],
        **{
            field: segment[field] + (prior[field] if prior else 0.0)
            for field in _COST_TOTAL_FIELDS
        },
    }
    if new["covered_seconds"] > 1800:
        return False
    buckets[key] = new
    return True


def recover_stale_zero_cost_buckets(buckets, trace, history, *, now, config):
    """Replay retained rejected observations with corroborated slot prices.

    The prior stale_power decision proves the earlier managed-EV and
    reward exclusion checks passed, not that supplier pricing is confirmed.
    Never fill a slot already booked or extrapolate a missing interval.
    """
    prices = defaultdict(set)
    invalid = set()
    for row in history:
        if row.timestamp.tzinfo is None:
            continue
        if not now - timedelta(hours=RETENTION_HOURS) <= row.timestamp <= now:
            continue
        slot = int(row.timestamp.timestamp() // 1800)
        day = row.current_import_rate
        cheap = row.intelligent_slot_evidence.get(
            "effective_fallback_offpeak_rate_pence"
        )
        next_rate = row.next_import_rate
        if (
            row.off_peak is not False
            or row.cheap_period_confirmed
            or row.saving_session_active
            or not all(_finite_number(v) for v in (day, cheap, next_rate))
            or not 0 <= cheap < day
            or abs(next_rate - cheap) > 0.01
            or any(
                field in row.tariff_stale_fields
                or not _finite_number(row.tariff_source_age_seconds.get(field))
                or not 0 <= row.tariff_source_age_seconds[field] <= 120
                for field in ("current_import_rate", "next_import_rate", "off_peak")
            )
        ):
            invalid.add(slot)
            continue
        prices[slot].add((day, cheap, next_rate))
    replay = []
    for row in trace:
        candidate = {"timestamp": row.get("timestamp"), "event": row.get("event")}
        try:
            at = datetime.fromisoformat(row["timestamp"])
            slot = int(at.timestamp() // 1800)
            if (
                at.tzinfo is not None
                and now - timedelta(hours=RETENTION_HOURS) <= at <= now
                and (row.get("extra_slot_cost_sample") or {}).get("status")
                == "stale_power"
                and slot not in invalid
                and len(prices[slot]) == 1
                and row.get("cheap_period_confirmed") is False
                and row.get("saving_session_active") is False
            ):
                day, cheap, next_rate = next(iter(prices[slot]))
                snap = Snapshot(
                    timestamp=at,
                    ev_charging=row.get("ev_charging"),
                    ev_power_kw=row.get("ev_power_kw"),
                    ev_power_age_seconds=row.get("ev_power_age_seconds"),
                    ev_load_in_house_load=row.get("ev_load_in_house_load"),
                    house_load_kw=row.get("house_load_kw"),
                    grid_import_kw=row.get("grid_import_kw"),
                    grid_export_kw=row.get("grid_export_kw"),
                    solar_power_kw=row.get("solar_power_kw"),
                    battery_power_kw=row.get("battery_power_kw"),
                    off_peak=row.get("off_peak"),
                    intelligent_slot=row.get("intelligent_slot"),
                    current_import_rate=day,
                    next_import_rate=next_rate,
                    intelligent_slot_evidence={
                        "effective_fallback_offpeak_rate_pence": cheap
                    },
                    source_age_seconds=row.get("source_age_seconds") or {},
                    source_data_age_seconds=row.get("source_data_age_seconds"),
                    stale_fields=tuple(row.get("stale_fields") or ()),
                    tariff_source_age_seconds=row.get("tariff_source_age_seconds")
                    or {},
                    tariff_stale_fields=tuple(row.get("tariff_stale_fields") or ()),
                )
                candidate["extra_slot_cost_sample"] = extra_slot_cost_sample(
                    snap,
                    {"estimated_ev_only_discount_candidate": True},
                    positive_is_discharge=config.battery_power_positive_is_discharge,
                )
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            pass
        replay.append(candidate)
    recovered = {}
    for left, right in zip(replay, replay[1:], strict=False):
        segment = extra_slot_interval(left, right)
        if segment is not None and segment["slot"] not in buckets:
            _append_cost_segment(recovered, segment)
    buckets.update(recovered)
    return len(recovered)


def summarise_extra_slot_cost(records):
    """Pure short-trace estimate helper for deterministic regression tests."""
    buckets = {}
    for left, right in zip(records, records[1:], strict=False):
        segment = extra_slot_interval(left, right)
        if segment is not None:
            _append_cost_segment(buckets, segment)
    return _cost_summary(buckets, records)


class EVChargeTraceRecorder:
    """Keep prelude, charging and stop samples without changing hardware."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self._manifest_version_at_setup: str | None = None
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.{STORAGE_NAMESPACE}.ev_trace"
        )
        self._records: list[dict[str, Any]] = []
        self._overnight_records: list[dict[str, Any]] = []
        self._exception_records: list[dict[str, Any]] = []
        self._prelude: list[dict[str, Any]] = []
        self._previous_connected = False
        self._previous_charging = False
        self._previous_cheap = False
        self._post_until: datetime | None = None
        self._unsaved = 0
        self._cost_buckets: dict[str, Any] = {}
        self._cost_previous: dict[str, Any] | None = None
        self._recovered_cost_slots = 0

    @property
    def financial_cost_buckets(self) -> dict[str, Any]:
        """Expose all retained qualified estimates, never a supplier settlement."""
        return {key: dict(row) for key, row in self._cost_buckets.items()}

    @property
    def state(self) -> dict[str, Any]:
        """Expose bounded evidence and a compact EV charge-cap audit."""
        audits = [
            row["ev_cheap_charge_cap_audit"]
            for row in self._records
            if isinstance(row.get("ev_cheap_charge_cap_audit"), dict)
            and row["ev_cheap_charge_cap_audit"].get("confirmed_cheap_ev_charging")
            is True
        ]
        discharge_events = sum(
            item.get("battery_discharging_during_ev_charge") is True for item in audits
        )
        cap_exceedances = sum(
            item.get("cap_target_exceeded") is True for item in audits
        )
        daytime = [
            row
            for row in self._records
            if row.get("ev_charging") is True
            and row.get("cheap_period_confirmed") is False
            and row.get("saving_session_active") is False
        ]
        candidates = [
            item
            for row in daytime
            if isinstance(item := row.get("extra_slot_house_routing_candidate"), dict)
        ]
        return {
            "extra_slot_routing_readiness": {
                "outside_confirmed_cheap_charging_samples": len(daytime),
                "candidate_status_counts": dict(
                    Counter(str(item.get("status")) for item in candidates)
                ),
                "fallback_reason_counts": dict(
                    Counter(
                        str(item.get("reason"))
                        for item in candidates
                        if item.get("status") == "hold_fallback_required"
                    )
                ),
                "candidate_is_not_supplier_discount_proof": True,
                "hardware_write_authorised": False,
            },
            "extra_slot_cost_evidence": {
                **_cost_summary(self._cost_buckets, self._records),
                "recovered_slots_this_setup": self._recovered_cost_slots,
            },
            "discharge_exception_context": _discharge_exception_context(
                self._exception_records
            ),
            "scope": "read_only_existing_kems_sources",
            "sample_count": len(self._records),
            "samples": list(self._records),
            "exception_samples": list(self._exception_records),
            "exception_sample_limit": MAX_EXCEPTION_RECORDS,
            "exception_scope": "observed_samples_not_continuous_duration",
            "outside_cheap_ev_risk_samples_retained": sum(
                row.get("outside_cheap_ev_startup_risk") is True
                for row in self._exception_records
            ),
            "outside_cheap_risk_note": (
                "Potential shared-bus battery contribution; non-atomic reports "
                "and solar may explain differences. Not tariff or isolation proof."
            ),
            "regular_overnight_charge_summary": _overnight_charge_summary(
                self._overnight_records or self._records
            ),
            "overnight_independent_sample_count": len(self._overnight_records),
            "extra_slot_physical_qualification": _extra_slot_qualification_summary(
                list(
                    {
                        row["timestamp"]: row
                        for row in (*self._overnight_records, *self._records)
                        if isinstance(row.get("timestamp"), str)
                    }.values()
                )
            ),
            "ev_cheap_charge_cap_summary": {
                "status": (
                    "not_yet_observed"
                    if not audits
                    else (
                        "unexpected_battery_discharge_observed"
                        if discharge_events
                        else "observations_recorded"
                    )
                ),
                "confirmed_cheap_ev_samples": len(audits),
                "unexpected_battery_discharge_samples": discharge_events,
                # Retain the historical counter for compatibility; it is not
                # a violation when the approved dynamic profile permits it.
                "charge_target_above_5kw_samples": sum(
                    _finite_number(item.get("desired_battery_charge_power_kw"))
                    and item["desired_battery_charge_power_kw"] > 5.001
                    for item in audits
                ),
                "above_5kw_counter_is_informational": True,
                "charge_cap_basis_counts": dict(
                    Counter(
                        str(item.get("charge_cap_basis", "historical_unspecified"))
                        for item in audits
                    )
                ),
                "dynamic_above_5kw_within_cap_samples": sum(
                    item.get("charge_cap_basis") == "dynamic_physical_upper_bound"
                    and item.get("cap_target_exceeded") is False
                    and _finite_number(item.get("desired_battery_charge_power_kw"))
                    and item["desired_battery_charge_power_kw"] > 5.001
                    for item in audits
                ),
                "charge_target_above_applicable_cap_samples": cap_exceedances,
                "cap_compliance_note": (
                    "Assess the applicable per-sample ceiling, not the historical "
                    "5 kW threshold. Dynamic headroom requires fresh evidence; "
                    "the legacy threshold is retained for older profiles."
                ),
                "samples_missing_planned_target": sum(
                    item.get("desired_battery_charge_power_kw") is None
                    for item in audits
                ),
                "independent_ev_isolation_proven": False,
                "reporting_only": True,
            },
            "new_ev_routing_hardware_authorised": False,
            "sampling_note": (
                "At coordinator scan cadence while plugged/charging and 15 "
                "minutes after disconnect; independent regular overnight "
                "audit retained separately; source reports are not atomic"
            ),
        }

    def wants_capture(self, snapshot: Snapshot) -> bool:
        """Avoid FoxESS binding lookups on unrelated idle scans."""
        return bool(
            snapshot.ev_connected is True
            or snapshot.ev_charging is True
            or (snapshot.ev_power_kw or 0.0) > 0.1
            or self._previous_connected
            or self._previous_charging
            or (self._post_until is not None and snapshot.timestamp <= self._post_until)
        )

    async def async_load(self) -> None:
        """Recover retained evidence across Home Assistant restart."""
        executor = getattr(self._hass, "async_add_executor_job", None)
        if callable(executor):
            self._manifest_version_at_setup = await executor(_manifest_version_at_setup)
        data = await self._store.async_load() or {}
        self._cost_buckets = _restore_cost_buckets(
            data.get("extra_slot_cost_buckets"), now=datetime.now(UTC)
        )
        # Never bridge a restart using a previously persisted sample.
        self._cost_previous = None
        self._records = [
            item for item in data.get("records", []) if isinstance(item, dict)
        ][-MAX_RECORDS:]
        self._overnight_records = [
            item
            for item in data.get("overnight_records", [])
            if isinstance(item, dict) and isinstance(item.get("timestamp"), str)
        ][-MAX_OVERNIGHT_RECORDS:]
        # Migrate retained observations from older storage without changing its
        # schema version. A separate bounded tail survives normal trace rollover.
        exceptions = [
            row
            for row in (*(data.get("exception_records") or []), *self._records)
            if isinstance(row, dict)
            and isinstance(row.get("timestamp"), str)
            and _is_ev_trace_exception(row)
        ]
        by_timestamp = {row["timestamp"]: row for row in exceptions}
        self._exception_records = sorted(
            by_timestamp.values(), key=lambda row: row["timestamp"]
        )[-MAX_EXCEPTION_RECORDS:]
        if self._records:
            last = self._records[-1]
            self._previous_connected = last.get("ev_connected") is True
            self._previous_charging = last.get("ev_charging") is True
            self._previous_cheap = last.get("cheap_period_confirmed") is True

    async def async_recover_financial_history(self, history, *, now, config):
        """Recover eligible old zero-reading rejections before bill replay."""
        self._recovered_cost_slots = recover_stale_zero_cost_buckets(
            self._cost_buckets, self._records, history, now=now, config=config
        )
        if self._recovered_cost_slots:
            await self.async_save()

    async def async_record(
        self,
        snapshot: Snapshot,
        *,
        foxess_control: dict[str, Any] | None = None,
        command_shadow: dict[str, Any] | None = None,
        planned_control: Any = None,
        control_config: ControlConfig | None = None,
        extra_slot_policy: dict[str, Any] | None = None,
        reward_event_active: bool = False,
    ) -> bool:
        """Record actual scan data; save transitions immediately."""
        now = snapshot.timestamp
        connected = snapshot.ev_connected is True
        charging = snapshot.ev_charging is True
        cheap = snapshot.cheap_period_confirmed
        active = connected or charging or (snapshot.ev_power_kw or 0.0) > 0.1
        started = charging and not self._previous_charging
        stopped = self._previous_charging and not charging
        plugged = connected and not self._previous_connected
        unplugged = self._previous_connected and not connected
        cheap_changed = cheap != self._previous_cheap
        if started:
            event = "charge_start"
        elif stopped:
            event = "charge_stop"
        elif plugged:
            event = "plugged"
        elif unplugged:
            event = "unplugged"
        elif cheap_changed and (active or self._previous_connected):
            event = "cheap_slot_transition"
        else:
            event = "scan"
        sample = build_ev_trace_sample(
            snapshot,
            event=event,
            foxess_control=foxess_control,
            command_shadow=command_shadow,
            planned_control=planned_control,
            control_config=control_config,
            extra_slot_policy=extra_slot_policy,
            reward_event_active=reward_event_active,
            manifest_version_at_setup=self._manifest_version_at_setup,
        )
        cost_changed = False
        if self._cost_previous is not None:
            segment = extra_slot_interval(self._cost_previous, sample)
            if segment is not None:
                new_slot = segment["slot"] not in self._cost_buckets
                cost_changed = _append_cost_segment(self._cost_buckets, segment)
                if cost_changed and new_slot:
                    # Existing buckets already passed restore/append checks.
                    # Prune once per new half-hour rather than every scan.
                    cutoff = (
                        now.astimezone(UTC) - timedelta(days=COST_RETENTION_DAYS)
                    ).isoformat()
                    self._cost_buckets = {
                        key: self._cost_buckets[key]
                        for key in sorted(self._cost_buckets)[-MAX_COST_BUCKETS:]
                        if key >= cutoff
                    }
        self._cost_previous = sample
        # Retain the first 90 minutes after regular off-peak as well,
        # independent of EV connection. Never extend the anchor using
        # a post-window observation.
        scope = _cheap_trace_scope(sample)
        capture_scope = None
        if not snapshot.saving_session_active and not reward_event_active:
            if scope in ("regular", "intelligent_extra"):
                capture_scope = scope
            elif (
                snapshot.off_peak is False
                and not snapshot.cheap_period_confirmed
                and _regular_capture_anchor(self._overnight_records, now) is not None
            ):
                capture_scope = "regular_exit"
        overnight_due = bool(
            capture_scope is not None
            and (
                not self._overnight_records
                or (
                    capture_scope == "regular_exit"
                    and self._overnight_records[-1].get("capture_scope") == "regular"
                )
                or now
                - datetime.fromisoformat(self._overnight_records[-1]["timestamp"])
                >= timedelta(seconds=MIN_INTERVAL_SECONDS)
            )
        )
        sample["capture_scope"] = capture_scope or "outside_regular_capture"
        if overnight_due:
            # Separate compact records avoid evicting extra-slot financial
            # evidence from the bounded EV-specific trace.
            self._overnight_records.append(
                {
                    key: sample[key]
                    for key in (
                        "timestamp",
                        "manifest_version_at_setup",
                        "cheap_trace_scope",
                        "whole_home_extra_source",
                        "primary_slot_reason",
                        "reward_event_active",
                        "intelligent_slot_confirmation",
                        "saving_session_active",
                        "off_peak",
                        "cheap_period_confirmed",
                        "capture_scope",
                        "offpeak_end",
                        "ev_connected",
                        "ev_charging",
                        "ev_power_kw",
                        "ev_power_age_seconds",
                        "ev_load_in_house_load",
                        "battery_soc",
                        "house_load_kw",
                        "grid_export_kw",
                        "source_age_seconds",
                        "stale_fields",
                        "grid_import_kw",
                        "solar_power_kw",
                        "battery_power_kw",
                        "ev_cheap_charge_cap_audit",
                    )
                }
            )
            self._overnight_records = self._overnight_records[-MAX_OVERNIGHT_RECORDS:]
            self._unsaved += 1
        if not self.wants_capture(snapshot):
            self._prelude.append(sample)
            cutoff = now - timedelta(minutes=PRELUDE_MINUTES)
            self._prelude = [
                item
                for item in self._prelude
                if datetime.fromisoformat(item["timestamp"]) >= cutoff
            ][-32:]
            if self._unsaved >= SAVE_EVERY:
                await self.async_save()
            return overnight_due

        if active and not self._previous_connected and not self._previous_charging:
            self._records.extend(self._prelude)
            self._prelude.clear()
        if unplugged:
            self._post_until = now + timedelta(minutes=POSTLUDE_MINUTES)
        due = not self._records or (
            now - datetime.fromisoformat(self._records[-1]["timestamp"])
        ) >= timedelta(seconds=MIN_INTERVAL_SECONDS)
        transition = event != "scan"
        exception = _is_ev_trace_exception(sample)
        if due or transition:
            self._records.append(sample)
            if exception:
                self._exception_records.append(sample)
                self._exception_records = self._exception_records[
                    -MAX_EXCEPTION_RECORDS:
                ]
            cutoff = now - timedelta(hours=RETENTION_HOURS)
            self._records = [
                item
                for item in self._records
                if datetime.fromisoformat(item["timestamp"]) >= cutoff
            ][-MAX_RECORDS:]
            self._unsaved += 1
        if cost_changed and not (due or transition):
            self._unsaved += 1
        self._previous_connected = connected
        self._previous_charging = charging
        self._previous_cheap = cheap
        if transition or (due and exception) or self._unsaved >= SAVE_EVERY:
            await self.async_save()
        return bool(due or transition)

    async def async_save(self) -> None:
        """Persist the bounded trace; never write to FoxESS/Ohme."""
        await self._store.async_save(
            {
                "records": self._records,
                "overnight_records": self._overnight_records,
                "exception_records": self._exception_records,
                "extra_slot_cost_buckets": self._cost_buckets,
            }
        )
        self._unsaved = 0
