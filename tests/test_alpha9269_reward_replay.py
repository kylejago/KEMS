"""Joined reward hours must advance the independent replay, not live SOC."""

from datetime import UTC, datetime, timedelta

import pytest
from kems_core import Snapshot
from kems_core.reward_replay import (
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
    assert confirmed_reward_replay_windows(
        [_booking(), _booking(START + timedelta(minutes=30))], now=now
    ) == ()
    assert reward_windows_for_records(
        windows,
        [
            Snapshot(timestamp=START - timedelta(hours=1)),
            Snapshot(timestamp=START),
        ],
    ) == ()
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
