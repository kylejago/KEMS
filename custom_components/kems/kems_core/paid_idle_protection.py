"""Bounded paid-day EV protection, separate from external rollback settings."""

from __future__ import annotations

from math import ceil, isfinite
from typing import Any

from .cheap_grid_policy import observed_battery_power, physical_source_age


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if isfinite(value) else None


def bounded_paid_idle_protection_floor(
    snapshot: Any,
    *,
    observed_floor: float | None,
    site_limit_kw: float | None,
    positive_is_discharge: bool,
) -> float | None:
    """Return a scoped live floor, or None without independent evidence.

    Not a grant to discharge to the EV, resume it, or charge the battery.
    The whole-bus floor can cause limited reserve replenishment due to SOC
    quantisation. Retain an already protective floor when SOC reaches it
    rather than adding another percentage point on every scan.
    """
    soc = _finite(getattr(snapshot, "battery_soc", None))
    grid = _finite(getattr(snapshot, "grid_import_kw", None))
    export = _finite(getattr(snapshot, "grid_export_kw", None))
    ev = _finite(getattr(snapshot, "ev_power_kw", None))
    ev_age = _finite(getattr(snapshot, "ev_power_age_seconds", None))
    limit = _finite(site_limit_kw)
    floor = _finite(observed_floor)
    stale = set(getattr(snapshot, "stale_fields", ()) or ())
    ages = [
        physical_source_age(snapshot, field)
        for field in ("battery_soc", "grid_import_kw")
    ]
    battery = observed_battery_power(snapshot, max_age_seconds=60.0)
    if (
        getattr(snapshot, "ev_connected", None) is not True
        or getattr(snapshot, "ev_charging", None) is not False
        or soc is None
        or not 15.0 <= soc <= 100.0
        or grid is None
        or grid < 0.0
        or export is None
        or not 0.0 <= export <= 0.05
        or ev is None
        or not 0.0 <= ev <= 0.05
        or ev_age is None
        or not 0.0 <= ev_age <= 60.0
        or limit is None
        or limit <= 0.0
        or floor is None
        or not 10.0 <= floor <= 100.0
        or {"battery_soc", "grid_import_kw", "grid_export_kw", "ev_power_kw"} & stale
        or any(age is None or not 0 <= age <= 60.0 for age in ages)
        or battery is None
    ):
        return None
    discharge = battery[0] if positive_is_discharge else -battery[0]
    if grid + max(discharge, 0.0) > limit + 0.001:
        return None
    target = float(min(100, max(15, ceil(soc) + 1)))
    if floor >= soc:
        return max(15.0, min(floor, target))
    return target


def retain_paid_idle_protection_floor(
    snapshot: Any,
    *,
    observed_floor: float | None,
    site_limit_kw: float | None,
    positive_is_discharge: bool,
) -> float | None:
    """Retain, never lower or raise, an independently observed bus hold.

    This is deliberately independent of Ohme telemetry. The caller must
    establish owned, observed Self Use and ordinary paid-day authority.
    Fresh physical SOC, CT and battery power must demonstrate that the
    existing floor is already protective. Missing proof grants nothing.
    """
    soc = _finite(getattr(snapshot, "battery_soc", None))
    floor = _finite(observed_floor)
    grid = _finite(getattr(snapshot, "grid_import_kw", None))
    limit = _finite(site_limit_kw)
    stale = set(getattr(snapshot, "stale_fields", ()) or ())
    ages = [
        physical_source_age(snapshot, field)
        for field in ("battery_soc", "grid_import_kw", "grid_export_kw")
    ]
    export = _finite(getattr(snapshot, "grid_export_kw", None))
    battery = observed_battery_power(snapshot, max_age_seconds=60.0)
    if (
        soc is None
        or floor is None
        or not 0.0 <= soc <= floor
        or not 15.0 <= floor < 100.0
        or grid is None
        or limit is None
        or not 0.0 <= grid <= limit
        or limit <= 0.0
        or export is None
        or not 0.0 <= export <= 0.05
        or {"battery_soc", "grid_import_kw", "grid_export_kw"} & stale
        or any(age is None or not 0 <= age <= 60.0 for age in ages)
        or battery is None
    ):
        return None
    discharge = battery[0] if positive_is_discharge else -battery[0]
    if discharge > 0.15 or grid + max(discharge, 0.0) > limit + 0.001:
        return None
    return floor
