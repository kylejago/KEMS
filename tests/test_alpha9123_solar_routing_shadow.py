"""Alpha9.123 economic solar routing is read-only and respects live priority."""

from __future__ import annotations

import importlib
import sys
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import pytest


def _load_solar_shadow():
    package = ModuleType("kems_solar_shadow_tests")
    package.__path__ = [str(Path(__file__).parents[1] / "custom_components" / "kems")]
    with patch.dict(sys.modules, {package.__name__: package}):
        return importlib.import_module("kems_solar_shadow_tests.solar_routing_shadow")


_shadow = _load_solar_shadow()
evaluate_solar_routing_shadow = _shadow.evaluate_solar_routing_shadow
publish_solar_routing_shadow = _shadow.publish_solar_routing_shadow

NOW = datetime(2026, 10, 22, 12, 10, tzinfo=UTC)


def _slot(at: datetime, rate: float, *, spare: float = 3.0, used: float = 0.0):
    return {
        "valid_from": at.isoformat(),
        "valid_to": (at + timedelta(minutes=30)).isoformat(),
        "rate_pence": rate,
        "physical_export_capacity_kwh": spare,
        "planned_battery_export_kwh": used,
        "label": at.strftime("%H:%M"),
    }


def _inputs(*, current_rate: float = 12.0, future_rate: float = 30.0):
    plan = {
        "available": True,
        "current_battery_export_target_kw": 0.0,
        "planning_soc_percent": 75.0,
        "protected_house_energy_kwh": 8.0,
        "selected_slots": [_slot(NOW + timedelta(hours=5), future_rate)],
    }
    rates = {
        "live_ready": True,
        "ready": False,  # daily settlement publication need not be complete
        "battery_wear_assumption_pence_per_discharged_kwh": 2.0,
        "today_slots": [_slot(NOW, current_rate)],
        "rolling_export_plan": plan,
        "current_routing_snapshot": {"solar_export_kw": 3.3},
    }
    snapshot = SimpleNamespace(
        solar_power_kw=3.5,
        house_load_kw=0.2,
        battery_power_kw=-3.3,
        grid_export_kw=0.0,
        grid_import_kw=0.0,
        battery_soc=75.0,
        cheap_period_confirmed=False,
        saving_session_active=False,
        stale_fields=(),
        ev_connected=False,
        ev_charging=False,
        source_age_seconds={
            "battery_soc": 9.1,
            "solar_power_kw": 9.1,
            "house_load_kw": 9.1,
            "battery_power_kw": 9.1,
            "grid_import_kw": 9.1,
            "grid_export_kw": 9.1,
        },
    )
    forecast = SimpleNamespace(ready=True, confidence_percent=72.0)
    future = SimpleNamespace(
        ready=True,
        predicted_day_rate_import_kwh=0.0,
        battery_retention_required=False,
    )
    config = SimpleNamespace(
        battery_capacity_kwh=56.42,
        max_charge_kw=7.0,
        export_limit_kw=7.0,
        inverter_limit_kw=7.0,
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
    )
    return {
        "now": NOW,
        "agile_state": rates,
        "snapshot": snapshot,
        "forecast": forecast,
        "forecast_plan": future,
        "config": config,
        "paid_agile_selected": True,
    }


def test_store_when_future_marginal_export_benefit_exceeds_now() -> None:
    args = _inputs()
    original = deepcopy(args["agile_state"])
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "keep_self_use"
    assert result["stored_value_pence_per_input_kwh"] > 12.0
    assert result["hardware_writes"] == "forbidden"
    assert args["agile_state"] == original


def test_feed_in_candidate_only_when_selling_now_is_worth_more() -> None:
    result = evaluate_solar_routing_shadow(
        **_inputs(current_rate=25.0, future_rate=15.0)
    )
    assert result["status"] == "feed_in_first_candidate"
    assert result["expected_advantage_pence"] > 0
    assert result["marginal_solar_kwh"] > 0
    assert result["reporting_only"] is True


def test_saturated_future_valuable_slot_must_not_count_twice() -> None:
    args = _inputs(current_rate=10.0, future_rate=40.0)
    args["agile_state"]["rolling_export_plan"]["selected_slots"][0].update(
        physical_export_capacity_kwh=3.0, planned_battery_export_kwh=3.0
    )
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "insufficient_evidence"
    assert "spare future export capacity" in result["reason"]


@pytest.mark.parametrize(
    "field,value,expected",
    [
        ("cheap_period_confirmed", True, "higher_priority"),
        ("saving_session_active", True, "higher_priority"),
        ("solar_power_kw", 0.1, "no_surplus"),
    ],
)
def test_existing_physical_priorities_override_economic_candidate(
    field: str, value: object, expected: str
) -> None:
    args = _inputs(current_rate=25.0, future_rate=12.0)
    setattr(args["snapshot"], field, value)
    assert evaluate_solar_routing_shadow(**args)["status"] == expected


def test_existing_battery_export_plan_takes_priority() -> None:
    args = _inputs(current_rate=25.0, future_rate=12.0)
    args["agile_state"]["rolling_export_plan"]["current_battery_export_target_kw"] = 2.0
    assert evaluate_solar_routing_shadow(**args)["status"] == "higher_priority"


@pytest.mark.parametrize("confidence", [None, 60.0])
def test_unconfirmed_forecast_never_proposes_feed_in(confidence) -> None:
    args = _inputs(current_rate=25.0, future_rate=12.0)
    args["forecast"].confidence_percent = confidence
    assert evaluate_solar_routing_shadow(**args)["status"] == "insufficient_evidence"


def test_battery_needed_for_expensive_import_stays_self_use() -> None:
    args = _inputs(current_rate=40.0, future_rate=10.0)
    args["forecast_plan"].predicted_day_rate_import_kwh = 1.0
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "keep_self_use"


def test_battery_full_can_propose_feed_in_without_storage_capacity() -> None:
    args = _inputs()
    args["snapshot"].battery_soc = 100.0
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "feed_in_first_candidate"
    assert result["hardware_writes"] == "forbidden"


def test_missing_live_rates_and_missing_physical_readings_are_not_authority() -> None:
    args = _inputs(current_rate=25.0, future_rate=12.0)
    args["agile_state"]["live_ready"] = False
    assert evaluate_solar_routing_shadow(**args)["status"] == "insufficient_evidence"
    args["agile_state"]["live_ready"] = True
    args["snapshot"].stale_fields = ("solar_power_kw",)
    assert evaluate_solar_routing_shadow(**args)["status"] == "insufficient_evidence"


def test_solar_export_gap_is_suppressed_while_battery_is_charging_or_discharging() -> (
    None
):
    args = _inputs()
    value = evaluate_solar_routing_shadow(**args)
    assert value["digital_twin_vs_grid_export_gap_kw"] is None
    assert value["grid_export_comparison_status"] == "not_comparable_battery_charging"
    args["snapshot"].battery_power_kw = 2.0
    value = evaluate_solar_routing_shadow(**args)
    assert value["digital_twin_vs_grid_export_gap_kw"] is None
    assert (
        value["grid_export_comparison_status"] == "not_comparable_battery_discharging"
    )
    args["snapshot"].battery_power_kw = 0.0
    value = evaluate_solar_routing_shadow(**args)
    assert value["digital_twin_vs_grid_export_gap_kw"] == 3.3
    assert value["grid_export_comparison_status"] == "comparable_total_export_only"


def test_physical_nov21_solar_surplus_is_stored_not_false_missing_export() -> None:
    args = _inputs()
    snap = args["snapshot"]
    snap.solar_power_kw = 2.637
    snap.house_load_kw = 0.833
    snap.battery_power_kw = -1.806
    snap.grid_import_kw = 0.016
    snap.grid_export_kw = 0.0
    snap.ev_connected = False
    snap.source_age_seconds = {
        name: 23.0
        for name in (
            "solar_power_kw",
            "house_load_kw",
            "battery_power_kw",
            "grid_import_kw",
            "grid_export_kw",
            "battery_soc",
        )
    }
    args["agile_state"]["current_routing_snapshot"]["solar_export_kw"] = 1.804
    value = evaluate_solar_routing_shadow(**args)
    assert value["digital_twin_vs_grid_export_gap_kw"] is None
    assert value["grid_export_comparison_status"] == "not_comparable_battery_charging"
    assert (
        value["solar_surplus_capture_evidence_status"] == "bounded_physical_inference"
    )
    assert value["estimated_solar_captured_in_battery_kw"] == 1.804
    assert value["reporting_only"] is True
    assert value["hardware_writes"] == "forbidden"


def test_stale_raw_100_soc_does_not_falsely_mark_battery_full() -> None:
    args = _inputs(current_rate=24.0, future_rate=10.0)
    args["snapshot"].battery_soc = 100.0
    args["snapshot"].source_age_seconds["battery_soc"] = 5_105.8
    args["agile_state"]["rolling_export_plan"]["planning_soc_percent"] = 96.21
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "insufficient_evidence"
    assert "too old" in result["reason"]
    assert result["physical_soc_lower_bound_percent"] == 96.21
    assert result["physical_soc_age_seconds"] == 5_105.8


def test_missing_soc_readback_timestamp_cannot_enable_new_mode() -> None:
    args = _inputs(current_rate=24.0, future_rate=10.0)
    args["snapshot"].source_age_seconds = {}
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "insufficient_evidence"


def test_publication_writes_only_separate_shadow_sensor() -> None:
    class Manager:
        def __init__(self) -> None:
            self._state = {"rolling_export_plan": {"protected": True}}
            self.published: list[tuple[str, str, dict]] = []

        def _set(self, entity_id: str, value: str, attrs: dict) -> None:
            self.published.append((entity_id, value, attrs))

    mgr = Manager()
    value = evaluate_solar_routing_shadow(**_inputs())
    publish_solar_routing_shadow(mgr, value)
    assert mgr._state["rolling_export_plan"] == {"protected": True}
    assert mgr._state["solar_routing_shadow"]["reporting_only"] is True
    assert len(mgr.published) == 1
    assert mgr.published[0][0] == "sensor.kems_solar_routing_shadow"
    assert mgr.published[0][2]["hardware_writes"] == "forbidden"


def test_already_exported_solar_is_not_a_new_feed_in_benefit() -> None:
    """PV surplus alone is not evidence that mode switching can sell more."""
    args = _inputs(current_rate=45.0, future_rate=10.0)
    args["snapshot"].battery_power_kw = 0.0
    args["snapshot"].grid_export_kw = 3.3
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "no_divertible_charge"
    assert result["divertible_solar_charge_kw"] == 0.0


def test_discharge_even_without_planned_export_is_not_solar_storage() -> None:
    args = _inputs(current_rate=45.0, future_rate=10.0)
    args["snapshot"].battery_power_kw = 1.0
    args["snapshot"].grid_export_kw = 4.3
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "no_divertible_charge"
    assert result["divertible_solar_charge_kw"] == 0.0


def test_partial_solar_charging_limits_incremental_economic_quantity() -> None:
    args = _inputs(current_rate=25.0, future_rate=15.0)
    args["snapshot"].battery_power_kw = -1.0
    args["snapshot"].grid_export_kw = 2.3
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "feed_in_first_candidate"
    assert result["divertible_solar_charge_kw"] == 1.0
    assert result["bounded_redirectable_solar_kw"] == 1.0
    assert 0 < result["marginal_solar_kwh"] <= 0.5


def test_no_inverter_headroom_does_not_offer_feed_in_candidate() -> None:
    args = _inputs(current_rate=35.0, future_rate=12.0)
    # 7.2 kW DC PV, 0.2 kW DC battery charging, 7.0kW AC.
    args["snapshot"].solar_power_kw = 7.2
    args["snapshot"].battery_power_kw = -0.2
    args["snapshot"].house_load_kw = 0.1
    args["snapshot"].grid_export_kw = 6.9
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "no_export_headroom"
    assert result["physical_inverter_headroom_kw"] == 0.0
    assert result["hardware_writes"] == "forbidden"


def test_inconsistent_grid_ct_blocks_economic_proposal() -> None:
    args = _inputs(current_rate=35.0, future_rate=12.0)
    args["snapshot"].grid_export_kw = 2.0
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "insufficient_evidence"
    assert "physically coherent" in result["reason"]
    assert abs(result["physical_ac_balance_residual_kw"]) > 0.5


def test_material_day_rate_import_blocks_feed_in_even_if_pv_charges() -> None:
    args = _inputs(current_rate=35.0, future_rate=12.0)
    args["snapshot"].grid_import_kw = 0.75
    args["snapshot"].house_load_kw = 0.95
    # PV 3.5 - 3.3 charging = 0.2 AC, so this grid import is coherent:
    # 0.2 + 0.75 grid = 0.95 house.
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "insufficient_evidence"
    assert "grid import" in result["reason"]


def test_shadow_cannot_manipulate_live_control_state_on_inconsistent_sources() -> None:
    args = _inputs(current_rate=35.0, future_rate=12.0)
    original_plan = deepcopy(args["agile_state"]["rolling_export_plan"])
    args["snapshot"].grid_export_kw = 5.0
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "insufficient_evidence"
    assert args["agile_state"]["rolling_export_plan"] == original_plan
    assert result["hardware_writes"] == "forbidden"


def _dec5_morning():
    args = _inputs(current_rate=19.61, future_rate=33.08)
    snap = args["snapshot"]
    snap.timestamp = NOW
    snap.solar_power_kw = 2.926
    snap.house_load_kw = 2.057
    snap.battery_power_kw = -0.840
    snap.grid_import_kw = 0.0
    snap.grid_export_kw = 0.038
    snap.battery_soc = 80.0
    snap.ev_connected = True
    snap.ev_charging = False
    snap.ev_power_kw = 0.0
    snap.ev_power_age_seconds = 21.6
    snap.source_age_seconds.update(battery_soc=1048.9)
    snap.native_poll_evidence = {
        "source": "foxess_modbus_1.16.0_KH_133",
        "completed_at": (NOW - timedelta(seconds=22.9)).isoformat(),
        "oldest_observation_age_seconds": 47.882,
        "values": {"battery_soc": 80.0},
    }
    return args


def test_dec5_connected_idle_surplus_and_matching_native_soc():
    args = _dec5_morning()
    result = evaluate_solar_routing_shadow(**args)
    assert result["estimated_solar_captured_in_battery_kw"] == 0.84
    assert (
        result["physical_solar_flow"]["ev_idle_basis"] == "connected_idle_fresh_power"
    )
    assert result["physical_soc_age_seconds"] == 1048.9
    assert result["effective_physical_soc_age_seconds"] == 47.882
    assert result["physical_soc_evidence_basis"] == "matching_native_poll"
    assert result["status"] == "keep_self_use"
    assert result["hardware_writes"] == "forbidden"


@pytest.mark.parametrize("change", ["old", "mismatch", "wrong_source", "future"])
def test_dec5_invalid_native_soc_does_not_remove_freshness_gate(change):
    args = _dec5_morning()
    proof = args["snapshot"].native_poll_evidence
    if change == "old":
        proof["oldest_observation_age_seconds"] = 61
    elif change == "mismatch":
        proof["values"]["battery_soc"] = 81
    elif change == "wrong_source":
        proof["source"] = "same_device_heartbeat"
    else:
        proof["completed_at"] = (NOW + timedelta(seconds=1)).isoformat()
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "insufficient_evidence"
    assert "too old" in result["reason"]


@pytest.mark.parametrize(
    "charging,power,age",
    [(True, 7.295, 10), (False, 0.0, 61), (False, 0.3, 10)],
)
def test_dec5_active_or_unverified_ev_cannot_be_a_solar_candidate(charging, power, age):
    args = _dec5_morning()
    snap = args["snapshot"]
    snap.ev_charging = charging
    snap.ev_power_kw = power
    snap.ev_power_age_seconds = age
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] in ("higher_priority", "insufficient_evidence")
    assert result["estimated_solar_captured_in_battery_kw"] is None
    assert result["hardware_writes"] == "forbidden"


def test_dec5_afternoon_scheduled_export_has_priority_over_solar():
    args = _dec5_morning()
    snap = args["snapshot"]
    snap.solar_power_kw = 0.0
    snap.house_load_kw = 1.170
    snap.battery_power_kw = 7.199
    snap.grid_export_kw = 5.798
    snap.battery_soc = 71.0
    args["agile_state"]["rolling_export_plan"][
        "current_battery_export_target_kw"
    ] = 5.512
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "higher_priority"
    assert result["reason"] == "Scheduled Force Discharge already active"
    assert result["hardware_writes"] == "forbidden"


def test_current_slot_is_not_spare_future_export_capacity():
    args = _inputs(current_rate=35.0, future_rate=10.0)
    args["agile_state"]["rolling_export_plan"]["selected_slots"] = [_slot(NOW, 40.0)]
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "insufficient_evidence"
    assert "spare future export capacity" in result["reason"]


def test_active_happy_hour_preempts_discretionary_solar_routing():
    args = _inputs(current_rate=25.0, future_rate=15.0)
    args["agile_state"]["happy_hour_plan"] = {
        "enabled": True,
        "start": (NOW - timedelta(minutes=10)).isoformat(),
        "end": (NOW + timedelta(minutes=50)).isoformat(),
        "happy_hour_import_authority_active": False,
    }
    result = evaluate_solar_routing_shadow(**args)
    assert result["status"] == "higher_priority"
    assert result["reason"] == "Happy Hour reward window"
    args["agile_state"]["happy_hour_plan"]["end"] = NOW.isoformat()
    assert evaluate_solar_routing_shadow(**args)["status"] == "feed_in_first_candidate"
