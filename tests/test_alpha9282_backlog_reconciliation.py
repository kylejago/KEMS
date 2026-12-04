"""Alpha9.282: final fixed forecast replay and evidence reporting."""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from kems_core.roi_reward_audit import build_reward_audit
from kems_core.supplier_charges import historical_charge_adjustment_preview

ROOT = Path(__file__).parents[1] / "custom_components" / "kems"
SPEC = importlib.util.spec_from_file_location(
    "kems_guarded_replay", ROOT / "agile_physical_export_budget.py"
)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def _basis():
    middle = NOW + timedelta(minutes=30)
    end = NOW + timedelta(hours=1)
    return {
        "generated_at": NOW.isoformat(),
        "deadline": end.isoformat(),
        "capacity_kwh": 10,
        "initial_soc_percent": 50,
        "house_floor_percent": 10,
        "export_floor_percent": 15,
        "charge_efficiency": 1,
        "discharge_efficiency": 1,
        "max_charge_kw": 7,
        "export_limit_kw": 7,
        "fallback_house_kw": 0,
        "excluded_event_window": False,
        "segments": [
            {
                "start": NOW.isoformat(),
                "end": middle.isoformat(),
                "solar_kw": 0,
                "battery_kw": 7,
            },
            {
                "start": middle.isoformat(),
                "end": end.isoformat(),
                "solar_kw": 4,
                "battery_kw": 3,
            },
        ],
    }


def _slot(amount):
    return {
        "valid_from": NOW.isoformat(),
        "valid_to": (NOW + timedelta(minutes=30)).isoformat(),
        "planned_battery_export_kwh": amount,
    }


def test_fixed_final_path_replays_solar_after_export():
    result = MODULE.replay_final_forecast_path(_basis(), [_slot(2)], now=NOW)
    assert result["status"] == "guarded_chronological_forecast_replay"
    assert result["guarded_conditional_ending_soc_percent"] == 50
    assert result["minimum_model_soc_percent"] == 30
    assert result["forecast_solar_stored_kwh"] == 2
    assert result["dispatch_authority"] == "unchanged"
    assert not result["arrival_guaranteed"]


@pytest.mark.parametrize(
    "change,reason",
    [
        (
            lambda b: b.update(excluded_event_window=True),
            "reserved_event_discharge_requires_separate_path",
        ),
        (
            lambda b: b["segments"].pop(),
            "incomplete_deadline_coverage",
        ),
        (
            lambda b: b.update(initial_soc_percent=20),
            "export_floor_not_met_in_model",
        ),
    ],
)
def test_fixed_path_withholds_unproven_results(change, reason):
    basis = _basis()
    change(basis)
    result = MODULE.replay_final_forecast_path(basis, [_slot(2)], now=NOW)
    assert result["status"] == "unavailable"
    assert result["reason"] == reason
    assert "guarded_conditional_ending_soc_percent" not in result


def test_fixed_path_rejects_overlapping_or_over_capacity_slots():
    assert (
        MODULE.replay_final_forecast_path(_basis(), [_slot(2), _slot(1)], now=NOW)[
            "reason"
        ]
        == "overlapping_final_slots"
    )
    assert (
        MODULE.replay_final_forecast_path(_basis(), [_slot(4)], now=NOW)["reason"]
        == "final_slot_exceeds_model_capacity"
    )


def test_reward_recovery_counts_completed_events_before_display_limit():
    bookings = [
        {
            "booking_source": "octopus_joined_events",
            "event_id": str(i),
            "start": (NOW + timedelta(hours=i)).isoformat(),
            "end": (NOW + timedelta(hours=i + 1)).isoformat(),
        }
        for i in (-3, -2, 1)
    ]
    report = build_reward_audit(
        {}, {}, bookings, [], now=NOW, commissioning_date=NOW.date(), max_entries=1
    )
    recovery = report["completed_event_recovery"]
    assert recovery["unresolved_count"] == 2
    assert recovery["events_omitted"] == 1
    assert recovery["counts"]["happy_hour"]["missing_valued_receipt_or_baseline"] == 2


def test_charge_preview_provenance_does_not_authorise_adjustment():
    audit = historical_charge_adjustment_preview(
        {
            "kinds": {
                "electricity_import": {
                    "daily_charge_audit": [
                        {
                            "date": "2026-12-03",
                            "recorded_pence": 100,
                            "supplier_estimate_pence": 110,
                            "csv_priced_intervals": 0,
                            "integration_estimated_intervals": 48,
                        }
                    ]
                }
            }
        }
    )
    row = audit["days"]["2026-12-03"]["import_cost_pence"]
    assert row["price_evidence_basis"] == "integration_estimate_only"
    assert row["requires_gross_charge_basis_review"]
    assert audit["price_evidence_day_counts"]["import_cost_pence"] == {
        "integration_estimate_only": 1
    }
    assert not audit["roi_or_ledger_write_authorised"]
