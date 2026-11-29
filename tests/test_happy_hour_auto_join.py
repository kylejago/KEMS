"""Alpha9.40 Weekend Happy Hour recommendation/auto-join contracts."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

import custom_components.kems.happy_hour_auto_join as happy_join
from custom_components.kems.happy_hour_auto_join import (
    HappyHourCandidate,
    RateSlot,
    _booking_soc,
    _simulation_soc,
    auto_join_control_gate,
    booked_happy_hour_matches_plan,
    choose_best_candidate,
    confirmed_booking_windows,
    day_rate_coverage,
    score_candidate,
    select_reward_booking_codes,
)
from custom_components.kems.happy_hour_budget import verified_live_happy_hour_charge_kw
from custom_components.kems.product_types import (
    EXPORT_TARIFF_TYPE_AGILE,
    EXPORT_TARIFF_TYPE_NONE,
)

_LONDON = ZoneInfo("Europe/London")


def _half_hour_rates(
    target_day: date,
    value,
) -> list[RateSlot]:
    local_start = datetime(
        target_day.year,
        target_day.month,
        target_day.day,
        tzinfo=_LONDON,
    )
    next_day = target_day + timedelta(days=1)
    local_end = datetime(
        next_day.year,
        next_day.month,
        next_day.day,
        tzinfo=_LONDON,
    )
    cursor = local_start.astimezone(UTC)
    end = local_end.astimezone(UTC)
    output = []
    while cursor < end:
        slot_start = cursor
        slot_end = min(slot_start + timedelta(minutes=30), end)
        slot_value = value(slot_start) if callable(value) else value
        output.append(RateSlot(slot_start, slot_end, float(slot_value)))
        cursor = slot_end
    return output


def _candidate(hour: int, code: str) -> HappyHourCandidate:
    start = datetime(2026, 9, 19, hour, tzinfo=UTC)
    return HappyHourCandidate(
        code=code,
        start=start,
        end=start + timedelta(hours=1),
        availability="available",
        source="test",
        source_entity="event.octopus_energy_test_octoplus_power_up_events",
    )


def _score(
    candidate: HappyHourCandidate,
    *,
    now: datetime,
    imports: list[RateSlot],
    exports: list[RateSlot],
    export_type: str,
    soc: float = 95.0,
    max_discharge_kw: float = 7.0,
    solar_kwh: float = 12.0,
):
    result = score_candidate(
        candidate,
        now=now,
        import_rates=imports,
        export_rates=exports,
        export_tariff_type=export_type,
        fixed_export_rate_pence=12.0,
        current_soc_percent=soc,
        battery_capacity_kwh=56.42,
        battery_reserve_percent=15.0,
        max_charge_kw=7.0,
        max_discharge_kw=max_discharge_kw,
        export_limit_kw=7.0,
        charge_efficiency=0.95,
        discharge_efficiency=0.95,
        expected_house_tomorrow_kwh=12.0,
        expected_solar_tomorrow_kwh=solar_kwh,
    )
    assert result is not None
    return result


def test_auto_join_requires_control_and_every_independent_gate() -> None:
    allowed, reasons = auto_join_control_gate(
        operating_mode="simulate",
        auto_join_enabled=True,
        control_enabled=True,
        commissioned=True,
        emergency_stop=False,
        battery_installed=True,
    )
    assert allowed is False
    assert reasons == ("operating_mode_not_control",)

    allowed, reasons = auto_join_control_gate(
        operating_mode="control",
        auto_join_enabled=False,
        control_enabled=True,
        commissioned=True,
        emergency_stop=False,
        battery_installed=True,
    )
    assert allowed is False
    assert reasons == ("auto_join_switch_off",)

    allowed, reasons = auto_join_control_gate(
        operating_mode="control",
        auto_join_enabled=True,
        control_enabled=True,
        commissioned=True,
        emergency_stop=False,
        battery_installed=True,
    )
    assert allowed is True
    assert reasons == ()


def test_no_paid_export_never_creates_headroom_by_deliberate_export() -> None:
    target_day = date(2026, 9, 19)
    imports = _half_hour_rates(target_day, 30.0)
    score = _score(
        _candidate(14, "NO-EXPORT"),
        now=datetime(2026, 9, 18, 18, tzinfo=UTC),
        imports=imports,
        exports=[],
        export_type=EXPORT_TARIFF_TYPE_NONE,
        soc=99.0,
    )
    assert score.planned_pre_event_export_kwh == 0.0
    assert score.expected_battery_free_import_kwh < 7.0


def test_lower_export_cost_wins_when_other_economics_are_equal() -> None:
    target_day = date(2026, 9, 19)
    imports = _half_hour_rates(target_day, 30.0)

    def export_value(moment: datetime) -> float:
        if 12 <= moment.hour < 13:
            return 1.0
        if 14 <= moment.hour < 15:
            return 9.0
        return 10.0

    exports = _half_hour_rates(target_day, export_value)
    now = datetime(2026, 9, 19, 0, tzinfo=UTC)
    low_export = _score(
        _candidate(12, "LOW"),
        now=now,
        imports=imports,
        exports=exports,
        export_type=EXPORT_TARIFF_TYPE_AGILE,
        soc=20.0,
    )
    high_export = _score(
        _candidate(14, "HIGH"),
        now=now,
        imports=imports,
        exports=exports,
        export_type=EXPORT_TARIFF_TYPE_AGILE,
        soc=20.0,
    )
    winner = choose_best_candidate([high_export, low_export])
    assert winner is not None
    assert winner.candidate.code == "LOW"
    assert low_export.event_export_rate_pence < high_export.event_export_rate_pence


def test_total_value_can_beat_the_lowest_export_price_heuristic() -> None:
    target_day = date(2026, 9, 19)

    def import_value(moment: datetime) -> float:
        # Expensive evening energy makes a late free refill particularly useful.
        return 60.0 if moment.hour >= 20 else 20.0

    def export_value(moment: datetime) -> float:
        if 8 <= moment.hour < 9:
            return 1.0
        if 18 <= moment.hour < 19:
            return 5.0
        return 20.0

    imports = _half_hour_rates(target_day, import_value)
    exports = _half_hour_rates(target_day, export_value)
    now = datetime(2026, 9, 19, 6, tzinfo=UTC)
    early = _score(
        _candidate(8, "EARLY-CHEAP-EXPORT"),
        now=now,
        imports=imports,
        exports=exports,
        export_type=EXPORT_TARIFF_TYPE_AGILE,
        soc=99.0,
        max_discharge_kw=0.25,
        solar_kwh=0.0,
    )
    late = _score(
        _candidate(18, "LATE-BETTER-TOTAL"),
        now=now,
        imports=imports,
        exports=exports,
        export_type=EXPORT_TARIFF_TYPE_AGILE,
        soc=99.0,
        max_discharge_kw=0.25,
        solar_kwh=0.0,
    )
    winner = choose_best_candidate([early, late])
    assert winner is not None
    assert early.event_export_rate_pence < late.event_export_rate_pence
    assert late.net_benefit_pence > early.net_benefit_pence
    assert winner.candidate.code == "LATE-BETTER-TOTAL"


def test_day_coverage_requires_most_of_the_happy_hour_day() -> None:
    target_day = date(2026, 9, 19)
    rates = _half_hour_rates(target_day, 25.0)
    assert day_rate_coverage(rates, target_day) == pytest.approx(1.0)
    assert day_rate_coverage(rates[:-4], target_day) >= 0.90
    assert day_rate_coverage(rates[:-5], target_day) < 0.90


def test_auto_join_never_invents_missing_battery_soc() -> None:
    def candidate(value: object) -> SimpleNamespace:
        return SimpleNamespace(simulation=SimpleNamespace(simulated_battery_soc=value))

    assert _simulation_soc(SimpleNamespace()) is None
    assert _simulation_soc(SimpleNamespace(simulation=None)) is None
    for value in (None, float("nan"), float("inf"), -1, 101):
        assert _simulation_soc(candidate(value)) is None
    assert _simulation_soc(candidate(80)) == 80.0
    assert _simulation_soc(candidate(0)) == 0.0


@pytest.mark.parametrize(
    "override",
    [
        {"joined_event_active": False},
        {"reward_ledger_complete": False},
        {"remaining_reward_kwh": 0.0},
        {"remaining_reward_kwh": 16.01},
        {"remaining_reward_kwh": float("nan")},
        {"battery_headroom_kwh": None},
        {"battery_headroom_kwh": 0.0},
        {"charge_target_kw": 0.0},
        {"charge_target_kw": float("inf")},
        {"power_down_active": True},
        {"grid_available": False},
        {"emergency_stop": True},
    ],
)
def test_happy_hour_charge_authority_fail_closed(override) -> None:
    from kems_core.control_write_authority import (
        assess_happy_hour_charge_authority,
    )

    evidence = {
        "joined_event_active": True,
        "reward_ledger_complete": True,
        "remaining_reward_kwh": 10.0,
        "battery_headroom_kwh": 20.0,
        "charge_target_kw": 5.0,
        "power_down_active": False,
        "grid_available": True,
        "emergency_stop": False,
    }
    assert assess_happy_hour_charge_authority(**evidence)
    evidence.update(override)
    assert not assess_happy_hour_charge_authority(**evidence)


def test_live_happy_hour_booking_requires_measured_soc() -> None:
    data = SimpleNamespace(
        simulation=SimpleNamespace(simulated_battery_soc=95),
        snapshot=SimpleNamespace(battery_soc=20),
    )
    assert _booking_soc(data, operating_mode="control") == 20.0
    assert _booking_soc(data, operating_mode="simulate") == 95.0
    data.snapshot.battery_soc = None
    assert _booking_soc(data, operating_mode="control") is None
    data.snapshot.battery_soc = 101
    assert _booking_soc(data, operating_mode="control") is None


def test_happy_hour_live_booking_must_match_active_event() -> None:
    start = datetime(2026, 10, 17, 12, 0, tzinfo=UTC)
    end = start + timedelta(hours=1)
    booking = {
        "status": "booked",
        "booked_event_code": "TEST-BOOKING",
        "booked_start": start.isoformat(),
        "booked_end": end.isoformat(),
    }
    plan = {"start": start.isoformat(), "end": end.isoformat()}
    assert booked_happy_hour_matches_plan(booking, plan, start)
    assert not booked_happy_hour_matches_plan(booking, plan, end)
    assert not booked_happy_hour_matches_plan(
        booking, plan, start - timedelta(seconds=1)
    )
    assert not booked_happy_hour_matches_plan(
        booking,
        {"start": start.isoformat(), "end": (end + timedelta(hours=1)).isoformat()},
        start,
    )
    assert not booked_happy_hour_matches_plan(
        {**booking, "status": "recommended"}, plan, start
    )
    assert not booked_happy_hour_matches_plan(
        {**booking, "booked_event_code": None}, plan, start
    )


def test_alpha9102_physical_happy_hour_charge_requires_all_live_evidence() -> None:
    now = datetime(2026, 10, 17, 12, 15, tzinfo=UTC)
    start = now - timedelta(minutes=15)
    end = now + timedelta(minutes=45)
    booking = {
        "status": "booked",
        "booked_event_code": "MATCH",
        "booked_start": start.isoformat(),
        "booked_end": end.isoformat(),
        "bookings": [
            {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "event_id": "MATCH",
                "booking_source": "octopus_joined_events",
            }
        ],
    }
    context = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "mode": "charging",
        "happy_hour_import_authority_active": True,
        "current_reward_hour_ledger_complete": True,
        "current_reward_hour_start": start.isoformat(),
        "current_reward_hour_end": end.isoformat(),
        "current_reward_hour_remaining_kwh": 12.0,
        "charge_target_kw": 8.0,
    }
    snapshot = SimpleNamespace(
        battery_soc=50.0,
        source_age_seconds={"battery_soc": 10.0, "house_load_kw": 10.0},
        ev_power_age_seconds=10.0,
        ev_connected=False,
        stale_fields=(),
        house_load_kw=1.0,
        ev_power_kw=0.0,
        grid_import_kw=0.0,
        saving_session_active=False,
    )
    sim = SimpleNamespace(battery_capacity_kwh=56.42)
    ctrl = SimpleNamespace(
        max_charge_kw=10.0,
        inverter_limit_kw=10.0,
        site_import_limit_kw=14.5,
        emergency_stop=False,
    )

    def target(
        *,
        booking_value=None,
        context_value=None,
        snapshot_value=None,
        config_value=None,
        power_down=False,
        grid=True,
    ):
        return verified_live_happy_hour_charge_kw(
            booking=booking if booking_value is None else booking_value,
            context=context if context_value is None else context_value,
            snapshot=snapshot if snapshot_value is None else snapshot_value,
            simulation_config=sim,
            control_config=ctrl if config_value is None else config_value,
            now=now,
            power_down_active=power_down,
            grid_available=grid,
        )

    assert target() == 10.0
    assert target(booking_value={**booking, "status": "recommended"}) == 0.0
    # A legacy local reservation cannot establish the current joined hour.
    assert target(booking_value={**booking, "bookings": []}) == 0.0
    assert target(context_value={**context, "mode": "preparation"}) == 0.0
    assert target(context_value={**context, "charge_target_kw": 2.0}) == 10.0
    assert target(context_value={**context, "charge_target_kw": 0}) == 0.0
    exhausted = {**context, "current_reward_hour_remaining_kwh": 0.1}
    assert target(context_value=exhausted) == 0.0
    no_soc = SimpleNamespace(**{**vars(snapshot), "battery_soc": None})
    old_soc = SimpleNamespace(
        **{**vars(snapshot), "source_age_seconds": {"battery_soc": 400}}
    )
    low_site = SimpleNamespace(**{**vars(ctrl), "site_import_limit_kw": 0.5})
    assert target(snapshot_value=no_soc) == 0.0
    assert target(snapshot_value=old_soc) == 0.0
    old_ev = SimpleNamespace(**{**vars(snapshot), "ev_power_age_seconds": 120.0})
    assert target(snapshot_value=old_ev) == 0.0
    assert target(config_value=low_site) == 0.0
    assert target(power_down=True) == 0.0
    assert target(grid=False) == 0.0


def test_alpha9108_picks_two_adjacent_rewards_from_four_available() -> None:
    candidates = [_candidate(h, f"EVENT-{h}") for h in (11, 12, 13, 14)]
    choices = select_reward_booking_codes(
        candidates=candidates,
        booked_codes=set(),
        booked_windows=[],
        scored={},
        target_count=2,
    )
    assert len(choices) == 2
    by_code = {item.code: item for item in candidates}
    assert by_code[choices[0]].end == by_code[choices[1]].start


def test_alpha9108_second_booking_preserves_selected_pair() -> None:
    candidates = [_candidate(h, f"EVENT-{h}") for h in (11, 12, 13, 14)]
    first = candidates[1]
    choices = select_reward_booking_codes(
        candidates=candidates,
        booked_codes={first.code},
        booked_windows=[
            {
                "start": first.start,
                "end": first.end,
                "event_codes": [first.code],
            }
        ],
        scored={},
        target_count=2,
        preferred_codes=[candidates[2].code],
    )
    assert choices == [candidates[2].code]


def test_alpha9108_two_bookings_merge_and_authorise_full_two_hours() -> None:
    first = _candidate(11, "CODE-A")
    second = _candidate(12, "CODE-B")
    state = {
        "status": "booked",
        "bookings": [
            {
                "event_code": first.code,
                "start": first.start.isoformat(),
                "end": first.end.isoformat(),
            },
            {
                "event_code": second.code,
                "start": second.start.isoformat(),
                "end": second.end.isoformat(),
            },
        ],
    }
    windows = confirmed_booking_windows(state)
    assert len(windows) == 1
    assert windows[0]["event_codes"] == [first.code, second.code]
    context = {
        "start": first.start.isoformat(),
        "end": second.end.isoformat(),
    }
    assert booked_happy_hour_matches_plan(
        state, context, first.start + timedelta(minutes=15)
    )
    assert booked_happy_hour_matches_plan(
        state, context, second.start + timedelta(minutes=15)
    )
    assert not booked_happy_hour_matches_plan(state, context, second.end)


def test_alpha9108_nonadjacent_bookings_are_distinct_dispatch_windows() -> None:
    first = _candidate(11, "CODE-A")
    second = _candidate(13, "CODE-B")
    state = {
        "status": "booked",
        "bookings": [
            {
                "event_code": first.code,
                "start": first.start.isoformat(),
                "end": first.end.isoformat(),
            },
            {
                "event_code": second.code,
                "start": second.start.isoformat(),
                "end": second.end.isoformat(),
            },
        ],
    }
    assert len(confirmed_booking_windows(state)) == 2
    assert not booked_happy_hour_matches_plan(
        state,
        {"start": first.start.isoformat(), "end": second.end.isoformat()},
        first.start,
    )
    assert booked_happy_hour_matches_plan(
        state,
        {"start": second.start.isoformat(), "end": second.end.isoformat()},
        second.start,
    )


def test_alpha9108_one_reward_cannot_book_two() -> None:
    candidates = [_candidate(h, f"EVENT-{h}") for h in (11, 12)]
    assert (
        len(
            select_reward_booking_codes(
                candidates=candidates,
                booked_codes=set(),
                booked_windows=[],
                scored={},
                target_count=1,
            )
        )
        == 1
    )


def test_alpha9108_booking_controller_confirms_two_distinct_services(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One successful external booking must not block the next reward."""

    async def _run() -> None:
        clock = {"when": datetime(2026, 10, 16, 15, 0, tzinfo=UTC)}

        class ControlledDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock["when"].astimezone(tz or UTC)

        monkeypatch.setattr(happy_join, "datetime", ControlledDateTime)
        # The four published slots are Sunday 18 October, 11:00–15:00 BST.
        first_start = datetime(2026, 10, 18, 10, 0, tzinfo=UTC)
        slots = [
            HappyHourCandidate(
                code=f"SUNDAY-{i}",
                start=first_start + timedelta(hours=i),
                end=first_start + timedelta(hours=i + 1),
                availability="AVAILABLE",
                source="public_event_entity",
                source_entity="event.octopus_energy_test_octoplus_power_up_events",
            )
            for i in range(4)
        ]
        calls = []
        externally_confirmed = []

        async def service(domain, action, params, **kwargs):
            calls.append(params["event_code"])
            chosen = next(slot for slot in slots if slot.code == params["event_code"])
            externally_confirmed.append(
                {
                    "event_id": chosen.code,
                    "start": chosen.start.isoformat(),
                    "end": chosen.end.isoformat(),
                    "booking_source": "octopus_joined_events",
                }
            )
            return {"success": True}

        monkeypatch.setattr(
            happy_join,
            "verified_octopus_joined_bookings",
            lambda *_args, **_kwargs: list(externally_confirmed),
        )

        monkeypatch.setattr(
            happy_join,
            "discover_available_happy_hours",
            lambda hass, now: (slots, {"weekend_happy_hours_tokens": 10}),
        )
        monkeypatch.setattr(happy_join, "discover_octopus_rates", lambda hass: ([], []))
        monkeypatch.setattr(happy_join, "day_rate_coverage", lambda rates, day: 0.0)
        control = SimpleNamespace(
            operating_mode="control",
            commissioned=True,
            control_enabled=True,
            emergency_stop=False,
        )
        simulation = SimpleNamespace(
            export_rate_pence=0.0,
            battery_capacity_kwh=56.42,
            battery_reserve_percent=15.0,
            max_charge_kw=8.0,
            max_discharge_kw=8.0,
            export_limit_kw=7.0,
            charge_efficiency=0.95,
            discharge_efficiency=0.95,
        )
        hass = SimpleNamespace(
            services=SimpleNamespace(has_service=lambda *args: True, async_call=service)
        )
        entry = SimpleNamespace(
            options={"happy_hour_auto_join_enabled": True, "battery_installed": True}
        )
        coordinator = SimpleNamespace(
            hass=hass,
            entry=entry,
            settings=SimpleNamespace(control=control, simulation=simulation),
        )
        controller = happy_join.HappyHourAutoJoinController.__new__(
            happy_join.HappyHourAutoJoinController
        )
        controller.coordinator = coordinator
        controller.hass = hass
        controller.entry = entry
        controller._persisted = {}
        controller.state = {}
        controller.async_load = AsyncMock()
        controller._async_save = AsyncMock()
        data = SimpleNamespace(
            snapshot=SimpleNamespace(battery_soc=91.0),
            forecast_plan=None,
        )
        # Friday: an expired booking must not mask future available rewards.
        controller._persisted = {
            "bookings": [
                {
                    "event_code": "OLD",
                    "start": "2026-10-11T10:00:00+00:00",
                    "end": "2026-10-11T11:00:00+00:00",
                }
            ]
        }
        await controller.async_update(data)
        assert "booked_start" not in controller.state
        assert controller.state["bookings"][0]["event_code"] == "OLD"
        controller._persisted = {}
        assert calls == []
        assert controller.state["status"] == "waiting_for_night_before"
        assert controller.state["candidate_count"] == 4
        assert controller.state["next_candidate_day"] == "2026-10-18"

        # Saturday: before 90% publication, still do not select or book.
        clock["when"] = datetime(2026, 10, 17, 11, 0, tzinfo=UTC)
        await controller.async_update(data)
        assert calls == []
        assert controller.state["status"] == "waiting_for_agile_prices"

        # Once both price feeds have >=90% coverage, confirm two distinct slots.
        monkeypatch.setattr(happy_join, "day_rate_coverage", lambda rates, day: 1.0)
        await controller.async_update(data)
        assert len(calls) == 1
        assert controller.state["booked_reward_hours"] == 1
        await controller.async_update(data)
        assert len(calls) == 2
        assert calls[0] != calls[1]
        assert controller.state["booked_reward_hours"] == 2
        assert len(confirmed_booking_windows(controller.state)) == 1
        await controller.async_update(data)
        assert len(calls) == 2  # never duplicate a booked reward

    asyncio.run(_run())


def test_controller_cache_rebinds_on_entry_reload(monkeypatch) -> None:
    """An HA config-entry reload must never reuse stale booking authority."""

    class FakeController:
        def __init__(self, coordinator):
            self.coordinator = coordinator
            self.state = {"status": "fresh"}

    monkeypatch.setattr(happy_join, "HappyHourAutoJoinController", FakeController)
    monkeypatch.setattr(happy_join, "_CONTROLLERS", {})
    hass = object()
    entry = SimpleNamespace(entry_id="reloaded-entry", options={})
    previous = SimpleNamespace(hass=hass, entry=entry)
    current = SimpleNamespace(hass=hass, entry=entry)
    original = happy_join._controller_for(previous)
    assert happy_join._controller_for(previous) is original
    replacement = happy_join._controller_for(current)
    assert replacement is not original
    assert replacement.coordinator is current
    assert happy_join.happy_hour_auto_join_state(current)["status"] == "fresh"
    # A late callback from the previous instance must not evict the replacement.
    happy_join.release_happy_hour_auto_join(previous)
    assert happy_join._controller_for(current) is replacement
    happy_join.release_happy_hour_auto_join(current)
    assert happy_join.happy_hour_auto_join_state(current)["status"] == (
        "waiting_for_first_planner_update"
    )
