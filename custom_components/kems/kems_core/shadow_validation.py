"""Independent safety and tracking checks for KEMS shadow control."""

from __future__ import annotations

from math import isfinite
from typing import Any

from .cheap_grid_policy import (
    confirmed_whole_home_tariff,
    observed_battery_power,
    physical_source_age,
)
from .models import ControlConfig, ControlState, SimulationState, Snapshot

_EPSILON = 1e-6
TRACKING_TOLERANCE_KW = 0.35


def _check(key: str, passed: bool, detail: str) -> dict[str, Any]:
    """Return one serialisable shadow-safety check."""
    return {"key": key, "passed": bool(passed), "detail": detail}


def validate_shadow_command(
    control: ControlState,
    config: ControlConfig,
) -> dict[str, Any]:
    """Validate one desired command envelope independently of ControlEngine."""
    charge = max(float(control.desired_charge_power_kw), 0.0)
    battery_home = max(float(control.desired_battery_to_home_power_kw), 0.0)
    export = max(float(control.desired_battery_export_power_kw), 0.0)
    discharge = max(float(control.desired_total_discharge_power_kw), 0.0)
    minimum_soc = float(control.desired_min_soc_percent)
    # Paid battery export preserves the full configured planning reserve.
    # Only non-exporting household operation may use the guarded 10% floor.
    # Islanded operation separately retains its higher reserve.
    minimum_allowed_soc = max(
        config.island_reserve_percent if control.island_mode_active else 0.0,
        config.normal_reserve_percent if export > 0.01 else 10.0,
    )

    checks = [
        _check(
            "non_negative_targets",
            min(
                control.desired_charge_power_kw,
                control.desired_battery_to_home_power_kw,
                control.desired_battery_export_power_kw,
                control.desired_total_discharge_power_kw,
            )
            >= -_EPSILON,
            "charge, home, export and total-discharge requests must be non-negative",
        ),
        _check(
            "charge_limit",
            charge <= config.max_charge_kw + _EPSILON,
            f"charge {charge:.3f}kW <= configured {config.max_charge_kw:.3f}kW",
        ),
        _check(
            "discharge_limit",
            discharge <= config.max_discharge_kw + _EPSILON,
            (
                f"total discharge {discharge:.3f}kW <= configured "
                f"{config.max_discharge_kw:.3f}kW"
            ),
        ),
        _check(
            "export_limit",
            export <= config.export_limit_kw + _EPSILON,
            (
                f"battery export {export:.3f}kW <= configured "
                f"{config.export_limit_kw:.3f}kW"
            ),
        ),
        _check(
            "inverter_limit",
            float(control.total_kh7_ac_output_kw)
            <= config.inverter_limit_kw + _EPSILON,
            (
                f"KH7 output {control.total_kh7_ac_output_kw:.3f}kW <= configured "
                f"{config.inverter_limit_kw:.3f}kW"
            ),
        ),
        _check(
            "discharge_components",
            battery_home + export <= discharge + 0.01,
            "battery-to-home plus battery export must not exceed total discharge",
        ),
        _check(
            "no_charge_discharge_conflict",
            not (charge > 0.01 and discharge > 0.01),
            "a shadow command must not request battery charge and discharge together",
        ),
        _check(
            "minimum_soc",
            minimum_allowed_soc - _EPSILON <= minimum_soc <= 100.0,
            (
                f"minimum SOC {minimum_soc:.1f}% must remain at/above "
                f"{minimum_allowed_soc:.1f}% "
                f"({'paid export' if export > 0.01 else 'non-exporting household'} "
                "floor; island reserve enforced separately)"
            ),
        ),
        _check(
            "export_permission",
            bool(control.desired_grid_export_allowed) or export <= 0.01,
            "battery export must be zero whenever grid export is not permitted",
        ),
        _check(
            "island_export_block",
            not control.island_mode_active or export <= 0.01,
            "deliberate grid export must remain zero while islanded",
        ),
        _check(
            "site_import_limit",
            (
                config.site_import_limit_kw is None
                or float(control.total_site_import_kw)
                <= config.site_import_limit_kw + _EPSILON
            ),
            "planned site import must stay within the configured site limit",
        ),
        _check(
            "fresh_data",
            bool(control.data_fresh),
            "required control inputs must be fresh",
        ),
        _check(
            "planner_safe",
            bool(control.plan_safe),
            "ControlEngine must independently mark the desired plan safe",
        ),
    ]
    failed = [item for item in checks if not item["passed"]]
    return {
        "scope": "desired_command_envelope_only",
        "physical_delivery_verified": False,
        "passed": not failed,
        "passed_checks": len(checks) - len(failed),
        "total_checks": len(checks),
        "failed_checks": [item["key"] for item in failed],
        "checks": checks,
    }


def shadow_plan_vs_outcome(
    control: ControlState,
    simulation: SimulationState,
    *,
    tolerance_kw: float = TRACKING_TOLERANCE_KW,
) -> dict[str, Any]:
    """Compare the desired command with the current digital-twin routing."""
    target = {
        "charge_kw": round(max(float(control.desired_charge_power_kw), 0.0), 3),
        "battery_to_home_kw": round(
            max(float(control.desired_battery_to_home_power_kw), 0.0), 3
        ),
        "battery_export_kw": round(
            max(float(control.desired_battery_export_power_kw), 0.0), 3
        ),
        "total_discharge_kw": round(
            max(float(control.desired_total_discharge_power_kw), 0.0), 3
        ),
    }

    charge = simulation.current_simulated_battery_charge_power_kw
    home = simulation.current_simulated_battery_to_home_power_kw
    export = simulation.current_simulated_battery_export_power_kw
    observed = {
        "charge_kw": None if charge is None else round(max(float(charge), 0.0), 3),
        "battery_to_home_kw": None if home is None else round(max(float(home), 0.0), 3),
        "battery_export_kw": (
            None if export is None else round(max(float(export), 0.0), 3)
        ),
        "total_discharge_kw": (
            None
            if home is None and export is None
            else round(max(float(home or 0.0), 0.0) + max(float(export or 0.0), 0.0), 3)
        ),
    }

    differences: dict[str, float | None] = {}
    within: dict[str, bool | None] = {}
    for key, target_value in target.items():
        observed_value = observed.get(key)
        if observed_value is None:
            differences[key] = None
            within[key] = None
            continue
        difference = float(observed_value) - float(target_value)
        differences[key] = round(difference, 3)
        within[key] = abs(difference) <= max(tolerance_kw, 0.0)

    scored = [value for value in within.values() if value is not None]
    score = (
        round(100.0 * sum(1 for value in scored if value) / len(scored), 1)
        if scored
        else None
    )
    return {
        "basis": "digital_twin",
        "tolerance_kw": round(max(tolerance_kw, 0.0), 3),
        "target": target,
        "outcome": observed,
        "difference": differences,
        "within_tolerance": within,
        "tracking_score_percent": score,
        "available": bool(scored),
    }


def cheap_outcome_safety(
    control: ControlState,
    simulation: SimulationState,
    snapshot: Snapshot,
    config: ControlConfig,
) -> dict[str, Any]:
    """Separate zero-discharge intent, simulated routing and measured CT flow.

    The shadow twin can diverge from the resolved live tariff. A modelled
    export is not a meter observation. Even simultaneous physical export
    and battery discharge do not establish the export's battery fraction.
    Report sample evidence only; never grant or revoke hardware authority.
    """
    result: dict[str, Any] = {
        "reporting_only": True,
        "hardware_write_authorised": False,
        "scope": "confirmed_whole_home_cheap_zero_discharge_intent",
        "model_status": "not_applicable",
        "physical_status": "not_applicable",
        "physical_battery_export_proven": False,
        "tolerance_kw": TRACKING_TOLERANCE_KW,
    }
    if (
        not confirmed_whole_home_tariff(snapshot)
        or control.desired_grid_export_allowed
        or control.desired_total_discharge_power_kw > 0.01
        or control.island_mode_active
        or not control.grid_available
    ):
        return result

    def power(value: Any) -> float | None:
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and isfinite(value)
            and value >= 0.0
        ):
            return float(value)
        return None

    home = power(simulation.current_simulated_battery_to_home_power_kw)
    export = power(simulation.current_simulated_battery_export_power_kw)
    result["model_battery_export_kw"] = export
    result["model_battery_discharge_kw"] = (
        home + export if home is not None and export is not None else None
    )
    result["model_status"] = (
        "unexpected_simulated_discharge"
        if (home or 0.0) + (export or 0.0) > TRACKING_TOLERANCE_KW
        else (
            "within_tolerance"
            if home is not None and export is not None
            else "unverified"
        )
    )
    grid = power(snapshot.grid_export_kw)
    grid_age = physical_source_age(snapshot, "grid_export_kw")
    battery = observed_battery_power(snapshot, max_age_seconds=60.0)
    result["physical_grid_export_kw"] = grid
    result["grid_export_age_seconds"] = grid_age
    result["physical_status"] = "unverified"
    if (
        grid is None
        or grid_age is None
        or not 0 <= grid_age <= 60.0
        or "grid_export_kw" in snapshot.stale_fields
        or battery is None
        or abs(grid_age - battery[1]) > 5.0
    ):
        return result
    signed = battery[0] * (1 if config.battery_power_positive_is_discharge else -1)
    result["physical_battery_discharge_kw"] = max(signed, 0.0)
    result["battery_power_age_seconds"] = battery[1]
    if grid > TRACKING_TOLERANCE_KW:
        result["physical_status"] = (
            "grid_export_and_battery_discharge_observed"
            if signed > TRACKING_TOLERANCE_KW
            else "grid_export_observed_battery_discharge_not_observed"
        )
    elif signed > TRACKING_TOLERANCE_KW:
        result["physical_status"] = "battery_discharge_observed"
    else:
        result["physical_status"] = "within_tolerance"
    return result


def shadow_recorder_status(
    *,
    operating_mode: str,
    emergency_stop: bool,
    shadow_safety_passed: bool,
    ready: bool,
    real_backend_available: bool,
    commands_permitted: bool,
) -> str:
    """Label the *comparison recorder*, not the independent FoxESS controller.

    The recorder has no hardware backend by design. It must never claim live
    control is blocked solely because its own hardware writes are forbidden.
    """
    if emergency_stop:
        return "Emergency stop"
    if not shadow_safety_passed:
        return "Shadow safety check failed — live control status separate"
    if operating_mode == "shadow":
        return "Shadow active"
    if operating_mode == "control":
        if not real_backend_available:
            return "Shadow comparison — live backend unavailable"
        if not commands_permitted:
            return "Shadow comparison — live controller not permitted"
        return "Shadow comparison active — live control permitted"
    if operating_mode == "simulate":
        return "Ready for shadow" if ready else "Simulation validation"
    return "Observe only"
