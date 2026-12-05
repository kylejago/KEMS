"""Alpha9.289: independent gross-rate proof, symmetric EV tariff basis."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from kems_core.models import ROIState
from kems_core.roi_history_reconciliation import (
    apply_historical_roi_projection,
    project_bill_rows,
    review_historical_roi_charges,
)
from kems_core.supplier_charges import SupplierChargeEvidence
from kems_core.supplier_intervals import SupplierIntervalLedger

NOW = datetime(2026, 12, 5, tzinfo=UTC)
DAY = NOW - timedelta(days=1)
LABEL = DAY.date().isoformat()


def _inputs():
    energy = SupplierIntervalLedger()
    charges = SupplierChargeEvidence()
    rows = []
    for index in range(48):
        start = DAY + timedelta(minutes=30 * index)
        for kind, kwh, rate in (
            ("electricity_import", 1.0, 20.0),
            ("electricity_export", 0.5, 30.0),
        ):
            rows.append(
                {
                    "kind": kind,
                    "start": start.isoformat(),
                    "end": (start + timedelta(minutes=30)).isoformat(),
                    "kwh": kwh,
                    "charge_pence": kwh * rate,
                }
            )
    energy.ingest(rows, source="octopus_integration", now=NOW)
    charges.ingest(rows, source="octopus_integration", now=NOW)
    history = [
        SimpleNamespace(
            timestamp=DAY + timedelta(minutes=30 * index),
            current_import_rate=20.0,
            current_export_rate=30.0,
            grid_import_kw=1.8,
            tariff_stale_fields=(),
            stale_fields=(),
        )
        for index in range(49)
    ]
    daily = {
        LABEL: {
            "import_cost_pence": 864.0,
            "export_income_pence": 600.0,
            "actual_avoided_import_value_pence": 300.0,
            "actual_system_value_pence": 900.0,
            "__data_complete": 1.0,
        }
    }
    return charges, energy, daily, history


def _review(inputs, **kwargs):
    return review_historical_roi_charges(
        *inputs,
        now=NOW,
        commissioning_date=DAY.date() - timedelta(days=1),
        **kwargs,
    )


def test_independent_rate_match_corrects_roi_and_bill_from_same_native_rows():
    inputs = _inputs()
    audit = _review(inputs)
    assert audit["applied"][LABEL] == {
        "import_cost_pence": 96.0,
        "export_income_pence": 120.0,
    }
    assert audit["actual_value_delta_pence"] == 24.0
    assert audit["ev_discount_roi_delta_pence"] == 0
    assert audit["supplier_settlement_verified"] is False
    actual = {DAY.date(): inputs[2][LABEL]}
    corrected = project_bill_rows(actual, audit)
    assert corrected[DAY.date()]["import_cost_pence"] == 960
    assert corrected[DAY.date()]["export_income_pence"] == 720
    assert actual[DAY.date()]["import_cost_pence"] == 864
    assert project_bill_rows(corrected, audit) == corrected
    roi = ROIState(
        system_installed=True,
        actual_value_created_total_gbp=750,
        actual_value_created_today_gbp=10,
        net_investment_gbp=20995,
    )
    result = apply_historical_roi_projection(roi, audit)
    assert result.actual_value_created_total_gbp == 750.24
    assert result.actual_value_created_today_gbp == 10
    assert result.actual_roi_percent == round(750.24 / 20995 * 100, 2)
    assert result.actual_payback_remaining_gbp == 20995 - 750.24
    assert roi.actual_value_created_total_gbp == 750
    assert _review(inputs) == audit


def test_negative_reconciliation_can_reduce_reported_roi():
    inputs = _inputs()
    inputs[2][LABEL]["export_income_pence"] = 800
    inputs[2][LABEL]["actual_system_value_pence"] = 1100
    audit = _review(inputs)
    assert audit["actual_value_delta_pence"] == -176
    roi = ROIState(
        system_installed=True,
        actual_value_created_total_gbp=750,
        net_investment_gbp=20995,
    )
    result = apply_historical_roi_projection(roi, audit)
    assert result.actual_value_created_total_gbp == 748.24
    assert result.actual_payback_remaining_gbp == 20995 - 748.24


@pytest.mark.parametrize(
    "case", ["missing_rate", "discounted_charge", "gross_mismatch"]
)
def test_import_charge_basis_must_be_proven_not_guessed(case):
    inputs = _inputs()
    if case == "missing_rate":
        inputs[3][0].current_import_rate = None
    elif case == "discounted_charge":
        key = ("electricity_import", DAY.isoformat(), "octopus_integration")
        inputs[0].rows[key]["charge_pence"] = 6.6
    else:
        inputs[2][LABEL]["import_cost_pence"] = 800
    audit = _review(inputs)
    assert "import_cost_pence" not in audit["applied"][LABEL]
    assert "import_cost_pence" in audit["withheld"][LABEL]
    assert audit["actual_value_delta_pence"] == 120


def test_ev_and_happy_hour_days_keep_separate_discount_without_gross_overlap():
    inputs = _inputs()
    audit = _review(inputs, ev_cost_buckets={DAY.isoformat(): {}})
    assert audit["applied"][LABEL] == {"export_income_pence": 120.0}
    assert "overlap" in audit["withheld"][LABEL]["import_cost_pence"]
    inputs[2][LABEL]["happy_hour_estimated_credit_pence"] = 50
    assert _review(inputs)["applied"] == audit["applied"]


def test_incomplete_native_roi_or_inconsistent_value_cannot_be_corrected():
    inputs = _inputs()
    inputs[2][LABEL]["__data_complete"] = 0.0
    assert _review(inputs)["applied"] == {}
    inputs[2][LABEL]["__data_complete"] = 1.0
    inputs[2][LABEL]["actual_system_value_pence"] = 999
    assert _review(inputs)["applied"] == {}


def test_changed_native_amount_is_not_overwritten_by_old_review():
    inputs = _inputs()
    audit = _review(inputs)
    actual = {DAY.date(): dict(inputs[2][LABEL], import_cost_pence=900)}
    assert project_bill_rows(actual, audit)[DAY.date()]["import_cost_pence"] == 900
