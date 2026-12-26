"""Alpha9.140: a full reward-hour battery must not discharge into household load.

Scope: grid-hold intent is separately booked/ledger-authorised; battery charging
remains subject to independent physical charge-headroom and FoxESS gates.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from kems_core import (
    ControlConfig,
    ControlState,
    SimulationConfig,
    SimulationState,
    Snapshot,
)
from kems_core.agile_live_reserve import allow_paid_agile_house_discharge_to_ten_percent
from kems_core.control_write_authority import (
    assess_foxess_control_write_authority,
    resolve_live_min_soc_on_grid,
)

# CI intentionally does not install Home Assistant; use the same isolated
# integration module stubs as test_alpha9_2_happy_hour.py.
INTEGRATION_DIR = Path(__file__).parents[1] / "custom_components" / "kems"


def _load_budget():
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

    name = "custom_components.kems.happy_hour_budget"
    spec = importlib.util.spec_from_file_location(
        name, INTEGRATION_DIR / "happy_hour_budget.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load isolated Happy Hour budget")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_budget = _load_budget()
apply_happy_hour_control = _budget.apply_happy_hour_control
verified_live_happy_hour_house_grid_hold = (
    _budget.verified_live_happy_hour_house_grid_hold
)

START = datetime(2026, 10, 25, 11, tzinfo=UTC)
NOW = START + timedelta(minutes=30)


def _case():
    booking = {
        "status": "booked",
        "bookings": [
            {
                "start": START.isoformat(),
                "end": (START + timedelta(hours=1)).isoformat(),
                "event_id": "7723",
                "booking_source": "octopus_joined_events",
            },
            {
                "start": (START + timedelta(hours=1)).isoformat(),
                "end": (START + timedelta(hours=2)).isoformat(),
                "event_id": "7724",
                "booking_source": "octopus_joined_events",
            },
        ],
    }
    context = {
        "start": START.isoformat(),
        "end": (START + timedelta(hours=2)).isoformat(),
        "mode": "charging",
        "happy_hour_import_authority_active": True,
        "current_reward_hour_start": START.isoformat(),
        "current_reward_hour_end": (START + timedelta(hours=1)).isoformat(),
        "current_reward_hour_ledger_complete": True,
        "current_reward_hour_cap_reached": False,
        "current_reward_hour_remaining_kwh": 15.998,
        "charge_target_kw": 0.0,
        "physical_charge_target_kw": 0.0,
        "ev_happy_hour_allowed": False,
    }
    snapshot = Snapshot(
        timestamp=NOW,
        battery_soc=100.0,
        battery_power_kw=1.376,  # physical house discharge seen in Alpha9.137
        house_load_kw=3.322,
        solar_power_kw=1.961,
        grid_import_kw=0.021,
        source_age_seconds={"house_load_kw": 10, "solar_power_kw": 10},
        ev_connected=False,
    )
    control = ControlState(
        operating_mode="control",
        operating_reason="agile_rolling_economic_floor_hold",
        desired_work_mode="Self Use",
        desired_min_soc_percent=15.0,
        desired_battery_to_home_power_kw=1.376,
        desired_battery_export_power_kw=0.0,
        desired_total_discharge_power_kw=1.376,
        desired_grid_export_allowed=True,
        grid_available=True,
        data_fresh=True,
        plan_safe=True,
        control_enabled=True,
        commissioned=True,
        preflight_passed=27,
        preflight_total=27,
    )
    return {
        "booking": booking,
        "context": context,
        "snapshot": snapshot,
        "control": control,
        "now": NOW,
        "power_down_active": False,
    }


def _decision(control, **kw):
    return assess_foxess_control_write_authority(
        control,
        technical_ready=True,
        binding_ready=True,
        reviewed_version_matches=True,
        no_paid_export_mode=False,
        cheap_period_confirmed=False,
        user_commissioned=True,
        master_control_enabled=True,
        emergency_stop=False,
        happy_hour_house_grid_hold_authorised=kw.get("hold", False),
        happy_hour_charge_authorised=kw.get("charge", False),
    )


def test_25_oct_full_battery_still_holds_household_battery_discharge():
    args = _case()
    assert verified_live_happy_hour_house_grid_hold(**args)
    args["context"]["physical_house_grid_hold_authorised"] = True
    overlaid = apply_happy_hour_control(
        args["control"], args["snapshot"], args["context"]
    )
    assert overlaid.operating_reason == "happy_hour_reward_hour"
    assert overlaid.desired_work_mode == "Self Use"
    assert overlaid.desired_min_soc_percent == 100.0
    assert overlaid.desired_battery_to_home_power_kw == 0.0
    assert overlaid.desired_battery_export_power_kw == 0.0
    assert overlaid.desired_charge_power_kw == 0.0
    assert overlaid.desired_grid_export_allowed is False

    decision = _decision(overlaid, hold=True)
    assert decision.commands_permitted
    assert decision.action == "self_use"
    assert decision.min_soc_on_grid_percent == 100.0
    assert (
        resolve_live_min_soc_on_grid(
            decision,
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=15.0,
            happy_hour_house_grid_hold_authorised=True,
        )
        == 100.0
    )


@pytest.mark.parametrize(
    "change",
    [
        {"booking": {"status": "evaluating", "bookings": []}},
        {
            "booking": {
                "status": "booked",
                "bookings": [
                    {
                        "start": START.isoformat(),
                        "end": (START + timedelta(hours=1)).isoformat(),
                        "booking_source": "local_unverified",
                    },
                    {
                        "start": (START + timedelta(hours=1)).isoformat(),
                        "end": (START + timedelta(hours=2)).isoformat(),
                        "booking_source": "octopus_joined_events",
                    },
                ],
            }
        },
        {"snapshot": {"house_load_kw": None}},
        {"snapshot": {"solar_power_kw": None}},
        {"context": {"happy_hour_import_authority_active": False}},
        {"context": {"current_reward_hour_ledger_complete": False}},
        {"context": {"current_reward_hour_cap_reached": True}},
        {"context": {"current_reward_hour_remaining_kwh": 0.49}},
        {"context": {"mode": "complete"}},
        {"power_down_active": True},
        {"control": {"grid_available": False}},
        {"control": {"island_mode_active": True}},
        {"control": {"site_import_limit_exceeded": True}},
        {"control": {"alpha969_routing_shadow_only": True}},
        {"snapshot": {"stale_fields": ("house_load_kw",)}},
        {
            "snapshot": {
                "source_age_seconds": {"house_load_kw": 180, "solar_power_kw": 10}
            }
        },
    ],
)
def test_household_grid_hold_fails_closed_without_each_independent_proof(change):
    args = _case()
    for key, replacement in change.items():
        if key in {"snapshot", "control"}:
            args[key] = replace(args[key], **replacement)
        elif key == "context":
            args[key].update(replacement)
        else:
            args[key] = replacement
    assert not verified_live_happy_hour_house_grid_hold(**args)


def test_event_end_cannot_leave_high_min_soc_at_expensive_tariff():
    args = _case()
    assert not verified_live_happy_hour_house_grid_hold(
        **{**args, "now": START + timedelta(hours=2)}
    )
    overlaid = apply_happy_hour_control(
        args["control"],
        args["snapshot"],
        {**args["context"], "physical_house_grid_hold_authorised": True},
    )
    # A remembered high planner value is not independent event authority.
    decision = _decision(overlaid, hold=False)
    assert decision.action == "self_use"
    assert (
        resolve_live_min_soc_on_grid(
            decision,
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=15.0,
            happy_hour_house_grid_hold_authorised=False,
        )
        == 15.0
    )


def test_physical_charge_remains_separately_authorised_and_not_fabricated():
    args = _case()
    context = {
        **args["context"],
        "physical_house_grid_hold_authorised": True,
        "charge_target_kw": 7.0,
        "physical_charge_target_kw": 2.5,
    }
    control = apply_happy_hour_control(args["control"], args["snapshot"], context)
    assert control.desired_work_mode == "Force Charge"
    assert control.desired_charge_power_kw == 2.5
    assert _decision(control, hold=True, charge=False).commands_permitted is False
    allowed = _decision(control, hold=True, charge=True)
    assert allowed.action == "force_charge"
    assert allowed.force_charge_power_kw == 2.5


def test_unverified_flag_cannot_escape_preflight_and_restart_safety():
    args = _case()
    context = {
        **args["context"],
        "physical_house_grid_hold_authorised": True,
    }
    control = apply_happy_hour_control(args["control"], args["snapshot"], context)
    failed = replace(control, preflight_passed=26)
    assert not _decision(failed, hold=True).commands_permitted
    assert (
        _decision(replace(control, grid_available=False), hold=True).action == "release"
    )
    assert _decision(control, hold=False).reason != (
        "Verified Happy Hour household battery discharge hold"
    )


def test_alpha9168_historical_recovery_uses_sundays_rate_not_mondays_cheap_rate():
    """Retain two one-hour receipts after joined events expire at 06:00 Monday."""
    start = datetime(2026, 11, 1, 12, tzinfo=UTC)
    middle = start + timedelta(hours=1)
    end = middle + timedelta(hours=1)
    readings = [
        types.SimpleNamespace(
            timestamp=start + timedelta(minutes=i * 5),
            grid_import_kw=7.294 if i < 12 else 3.655,
        )
        for i in range(-1, 25)
    ]
    history = [
        types.SimpleNamespace(
            timestamp=start + timedelta(minutes=i),
            current_import_rate=35.8828,
            stale_fields=(),
        )
        for i in (12, 43, 72, 104)
    ]
    records = _budget.restore_completed_financial_reward_receipts(
        confirmed_windows=[
            {"start": start.isoformat(), "end": middle.isoformat()},
            {"start": middle.isoformat(), "end": end.isoformat()},
            {"start": start.isoformat(), "end": end.isoformat()},
        ],
        physical_samples=readings,
        historical_snapshots=history,
        now=start + timedelta(hours=18),
    )
    assert len(records) == 2
    assert [r["import_kwh"] for r in records] == [7.294, 3.655]
    assert round(sum(r["credit_pence"] for r in records), 3) == 392.881
    assert all(r["rate_pence"] == 35.8828 for r in records)
    assert all(r["completed"] for r in records)


def test_alpha9168_incomplete_coverage_and_mixed_historical_tariffs_fail_closed():
    """Do not invent supplier credits when historical source proof is missing."""
    start = datetime(2026, 11, 1, 12, tzinfo=UTC)
    end = start + timedelta(hours=1)
    readings = [
        types.SimpleNamespace(
            timestamp=start + timedelta(minutes=i * 5),
            grid_import_kw=7.294,
        )
        for i in range(-1, 13)
    ]
    bad_rates = [
        types.SimpleNamespace(
            timestamp=start + timedelta(minutes=i),
            current_import_rate=rate,
            stale_fields=(),
        )
        for i, rate in ((12, 35.8828), (40, 6.6))
    ]
    kwargs = dict(
        confirmed_windows=[{"start": start.isoformat(), "end": end.isoformat()}],
        physical_samples=readings,
        historical_snapshots=bad_rates,
        now=start + timedelta(hours=18),
    )
    assert _budget.restore_completed_financial_reward_receipts(**kwargs) == []
    kwargs["historical_snapshots"] = [
        types.SimpleNamespace(
            timestamp=start + timedelta(minutes=12),
            current_import_rate=35.8828,
            stale_fields=(),
        )
    ]
    assert _budget.restore_completed_financial_reward_receipts(**kwargs) == []
    kwargs["historical_snapshots"] = [
        types.SimpleNamespace(
            timestamp=start + timedelta(minutes=i),
            current_import_rate=35.8828,
            stale_fields=(),
        )
        for i in (12, 40)
    ]
    kwargs["physical_samples"] = readings[:3]
    assert _budget.restore_completed_financial_reward_receipts(**kwargs) == []


def test_native_happy_hour_automation_on_for_current_booked_reward_hour():
    """A full battery with verified grid hold is still an active free hour."""
    args = _case()
    active = _budget.verified_happy_hour_automation_active(
        booking=args["booking"],
        context=args["context"],
        now=NOW,
        physical_charge_target_kw=0.0,
        physical_house_grid_hold=True,
        power_down_active=False,
    )
    assert active
    assert _budget.verified_happy_hour_automation_active(
        booking=args["booking"],
        context=args["context"],
        now=NOW,
        physical_charge_target_kw=2.5,
        physical_house_grid_hold=False,
        power_down_active=False,
    )


@pytest.mark.parametrize(
    "change",
    [
        {"context": {"mode": "scheduled_after_recharge"}},
        {"context": {"mode": "preparation"}},
        {"context": {"happy_hour_import_authority_active": False}},
        {"context": {"current_reward_hour_ledger_complete": False}},
        {"context": {"current_reward_hour_cap_reached": True}},
        {"context": {"current_reward_hour_remaining_kwh": 0.0}},
        {"booking": {"bookings": []}},
        {"power_down_active": True},
        {"now": START - timedelta(seconds=1)},
        {"now": START + timedelta(hours=1)},
        {"physical_house_grid_hold": False, "physical_charge_target_kw": 0.0},
    ],
)
def test_native_happy_hour_automation_fails_off_without_live_authority(change):
    """No scheduled-only, exhausted, old or physically unverified On state."""
    args = _case()
    kwargs = {
        "booking": args["booking"],
        "context": dict(args["context"]),
        "now": NOW,
        "physical_charge_target_kw": 0.0,
        "physical_house_grid_hold": True,
        "power_down_active": False,
    }
    if "context" in change:
        kwargs["context"].update(change["context"])
    else:
        kwargs.update(change)
    assert not _budget.verified_happy_hour_automation_active(**kwargs)


def test_native_happy_hour_entity_is_coordinator_owned_binary_sensor():
    from pathlib import Path

    root = Path(__file__).parents[1] / "custom_components" / "kems"
    binary = (root / "binary_sensor.py").read_text(encoding="utf-8")
    coordinator = (root / "coordinator.py").read_text(encoding="utf-8")
    models = (root / "kems_core" / "models.py").read_text(encoding="utf-8")

    assert 'key="happy_hour_active"' in binary
    assert 'name="Happy Hour active"' in binary
    assert "is_on_fn=lambda data: data.happy_hour_active" in binary
    assert "happy_hour_active: bool = False" in models
    assert "happy_hour_active=verified_happy_hour_automation_active(" in coordinator


def test_physical_happy_hour_headroom_does_not_credit_unobserved_house_discharge(
    monkeypatch,
):
    """Never assume tomorrow's house use has already created battery space."""
    monkeypatch.setattr(
        _budget,
        "verified_happy_hour_physical_headroom",
        lambda *args, **kwargs: {
            "physical_soc_verified": True,
            "physical_charge_headroom_verified": True,
            "current_physical_soc_percent": 85.0,
            "physical_battery_headroom_kwh": 8.0,
        },
    )
    start = datetime(2026, 11, 8, 8, tzinfo=UTC)
    context = {
        "start": start.isoformat(),
        "end": (start + timedelta(hours=2)).isoformat(),
        "preparation_in_current_horizon": True,
        "desired_stored_charge_kwh": 13.3,
        # These are not physical observations and must not reduce the need.
        "expected_house_discharge_before_event_kwh": 12.0,
        "expected_power_down_export_before_event_kwh": 4.0,
    }
    manager = types.SimpleNamespace(
        _panel_today_records=[], _verified_happy_hour_grid_samples=[]
    )
    output = _budget.decorate_happy_hour_context(
        manager,
        {},
        context,
        now=start - timedelta(hours=2),
        config=types.SimpleNamespace(discharge_efficiency=0.95),
        power_down={},
    )
    assert output["physical_required_headroom_export_kwh"] == 5.035
    assert output["physical_headroom_future_discharge_credit_kwh"] == 0.0
    assert output["happy_hour_import_authority_active"] is False


def test_distant_happy_hour_cannot_reuse_physical_headroom_across_cheap_window(
    monkeypatch,
):
    monkeypatch.setattr(
        _budget,
        "verified_happy_hour_physical_headroom",
        lambda *args, **kwargs: {
            "physical_soc_verified": True,
            "physical_charge_headroom_verified": True,
            "current_physical_soc_percent": 85.0,
            "physical_battery_headroom_kwh": 8.0,
        },
    )
    start = datetime(2026, 11, 8, 8, tzinfo=UTC)
    result = _budget.decorate_happy_hour_context(
        types.SimpleNamespace(
            _panel_today_records=[], _verified_happy_hour_grid_samples=[]
        ),
        {},
        {
            "start": start.isoformat(),
            "end": (start + timedelta(hours=2)).isoformat(),
            "preparation_in_current_horizon": False,
            "desired_stored_charge_kwh": 13.3,
        },
        now=start - timedelta(hours=10),
        config=types.SimpleNamespace(discharge_efficiency=0.95),
        power_down={},
    )
    assert result["physical_required_headroom_export_kwh"] is None


def test_22_nov_silent_zero_pv_still_maintains_independent_house_grid_hold():
    """A PV register at 0 kW since yesterday cannot cancel a joined free hour."""
    args = _case()
    args["snapshot"] = replace(
        args["snapshot"],
        battery_soc=71.0,
        battery_power_kw=-5.312,
        house_load_kw=1.424,
        solar_power_kw=0.0,
        grid_import_kw=7.039,
        grid_export_kw=0.0,
        source_age_seconds={
            "battery_soc": 233.4,
            "battery_power_kw": 33.4,
            "house_load_kw": 8.4,
            "solar_power_kw": 51868.7,
            "grid_import_kw": 8.4,
            "grid_export_kw": 608.6,
        },
        stale_fields=(),
    )
    assert verified_live_happy_hour_house_grid_hold(**args)
    held = apply_happy_hour_control(
        args["control"],
        args["snapshot"],
        {**args["context"], "physical_house_grid_hold_authorised": True},
    )
    assert held.desired_min_soc_percent == 100.0
    assert held.desired_battery_to_home_power_kw == 0.0
    decision = _decision(held, hold=True)
    assert decision.commands_permitted
    assert decision.action == "self_use"
    assert decision.min_soc_on_grid_percent == 100.0


def test_silent_pv_fallback_requires_fresh_correlated_battery_and_grid():
    args = _case()
    baseline = {
        "house_load_kw": 8.4,
        "solar_power_kw": 51868.7,
        "battery_power_kw": 33.4,
        "grid_import_kw": 8.4,
        "grid_export_kw": 608.6,
    }
    args["snapshot"] = replace(
        args["snapshot"],
        source_age_seconds=baseline,
        solar_power_kw=0.0,
        battery_power_kw=-5.0,
        grid_import_kw=7.0,
        stale_fields=(),
    )
    assert verified_live_happy_hour_house_grid_hold(**args)

    for change in (
        {"battery_power_kw": 120.0},
        {"grid_import_kw": 120.0, "grid_export_kw": 120.0},
    ):
        stale_snapshot = replace(
            args["snapshot"],
            source_age_seconds={**baseline, **change},
        )
        assert not verified_live_happy_hour_house_grid_hold(
            **{**args, "snapshot": stale_snapshot}
        )
    assert not verified_live_happy_hour_house_grid_hold(
        **{
            **args,
            "snapshot": replace(args["snapshot"], stale_fields=("solar_power_kw",)),
        }
    )


def test_unverified_reward_forecast_leaves_normal_policy_unchanged():
    args = _case()
    args["context"].update(charge_target_kw=7.0, ev_happy_hour_allowed=True)
    assert (
        apply_happy_hour_control(args["control"], args["snapshot"], args["context"])
        is args["control"]
    )


@pytest.mark.parametrize("change", ["unconfirmed", "aggregate", "expired", "cap_guard"])
def test_all_reward_actions_share_the_independent_hour_gate(change):
    args = _case()
    if change == "unconfirmed":
        args["booking"]["bookings"][0]["booking_source"] = "local_unverified"
    elif change == "aggregate":
        args["context"]["current_reward_hour_end"] = args["context"]["end"]
    elif change == "expired":
        args["now"] = START + timedelta(hours=1)
    else:
        args["context"]["current_reward_hour_remaining_kwh"] = 0.5
    assert not verified_live_happy_hour_house_grid_hold(**args)
    assert not _budget.verified_happy_hour_automation_active(
        booking=args["booking"],
        context=args["context"],
        now=args["now"],
        physical_charge_target_kw=7.0,
        physical_house_grid_hold=True,
        power_down_active=False,
    )


def test_independent_code_less_octopus_reward_window_remains_valid():
    args = _case()
    args["booking"]["bookings"][0].pop("event_id")
    assert verified_live_happy_hour_house_grid_hold(**args)
    assert _budget.verified_happy_hour_automation_active(
        booking=args["booking"],
        context=args["context"],
        now=args["now"],
        physical_charge_target_kw=0.0,
        physical_house_grid_hold=True,
        power_down_active=False,
    )


def test_full_battery_hold_expires_at_exact_reward_hour_boundary():
    args = _case()
    end = START + timedelta(hours=1)
    args["now"] = end - timedelta(microseconds=1)
    args["snapshot"] = replace(args["snapshot"], timestamp=args["now"])
    assert verified_live_happy_hour_house_grid_hold(**args)
    args["context"]["physical_house_grid_hold_authorised"] = True
    held = apply_happy_hour_control(args["control"], args["snapshot"], args["context"])
    assert held.desired_charge_power_kw == 0.0
    assert _decision(held, hold=True).min_soc_on_grid_percent == 100.0

    # The next hour is booked, but the old hour ledger is not transferable.
    for now, expected in ((args["now"], True), (end, False)):
        assert (
            _budget.verified_happy_hour_automation_active(
                booking=args["booking"],
                context=args["context"],
                now=now,
                physical_charge_target_kw=0.0,
                physical_house_grid_hold=True,
                power_down_active=False,
            )
            is expected
        )

    args["now"] = end
    args["snapshot"] = replace(args["snapshot"], timestamp=end)
    assert not verified_live_happy_hour_house_grid_hold(**args)
    args["context"].update(
        current_reward_hour_start=end.isoformat(),
        current_reward_hour_end=(end + timedelta(hours=1)).isoformat(),
    )
    assert verified_live_happy_hour_house_grid_hold(**args)


def test_verified_reward_shadow_uses_model_soc_not_live_charge_target():
    args = _case()
    args["context"].update(
        charge_target_kw=1.0,
        physical_charge_target_kw=7.0,
        physical_battery_headroom_kwh=0.2,
    )
    model = SimulationState(
        simulated_battery_soc=50.0,
        simulated_grid_import_kwh=3.0,
        current_simulated_house_load_kw=2.0,
        current_simulated_solar_power_kw=0.0,
        current_simulated_battery_charge_power_kw=0.0,
        current_simulated_battery_to_home_power_kw=2.0,
        current_simulated_battery_export_power_kw=0.0,
    )
    config = SimulationConfig(
        battery_capacity_kwh=10.0,
        charge_efficiency=1.0,
        max_charge_kw=5.0,
        inverter_limit_kw=7.0,
        site_import_limit_kw=14.5,
    )

    def outcome(simulation, now=NOW, power_down=False):
        return _budget.verified_reward_shadow_outcome(
            simulation,
            booking=args["booking"],
            context=args["context"],
            now=now,
            config=config,
            power_down_active=power_down,
        )

    routed = outcome(model)
    assert routed.current_simulated_battery_charge_power_kw == 5.0
    assert routed.current_simulated_battery_to_home_power_kw == 0.0
    assert routed.current_simulated_battery_power_kw == -5.0
    assert routed.simulated_battery_soc == 50.0
    assert routed.simulated_grid_import_kwh == 3.0
    assert model.current_simulated_battery_to_home_power_kw == 2.0

    full = outcome(replace(model, simulated_battery_soc=100.0))
    assert full.current_simulated_battery_charge_power_kw == 0.0
    assert full.current_simulated_battery_to_home_power_kw == 0.0

    missing = outcome(replace(model, simulated_battery_soc=None))
    assert missing.current_simulated_battery_charge_power_kw is None
    assert missing.current_simulated_battery_to_home_power_kw is None
    assert outcome(model, now=START + timedelta(hours=1)) is model
    assert outcome(model, power_down=True) is model


def test_reward_hour_uses_same_coherent_native_power_and_delayed_idle_reserve():
    case = _case()
    case["context"]["charge_target_kw"] = 7.0
    snapshot = replace(
        case["snapshot"],
        battery_soc=60.0,
        battery_power_kw=-6.806,
        house_load_kw=1.211,
        grid_import_kw=8.041,
        ev_connected=False,
        ev_charging=False,
        ev_power_kw=0.0,
        ev_power_age_seconds=65.0,
        source_age_seconds={
            "battery_soc": 4.0,
            "grid_import_kw": 4.0,
            "house_load_kw": 33.0,
            "battery_power_kw": 4.0,
        },
        native_poll_evidence={
            "source": "foxess_modbus_1.16.0_KH_133",
            "completed_at": (NOW - timedelta(seconds=10)).isoformat(),
            "oldest_observation_age_seconds": 35.0,
            "values": {
                "grid_import_kw": 8.041,
                "house_load_kw": 1.211,
                "battery_power_kw": -6.806,
            },
        },
    )
    args = {
        "booking": case["booking"],
        "context": case["context"],
        "snapshot": snapshot,
        "simulation_config": SimulationConfig(battery_capacity_kwh=48.0),
        "control_config": ControlConfig(
            site_import_limit_kw=18.4,
            approved_dynamic_site_import_limit_kw=18.4,
            approved_ev_max_charge_kw=7.4,
            max_charge_kw=7.0,
            inverter_limit_kw=7.0,
        ),
        "now": NOW,
        "power_down_active": False,
        "grid_available": True,
    }
    charge = _budget.verified_live_happy_hour_charge_kw
    assert charge(**args) == 7.0
    for bad in (
        replace(snapshot, native_poll_evidence={}),
        replace(snapshot, stale_fields=("grid_import_kw",)),
        replace(snapshot, ev_power_age_seconds=91.0),
        replace(snapshot, ev_connected=True),
        replace(snapshot, ev_charging=True),
        replace(snapshot, grid_import_kw=18.5),
        replace(snapshot, saving_session_active=True),
    ):
        assert charge(**{**args, "snapshot": bad}) == 0.0
    assert charge(**{**args, "grid_available": False}) == 0.0
    assert charge(**{**args, "power_down_active": True}) == 0.0
    assert charge(**{**args, "now": START + timedelta(hours=1)}) == 0.0
    exhausted = {**case["context"], "current_reward_hour_remaining_kwh": 0.49}
    assert charge(**{**args, "context": exhausted}) == 0.0


@pytest.mark.parametrize("soc, charge_kw", [(73.0, 0.0), (73.0, 6.0), (100.0, 0.0)])
def test_alpha9305_reward_hold_survives_paid_household_floor(soc, charge_kw):
    """13 Dec 09:07: discharge guard must not deadlock the reward hold."""
    args = _case()
    snapshot = replace(
        args["snapshot"],
        battery_soc=soc,
        battery_power_kw=7.53 if soc < 100.0 and charge_kw == 0.0 else 0.0,
        house_load_kw=11.331,
        grid_import_kw=4.041 if soc < 100.0 and charge_kw == 0.0 else 11.331,
        solar_power_kw=0.0,
        ev_connected=False,
        ev_charging=False,
        ev_power_kw=0.0,
        ev_power_age_seconds=5.0,
        off_peak=False,
    )
    args["snapshot"] = snapshot
    assert verified_live_happy_hour_house_grid_hold(**args)
    context = {
        **args["context"],
        "physical_house_grid_hold_authorised": True,
        "physical_charge_target_kw": charge_kw,
    }
    reward = apply_happy_hour_control(args["control"], snapshot, context)
    final, lowered = allow_paid_agile_house_discharge_to_ten_percent(
        reward, snapshot, ev_export_safe=True, power_down_active=False
    )
    assert not lowered
    assert final == reward
    assert final.desired_min_soc_percent == 100.0
    assert final.desired_charge_power_kw == charge_kw
    decision = _decision(final, hold=True, charge=charge_kw > 0.0)
    assert decision.commands_permitted
    assert decision.action == ("force_charge" if charge_kw else "self_use")
    assert decision.min_soc_on_grid_percent == 100.0
    assert (
        resolve_live_min_soc_on_grid(
            decision,
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=10.0,
            happy_hour_house_grid_hold_authorised=True,
        )
        == 100.0
    )
    # After independent reward authority expires, ordinary paid household
    # supply retains its original 10% floor; no sticky 100% override.
    assert not verified_live_happy_hour_house_grid_hold(
        **{**args, "now": START + timedelta(hours=2)}
    )
    ordinary, lowered = allow_paid_agile_house_discharge_to_ten_percent(
        args["control"], snapshot, ev_export_safe=True, power_down_active=False
    )
    assert lowered
    assert ordinary.desired_min_soc_percent == 10.0


def test_alpha9306_restart_budget_never_creates_financial_coverage(monkeypatch):
    args = _case()
    snapshot = replace(
        args["snapshot"],
        battery_soc=71.0,
        battery_power_kw=0.975,
        house_load_kw=0.843,
        grid_import_kw=0.037,
        solar_power_kw=0.0,
        source_age_seconds={
            "house_load_kw": 10,
            "solar_power_kw": 10,
            "grid_import_kw": 10,
        },
    )
    config = SimulationConfig(
        battery_capacity_kwh=49.28,
        site_import_limit_kw=18.4,
        max_charge_kw=7.0,
        inverter_limit_kw=7.0,
    )
    control_config = ControlConfig(
        operating_mode="control",
        site_import_limit_kw=18.4,
        approved_dynamic_site_import_limit_kw=18.4,
    )
    manager = types.SimpleNamespace(
        _panel_today_records=[],
        _verified_happy_hour_grid_samples=[],
        _latest_live_happy_hour_snapshot=snapshot,
        _kems_physical_planning_context={
            "snapshot": snapshot,
            "control": control_config,
        },
    )
    monkeypatch.setattr(
        _budget,
        "verified_happy_hour_physical_headroom",
        lambda *args, **kwargs: {
            "physical_soc_verified": True,
            "physical_charge_headroom_verified": True,
            "physical_battery_headroom_kwh": 13.716,
        },
    )
    context = _budget.decorate_happy_hour_context(
        manager,
        {},
        args["context"],
        now=NOW,
        config=config,
        power_down={},
    )
    assert context["current_reward_hour_ledger_complete"] is False
    assert context["reward_hours"][0]["coverage_complete"] is False
    assert context["reward_hours"][0]["authority_duration_hours"] == 0
    assert context["current_reward_hour_import_kwh"] == 0
    assert context["current_reward_hour_control_remaining_kwh"] == 6.8
    assert context["happy_hour_import_authority_active"] is True
    assert context["battery_charge_target_kw"] == 7.0
    assert context["ev_happy_hour_allowed"] is False
    assert verified_live_happy_hour_house_grid_hold(
        **{**args, "snapshot": snapshot, "context": context}
    )
    assert (
        _budget._verified_current_reward_hour(
            args["booking"], context, NOW, power_down_active=False
        )
        is None
    )
    assert not verified_live_happy_hour_house_grid_hold(
        **{
            **args,
            "context": context,
            "snapshot": snapshot,
            "now": NOW + timedelta(seconds=1),
        }
    )
    next_hour = START + timedelta(hours=1)
    next_snapshot = replace(snapshot, timestamp=next_hour)
    manager._latest_live_happy_hour_snapshot = next_snapshot
    manager._kems_physical_planning_context["snapshot"] = next_snapshot
    second = _budget.decorate_happy_hour_context(
        manager, {}, context, now=next_hour, config=config, power_down={}
    )
    assert second["current_reward_hour_index"] == 2
    assert second["current_reward_hour_control_remaining_kwh"] == 16.0


@pytest.mark.parametrize(("minutes", "expected"), [(0, 16.0), (30, 6.8), (55, 0.0)])
def test_alpha9306_elapsed_reserve_is_independent_of_missing_samples(minutes, expected):
    now = START + timedelta(minutes=minutes)
    snapshot = replace(
        _case()["snapshot"],
        timestamp=now,
        source_age_seconds={"grid_import_kw": 10},
    )
    control = ControlConfig(
        operating_mode="control",
        site_import_limit_kw=18.4,
        approved_dynamic_site_import_limit_kw=18.4,
    )
    manager = types.SimpleNamespace(
        _kems_physical_planning_context={"snapshot": snapshot, "control": control}
    )
    config = SimulationConfig(site_import_limit_kw=18.4)
    kwargs = {
        "start": START,
        "now": now,
        "records": [],
        "observed_kwh": 0.708,
    }
    assert (
        _budget._bounded_restart_remaining_kwh(
            manager, config, **{**kwargs, "observed_kwh": 0.0}
        )
        == expected
    )
    manager._kems_physical_planning_context["snapshot"] = replace(
        snapshot, grid_import_kw=18.5
    )
    assert _budget._bounded_restart_remaining_kwh(manager, config, **kwargs) is None
    manager._kems_physical_planning_context["snapshot"] = snapshot
    manager._kems_physical_planning_context["control"] = replace(
        control, approved_dynamic_site_import_limit_kw=0.0
    )
    assert _budget._bounded_restart_remaining_kwh(manager, config, **kwargs) is None


def test_alpha9307_reserve_only_uncovered_intervals_and_sample_margin():
    now = START + timedelta(minutes=30)
    records = [
        types.SimpleNamespace(
            timestamp=START + timedelta(minutes=i), grid_import_kw=1.0
        )
        for i in range(2, 30)
        if not 10 <= i <= 14
    ]
    # 2 min leading, 6 min internal gap and 1 min trailing at 18.4 kW;
    # 21 minutes of adjacent observations at 1.5 kW.
    reserve = _budget._sampled_restart_reserve_kwh(
        records, start=START, now=now, limit=18.4
    )
    assert reserve == pytest.approx((9 * 18.4 + 21 * 1.5) / 60)
    assert reserve < 18.4 / 2
    assert _budget._sampled_restart_reserve_kwh(
        [], start=START, now=now, limit=18.4
    ) == pytest.approx(9.2)


def test_alpha9307_two_hour_lifecycle_and_bounded_recheck():
    case = _case()
    basis = "declared_site_limit_elapsed_reserve"
    context = {
        **case["context"],
        "current_reward_hour_ledger_complete": False,
        "current_reward_hour_control_budget_basis": basis,
        "current_reward_hour_control_budget_at": NOW.isoformat(),
        "current_reward_hour_control_site_limit_kw": 18.4,
        "current_reward_hour_control_remaining_kwh": 6.8,
    }

    def active(at, plan):
        return _budget.verified_happy_hour_automation_active(
            booking=case["booking"],
            context=plan,
            now=at,
            physical_charge_target_kw=7.0,
            physical_house_grid_hold=True,
            power_down_active=False,
        )

    assert active(NOW + timedelta(seconds=5), context)
    assert not active(NOW + timedelta(seconds=31), context)
    assert not active(
        NOW + timedelta(seconds=5),
        {**context, "current_reward_hour_control_remaining_kwh": 0.51},
    )
    second = START + timedelta(hours=1)
    assert not active(second, context)
    second_context = {
        **case["context"],
        "current_reward_hour_start": second.isoformat(),
        "current_reward_hour_end": (second + timedelta(hours=1)).isoformat(),
        "current_reward_hour_remaining_kwh": 16.0,
    }
    assert active(second, second_context)
    assert not active(second + timedelta(hours=1), second_context)


def test_retained_physical_tariffs_can_recover_only_complete_unmixed_hour():
    start = datetime(2026, 12, 25, 10, tzinfo=UTC)
    end = start + timedelta(hours=1)
    samples = [
        types.SimpleNamespace(
            timestamp=start + timedelta(minutes=i * 5),
            grid_import_kw=6,
            import_rate_pence=35,
        )
        for i in range(13)
    ]

    def recover(readings):
        return _budget.restore_completed_financial_reward_receipts(
            confirmed_windows=[{"start": start.isoformat(), "end": end.isoformat()}],
            physical_samples=readings,
            historical_snapshots=[],
            now=end + timedelta(hours=1),
        )

    assert recover(samples)[0]["credit_pence"] == 210
    assert not recover(samples[1:])
    samples[5].import_rate_pence = 8
    assert not recover(samples)
