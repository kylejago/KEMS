"""Shared cheap-rate intent must never equate charge completion with expiry."""

import pytest
from kems_core.cheap_grid_policy import (
    apply_verified_cheap_grid_hold,
    limited_cheap_charge_kw,
)
from kems_core.models import ControlState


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
