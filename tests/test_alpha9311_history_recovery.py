"""Bounded historical recovery must never invent EV or tariff observations."""

from datetime import UTC, date, datetime, timedelta

import pytest
from kems_core.historical_house_demand import FORMAT, HouseDemandHistory
from kems_core.models import Snapshot
from kems_core.supplier_gas_bill_review import project_reviewed_gas_days
from kems_core.whole_home_tariff_reconciliation import review_whole_home_tariffs

from test_alpha9294_whole_home_tariff_reconciliation import _complete_supplier_day

START = datetime(2026, 12, 5, 13, tzinfo=UTC)
NOW = START + timedelta(days=1)
ENTITY = "sensor.test_house"


def _reference(start, minutes, *, step=30):
    return {
        "format": FORMAT,
        "entity_id": ENTITY,
        "unit": "kW",
        "source": "ha_history_state_export",
        "rows": [
            [(start + timedelta(seconds=i)).isoformat(), 8]
            for i in range(0, minutes * 60 + 1, step)
        ],
    }


def test_house_history_requires_mapping_and_full_bounded_intervals():
    payload = _reference(START, 5)
    with pytest.raises(ValueError):
        HouseDemandHistory(payload, entity_id="other", now=NOW)
    history = HouseDemandHistory(payload, entity_id=ENTITY, now=NOW)
    assert history.energy(START, START + timedelta(minutes=5)) == pytest.approx(2 / 3)
    assert history.energy(START, START + timedelta(minutes=6)) is None
    payload["rows"][3][1] = None
    assert (
        HouseDemandHistory(payload, entity_id=ENTITY, now=NOW).energy(
            START, START + timedelta(minutes=5)
        )
        is None
    )
    coarse = HouseDemandHistory(
        _reference(START, 60, step=3600), entity_id=ENTITY, now=NOW
    )
    assert coarse.energy(START, START + timedelta(minutes=5)) is None


def test_recover_house_only_with_existing_ev_and_tariff_proof():
    ref, energy, charges, midnight = _complete_supplier_day()
    native = {
        "2026-12-05": {
            "import_cost_pence": 109,
            "actual_avoided_import_value_pence": 35,
            "export_income_pence": 0,
            "actual_system_value_pence": 35,
        }
    }
    history = [
        Snapshot(
            timestamp=midnight + timedelta(minutes=i * 5),
            house_load_kw=8 if 156 <= i < 162 else 0,
            grid_import_kw=6 if 156 <= i < 162 else 0,
            ev_charging=156 <= i < 162,
            ev_power_kw=4 if 156 <= i < 162 else 0,
            ev_load_in_house_load=True,
            current_import_rate=36,
        )
        for i in range(289)
    ]
    history[156].stale_fields = ["house_load_kw"]
    recovered = HouseDemandHistory(
        _reference(START, 5), entity_id=ENTITY, now=NOW
    )

    def review(reference):
        return review_whole_home_tariffs(
            ref,
            charges,
            energy,
            native,
            history,
            now=NOW,
            commissioning_date=date(2026, 10, 1),
            recovered_house=reference,
        )["supplier_bill"]

    assert not review(None)["baseline_rebuilt"]
    row = review(recovered)["baseline_rebuilt"]["2026-12-05"]
    assert row["rebuilt_baseline_pence"] == pytest.approx(26.4)
    assert row["recovered_house_seconds"] == 300
    history[156].stale_fields = ["house_load_kw", "ev_status"]
    assert not review(recovered)["baseline_rebuilt"]


def test_revised_gas_reporting_does_not_modify_native_or_allocate_bill():
    day = "2026-11-01"
    native = {"recent_days": [{"date": day, "kwh": 10.2}]}
    csv = {
        "status": "reviewed",
        "interval_differences_omitted": 0,
        "interval_differences": [
            {
                "kind": "gas",
                "start": day + "T00:00:00+00:00",
                "meter_conflict": True,
                "retained_kwh": 10.2,
                "csv_kwh": 10.0,
            }
        ],
        "days": [
            {
                "kind": "gas",
                "date": day,
                "complete": True,
                "retained_meter_kwh": 10.2,
                "csv_kwh": 10.0,
                "meter_conflicting_intervals": 1,
                "csv_estimated_charge_pence": 84,
                "csv_standing_pence": 28,
            }
        ],
    }
    bill = {
        "status": "reviewed",
        "periods": [
            {
                "start_date": day,
                "end_date_exclusive": "2026-11-02",
                "rounded_bill_total_matches_observed_csv": True,
                "missing_days": [],
                "partial_days": [],
            }
        ],
    }
    result = project_reviewed_gas_days(native, csv, bill)
    assert result["reviewed_revision_delta_kwh"] == -0.2
    assert result["recent_days"][0]["estimated_total_cost_pence"] == 112
    assert native["recent_days"][0]["kwh"] == 10.2
    bill["periods"][0]["partial_days"] = [day]
    assert not project_reviewed_gas_days(native, csv, bill)["reviewed_revised_days"]
