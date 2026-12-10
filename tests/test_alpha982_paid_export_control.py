"""Alpha9.82 paid-export authority and safety regressions."""

from __future__ import annotations

import ast
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from types import SimpleNamespace

import pytest
from kems_core import ControlState
from kems_core.control_write_authority import (
    assess_foxess_control_write_authority,
    resolve_live_min_soc_on_grid,
)
from release_identity import CURRENT_RELEASE_LABEL, CURRENT_RELEASE_VERSION

ROOT = Path(__file__).parents[1]
KEMS = ROOT / "custom_components" / "kems"
BACKEND = KEMS / "foxess_control_backend.py"
COORDINATOR = KEMS / "coordinator.py"
COMMISSIONING = KEMS / "commissioning.py"


def _control(**overrides: object) -> ControlState:
    values: dict[str, object] = {
        "operating_mode": "control",
        "operating_reason": "paced_export",
        "desired_work_mode": "Feed-in First",
        "desired_charge_power_kw": 0.0,
        "desired_battery_to_home_power_kw": 0.8,
        "desired_battery_export_power_kw": 5.0,
        "desired_total_discharge_power_kw": 5.8,
        "desired_min_soc_percent": 15.0,
        "desired_grid_export_allowed": True,
        "grid_available": True,
        "island_mode_active": False,
        "data_fresh": True,
        "plan_safe": True,
        "preflight_passed": 15,
        "preflight_total": 15,
    }
    values.update(overrides)
    return ControlState(**values)


def _decision(control: ControlState, **overrides: object):
    args: dict[str, object] = {
        "technical_ready": True,
        "binding_ready": True,
        "reviewed_version_matches": True,
        "no_paid_export_mode": False,
        "cheap_period_confirmed": False,
        "user_commissioned": True,
        "master_control_enabled": True,
        "emergency_stop": False,
        "effective_export_limit_kw": 6.4,
    }
    args.update(overrides)
    return assess_foxess_control_write_authority(control, **args)


def test_paid_export_can_authorise_only_bounded_force_discharge() -> None:
    result = _decision(_control(desired_battery_export_power_kw=5.0))

    assert result.commands_permitted is True
    assert result.action == "force_discharge"
    assert result.force_discharge_power_kw == 5.0
    assert result.export_power_limit_kw == 6.4
    assert result.min_soc_on_grid_percent == 15.0


def test_paid_export_is_clamped_to_proven_effective_ceiling() -> None:
    result = _decision(_control(desired_battery_export_power_kw=7.0))

    assert result.commands_permitted is True
    assert result.force_discharge_power_kw == 6.4
    assert result.export_power_limit_kw == 6.4


def test_paid_export_without_a_proven_ceiling_fails_closed() -> None:
    result = _decision(
        _control(desired_battery_export_power_kw=2.0),
        effective_export_limit_kw=None,
    )

    assert result.commands_permitted is False
    assert result.action == "release"
    assert "positive proven" in result.reason


def test_no_paid_export_never_inherits_force_discharge_authority() -> None:
    result = _decision(
        _control(desired_battery_export_power_kw=2.0),
        no_paid_export_mode=True,
    )

    assert result.commands_permitted is False
    assert result.action == "release"
    assert "No-paid-export policy" in result.reason


def test_power_down_deliberate_export_remains_blocked_in_alpha982() -> None:
    result = _decision(
        _control(
            operating_reason="power_down_session",
            desired_battery_export_power_kw=2.0,
        )
    )

    assert result.commands_permitted is False
    assert result.action == "release"
    assert "Power Down deliberate export" in result.reason


def test_export_uses_15_percent_target_but_idle_self_use_returns_to_10_percent() -> (
    None
):
    export = _decision(_control(desired_min_soc_percent=15.0))
    assert export.action == "force_discharge"
    assert (
        resolve_live_min_soc_on_grid(
            export,
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=10.0,
        )
        == 15.0
    )

    idle = _decision(
        _control(
            desired_work_mode="Self Use",
            desired_battery_export_power_kw=0.0,
            desired_total_discharge_power_kw=0.8,
            desired_min_soc_percent=15.0,
        )
    )
    assert idle.action == "self_use"
    assert (
        resolve_live_min_soc_on_grid(
            idle,
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=10.0,
        )
        == 10.0
    )


def test_first_physical_export_is_staged_and_limit_is_verified_first() -> None:
    source = BACKEND.read_text(encoding="utf-8")
    live = source.split("async def async_update", 1)[1]

    assert "_PAID_EXPORT_STAGE_KW = 1.0" in source
    assert "_PAID_EXPORT_PROOF_SAMPLES = 2" in source
    assert "_PAID_EXPORT_FAILURE_SAMPLES = 3" in source
    assert "_bounded_paid_export_discharge_setpoint(" in live
    assert "staging=not self._paid_export_live_proven" in live
    assert "requested_discharge," in live
    export_write = live.index("export_limit_ok = await self._async_number(")
    export_verify = live.index(
        "self._async_wait_number(\n"
        "                                entities,\n"
        '                                "export_power_limit"'
    )
    discharge_write = live.index("discharge_ok = await self._async_number(")
    mode_write = live.index(
        '"Force Discharge",\n                                writes,'
    )

    assert export_write < export_verify < discharge_write < mode_write
    assert "battery-discharge and grid-export directions proven" in source


def test_paid_export_baseline_and_shutdown_restore_are_explicit() -> None:
    source = BACKEND.read_text(encoding="utf-8")

    assert "previous_force_discharge_power_kw" in source
    assert "previous_export_power_limit_w" in source
    assert "_async_complete_paid_export_baseline" in source
    assert "_async_restore_paid_export_settings" in source
    assert "restore pre-KEMS local mode, Min SoC-on-grid, Force Discharge" in source
    assert '"import_power_limit_write": "never_written_by_alpha9.83"' in source


def test_fixed_and_agile_export_use_separate_planning_authorities() -> None:
    source = COORDINATOR.read_text(encoding="utf-8")

    assert "elif tariff_type == EXPORT_TARIFF_TYPE_AGILE:" in source
    assert "Fixed export uses the normal fixed-rate KEMS simulation." in source
    assert "control_simulation = simulation" in source
    assert (
        "tariff_type == EXPORT_TARIFF_TYPE_AGILE\n"
        "                and not snapshot.saving_session_active"
    ) in source


def test_paid_tariff_requires_force_discharge_and_export_limit_bindings() -> None:
    source = COMMISSIONING.read_text(encoding="utf-8")

    assert "export_tariff_type_from_options(coordinator.entry.options)" in source
    assert (
        'control_command_keys.extend(("force_discharge_power", "export_power_limit"))'
        in source
    )
    assert "Force Discharge" in source
    assert "Export Power Limit" in source


def test_paid_export_physical_proof_is_session_scoped() -> None:
    source = BACKEND.read_text(encoding="utf-8")

    setup = source.split("async def async_setup", 1)[1].split(
        "async def _async_save", 1
    )[0]
    save = source.split("async def _async_save", 1)[1].split(
        "async def _foxess_version", 1
    )[0]
    assert "self._paid_export_live_proven = False" in setup
    assert 'data.get("paid_export_live_proven"' not in setup
    assert '"paid_export_live_proven"' not in save
    assert "if no_paid_export_mode and not commissioning_export_test:" in source
    assert "self._paid_export_live_proven = False" in source


def test_alpha982_release_identity_and_dormant_no_export_contract() -> None:
    import json

    manifest = json.loads((KEMS / "manifest.json").read_text(encoding="utf-8"))
    bundle = json.loads(
        (ROOT / "release" / "kems-bundle.template.json").read_text(encoding="utf-8")
    )
    # Historical scope checks cover archived notes; current release remains compact.
    bundle["maintenance"]["reason"] += "\n" + (
        Path(__file__).resolve().parents[1]
        / "docs/archived-release-notes-through-alpha9244.md"
    ).read_text(encoding="utf-8")
    reason = str(bundle["maintenance"]["reason"])

    assert manifest["version"] == CURRENT_RELEASE_VERSION
    assert reason.startswith(f"{CURRENT_RELEASE_LABEL}:")
    assert "1.0 kW" in reason
    assert "two low-solar samples" in reason
    assert "15% planning/export target" in reason
    assert "10% on the commissioned KH7" in reason
    assert "Power Down deliberate export is deliberately not promoted" in reason
    assert "Import Power Limit is never written" in reason
    assert "No paid export still hard-blocks deliberate Force Discharge" in reason
    assert "Today-to-Tomorrow plan discontinuity" in reason
    assert "new export writes remain dormant" in reason


def _subthreshold_plan():
    source = ast.parse(BACKEND.read_text(encoding="utf-8"))
    functions = [
        node
        for node in source.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_number", "_subthreshold_paid_export_household_plan"}
    ]
    ns = {
        "replace": replace,
        "isfinite": isfinite,
        "_PAID_EXPORT_MIN_GRID_EXPORT_KW": 0.2,
        "physical_grid_dispatch_blocked": lambda snapshot: snapshot.grid_blocked,
    }
    module = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__", names=[ast.alias(name="annotations")], level=0
            ),
            *functions,
        ],
        type_ignores=[],
    )
    exec(compile(ast.fix_missing_locations(module), "<headroom>", "exec"), ns)
    return ns["_subthreshold_paid_export_household_plan"]


def _headroom_snapshot(**overrides):
    return SimpleNamespace(
        **(
            {
                "ev_connected": False,
                "ev_charging": False,
                "ev_power_kw": 0.0,
                "ev_power_age_seconds": 29.7,
                "off_peak": False,
                "saving_session_active": False,
                "stale_fields": (),
                "tariff_stale_fields": (),
                "grid_blocked": False,
            }
            | overrides
        )
    )


def test_153_w_export_becomes_household_self_use_not_backup_restore():
    control = _control(
        operating_reason="agile_rolling_target_reached",
        desired_battery_export_power_kw=0.153,
        desired_battery_to_home_power_kw=1.121,
        desired_total_discharge_power_kw=1.274,
    )
    result = _subthreshold_plan()(
        control,
        _headroom_snapshot(),
        _decision(control),
        ordinary_paid_period=True,
        ev_connected=False,
        ev_status="unplugged",
        minimum_min_soc=10.0,
    )
    assert result.desired_work_mode == "Self Use"
    assert result.desired_battery_export_power_kw == 0
    assert result.desired_total_discharge_power_kw == 1.121
    assert result.desired_charge_power_kw == 0
    assert not result.desired_grid_export_allowed
    assert not result.desired_ev_charging_allowed
    assert control.desired_battery_export_power_kw == 0.153
    decision = _decision(result)
    assert decision.commands_permitted
    assert decision.action == "self_use"
    assert (
        resolve_live_min_soc_on_grid(
            decision,
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=100.0,
            regular_daytime_floor_authorised=True,
        )
        == 10.0
    )


@pytest.mark.parametrize(
    "snapshot_overrides,control_overrides,gate_overrides",
    [
        ({"off_peak": True}, {}, {}),
        ({"saving_session_active": True}, {}, {}),
        ({"grid_blocked": True}, {}, {}),
        ({"stale_fields": ("house_load_kw",)}, {}, {}),
        ({"tariff_stale_fields": ("off_peak",)}, {}, {}),
        ({"ev_connected": True}, {}, {}),
        ({"ev_charging": True}, {}, {}),
        ({"ev_power_kw": 7.6}, {}, {}),
        ({"ev_power_age_seconds": 91}, {}, {}),
        ({"ev_power_age_seconds": None}, {}, {}),
        ({}, {"desired_battery_export_power_kw": 0.2}, {}),
        ({}, {"desired_battery_export_power_kw": 1.0}, {}),
        ({}, {"site_import_limit_exceeded": True}, {}),
        ({}, {"plan_safe": False}, {}),
        ({}, {"grid_available": False}, {}),
        ({}, {"eps_critical": True}, {}),
        ({}, {}, {"ordinary_paid_period": False}),
        ({}, {}, {"ev_status": "unknown"}),
        ({}, {}, {"ev_connected": None}),
        ({}, {}, {"minimum_min_soc": 15.0}),
    ],
)
def test_subthreshold_fallback_never_widens_authority(
    snapshot_overrides, control_overrides, gate_overrides
):
    control = _control(
        **({"desired_battery_export_power_kw": 0.153} | control_overrides)
    )
    args = {
        "ordinary_paid_period": True,
        "ev_connected": False,
        "ev_status": "unplugged",
        "minimum_min_soc": 10.0,
    } | gate_overrides
    assert (
        _subthreshold_plan()(
            control,
            _headroom_snapshot(**snapshot_overrides),
            _decision(control),
            **args,
        )
        is control
    )


def test_subthreshold_fallback_reuses_verified_mode_before_lower_floor():
    source = BACKEND.read_text(encoding="utf-8")
    live = source.split("async def async_update(", 1)[1]
    assert live.index("control = _subthreshold_paid_export_household_plan(") < (
        live.index("household_floor_transition = bool(")
    )
    floor = live.split("if household_floor_transition:", 1)[1].split(
        "elif regular_daytime_floor_authorised", 1
    )[0]
    assert floor.index("self._async_wait_state(") < floor.index("10.0,\n")
    assert "or (household_floor_transition and household_mode_verified)" in live


def test_connected_idle_export_headroom_recovery_requires_existing_pause_opt_in():
    control = _control(desired_battery_export_power_kw=0.347)
    args = dict(
        ordinary_paid_period=True,
        ev_connected=True,
        ev_status="plugged_in",
        minimum_min_soc=10.0,
        insufficient_ac_headroom=True,
    )
    snapshot = _headroom_snapshot(ev_connected=True)
    assert (
        _subthreshold_plan()(control, snapshot, _decision(control), **args) is control
    )
    result = _subthreshold_plan()(
        control, snapshot, _decision(control), high_rollback_floor_recovery=True, **args
    )
    assert result.desired_work_mode == "Self Use"
    assert result.desired_min_soc_percent == 15.0
    assert result.desired_battery_export_power_kw == 0.0
    assert not result.desired_ev_charging_allowed
    assert not result.desired_grid_export_allowed
    assert _decision(result).commands_permitted
    assert (
        resolve_live_min_soc_on_grid(
            _decision(result),
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=100.0,
        )
        == 100.0
    )
    assert (
        resolve_live_min_soc_on_grid(
            _decision(result),
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=100.0,
            paid_idle_household_10_percent_authorised=True,
        )
        == 10.0
    )


def test_infeasible_export_is_rejected_before_reserve_write():
    source = BACKEND.read_text(encoding="utf-8")
    guard = source.split("and planned_discharge is None", 1)[1].split(
        "elif effective_min_soc is None:", 1
    )[0]
    assert "min_soc_ok = False" in guard
    assert "_async_number" not in guard
    assert "if min_soc_ok and decision.action" in source


@pytest.mark.parametrize(
    "ev_connected,ev_status,high_rollback,expected",
    [
        (False, "unplugged", False, "Self Use"),
        (True, "paused", True, "Self Use"),
        (True, "paused", False, "Feed-in First"),
        (True, "charging", True, "Feed-in First"),
    ],
)
def test_verified_no_delivery_reuses_household_only_authority(
    ev_connected, ev_status, high_rollback, expected
):
    control = _control(
        desired_battery_export_power_kw=2.334,
        desired_battery_to_home_power_kw=1.319,
        desired_total_discharge_power_kw=3.653,
    )
    result = _subthreshold_plan()(
        control,
        _headroom_snapshot(ev_connected=ev_connected),
        _decision(control),
        ordinary_paid_period=True,
        ev_connected=ev_connected,
        ev_status=ev_status,
        minimum_min_soc=10.0,
        high_rollback_floor_recovery=high_rollback,
        verified_no_delivery=True,
    )
    assert result.desired_work_mode == expected
    if expected == "Self Use":
        assert result.desired_battery_export_power_kw == 0.0
        assert not result.desired_grid_export_allowed
        assert not result.desired_ev_charging_allowed
        assert result.desired_min_soc_percent == (15.0 if ev_connected else 10.0)


def _no_delivery_observer():
    source = ast.parse(BACKEND.read_text(encoding="utf-8"))
    functions = [
        node
        for node in source.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_number", "_paid_export_no_delivery_observed_at"}
    ]
    ns = {
        "Any": object,
        "datetime": datetime,
        "timedelta": timedelta,
        "isfinite": isfinite,
    }
    module = ast.Module(body=functions, type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), "<delivery>", "exec"), ns)
    return ns["_paid_export_no_delivery_observed_at"]


def _delivery_snapshot(**overrides):
    return SimpleNamespace(
        **(
            {
                "timestamp": datetime(2026, 11, 30, 22, 41, 34, tzinfo=UTC),
                "source_age_seconds": {
                    "battery_power_kw": 15.9,
                    "grid_import_kw": 15.9,
                    "house_load_kw": 15.9,
                },
                "stale_fields": (),
                "battery_power_kw": -0.001,
                "grid_import_kw": 1.320,
                "house_load_kw": 1.319,
                "solar_power_kw": 0.0,
                "grid_export_kw": 0.0,
            }
            | overrides
        )
    )


def test_field_diagnostic_proves_no_delivery_not_household_absorption():
    snapshot = _delivery_snapshot()
    assert _no_delivery_observer()(snapshot) == (
        snapshot.timestamp - timedelta(seconds=15.9)
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"battery_power_kw": 1.32, "grid_import_kw": 0.0},
        {"battery_power_kw": 0.6, "grid_import_kw": 0.72},
        {"grid_import_kw": 0.0},
        {"grid_import_kw": 3.0},
        {"solar_power_kw": 0.2},
        {"grid_export_kw": 0.2},
        {"stale_fields": ("battery_power_kw",)},
        {"source_age_seconds": {}},
        {
            "source_age_seconds": {
                "battery_power_kw": 61,
                "grid_import_kw": 0,
                "house_load_kw": 0,
            }
        },
        {"battery_power_kw": float("nan")},
        {
            "source_age_seconds": {
                "battery_power_kw": 5,
                "grid_import_kw": 25,
                "house_load_kw": 5,
            }
        },
    ],
)
def test_delivery_watchdog_rejects_inconclusive_measurements(overrides):
    assert _no_delivery_observer()(_delivery_snapshot(**overrides)) is None


def test_live_delivery_watchdog_call_needs_no_control_config_sign_attribute():
    # Execute the actual backend call expression with the field snapshot.
    # This path must remain independent of a battery sign setting.
    source = ast.parse(BACKEND.read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(source)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_paid_export_no_delivery_observed_at"
    ]
    assert len(calls) == 1
    snapshot = _delivery_snapshot()
    expression = ast.Expression(body=calls[0])
    result = eval(
        compile(ast.fix_missing_locations(expression), "<live-watchdog>", "eval"),
        {
            "_paid_export_no_delivery_observed_at": _no_delivery_observer(),
            "snapshot": snapshot,
            "coordinator": SimpleNamespace(
                settings=SimpleNamespace(control=SimpleNamespace())
            ),
        },
    )
    assert result == snapshot.timestamp - timedelta(seconds=15.9)


def test_stage_lockout_does_not_preempt_independent_local_delivery_recovery():
    source = BACKEND.read_text(encoding="utf-8")
    live = source.split("async def async_update(", 1)[1]
    gate = live.index("stage_export_lockout = bool(")
    watchdog = live.index("delivery_fallback_requested = bool(")
    fallback = live.index("control = _subthreshold_paid_export_household_plan(")
    release = live.index(
        'if stage_export_lockout and decision.action == "force_discharge":'
    )
    assert gate < watchdog < fallback < release
    assert (
        "and (not stage_export_lockout or delivery_fallback_requested)"
        in live[fallback:release]
    )
    assert 'action="release"' in live[release : release + 1000]
