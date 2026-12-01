"""Qualified daytime floor must never inherit external Back-up/100%."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from kems_core.models import Snapshot
from kems_core.paid_idle_protection import bounded_paid_idle_protection_floor


def _sample(**overrides):
    data = {
        "timestamp": datetime.now(UTC),
        "ev_connected": True,
        "ev_charging": False,
        "ev_power_kw": 0.0,
        "ev_power_age_seconds": 5.0,
        "battery_soc": 92.0,
        "battery_power_kw": -2.128,
        "grid_import_kw": 3.069,
        "grid_export_kw": 0.0,
        "source_age_seconds": {
            "battery_soc": 5.0,
            "grid_import_kw": 5.0,
            "battery_power_kw": 5.0,
        },
    }
    data.update(overrides)
    return Snapshot(**data)


def _floor(sample, observed=100.0):
    return bounded_paid_idle_protection_floor(
        sample,
        observed_floor=observed,
        site_limit_kw=14.5,
        positive_is_discharge=True,
    )


def test_live_92_percent_hold_does_not_inherit_100_percent_baseline():
    sample = _sample()
    assert _floor(sample) == 93.0
    assert _floor(sample, observed=10.0) == 93.0
    assert _floor(replace(sample, battery_soc=93.0), observed=93.0) == 93.0


@pytest.mark.parametrize(
    "overrides",
    [
        {"ev_charging": True},
        {"ev_connected": None},
        {"ev_power_age_seconds": 61.0},
        {"ev_power_kw": 1.0},
        {"battery_soc": float("nan")},
        {"battery_soc": 10.0},
        {"source_age_seconds": {}},
        {"stale_fields": ("battery_soc",)},
        {"grid_export_kw": 1.0},
        {"grid_import_kw": 14.0, "battery_power_kw": 2.0},
    ],
)
def test_uncertain_or_overloaded_sample_cannot_authorise_live_hold(overrides):
    assert _floor(_sample(**overrides)) is None


def test_invalid_physical_floor_cannot_authorise_change():
    assert _floor(_sample(), observed=None) is None
    assert _floor(_sample(), observed=float("nan")) is None
