"""Shared cheap-rate intent must never equate charge completion with expiry."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from kems_core.cheap_grid_policy import (
    apply_verified_cheap_grid_hold,
    bounded_reward_charge_kw,
    limited_cheap_charge_kw,
    measured_charge_shedding_candidate,
    observed_battery_power,
    regular_cheap_window_expired,
)
from kems_core.models import ControlState, Snapshot


@pytest.mark.parametrize("charge_kw", [7.0, 4.146, 0.0])
def test_verified_hold_independent_of_charge_target(charge_kw):
    control = ControlState(
        desired_work_mode="Self Use",
        desired_min_soc_percent=10.0,
        desired_battery_to_home_power_kw=3.0,
        desired_battery_export_power_kw=2.0,
        desired_total_discharge_power_kw=5.0,
        desired_grid_export_allowed=True,
    )
    held = apply_verified_cheap_grid_hold(
        control, charge_kw=charge_kw, hold_authorised=True
    )
    assert held.desired_min_soc_percent == 100.0
    assert held.desired_charge_power_kw == charge_kw
    assert held.desired_work_mode == ("Force Charge" if charge_kw else "Self Use")
    assert held.desired_battery_to_home_power_kw == 0.0
    assert held.desired_battery_export_power_kw == 0.0
    assert held.desired_total_discharge_power_kw == 0.0
    assert not held.desired_grid_export_allowed
    assert (
        apply_verified_cheap_grid_hold(
            control, charge_kw=charge_kw, hold_authorised=False
        )
        is control
    )


@pytest.mark.parametrize(
    ("grid", "demand", "ev", "expected"),
    [
        (3.0, 3.0, False, 7.0),
        (10.0, 3.0, False, 7.0),
        (13.6, 8.6, True, 5.0),
        (14.0, 10.0, True, 3.75),
        (14.6, 3.0, False, 0.0),
        (float("nan"), 3.0, False, 0.0),
    ],
)
def test_shared_site_limit_does_not_double_count_existing_charge(
    grid, demand, ev, expected
):
    assert (
        limited_cheap_charge_kw(
            7.0,
            7.0,
            14.5,
            demand,
            observed_grid_kw=grid,
            ev_active=ev,
            reserve_kw=0.5,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("volts_age", "amps_age", "component", "expected"),
    [
        (10.0, 15.0, -7.0, (-7.0, 15.0)),
        (10.0, 95.0, -7.0, None),
        (10.0, 50.0, -7.0, None),
        (10.0, 15.0, -2.0, None),
        (10.0, 15.0, 7.0, None),
    ],
)
def test_constant_battery_power_needs_matching_direct_component_reports(
    volts_age, amps_age, component, expected
):
    snapshot = Snapshot(
        battery_power_kw=-7.0,
        source_age_seconds={"battery_power_kw": 120.0},
        battery_power_corroboration={
            "component_power_kw": component,
            "voltage_report_age_seconds": volts_age,
            "current_report_age_seconds": amps_age,
        },
    )
    assert observed_battery_power(snapshot) == expected
    assert snapshot.source_age_seconds["battery_power_kw"] == 120.0


def test_unavailable_battery_power_cannot_be_refreshed_by_components():
    snapshot = Snapshot(
        battery_power_kw=-7.0,
        source_age_seconds={"battery_power_kw": 120.0},
        stale_fields=("battery_power_kw",),
        battery_power_corroboration={
            "component_power_kw": -7.0,
            "voltage_report_age_seconds": 10.0,
            "current_report_age_seconds": 10.0,
        },
    )
    assert observed_battery_power(snapshot) is None


@pytest.mark.parametrize(
    ("ceiling", "headroom", "remaining", "reserve", "expected"),
    [
        (7.0, 6.0, 16.0, 2.0, 7.0),
        (5.0, 6.0, 16.0, 9.0, 5.0),
        (7.0, 0.0, 8.0, 1.0, 0.0),
        (7.0, 0.1, 8.0, 1.0, 2.0),
        (7.0, 6.0, 0.5, 1.0, 0.0),
        (7.0, 6.0, 1.0, 0.65, 2.0),
    ],
)
def test_reward_charge_uses_cheap_ceiling_without_spending_reserved_energy(
    ceiling, headroom, remaining, reserve, expected
):
    assert bounded_reward_charge_kw(
        ceiling, headroom, remaining, reserve
    ) == pytest.approx(expected)


def test_prospective_ev_import_checks_incremental_ct_and_full_load_sum():
    from kems_core.cheap_grid_policy import prospective_ev_site_import_kw

    snapshot = Snapshot(
        house_load_kw=2.0,
        grid_import_kw=9.0,
        battery_power_kw=-7.0,
        ev_power_kw=0.0,
        ev_power_age_seconds=5.0,
        source_age_seconds={
            "house_load_kw": 5.0,
            "grid_import_kw": 5.0,
            "battery_power_kw": 5.0,
        },
    )
    assert prospective_ev_site_import_kw(
        snapshot,
        battery_charge_target_kw=7.0,
        maximum_ev_kw=7.6,
        projected_home_kw=2.0,
    ) == pytest.approx(17.35)
    # At full battery the same site has ample EV capacity.
    full = replace(snapshot, battery_power_kw=0.0, grid_import_kw=2.0)
    assert prospective_ev_site_import_kw(
        full,
        battery_charge_target_kw=0.0,
        maximum_ev_kw=7.6,
        projected_home_kw=2.0,
    ) == pytest.approx(10.35)
    # A whole-site meter includes the EV only when membership is proven.
    active = replace(
        full,
        ev_power_kw=7.6,
        house_load_kw=9.6,
        grid_import_kw=9.6,
        ev_load_in_house_load=True,
    )
    assert prospective_ev_site_import_kw(
        active,
        battery_charge_target_kw=0.0,
        maximum_ev_kw=7.6,
        projected_home_kw=2.0,
    ) == pytest.approx(10.35)
    assert (
        prospective_ev_site_import_kw(
            replace(active, ev_power_age_seconds=31.0),
            battery_charge_target_kw=0.0,
            maximum_ev_kw=7.6,
            projected_home_kw=2.0,
        )
        is None
    )


@pytest.mark.parametrize(
    ("offset", "expired"),
    [(-1, False), (0, True), (1, True)],
)
def test_regular_cheap_window_exact_boundary(offset, expired):
    end = datetime(2026, 11, 30, 5, 30, tzinfo=UTC)
    snapshot = Snapshot(
        timestamp=end - timedelta(minutes=1),
        off_peak=True,
        offpeak_end=end,
    )
    assert (
        regular_cheap_window_expired(snapshot, now=end + timedelta(seconds=offset))
        is expired
    )


def test_expiry_uses_absolute_instants_and_does_not_revoke_extra_slot():
    end = datetime(2026, 7, 1, 5, 30, tzinfo=ZoneInfo("Europe/London"))
    now = datetime(2026, 7, 1, 4, 30, tzinfo=UTC)
    snapshot = Snapshot(off_peak=True, offpeak_end=end)
    assert regular_cheap_window_expired(snapshot, now=now)
    assert not regular_cheap_window_expired(
        replace(snapshot, off_peak=False, intelligent_slot=True), now=now
    )
    assert not regular_cheap_window_expired(
        replace(snapshot, offpeak_end=None), now=now
    )


def test_expiry_guard_surrounds_force_charge_services_and_resume():
    root = Path(__file__).parents[1] / "custom_components" / "kems"
    backend = (root / "foxess_control_backend.py").read_text()
    coordinator = (root / "coordinator.py").read_text()
    start = backend.index("power_ok = False", backend.index("action_ok = False"))
    stop = backend.index('and decision.action == "force_discharge"', start)
    charge_path = backend[start:stop]
    assert charge_path.index("if not regular_window_expired():") < (
        charge_path.index("await self._async_number")
    )
    assert charge_path.index("if power_ok and not regular_window_expired():") < (
        charge_path.index('"Force Charge"')
    )
    assert charge_path.index('"Force Charge"') < (
        charge_path.index("if regular_window_expired():")
    )
    assert "await self._async_wait_state(" in charge_path
    assert "and not regular_cheap_window_expired(snapshot" in backend
    assert 'if foxess_control.get("regular_cheap_window_expired") is True:' in (
        coordinator
    )


@pytest.mark.parametrize(
    "overrides,limit,positive,expected",
    [
        ({}, 14.5, True, True),
        ({}, 18.4, True, False),
        ({"battery_power_kw": 4.814}, 14.5, False, True),
        ({"battery_power_kw": 4.814}, 14.5, True, False),
        ({"battery_power_kw": -0.1}, 14.5, True, False),
        ({"battery_power_kw": -0.5}, 14.5, True, False),
        ({"grid_export_kw": 0.1}, 14.5, True, False),
        ({"grid_import_kw": 14.0}, 14.5, True, False),
        ({"stale_fields": ("grid_import_kw",)}, 14.5, True, False),
        ({"source_age_seconds": {}}, 14.5, True, False),
        (
            {"source_age_seconds": {"grid_import_kw": 5, "battery_power_kw": 20}},
            14.5,
            True,
            False,
        ),
    ],
)
def test_measured_overload_stop_only_candidate(overrides, limit, positive, expected):
    now = datetime(2026, 12, 3, 23, 52, tzinfo=UTC)
    sample = Snapshot(
        **{
            "timestamp": now,
            "grid_import_kw": 14.856,
            "grid_export_kw": 0.0,
            "battery_power_kw": -4.814,
            "source_age_seconds": {"grid_import_kw": 5, "battery_power_kw": 5},
            **overrides,
        }
    )
    assert (
        measured_charge_shedding_candidate(
            sample, site_limit_kw=limit, positive_is_discharge=positive, now=now
        )
        is expected
    )
    assert not measured_charge_shedding_candidate(
        sample,
        site_limit_kw=limit,
        positive_is_discharge=positive,
        now=now + timedelta(seconds=31),
    )
