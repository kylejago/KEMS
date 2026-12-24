"""Christmas Day 2026 split reward scheduling and independent confirmations."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from custom_components.kems import happy_hour_auto as auto
from custom_components.kems import happy_hour_auto_join as hh

DAY = datetime(2026, 12, 25, tzinfo=UTC)
HOUR = timedelta(hours=1)
CONFIG = NS(
    battery_capacity_kwh=17,
    battery_reserve_percent=15,
    max_charge_kw=7,
    max_discharge_kw=10,
    export_limit_kw=7,
    charge_efficiency=1,
    discharge_efficiency=1,
    export_rate_pence=5,
)


def event(i):
    return dict(
        start=(DAY + i * HOUR).isoformat(), end=(DAY + (i + 1) * HOUR).isoformat(), id=i
    )


def test_manual_blocks_and_boundary():
    events = [
        auto._event_dict(event(i), source="test", source_entity=None)
        for i in (8, 9, 16, 17)
    ]
    for now, expected in ((7, 8), (9, 8), (10, 16), (17, 16)):
        chosen, _ = auto._select_candidate(events, DAY + now * HOUR)
        assert chosen["start"] == DAY + expected * HOUR
        assert chosen["end"] == DAY + (expected + 2) * HOUR
    assert (
        auto._event_dict(
            dict(event(9), event_type="TURN_UP"), source="test", source_entity=None
        )
        is None
    )
    assert hh._reward_limit(DAY.date()) == 4
    assert hh._reward_limit((DAY - 24 * HOUR).date()) == 0
    assert hh._reward_limit((DAY + 24 * HOUR).date()) == 2
    assert hh._weekend_start(DAY.date()) != hh._weekend_start(
        (DAY - 6 * 24 * HOUR).date()
    )


def test_split_and_token_limits():
    items = [
        hh._normalise_candidate(
            dict(event(i), code=str(i), token_cost=2), source="test"
        )
        for i in (8, 9, 10, 11, 16, 17)
    ]
    rates = [
        hh.RateSlot(DAY + i * HOUR, DAY + (i + 1) * HOUR, 30 if i in (14, 15) else 5)
        for i in range(24)
    ]
    state = {}

    def choose(tokens, windows=()):
        return hh._christmas_choices(
            items,
            windows,
            tokens,
            CONFIG,
            rates,
            hh.EXPORT_TARIFF_TYPE_AGILE,
            {},
            NS(),
            state,
        )

    assert choose(8) == ["8", "9", "16", "17"]
    assert [w["pre_export_kwh"] for w in state["christmas_forecast_blocks"]] == [14, 14]
    assert len(choose(7)) == 3
    assert not choose(1)
    assert choose(
        8, [dict(start=DAY + 8 * HOUR, end=DAY + 10 * HOUR, event_codes=["a", "b"])]
    ) == ["16", "17"]
    items[:] = [
        hh._normalise_candidate(
            dict(event(10), code="X", token_cost=cost), source="test"
        )
        for cost in (None, 1, 3)
    ]
    assert not choose(8)


def test_four_joins_wait_for_independent_evidence(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (DAY - 5 * HOUR).astimezone(tz or UTC)

    monkeypatch.setattr(hh, "datetime", Clock)
    attrs = {
        "available_events": [
            dict(event(i), code=str(i), token_cost=2) for i in (8, 9, 16, 17, 18)
        ],
        "events": [],
    }
    source = NS(
        entity_id="event.octopus_energy_test_octoplus_power_up_events", attributes=attrs
    )
    service = AsyncMock(return_value={"success": True})
    hass = NS(
        states=NS(async_all=lambda: [source]),
        data={},
        services=NS(async_call=service, has_service=lambda *_: True),
    )
    monkeypatch.setattr(
        hh,
        "_octopus_token_evidence",
        lambda *_: (8 - 2 * len(attrs["events"]), "test", None),
    )
    monkeypatch.setattr(hh, "discover_octopus_rates", lambda *_: ([], []))
    monkeypatch.setattr(hh, "day_rate_coverage", lambda *_: 1.0)
    control = NS(
        operating_mode="control",
        control_enabled=True,
        commissioned=True,
        emergency_stop=False,
    )
    c = hh.HappyHourAutoJoinController.__new__(hh.HappyHourAutoJoinController)
    c.hass = hass
    c.entry = NS(
        options={"happy_hour_auto_join_enabled": True, "battery_installed": True}
    )
    c.coordinator = NS(
        hass=hass,
        entry=c.entry,
        settings=NS(control=control, simulation=CONFIG),
        agile_smart_export_state={},
    )
    c._persisted = {}
    c.async_load = AsyncMock()
    c._async_save = AsyncMock()
    data = NS(snapshot=NS(battery_soc=90))
    for n in range(4):
        asyncio.run(c.async_update(data))
        asyncio.run(c.async_update(data))
        assert service.call_count == n + 1
        assert c.state["christmas_confirmed_hours"] == n
        assert c.state["status"] == "awaiting_octopus_joined_event_confirmation"
        attrs["events"].append(event(int(service.call_args.args[2]["event_code"])))
    asyncio.run(c.async_update(data))
    assert service.call_count == 4
    assert c.state["christmas_confirmed_hours"] == 4
    assert c.state["booking_limit_reached"]
    assert len(hh.independently_confirmed_reward_hours(c.state)) == 4
