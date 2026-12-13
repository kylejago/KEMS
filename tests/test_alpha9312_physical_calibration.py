"""Raw history is observational, not a new physical control or billing source."""

from datetime import UTC, datetime, timedelta

import pytest
from kems_core.historical_physical_calibration import (
    FORMAT,
    review_physical_calibration,
)

START = datetime(2026, 12, 7, 0, tzinfo=UTC)
NOW = START + timedelta(days=2)
SOURCES = {
    "battery_power": "sensor.power",
    "battery_soc": "sensor.soc",
    "import_total": "sensor.import_total",
    "export_total": "sensor.export_total",
}


def _payload():
    def series(key, unit, points):
        return {
            "entity_id": SOURCES[key],
            "unit": unit,
            "rows": [[at.isoformat(), value] for at, value in points],
        }

    counter = [
        (START - timedelta(minutes=1), 100),
        (START + timedelta(minutes=1), 100.1),
        (START + timedelta(hours=23, minutes=59), 110),
        (START + timedelta(days=1, minutes=1), 110.1),
    ]
    return {
        "format": FORMAT,
        "source": "ha_history_state_export",
        "series": {
            "battery_power": series(
                "battery_power",
                "kW",
                [(START + timedelta(minutes=i), -6) for i in range(101)],
            ),
            "battery_soc": series(
                "battery_soc",
                "%",
                [(START + timedelta(minutes=5 * i), 20 + i) for i in range(21)],
            ),
            "import_total": series("import_total", "kWh", counter),
            "export_total": series("export_total", "kWh", counter),
        },
    }


def _review(payload):
    return review_physical_calibration(
        payload,
        sources=SOURCES,
        supplier_days={
            "electricity_import": {"2026-12-07": 10},
            "electricity_export": {"2026-12-07": 11},
        },
        now=NOW,
    )


def test_calibration_uses_bounded_mid_soc_energy_and_counter_brackets():
    result = _review(_payload())
    assert result["battery"]["mid_soc_candidates"] == 1
    row = result["battery"]["overnight_windows"][0]
    assert row["sampled_charge_kwh"] == 10
    assert row["implied_sampled_kwh_per_soc_percent"] == 0.5
    assert not result["battery"]["capacity_or_efficiency_change_authorised"]
    assert result["import_counter"][0]["status"] == "supplier_within_candidate_bounds"
    assert result["export_counter"][0]["status"] == "supplier_outside_candidate_bounds"
    assert not result["meter_backfill_approved"]
    assert not result["hardware_write_authorised"]


def test_unknown_and_gap_prevent_calibration_and_counter_recovery():
    payload = _payload()
    payload["series"]["battery_power"]["rows"][50][1] = None
    payload["series"]["import_total"]["rows"][1][1] = None
    result = _review(payload)
    assert result["battery"]["mid_soc_candidates"] == 0
    assert result["import_counter"][0]["status"] == "unknown_or_decreasing_counter"
    payload["series"]["export_total"]["entity_id"] = "sensor.other"
    with pytest.raises(ValueError):
        _review(payload)
