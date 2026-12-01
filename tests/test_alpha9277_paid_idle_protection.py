"""Qualified daytime floor must never inherit external Back-up/100%."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from kems_core.models import Snapshot
from kems_core.paid_idle_protection import (
    bounded_paid_idle_protection_floor,
    retain_paid_idle_protection_floor,
)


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


def _retain(sample, floor=93.0):
    return retain_paid_idle_protection_floor(
        sample,
        observed_floor=floor,
        site_limit_kw=14.5,
        positive_is_discharge=True,
    )


def _unknown_ev(**overrides):
    values = {
        "ev_connected": None,
        "ev_charging": None,
        "ev_power_kw": None,
        "ev_power_age_seconds": None,
        "battery_soc": 93.0,
        "source_age_seconds": {
            "battery_soc": 5.0,
            "grid_import_kw": 5.0,
            "grid_export_kw": 5.0,
            "battery_power_kw": 5.0,
        },
    }
    values.update(overrides)
    return _sample(**values)


def test_existing_protective_floor_survives_missing_ev_evidence():
    assert _retain(_unknown_ev()) == 93.0
    assert _retain(_unknown_ev(), floor=95.0) == 95.0


@pytest.mark.parametrize(
    "overrides",
    [
        {"battery_soc": 94.0},
        {"battery_power_kw": 0.2},
        {"grid_import_kw": 15.0},
        {"grid_export_kw": 0.2},
        {"source_age_seconds": {}},
        {"stale_fields": ("battery_soc",)},
    ],
)
def test_unproven_physical_hold_cannot_be_retained(overrides):
    assert _retain(_unknown_ev(**overrides)) is None


def test_retention_never_invents_a_new_target():
    assert _retain(_unknown_ev(), floor=92.0) is None
    assert _retain(_unknown_ev(), floor=100.0) is None
    assert _retain(_unknown_ev(), floor=None) is None
