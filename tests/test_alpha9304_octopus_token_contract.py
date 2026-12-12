"""Versioned provider-contract fixtures; no Octopus account writes."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from custom_components.kems import happy_hour_auto_join as hh

NOW = datetime(2026, 12, 12, 18, tzinfo=UTC)
START = NOW + timedelta(hours=18)
PREFIX = "octopus_energy_a_test"
EVENT = f"event.{PREFIX}_octoplus_power_up_events"
TOKEN = f"sensor.{PREFIX}_octoplus_weekend_happy_hour_tokens"
LEGACY = f"sensor.{PREFIX}_octoplus_weekend_happy_hours"


def _fixture(balance=5, costs=(2, 3, 7), public=True, legacy=False):
    rows = [
        {
            "code": f"E{i}",
            "start": START + timedelta(hours=i),
            "end": START + timedelta(hours=i + 1),
            "availability": "AVAILABLE",
            "token_cost": cost,
        }
        for i, cost in enumerate(costs)
    ]
    states = [SimpleNamespace(entity_id=EVENT, attributes={"available_events": rows})]
    if public:
        states.append(SimpleNamespace(entity_id=TOKEN, state=str(balance)))
    if legacy:
        states.append(
            SimpleNamespace(
                entity_id=LEGACY,
                state=str(balance // 2),
                attributes={"token_balance": balance},
            )
        )
    data = SimpleNamespace(token_balance=balance, last_error=None)
    hass = SimpleNamespace(
        states=SimpleNamespace(async_all=lambda: states),
        data={
            "octopus_energy": {
                "A-TEST": {"POWER_UP_DOWN_COORDINATOR": SimpleNamespace(data=data)}
            }
        },
    )
    return hass, states, data


def _discover(hass):
    return hh.discover_available_happy_hours(hass, now=NOW)


def _choose(candidates, budget, values=None, **kwargs):
    return hh.select_reward_booking_codes(
        candidates=candidates,
        booked_codes=set(),
        booked_windows=[],
        scored={
            item.code: SimpleNamespace(net_benefit_pence=value)
            for item, value in zip(candidates, values or (), strict=False)
        },
        target_count=2,
        token_budget=budget,
        **kwargs,
    )


@pytest.mark.parametrize(
    ("public", "legacy", "expected"),
    [
        (True, True, "public_token_sensor"),
        (False, True, "deprecated_sensor_token_attribute"),
        (False, False, "coordinator_token_balance"),
    ],
)
def test_modern_balance_and_per_event_costs(public, legacy, expected):
    hass, _, _ = _fixture(public=public, legacy=legacy)
    candidates, audit = _discover(hass)
    assert audit["weekend_happy_hours_tokens"] == 5
    assert audit["token_balance_source"] == expected
    assert [item.token_cost for item in candidates] == [2, 3, 7]
    assert _choose(candidates, 5, [10, 20, 100]) == ["E0", "E1"]
    assert _choose(candidates, 3, [10, 20, 100]) == ["E1"]


@pytest.mark.parametrize("invalid", [None, 0, -1, True, 1.5, "unknown"])
def test_unknown_or_invalid_token_price_never_becomes_free(invalid):
    hass, _, _ = _fixture(costs=(invalid, 2))
    candidates, _ = _discover(hass)
    assert candidates[0].token_cost is None
    assert _choose(candidates, 2, [1000, 1]) == ["E1"]
    assert _choose(candidates, 1) == []


def test_conflicting_and_unavailable_modern_balances_fail_closed():
    hass, states, data = _fixture(legacy=True)
    states[1].state = "4"
    assert _discover(hass)[1]["weekend_happy_hours_tokens"] is None
    states[1].state = "unavailable"
    assert _discover(hass)[1]["weekend_happy_hours_tokens"] is None
    states[1].state = "5"
    data.last_error = RuntimeError("cached provider data")
    assert _discover(hass)[1]["weekend_happy_hours_tokens"] is None


def test_balance_and_events_cannot_be_borrowed_from_another_account():
    hass, states, data = _fixture()
    states[1].entity_id = TOKEN.replace("a_test", "a_other")
    hass.data["octopus_energy"]["A-OTHER"] = hass.data["octopus_energy"].pop(
        "A-TEST"
    )
    assert _discover(hass)[1]["weekend_happy_hours_tokens"] is None
    assert data.token_balance == 5


def test_pair_reoptimises_for_value_per_token_not_stale_preference():
    hass, _, _ = _fixture(balance=8, costs=(2, 2, 6))
    candidates, _ = _discover(hass)
    assert _choose(
        candidates, 8, [100, 100, 150], preferred_codes=["E2", "E1"]
    ) == ["E0", "E1"]
    assert _choose(candidates, 2, [100, 110, 150]) == ["E1"]


def test_overlapping_candidates_and_aggregate_windows_cannot_spend_two_rewards():
    hass, states, _ = _fixture(costs=(2, 2, 2))
    rows = states[0].attributes["available_events"]
    rows[1]["start"] = rows[0]["start"] + timedelta(minutes=30)
    rows[1]["end"] = rows[1]["start"] + timedelta(hours=1)
    rows[2]["end"] = rows[2]["start"] + timedelta(hours=2)
    candidates, _ = _discover(hass)
    assert _choose(candidates, 5, [50, 40, 1000]) == ["E0"]


def test_new_sensor_can_be_used_without_private_provider_data():
    hass, _, _ = _fixture()
    hass.data = {}
    assert _discover(hass)[1]["token_balance_source"] == "public_token_sensor"
    assert _discover(hass)[1]["weekend_happy_hours_tokens"] == 5
