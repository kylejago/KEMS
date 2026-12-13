"""Regression tests for revised supplier reporting and bill credit candidates."""

from datetime import UTC, date, datetime, timedelta

from kems_core.models import Snapshot
from kems_core.supplier_charges import SupplierChargeEvidence
from kems_core.supplier_csv_review import review_supplier_csv
from kems_core.supplier_intervals import SupplierIntervalLedger
from kems_core.supplier_reward_bill_review import (
    BILL_FORMAT,
    review_happy_hour_bill_credits,
)
from kems_core.whole_home_tariff_reconciliation import (
    WholeHomeRateEvidence,
    review_whole_home_tariffs,
)

START = datetime(2026, 12, 5, 13, tzinfo=UTC)
NOW = START + timedelta(days=5)


def _row(start, kind, kwh, charge):
    return {
        "kind": kind,
        "start": start.isoformat(),
        "end": (start + timedelta(minutes=30)).isoformat(),
        "kwh": kwh,
        "charge_pence": charge,
    }


def test_revised_supplier_charge_qualifies_only_matching_historical_cheap_rate():
    ledger = SupplierIntervalLedger()
    charges = SupplierChargeEvidence()
    rows = [
        _row(
            START.replace(hour=0) + timedelta(minutes=30 * i),
            "electricity_import",
            3 if i == 26 else 0,
            108 if i == 26 else 0,
        )
        for i in range(48)
    ]
    ledger.ingest(rows, source="octopus_csv", now=NOW)
    charges.ingest(rows, source="octopus_csv", now=NOW)
    revised = [{**row, "charge_pence": 19.8} if row["kwh"] else row for row in rows]
    changed, audit = review_supplier_csv(ledger, charges, revised, now=NOW)
    assert not changed
    assert audit["charge_conflicting_intervals"] == 1
    assert audit["interval_differences"][0]["retained_charge_pence_by_source"] == {
        "octopus_csv": 108.0
    }
    native = {"2026-12-05": {"import_cost_pence": 108}}
    history = [
        Snapshot(
            timestamp=START,
            ev_charging=True,
            ev_power_kw=4.0,
            off_peak=False,
            intelligent_slot_evidence={
                "effective_fallback_offpeak_rate_pence": 6.6,
                "effective_fallback_day_rate_pence": 36.0,
            },
        )
    ]

    def review(records):
        return review_whole_home_tariffs(
            WholeHomeRateEvidence(),
            charges,
            ledger,
            native,
            records,
            now=NOW,
            commissioning_date=date(2026, 10, 1),
            revised_csv_rows=audit["revised_import_slots"],
        )

    qualified = review(history)
    assert qualified["revised_csv_qualified_slots"] == [START.isoformat()]
    assert (
        qualified["supplier_bill"]["applied"]["2026-12-05"]["corrected_import_pence"]
        == 19.8
    )
    assert not qualified["applied"]
    assert not review([])["revised_csv_qualified_slots"]
    native["2026-12-05"]["happy_hour_estimated_credit_pence"] = 50
    assert not review(history)["supplier_bill"]["applied"]
    assert (
        charges.rows[("electricity_import", START.isoformat(), "octopus_csv")][
            "charge_pence"
        ]
        == 108
    )


def test_gas_revisions_report_both_values_without_replacing_original():
    energy = SupplierIntervalLedger()
    charges = SupplierChargeEvidence()
    rows = [
        _row(START.replace(hour=0) + timedelta(minutes=30 * i), "gas", 1, 8)
        for i in range(48)
    ]
    energy.ingest(rows, source="octopus_csv", now=NOW)
    newer = [{**row, "kwh": 1.01} for row in rows]
    changed, audit = review_supplier_csv(energy, charges, newer, now=NOW)
    assert not changed
    assert audit["meter_conflicting_intervals"] == 48
    assert audit["days"][0]["retained_meter_kwh"] == 48
    assert audit["days"][0]["csv_kwh"] == 48.48
    assert energy.complete_day_totals("gas") == {"2026-12-05": 48}
    assert not audit["gas_volume_comparison"]["automatic_conversion_approved"]


def test_bill_posting_group_candidate_is_not_an_extra_roi_credit():
    energy = SupplierIntervalLedger()
    rows = [
        _row(
            START + timedelta(minutes=30 * i),
            "electricity_import",
            1,
            35 if i < 2 else 40,
        )
        for i in range(4)
    ]
    energy.ingest(rows, source="octopus_csv", now=NOW)
    entries = [
        {
            "type": "happy_hour",
            "booking_source": "octopus_joined_events",
            "event_id": str(i),
            "start": (START + timedelta(hours=i)).isoformat(),
            "end": (START + timedelta(hours=i + 1)).isoformat(),
            "estimated_reward_pence": 65,
        }
        for i in range(2)
    ]
    payload = {
        "format": BILL_FORMAT,
        "credits": [
            {"reference": "a", "posting_date": "2026-12-07", "credit_pence": 70},
            {"reference": "b", "posting_date": "2026-12-07", "credit_pence": 81},
        ],
    }
    result = review_happy_hour_bill_credits(
        payload, rows, energy, {"entries": entries}, now=NOW
    )
    assert result["billed_total_pence"] == 151
    assert result["candidate_billed_total_pence"] == 151
    assert result["candidate_groups"][0]["candidate_event_date"] == "2026-12-05"
    assert not result["supplier_settlement_allocated"]
    assert not result["roi_write_authorised"]
    energy.conflicts.add(("electricity_import", START.isoformat()))
    withheld = review_happy_hour_bill_credits(
        payload, rows, energy, {"entries": entries}, now=NOW
    )
    assert not withheld["candidate_groups"]
    assert len(withheld["unmatched_groups"]) == 1
