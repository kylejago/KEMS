"""One whole-home cheap control route with bounded extra-slot qualification.

A fresh explicit or registered dedicated supplier smart dispatch is operational
authority, not settlement or six-hour-cap evidence. The sampled allowance
remains a conservative gate for Ohme-only fallback.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import isfinite

HALF_HOUR = timedelta(minutes=30)
MAX_HISTORY_GAP = timedelta(minutes=6)
PRIMARY_MAX_AGE_SECONDS = 360


def _aware(value):
    try:
        parsed = (
            value
            if isinstance(value, datetime)
            else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        )
        return parsed.astimezone(UTC) if parsed.utcoffset() is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def _finite(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _slot(at):
    return datetime.fromtimestamp(int(at.timestamp() // 1800) * 1800, UTC)


def _idle(snapshot):
    if snapshot.ev_charging is not False or (
        snapshot.intelligent_slot_evidence or {}
    ).get("whole_home_extra_prestart"):
        return False
    power = _finite(snapshot.ev_power_kw)
    if power is not None and power > 0.05:
        return False
    if snapshot.ev_connected is False:
        return True
    age = _finite(snapshot.ev_power_age_seconds)
    return (
        snapshot.ev_connected is True
        and power is not None
        and 0 <= power <= 0.05
        and age is not None
        and 0 <= age <= 90
        and "ev_power_kw" not in snapshot.stale_fields
    )


def sampled_allowance(history, snapshot):
    """Reserve every half-hour not continuously evidenced idle by paired samples.

    Include the prior 24 hours from the current slot's start plus the entire
    current slot. Missing data consumes the allowance rather than granting it.
    This is deliberately stricter than actual elapsed charging time.
    """
    now = _aware(snapshot.timestamp)
    current = _slot(now)
    start = current - timedelta(hours=24)
    # HistoryRecorder returns ordered five-minute observations. Stop at the
    # boundary rather than sorting or scanning the entire retained history.
    tail = []
    for row in reversed(history):
        at = _aware(row.timestamp)
        if at is None or at >= now:
            continue
        tail.append((at, row))
        if at <= start:
            break
    points = list(reversed(tail)) + [(now, snapshot)]
    idle_seconds = defaultdict(float)
    for (a, left), (b, right) in zip(points, points[1:], strict=False):
        if not timedelta(0) < b - a <= MAX_HISTORY_GAP:
            continue
        if not (_idle(left) and _idle(right)):
            continue
        cursor = max(a, start)
        end = min(b, current)
        while cursor < end:
            slot = _slot(cursor)
            stop = min(end, slot + HALF_HOUR)
            idle_seconds[slot] += (stop - cursor).total_seconds()
            cursor = stop
    used_slots = 1 + sum(
        idle_seconds[start + i * HALF_HOUR] < 1799.999 for i in range(48)
    )
    return {
        "used_or_uncertain_half_hours_including_current": used_slots,
        "remaining_half_hours": max(12 - used_slots, 0),
        "within_sampled_allowance": used_slots <= 12,
        "supplier_allowance_verified": False,
    }


def primary_dispatch_observation(state, now):
    """Review the exact legacy registered sensor and active smart dispatch."""
    if state is None:
        return {"state": None, "reason": "unavailable"}
    at = _aware(getattr(state, "last_reported", None))
    reference = _aware(now)
    age = (reference - at).total_seconds() if at is not None else None
    if age is None or not 0 <= age <= PRIMARY_MAX_AGE_SECONDS:
        return {"state": None, "reason": "stale"}
    if state.state == "off":
        return {"state": False, "reason": "primary_off", "age_seconds": age}
    if state.state != "on":
        return {"state": None, "reason": "unavailable"}
    rows = state.attributes.get("plannedDispatches")
    if "plannedDispatches" not in state.attributes:
        return {
            "state": True,
            "reason": "primary_dispatch_details_missing",
            "age_seconds": age,
        }
    if not isinstance(rows, list) or len(rows) > 128:
        return {"state": True, "reason": "invalid_primary_dispatch"}
    ends = []
    for row in rows:
        if not isinstance(row, dict):
            return {"state": True, "reason": "invalid_primary_dispatch"}
        start, end = _aware(row.get("startDtUtc")), _aware(row.get("endDtUtc"))
        if start is None or end is None or end <= start:
            return {"state": True, "reason": "invalid_primary_dispatch"}
        if start <= reference < end:
            meta = row.get("meta")
            if not isinstance(meta, dict) or meta.get("source") != "smart-charge":
                return {"state": True, "reason": "primary_non_smart_dispatch"}
            if meta.get("location") not in (None, "AT_HOME"):
                return {"state": True, "reason": "primary_non_home_dispatch"}
            ends.append(end)
    return {
        "state": True,
        "reason": (
            "primary_active_smart_dispatch" if ends else "primary_no_active_dispatch"
        ),
        "end": min(ends) if ends else None,
        "age_seconds": age,
    }


def _registered_primary_entities(registry):
    return [
        entity
        for entity in registry.entities.values()
        if entity.platform == "octopus_intelligent"
        and entity.domain == "binary_sensor"
        and entity.unique_id == "octopus_intelligent_slot"
    ]


def _registered_dispatch_entities(registry, primary):
    entry_id = getattr(primary, "config_entry_id", None)
    return [
        entity.entity_id
        for entity in registry.entities.values()
        if entry_id is not None
        and getattr(entity, "config_entry_id", None) == entry_id
        and entity.platform == "octopus_intelligent"
        and entity.domain == "binary_sensor"
        and entity.unique_id == "octopus_intelligent_planned_dispatch_slot"
    ]


def registered_dispatch_refresh_entities(registry):
    """Watch only unambiguous registered primary and same-entry dispatch inputs."""
    candidates = _registered_primary_entities(registry)
    if len(candidates) != 1:
        return ()
    primary = candidates[0]
    dispatches = _registered_dispatch_entities(registry, primary)
    if len(dispatches) == 1:
        return (primary.entity_id, *dispatches)
    return (primary.entity_id,)


def registered_primary_dispatch(registry, states, now):
    """Use the same registry selection for live control and diagnostics."""
    primary_entities = _registered_primary_entities(registry)
    candidates = [entity.entity_id for entity in primary_entities]
    if len(candidates) > 1:
        return {"state": True, "reason": "ambiguous_primary_sources"}
    result = primary_dispatch_observation(
        states.get(candidates[0]) if candidates else None, now
    )
    result["registered_entity_id"] = candidates[0] if candidates else None
    if result.get("reason") != "primary_dispatch_details_missing":
        return result
    # The v1.9.1 dedicated sensor reflects smart-charge dispatch, not the
    # general fixed schedule. Only accept one from the same config entry.
    dispatches = _registered_dispatch_entities(registry, primary_entities[0])
    if len(dispatches) != 1:
        return result
    state = states.get(dispatches[0])
    reported = _aware(getattr(state, "last_reported", None))
    age = (_aware(now) - reported).total_seconds() if reported is not None else None
    if (
        state is not None
        and state.state == "on"
        and age is not None
        and 0 <= age <= PRIMARY_MAX_AGE_SECONDS
    ):
        result.update(
            planned_dispatch_on=True,
            planned_dispatch_age_seconds=age,
            planned_dispatch_entity_id=dispatches[0],
        )
    return result


def _dedicated_dispatch_end(primary, now):
    """Bound an on/off supplier dispatch lease without inventing an end time."""
    age = _finite(primary.get("age_seconds"))
    dispatch_age = _finite(primary.get("planned_dispatch_age_seconds"))
    if (
        primary.get("planned_dispatch_on") is not True
        or not primary.get("registered_entity_id")
        or not primary.get("planned_dispatch_entity_id")
        or age is None
        or dispatch_age is None
        or not 0 <= age < PRIMARY_MAX_AGE_SECONDS
        or not 0 <= dispatch_age < PRIMARY_MAX_AGE_SECONDS
    ):
        return None
    return min(
        _slot(now) + HALF_HOUR,
        now + timedelta(seconds=PRIMARY_MAX_AGE_SECONDS - max(age, dispatch_age)),
    )


def _fallback_end(plan, now):
    if not isinstance(plan, dict) or plan.get("recent_observation") is not True:
        return None
    age = _finite(plan.get("last_success_age_seconds"))
    detail = plan.get("last_plan")
    if (
        age is None
        or not 0 <= age <= 180
        or not isinstance(detail, dict)
        or detail.get("status") != "plan_observed"
        or detail.get("invalid_count") != 0
        or detail.get("overlap_count") != 0
        or detail.get("naive_timestamps_assumed_local") != 0
        or detail.get("truncated") is not False
    ):
        return None
    rows = detail.get("slots")
    if not isinstance(rows, list) or len(rows) > 32:
        return None
    ends = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        start, end = _aware(row.get("start")), _aware(row.get("end"))
        power = _finite(row.get("power_kw"))
        if start is None or end is None or end <= start:
            return None
        if start <= now < end and power is not None and power > 0:
            ends.append(end)
    return min(ends) if len(ends) == 1 else None


def resolve_whole_home_extra(snapshot, *, primary, plan, policy, history):
    """Normalise a qualified extra to the existing fixed cheap Snapshot route.

    No control commands are issued here. Preserve the actual regular schedule
    as provenance and cap each lease at the current half-hour/dispatch end.
    """
    if snapshot.off_peak is not False:
        return snapshot
    evidence = dict(snapshot.intelligent_slot_evidence or {})
    now = _aware(snapshot.timestamp)
    cheap = _finite(evidence.get("effective_fallback_offpeak_rate_pence"))
    day = _finite(evidence.get("effective_fallback_day_rate_pence"))
    power = _finite(snapshot.ev_power_kw)
    age = _finite(snapshot.ev_power_age_seconds)
    mode = str(policy.get("observed_charge_mode") or "").casefold().replace(" ", "_")
    measured = (
        policy.get("observed_charger_status") == "charging"
        and snapshot.ev_charging is True
        and power is not None
        and power >= 0.25
    )
    pending = (
        policy.get("observed_charger_status") == "plugged_in"
        and snapshot.ev_charging is False
        and power is not None
        and 0 <= power <= 0.05
        and "ev_status" not in snapshot.stale_fields
    )
    # Ohme may report Charging before its power sensor leaves zero. An
    # explicit, current supplier dispatch can qualify this as prestart,
    # exactly as for a connected idle EV. Never use this for Ohme-only
    # fallback and never assume measured EV demand or extend the lease.
    start_transition = (
        primary.get("state") is True
        and policy.get("observed_charger_status") == "charging"
        and snapshot.ev_charging is True
        and power is not None
        and 0 <= power <= 0.05
        and "ev_status" not in snapshot.stale_fields
    )
    pending = pending or start_transition
    reason = "unconfirmed"
    source = None
    end = None
    allowance = {}
    if (
        now is None
        or cheap is None
        or day is None
        or not 0 <= cheap < day
        or snapshot.saving_session_active
        or policy.get("prioritise_savings_declared") is not True
        or policy.get("input_fresh") is not True
        or mode not in {"smart_charge", "smart_charging"}
        or snapshot.ev_connected is not True
        or not (measured or pending)
        or age is None
        or not 0 <= age <= 90
        or "ev_power_kw" in snapshot.stale_fields
        or "ev_status" in snapshot.stale_fields
    ):
        reason = "fresh_smart_charge_and_savings_declaration_required"
    elif policy.get("declared_extra_slot_tariff") != "whole_home":
        reason = "whole_home_tariff_declaration_required"
    elif primary.get("state") is False:
        reason = "primary_off_veto"
    else:
        if primary.get("state") is True:
            end = _aware(primary.get("end"))
            source = "octopus_intelligent_tariff"
            reason = primary.get("reason", "primary_unconfirmed")
            if reason == "primary_dispatch_details_missing":
                end = _dedicated_dispatch_end(primary, now)
                if end is not None:
                    source = "octopus_intelligent_planned_dispatch_sensor"
                    reason = "primary_dedicated_smart_dispatch"
            elif reason != "primary_active_smart_dispatch":
                end = None
        elif measured:
            end = _fallback_end(plan, now)
            source = "kems_ohme_plan_fallback"
            reason = "fallback_plan_unconfirmed"
        else:
            reason = "pending_ev_requires_active_supplier_dispatch"
        if end is not None and now < end:
            allowance = sampled_allowance(history, snapshot)
            if source in {
                "octopus_intelligent_tariff",
                "octopus_intelligent_planned_dispatch_sensor",
            }:
                # The supplier has explicitly scheduled this active dispatch.
                # Uncertain local history must not override that authority.
                reason = "qualified_primary_whole_home_cheap"
            elif allowance["within_sampled_allowance"]:
                reason = "qualified_sampled_whole_home_cheap"
            else:
                reason = "sampled_allowance_exhausted_or_unknown"
    qualified = reason in {
        "qualified_primary_whole_home_cheap",
        "qualified_sampled_whole_home_cheap",
    }
    evidence.update(
        {
            "regular_schedule_off_peak": False,
            "whole_home_extra_slot": qualified,
            "whole_home_extra_prestart": qualified and pending,
            "whole_home_extra_start_transition": qualified and start_transition,
            "whole_home_extra_ev_measured": measured,
            "whole_home_extra_source": source,
            "whole_home_extra_reason": reason,
            "primary_slot_state": primary.get("state"),
            "primary_slot_reason": primary.get("reason"),
            "primary_planned_dispatch_on": primary.get("planned_dispatch_on"),
            "primary_planned_dispatch_age_seconds": primary.get(
                "planned_dispatch_age_seconds"
            ),
            "primary_slot_registered_entity_id": primary.get("registered_entity_id"),
            "sampled_smart_charge_allowance": allowance,
            "sampled_allowance_reporting_only": (
                reason == "qualified_primary_whole_home_cheap"
            ),
            "whole_home_rate_supplier_settled": False,
            "large_import_permitted": qualified,
        }
    )
    if not qualified:
        return replace(
            snapshot,
            intelligent_slot_evidence=evidence,
            intelligent_slot_confirmation=reason,
        )
    expiry = min(end, _slot(now) + HALF_HOUR)
    evidence["whole_home_extra_end"] = expiry.isoformat()
    # The resolved cheap state, not a raw external binary sensor, is shared
    # by planning, control, live accounting and the retained replay.
    ages = dict(snapshot.tariff_source_age_seconds)
    if source == "octopus_intelligent_planned_dispatch_sensor":
        source_age = max(
            primary["age_seconds"], primary["planned_dispatch_age_seconds"]
        )
    elif source == "octopus_intelligent_tariff":
        source_age = primary.get("age_seconds")
    else:
        source_age = plan.get("last_success_age_seconds")
    for field in ("off_peak", "intelligent_slot", "current_import_rate", "offpeak_end"):
        ages[field] = max(age, float(source_age or 0.0))
    return replace(
        snapshot,
        off_peak=True,
        intelligent_slot=True,
        offpeak_end=expiry,
        current_import_rate=cheap,
        intelligent_slot_confirmation=reason,
        intelligent_slot_evidence=evidence,
        tariff_source_age_seconds=ages,
        tariff_stale_fields=tuple(
            field
            for field in snapshot.tariff_stale_fields
            if field
            not in {
                "off_peak",
                "intelligent_slot",
                "current_import_rate",
                "offpeak_end",
            }
        ),
    )
