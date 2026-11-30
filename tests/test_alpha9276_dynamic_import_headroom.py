"""Higher-capacity charging candidate: real Snapshot, no hardware authority."""

from dataclasses import replace

import pytest
from kems_core.cheap_grid_policy import (
    limited_cheap_charge_kw,
    qualified_dynamic_ev_charge_kw,
)
from kems_core.models import Snapshot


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
