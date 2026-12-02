"""Joined reward hours must advance the independent replay, not live SOC."""

import ast
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from kems_core import SimulationConfig, Snapshot
from kems_core.reward_replay import (
    MAX_BOUNDARY_SAMPLE_SECONDS,
    REWARD_CAP_KWH,
    confirmed_reward_replay_windows,
    reward_replay_step,
    reward_windows_for_records,
)

START = datetime(2026, 11, 29, 10, tzinfo=UTC)


def _booking(start=START, **updates):
    return {
        "start": start.isoformat(),
        "end": (start + timedelta(hours=1)).isoformat(),
        "booking_source": "octopus_joined_events",
        **updates,
    }


def _step(**updates):
    return reward_replay_step(
        **{
            "battery_kwh": 0.71 * 49.28,
            "capacity_kwh": 49.28,
            "remaining_reward_kwh": REWARD_CAP_KWH,
            "hours": 0.5,
            "load_kwh": 1.0,
            "solar_kwh": 0.8,
            "charge_efficiency": 0.95,
            "max_charge_kw": 7.0,
            "inverter_limit_kw": 7.0,
            "site_import_limit_kw": 14.5,
            "ev_charging": False,
            **updates,
        }
    )


def test_exact_joined_hours_deduplicate_and_exclude_future_or_aggregate():
    now = START + timedelta(hours=2)
    second = START + timedelta(hours=1)
    windows = confirmed_reward_replay_windows(
        [
            _booking(),
            _booking(event_id="duplicated"),
            _booking(second),
            _booking(now),
            _booking(
                START - timedelta(hours=1),
                booking_source="advertised",
            ),
            _booking(
                START - timedelta(hours=3),
                end=(START - timedelta(hours=1)).isoformat(),
            ),
        ],
        now=now,
    )
    assert windows == ((START, second), (second, now))
    assert (
        confirmed_reward_replay_windows(
            [_booking(), _booking(START + timedelta(minutes=30))], now=now
        )
        == ()
    )
    assert (
        reward_windows_for_records(
            windows,
            [
                Snapshot(timestamp=START - timedelta(hours=1)),
                Snapshot(timestamp=START),
            ],
        )
        == ()
    )
    assert reward_windows_for_records(
        windows, [Snapshot(timestamp=START), Snapshot(timestamp=second)]
    ) == ((START, second),)


def test_two_hour_reward_replay_adds_charge_without_physical_soc_anchor():
    battery = 0.71 * 49.28
    stored = 0.0
    # Two distinct allowances; model SOC carries across the exact boundary.
    for _ in range(2):
        remaining = REWARD_CAP_KWH
        for _ in range(2):
            step = _step(battery_kwh=battery, remaining_reward_kwh=remaining)
            assert step is not None
            gain = step["solar_battery"] + step["grid_battery"]
            stored += gain
            battery += gain
            remaining = step["remaining_reward_kwh"]
            assert remaining >= 0
    assert stored == pytest.approx(13.3)
    assert battery / 49.28 * 100 == pytest.approx(97.987, abs=0.01)


def test_full_battery_still_supplies_house_without_grid_charging():
    step = _step(battery_kwh=49.28)
    assert step is not None
    assert step["grid_import"] == pytest.approx(0.2)
    assert step["grid_battery"] == 0
    assert step["solar_battery"] == 0


def test_model_reward_charge_respects_remaining_allowance_and_ev_cap():
    capped = _step(remaining_reward_kwh=0.7)
    assert capped is not None
    assert capped["grid_import"] == pytest.approx(0.7)
    assert capped["grid_battery"] == pytest.approx(0.475)
    assert capped["remaining_reward_kwh"] == 0
    assert _step(remaining_reward_kwh=0.0) is None
    ev = _step(load_kwh=4.0, solar_kwh=0.0, ev_charging=True)
    assert ev is not None
    assert ev["grid_battery"] == pytest.approx(2.375)
    assert ev["grid_import"] == pytest.approx(6.5)
    limit = _step(load_kwh=7.0, solar_kwh=0.0, ev_charging=True)
    assert limit is not None
    assert limit["grid_battery"] == 0
    assert limit["grid_import"] == 7.0


@pytest.mark.parametrize(
    "updates",
    [
        {"hours": 0.51},
        {"charge_efficiency": 0.0},
        {"load_kwh": float("nan")},
        {"battery_kwh": 50.0},
        {"site_import_limit_kw": 0.0},
    ],
)
def test_invalid_model_inputs_do_not_grant_reward_charge(updates):
    assert _step(**updates) is None


def _canonical_replay():
    """Run the installed day-dispatch function without importing HA."""
    source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "kems"
        / "agile_deadline_dispatch.py"
    ).read_text()
    functions = [
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
        and node.name
        in {
            "agile_day_with_deadline",
            "_effective_deadline_kw",
            "_target_percent",
            "_remaining_capacity_kwh",
        }
    ]
    namespace = {
        "SimulationConfig": SimulationConfig,
        "Snapshot": Snapshot,
        "agile": SimpleNamespace(
            AgileRate=object,
            UTC=UTC,
            timedelta=timedelta,
            _rate_at=lambda rates, t: next(
                (rate for rate in rates if rate.valid_from <= t < rate.valid_to),
                None,
            ),
            _load=lambda sample: sample.house_load_kw,
            _next_cheap=lambda t, tariff: START.replace(hour=23, minute=30),
            _best_rate=lambda *args: 0.0,
            _threshold=lambda *args: None,
            _standing=lambda records: 0.0,
            FIXED_EXPORT_PENCE=12.0,
            BATTERY_WEAR_PENCE_PER_KWH=2.0,
            MIN_COVERAGE=0.75,
        ),
        "TariffSettings": object,
        "Any": object,
        "datetime": datetime,
        "replace": replace,
        "_EPSILON": 1e-6,
        "AGILE_TARGET_SOC_PERCENT": 10.0,
        "_deadline_metrics": lambda **kwargs: {},
        "MAX_BOUNDARY_SAMPLE_SECONDS": MAX_BOUNDARY_SAMPLE_SECONDS,
        "REWARD_CAP_KWH": REWARD_CAP_KWH,
        "reward_windows_for_records": reward_windows_for_records,
        "reward_replay_step": reward_replay_step,
    }
    exec(
        compile(ast.Module(body=functions, type_ignores=[]), "<replay>", "exec"),
        namespace,
    )
    return namespace["agile_day_with_deadline"]


def _canonical_case():
    config = SimulationConfig(
        battery_capacity_kwh=49.28,
        battery_reserve_percent=10.0,
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
        max_charge_kw=7.0,
        max_discharge_kw=7.0,
        inverter_limit_kw=7.0,
        export_limit_kw=7.0,
        site_import_limit_kw=14.5,
    )
    times = [START + timedelta(minutes=30 * i) for i in range(6)]
    records = [
        Snapshot(
            timestamp=when,
            battery_soc=10.0,
            house_load_kw=2.0,
            solar_power_kw=1.6,
            current_import_rate=35.8828,
            ev_connected=False,
            ev_charging=False,
        )
        for when in times
    ]
    rates = [
        SimpleNamespace(valid_from=start, valid_to=end, value_inc_vat=20.0)
        for start, end in zip(times, times[1:], strict=False)
    ]
    manager = SimpleNamespace(
        _kems_reward_replay_windows=confirmed_reward_replay_windows(
            [_booking(), _booking(START + timedelta(hours=1))],
            now=times[-1],
        ),
        _simulation=SimpleNamespace(
            _simulated_solar_power=lambda sample, config: sample.solar_power_kw
        ),
        _floor=lambda records, index, current, config, reserve, capacity: reserve,
    )
    return manager, records, rates, config


def test_canonical_day_replay_keeps_reward_energy_in_subsequent_soc():
    manager, records, rates, config = _canonical_case()
    replay = _canonical_replay()
    summary, slots = replay(manager, records, rates, config, None, 71.0)
    assert summary["reward_replay_intervals"] == 4
    assert summary["reward_replay_stored_kwh"] == pytest.approx(13.3)
    assert summary["grid_to_battery_kwh"] == pytest.approx(13.3)
    assert summary["battery_to_home_kwh"] == pytest.approx(0.2)
    assert summary["ending_soc_percent"] == pytest.approx(97.6, abs=0.1)
    assert all(slot["battery_to_home_kwh"] == 0 for slot in slots[:4])
    assert all("joined reward hour model" in slot["actions"] for slot in slots[:4])
    assert slots[4]["battery_to_home_kwh"] == pytest.approx(0.2)
    assert slots[0]["reward_model_routing"] == {
        "house_load_kwh": 1.0,
        "solar_generation_kwh": 0.8,
        "solar_to_home_kwh": 0.8,
        "grid_to_battery_kwh": 3.325,
        "covered_seconds": 1800.0,
        "reward_seconds": 1800.0,
    }
    assert "reward_model_routing" not in slots[4]
    # Remove joined evidence; the same physical readings are NOT free import.
    manager._kems_reward_replay_windows = ()
    normal, _ = replay(manager, records, rates, config, None, 71.0)
    assert normal["reward_replay_intervals"] == 0
    assert normal["grid_to_battery_kwh"] == 0
    assert normal["ending_soc_percent"] < 71.0


def test_canonical_replay_does_not_spend_unknown_hour_allowance():
    manager, records, rates, config = _canonical_case()
    records[0] = replace(records[0], stale_fields=("house_load_kw",))
    summary, slots = _canonical_replay()(manager, records, rates, config, None, 71.0)
    assert summary["reward_replay_intervals"] == 2
    assert "joined reward hour model" not in slots[1]["actions"]
    assert "joined reward hour model" in slots[2]["actions"]


def test_model_refund_preview_is_complete_separate_and_never_double_counts_ev():
    manager, records, rates, config = _canonical_case()
    replay = _canonical_replay()
    summary, _ = replay(manager, records, rates, config, None, 71.0)
    assert summary["reward_model_refund_preview_hours"] == 2
    assert summary["reward_model_refund_unresolved_hours"] == 0
    assert summary["reward_model_refund_preview_pence"] == pytest.approx(531.07)
    assert summary["reward_model_net_cost_preview_pence"] == pytest.approx(
        summary["energy_net_cost_pence"] - summary["reward_model_refund_preview_pence"],
        abs=0.011,
    )
    # The gross accounting remains unchanged by a preview.
    assert summary["import_cost_pence"] == pytest.approx(531.07)

    records[0] = replace(records[0], ev_connected=True, ev_charging=True)
    overlap, _ = replay(manager, records, rates, config, None, 71.0)
    assert overlap["reward_model_refund_preview_hours"] == 1
    assert overlap["reward_model_refund_unresolved_hours"] == 1
    assert overlap["reward_model_refund_preview_pence"] == pytest.approx(265.53)

    records[2] = replace(records[2], ev_connected=None, ev_charging=None)
    unknown, _ = replay(manager, records, rates, config, None, 71.0)
    assert unknown["reward_model_refund_preview_hours"] == 0
    assert unknown["reward_model_refund_unresolved_hours"] == 2
    assert unknown["reward_model_refund_preview_pence"] == 0


def test_legacy_shadow_settlement_cannot_debit_canonical_reward_model():
    source = (
        Path(__file__).parents[1]
        / "custom_components"
        / "kems"
        / "agile_current_day_settlement.py"
    ).read_text()
    functions = [
        node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)
    ]
    namespace = {
        "datetime": datetime,
        "Any": object,
        "_EPSILON": 1e-9,
        "FIXED_EXPORT_BENCHMARK_PENCE": 12.0,
        "DEFAULT_BATTERY_WEAR_PENCE_PER_KWH": 2.0,
        "SETTLEMENT_SOURCE": "settled",
        "REPLAY_SOURCE": "replay",
    }
    exec(
        compile(ast.Module(body=functions, type_ignores=[]), "<settlement>", "exec"),
        namespace,
    )
    slots = []
    settlements = []
    for i in range(2):
        start = START + timedelta(minutes=30 * i)
        end = start + timedelta(minutes=30)
        slot = {
            "valid_from": start.isoformat(),
            "local_from": start.isoformat(),
            "valid_to": end.isoformat(),
            "grid_export_kwh": i * 0.5,
            "solar_export_kwh": 0.0,
            "battery_export_kwh": i * 0.5,
            "rate_pence": 20.0,
        }
        if i == 0:
            slot["reward_model_routing"] = {"reward_seconds": 1800.0}
        slots.append(slot)
        settlements.append(
            {
                "slot": start.isoformat(),
                "basis": "digital_twin",
                "samples": 10,
                "outcome": {"battery_export_kw": 4.0 if i == 0 else 2.0},
            }
        )
    agile = {
        "ready": True,
        "ending_soc_percent": 80.0,
        "battery_to_home_kwh": 0.0,
        "import_cost_pence": 100.0,
        "export_income_pence": 0.0,
        "energy_net_cost_pence": 110.0,
        "reward_model_refund_preview_pence": 50.0,
    }
    state = {
        "today_slots": slots,
        "periods": {"today": {"agile_smart_export": agile}},
    }
    result = namespace["reconcile_current_day_settlements"](
        state,
        settlements,
        START + timedelta(hours=1),
        battery_capacity_kwh=10.0,
        discharge_efficiency=1.0,
    )
    assert result["reward_model_slots_preserved"] == 1
    assert result["settled_slots_applied"] == 1
    assert slots[0]["battery_export_kwh"] == 0.0
    assert slots[1]["battery_export_kwh"] == 1.0
    assert agile["ending_soc_percent"] == 75.0
    assert agile["reward_model_net_cost_preview_pence"] == 40.0


def test_reward_window_selection_preserves_unsorted_and_exact_boundaries():
    end = START + timedelta(hours=1)
    next_end = end + timedelta(hours=1)
    windows = ((START, end), (end, next_end))
    records = [
        Snapshot(timestamp=end),
        Snapshot(timestamp=START + timedelta(minutes=30)),
        Snapshot(timestamp=START),
    ]
    assert reward_windows_for_records(windows, records) == ((START, end),)
    assert reward_windows_for_records(windows, records[:1]) == ()
    records.append(Snapshot(timestamp=end + timedelta(seconds=1)))
    assert reward_windows_for_records(windows, records) == windows
