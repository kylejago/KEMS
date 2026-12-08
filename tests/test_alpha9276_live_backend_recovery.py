"""Exercise the real FoxESS update path with isolated command/readback states."""

from __future__ import annotations

import asyncio
import importlib
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from kems_core.models import ControlConfig, ControlState, Snapshot


def _load_backend():
    root = Path(__file__).parents[1] / "custom_components" / "kems"
    package = ModuleType("kems_backend_276")
    package.__path__ = [str(root)]
    shadow = ModuleType("kems_backend_276.foxess_command_shadow")
    shadow.build_foxess_command_shadow_snapshot = lambda *_a, **_k: {}
    ha = ModuleType("homeassistant")
    ha.__path__ = []
    helpers = ModuleType("homeassistant.helpers")
    helpers.__path__ = []
    storage = ModuleType("homeassistant.helpers.storage")
    storage.Store = lambda *_a: None
    loader = ModuleType("homeassistant.loader")
    loader.async_get_integration = AsyncMock()
    modules = {
        package.__name__: package,
        shadow.__name__: shadow,
        ha.__name__: ha,
        helpers.__name__: helpers,
        storage.__name__: storage,
        loader.__name__: loader,
    }
    with patch.dict(sys.modules, modules):
        # Use the actual backend, authority and bridge modules; only HA I/O
        # and reviewed entity binding are substituted.
        module = importlib.import_module("kems_backend_276.foxess_control_backend")
    return module


class Hardware:
    """Mock services, retaining command and independent sensor values separately."""

    def __init__(self):
        self.values = {}
        self.bindings = {}
        self.calls = []
        for key, value in (
            ("work_mode", "Force Discharge"),
            ("min_soc_on_grid", 15.0),
            ("force_charge_power", 0.0),
            ("force_discharge_power", 4.0),
            ("export_power_limit", 7000.0),
        ):
            command = ("select." if key == "work_mode" else "number.") + key
            sensor = "sensor." + key
            attrs = (
                {"options": ["Self Use", "Back-up", "Force Charge", "Force Discharge"]}
                if key == "work_mode"
                else {"min": 10.0 if key == "min_soc_on_grid" else 0.0, "max": 20000}
            )
            self.values[command] = SimpleNamespace(state=str(value), attributes=attrs)
            self.values[sensor] = SimpleNamespace(state=str(value), attributes={})
            self.bindings[key] = (command, sensor)
        self.values["sensor.ev_status"] = SimpleNamespace(
            state="unplugged", attributes={}
        )
        self.hass = SimpleNamespace(
            states=SimpleNamespace(get=self.values.get),
            services=SimpleNamespace(async_call=self.call),
        )

    def shadow(self, *_args, **_kwargs):
        entities = {}
        for key, (command, sensor) in self.bindings.items():
            observed = self.values[sensor].state
            entities[key] = {
                "entity_id": command,
                "readback_entity_id": sensor,
                "status": "PASS",
                "normalised_observation": (
                    observed if key == "work_mode" else float(observed)
                ),
                "observation_source": "sensor_readback",
            }
        return {
            "entity_binding": {"status": "PASS", "entities": entities},
            "effective_export_limit_kw": 7.0,
        }

    async def call(self, domain, service, payload, *, blocking):
        assert blocking
        command = payload["entity_id"]
        value = payload["option"] if domain == "select" else payload["value"]
        self.calls.append((domain, service, command, value))
        self.values[command].state = str(value)
        key = command.split(".", 1)[1]
        self.values[self.bindings[key][1]].state = str(value)


@pytest.fixture
def rig(monkeypatch):
    backend = _load_backend()
    hw = Hardware()
    store = SimpleNamespace(async_load=AsyncMock(), async_save=AsyncMock())
    bridge = SimpleNamespace(
        owned=False,
        status={},
        async_prepare=AsyncMock(return_value=False),
        async_reconcile_idle_ownership=AsyncMock(return_value=False),
        async_restore_if_safe=AsyncMock(),
    )
    monkeypatch.setattr(backend, "Store", lambda *_a: store)
    monkeypatch.setattr(backend, "OhmeIdleHouseholdBridge", lambda *_a: bridge)
    monkeypatch.setattr(backend, "build_foxess_command_shadow_snapshot", hw.shadow)
    entry = SimpleNamespace(entry_id="test", options={})
    controller = backend.FoxESSControlBackend(hw.hass, entry)
    monkeypatch.setattr(
        controller,
        "_foxess_version",
        AsyncMock(return_value=backend.FOXESS_MODBUS_REVIEWED_VERSION),
    )
    controller._owned = True
    controller._previous_work_mode = "Back-up"
    controller._previous_min_soc_on_grid = 100.0
    controller._previous_force_discharge_power_kw = 0.888
    controller._previous_export_power_limit_w = 7000.0
    controller._last_applied_action = "force_discharge"
    settings = SimpleNamespace(
        control=ControlConfig(
            operating_mode="control",
            control_enabled=True,
            commissioned=True,
            normal_reserve_percent=15.0,
            site_import_limit_kw=14.5,
        )
    )
    coordinator = SimpleNamespace(
        settings=settings,
        entry=entry,
        entities=SimpleNamespace(ev_status="sensor.ev_status", ev_power_kw=None),
    )
    now = datetime.now(UTC)
    snapshot = Snapshot(
        timestamp=now,
        next_offpeak_start=now + timedelta(hours=1),
        off_peak=False,
        ev_connected=False,
        ev_charging=False,
        ev_power_kw=0.0,
        ev_power_age_seconds=5.0,
        battery_soc=19.0,
        battery_power_kw=0.0,
        grid_import_kw=1.319,
        house_load_kw=1.319,
        grid_export_kw=0.0,
        solar_power_kw=0.0,
        source_age_seconds={
            "battery_power_kw": 5.0,
            "grid_import_kw": 5.0,
            "house_load_kw": 5.0,
        },
    )
    plan = ControlState(
        operating_mode="control",
        operating_reason="agile_rolling_price_optimised",
        desired_work_mode="Feed-in First",
        desired_battery_to_home_power_kw=1.319,
        desired_battery_export_power_kw=2.334,
        desired_total_discharge_power_kw=3.653,
        desired_min_soc_percent=15.0,
        desired_grid_export_allowed=True,
        data_fresh=True,
        plan_safe=True,
        preflight_passed=15,
        preflight_total=15,
    )
    return hw, controller, coordinator, snapshot, plan


async def _update(rig, **overrides):
    _, controller, coordinator, snapshot, plan = rig
    args = {
        "coordinator": coordinator,
        "control": plan,
        "snapshot": snapshot,
        "technical_ready": True,
        "no_paid_export_mode": False,
        "cheap_period_confirmed": False,
        "ev_connected": False,
    }
    args.update(overrides)
    return await controller.async_update(**args)


def test_real_backend_delivery_lockout_recovers_house_without_replaying_backup(rig):
    hw, controller, _, _, _ = rig
    controller._paid_export_stage_blocked = True
    controller._paid_export_no_delivery_blocked = True
    result = asyncio.run(_update(rig))
    assert result["commands_permitted"]
    assert result["decision_action"] == "self_use"
    assert result["paid_export_stage_lockout_local_fallback"]
    assert result["household_only_floor_verified"]
    assert result["previous_min_soc_on_grid"] == 100.0
    assert result["owned_by_kems"]
    assert hw.calls[:2] == [
        ("select", "select_option", "select.work_mode", "Self Use"),
        ("number", "set_value", "number.min_soc_on_grid", 10.0),
    ]
    assert all(call[3] != "Back-up" for call in hw.calls)


def test_real_backend_restart_wait_allows_explicit_unplugged_household_recovery(rig):
    hw, _, _, _, _ = rig
    result = asyncio.run(
        _update(rig, technical_ready=False, restart_local_recovery_ready=True)
    )
    assert result["restart_household_fallback"]
    assert result["household_only_floor_verified"]
    assert result["decision_action"] == "self_use"
    assert result["previous_min_soc_on_grid"] == 100.0
    assert all(call[3] != "Back-up" for call in hw.calls)


def test_real_backend_emergency_stop_preserves_external_rollback(rig):
    hw, _, coordinator, _, _ = rig
    coordinator.settings.control = replace(
        coordinator.settings.control, emergency_stop=True
    )
    result = asyncio.run(
        _update(rig, technical_ready=False, restart_local_recovery_ready=True)
    )
    assert not result["commands_permitted"]
    assert not result["restart_household_fallback"]
    assert hw.values["number.min_soc_on_grid"].state == "100.0"
    assert hw.values["select.work_mode"].state == "Back-up"
    assert result["commissioning_restore_pending"]


def test_real_backend_watchdog_requires_separate_physical_samples(rig):
    hw, controller, _, snapshot, _ = rig
    controller._paid_export_live_proven = True
    controller._paid_export_delivery_session_started_at = (
        snapshot.timestamp - timedelta(minutes=2)
    )

    async def exercise():
        first = await _update(rig)
        repeated = await _update(rig)
        next_snapshot = replace(
            snapshot, timestamp=snapshot.timestamp + timedelta(seconds=45)
        )
        recovered = await _update(rig, snapshot=next_snapshot)
        return first, repeated, recovered

    first, repeated, recovered = asyncio.run(exercise())
    assert first["decision_action"] == "force_discharge"
    assert not repeated["paid_export_no_delivery_blocked"]
    assert recovered["paid_export_no_delivery_blocked"]
    assert recovered["paid_export_no_delivery_fallback"]
    assert recovered["household_only_floor_verified"]
    assert recovered["decision_action"] == "self_use"
    assert hw.values["number.min_soc_on_grid"].state == "10.0"


def test_resume_requires_independent_register_binding(rig):
    hw, controller, _, _, _ = rig
    entities = hw.shadow()["entity_binding"]["entities"]
    assert controller._independent_floor_readback_entity_id(entities) == (
        "sensor.min_soc_on_grid"
    )
    for changes in (
        {"readback_entity_id": None},
        {"readback_entity_id": "number.min_soc_on_grid"},
        {"observation_source": "command_entity"},
        {"status": "WAIT"},
    ):
        candidate = {"min_soc_on_grid": {**entities["min_soc_on_grid"], **changes}}
        assert controller._independent_floor_readback_entity_id(candidate) is None

    asyncio.run(_update(rig))
    resume = controller._ohme_idle_bridge.async_restore_if_safe.call_args.kwargs
    assert resume["min_soc_entity"] == "sensor.min_soc_on_grid"


def test_shutdown_resume_also_uses_independent_register(rig):
    _, controller, coordinator, snapshot, plan = rig
    controller._owned = False
    coordinator.data = SimpleNamespace(snapshot=snapshot, control=plan)
    asyncio.run(controller.async_shutdown(coordinator))
    resume = controller._ohme_idle_bridge.async_restore_if_safe.call_args.kwargs
    assert resume["min_soc_entity"] == "sensor.min_soc_on_grid"


def test_daytime_15_percent_delayed_readback_never_restores_backup(rig):
    hw, controller, _, snapshot, plan = rig
    hw.values["sensor.ev_status"].state = "finished"
    hw.values["select.work_mode"].state = "Self Use"
    hw.values["sensor.work_mode"].state = "Self Use"
    hw.values["number.min_soc_on_grid"].state = "15.0"
    hw.values["sensor.min_soc_on_grid"].state = "100.0"
    controller._last_applied_action = "self_use"
    snapshot = replace(snapshot, battery_soc=92.0, ev_connected=True)
    plan = replace(
        plan,
        desired_work_mode="Self Use",
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=1.319,
        desired_grid_export_allowed=False,
    )

    async def delayed(domain, service, payload, *, blocking):
        if payload["entity_id"] == "number.min_soc_on_grid":
            hw.calls.append((domain, service, payload["entity_id"], payload["value"]))
            return
        await hw.call(domain, service, payload, blocking=blocking)

    async def exercise():
        hw.hass.services.async_call = delayed
        first = await _update(rig, snapshot=snapshot, control=plan, ev_connected=True)
        assert first["daytime_reserve_readback_pending"]
        assert first["owned_by_kems"]
        assert hw.values["sensor.min_soc_on_grid"].state == "100.0"
        hw.hass.services.async_call = hw.call
        second = await _update(rig, snapshot=snapshot, control=plan, ev_connected=True)
        assert second["commands_permitted"]
        assert not second["daytime_reserve_readback_pending"]
        assert hw.values["sensor.min_soc_on_grid"].state == "15.0"

    asyncio.run(exercise())
    assert [call[3] for call in hw.calls if call[2] == "number.min_soc_on_grid"] == [
        15.0,
        15.0,
    ]
    assert all(call[3] != "Back-up" for call in hw.calls)


def test_paid_idle_high_rollback_uses_live_bounded_hold_not_100(rig):
    hw, controller, coordinator, snapshot, plan = rig
    coordinator.entry.options["ohme_idle_house_bridge_enabled"] = True
    hw.values["sensor.ev_status"].state = "plugged_in"
    hw.values["select.work_mode"].state = "Self Use"
    hw.values["sensor.work_mode"].state = "Self Use"
    hw.values["number.min_soc_on_grid"].state = "10.0"
    floor = hw.values["sensor.min_soc_on_grid"]
    floor.state = "10.0"
    floor.last_reported = datetime.now(UTC)
    controller._last_applied_action = "self_use"
    snapshot = replace(
        snapshot,
        battery_soc=92.0,
        ev_connected=True,
        source_age_seconds={**snapshot.source_age_seconds, "battery_soc": 5.0},
    )
    plan = replace(
        plan,
        desired_work_mode="Self Use",
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=1.319,
        desired_grid_export_allowed=False,
    )

    async def exercise():
        first = await _update(rig, snapshot=snapshot, control=plan, ev_connected=True)
        assert first["commands_permitted"]
        assert first["paid_idle_protection_floor_percent"] == 93.0
        assert first["effective_min_soc_on_grid"] == 93.0
        assert first["previous_min_soc_on_grid"] == 100.0
        assert floor.state == "93.0"
        second = await _update(
            rig,
            snapshot=replace(snapshot, battery_soc=93.0),
            control=plan,
            ev_connected=True,
        )
        assert second["paid_idle_protection_floor_percent"] == 93.0
        assert floor.state == "93.0"
        before = list(hw.calls)
        hw.values["sensor.ev_status"].state = "unavailable"
        unknown = replace(
            snapshot,
            battery_soc=93.0,
            ev_charging=None,
            ev_power_kw=None,
            ev_power_age_seconds=None,
            source_age_seconds={
                **snapshot.source_age_seconds,
                "grid_export_kw": 5.0,
            },
        )
        retained = await _update(rig, snapshot=unknown, control=plan, ev_connected=True)
        assert retained["paid_idle_protection_retained_without_ev_proof"]
        assert retained["effective_min_soc_on_grid"] == 93.0
        assert hw.calls == before
        resume = controller._ohme_idle_bridge.async_restore_if_safe.call_args.kwargs
        assert resume["keep_paused"]

    asyncio.run(exercise())
    assert not any(call[3] in {100.0, "Back-up", "Force Charge"} for call in hw.calls)


def test_temporary_authority_loss_retains_verified_paid_idle_floor(rig):
    hw, controller, coordinator, snapshot, plan = rig
    coordinator.entry.options["ohme_idle_house_bridge_enabled"] = True
    hw.values["sensor.ev_status"].state = "unavailable"
    hw.values["select.work_mode"].state = "Self Use"
    hw.values["sensor.work_mode"].state = "Self Use"
    hw.values["number.min_soc_on_grid"].state = "93.0"
    floor = hw.values["sensor.min_soc_on_grid"]
    floor.state = "93.0"
    floor.last_reported = datetime.now(UTC)
    controller._last_applied_action = "self_use"
    snapshot = replace(
        snapshot,
        battery_soc=93.0,
        ev_connected=True,
        ev_charging=None,
        ev_power_kw=None,
        ev_power_age_seconds=None,
        source_age_seconds={
            **snapshot.source_age_seconds,
            "battery_soc": 5.0,
            "grid_export_kw": 5.0,
        },
    )
    plan = replace(
        plan,
        desired_work_mode="Self Use",
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=0.0,
        desired_grid_export_allowed=False,
    )

    async def exercise():
        result = await _update(
            rig,
            snapshot=snapshot,
            control=plan,
            ev_connected=True,
            technical_ready=False,
        )
        assert not result["commands_permitted"]
        assert result["paid_idle_floor_frozen_during_authority_loss"] == 93.0
        assert result["owned_by_kems"]
        assert hw.calls == []
        resume = controller._ohme_idle_bridge.async_restore_if_safe.call_args.kwargs
        assert resume["keep_paused"]

        coordinator.settings.control = replace(
            coordinator.settings.control, emergency_stop=True
        )
        emergency = await _update(
            rig,
            snapshot=snapshot,
            control=plan,
            ev_connected=True,
            technical_ready=False,
        )
        assert emergency["paid_idle_floor_frozen_during_authority_loss"] is None
        assert floor.state == "100.0"
        assert hw.values["select.work_mode"].state == "Back-up"

    asyncio.run(exercise())


def _household_rollback_rig(rig):
    hw, controller, coordinator, snapshot, plan = rig
    now = datetime.now(UTC)
    for key in ("select.work_mode", "sensor.work_mode"):
        hw.values[key].state = "Self Use"
    for key in ("number.min_soc_on_grid", "sensor.min_soc_on_grid"):
        hw.values[key].state = "10.0"
    hw.values["sensor.min_soc_on_grid"].last_reported = now
    hw.values["sensor.ev_status"].last_reported = now
    controller._last_applied_action = "self_use"
    snapshot = replace(
        snapshot,
        timestamp=now,
        source_age_seconds={**snapshot.source_age_seconds, "grid_export_kw": 5.0},
    )
    plan = replace(
        plan,
        desired_work_mode="Self Use",
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=0.0,
        desired_grid_export_allowed=False,
        desired_min_soc_percent=10.0,
    )
    return hw, controller, coordinator, snapshot, plan


def test_operational_rollback_is_persisted_separately_and_retained(rig):
    hw, controller, _, snapshot, plan = _household_rollback_rig(rig)

    async def exercise():
        first = await _update(rig, snapshot=snapshot, control=plan)
        assert first["operational_rollback_currently_qualified"]
        assert first["operational_rollback_min_soc_on_grid"] == 10.0
        assert first["external_rollback_min_soc_on_grid"] == 100.0
        assert first["external_rollback_work_mode"] == "Back-up"
        assert first["operational_rollback_verified_at"]
        stored = controller._store.async_save.call_args.args[0]
        assert stored["operational_rollback"]["min_soc_on_grid"] == 10.0
        assert stored["previous_min_soc_on_grid"] == 100.0

        before = list(hw.calls)
        result = await _update(
            rig, snapshot=snapshot, control=plan, technical_ready=False
        )
        assert result["operational_rollback_retained_without_writes"]
        assert not result["commands_permitted"]
        assert result["owned_by_kems"]
        assert hw.calls == before
        assert controller._ohme_idle_bridge.async_restore_if_safe.call_args.kwargs[
            "keep_paused"
        ]

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "loss",
    ["stale_floor", "stale_ev", "plugged", "unknown", "cheap", "emergency", "event"],
)
def test_operational_rollback_does_not_bypass_protection(rig, loss):
    hw, controller, coordinator, snapshot, plan = _household_rollback_rig(rig)
    entities = hw.shadow()["entity_binding"]["entities"]
    ordinary_window = True
    ev_connected = False
    if loss == "stale_floor":
        hw.values["sensor.min_soc_on_grid"].last_reported -= timedelta(minutes=2)
    elif loss == "stale_ev":
        hw.values["sensor.ev_status"].last_reported -= timedelta(minutes=2)
    elif loss == "plugged":
        hw.values["sensor.ev_status"].state = "plugged_in"
        ev_connected = True
        snapshot = replace(snapshot, ev_connected=True)
    elif loss == "unknown":
        hw.values["sensor.ev_status"].state = "unavailable"
    elif loss == "cheap":
        snapshot = replace(snapshot, off_peak=True)
    elif loss == "emergency":
        coordinator.settings.control = replace(
            coordinator.settings.control, emergency_stop=True
        )
    else:
        ordinary_window = False
    assert not controller._qualified_household_rollback(
        entities,
        coordinator,
        plan,
        snapshot,
        ordinary_window=ordinary_window,
        ev_connected=ev_connected,
    )


def test_normal_core_stop_preserves_verified_household_and_external_snapshot(rig):
    hw, controller, coordinator, snapshot, plan = _household_rollback_rig(rig)
    coordinator.data = SimpleNamespace(
        snapshot=snapshot, control=plan, happy_hour_active=False
    )

    async def exercise():
        first = await _update(rig, snapshot=snapshot, control=plan)
        assert first["operational_rollback_currently_qualified"]
        hw.hass.is_stopping = True
        await controller.async_shutdown(coordinator)
        assert controller.status["shutdown_operational_household_retained"]
        assert controller._owned
        assert controller._previous_min_soc_on_grid == 100.0
        assert hw.values["sensor.min_soc_on_grid"].state == "10.0"
        assert hw.values["select.work_mode"].state == "Self Use"
        assert all(call[3] not in (100.0, "Back-up") for call in hw.calls)

        # Explicit unload, rather than Core stop, uses the external baseline.
        hw.hass.is_stopping = False
        await controller.async_shutdown(coordinator)
        assert not controller.status["shutdown_operational_household_retained"]
        assert hw.values["sensor.min_soc_on_grid"].state == "100.0"
        assert hw.values["select.work_mode"].state == "Back-up"

    asyncio.run(exercise())


def test_operational_rollback_historical_evidence_survives_recapture(rig):
    hw, controller, _, snapshot, plan = _household_rollback_rig(rig)

    async def exercise():
        first = await _update(rig, snapshot=snapshot, control=plan)
        qualified_at = first["operational_rollback_verified_at"]
        assert qualified_at
        assert first["operational_rollback_last_qualified_at"] == qualified_at
        controller._owned = False
        captured, _ = await controller._async_take_ownership(
            hw.shadow()["entity_binding"]["entities"]
        )
        assert captured
        assert controller._operational_rollback_verified_at is None
        assert controller._operational_rollback_last_qualified_at == qualified_at
        saved = controller._store.async_save.call_args.args[0]
        assert saved["operational_rollback"]["verified_at"] is None
        assert saved["operational_rollback_last_qualified_at"] == qualified_at
        assert saved["previous_min_soc_on_grid"] == 10.0

    asyncio.run(exercise())


def test_operational_rollback_reports_rejection_and_requalifies(rig):
    hw, controller, coordinator, snapshot, plan = _household_rollback_rig(rig)
    entities = hw.shadow()["entity_binding"]["entities"]

    def qualified(sample, ordinary_window=True):
        return controller._qualified_household_rollback(
            entities,
            coordinator,
            plan,
            sample,
            ordinary_window=ordinary_window,
            ev_connected=False,
        )

    assert qualified(snapshot)
    assert controller._operational_rollback_rejection_reason == "qualified"
    assert not qualified(snapshot, ordinary_window=False)
    assert (
        controller._operational_rollback_rejection_reason
        == "not_ordinary_household_window"
    )
    assert qualified(replace(snapshot, grid_export_kw=0.134, grid_import_kw=0.0))
    assert not qualified(replace(snapshot, grid_export_kw=0.134))
    assert (
        controller._operational_rollback_rejection_reason
        == "conflicting_grid_directions"
    )
    assert not qualified(replace(snapshot, grid_export_kw=0.151, grid_import_kw=0.0))
    assert (
        controller._operational_rollback_rejection_reason
        == "grid_export_outside_household_tolerance"
    )
    assert not qualified(replace(snapshot, battery_power_kw=float("nan")))
    assert (
        controller._operational_rollback_rejection_reason
        == "battery_power_kw_missing_or_stale"
    )
    hw.values["sensor.min_soc_on_grid"].last_reported -= timedelta(minutes=2)
    assert not qualified(snapshot)
    assert (
        controller._operational_rollback_rejection_reason
        == "independent_floor_report_stale"
    )
    hw.values["sensor.min_soc_on_grid"].last_reported = datetime.now(UTC)
    assert qualified(snapshot)
    assert controller._operational_rollback_rejection_reason == "qualified"


def test_household_rollback_uses_only_fresh_matching_native_ct_proof(rig):
    hw, controller, coordinator, snapshot, plan = _household_rollback_rig(rig)
    entities = hw.shadow()["entity_binding"]["entities"]
    snapshot = replace(
        snapshot,
        source_age_seconds={
            **snapshot.source_age_seconds,
            "grid_export_kw": 600.0,
        },
    )

    def qualified(sample):
        return controller._qualified_household_rollback(
            entities,
            coordinator,
            plan,
            sample,
            ordinary_window=True,
            ev_connected=False,
        )

    assert not qualified(snapshot)
    assert (
        controller._operational_rollback_rejection_reason
        == "grid_export_kw_report_not_fresh_and_matching"
    )
    evidence = {
        "source": "foxess_modbus_1.16.0_KH_133",
        "oldest_observation_age_seconds": 20.0,
        "completed_at": (snapshot.timestamp - timedelta(seconds=5)).isoformat(),
        "values": {"grid_export_kw": 0.0},
    }
    assert qualified(replace(snapshot, native_poll_evidence=evidence))
    assert not qualified(
        replace(
            snapshot,
            native_poll_evidence={
                **evidence,
                "oldest_observation_age_seconds": 61.0,
            },
        )
    )
    assert not qualified(
        replace(
            snapshot,
            native_poll_evidence={
                **evidence,
                "values": {"grid_export_kw": 0.04},
            },
        )
    )
    assert not qualified(
        replace(
            snapshot,
            native_poll_evidence={**evidence, "source": "unreviewed"},
        )
    )


def test_stale_household_floor_requires_matching_post_write_native_poll(rig):
    hw, controller, coordinator, snapshot, plan = _household_rollback_rig(rig)
    floor = hw.values["sensor.min_soc_on_grid"]
    floor.last_reported -= timedelta(minutes=2)
    floor.attributes["unit_of_measurement"] = "%"
    controller._last_write_at = (snapshot.timestamp - timedelta(seconds=30)).isoformat()
    entities = hw.shadow()["entity_binding"]["entities"]
    evidence = {
        "source": "foxess_modbus_1.16.0_KH_133",
        "oldest_observation_age_seconds": 20.0,
        "completed_at": (snapshot.timestamp - timedelta(seconds=5)).isoformat(),
        "independent_min_soc_on_grid": {
            "entity_id": "sensor.min_soc_on_grid",
            "value": 10.0,
        },
    }

    def qualified(sample):
        return controller._qualified_household_rollback(
            entities,
            coordinator,
            plan,
            sample,
            ordinary_window=True,
            ev_connected=False,
        )

    assert not qualified(snapshot)
    sample = replace(snapshot, native_poll_evidence=evidence)
    assert qualified(sample)
    controller._last_write_at = (snapshot.timestamp - timedelta(seconds=10)).isoformat()
    assert not qualified(sample)
    controller._last_write_at = (snapshot.timestamp - timedelta(seconds=30)).isoformat()
    floor.state = "100"
    assert not qualified(sample)
    floor.state = "10"
    evidence["independent_min_soc_on_grid"]["entity_id"] = "number.min_soc_on_grid"
    assert not qualified(sample)


@pytest.mark.parametrize("fresh_floor", [True, False])
def test_regular_overnight_overload_stop_only_preserves_verified_floor(
    rig, fresh_floor
):
    hw, controller, _, snapshot, plan = rig
    now = datetime.now(UTC)
    for key in ("select.work_mode", "sensor.work_mode"):
        hw.values[key].state = "Force Charge"
    for key in ("number.min_soc_on_grid", "sensor.min_soc_on_grid"):
        hw.values[key].state = "100"
    floor = hw.values["sensor.min_soc_on_grid"]
    floor.attributes["unit_of_measurement"] = "%"
    floor.last_reported = now - timedelta(seconds=5 if fresh_floor else 120)
    controller._last_applied_action = "force_charge"
    controller._last_verified_min_soc_on_grid = 100.0
    sample = replace(
        snapshot,
        timestamp=now,
        off_peak=True,
        offpeak_end=now + timedelta(hours=1),
        ev_connected=True,
        ev_charging=True,
        ev_power_kw=6.812,
        battery_soc=18.0,
        battery_power_kw=-4.814,
        grid_import_kw=14.856,
        grid_export_kw=0.0,
        house_load_kw=9.983,
        physical_grid_transfer={
            "status": "on_grid",
            "blocks_grid_dispatch": False,
            "physical_evidence": {
                "source": "foxess_modbus_1.16.0_KH_133_inverter_state",
                "state_code": 3,
                "oldest_observation_age_seconds": 10.0,
                "completed_at": (now - timedelta(seconds=5)).isoformat(),
            },
        },
    )
    blocked = replace(
        plan,
        operating_reason="agile_rolling_cheap_charge",
        desired_work_mode="No change",
        desired_charge_power_kw=0.0,
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=0.0,
        desired_grid_export_allowed=False,
        desired_min_soc_percent=100.0,
        plan_safe=False,
        site_import_limit_exceeded=True,
        blocked_reason="Regular cheap-period physical site-import safety veto",
    )
    result = asyncio.run(
        _update(
            rig,
            snapshot=sample,
            control=blocked,
            cheap_period_confirmed=True,
            ev_connected=True,
        )
    )
    assert not result["commands_permitted"]
    assert result["overload_charge_stop_attempted"] is fresh_floor
    assert result["overload_charge_stop_mode_acknowledged"] is fresh_floor
    assert result["overload_charge_stop_physical_delivery_verified"] is False
    if fresh_floor:
        assert result["owned_by_kems"]
        assert hw.calls == [("select", "select_option", "select.work_mode", "Self Use")]
        assert floor.state == "100"
    else:
        assert not result["owned_by_kems"]


@pytest.mark.parametrize(
    "status", ["plugged_in", "plugged in", "finished", "completed"]
)
def test_fresh_connected_idle_uses_ten_percent_without_new_pause(rig, status):
    hw, controller, coordinator, snapshot, plan = rig
    coordinator.entry.options["ohme_idle_house_bridge_enabled"] = True
    hw.values["sensor.ev_status"].state = status
    hw.values["sensor.ev_status"].last_reported = datetime.now(UTC)
    coordinator.entities.ev_power_kw = "sensor.ev_power"
    hw.values["sensor.ev_power"] = SimpleNamespace(
        state="0",
        attributes={"unit_of_measurement": "kW"},
        last_reported=datetime.now(UTC),
    )
    hw.values["select.work_mode"].state = "Self Use"
    hw.values["sensor.work_mode"].state = "Self Use"
    controller._last_applied_action = "self_use"
    controller._previous_work_mode = "Self Use"
    controller._previous_min_soc_on_grid = 15.0
    snapshot = replace(snapshot, battery_soc=18.0, ev_connected=True)
    plan = replace(
        plan,
        desired_work_mode="Self Use",
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=1.319,
        desired_grid_export_allowed=False,
    )
    result = asyncio.run(
        _update(rig, snapshot=snapshot, control=plan, ev_connected=True)
    )
    assert result["commands_permitted"]
    assert result["effective_min_soc_on_grid"] == 10.0
    assert result["non_cheap_min_soc_policy"] == (
        "confirmed_connected_idle_household_10_percent"
    )
    assert hw.values["sensor.min_soc_on_grid"].state == "10.0"
    assert (
        controller._ohme_idle_bridge.async_prepare.call_args.kwargs["eligible"] is False
    )
    assert controller._previous_min_soc_on_grid == 15.0
    assert all(call[3] not in {"Force Charge", "Force Discharge"} for call in hw.calls)


@pytest.mark.parametrize(
    "changes",
    [
        {"ev_charging": True},
        {"ev_power_kw": 0.3},
        {"ev_power_age_seconds": 61.0},
        {"ev_power_kw": None},
        {"ev_power_kw": float("nan")},
        {"ev_connected": None},
        {"stale_fields": ("ev_power_kw",)},
    ],
)
def test_connected_idle_floor_requires_fresh_consistent_zero_power(rig, changes):
    _, controller, _, snapshot, _ = rig
    check = controller.async_update.__func__.__globals__[
        "_fresh_connected_idle_household"
    ]
    now = datetime.now(UTC)
    status = SimpleNamespace(state="plugged_in", last_reported=now)
    power = SimpleNamespace(
        state="0", attributes={"unit_of_measurement": "W"}, last_reported=now
    )
    snapshot = replace(snapshot, timestamp=now, ev_connected=True)
    assert check(snapshot, status, power, ev_connected=True, now=now)
    assert not check(
        replace(snapshot, **changes), status, power, ev_connected=True, now=now
    )
    status.last_reported = now - timedelta(seconds=61)
    assert not check(snapshot, status, power, ev_connected=True, now=now)
    status.last_reported = now
    power.state = "350"
    assert not check(snapshot, status, power, ev_connected=True, now=now)
    power.state = "0"
    power.last_reported = now - timedelta(seconds=61)
    assert not check(snapshot, status, power, ev_connected=True, now=now)


def test_connected_idle_floor_rechecks_live_power_after_await(rig):
    hw, controller, coordinator, snapshot, plan = rig
    hw.values["sensor.ev_status"].state = "plugged_in"
    hw.values["sensor.ev_status"].last_reported = datetime.now(UTC)
    coordinator.entities.ev_power_kw = "sensor.ev_power"
    power = SimpleNamespace(
        state="0",
        attributes={"unit_of_measurement": "W"},
        last_reported=datetime.now(UTC),
    )
    hw.values["sensor.ev_power"] = power
    hw.values["select.work_mode"].state = "Self Use"
    hw.values["sensor.work_mode"].state = "Self Use"
    controller._last_applied_action = "self_use"
    controller._previous_work_mode = "Self Use"
    controller._previous_min_soc_on_grid = 15.0
    snapshot = replace(snapshot, battery_soc=18.0, ev_connected=True)
    plan = replace(
        plan,
        desired_work_mode="Self Use",
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=1.319,
        desired_grid_export_allowed=False,
    )

    async def start_charge(**_kwargs):
        power.state = "3000"
        return False

    controller._ohme_idle_bridge.async_prepare.side_effect = start_charge
    result = asyncio.run(
        _update(rig, snapshot=snapshot, control=plan, ev_connected=True)
    )
    assert result["effective_min_soc_on_grid"] == 15.0
    assert hw.values["sensor.min_soc_on_grid"].state == "15.0"
    assert not any(call[3] == 10.0 for call in hw.calls)


def test_measured_extra_ev_hold_requires_independent_floor_readback(rig):
    hw, controller, _, snapshot, plan = rig
    hw.values["sensor.ev_status"].state = "charging"
    hw.values["select.work_mode"].state = "Self Use"
    hw.values["sensor.work_mode"].state = "Self Use"
    controller._last_applied_action = "self_use"
    controller._previous_work_mode = "Self Use"
    controller._previous_min_soc_on_grid = 10.0
    snapshot = replace(snapshot, ev_connected=True, ev_charging=True, ev_power_kw=3.0)
    plan = replace(
        plan,
        desired_work_mode="Self Use",
        desired_battery_export_power_kw=0.0,
        desired_battery_to_home_power_kw=0.0,
        desired_total_discharge_power_kw=0.0,
        desired_grid_export_allowed=False,
        desired_min_soc_percent=20.0,
        ev_grid_guard_status="ev_battery_hold_ohme_measured",
    )
    original_call = hw.call
    floor = hw.values["sensor.min_soc_on_grid"]

    async def command_echo_only(domain, service, payload, *, blocking):
        if payload["entity_id"] == "number.min_soc_on_grid":
            hw.calls.append((domain, service, payload["entity_id"], payload["value"]))
            hw.values["number.min_soc_on_grid"].state = str(payload["value"])
            return
        await original_call(domain, service, payload, blocking=blocking)

    async def exercise():
        hw.hass.services.async_call = command_echo_only
        args = {
            "snapshot": snapshot,
            "control": plan,
            "ev_connected": True,
            "observed_ohme_hold_active": True,
            "paid_agile_ev_hold_eligible": True,
            "ev_hold_floor_percent": 20.0,
        }
        first = await _update(rig, **args)
        assert first["observed_ohme_hold_readback_pending"]
        assert not first["observed_ohme_hold_floor_readback_verified"]
        assert first["last_verified_min_soc_on_grid"] != 20.0
        assert first["owned_by_kems"]
        assert floor.state == "15.0"
        hw.hass.services.async_call = original_call
        second = await _update(rig, **args)
        assert second["observed_ohme_hold_floor_readback_verified"]
        assert not second["observed_ohme_hold_readback_pending"]
        assert second["last_verified_min_soc_on_grid"] == 20.0
        assert floor.state == "20.0"

    asyncio.run(exercise())
    assert all(
        call[3] not in {"Force Charge", "Force Discharge", 10.0} for call in hw.calls
    )


def test_expired_regular_charge_stops_mode_before_lowering_floor(rig):
    hw, controller, _, snapshot, plan = rig
    now = datetime.now(UTC)
    for key in ("select.work_mode", "sensor.work_mode"):
        hw.values[key].state = "Force Charge"
    for key in ("number.min_soc_on_grid", "sensor.min_soc_on_grid"):
        hw.values[key].state = "100"
    floor = hw.values["sensor.min_soc_on_grid"]
    floor.attributes["unit_of_measurement"] = "%"
    floor.last_reported = now - timedelta(seconds=5)
    controller._last_applied_action = "force_charge"
    controller._last_verified_min_soc_on_grid = 100.0
    sample = replace(
        snapshot,
        timestamp=now,
        off_peak=False,
        ev_connected=True,
        ev_charging=True,
        ev_power_kw=3.0,
        battery_soc=82.0,
        battery_power_kw=-6.5,
        grid_import_kw=11.0,
        house_load_kw=4.5,
        physical_grid_transfer={
            "status": "on_grid",
            "blocks_grid_dispatch": False,
            "physical_evidence": {
                "source": "foxess_modbus_1.16.0_KH_133_inverter_state",
                "state_code": 3,
                "oldest_observation_age_seconds": 10.0,
                "completed_at": (now - timedelta(seconds=5)).isoformat(),
            },
        },
    )
    hold = replace(
        plan,
        desired_work_mode="Self Use",
        desired_charge_power_kw=0.0,
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=0.0,
        desired_grid_export_allowed=False,
        desired_min_soc_percent=83.0,
    )
    result = asyncio.run(
        _update(
            rig,
            snapshot=sample,
            control=hold,
            ev_connected=True,
            ev_hold_floor_percent=83.0,
            observed_ohme_hold_active=True,
        )
    )
    assert result["cheap_boundary_stop_attempted"]
    assert result["cheap_boundary_stop_mode_acknowledged"]
    assert not result["cheap_boundary_stop_physical_delivery_verified"]
    assert not result["commands_permitted"]
    assert result["owned_by_kems"]
    assert hw.calls == [("select", "select_option", "select.work_mode", "Self Use")]
    assert floor.state == "100"
