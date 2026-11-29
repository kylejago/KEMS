"""Shared cheap-period intent and power limits, independent of tariff authority.

Callers must independently establish the current window, physical telemetry,
site safety and permission to charge or hold. A zero charging target does not
end an authorised household grid hold. This module performs no hardware I/O.
"""

from __future__ import annotations

from dataclasses import replace
from math import isfinite
from typing import Any

EV_CHEAP_BATTERY_CHARGE_CAP_KW = 5.0
EV_CHEAP_GRID_IMPORT_RESERVE_KW = 0.75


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
