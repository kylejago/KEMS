"""Physical grid loss is a veto, not inferred from zero CT import."""

import ast
import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from kems_core.control import ControlEngine
from kems_core.grid_transfer_guard import (
    GridTransferGuard,
    native_grid_recovery_verified,
    physical_grid_dispatch_blocked,
)
from kems_core.models import ControlConfig, SimulationState, Snapshot

NOW = datetime(2026, 11, 29, 23, 30, tzinfo=UTC)


def _proof(at, code, since=None):
    return {
        "source": "foxess_modbus_1.16.0_KH_133_inverter_state",
        "completed_at": at.isoformat(),
        "oldest_observation_age_seconds": 10.0,
        "state_code": code,
        "continuous_on_grid_since": since.isoformat() if since is not None else None,
    }


def test_off_grid_latches_through_loss_and_requires_continuous_recovery():
    guard = GridTransferGuard()
    assert not guard.observe({}, NOW, 300)["blocks_grid_dispatch"]
    assert guard.observe(_proof(NOW, 4), NOW, 300)["blocks_grid_dispatch"]
    at = NOW + timedelta(seconds=30)
    assert guard.observe({}, at, 300)["status"] == "unverified_after_off_grid"
    assert guard.observe(_proof(at, 3, at), at, 300)["blocks_grid_dispatch"]
    # A gap of five minutes is not five minutes of continuous grid evidence.
    at += timedelta(seconds=300)
    assert guard.observe(_proof(at, 3, at), at, 300)["blocks_grid_dispatch"]
    # Native polling proves continuity even across longer analysis intervals.
    current = at + timedelta(seconds=299)
    assert guard.observe(_proof(current, 3, at), current, 300)["blocks_grid_dispatch"]
    current += timedelta(seconds=1)
    result = guard.observe(_proof(current, 3, at), current, 300)
    assert not result["blocks_grid_dispatch"]
    assert result["status"] == "on_grid"


def test_persisted_outage_latch_requires_new_recovery_proof():
    guard = GridTransferGuard()
    guard.restore_latch(blocked=True, now=NOW)
    assert guard.observe({}, NOW, 300)["blocks_grid_dispatch"]
    at = NOW + timedelta(seconds=10)
    # Even if a source supplies old on-grid continuity, it cannot overrule
    # the post-restart unverified interval.
    old = NOW - timedelta(hours=1)
    assert guard.observe(_proof(at, 3, old), at, 300)["blocks_grid_dispatch"]
    later = at + timedelta(seconds=300)
    assert not guard.observe(_proof(later, 3, at), later, 300)["blocks_grid_dispatch"]


def test_physical_transfer_veto_overrides_confirmed_overnight_only_in_control():
    guard = GridTransferGuard()
    observation = guard.observe(_proof(NOW, 4), NOW, 300)
    snapshot = Snapshot(
        timestamp=NOW,
        off_peak=True,
        house_load_kw=2.0,
        battery_soc=70.0,
        grid_import_kw=0.0,
        physical_grid_transfer=observation,
    )
    config = ControlConfig(operating_mode="control")
    result = ControlEngine().plan(snapshot, SimulationState(), NOW, config)
    assert not result.grid_available
    assert result.island_mode_active
    assert not result.desired_ev_charging_allowed
    assert not result.desired_grid_export_allowed
    assert result.desired_charge_power_kw == 0.0


def test_delayed_outage_proof_cannot_rewind_recovery_floor():
    guard = GridTransferGuard()
    guard.observe(_proof(NOW, 4), NOW, 300)
    loss = NOW + timedelta(seconds=30)
    assert guard.observe({}, loss, 300)["blocks_grid_dispatch"]

    delayed_at = NOW + timedelta(seconds=10)
    received_at = NOW + timedelta(seconds=40)
    delayed = _proof(delayed_at, 4)
    delayed["oldest_observation_age_seconds"] = 30.0
    assert guard.observe(delayed, received_at, 300)["blocks_grid_dispatch"]

    early = delayed_at + timedelta(seconds=300)
    result = guard.observe(_proof(early, 3, delayed_at), early, 300)
    assert result["blocks_grid_dispatch"]
    recovered = loss + timedelta(seconds=300)
    result = guard.observe(_proof(recovered, 3, loss), recovered, 300)
    assert not result["blocks_grid_dispatch"]


def test_repeated_cached_on_grid_proof_cannot_advance_recovery():
    guard = GridTransferGuard()
    guard.observe(_proof(NOW, 4), NOW, 30)
    at = NOW + timedelta(seconds=10)
    cached = _proof(at, 3, at)
    assert guard.observe(cached, at, 30)["blocks_grid_dispatch"]

    later = at + timedelta(seconds=40)
    cached["oldest_observation_age_seconds"] = 40.0
    assert guard.observe(cached, later, 30)["blocks_grid_dispatch"]

    fresh = _proof(later, 3, at)
    assert not guard.observe(fresh, later, 30)["blocks_grid_dispatch"]


def test_shutdown_never_resumes_owned_idle_bridge_during_latched_grid_loss():
    root = Path(__file__).parents[1]
    path = root / "custom_components" / "kems" / "foxess_control_backend.py"
    backend = next(
        node
        for node in ast.parse(path.read_text()).body
        if isinstance(node, ast.ClassDef) and node.name == "FoxESSControlBackend"
    )
    shutdown = next(
        node
        for node in backend.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "async_shutdown"
    )
    scope = {
        "Any": object,
        "build_foxess_command_shadow_snapshot": lambda *a, **kw: {},
        "physical_grid_dispatch_blocked": physical_grid_dispatch_blocked,
    }
    tree = ast.Module(body=[shutdown], type_ignores=[])
    exec(compile(tree, str(path), "exec"), scope)

    for owned in (False, True):
        for blocked in (False, True):
            guard = GridTransferGuard()
            evidence = guard.observe(_proof(NOW, 4 if blocked else 3), NOW, 300)
            snapshot = Snapshot(
                timestamp=NOW,
                battery_soc=10.0,
                physical_grid_transfer=evidence,
            )
            bridge = SimpleNamespace(async_restore_if_safe=AsyncMock())
            controller = SimpleNamespace(
                _owned=owned,
                _hass=None,
                _ohme_idle_bridge=bridge,
                _binding_entities=lambda shadow: {},
                _independent_floor_readback_entity_id=lambda entities: "sensor.min_soc",
                _async_restore=AsyncMock(return_value=True),
                _commissioning_restore_pending=False,
                _last_applied_action=None,
                _last_write_result="Restored",
                _status={},
            )
            coordinator = SimpleNamespace(
                data=SimpleNamespace(snapshot=snapshot, control=None)
            )
            asyncio.run(scope["async_shutdown"](controller, coordinator))
            bridge.async_restore_if_safe.assert_awaited_once_with(
                keep_paused=blocked,
                min_soc_entity="sensor.min_soc",
                battery_soc=10.0,
            )


def test_resume_requires_current_native_grid_proof_not_just_absence_of_veto():
    guard = GridTransferGuard()
    unknown = guard.observe({}, NOW, 30)
    assert not native_grid_recovery_verified(
        Snapshot(timestamp=NOW, physical_grid_transfer=unknown)
    )
    guard.observe(_proof(NOW, 4), NOW, 30)
    recovering = NOW + timedelta(seconds=10)
    pending = guard.observe(_proof(recovering, 3, recovering), recovering, 30)
    assert not native_grid_recovery_verified(
        Snapshot(timestamp=recovering, physical_grid_transfer=pending)
    )
    recovered = recovering + timedelta(seconds=30)
    evidence = guard.observe(_proof(recovered, 3, recovering), recovered, 30)
    snapshot = Snapshot(timestamp=recovered, physical_grid_transfer=evidence)
    assert native_grid_recovery_verified(snapshot, now=recovered)
    expired = recovered + timedelta(seconds=51)
    assert not native_grid_recovery_verified(snapshot, now=expired)
