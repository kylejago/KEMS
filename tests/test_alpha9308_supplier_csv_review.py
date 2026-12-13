"""Review newly downloaded Octopus CSVs without rewriting historical evidence."""

from datetime import UTC, datetime, timedelta

import pytest
from kems_core.supplier_charges import SupplierChargeEvidence
from kems_core.supplier_csv_review import review_supplier_csv
from kems_core.supplier_intervals import SupplierIntervalLedger

NOW = datetime(2026, 11, 28, tzinfo=UTC)
START = NOW - timedelta(days=2)


def _rows(kind, start=START, count=48, charge=6.6):
    return [
        {
            "kind": kind,
            "start": (start + timedelta(minutes=30 * n)).isoformat(),
            "end": (start + timedelta(minutes=30 * (n + 1))).isoformat(),
            "kwh": 1.0,
            "charge_pence": charge,
            "standing_pence": 0.6,
        }
        for n in range(count)
    ]


def test_complete_gas_day_and_revised_electricity_are_separate():
    ledger = SupplierIntervalLedger()
    charges = SupplierChargeEvidence()
    old = _rows("electricity_import")
    ledger.ingest(old, source="octopus_integration", now=NOW)
    charges.ingest(old, source="octopus_integration", now=NOW)
    before = charges.dump()
    revised = _rows("electricity_import", charge=4.0)
    gas = _rows("gas", charge=8.4)
    changed, audit = review_supplier_csv(ledger, charges, revised + gas, now=NOW)
    assert changed
    assert audit["new_energy_intervals"] == 48
    assert audit["new_charge_intervals"] == 0
    assert audit["charge_conflicting_intervals"] == 48
    assert charges.dump() == before
    assert not ledger.conflicts
    assert ledger.complete_day_totals("gas") == {"2026-11-26": 48.0}
    assert audit["days"][0]["csv_minus_integration_pence"] == -124.8
    assert not audit["supplier_settlement_verified"]
    assert not audit["reward_or_roi_write_authorised_by_reference"]
    assert not review_supplier_csv(ledger, charges, revised + gas, now=NOW)[0]


def test_invalid_duplicate_is_atomic_and_partial_day_not_promoted():
    ledger = SupplierIntervalLedger()
    charges = SupplierChargeEvidence()
    rows = _rows("gas")
    with pytest.raises(ValueError):
        review_supplier_csv(
            ledger, charges, rows + [{**rows[0], "kwh": 2.0}], now=NOW
        )
    assert not ledger.rows
    changed, audit = review_supplier_csv(ledger, charges, rows[:-1], now=NOW)
    assert not changed
    assert not audit["days"][0]["complete"]
    assert not ledger.rows


def test_new_compatible_electricity_and_dst_day_are_accepted():
    ledger = SupplierIntervalLedger()
    charges = SupplierChargeEvidence()
    start = datetime(2026, 10, 24, 23, tzinfo=UTC)
    rows = _rows("electricity_export", start=start, count=50)
    changed, audit = review_supplier_csv(ledger, charges, rows, now=NOW)
    assert changed
    assert audit["days"][0]["expected_intervals"] == 50
    assert audit["new_energy_intervals"] == 50
    assert audit["new_charge_intervals"] == 50
    assert ledger.complete_day_totals("electricity_export") == {
        "2026-10-25": 50.0
    }
    assert not review_supplier_csv(ledger, charges, rows, now=NOW)[0]
