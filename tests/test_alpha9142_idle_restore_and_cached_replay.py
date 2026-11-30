"""Alpha9.142: pending FoxESS restore and historical cache fast-path regressions."""

from __future__ import annotations

import ast
import asyncio
from datetime import date
from math import isfinite
from pathlib import Path
from types import SimpleNamespace

import pytest
from kems_core.agile_historical_replay_cache import HistoricalReplayCache

ROOT = Path(__file__).parents[1] / "custom_components" / "kems"


def _predicate():
    source = (ROOT / "foxess_control_backend.py").read_text()
    fn = next(
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.FunctionDef) and n.name == "_idle_pending_restore_safe"
    )
    module = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__", names=[ast.alias(name="annotations")], level=0
            ),
            fn,
        ],
        type_ignores=[],
    )
    ns = {
        "_number": lambda v: float(v) if v is not None and isfinite(float(v)) else None
    }
    exec(compile(ast.fix_missing_locations(module), "<idle-gate>", "exec"), ns)
    return ns["_idle_pending_restore_safe"]


def _safe():
    return dict(
        pending=True,
        owned=True,
        last_action="self_use",
        commands_permitted=True,
        decision_action="self_use",
        requested_export_kw=0.0,
        cheap_period_confirmed=False,
        commissioning_export_test=False,
        ev_hold_active=False,
        happy_hour_active=False,
        power_down_active=False,
    )


def test_idle_restore_gate_rejects_any_active_safety_or_energy_workflow():
    gate = _predicate()
    assert gate(**_safe())
    for key, change in (
        ("pending", False),
        ("owned", False),
        ("last_action", "force_discharge"),
        ("last_action", "force_charge"),
        ("commands_permitted", False),
        ("decision_action", "force_discharge"),
        ("decision_action", "force_charge"),
        ("requested_export_kw", 1.0),
        ("requested_export_kw", None),
        ("requested_export_kw", float("nan")),
        ("cheap_period_confirmed", True),
        ("commissioning_export_test", True),
        ("ev_hold_active", True),
        ("happy_hour_active", True),
        ("power_down_active", True),
        ("active_policy_handoff", True),
    ):
        assert not gate(**{**_safe(), key: change}), key


def test_idle_restore_still_requires_real_separate_physical_readback():
    code = (ROOT / "foxess_control_backend.py").read_text()
    guard = (ROOT / "update_maintenance_guard.py").read_text()
    assert "elif _idle_pending_restore_safe(" in code
    assert "restored = await self._async_restore(" in code
    assert "verify_physical_baseline=True," in code
    assert "and not _commissioning_restore_readback_matches(" in code
    assert "FoxESS control restoration pending" in guard


def test_historical_cache_hit_returns_independent_result_without_replay():
    cache = HistoricalReplayCache()
    d, now = date(2026, 10, 25), date(2026, 10, 26)
    inputs = (("battery", 15.0), ("price", 20.0), "config")
    original = cache.evaluate(
        day=d,
        today=now,
        projection=False,
        inputs=inputs,
        calculate=lambda: {"slot_plan": [{"kwh": 2.0}]},
    )
    value = cache.get_cached(day=d, today=now, projection=False, inputs=inputs)
    assert value == original
    value["slot_plan"][0]["kwh"] = 99
    assert (
        cache.get_cached(day=d, today=now, projection=False, inputs=inputs)[
            "slot_plan"
        ][0]["kwh"]
        == 2.0
    )
    assert cache.status["hits"] == 2
    assert cache.status["misses"] == 1


@pytest.mark.parametrize(
    "inputs",
    [
        (("battery", 14.0), ("price", 20.0), "config"),
        (("battery", 15.0), ("price", 21.0), "config"),
        (("battery", 15.0), ("price", 20.0), "changed config"),
        (("battery", 15.0, "late sample"), ("price", 20.0), "config"),
    ],
)
def test_changed_history_inputs_recalculate(inputs):
    cache = HistoricalReplayCache()
    d, now = date(2026, 10, 25), date(2026, 10, 26)
    original = (("battery", 15.0), ("price", 20.0), "config")
    cache.evaluate(
        day=d,
        today=now,
        projection=False,
        inputs=original,
        calculate=lambda: {"old": True},
    )
    assert cache.get_cached(day=d, today=now, projection=False, inputs=inputs) is None
    result = cache.evaluate(
        day=d,
        today=now,
        projection=False,
        inputs=inputs,
        calculate=lambda: {"new": True},
    )
    assert result == {"new": True}


def test_live_and_tomorrow_never_serve_cached_values():
    cache = HistoricalReplayCache()
    old, today = date(2026, 10, 25), date(2026, 10, 26)
    cache.evaluate(
        day=old,
        today=today,
        projection=False,
        inputs=("x",),
        calculate=lambda: {"cached": True},
    )
    for day, current, projection in (
        (today, today, False),
        (date(2026, 10, 27), today, True),
        (old, None, False),
        (old, today, True),
    ):
        assert (
            cache.get_cached(
                day=day, today=current, projection=projection, inputs=("x",)
            )
            is None
        )


def test_per_scan_rolling_and_live_hardware_paths_remain_unchanged():
    source = (ROOT / "agile_smart_export.py").read_text()
    runtime = (ROOT / "agile_smart_export_runtime_base.py").read_text()
    rolling = (ROOT / "agile_rolling_replan_runtime.py").read_text()
    coordinator = (ROOT / "coordinator.py").read_text()
    assert "cached_result = await executor(" in source
    assert "await executor(self._compare_day, *compare_args)" in source
    assert "_historical_cached_comparison" in runtime
    assert "runtime.ANALYSIS_REFRESH = timedelta(0)" in rolling
    assert "await self._agile_smart_export.async_update(" in coordinator
    assert "await self._foxess_control.async_update(" in coordinator


def test_active_policy_handover_does_not_replay_external_backup_baseline():
    gate = _predicate()
    assert not gate(**_safe(), active_policy_handoff=True)
    assert gate(**_safe(), active_policy_handoff=False)
    source = (ROOT / "foxess_control_backend.py").read_text()
    assert 'self._previous_work_mode == "Back-up"' in source
    assert "active_policy_handoff=active_policy_handoff" in source
    assert "and _commissioning_restore_readback_matches(" in source
    assert "active_daytime_policy_handoff_verified" in source


def test_pending_restore_survives_restart_without_changing_original_baseline():
    code = (ROOT / "foxess_control_backend.py").read_text()
    backend = next(
        node
        for node in ast.parse(code).body
        if isinstance(node, ast.ClassDef)
        and any(
            isinstance(method, ast.AsyncFunctionDef) and method.name == "_async_restore"
            for method in node.body
        )
    )
    methods = [
        node
        for node in backend.body
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name in {"async_setup", "_async_save"}
    ]
    ns = {
        "_number": lambda v: float(v) if v is not None else None,
        "_LOCAL_WORK_MODES": {"Self Use", "Back-up"},
        "_PAID_EXPORT_PROOF_PROTOCOL": "test-protocol",
    }
    exec(compile(ast.Module(body=methods, type_ignores=[]), "<store>", "exec"), ns)
    saved = {
        "owned": True,
        "commissioning_restore_pending": True,
        "previous_work_mode": "Back-up",
        "previous_min_soc_on_grid": 100.0,
        "paid_export_proof_protocol": "test-protocol",
    }

    async def load():
        return dict(saved)

    async def save(payload):
        saved.update(payload)

    instance = SimpleNamespace(_store=SimpleNamespace(async_load=load, async_save=save))
    asyncio.run(ns["async_setup"](instance))
    assert instance._commissioning_restore_pending is True
    assert instance._previous_work_mode == "Back-up"
    assert instance._previous_min_soc_on_grid == 100.0
    asyncio.run(ns["_async_save"](instance))
    assert saved["commissioning_restore_pending"] is True
    saved["owned"] = False
    asyncio.run(ns["async_setup"](instance))
    assert instance._commissioning_restore_pending is False


def test_reviewed_idle_handoff_preserves_baseline_and_finished_ev_reserve():
    source = (ROOT / "foxess_control_backend.py").read_text()
    assignment = next(
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "active_policy_handoff"
            for target in node.targets
        )
    )
    predicate = compile(ast.Expression(assignment.value), "<handoff>", "eval")

    def allowed(**updates):
        state = SimpleNamespace(
            _commissioning_restore_pending=True,
            _owned=True,
            _last_applied_action="self_use",
            _previous_work_mode="Back-up",
            _previous_min_soc_on_grid=100.0,
            _previous_export_power_limit_w=6400.0,
            _previous_force_discharge_power_kw=5.0,
        )
        decision = SimpleNamespace(
            commands_permitted=True,
            action="self_use",
            reason="Paid-export idle Self Use is inside the bounded live scope",
            min_soc_on_grid_percent=15.0,
        )
        control = SimpleNamespace(
            plan_safe=True,
            data_fresh=True,
            grid_available=True,
            island_mode_active=False,
            eps_critical=False,
            site_import_limit_exceeded=False,
            ev_grid_guard_status="inactive",
            desired_battery_export_power_kw=0.0,
        )
        snapshot = SimpleNamespace(
            saving_session_active=False,
            ev_connected=False,
            ev_charging=False,
            ev_power_kw=0.0,
            ev_power_age_seconds=5,
            stale_fields=(),
        )
        ns = {
            "_number": lambda value: (
                float(value) if value is not None and isfinite(float(value)) else None
            ),
            "self": state,
            "decision": decision,
            "control": control,
            "snapshot": snapshot,
            "ev_status_state": SimpleNamespace(state="unplugged"),
            "ev_connected": False,
            "bridge_paused_verified": False,
            "no_paid_export_mode": False,
            "commissioning_export_test": False,
            "force_restore": False,
            "cheap_period_confirmed": False,
            "power_down_export_authorised": False,
            "happy_hour_charge_authorised": False,
            "happy_hour_house_grid_hold_authorised": False,
            "hold_only_ev_active": False,
            "ev_hold_source_grace_active": False,
            "ev_hold_floor_percent": None,
            "minimum_min_soc_on_grid": 10.0,
            "effective_export_limit_kw": 7.0,
            "coordinator": SimpleNamespace(
                settings=SimpleNamespace(control=SimpleNamespace(max_discharge_kw=7.0))
            ),
        }
        for field, value in updates.items():
            if "." in field:
                name, attr = field.split(".", 1)
                setattr(ns[name], attr, value)
            else:
                ns[field] = value
        return eval(predicate, ns)

    assert allowed()
    assert allowed(
        **{"self._previous_work_mode": "Self Use", "self._previous_min_soc_on_grid": 15}
    )
    finished = {
        "ev_status_state.state": "finished",
        "snapshot.ev_connected": True,
        "ev_connected": True,
    }
    assert allowed(**finished)
    plugged = {**finished, "ev_status_state.state": "plugged_in"}
    assert not allowed(**plugged)
    assert allowed(**plugged, bridge_paused_verified=True)
    assert not allowed(
        **plugged, bridge_paused_verified=True, **{"snapshot.ev_charging": True}
    )
    assert not allowed(**finished, **{"decision.min_soc_on_grid_percent": 10})
    for field, value in (
        ("self._previous_work_mode", "Feed-in First"),
        ("self._previous_min_soc_on_grid", 5),
        ("self._previous_export_power_limit_w", 14500),
        ("snapshot.ev_power_age_seconds", 91),
        ("snapshot.ev_charging", True),
        ("ev_status_state.state", "unknown"),
        ("control.grid_available", False),
        ("force_restore", True),
        ("cheap_period_confirmed", True),
        ("happy_hour_house_grid_hold_authorised", True),
        ("power_down_export_authorised", True),
    ):
        assert not allowed(**{field: value}), field
