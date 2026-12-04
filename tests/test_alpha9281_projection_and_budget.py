"""Alpha9.281: stable projection inputs and advisory discharge accounting."""

from datetime import date

from kems_core.agile_plan_budget_reconciliation import total_discharge_gap_breakdown
from kems_core.roi import recent_recorded_export_yield


def test_export_yield_uses_prior_days_and_energy_weights():
    rows = {
        "2026-11-30": {"grid_export_kwh": 2, "export_income_pence": 80},
        "2026-12-01": {"grid_export_kwh": 8, "export_income_pence": 160},
        "2026-12-02": {"grid_export_kwh": 10, "export_income_pence": 300},
        "2026-12-04": {"grid_export_kwh": 100, "export_income_pence": 99999},
        "2026-11-01": {"grid_export_kwh": 100, "export_income_pence": 99999},
        "2026-12-03": {"grid_export_kwh": float("nan"), "export_income_pence": 1},
    }
    assert recent_recorded_export_yield(
        rows, today=date(2026, 12, 4), commissioning_date=date(2026, 9, 12)
    ) == (27.0, 3)


def test_projection_refuses_insufficient_or_precommissioning_history():
    rows = {"2026-12-01": {"grid_export_kwh": 5, "export_income_pence": 100}}
    assert recent_recorded_export_yield(
        rows, today=date(2026, 12, 4), commissioning_date=date(2026, 12, 2)
    ) == (None, 0)
    assert recent_recorded_export_yield(
        rows, today=date(2026, 12, 4), commissioning_date=date(2026, 9, 12)
    ) == (None, 1)


def test_final_discharge_gap_separates_physical_budget_cut():
    report = total_discharge_gap_breakdown(
        {
            "total_discharge_ledger_active": True,
            "total_discharge_required_kwh": 23.292,
            "planned_total_battery_discharge_kwh": 16.811,
            "total_discharge_unallocated_kwh": 6.481,
            "physical_ac_export_budget_applied": True,
            "physical_ac_export_budget_removed_kwh": 6.081,
            "power_down_reserved_discharge_credit_kwh": 0.0,
        }
    )
    assert report["calculated_shortfall_kwh"] == 6.481
    assert report["reported_shortfall_matches"] is True
    assert report["physical_ac_budget_removed_kwh"] == 6.081
    assert report["remaining_shortfall_after_budget_cut_attribution_kwh"] == 0.4
    assert report["dispatch_authority"] is False


def test_event_and_solar_path_do_not_claim_recoverable_discharge():
    plan = {
        "total_discharge_ledger_active": True,
        "total_discharge_required_kwh": 23.292,
        "planned_total_battery_discharge_kwh": 16.811,
        "total_discharge_unallocated_kwh": 0.4,
        "physical_ac_export_budget_applied": True,
        "physical_ac_export_budget_removed_kwh": 6.081,
        "power_down_reserved_discharge_credit_kwh": 4.0,
        "forecast_path_scheduler_active": True,
    }
    report = total_discharge_gap_breakdown(plan)
    assert report["reported_shortfall_matches"] is False
    assert report["physical_ac_budget_removed_kwh"] == 6.081
    assert report["remaining_shortfall_after_budget_cut_attribution_kwh"] is None
    assert report["power_down_reserved_discharge_credit_kwh"] == 4.0
    assert report["dispatch_authority"] is False
