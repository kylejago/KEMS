"""Guard date-specific gas and bill evidence against extrapolation."""

from datetime import UTC, datetime

import pytest
from kems_core.supplier_gas_bill_review import (
    GAS_BILL_FORMAT,
    review_gas_bill_periods,
    project_reviewed_gas_days,
    review_gas_conversion_days,
)

NOW = datetime(2026, 12, 13, tzinfo=UTC)


def test_daily_cv_corroboration_is_local_and_rejects_mixed_rates():
    factor = 1.02264 / 3.6
    a = [(volume * factor * 38.7, volume) for volume in (0.1, 0.2, 0.3, 0.4)]
    b = [(volume * factor * 39.3, volume) for volume in (0.1, 0.2, 0.3, 0.4)]
    review = review_gas_conversion_days(
        {"2026-11-01": a, "2026-11-02": b, "2026-11-03": a[:2], "2026-11-04": a + b}
    )
    assert review["corroborated_dates"] == ["2026-11-01", "2026-11-02"]
    assert review["days"][0]["candidate_calorific_value"] == 38.7
    assert review["days"][1]["candidate_calorific_value"] == 39.3
    assert not review["future_or_other_day_conversion_approved"]


def test_billed_rounded_match_cannot_fill_missing_clock_change_intervals():
    period = {
        "reference": "bill-1",
        "start_date": "2026-10-25",
        "end_date_exclusive": "2026-10-27",
        "billed_kwh": 10.2,
        "billed_total_pence": 140,
        "billed_average_calorific_value": 38.7,
    }
    days = [
        {
            "kind": "gas",
            "date": "2026-10-25",
            "complete": False,
            "expected_intervals": 50,
            "intervals": 48,
            "csv_kwh": 5.151,
            "retained_meter_kwh": None,
        },
        {
            "kind": "gas",
            "date": "2026-10-26",
            "complete": True,
            "expected_intervals": 48,
            "intervals": 48,
            "csv_kwh": 5.0,
            "retained_meter_kwh": 5.1,
        },
    ]
    payload = {"format": GAS_BILL_FORMAT, "periods": [period]}
    result = review_gas_bill_periods(payload, days, now=NOW)
    row = result["periods"][0]
    assert row["rounded_bill_total_matches_observed_csv"]
    assert not row["complete_interval_coverage"]
    assert row["missing_intervals_in_observed_days"] == 2
    assert row["retained_comparable_kwh"] == 5.1
    assert not result["roi_or_ledger_write_authorised"]
    with pytest.raises(ValueError):
        review_gas_bill_periods(
            {**payload, "periods": [period, {**period, "reference": "bill-2"}]},
            days,
            now=NOW,
        )


def test_dated_conversion_requires_complete_matching_bill_period():
    day = "2026-11-01"
    factor = 1.02264 / 3.6
    pairs = [(v * factor * 38.7, v) for v in (0.1, 0.2, 0.3, 0.4)]
    csv = {"gas_date_specific_conversion": review_gas_conversion_days({day: pairs})}
    period = {
        "start_date": day,
        "end_date_exclusive": "2026-11-02",
        "complete_interval_coverage": True,
        "rounded_bill_total_matches_observed_csv": True,
        "billed_average_calorific_value": 38.7,
    }
    bill = {"periods": [period]}
    result = project_reviewed_gas_days({}, csv, bill)
    assert len(result["dated_conversion_bill_overlap"]) == 1
    assert result["native_ledger_unchanged"]
    period["complete_interval_coverage"] = False
    assert not project_reviewed_gas_days({}, csv, bill)["dated_conversion_bill_overlap"]
