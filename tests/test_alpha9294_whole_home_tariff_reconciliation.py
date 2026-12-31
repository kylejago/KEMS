"""Whole-home price corrections must be matched to the original baseline."""

from datetime import UTC, date, datetime, timedelta

from kems_core.models import Snapshot
from kems_core.roi_history_reconciliation import project_bill_rows
from kems_core.supplier_charges import SupplierChargeEvidence
from kems_core.supplier_intervals import SupplierIntervalLedger
from kems_core.whole_home_tariff_reconciliation import (
    FORMAT,
    WholeHomeRateEvidence,
    merge_whole_home_review,
    review_whole_home_tariffs,
)

START = datetime(2026, 12, 5, 13, tzinfo=UTC)
END = START + timedelta(minutes=30)
NOW = START + timedelta(days=1)


def _reference():
    row = {
        "start": START.isoformat(),
        "end": END.isoformat(),
        "home_kwh": 1,
        "ev_kwh": 2,
        "home_rate_pence": 6.6,
        "ev_rate_pence": 6.6,
        "home_charge_pence": 6.6,
        "ev_charge_pence": 13.2,
    }
    evidence = WholeHomeRateEvidence()
    assert evidence.ingest({"format": FORMAT, "rows": [row]}, now=NOW)
    return evidence, row


def test_repricing_changes_both_sides_and_never_double_counts_discount():
    ref, row = _reference()
    energy = SupplierIntervalLedger()
    energy.ingest(
        [
            {
                "kind": "electricity_import",
                "start": row["start"],
                "end": row["end"],
                "kwh": 3,
            }
        ],
        source="octopus_csv",
        now=NOW,
    )
    history = [
        Snapshot(
            timestamp=START + timedelta(minutes=i * 5),
            current_import_rate=36,
            grid_import_kw=6,
            house_load_kw=8,
        )
        for i in range(7)
    ]
    native = {
        "2026-12-05": {
            "__data_complete": 1,
            "import_cost_pence": 108,
            "export_income_pence": 0,
            "actual_avoided_import_value_pence": 36,
            "actual_system_value_pence": 36,
        }
    }
    result = review_whole_home_tariffs(
        ref,
        SupplierChargeEvidence(),
        energy,
        native,
        history,
        now=NOW,
        commissioning_date=date(2026, 10, 1),
    )
    audit = merge_whole_home_review(
        {"applied": {}, "reviewed_pairs": {}, "withheld": {}}, result
    )
    assert audit["import_delta_pence"] == -88.2
    assert audit["whole_home_baseline_delta_pence"] == -117.6
    assert audit["actual_value_delta_pence"] == -29.4
    assert audit["whole_home_corrected_slots"] == [START.isoformat()]
    assert native["2026-12-05"]["import_cost_pence"] == 108
    native["2026-12-05"]["__data_complete"] = 0
    incomplete = review_whole_home_tariffs(
        ref,
        SupplierChargeEvidence(),
        energy,
        native,
        history,
        now=NOW,
        commissioning_date=date(2026, 10, 1),
    )
    assert incomplete["applied"] == result["applied"]
    assert not incomplete["day_evidence"]["2026-12-05"]["simulation_coverage_complete"]
    assert native["2026-12-05"]["__data_complete"] == 0
    gap = review_whole_home_tariffs(
        ref,
        SupplierChargeEvidence(),
        energy,
        native,
        history[::2],
        now=NOW,
        commissioning_date=date(2026, 10, 1),
    )
    assert not gap["applied"]
    assert gap["withheld"]["2026-12-05"] == "affected_half_hour_observation_gap"
    native["2026-12-05"]["actual_avoided_import_value_pence"] = 35
    assert not review_whole_home_tariffs(
        ref,
        SupplierChargeEvidence(),
        energy,
        native,
        history,
        now=NOW,
        commissioning_date=date(2026, 10, 1),
    )["applied"]


def test_split_rate_or_conflicting_reference_cannot_claim_uniform_tariff():
    ref, row = _reference()
    other = WholeHomeRateEvidence()
    assert not other.ingest(
        {
            "format": FORMAT,
            "rows": [{**row, "ev_rate_pence": 36, "ev_charge_pence": 72}],
        },
        now=NOW,
    )
    changed = {
        **row,
        "home_rate_pence": 7,
        "ev_rate_pence": 7,
        "home_charge_pence": 7,
        "ev_charge_pence": 14,
    }
    assert ref.ingest({"format": FORMAT, "rows": [changed]}, now=NOW)
    assert START.isoformat() in ref.conflicts


def _complete_supplier_day():
    ref, _ = _reference()
    energy = SupplierIntervalLedger()
    charges = SupplierChargeEvidence()
    midnight = START.replace(hour=0)
    rows = []
    for i in range(48):
        at = midnight + timedelta(minutes=30 * i)
        rows.append(
            {
                "kind": "electricity_import",
                "start": at.isoformat(),
                "end": (at + timedelta(minutes=30)).isoformat(),
                "kwh": 3 if at == START else 0,
                "charge_pence": 108 if at == START else 0,
            }
        )
    assert energy.ingest(rows, source="octopus_csv", now=NOW)
    assert charges.ingest(rows, source="octopus_integration", now=NOW)
    return ref, energy, charges, midnight


def test_supplier_bill_can_be_corrected_without_reconstructing_roi():
    ref, energy, charges, _ = _complete_supplier_day()
    native = {"2026-12-05": {"import_cost_pence": 109, "__data_complete": 0}}
    review = review_whole_home_tariffs(
        ref,
        charges,
        energy,
        native,
        [],
        now=NOW,
        commissioning_date=date(2026, 10, 1),
    )
    bill = review["supplier_bill"]
    assert bill["applied"]["2026-12-05"]["corrected_import_pence"] == 19.8
    assert not bill["baseline_rebuilt"]
    audit = merge_whole_home_review(
        {"applied": {}, "reviewed_pairs": {}, "withheld": {}}, review
    )
    assert audit["actual_value_delta_pence"] == 0
    rows = {START.date(): native["2026-12-05"]}
    assert project_bill_rows(rows, audit)[START.date()]["import_cost_pence"] == 19.8
    assert rows[START.date()]["import_cost_pence"] == 109
    native["2026-12-05"]["happy_hour_estimated_credit_pence"] = 1
    assert not review_whole_home_tariffs(
        ref, charges, energy, native, [], now=NOW, commissioning_date=date(2026, 10, 1)
    )["supplier_bill"]["applied"]


def test_independent_complete_demand_rebuild_uses_corrected_rate():
    ref, energy, charges, midnight = _complete_supplier_day()
    history = []
    for i in range(289):
        at = midnight + timedelta(minutes=i * 5)
        active = START <= at < END
        history.append(
            Snapshot(
                timestamp=at,
                house_load_kw=8 if active else 0,
                grid_import_kw=6 if active else 0,
                ev_charging=active,
                ev_power_kw=4 if active else 0,
                ev_load_in_house_load=True,
                current_import_rate=36,
            )
        )
    native = {
        "2026-12-05": {
            "import_cost_pence": 109,
            "actual_avoided_import_value_pence": 35,
            "export_income_pence": 0,
            "actual_system_value_pence": 35,
        }
    }
    review = review_whole_home_tariffs(
        ref,
        charges,
        energy,
        native,
        history,
        now=NOW,
        commissioning_date=date(2026, 10, 1),
    )
    audit = merge_whole_home_review(
        {"applied": {}, "reviewed_pairs": {}, "withheld": {}}, review
    )
    assert (
        review["supplier_bill"]["baseline_rebuilt"]["2026-12-05"][
            "rebuilt_baseline_pence"
        ]
        == 26.4
    )
    assert audit["actual_value_delta_pence"] == -28.4
    energy.conflicts.add(("electricity_import", midnight.isoformat()))
    assert not review_whole_home_tariffs(
        ref,
        charges,
        energy,
        native,
        history,
        now=NOW,
        commissioning_date=date(2026, 10, 1),
    )["supplier_bill"]["applied"]


def test_supplier_rounding_does_not_invalidate_low_import_baseline():
    ref, energy, charges, midnight = _complete_supplier_day()
    key = ("electricity_import", midnight.isoformat())
    energy.rows[key]["kwh"] = 0.001
    charge = charges.rows[(*key, "octopus_integration")]
    charge["kwh"] = 0.001
    charge["charge_pence"] = 0.04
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
            house_load_kw=1 if i < 6 else 0,
            ev_charging=False,
            ev_power_kw=0,
            current_import_rate=36,
        )
        for i in range(289)
    ]

    def review():
        return review_whole_home_tariffs(
            ref,
            charges,
            energy,
            native,
            history,
            now=NOW,
            commissioning_date=date(2026, 10, 1),
        )["supplier_bill"]

    from dataclasses import replace

    original = history[2]
    history[2] = replace(original, current_import_rate=None)
    rebuilt = review()
    assert rebuilt["baseline_coverage"]["2026-12-05"][
        "supplier_corroborated_tariff_slots"
    ] == [midnight.isoformat()]
    assert rebuilt["baseline_rebuilt"]["2026-12-05"]["rebuilt_baseline_pence"] == 18
    history[2] = original
    valid = review()
    assert valid["baseline_rebuilt"]["2026-12-05"]["rebuilt_baseline_pence"] == 18
    coverage = valid["baseline_coverage"]["2026-12-05"]
    assert coverage["supplier_charge_rounding_reconciled_slots"] == [
        midnight.isoformat()
    ]
    charge["charge_pence"] = 0.12
    rejected = review()
    assert not rejected["baseline_rebuilt"]
    assert (
        rejected["baseline_coverage"]["2026-12-05"][
            "rejected_seconds_by_reason_nonexclusive"
        ]["supplier_native_tariff_disagrees"]
        == 1800
    )

    coverage = rejected["baseline_coverage"]["2026-12-05"]
    assert coverage["rejected_seconds_by_exact_reason_combination"] == {
        "supplier_native_tariff_disagrees": 1800
    }
    assert coverage["tariff_disagreement_slots"][midnight.isoformat()] == {
        "supplier_meter_kwh": 0.001,
        "supplier_charge_pence": 0.12,
        "native_rates_pence": [36.0],
        "observed_regular_offpeak_states": ["None"],
        "observed_extra_slot_states": ["None"],
        "rejected_seconds": 1800,
    }
    assert coverage["rejected_observation_seconds"] == 1800
