"""Alpha9.2 strict Happy Hour reward-hour and Ohme-control contracts."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from kems_core import ControlState, Snapshot
from kems_core.control_write_authority import assess_foxess_control_write_authority

INTEGRATION_DIR = Path(__file__).parents[1] / "custom_components" / "kems"


def _install_package_stubs() -> None:
    custom_components = sys.modules.setdefault(
        "custom_components", types.ModuleType("custom_components")
    )
    custom_components.__path__ = [str(INTEGRATION_DIR.parent)]
    package = sys.modules.setdefault(
        "custom_components.kems", types.ModuleType("custom_components.kems")
    )
    package.__path__ = [str(INTEGRATION_DIR)]

    homeassistant = sys.modules.setdefault(
        "homeassistant", types.ModuleType("homeassistant")
    )
    helpers = sys.modules.setdefault(
        "homeassistant.helpers", types.ModuleType("homeassistant.helpers")
    )
    entity_registry = sys.modules.setdefault(
        "homeassistant.helpers.entity_registry",
        types.ModuleType("homeassistant.helpers.entity_registry"),
    )
    storage = sys.modules.setdefault(
        "homeassistant.helpers.storage",
        types.ModuleType("homeassistant.helpers.storage"),
    )
    storage.Store = object
    helpers.entity_registry = entity_registry
    helpers.storage = storage
    homeassistant.helpers = helpers


def _load_kems_module(name: str):
    full_name = f"custom_components.kems.{name}"
    spec = importlib.util.spec_from_file_location(
        full_name, INTEGRATION_DIR / f"{name}.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


_install_package_stubs()
_budget = _load_kems_module("happy_hour_budget")
_ohme = _load_kems_module("happy_hour_ohme_control")
_import_ledger = _load_kems_module("happy_hour_import_ledger")

allocate_reward_hour = _budget.allocate_reward_hour
apply_happy_hour_control = _budget.apply_happy_hour_control
reward_hour_ledger = _budget.reward_hour_ledger
reward_hour_windows = _budget.reward_hour_windows
ohme_happy_hour_write_decision = _ohme.ohme_happy_hour_write_decision

START = datetime(2026, 9, 5, 13, 0, tzinfo=UTC)


def _record(at: datetime, import_kw: float) -> SimpleNamespace:
    return SimpleNamespace(timestamp=at, grid_import_kw=import_kw)


def test_two_hour_happy_hour_is_two_independent_16kwh_buckets() -> None:
    end = START + timedelta(hours=2)
    windows = reward_hour_windows(START, end)
    assert windows == [
        (START, START + timedelta(hours=1)),
        (START + timedelta(hours=1), end),
    ]

    records = [
        _record(START - timedelta(minutes=1), 12.0),
        _record(START + timedelta(hours=1), 0.0),
    ]
    ledger = reward_hour_ledger(
        records,
        start=START,
        end=end,
        now=START + timedelta(hours=1),
    )
    assert ledger[0]["import_kwh"] == 12.0
    assert ledger[0]["remaining_kwh"] == 4.0
    assert ledger[1]["remaining_kwh"] == 16.0
    assert ledger[1]["cap_kwh"] == 16.0


def test_reward_hour_cap_does_not_borrow_from_second_hour() -> None:
    records = [
        _record(START - timedelta(minutes=1), 20.0),
        _record(START + timedelta(hours=1), 0.0),
    ]
    ledger = reward_hour_ledger(
        records,
        start=START,
        end=START + timedelta(hours=2),
        now=START + timedelta(hours=1),
    )
    assert ledger[0]["cap_reached"] is True
    assert ledger[0]["remaining_kwh"] == 0.0
    assert ledger[1]["remaining_kwh"] == 16.0


def test_battery_is_reserved_before_home_then_ev_gets_remainder() -> None:
    allocation = allocate_reward_hour(
        remaining_kwh=16.0,
        hours_remaining=1.0,
        home_grid_kw=1.0,
        battery_headroom_stored_kwh=20.0,
        charge_efficiency=1.0,
        max_charge_kw=7.0,
        inverter_limit_kw=7.0,
        site_import_limit_kw=None,
    )
    assert allocation["battery_reserved_input_kwh_remaining"] == 7.0
    assert allocation["projected_home_import_kwh_remaining"] == 1.0
    assert allocation["ev_allowance_kwh_remaining"] == 8.0
    assert allocation["battery_charge_target_kw"] == 7.0


def test_hard_cap_clips_battery_request_for_non_curtailable_home_before_ev() -> None:
    allocation = allocate_reward_hour(
        remaining_kwh=8.0,
        hours_remaining=1.0,
        home_grid_kw=4.0,
        battery_headroom_stored_kwh=20.0,
        charge_efficiency=1.0,
        max_charge_kw=7.0,
        inverter_limit_kw=7.0,
        site_import_limit_kw=None,
    )
    assert allocation["battery_reserved_input_kwh_remaining"] == 4.0
    assert allocation["projected_home_import_kwh_remaining"] == 4.0
    assert allocation["ev_allowance_kwh_remaining"] == 0.0
    assert (
        allocation["battery_reserved_input_kwh_remaining"]
        + allocation["projected_home_import_kwh_remaining"]
        + allocation["ev_allowance_kwh_remaining"]
        <= 8.0
    )


def test_full_battery_releases_reward_allowance_to_home_and_ev() -> None:
    allocation = allocate_reward_hour(
        remaining_kwh=16.0,
        hours_remaining=1.0,
        home_grid_kw=1.0,
        battery_headroom_stored_kwh=0.0,
        charge_efficiency=0.95,
        max_charge_kw=7.0,
        inverter_limit_kw=7.0,
        site_import_limit_kw=None,
    )
    assert allocation["battery_reserved_input_kwh_remaining"] == 0.0
    assert allocation["ev_allowance_kwh_remaining"] == 15.0


def test_happy_hour_ev_overlay_is_separate_from_normal_cheap_authority() -> None:
    snapshot = Snapshot(
        timestamp=START,
        off_peak=False,
        intelligent_slot=False,
        ev_connected=True,
    )
    base = ControlState(
        desired_ev_charging_allowed=False,
        desired_battery_to_home_power_kw=2.0,
        desired_battery_export_power_kw=3.0,
        desired_total_discharge_power_kw=5.0,
    )
    active = apply_happy_hour_control(
        base,
        snapshot,
        {
            "happy_hour_import_authority_active": True,
            "ev_happy_hour_allowed": True,
            "charge_target_kw": 7.0,
            "physical_charge_target_kw": 7.0,
            "physical_house_grid_hold_authorised": True,
        },
    )
    assert active.desired_ev_charging_allowed is True
    assert active.desired_charge_power_kw == 7.0
    assert active.desired_total_discharge_power_kw == 0.0
    assert active.desired_grid_export_allowed is False

    capped = apply_happy_hour_control(
        base,
        snapshot,
        {
            "happy_hour_import_authority_active": False,
            "current_reward_hour_cap_reached": True,
        },
    )
    assert capped == base


def test_happy_hour_overlay_cannot_unlock_alpha969_shadow_route() -> None:
    """An overwritten reason cannot promote new cheap routing to live KH7."""
    snapshot = Snapshot(
        timestamp=START,
        off_peak=True,
        ev_connected=True,
    )
    proposal = ControlState(
        operating_mode="control",
        operating_reason="no_export_extra_slot",
        alpha969_routing_shadow_only=True,
        desired_work_mode="Force Charge",
        desired_charge_power_kw=2.0,
        desired_min_soc_percent=60.0,
        desired_grid_export_allowed=False,
        desired_battery_export_power_kw=0.0,
        grid_available=True,
        data_fresh=True,
        plan_safe=True,
        preflight_passed=15,
        preflight_total=15,
    )
    overlaid = apply_happy_hour_control(
        proposal,
        snapshot,
        {
            "happy_hour_import_authority_active": True,
            "ev_happy_hour_allowed": True,
            "charge_target_kw": 7.0,
            "physical_charge_target_kw": 7.0,
        },
    )
    assert overlaid.operating_reason == "happy_hour_reward_hour"
    assert overlaid.alpha969_routing_shadow_only is True
    decision = assess_foxess_control_write_authority(
        overlaid,
        technical_ready=True,
        binding_ready=True,
        reviewed_version_matches=True,
        no_paid_export_mode=True,
        cheap_period_confirmed=True,
        user_commissioned=True,
        master_control_enabled=True,
        emergency_stop=False,
    )
    assert decision.commands_permitted is False
    assert decision.action == "release"
    assert "shadow-only pending physical" in decision.reason


def test_ohme_write_requires_automatic_happy_hour_and_cap_margin() -> None:
    common = dict(
        enabled=True,
        authority_active=True,
        ledger_complete=True,
        ev_connected=True,
        data_fresh=True,
        plan_safe=True,
        grid_available=True,
        island_mode_active=False,
        power_down_active=False,
        emergency_stop=False,
        scan_interval_seconds=60,
        reward_remaining_kwh=8.0,
        ev_allowance_kwh=5.0,
        projected_home_grid_kw=1.0,
        battery_charge_target_kw=7.0,
    )
    allowed, _, _ = ohme_happy_hour_write_decision(automatic_source=True, **common)
    assert allowed is True
    manual, _, _ = ohme_happy_hour_write_decision(automatic_source=False, **common)
    assert manual is False
    near_cap, _, _ = ohme_happy_hour_write_decision(
        automatic_source=True,
        **{**common, "reward_remaining_kwh": 0.2},
    )
    assert near_cap is False


def test_ohme_write_path_is_narrow_and_foxess_remains_absent() -> None:
    source = (
        Path(__file__).parents[1] / "custom_components/kems/happy_hour_ohme_control.py"
    ).read_text(encoding="utf-8")
    assert source.count("self._hass.services.async_call(") == 1
    call_start = source.index("self._hass.services.async_call(")
    call_block = source[call_start : call_start + 300]
    assert '"select"' in call_block
    assert '"select_option"' in call_block
    assert 'happy_hour.get("source") == "octopus_energy"' in source
    assert "from .foxess" not in source
    assert "FoxESSCommand" not in source


def test_alpha9111_confirmed_ohme_charge_mode_is_discovered_when_plugged_in() -> None:
    state = SimpleNamespace(
        state="Smart charge",
        attributes={"options": ["Smart charge", "Max charge", "Paused"]},
    )
    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._ev_status_entity = "sensor.ohme_epod_status"
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(
            get=lambda entity: (
                state if entity == "select.ohme_epod_charge_mode" else None
            )
        )
    )
    assert controller._charge_mode_entity() == "select.ohme_epod_charge_mode"


def test_alpha9111_ohme_mode_unavailable_does_not_allow_a_blind_write(
    monkeypatch,
) -> None:
    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._ev_status_entity = "sensor.ohme_epod_status"
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(
            get=lambda entity: SimpleNamespace(
                state="unavailable",
                attributes={"options": ["Smart charge", "Max charge", "Paused"]},
            )
        )
    )
    monkeypatch.setattr(
        _ohme.er,
        "async_get",
        lambda hass: SimpleNamespace(entities={}, async_get=lambda entity: None),
        raising=False,
    )
    assert controller._charge_mode_entity() is None


def test_alpha9111_kems_confirmed_booking_enables_ohme_but_not_manual() -> None:
    eligible = {
        "source": "octopus_energy",
        "automatic_status": "detected_kems_booking",
        "booking_authoritative": True,
        "booking_source": "kems_auto_join",
    }
    assert _ohme._automatic_happy_hour_source(eligible) is True
    assert (
        _ohme._automatic_happy_hour_source({**eligible, "booking_authoritative": False})
        is False
    )
    assert _ohme._automatic_happy_hour_source({**eligible, "source": "manual"}) is False
    assert (
        _ohme._automatic_happy_hour_source(
            {**eligible, "automatic_status": "detected_upcoming"}
        )
        is False
    )
    assert (
        _ohme._automatic_happy_hour_source(
            {"source": "octopus_energy", "automatic_status": "detected_active"}
        )
        is True
    )


def test_alpha9111_restores_prior_paused_mode_after_owned_max_charge() -> None:
    current = SimpleNamespace(
        state="Max charge",
        attributes={"options": ["Smart charge", "Max charge", "Paused"]},
    )
    calls = []

    async def call(domain, action, data, **kwargs):
        calls.append((domain, action, dict(data)))
        current.state = data["option"]

    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda entity: current),
        services=SimpleNamespace(async_call=call),
    )
    controller._owned = True
    controller._previous_mode = "Paused"
    controller._restore_attempts = 0
    controller._last_result = ""
    controller._last_command = None
    controller._last_command_at = None

    async def save():
        return None

    controller._async_save = save
    asyncio.run(controller._async_restore("select.ohme_epod_charge_mode"))
    assert calls == [
        (
            "select",
            "select_option",
            {"entity_id": "select.ohme_epod_charge_mode", "option": "Paused"},
        )
    ]
    assert controller._owned is False
    assert current.state == "Paused"


def test_alpha9111_physical_headroom_uses_soc_upper_bound_not_export_lower_bound(
    monkeypatch,
) -> None:
    now = datetime(2026, 10, 18, 11, 0, tzinfo=UTC)
    snapshot = SimpleNamespace(
        battery_soc=95.0,
        source_age_seconds={"battery_soc": 60.0},
    )
    manager = SimpleNamespace(
        _kems_physical_planning_context={
            "snapshot": snapshot,
            "control": SimpleNamespace(max_charge_kw=9.0),
        }
    )
    fake = types.ModuleType("custom_components.kems.agile_physical_planning")
    fake.physical_planning_soc = lambda manager, now, config: (
        80.0,
        {"available": True},
    )
    monkeypatch.setitem(
        sys.modules, "custom_components.kems.agile_physical_planning", fake
    )
    evidence = _budget.verified_happy_hour_physical_headroom(
        manager,
        now=now,
        config=SimpleNamespace(battery_capacity_kwh=50.0),
    )
    assert evidence["physical_soc_verified"] is True
    assert evidence["current_physical_soc_percent"] == 95.0
    assert evidence["physical_soc_lower_bound_percent"] == 80.0
    # 5% physical space is only 2.5 kWh, less 9 kW x 60 s and 0.5 kWh.
    assert evidence["physical_battery_headroom_kwh"] == 1.85
    assert _budget._adjusted_headroom({}, evidence, None) == 1.85


def test_alpha9111_no_verified_physical_soc_never_uses_simulated_headroom(
    monkeypatch,
) -> None:
    fake = types.ModuleType("custom_components.kems.agile_physical_planning")
    fake.physical_planning_soc = lambda manager, now, config: (
        None,
        {"available": False, "reason": "stale FoxESS source"},
    )
    monkeypatch.setitem(
        sys.modules, "custom_components.kems.agile_physical_planning", fake
    )
    manager = SimpleNamespace(_kems_physical_planning_context=None)
    physical = _budget.verified_happy_hour_physical_headroom(
        manager,
        now=START,
        config=SimpleNamespace(battery_capacity_kwh=56.42),
    )
    assert physical["physical_soc_verified"] is False
    assert physical["current_physical_soc_percent"] is None
    assert (
        _budget._adjusted_headroom(
            {"happy_hour_adjusted_soc_percent": 6.07},
            {
                "current_simulated_soc_percent": 6.07,
                "current_battery_headroom_kwh": 50.0,
                **physical,
            },
            SimpleNamespace(battery_capacity_kwh=56.42),
        )
        == 0.0
    )


def test_alpha9111_ohme_restoration_waits_when_mode_becomes_unavailable() -> None:
    current = SimpleNamespace(
        state="unavailable",
        attributes={"options": ["Smart charge", "Max charge", "Paused"]},
    )
    calls = []

    async def call(domain, action, data, **kwargs):
        calls.append(dict(data))

    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda entity: current),
        services=SimpleNamespace(async_call=call),
    )
    controller._owned = True
    controller._previous_mode = "Paused"
    controller._restore_attempts = 0
    controller._last_result = ""
    controller._last_command = None
    controller._last_command_at = None

    async def save():
        raise AssertionError("Do not release ownership without a valid mode")

    controller._async_save = save
    asyncio.run(controller._async_restore("select.ohme_epod_charge_mode"))
    assert controller._owned is True
    assert controller._restore_attempts == 0
    assert "deferred" in controller._last_result
    assert calls == []


def test_alpha9112_discovers_real_ohme_underscore_modes() -> None:
    """The live ePod exposes smart_charge/max_charge, not title-case labels."""
    current = SimpleNamespace(
        state="smart_charge",
        attributes={"options": ["smart_charge", "max_charge", "paused"]},
    )
    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._ev_status_entity = "sensor.ohme_epod_status"
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(
            get=lambda entity: (
                current if entity == "select.ohme_epod_charge_mode" else None
            )
        )
    )
    assert controller._charge_mode_entity() == "select.ohme_epod_charge_mode"
    assert controller._exact_option("select.ohme_epod_charge_mode", "Max charge") == (
        "max_charge"
    )


def test_alpha9112_max_charge_write_uses_exact_real_ohme_option() -> None:
    current = SimpleNamespace(
        state="smart_charge",
        attributes={"options": ["smart_charge", "max_charge", "paused"]},
    )
    commands = []

    async def call(domain, action, payload, **kwargs):
        commands.append((domain, action, dict(payload)))
        current.state = payload["option"]

    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda entity: current),
        services=SimpleNamespace(async_call=call),
    )
    controller._last_result = ""
    controller._last_command = None
    controller._last_command_at = None
    assert asyncio.run(
        controller._async_set_mode("select.ohme_epod_charge_mode", "Max charge")
    )
    assert commands == [
        (
            "select",
            "select_option",
            {"entity_id": "select.ohme_epod_charge_mode", "option": "max_charge"},
        )
    ]
    assert controller._last_result == "Confirmed max_charge"


def test_alpha9112_restore_prior_underscore_mode_only_after_verified_readback() -> None:
    current = SimpleNamespace(
        state="max_charge",
        attributes={"options": ["smart_charge", "max_charge", "paused"]},
    )
    commands = []

    async def call(domain, action, payload, **kwargs):
        commands.append(dict(payload))
        current.state = "unavailable"

    saved = []

    async def save():
        saved.append(True)

    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda entity: current),
        services=SimpleNamespace(async_call=call),
    )
    controller._owned = True
    controller._previous_mode = "smart_charge"
    controller._restore_attempts = 0
    controller._last_result = ""
    controller._last_command = None
    controller._last_command_at = None
    controller._async_save = save

    asyncio.run(controller._async_restore("select.ohme_epod_charge_mode"))
    assert commands == [
        {"entity_id": "select.ohme_epod_charge_mode", "option": "smart_charge"}
    ]
    assert controller._owned is True
    assert saved == []

    # Once Ohme confirms the requested mode KEMS can release ownership.
    current.state = "smart_charge"
    asyncio.run(controller._async_restore("select.ohme_epod_charge_mode"))
    assert controller._owned is False
    assert saved == [True]


def test_alpha9112_underscore_max_charge_is_not_mistaken_for_a_restored_mode() -> None:
    current = SimpleNamespace(
        state="max_charge",
        attributes={"options": ["smart_charge", "max_charge", "paused"]},
    )
    commands = []

    async def call(domain, action, payload, **kwargs):
        commands.append(dict(payload))
        current.state = payload["option"]

    async def save():
        return None

    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda entity: current),
        services=SimpleNamespace(async_call=call),
    )
    controller._owned = True
    controller._previous_mode = "paused"
    controller._restore_attempts = 0
    controller._last_result = ""
    controller._last_command = None
    controller._last_command_at = None
    controller._async_save = save
    asyncio.run(controller._async_restore("select.ohme_epod_charge_mode"))
    assert commands == [
        {"entity_id": "select.ohme_epod_charge_mode", "option": "paused"}
    ]
    assert current.state == "paused"
    assert controller._owned is False


def test_alpha9114_soc_reporting_gap_has_bounded_physical_headroom() -> None:
    """An unchanged integer FoxESS SOC is bounded, never declared fresh."""
    snap = SimpleNamespace(
        battery_soc=88.0,
        battery_power_kw=-0.131,
        house_load_kw=3.641,
        grid_import_kw=0.079,
        source_age_seconds={
            "battery_soc": 1200.0,
            "battery_power_kw": 9.0,
            "house_load_kw": 9.0,
            "grid_import_kw": 9.0,
        },
        stale_fields=(),
    )
    bounded = _budget._bounded_happy_hour_charge_headroom(
        snap, capacity=56.42, max_charge=7.0
    )
    assert bounded is not None
    headroom, basis = bounded
    assert 3.9 < headroom < 4.0
    assert "bounded FoxESS" in basis
    # After one hour, even bounded telemetry must fail closed.
    snap.source_age_seconds["battery_soc"] = 3601.0
    assert (
        _budget._bounded_happy_hour_charge_headroom(
            snap, capacity=56.42, max_charge=7.0
        )
        is None
    )
    snap.source_age_seconds["battery_soc"] = 1200.0
    # A 60s unchanged power value is allowed only with the full worst-case
    # charge debit and corroborating fresh house/grid observations. Beyond
    # 90s of unchanged battery power, independent headroom fails closed.
    snap.source_age_seconds["battery_power_kw"] = 60.0
    assert (
        _budget._bounded_happy_hour_charge_headroom(
            snap, capacity=56.42, max_charge=7.0
        )
        is not None
    )
    snap.source_age_seconds["battery_power_kw"] = 120.0
    assert (
        _budget._bounded_happy_hour_charge_headroom(
            snap, capacity=56.42, max_charge=7.0
        )
        is None
    )
    snap.source_age_seconds["battery_power_kw"] = 9.0
    snap.stale_fields = ("grid_import_kw",)
    assert (
        _budget._bounded_happy_hour_charge_headroom(
            snap, capacity=56.42, max_charge=7.0
        )
        is None
    )
    snap.stale_fields = ()
    snap.battery_soc = 99.0
    assert (
        _budget._bounded_happy_hour_charge_headroom(
            snap, capacity=56.42, max_charge=7.0
        )[0]
        == 0.0
    )


def test_alpha9114_ohme_must_wait_for_confirmed_foxess_grid_charge() -> None:
    """A valid reward alone never enables a shared-bus EV battery drain."""
    current = SimpleNamespace(
        state="smart_charge",
        attributes={"options": ["smart_charge", "max_charge", "paused"]},
    )
    calls = []

    async def call(domain, action, payload, **kwargs):
        calls.append(dict(payload))
        current.state = payload["option"]

    async def save():
        return None

    controller = _ohme.OhmeHappyHourController.__new__(_ohme.OhmeHappyHourController)
    controller._entry = SimpleNamespace(
        options={_ohme.CONF_HAPPY_HOUR_OHME_CONTROL_ENABLED: True}
    )
    controller._ev_status_entity = "sensor.ohme_epod_status"
    controller._hass = SimpleNamespace(
        states=SimpleNamespace(get=lambda entity: current),
        services=SimpleNamespace(async_call=call),
    )
    controller._owned = False
    controller._previous_mode = None
    controller._event_start = None
    controller._last_command = None
    controller._last_result = ""
    controller._last_command_at = None
    controller._restore_attempts = 0
    controller._status = {}
    controller._async_save = save

    snap = SimpleNamespace(
        ev_connected=True,
        battery_power_kw=2.0,
        house_load_kw=2.0,
        grid_import_kw=4.0,
        ev_power_kw=0.0,
        ev_power_age_seconds=9.0,
        source_age_seconds={
            "battery_power_kw": 9.0,
            "house_load_kw": 9.0,
            "grid_import_kw": 9.0,
        },
        stale_fields=(),
    )
    control = SimpleNamespace(
        data_fresh=True,
        plan_safe=True,
        grid_available=True,
        island_mode_active=False,
        desired_ev_charging_allowed=True,
        site_import_limit_kw=14.5,
    )
    happy = dict(
        source="octopus_energy",
        automatic_status="detected_active",
        happy_hour_import_authority_active=True,
        current_reward_hour_ledger_complete=True,
        current_reward_hour_remaining_kwh=15.0,
        ev_allowance_kwh_remaining=10.0,
        projected_non_ev_home_grid_kw=2.0,
        charge_target_kw=4.0,
        physical_charge_target_kw=4.0,
        start="2026-10-18T10:00:00+00:00",
    )
    foxess = dict(
        happy_hour_charge_authorised=True,
        happy_hour_house_grid_hold_authorised=True,
        commands_permitted=True,
        ev_restart_protective_floor_verified=True,
        observed_min_soc_on_grid=100.0,
        last_verified_min_soc_on_grid=100.0,
        effective_min_soc_on_grid=100.0,
        decision_action="force_charge",
        last_applied_action="force_charge",
    )

    async def scan():
        return await controller.async_update(
            snapshot=snap,
            control=control,
            happy_hour=happy,
            power_down={"active": False},
            scan_interval_seconds=60,
            emergency_stop=False,
            foxess_control=foxess,
        )

    result = asyncio.run(scan())
    assert not result["max_charge_allowed_this_scan"]
    assert "Battery is discharging" in result["reason"]
    assert calls == []

    snap.battery_power_kw = -2.0
    foxess["commands_permitted"] = False
    assert not asyncio.run(scan())["max_charge_allowed_this_scan"]
    assert calls == []

    foxess["commands_permitted"] = True
    control.desired_ev_charging_allowed = False
    assert not asyncio.run(scan())["max_charge_allowed_this_scan"]
    assert calls == []

    control.desired_ev_charging_allowed = True
    happy["physical_charge_target_kw"] = 7.0
    assert not asyncio.run(scan())["max_charge_allowed_this_scan"]
    assert calls == []

    # At full SOC the physical discharge hold is still sufficient; there is
    # no need to manufacture battery charge merely to enable EV charging.
    happy["physical_charge_target_kw"] = 0.0
    snap.battery_power_kw = 0.0
    snap.grid_import_kw = 2.0
    foxess.update(
        happy_hour_charge_authorised=False,
        decision_action="self_use",
        last_applied_action="self_use",
    )
    foxess["ev_restart_protective_floor_verified"] = False
    assert not asyncio.run(scan())["max_charge_allowed_this_scan"]
    assert calls == []
    foxess["ev_restart_protective_floor_verified"] = True
    assert asyncio.run(scan())["max_charge_allowed_this_scan"]
    assert calls[-1]["option"] == "max_charge"

    # Loss of cheap-grid safety cancels the KEMS-owned boost.
    control.grid_available = False
    assert not asyncio.run(scan())["max_charge_allowed_this_scan"]
    assert calls[-1]["option"] == "smart_charge"
    assert controller._owned is False


def test_alpha9115_happy_hour_import_recorder_survives_restart_and_separates_hours(
    monkeypatch,
) -> None:
    """Every control scan is durably witnessed; next hour gets its own cap."""

    class FakeStore:
        persisted = None

        def __init__(self, *args, **kwargs):
            pass

        async def async_load(self):
            return self.persisted

        async def async_save(self, data):
            FakeStore.persisted = data

    FakeStore.persisted = None
    monkeypatch.setattr(_import_ledger, "Store", FakeStore)
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)
    windows = [
        {
            "start": start.isoformat(),
            "end": (start + timedelta(hours=1)).isoformat(),
            "event_id": "reward-hour-1",
        },
        {
            "start": (start + timedelta(hours=1)).isoformat(),
            "end": (start + timedelta(hours=2)).isoformat(),
            "event_id": "reward-hour-2",
        },
    ]

    async def exercise() -> None:
        first = _import_ledger.HappyHourImportLedgerRecorder(
            None, "test", grid_import_entity="sensor.kh7_grid_consumption"
        )
        await first.async_load()
        # A direct source sample one minute before the session is the seed.
        for i in range(-1, 41):
            when = start + timedelta(minutes=i)
            snap = SimpleNamespace(
                timestamp=when,
                grid_import_kw=6.0,
                source_age_seconds={"grid_import_kw": 5.0},
                stale_fields=(),
            )
            assert await first.async_observe(snap, now=when, confirmed_windows=windows)
        assert len(first.samples) == 42

        # Home Assistant restart: restore *persisted* physical observations,
        # then continue from the same physical meter without a history gap.
        second = _import_ledger.HappyHourImportLedgerRecorder(
            None, "test", grid_import_entity="sensor.kh7_grid_consumption"
        )
        await second.async_load()
        assert len(second.samples) == 42
        for i in range(41, 91):
            when = start + timedelta(minutes=i)
            snap = SimpleNamespace(
                timestamp=when,
                grid_import_kw=(10.0 if i >= 60 else 6.0),
                source_age_seconds={"grid_import_kw": 5.0},
                stale_fields=(),
            )
            assert await second.async_observe(snap, now=when, confirmed_windows=[])
        ledgers = reward_hour_ledger(
            second.samples,
            start=start,
            end=start + timedelta(hours=2),
            now=start + timedelta(minutes=90),
        )
        assert len(ledgers) == 2
        assert all(hour["coverage_complete"] for hour in ledgers)
        assert ledgers[0]["import_kwh"] == 6.0
        assert ledgers[1]["import_kwh"] == 5.0
        assert ledgers[0]["remaining_kwh"] == 10.0
        assert ledgers[1]["remaining_kwh"] == 11.0

        # A rebound meter cannot inherit another entity's saved kWh.
        rebound = _import_ledger.HappyHourImportLedgerRecorder(
            None, "test", grid_import_entity="sensor.other_meter"
        )
        await rebound.async_load()
        assert rebound.samples == []
        assert rebound.status["retained_samples"] == 0

    asyncio.run(exercise())


def test_alpha9115_missing_meter_data_and_restart_gap_fail_closed(
    monkeypatch,
) -> None:
    """Unknown interval is never filled with simulated or invented kWh."""

    class FakeStore:
        persisted = None

        def __init__(self, *args, **kwargs):
            pass

        async def async_load(self):
            return FakeStore.persisted

        async def async_save(self, data):
            FakeStore.persisted = data

    FakeStore.persisted = None
    monkeypatch.setattr(_import_ledger, "Store", FakeStore)
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)
    windows = [
        {
            "start": start.isoformat(),
            "end": (start + timedelta(hours=1)).isoformat(),
            "event_id": "meter-gap-hour-1",
        }
    ]

    async def exercise() -> None:
        recorder = _import_ledger.HappyHourImportLedgerRecorder(
            None, "test", grid_import_entity="sensor.kh7_grid_consumption"
        )
        await recorder.async_load()

        async def sample(minute, power=4.0, age=4.0, stale=()):
            when = start + timedelta(minutes=minute)
            return await recorder.async_observe(
                SimpleNamespace(
                    timestamp=when,
                    grid_import_kw=power,
                    source_age_seconds={"grid_import_kw": age},
                    stale_fields=stale,
                ),
                now=when,
                confirmed_windows=windows,
            )

        assert await sample(-1)
        for i in range(0, 11):
            assert await sample(i)
        assert not await sample(11, age=65.0)
        assert not await sample(12, power=-2.0)
        assert not await sample(13, stale=("grid_import_kw",))
        # Explicitly skip beyond the permitted 10min meter gap.
        assert await sample(27)
        new = _import_ledger.HappyHourImportLedgerRecorder(
            None, "test", grid_import_entity="sensor.kh7_grid_consumption"
        )
        await new.async_load()
        ledger = reward_hour_ledger(
            new.samples,
            start=start,
            end=start + timedelta(hours=1),
            now=start + timedelta(minutes=27),
        )
        assert ledger[0]["coverage_complete"] is False
        # Raw arithmetic can be displayed, but not treated as authority.
        assert ledger[0]["authority_duration_hours"] == 0.0
        assert not await sample(27)  # duplicated source timestamp
        assert not await sample(28, power=float("nan"))

    asyncio.run(exercise())


def test_alpha9115_complete_dense_meter_repairs_incomplete_history(
    monkeypatch,
) -> None:
    """Use only individually complete series, never splice their gaps."""
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)
    end = start + timedelta(hours=2)
    dense = [_record(start + timedelta(minutes=i), 4.0) for i in range(-1, 96)]
    # Simulate KEMS history missing observations due to a 15-minute
    # batching/restart gap; it must not be silently extrapolated.
    historic = [
        _record(start - timedelta(minutes=1), 4.0),
        _record(start + timedelta(minutes=20), 4.0),
        _record(start + timedelta(minutes=95), 4.0),
    ]
    manager = SimpleNamespace(
        _panel_today_records=historic,
        _verified_happy_hour_grid_samples=dense,
        _latest_live_happy_hour_snapshot=SimpleNamespace(
            timestamp=start + timedelta(minutes=95),
            house_load_kw=1.0,
            ev_power_kw=0.0,
            solar_power_kw=0.0,
            grid_import_kw=4.0,
        ),
    )
    monkeypatch.setattr(
        _budget,
        "verified_happy_hour_physical_headroom",
        lambda *args, **kwargs: {
            "physical_soc_verified": True,
            "physical_charge_headroom_verified": True,
            "physical_battery_headroom_kwh": 9.0,
        },
    )
    config = SimpleNamespace(
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
        max_charge_kw=7.0,
        inverter_limit_kw=10.0,
        site_import_limit_kw=15.0,
    )
    actual = _budget.decorate_happy_hour_context(
        manager,
        {},
        {"start": start.isoformat(), "end": end.isoformat(), "charge_target_kw": 7.0},
        now=start + timedelta(minutes=95),
        config=config,
        power_down={},
    )
    assert actual["current_reward_hour_index"] == 2
    assert actual["current_reward_hour_ledger_complete"] is True
    assert actual["current_reward_hour_ledger_source"] == ("persisted_physical_import")
    assert actual["reward_hours"][1]["import_kwh"] == round(4.0 * 35 / 60, 3)
    assert actual["happy_hour_import_authority_active"] is True
    manager._verified_happy_hour_grid_samples = [
        _record(start + timedelta(minutes=i), 4.0) for i in range(65, 96)
    ]
    incomplete = _budget.decorate_happy_hour_context(
        manager,
        {},
        {"start": start.isoformat(), "end": end.isoformat(), "charge_target_kw": 7.0},
        now=start + timedelta(minutes=95),
        config=config,
        power_down={},
    )
    assert incomplete["current_reward_hour_ledger_complete"] is False
    assert incomplete["happy_hour_import_authority_active"] is False


def test_native_outage_pause_persists_and_waits_for_independent_readback(monkeypatch):
    bridge_module = _load_kems_module("ohme_idle_household_bridge")
    saved = {}
    calls = []
    start = datetime(2026, 11, 29, 23, 35, tzinfo=UTC)
    mode_entity = "select.ohme_epod_charge_mode"
    status_entity = "sensor.ohme_epod_status"
    power_entity = "sensor.ohme_epod_power"
    floor_entity = "number.foxess_min_soc"
    states = {}

    def report(entity, value, at, options=None):
        states[entity] = SimpleNamespace(
            state=value,
            last_reported=at,
            attributes={"options": options or []},
        )

    def mode(value, at):
        report(
            mode_entity,
            value,
            at,
            ["Smart charge", "Max charge", "Paused"],
        )

    class MemoryStore:
        def __init__(self, *args):
            pass

        async def async_save(self, data):
            saved.update(data)

        async def async_load(self):
            return dict(saved)

    async def command(domain, service, data, **kwargs):
        assert (domain, service) == ("select", "select_option")
        assert saved["owned"] and saved["outage_owned"]
        calls.append(data["option"])

    monkeypatch.setattr(bridge_module, "Store", MemoryStore)
    hass = SimpleNamespace(
        states=SimpleNamespace(get=states.get),
        services=SimpleNamespace(async_call=command),
    )
    entry = SimpleNamespace(entry_id="test", options={})
    bridge = bridge_module.OhmeIdleHouseholdBridge(hass, entry)

    async def scan(at, kw, *, resume_window_open=False):
        await bridge.async_outage_pause(
            snapshot=Snapshot(
                timestamp=at,
                ev_connected=True,
                ev_power_kw=kw,
                ev_power_age_seconds=0.0,
            ),
            ev_status_entity=status_entity,
            ev_power_entity=power_entity,
            happy_hour_previous_mode="Smart charge",
            resume_window_open=resume_window_open,
            now=at,
        )

    async def restore(at, allowed):
        await bridge.async_restore_if_safe(
            keep_paused=False,
            min_soc_entity=floor_entity,
            battery_soc=70.0,
            outage_resume_allowed=allowed,
            now=at,
        )

    async def exercise():
        nonlocal bridge
        mode("Max charge", start)
        report(status_entity, "Charging", start)
        report(power_entity, "7.6", start)
        await scan(start, 7.6)
        assert calls == ["Paused"]
        assert not bridge.status["outage_pause_verified"]
        assert saved["previous_mode"] == "Smart charge"
        await scan(start, 7.6)
        assert calls == ["Paused"]  # Identical scan is not a new request.

        first = start + timedelta(seconds=10)
        mode("Paused", first)
        report(status_entity, "Paused", first)
        report(power_entity, "0", first)
        await scan(first, 0.0)
        assert not bridge.status["outage_pause_verified"]
        await scan(first, 0.0)
        assert not bridge.status["outage_pause_verified"]

        second = first + timedelta(seconds=20)
        mode("Paused", second)
        report(status_entity, "Paused", second)
        report(power_entity, "0", second)
        report(floor_entity, "100", second)
        await scan(second, 0.0)
        assert bridge.status["outage_pause_verified"]
        await restore(second, False)
        assert calls == ["Paused"]
        await restore(second, True)
        assert calls == ["Paused", "Smart charge"]
        assert bridge.outage_owned and saved["outage_resume_at"]

        # The command returns before the select readback changes.
        # Restart during that gap must retain the obligation.
        bridge = bridge_module.OhmeIdleHouseholdBridge(hass, entry)
        await bridge.async_setup()
        third = second + timedelta(seconds=10)
        mode("Smart charge", third)
        report(status_entity, "Charging", third)
        report(power_entity, "7.6", third)
        report(floor_entity, "100", third)
        await scan(third, 7.6, resume_window_open=True)
        assert bridge.status["outage_resume_pending"]
        assert calls == ["Paused", "Smart charge"]
        await restore(third, True)
        assert not bridge.outage_owned
        assert not saved["owned"]
        assert calls == ["Paused", "Smart charge"]

    asyncio.run(exercise())


def test_outage_never_takes_ownership_of_external_pause(monkeypatch):
    bridge_module = _load_kems_module("ohme_idle_household_bridge")
    at = datetime(2026, 11, 29, 23, 35, tzinfo=UTC)
    state = SimpleNamespace(
        state="Paused",
        last_reported=at,
        attributes={"options": ["Smart charge", "Max charge", "Paused"]},
    )
    monkeypatch.setattr(bridge_module, "Store", lambda *args: None)
    bridge = bridge_module.OhmeIdleHouseholdBridge(
        SimpleNamespace(states=SimpleNamespace(get=lambda entity: state)),
        SimpleNamespace(entry_id="test", options={}),
    )
    asyncio.run(
        bridge.async_outage_pause(
            snapshot=Snapshot(timestamp=at, ev_connected=True),
            ev_status_entity="sensor.ohme_epod_status",
            ev_power_entity="sensor.ohme_epod_power",
            happy_hour_previous_mode=None,
            now=at,
        )
    )
    assert not bridge.owned
    assert not bridge.outage_owned


def test_reward_replay_archive_survives_meter_retention_and_rebinding(monkeypatch):
    class FakeStore:
        persisted = None
        fail = False

        def __init__(self, *args, **kwargs):
            pass

        async def async_load(self):
            return self.persisted

        async def async_save(self, data):
            if self.fail:
                raise OSError("unavailable")
            FakeStore.persisted = data

    monkeypatch.setattr(_import_ledger, "Store", FakeStore)
    now = datetime.now(UTC)
    start = now - timedelta(days=30)
    booked = {
        "start": start.isoformat(),
        "end": (start + timedelta(hours=1)).isoformat(),
        "booking_source": "octopus_joined_events",
    }
    advertised = {
        **booked,
        "start": (start + timedelta(days=1)).isoformat(),
        "end": (start + timedelta(days=1, hours=1)).isoformat(),
        "booking_source": "advertised",
    }

    async def exercise():
        first = _import_ledger.HappyHourImportLedgerRecorder(
            None, "test", grid_import_entity="sensor.old_meter"
        )
        await first.async_load()
        assert not await first.async_observe(
            SimpleNamespace(),
            now=now,
            confirmed_windows=[],
            historical_windows=[booked, advertised],
        )
        assert first.replay_bookings == [booked]
        assert first.samples == []
        assert first.status["persisted_reward_windows"] == []

        second = _import_ledger.HappyHourImportLedgerRecorder(
            None, "test", grid_import_entity="sensor.new_meter"
        )
        await second.async_load()
        assert second.replay_bookings == [booked]
        assert second.samples == []
        assert second.status["persisted_reward_windows"] == []

        additional = {
            **booked,
            "start": (start + timedelta(days=2)).isoformat(),
            "end": (start + timedelta(days=2, hours=1)).isoformat(),
        }
        FakeStore.fail = True
        assert not await second.async_observe(
            SimpleNamespace(),
            now=now,
            confirmed_windows=[],
            historical_windows=[additional],
        )
        assert second.replay_bookings == [booked]
        FakeStore.fail = False
        await second.async_observe(
            SimpleNamespace(),
            now=now,
            confirmed_windows=[],
            historical_windows=[additional],
        )
        assert second.replay_bookings == [booked, additional]

    asyncio.run(exercise())


def test_outage_storage_failure_cannot_prevent_pause_or_allow_resume(monkeypatch):
    module = _load_kems_module("ohme_idle_household_bridge")
    start = datetime(2026, 11, 29, 23, 35, tzinfo=UTC)
    states = {}
    calls = []

    class FailingStore:
        fail = True

        def __init__(self, *args):
            pass

        async def async_save(self, data):
            if self.fail:
                raise OSError("storage unavailable")

    monkeypatch.setattr(module, "Store", FailingStore)
    mode_entity = "select.ohme_epod_charge_mode"
    status_entity = "sensor.ohme_epod_status"
    power_entity = "sensor.ohme_epod_power"
    floor_entity = "number.foxess_min_soc"

    def report(at, mode, status, power):
        for entity, value in (
            (mode_entity, mode),
            (status_entity, status),
            (power_entity, str(power)),
            (floor_entity, "100"),
        ):
            states[entity] = SimpleNamespace(
                state=value,
                last_reported=at,
                attributes={"options": ["Smart charge", "Max charge", "Paused"]},
            )

    async def command(domain, service, data, **kwargs):
        calls.append(data["option"])

    bridge = module.OhmeIdleHouseholdBridge(
        SimpleNamespace(
            states=SimpleNamespace(get=states.get),
            services=SimpleNamespace(async_call=command),
        ),
        SimpleNamespace(entry_id="storage-failure", options={}),
    )

    async def scan(at, power):
        await bridge.async_outage_pause(
            snapshot=Snapshot(
                timestamp=at,
                ev_connected=True,
                ev_power_kw=power,
                ev_power_age_seconds=0.0,
            ),
            ev_status_entity=status_entity,
            ev_power_entity=power_entity,
            happy_hour_previous_mode=None,
            now=at,
        )

    async def restore(at):
        await bridge.async_restore_if_safe(
            keep_paused=False,
            min_soc_entity=floor_entity,
            battery_soc=70.0,
            outage_resume_allowed=True,
            now=at,
        )

    async def exercise():
        report(start, "Smart charge", "Charging", 7.6)
        await scan(start, 7.6)
        assert calls == ["Paused"]
        assert not bridge.status["outage_ownership_persisted"]
        first = start + timedelta(seconds=10)
        report(first, "Paused", "Paused", 0)
        await scan(first, 0)
        second = first + timedelta(seconds=20)
        report(second, "Paused", "Paused", 0)
        await scan(second, 0)
        assert bridge.status["outage_pause_verified"]
        await restore(second)
        assert calls == ["Paused"]
        FailingStore.fail = False
        await scan(second, 0)
        assert bridge.status["outage_ownership_persisted"]
        await restore(second)
        assert calls == ["Paused", "Smart charge"]
        assert bridge.status["outage_resume_pending"]

        # A second outage can arrive while the cloud resume is in flight.
        # Even a cached Paused state must not suppress the corrective stop.
        FailingStore.fail = True
        third = second + timedelta(seconds=1)
        report(third, "Paused", "Paused", 0)
        await scan(third, 0)
        assert calls == ["Paused", "Smart charge", "Paused"]
        assert not bridge.status["outage_resume_pending"]
        assert not bridge.status["outage_ownership_persisted"]
        await restore(third)
        assert calls == ["Paused", "Smart charge", "Paused"]

    asyncio.run(exercise())
