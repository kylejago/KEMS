"""Higher-capacity charging candidate: real Snapshot, no hardware authority."""

from dataclasses import replace

import pytest
from kems_core.cheap_grid_policy import (
    effective_site_import_limit_kw,
    limited_cheap_charge_kw,
    qualified_dynamic_ev_charge_kw,
    shared_cheap_charge_kw,
    site_capacity_profile_diagnostic,
)
from kems_core.ev_grid_guard import regular_overnight_grid_supply
from kems_core.models import ControlConfig, ControlState, Snapshot


def _snapshot(**overrides):
    values = {
        "ev_connected": True,
        "ev_charging": True,
        "ev_power_kw": 7.6,
        "ev_power_age_seconds": 5.0,
        "ev_load_in_house_load": False,
        "house_load_kw": 1.5,
        "battery_power_kw": -5.0,
        "grid_import_kw": 14.1,
        "source_age_seconds": {
            "grid_import_kw": 5.0,
            "house_load_kw": 5.0,
            "battery_power_kw": 5.0,
        },
    }
    values.update(overrides)
    return Snapshot(**values)


def _ceiling(snapshot=None, **overrides):
    params = {
        "requested_kw": 7.0,
        "max_charge_kw": 7.0,
        "site_limit_kw": 18.4,
        "approved_site_limit_kw": 18.4,
        "maximum_ev_kw": 7.6,
        "non_charge_demand_kw": 0.0,
        "reserve_kw": 0.75,
        "positive_is_discharge": True,
    }
    params.update(overrides)
    return qualified_dynamic_ev_charge_kw(snapshot or _snapshot(), **params)


def test_existing_charge_not_counted_again_and_legacy_cap_unchanged():
    assert _ceiling() == 7.0
    assert _ceiling(_snapshot(battery_power_kw=-7.0, grid_import_kw=16.1)) == 7.0
    assert limited_cheap_charge_kw(
        7.0,
        7.0,
        14.5,
        9.1,
        observed_grid_kw=14.1,
        ev_active=True,
        reserve_kw=0.75,
    ) == pytest.approx(4.65)


@pytest.mark.parametrize("included", [True, False])
def test_household_spike_and_ev_ramp_are_bounded(included):
    # 4 kW household + 3 kW EV + 4 kW battery now; reserve the full 7.6 kW EV.
    snapshot = _snapshot(
        ev_power_kw=3.0,
        house_load_kw=7.0 if included else 4.0,
        ev_load_in_house_load=included,
        battery_power_kw=-4.0,
        grid_import_kw=11.0,
    )
    assert _ceiling(snapshot) == pytest.approx(6.05)
    assert _ceiling(snapshot, max_charge_kw=5.5) == 5.5
    assert _ceiling(snapshot, non_charge_demand_kw=8.0) == pytest.approx(5.05)


def test_ct_overload_veto_and_conservative_measured_import_bound():
    assert _ceiling(_snapshot(grid_import_kw=18.5)) == 0.0
    assert _ceiling(_snapshot(grid_import_kw=16.5)) == pytest.approx(6.15)


@pytest.mark.parametrize(
    "changes",
    [
        {"ev_load_in_house_load": None},
        {"ev_connected": None},
        {"ev_charging": False},
        {"ev_power_age_seconds": 31.0},
        {"ev_power_kw": float("nan")},
        {"battery_power_kw": 1.0},
        {"grid_import_kw": None},
        {"stale_fields": ("grid_import_kw",)},
        {
            "source_age_seconds": {
                "grid_import_kw": 30.0,
                "house_load_kw": 1.0,
                "battery_power_kw": 1.0,
            }
        },
        {"ev_load_in_house_load": True, "house_load_kw": 1.0},
    ],
)
def test_missing_or_contradictory_evidence_never_grants_higher_cap(changes):
    assert _ceiling(_snapshot(**changes)) is None


def test_site_approval_and_configured_power_bounds_are_independent():
    assert _ceiling(approved_site_limit_kw=14.5) is None
    assert _ceiling(approved_site_limit_kw=18.0) is None
    assert _ceiling(site_limit_kw=14.5) is None
    assert _ceiling(approved_site_limit_kw=float("nan")) is None
    assert _ceiling(max_charge_kw=4.0) == 4.0
    assert _ceiling(requested_kw=3.0) == 3.0


def test_sign_configuration_uses_explicit_simulation_setting():
    snapshot = replace(_snapshot(), battery_power_kw=5.0)
    assert _ceiling(snapshot, positive_is_discharge=False) == 7.0
    assert _ceiling(snapshot, positive_is_discharge=True) is None


def _regular_plan():
    return ControlState(
        operating_mode="control",
        operating_reason="agile_rolling_cheap_charge",
        desired_work_mode="Force Charge",
        desired_charge_power_kw=7.0,
        desired_grid_export_allowed=False,
        grid_bypass_power_kw=1.5,
        data_fresh=True,
        plan_safe=True,
    )


def _approved_config(**overrides):
    values = {
        "operating_mode": "control",
        "control_enabled": True,
        "commissioned": True,
        "site_import_limit_kw": 18.4,
        "approved_dynamic_site_import_limit_kw": 18.4,
        "approved_ev_max_charge_kw": 7.6,
    }
    values.update(overrides)
    return ControlConfig(**values)


def test_regular_overnight_runtime_uses_dynamic_profile_and_legacy_fallback():
    snapshot = _snapshot(off_peak=True)
    state = regular_overnight_grid_supply(snapshot, _regular_plan(), _approved_config())
    assert state.desired_charge_power_kw == 7.0
    assert state.desired_min_soc_percent == 100.0
    assert state.desired_battery_to_home_power_kw == 0.0
    assert not state.desired_grid_export_allowed
    legacy = regular_overnight_grid_supply(
        snapshot,
        _regular_plan(),
        _approved_config(
            site_import_limit_kw=14.5,
            approved_dynamic_site_import_limit_kw=0.0,
            approved_ev_max_charge_kw=0.0,
        ),
    )
    assert legacy.desired_charge_power_kw == pytest.approx(4.65)


def test_regular_overnight_runtime_stale_ev_and_overload_do_not_allow_charge():
    stale = regular_overnight_grid_supply(
        _snapshot(off_peak=True, ev_power_age_seconds=31.0),
        _regular_plan(),
        _approved_config(),
    )
    assert stale.desired_charge_power_kw == 0.0
    assert stale.desired_min_soc_percent == 100.0
    overload = regular_overnight_grid_supply(
        _snapshot(off_peak=True, grid_import_kw=18.5),
        _regular_plan(),
        _approved_config(),
    )
    assert overload.desired_charge_power_kw == 0.0
    assert overload.site_import_limit_exceeded


def test_idle_connected_reserves_ramp_and_disconnected_requires_fresh_ct():
    idle = _snapshot(
        off_peak=True,
        ev_charging=False,
        ev_power_kw=0.0,
        house_load_kw=5.0,
        battery_power_kw=-5.0,
        grid_import_kw=10.0,
        ev_load_in_house_load=None,
    )
    state = regular_overnight_grid_supply(idle, _regular_plan(), _approved_config())
    assert state.desired_charge_power_kw == pytest.approx(5.05)
    assert _ceiling(replace(idle, ev_connected=False)) == 7.0
    assert _ceiling(replace(idle, ev_connected=False, source_age_seconds={})) is None
    assert _ceiling(_snapshot(ev_power_kw=8.0)) is None


def test_invalid_approved_profile_cannot_fall_back_to_uncapped_charge():
    assert (
        shared_cheap_charge_kw(
            _snapshot(),
            requested_kw=7.0,
            max_charge_kw=7.0,
            site_limit_kw=18.4,
            non_charge_demand_kw=9.1,
            observed_grid_kw=14.1,
            ev_active=True,
            reserve_kw=0.75,
            approved_site_limit_kw=18.0,
            approved_ev_max_kw=7.6,
        )
        == 0.0
    )


@pytest.mark.parametrize(
    "requested,approved,ev_max,expected",
    [
        (0.0, 18.4, 7.6, None),
        (12.0, 18.4, 7.6, 12.0),
        (14.5, 0.0, 0.0, 14.5),
        (18.4, 0.0, 7.6, 14.5),
        (18.4, 18.4, 0.0, 14.5),
        (18.4, 18.0, 7.6, 14.5),
        (18.4, 18.4, 18.4, 14.5),
        (18.4, 18.4, float("nan"), 14.5),
        (18.4, float("inf"), 7.6, 14.5),
        (18.4, 18.4, 7.6, 18.4),
    ],
)
def test_effective_site_ceiling_requires_complete_approval(
    requested, approved, ev_max, expected
):
    assert effective_site_import_limit_kw(requested, approved, ev_max) == expected


def test_direct_charge_caller_cannot_use_unapproved_higher_ceiling():
    assert (
        shared_cheap_charge_kw(
            _snapshot(),
            requested_kw=7.0,
            max_charge_kw=7.0,
            site_limit_kw=18.4,
            non_charge_demand_kw=9.1,
            observed_grid_kw=14.1,
            ev_active=True,
            reserve_kw=0.75,
        )
        == 0.0
    )


def test_regular_overnight_replacement_veto_uses_configured_battery_sign():
    snapshot = _snapshot(
        off_peak=True,
        grid_import_kw=17.0,
        battery_power_kw=-2.0,
    )
    config = _approved_config(battery_power_positive_is_discharge=False)
    state = regular_overnight_grid_supply(snapshot, _regular_plan(), config)
    assert state.site_import_limit_exceeded
    assert state.desired_charge_power_kw == 0.0
    assert not state.plan_safe


def test_regular_overnight_charge_with_inverted_battery_sign():
    snapshot = _snapshot(off_peak=True, battery_power_kw=5.0)
    config = _approved_config(battery_power_positive_is_discharge=False)
    state = regular_overnight_grid_supply(snapshot, _regular_plan(), config)
    assert state.desired_charge_power_kw == 7.0
    assert state.desired_min_soc_percent == 100.0


@pytest.mark.parametrize(
    "requested,approved,ev_max,active,status",
    [
        (14.5, 0.0, 0.0, 14.5, "legacy_or_lower_limit_selected"),
        (18.4, 0.0, 0.0, 14.5, "higher_capacity_approval_incomplete"),
        (18.4, 18.4, 0.0, 14.5, "higher_capacity_approval_incomplete"),
        (18.4, 18.4, 7.7, 18.4, "higher_capacity_profile_selected"),
        (18.4, 18.4, 7.7, 14.5, "effective_limit_mismatch"),
        (0.0, 0.0, 0.0, None, "not_configured"),
    ],
)
def test_capacity_profile_reports_configuration_without_claiming_electrical_proof(
    requested, approved, ev_max, active, status
):
    result = site_capacity_profile_diagnostic(
        requested, approved, ev_max, active_limit_kw=active
    )
    assert result["status"] == status
    assert result["effective_site_import_limit_kw"] == active
    assert result["independent_electrical_capacity_verified_by_kems"] is False
    assert result["hardware_write_authorised"] is False


@pytest.mark.parametrize(
    "changes,expected",
    [
        ({}, 4.45),
        ({"battery_power_kw": -6.0}, 5.0),
        ({"battery_power_kw": 4.8}, 5.0),
        ({"source_age_seconds": {}}, 5.0),
        ({"stale_fields": ("grid_import_kw",)}, 5.0),
        ({"grid_import_kw": 13.0}, 5.0),
        (
            {
                "source_age_seconds": {
                    "grid_import_kw": 5.0,
                    "battery_power_kw": 20.0,
                }
            },
            5.0,
        ),
    ],
)
def test_legacy_ev_charge_uses_coherent_ct_only_to_tighten_ceiling(changes, expected):
    sample = _snapshot(**{"battery_power_kw": -4.8, **changes})
    assert shared_cheap_charge_kw(
        sample,
        requested_kw=7.0,
        max_charge_kw=7.0,
        site_limit_kw=14.5,
        non_charge_demand_kw=8.7,
        observed_grid_kw=14.1,
        ev_active=True,
        reserve_kw=0.75,
    ) == pytest.approx(expected)


def test_legacy_ev_ct_tightening_never_waives_overload_veto():
    sample = _snapshot(grid_import_kw=14.856, battery_power_kw=-4.814)
    assert (
        shared_cheap_charge_kw(
            sample,
            requested_kw=7.0,
            max_charge_kw=7.0,
            site_limit_kw=14.5,
            non_charge_demand_kw=9.983,
            observed_grid_kw=14.856,
            ev_active=True,
            reserve_kw=0.75,
        )
        == 0.0
    )


def test_regular_overnight_idle_ev_full_reserve_avoids_false_skew_stop():
    idle = _snapshot(
        off_peak=True,
        ev_charging=False,
        ev_power_kw=0.0,
        ev_power_age_seconds=29.0,
        ev_load_in_house_load=None,
        house_load_kw=1.5,
        battery_power_kw=-5.0,
        grid_import_kw=6.5,
        source_age_seconds={
            "grid_import_kw": 3.0,
            "house_load_kw": 3.0,
            "battery_power_kw": 3.0,
        },
    )
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    assert _ceiling(idle, maximum_ev_kw=7.4) is None
    state = regular_overnight_grid_supply(idle, _regular_plan(), config)
    assert state.desired_charge_power_kw == 7.0
    assert state.desired_min_soc_percent == 100.0
    assert state.desired_total_discharge_power_kw == 0.0
    assert not state.desired_grid_export_allowed
    for bad in (
        replace(idle, ev_power_age_seconds=31.0),
        replace(idle, ev_charging=None),
        replace(idle, grid_import_kw=18.5),
        replace(idle, battery_power_kw=1.0),
        replace(idle, stale_fields=("house_load_kw",)),
        replace(
            idle,
            source_age_seconds={
                "grid_import_kw": 3.0,
                "house_load_kw": 10.0,
                "battery_power_kw": 3.0,
            },
        ),
    ):
        assert (
            regular_overnight_grid_supply(
                bad, _regular_plan(), config
            ).desired_charge_power_kw
            == 0.0
        )


def test_regular_overnight_unknown_ev_membership_counts_both_meters():
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    sample = _snapshot(
        off_peak=True,
        ev_power_kw=7.3,
        ev_load_in_house_load=None,
        house_load_kw=8.0,
        battery_power_kw=-2.0,
        grid_import_kw=10.0,
    )
    assert _ceiling(sample, maximum_ev_kw=7.4) is None
    state = regular_overnight_grid_supply(sample, _regular_plan(), config)
    assert state.desired_charge_power_kw == pytest.approx(2.25)
    assert state.desired_min_soc_percent == 100.0
    assert state.desired_battery_export_power_kw == 0.0
    for bad in (
        replace(sample, ev_power_kw=7.5),
        replace(sample, ev_power_age_seconds=31.0),
        replace(sample, grid_import_kw=18.5),
    ):
        assert (
            regular_overnight_grid_supply(
                bad, _regular_plan(), config
            ).desired_charge_power_kw
            == 0.0
        )
    skew = replace(sample, ev_power_age_seconds=29.0)
    assert regular_overnight_grid_supply(
        skew, _regular_plan(), config
    ).desired_charge_power_kw == pytest.approx(2.25)


def test_regular_overnight_unplugged_ev_independent_fresh_zero():
    idle = _snapshot(
        off_peak=True,
        ev_connected=False,
        ev_charging=False,
        ev_power_kw=0.0,
        ev_power_age_seconds=29.0,
        ev_load_in_house_load=None,
        house_load_kw=2.0,
        battery_power_kw=-5.0,
        grid_import_kw=7.0,
        source_age_seconds={
            "grid_import_kw": 3.0,
            "house_load_kw": 3.0,
            "battery_power_kw": 3.0,
        },
    )
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    assert _ceiling(idle, maximum_ev_kw=7.4) is None
    state = regular_overnight_grid_supply(idle, _regular_plan(), config)
    assert state.desired_charge_power_kw == 7.0
    assert state.desired_min_soc_percent == 100.0
    assert state.desired_total_discharge_power_kw == 0.0
    assert not state.desired_grid_export_allowed
    assert "requested_or_hardware_ceiling" in state.next_action
    high = replace(idle, house_load_kw=13.0, grid_import_kw=18.0)
    state = regular_overnight_grid_supply(high, _regular_plan(), config)
    assert state.desired_charge_power_kw == pytest.approx(4.65)
    assert "site_import_headroom" in state.next_action
    for bad in (
        replace(idle, ev_power_age_seconds=91.0),
        replace(idle, ev_charging=None),
        replace(idle, grid_import_kw=18.5),
        replace(idle, stale_fields=("grid_import_kw",)),
        replace(idle, battery_power_kw=1.0),
        replace(idle, ev_power_kw=0.2),
    ):
        assert (
            regular_overnight_grid_supply(
                bad, _regular_plan(), config
            ).desired_charge_power_kw
            == 0.0
        )


def test_regular_overnight_active_ev_skew_conservative_full_ramp_reserve():
    sample = _snapshot(
        off_peak=True,
        ev_power_kw=3.0,
        ev_power_age_seconds=29.0,
        ev_load_in_house_load=False,
        house_load_kw=1.0,
        battery_power_kw=-5.0,
        grid_import_kw=9.0,
        source_age_seconds={
            "grid_import_kw": 3.0,
            "house_load_kw": 3.0,
            "battery_power_kw": 3.0,
        },
    )
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    assert _ceiling(sample, maximum_ev_kw=7.4) is None
    state = regular_overnight_grid_supply(sample, _regular_plan(), config)
    # Independent upper bounds: max(1.5 + 7.4, 9 - 5 + 7.4).
    # The CT retains its full ramp reserve.
    assert state.desired_charge_power_kw == pytest.approx(6.25)
    assert state.desired_min_soc_percent == 100.0
    unknown = replace(sample, ev_load_in_house_load=None)
    assert regular_overnight_grid_supply(
        unknown, _regular_plan(), config
    ).desired_charge_power_kw == pytest.approx(6.25)
    for bad in (
        replace(sample, ev_power_age_seconds=31.0),
        replace(sample, ev_power_kw=7.5),
        replace(sample, grid_import_kw=18.5),
        replace(sample, battery_power_kw=0.5),
        replace(sample, stale_fields=("grid_import_kw",)),
    ):
        assert (
            regular_overnight_grid_supply(
                bad, _regular_plan(), config
            ).desired_charge_power_kw
            == 0.0
        )


def test_delayed_unplugged_ev_reserves_full_ramp_without_mode_flapping():
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    sample = _snapshot(
        off_peak=True,
        ev_connected=False,
        ev_charging=False,
        ev_power_kw=0.0,
        ev_load_in_house_load=None,
        house_load_kw=1.211,
        battery_power_kw=-6.806,
        grid_import_kw=8.041,
    )
    # Reproduce a charging scan, a delayed Ohme report, and its recovery.
    for age in (25.7, 31.0, 60.0, 90.0, 25.7):
        state = regular_overnight_grid_supply(
            replace(sample, ev_power_age_seconds=age), _regular_plan(), config
        )
        assert state.desired_work_mode == "Force Charge"
        assert state.desired_charge_power_kw == 7.0
        assert state.desired_min_soc_percent == 100.0
        assert not state.desired_grid_export_allowed
        assert state.desired_total_discharge_power_kw == 0.0
    delayed = replace(sample, ev_power_age_seconds=60.0)
    high_load = replace(delayed, house_load_kw=5.0, grid_import_kw=11.806)
    state = regular_overnight_grid_supply(high_load, _regular_plan(), config)
    assert state.desired_charge_power_kw == pytest.approx(5.25)
    assert "delayed_idle_ev_full_ramp_reserved" in state.next_action
    for bad in (
        replace(delayed, ev_power_age_seconds=91.0),
        replace(delayed, ev_connected=None),
        replace(delayed, ev_connected=True),
        replace(delayed, ev_charging=True),
        replace(delayed, ev_power_kw=0.2),
        replace(delayed, stale_fields=("ev_power_kw",)),
        replace(delayed, grid_import_kw=18.5),
        replace(delayed, battery_power_kw=1.0),
        replace(delayed, stale_fields=("grid_import_kw",)),
        replace(delayed, source_age_seconds={}),
        replace(
            delayed,
            source_age_seconds={
                "grid_import_kw": 3.0,
                "house_load_kw": 10.0,
                "battery_power_kw": 3.0,
            },
        ),
    ):
        assert (
            regular_overnight_grid_supply(
                bad, _regular_plan(), config
            ).desired_charge_power_kw
            == 0.0
        )


def test_regular_charge_uses_matching_native_poll_not_ha_timestamp_skew():
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 8, 23, 46, 48, tzinfo=UTC)
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    sample = _snapshot(
        timestamp=now,
        off_peak=True,
        ev_connected=False,
        ev_charging=False,
        ev_power_kw=0.0,
        ev_power_age_seconds=25.7,
        house_load_kw=1.211,
        battery_power_kw=-6.806,
        grid_import_kw=8.041,
        source_age_seconds={
            "grid_import_kw": 4.0,
            "house_load_kw": 33.0,
            "battery_power_kw": 4.0,
        },
        native_poll_evidence={
            "source": "foxess_modbus_1.16.0_KH_133",
            "completed_at": (now - timedelta(seconds=10)).isoformat(),
            "oldest_observation_age_seconds": 35.0,
            "values": {
                "grid_import_kw": 8.041,
                "house_load_kw": 1.211,
                "battery_power_kw": -6.806,
            },
        },
    )
    state = regular_overnight_grid_supply(sample, _regular_plan(), config)
    assert state.desired_work_mode == "Force Charge"
    assert state.desired_charge_power_kw == 7.0
    assert "native_poll_full_ramp_reserved" in state.next_action
    evidence = sample.native_poll_evidence
    for bad in (
        replace(sample, native_poll_evidence={}),
        replace(
            sample,
            native_poll_evidence={
                **evidence,
                "oldest_observation_age_seconds": 61.0,
            },
        ),
        replace(
            sample,
            native_poll_evidence={
                **evidence,
                "values": {**evidence["values"], "house_load_kw": 9.0},
            },
        ),
        replace(sample, stale_fields=("house_load_kw",)),
        replace(sample, grid_import_kw=18.5),
    ):
        assert (
            regular_overnight_grid_supply(
                bad, _regular_plan(), config
            ).desired_charge_power_kw
            == 0.0
        )


def test_active_ev_included_meter_skew_reserves_full_ramp():
    sample = _snapshot(
        off_peak=True,
        ev_power_kw=3.0,
        ev_power_age_seconds=29.0,
        ev_load_in_house_load=True,
        house_load_kw=4.0,
        battery_power_kw=-5.0,
        grid_import_kw=9.0,
        source_age_seconds={
            "grid_import_kw": 3.0,
            "house_load_kw": 3.0,
            "battery_power_kw": 3.0,
        },
    )
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    state = regular_overnight_grid_supply(sample, _regular_plan(), config)
    assert state.desired_charge_power_kw == pytest.approx(6.25)
    assert state.desired_min_soc_percent == 100.0
    assert "active_ev_full_ramp_reserved" in state.next_action
    for bad in (
        replace(sample, ev_power_age_seconds=31.0),
        replace(sample, house_load_kw=1.0),
        replace(sample, grid_import_kw=18.5),
        replace(sample, battery_power_kw=0.5),
        replace(sample, stale_fields=("grid_import_kw",)),
        replace(
            sample,
            source_age_seconds={
                "grid_import_kw": 3.0,
                "house_load_kw": 10.0,
                "battery_power_kw": 3.0,
            },
        ),
    ):
        assert (
            regular_overnight_grid_supply(
                bad, _regular_plan(), config
            ).desired_charge_power_kw
            == 0.0
        )


def test_delayed_idle_without_coherent_inverter_never_credits_charge():
    sample = _snapshot(
        off_peak=True,
        ev_connected=False,
        ev_charging=False,
        ev_power_kw=0.0,
        ev_power_age_seconds=31.0,
        source_age_seconds={
            "grid_import_kw": 20.0,
            "house_load_kw": 28.0,
            "battery_power_kw": 20.0,
        },
    )
    assert (
        regular_overnight_grid_supply(
            sample, _regular_plan(), _approved_config()
        ).desired_charge_power_kw
        == 0.0
    )


def test_full_physical_battery_retains_whole_bus_hold_without_force_charge():
    sample = _snapshot(off_peak=True, battery_soc=100.0)
    state = regular_overnight_grid_supply(sample, _regular_plan(), _approved_config())
    assert state.desired_charge_power_kw == 0.0
    assert state.desired_work_mode == "Self Use"
    assert state.desired_min_soc_percent == 100.0
    assert state.desired_total_discharge_power_kw == 0.0
    assert state.plan_safe


def test_observed_nominal_ev_deviation_does_not_stop_regular_cheap_charge():
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    for ev in (7.387, 7.412, 7.436, 7.442, 7.466, 7.387):
        sample = _snapshot(
            off_peak=True,
            ev_power_kw=ev,
            ev_load_in_house_load=True,
            house_load_kw=ev + 0.846,
            battery_power_kw=-2.119,
            grid_import_kw=ev + 0.916 + 2.119,
        )
        state = regular_overnight_grid_supply(sample, _regular_plan(), config)
        assert state.desired_charge_power_kw == 7.0
        assert state.desired_work_mode == "Force Charge"
        assert state.desired_min_soc_percent == 100.0
        assert not state.desired_grid_export_allowed
        assert state.desired_total_discharge_power_kw == 0.0
    assert (
        "measured_ev_nominal_deviation"
        in regular_overnight_grid_supply(
            replace(sample, ev_power_kw=7.466), _regular_plan(), config
        ).next_action
    )
    for bad in (
        replace(sample, ev_power_kw=7.5),
        replace(sample, grid_import_kw=18.4011),
        replace(sample, ev_power_age_seconds=31.0),
        replace(sample, battery_power_kw=1.0),
        replace(sample, stale_fields=("battery_power_kw",)),
    ):
        assert (
            regular_overnight_grid_supply(
                bad, _regular_plan(), config
            ).desired_charge_power_kw
            == 0.0
        )
    assert _ceiling(replace(sample, ev_power_kw=7.466), maximum_ev_kw=7.4) is None


def test_skew_unknown_membership_replays_zero_target_without_double_ramp():
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 14, 4, 54, tzinfo=UTC)
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    sample = _snapshot(
        timestamp=now,
        off_peak=True,
        ev_power_kw=6.555,
        ev_power_age_seconds=10.0,
        ev_load_in_house_load=None,
        house_load_kw=7.191,
        grid_import_kw=12.515,
        battery_power_kw=-6.837,
        source_age_seconds={
            "grid_import_kw": 6.9,
            "house_load_kw": 6.9,
            "battery_power_kw": 31.9,
        },
        native_poll_evidence={
            "source": "foxess_modbus_1.16.0_KH_133",
            "completed_at": (now - timedelta(seconds=6.9)).isoformat(),
            "oldest_observation_age_seconds": 31.9,
            "values": {
                "grid_import_kw": 12.515,
                "house_load_kw": 7.191,
                "battery_power_kw": -6.837,
            },
        },
    )
    state = regular_overnight_grid_supply(sample, _regular_plan(), config)
    assert state.desired_charge_power_kw == pytest.approx(3.059)
    assert state.desired_work_mode == "Force Charge"
    assert state.desired_min_soc_percent == 100.0
    assert "independent_load_bound" in state.next_action
    assert "native_poll_full_ramp_reserved" in state.next_action
    # CT's independent full ramp can still reduce the charge or stop it.
    high = replace(
        sample,
        grid_import_kw=18.5,
        native_poll_evidence={},
    )
    assert (
        regular_overnight_grid_supply(
            high, _regular_plan(), config
        ).desired_charge_power_kw
        == 0.0
    )


def test_native_incremental_reserve_requires_entire_acquisition_alignment():
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 14, 4, 7, tzinfo=UTC)
    config = _approved_config(approved_ev_max_charge_kw=7.4)
    sample = _snapshot(
        timestamp=now,
        off_peak=True,
        ev_power_kw=6.768,
        ev_power_age_seconds=15.0,
        ev_load_in_house_load=True,
        house_load_kw=7.924,
        grid_import_kw=14.825,
        battery_power_kw=-6.834,
        source_age_seconds={
            "grid_import_kw": 1.4,
            "house_load_kw": 1.4,
            "battery_power_kw": 26.5,
        },
        native_poll_evidence={
            "source": "foxess_modbus_1.16.0_KH_133",
            "completed_at": (now - timedelta(seconds=12)).isoformat(),
            "oldest_observation_age_seconds": 26.5,
            "values": {
                "grid_import_kw": 14.825,
                "house_load_kw": 7.924,
                "battery_power_kw": -6.834,
            },
        },
    )
    state = regular_overnight_grid_supply(sample, _regular_plan(), config)
    assert state.desired_charge_power_kw == 7.0
    assert "native_poll_incremental_ramp_reserved" in state.next_action
    wide = replace(
        sample,
        native_poll_evidence={
            **sample.native_poll_evidence,
            "completed_at": (now - timedelta(seconds=1.4)).isoformat(),
        },
    )
    state = regular_overnight_grid_supply(wide, _regular_plan(), config)
    assert state.desired_charge_power_kw == pytest.approx(2.259)
    assert "native_poll_full_ramp_reserved" in state.next_action


def test_supplier_confirmed_ev_start_only_holds_and_never_adds_charge():
    snap = _snapshot(
        off_peak=True,
        ev_power_kw=0.0,
        ev_power_age_seconds=30.4,
        house_load_kw=3.691,
        grid_import_kw=3.618,
        battery_power_kw=-0.052,
        battery_soc=100.0,
        ev_load_in_house_load=None,
        intelligent_slot_evidence={"whole_home_extra_start_transition": True},
    )
    for config in (
        _approved_config(),
        _approved_config(site_import_limit_kw=14.5),
    ):
        state = regular_overnight_grid_supply(
            snap, _regular_plan(), config, verified_overnight_hold=True
        )
        assert state.desired_min_soc_percent == 100.0
        assert state.desired_charge_power_kw == 0.0
        assert state.desired_work_mode == "Self Use"
        assert not state.desired_grid_export_allowed
    for changes in (
        {"grid_import_kw": 18.5},
        {"source_age_seconds": {}},
        {"grid_import_kw": 17.0, "battery_power_kw": 2.0},
    ):
        state = regular_overnight_grid_supply(
            replace(snap, **changes),
            _regular_plan(),
            _approved_config(),
            verified_overnight_hold=True,
        )
        assert state.desired_charge_power_kw == 0.0
        assert not state.plan_safe
    assert (
        shared_cheap_charge_kw(
            snap,
            requested_kw=7.0,
            max_charge_kw=7.0,
            site_limit_kw=14.5,
            non_charge_demand_kw=3.691,
            observed_grid_kw=3.618,
            ev_active=True,
            reserve_kw=0.75,
        )
        == 0.0
    )


def test_included_meter_mismatch_can_retain_only_coherent_existing_charge():
    reason = {}
    sample = _snapshot(
        off_peak=True,
        ev_load_in_house_load=True,
        house_load_kw=7.45,
        grid_import_kw=12.6,
        battery_power_kw=-5.0,
    )
    params = {"regular_overnight": True, "reason_out": reason}
    assert _ceiling(sample, **params) == pytest.approx(2.45)
    state = regular_overnight_grid_supply(sample, _regular_plan(), _approved_config())
    assert state.desired_charge_power_kw == pytest.approx(2.45)
    assert not state.desired_grid_export_allowed
    assert state.desired_min_soc_percent == 100.0
    assert reason["reason"] == (
        "ev_exceeds_reported_house_load_bounded_existing_charge_retention"
    )
    assert _ceiling(replace(sample, grid_import_kw=18.5), **params) == 0.0
    for changed in (
        {"house_load_kw": 7.0},
        {"battery_power_kw": 0.0},
        {"ev_charging": False},
        {"stale_fields": ("ev_status",)},
        {"ev_power_age_seconds": 31.0},
        {"off_peak": False},
        {
            "source_age_seconds": {
                "grid_import_kw": 17.0,
                "house_load_kw": 5.0,
                "battery_power_kw": 5.0,
            }
        },
    ):
        assert _ceiling(replace(sample, **changed), **params) is None
    assert _ceiling(sample, requested_kw=1.0, **params) == 1.0
    assert _ceiling(sample, max_charge_kw=1.0, **params) == 1.0
    assert _ceiling(sample) is None


def test_ct_supported_retention_reserves_full_ramp_and_meter_difference():
    sample = _snapshot(
        off_peak=True,
        ev_load_in_house_load=True,
        house_load_kw=7.2,
        grid_import_kw=12.8,
        grid_export_kw=0.0,
        battery_power_kw=-5.0,
    )
    reason = {}
    params = {"regular_overnight": True, "reason_out": reason}
    # 18.4 - (7.8 + 7.6) - 0.75 - 0.6
    assert _ceiling(sample, **params) == pytest.approx(1.65)
    assert "ct_corroborated" in reason["reason"]
    state = regular_overnight_grid_supply(sample, _regular_plan(), _approved_config())
    assert state.desired_charge_power_kw == pytest.approx(1.65)
    assert state.desired_min_soc_percent == 100
    assert not state.desired_grid_export_allowed
    for changed in (
        {"grid_import_kw": 12.6},
        {"grid_import_kw": 13.1},
        {"grid_export_kw": 0.1},
        {"grid_export_kw": None},
        {"ev_power_age_seconds": 16.0},
        {"ev_charging": False},
        {"ev_connected": False},
        {"stale_fields": ("battery_power_kw",)},
        {"battery_power_kw": 0.0},
        {"off_peak": False},
    ):
        assert _ceiling(replace(sample, **changed), **params) is None
    assert _ceiling(sample, requested_kw=0.5, **params) == 0.5
    light = replace(sample, grid_import_kw=8.2, battery_power_kw=-0.4)
    assert _ceiling(light, **params) == pytest.approx(0.4)


def test_corroborated_excursion_retains_only_existing_overnight_charge():
    sample = _snapshot(
        off_peak=True,
        cheap_period_confirmed=True,
        ev_power_kw=7.484,
        ev_power_age_seconds=8.9,
        ev_load_in_house_load=True,
        house_load_kw=7.852,
        battery_power_kw=-2.088,
        grid_import_kw=10.023,
        grid_export_kw=0.0,
    )

    def limit(row, **kwargs):
        return _ceiling(row, maximum_ev_kw=7.4, regular_overnight=True, **kwargs)

    assert limit(sample) == pytest.approx(2.088)
    assert limit(sample, requested_kw=1.0) == 1.0
    assert limit(sample, non_charge_demand_kw=17.0) == pytest.approx(0.65)
    assert _ceiling(sample, maximum_ev_kw=7.4) is None
    assert limit(sample, verified_reward_hour=True) is None
    for bad in (
        replace(sample, ev_power_kw=7.491),
        replace(sample, grid_import_kw=9.0),
        replace(sample, house_load_kw=7.1),
        replace(sample, battery_power_kw=0.0),
        replace(sample, ev_power_age_seconds=16.0),
        replace(sample, ev_charging=False),
        replace(sample, grid_export_kw=0.1),
        replace(sample, stale_fields=("ev_status",)),
        replace(sample, cheap_period_confirmed=False),
    ):
        assert limit(bad) is None
