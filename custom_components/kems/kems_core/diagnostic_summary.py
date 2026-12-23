"""Bounded read-only projection of native and downloaded KEMS diagnostics."""

import re


def _section(value):
    return value if isinstance(value, dict) else {}


def _value(value):
    if isinstance(value, (float, int)) and abs(value) < 1e12:
        return value
    return None


def summary(document):
    """Exclude settings, identifiers, free text and detailed histories."""
    root = _section(document)
    data = _section(root.get("data", root))
    version = _section(data.get("updates")).get("running_kems_version")
    version = version or _section(root.get("integration_manifest")).get("version")
    valid = re.fullmatch(r"[0-9]+[.][0-9a-zA-Z.-]{1,46}", str(version))
    result = {
        "running_version": version if valid else None,
        "last_update_success": _value(data.get("last_update_success")),
    }
    fields = {
        "snapshot": (
            "battery_soc grid_import_kw grid_export_kw house_load_kw battery_power_kw "
            "solar_power_kw ev_connected ev_charging ev_power_kw off_peak "
            "intelligent_slot saving_session_active"
        ),
        "quality": "score configured available",
        "source_freshness": "cheap_period_confirmed",
        "control": (
            "plan_safe commands_permitted grid_available island_mode_active "
            "desired_charge_power_kw desired_battery_export_power_kw "
            "site_import_limit_kw site_import_limit_exceeded"
        ),
        "updates": "restart_activation_pending pending",
        "simulation": "current_simulated_battery_export_power_kw",
    }
    for section, keys in fields.items():
        source = _section(data.get(section))
        for key in keys.split():
            result[f"{section}.{key}"] = _value(source.get(key))
    for key in ("stale_fields", "tariff_stale_fields"):
        stale = _section(data.get("source_freshness")).get(key)
        count = len(stale) if isinstance(stale, (list, tuple)) else None
        result[key + "_count"] = count
    recovery = _section(data.get("roi_reward_audit")).get("completed_event_recovery")
    result["unresolved_rewards"] = _value(_section(recovery).get("unresolved_count"))
    trace = _section(data.get("ev_charge_trace"))
    overnight = _section(trace.get("regular_overnight_charge_summary"))
    slots = overnight.get("half_hours")
    # Project only existing results. Never run the planner or load history.
    metrics = {
        "whole_home_cheap_slot_detection.primary": "state age_seconds",
        "whole_home_cheap_slot_detection": "operationally_qualified",
        "agile_budget_reconciliation": "plan_above_physical_budget_kwh",
        "recent_household_import_review": (
            "eligible_bracketed_seconds both_endpoints_import_at_least_500w_seconds"
        ),
        "solar_routing_shadow_continuity": "ha_state_matches_cached_status",
        "roi_reward_audit": "supplier_settled_pence unsettled_total_pence",
        "coordinator_performance": "scan_elapsed_seconds scan_thread_cpu_seconds",
        "coordinator_performance.stage_seconds": "agile_rolling_price_optimisation",
    }
    for group in ("solar", "house", "house_non_ev"):
        metrics[f"forecast_validation.qualified_holdout.{group}"] = (
            "qualified_days baseline_mae_kwh corrected_mae_kwh"
        )
    for path, keys in metrics.items():
        source = data
        for part in path.split("."):
            source = _section(source.get(part))
        for key in keys.split():
            result[f"{path}.{key}"] = _value(source.get(key))
    for key in (
        "other_zero_target_samples",
        "full_hold_samples",
        "zero_while_charging_samples",
        "zero_without_charge_samples",
        "zero_delivery_unknown_samples",
    ):
        counts = (
            [_section(slot).get(key) for slot in slots]
            if isinstance(slots, list)
            else []
        )
        valid = counts and all(type(n) is int and n >= 0 for n in counts)
        result[f"overnight.{key}"] = sum(counts) if valid else None
    return result


def changes(before, after):
    """Report changed selected values, including lost observations."""
    old, new = summary(before), summary(after)
    return {
        key: {"before": old[key], "after": value}
        for key, value in new.items()
        if old[key] != value or isinstance(old[key], bool) != isinstance(value, bool)
    }
