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


def test_morning_discharge_gap_reconciles_house_reserve_and_slot_profile():
    plan = {
        "total_discharge_ledger_active": True,
        "total_discharge_required_kwh": 40.154,
        "planned_total_battery_discharge_kwh": 26.755,
        "total_discharge_unallocated_kwh": 13.398,
        "physical_ac_export_budget_applied": True,
        "physical_ac_export_budget_removed_kwh": 0.001,
        "physical_ac_export_budget_kwh": 15.033,
        "physical_house_allocation_cap_ac_kwh": 25.121,
        "predicted_house_battery_discharge_kwh": 11.722,
        "planned_battery_export_kwh": 15.033,
        "physical_house_budget_evidence": {"available": True},
        "power_down_reserved_discharge_credit_kwh": 0.0,
    }
    report = total_discharge_gap_breakdown(plan)
    comparison = report["reserve_vs_slot_profile"]
    assert comparison["unused_house_allowance_ac_kwh"] == 13.399
    assert comparison["unused_export_budget_ac_kwh"] == 0.0
    assert comparison["remaining_unexplained_ac_kwh"] == 0.0
    assert comparison["may_release_reserve"] is False
    assert report["dispatch_authority"] is False

    for changed in (
        {"physical_house_budget_evidence": {"available": False}},
        {"physical_house_allocation_cap_ac_kwh": 12.0},
        {"power_down_reserved_discharge_credit_kwh": 1.0},
        {"forecast_path_scheduler_active": True},
        {"planned_battery_export_kwh": float("nan")},
    ):
        assert "reserve_vs_slot_profile" not in total_discharge_gap_breakdown(
            {**plan, **changed}
        )
