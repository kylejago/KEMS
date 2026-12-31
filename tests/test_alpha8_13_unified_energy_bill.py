from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
KEMS_ROOT = ROOT / "custom_components" / "kems"
PACKAGE = "kems_alpha813_test"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# Load the HA-independent modules under a synthetic package so their relative
# imports work without importing custom_components.kems.__init__ (and therefore
# without requiring the full Home Assistant runtime in repository CI).
package = ModuleType(PACKAGE)
package.__path__ = [str(KEMS_ROOT)]
sys.modules[PACKAGE] = package

product_types = _load(f"{PACKAGE}.product_types", KEMS_ROOT / "product_types.py")
models = _load(f"{PACKAGE}.kems_core.models", KEMS_ROOT / "kems_core" / "models.py")
kems_core = ModuleType(f"{PACKAGE}.kems_core")
kems_core.__path__ = [str(KEMS_ROOT / "kems_core")]
kems_core.KEMSData = models.KEMSData
kems_core.ScenarioSummary = models.ScenarioSummary
kems_core.Snapshot = models.Snapshot
sys.modules[f"{PACKAGE}.kems_core"] = kems_core
energy_bill = _load(f"{PACKAGE}.energy_bill", KEMS_ROOT / "energy_bill.py")

_scenario = energy_bill._scenario
_strategy = energy_bill._strategy
ScenarioSummary = models.ScenarioSummary

EXPORT_TARIFF_TYPE_AGILE = product_types.EXPORT_TARIFF_TYPE_AGILE
EXPORT_TARIFF_TYPE_FIXED = product_types.EXPORT_TARIFF_TYPE_FIXED
EXPORT_TARIFF_TYPE_NONE = product_types.EXPORT_TARIFF_TYPE_NONE
SYSTEM_TYPE_KEMS = product_types.SYSTEM_TYPE_KEMS
SYSTEM_TYPE_LIVE_DATA = product_types.SYSTEM_TYPE_LIVE_DATA
SYSTEM_TYPES = product_types.SYSTEM_TYPES
export_tariff_type_from_options = product_types.export_tariff_type_from_options
normalise_system_type = product_types.normalise_system_type


def test_user_facing_products_are_live_data_and_kems_only() -> None:
    assert SYSTEM_TYPES == (SYSTEM_TYPE_LIVE_DATA, SYSTEM_TYPE_KEMS)
    for legacy in ("battery_solar", "full_kems", "full_kems_agile"):
        assert normalise_system_type(legacy) == SYSTEM_TYPE_KEMS


def test_legacy_product_choice_preserves_export_tariff_intent() -> None:
    assert (
        export_tariff_type_from_options({"system_type": "battery_solar"})
        == EXPORT_TARIFF_TYPE_NONE
    )
    assert (
        export_tariff_type_from_options({"system_type": "full_kems"})
        == EXPORT_TARIFF_TYPE_FIXED
    )
    assert (
        export_tariff_type_from_options({"system_type": "full_kems_agile"})
        == EXPORT_TARIFF_TYPE_AGILE
    )
    assert (
        export_tariff_type_from_options({"export_tariff_type": "agile"})
        == EXPORT_TARIFF_TYPE_AGILE
    )


def test_bill_equivalent_scenario_includes_standing_gas_and_supplier_credit() -> None:
    scenario = ScenarioSummary(
        key="kems_forecast",
        label="KEMS",
        ready=True,
        import_cost_pence=300.0,
        export_income_pence=500.0,
        power_down_income_pence=40.0,
        standing_charge_pence=60.0,
        energy_net_cost_pence=-240.0,
        total_cost_pence=-180.0,
        house_consumption_kwh=12.0,
        grid_import_kwh=20.0,
        grid_export_kwh=30.0,
    )
    gas = {
        "gas_available": True,
        "gas_usage_cost_pence": 70.0,
        "gas_standing_charge_pence": 30.0,
        "gas_total_cost_pence": 100.0,
        "gas_usage_kwh": 8.0,
    }
    result = _scenario(scenario, gas)
    assert result["electricity_import_cost_pence"] == 300.0
    assert result["electricity_standing_charge_pence"] == 60.0
    assert result["electricity_export_income_pence"] == 500.0
    assert result["supplier_energy_credit_pence"] == 40.0
    assert result["electricity_total_cost_pence"] == -180.0
    assert result["gas_total_cost_pence"] == 100.0
    assert result["total_energy_cost_pence"] == -80.0
    assert result["battery_wear_included"] is False


def test_agile_bill_reconciliation_uses_producer_bill_not_battery_wear() -> None:
    day = date(2026, 8, 24)
    rows = [
        {
            "import_cost_pence": 144.39,
            "export_income_pence": 814.09,
            "energy_net_cost_pence": -616.0,
            "economic_net_cost_pence": -529.82,
            "grid_import_kwh": 41.335,
            "grid_export_kwh": 45.198,
            "house_load_kwh": 16.19,
        }
    ]
    gas = {
        "gas_available": True,
        "gas_usage_cost_pence": 80.0,
        "gas_standing_charge_pence": 30.0,
        "gas_total_cost_pence": 110.0,
    }
    result = _strategy(
        rows,
        {day},
        gas,
        {day: 53.70},
        53.70,
        "Agile export optimisation",
    )
    assert result["electricity_standing_charge_pence"] == 53.70
    assert result["supplier_energy_credit_pence"] == 0.0
    assert result["electricity_total_cost_pence"] == -616.0
    assert result["total_energy_cost_pence"] == -506.0
    assert result["battery_wear_included"] is False


def test_alpha8_13_bill_contract_survives_coordinated_successor_releases() -> None:
    manifest = json.loads((ROOT / "custom_components/kems/manifest.json").read_text())
    bundle = json.loads((ROOT / "release/kems-bundle.template.json").read_text())
    assert manifest["version"].startswith(("0.8.0-alpha8.", "0.9.0-alpha9."))
    assert (
        str(manifest["version"]).startswith("0.9.0-alpha9")
        or int(manifest["version"].rsplit(".", 1)[1]) >= 13
    )
    assert bundle["components"]["panel"]["version"] == "0.9.0-alpha9-panel.4"
    for key in ("property_web", "pi_agent", "public_web"):
        assert str(bundle["components"][key]["version"]).startswith(
            ("0.8.0-alpha8-web.", "0.9.0-alpha9-web.", "0.9.0-alpha9-public.")
        )


def test_dashboard_and_web_contract_use_one_canonical_bill_state() -> None:
    presentation = (
        ROOT / "custom_components/kems/energy_bill_presentation.py"
    ).read_text()
    hygiene = (ROOT / "custom_components/kems/recorder_hygiene.py").read_text()
    init_source = (ROOT / "custom_components/kems/__init__.py").read_text()
    assert "sensor.kems_energy_cost_comparison" in presentation
    assert "Total energy cost by period — Live Data vs KEMS" in presentation
    assert "Battery wear is deliberately excluded" in presentation
    assert "install_energy_bill_dashboard_patch()" in init_source
    assert (
        "from .energy_bill_presentation import _payload as energy_bill_payload"
        in hygiene
    )
    assert "class KEMSEnergyCostComparisonSensor" in hygiene
    assert 'super().__init__(coordinator, "energy_cost_comparison")' in hygiene
    assert "_unrecorded_attributes = ENERGY_COST_UNRECORDED_ATTRIBUTES" in hygiene
    assert "install_alpha916_recorder_hygiene()" in init_source
    assert "async_setup_energy_bill_state(hass, entry, coordinator)" not in init_source


NOW = datetime(2026, 12, 5, 17, tzinfo=UTC)


def _reward(start, pence, *, awarded):
    return {
        "day": start.date().isoformat(),
        "start": start.isoformat(),
        "end": (start + timedelta(hours=1)).isoformat(),
        "pence": pence,
        "supplier_settled": awarded,
        "basis": (
            "supplier_awarded_octopoints"
            if awarded
            else "meter_supported_supplier_interval_power_down_bonus"
        ),
    }


def test_power_down_award_replaces_estimate_by_window_and_keeps_other_event():
    start = NOW - timedelta(hours=4)
    receipts = {
        "old": _reward(start, 100, awarded=False),
        "provider": _reward(start, 80, awarded=True),
        "other": _reward(start + timedelta(hours=2), 25, awarded=False),
        "future": _reward(NOW, 900, awarded=True),
    }
    assert energy_bill._power_down_by_day(receipts, NOW) == {NOW.date(): [80, 25]}


def _bill_inputs():
    day = NOW.date()
    row = {
        "import_cost_pence": 598,
        "export_income_pence": 43,
        "gas_cost_pence": 99,
        "happy_hour_estimated_credit_pence": 40,
        "happy_hour_credited_import_kwh": 1.2,
    }
    data = SimpleNamespace(
        snapshot=SimpleNamespace(electricity_standing_charge=56),
        gas=SimpleNamespace(standing_charge_pence=30),
    )
    return [row], {day}, {}, {}, data, True


def test_actual_net_bill_includes_all_supported_adjustments_once():
    args = _bill_inputs()
    result = energy_bill._live(
        *args,
        power_down_awarded_pence=80,
        power_down_estimated_pence=25,
        ev_discount_pence=60,
        ev_discount_pending_pence=12,
    )
    assert result["electricity_import_cost_pence"] == 598
    assert result["electricity_effective_import_cost_pence"] == 498
    assert result["electricity_export_income_pence"] == 43
    assert result["power_down_reward_pence"] == 105
    assert result["power_down_awarded_pence"] == 80
    assert result["power_down_estimated_pence"] == 25
    assert result["electricity_total_cost_pence"] == 611
    assert result["total_energy_cost_pence"] == 710
    assert result["electricity_effective_total_cost_pence"] == 406
    assert result["total_energy_effective_cost_pence"] == 505
    assert result["electricity_standing_estimated_days"] == 1
    assert result["ev_discount_pending_pence"] == 12
    assert result["net_cost_supplier_settled"] is False
    assert args[0][0]["import_cost_pence"] == 598


def _ev_inputs():
    start = NOW - timedelta(minutes=30)
    records = [
        SimpleNamespace(
            timestamp=start + timedelta(minutes=minutes),
            grid_import_kw=6.0,
            house_load_kw=7.0,
            current_import_rate=36.0,
            off_peak=False,
            cheap_period_confirmed=False,
            saving_session_active=False,
            stale_fields=(),
            tariff_stale_fields=(),
        )
        for minutes in (0, 10, 20, 30)
    ]
    buckets = {
        start.isoformat(): {
            "last_end": (start + timedelta(minutes=20)).isoformat(),
            "covered_seconds": 600,
            "estimated_candidate_ev_kwh": 1.0,
            "day_rate_comparison_pence": 36.0,
            "estimated_ev_charge_pence": 6.6,
        }
    }
    actual = {NOW.date(): {"import_cost_pence": 108.0}}
    return actual, records, buckets, NOW


def test_ev_only_discount_matches_day_rate_gross_and_does_not_reprice_house():
    applied, pending = energy_bill._ev_discount_by_day(*_ev_inputs(), paid_export=True)
    assert round(applied[NOW.date()], 2) == 29.4
    assert pending[NOW.date()] == 0


def test_ev_discount_pending_when_gross_already_adjusted_or_rate_changed():
    actual, records, buckets, now = _ev_inputs()
    actual[NOW.date()]["import_cost_pence"] = 78.6
    applied, pending = energy_bill._ev_discount_by_day(
        actual, records, buckets, now, paid_export=True
    )
    assert applied == {}
    assert round(pending[NOW.date()], 2) == 29.4
    actual[NOW.date()]["import_cost_pence"] = 108
    records[0].off_peak = True
    records[1].off_peak = True
    records[2].off_peak = True
    applied, _ = energy_bill._ev_discount_by_day(
        actual, records, buckets, now, paid_export=True
    )
    assert applied == {}


def test_ev_and_happy_hour_overlap_cannot_double_credit():
    actual, records, buckets, now = _ev_inputs()
    actual[NOW.date()]["happy_hour_estimated_credit_pence"] = 20
    receipt = {
        "start": (NOW - timedelta(hours=1)).isoformat(),
        "end": NOW.isoformat(),
        "credit_pence": 20,
        "completed": True,
    }
    applied, pending = energy_bill._ev_discount_by_day(
        actual,
        records,
        buckets,
        now,
        paid_export=True,
        happy_hour_receipts=[receipt],
    )
    assert applied == {}
    assert round(pending[NOW.date()], 2) == 29.4
    receipt["start"] = (NOW - timedelta(hours=2)).isoformat()
    receipt["end"] = (NOW - timedelta(hours=1)).isoformat()
    applied, pending = energy_bill._ev_discount_by_day(
        actual,
        records,
        buckets,
        now,
        paid_export=True,
        happy_hour_receipts=[receipt],
    )
    assert round(applied[NOW.date()], 2) == 29.4
    assert pending[NOW.date()] == 0


def test_missing_gas_does_not_invent_complete_net_total():
    args = _bill_inputs()
    result = energy_bill._live(*args[:-1], False, power_down_awarded_pence=80)
    assert result["total_energy_effective_cost_pence"] is None
    assert result["electricity_effective_total_cost_pence"] == 491


def test_ev_discount_is_matched_on_both_sides_without_creating_roi():
    actual, records, buckets, now = _ev_inputs()
    actual[NOW.date()]["actual_avoided_import_value_pence"] = 18.0
    for row in records:
        row.ev_charging = True
        row.ev_power_kw = 6.0
        row.ev_power_age_seconds = 10.0
        row.shared_bus_ev_audit = {
            "status": "net_allocation_consistent",
            "site_load_kw": 7.0,
            "ev_power_kw": 6.0,
        }
    baseline = {}
    applied, _ = energy_bill._ev_discount_by_day(
        actual,
        records,
        buckets,
        now,
        paid_export=True,
        matched_baseline_discounts=baseline,
    )
    assert baseline == applied
    assert round(baseline[NOW.date()], 2) == 29.4
    # Unknown EV membership does not justify attributing a difference to KEMS.
    for row in records:
        row.shared_bus_ev_audit = {}
    baseline = {}
    applied, _ = energy_bill._ev_discount_by_day(
        actual,
        records,
        buckets,
        now,
        paid_export=True,
        matched_baseline_discounts=baseline,
    )
    assert baseline == {}
    assert round(applied[NOW.date()], 2) == 29.4


def test_history_uses_matched_house_demand_and_credits_exactly_once():
    args = _bill_inputs()
    row = args[0][0]
    row.update(
        __data_complete=1,
        actual_avoided_import_value_pence=202,
        actual_system_value_pence=245,
        house_consumption_kwh=31,
        grid_import_kwh=28,
        grid_export_kwh=3,
    )
    live = energy_bill._live(
        *args,
        power_down_awarded_pence=80,
        power_down_estimated_pence=25,
        ev_discount_pence=60,
    )
    live["ev_matched_no_system_discount_pence"] = 60
    result = energy_bill._history_comparison([row], 1, live, ongoing=False)
    assert result == dict(
        status="matched",
        gross_pence=955,
        effective_pence=895,
        grid_import_kwh=31,
        grid_export_kwh=0,
        gross_saving_pence=245,
        total_saving_pence=390,
    )
    assert energy_bill._history_comparison([row], 2, live, ongoing=False) == {
        "status": "partial"
    }
    for bad in (
        {"__data_complete": 0},
        {"actual_system_value_pence": 0},
        {"import_cost_pence": float("nan")},
    ):
        assert "total_saving_pence" not in energy_bill._history_comparison(
            [row | bad], 1, live, ongoing=False
        )
    live["ev_unmatched_baseline_discount_pence"] = 20
    assert energy_bill._history_comparison([row], 1, live, ongoing=True) == {
        "status": "unverified"
    }


def test_history_subset_keeps_full_live_and_compares_identical_days():
    rows, _, _, _, data, _ = _bill_inputs()
    data.gas.available = True
    data.last_power_down = SimpleNamespace(available=False)
    data.scenarios = SimpleNamespace(period=lambda key: None)
    row = rows[0] | dict(
        actual_avoided_import_value_pence=202,
        actual_system_value_pence=245,
        house_consumption_kwh=31,
        grid_import_kwh=28,
        grid_export_kwh=3,
    )
    days = {
        (NOW.date() - timedelta(days=n)).isoformat(): row
        | {"__data_complete": int(n == 1)}
        for n in (1, 2)
    }
    audit = {}
    p = energy_bill.build_energy_cost_comparison(
        history_audit=audit,
        data=data,
        agile_state={},
        agile_daily={},
        daily_records=days,
        tracking_date=None,
        tracking_values=None,
        history_records=[],
        export_tariff_type=EXPORT_TARIFF_TYPE_NONE,
        now=NOW,
    )["periods"]["7_days"]
    details = audit["periods"]["7_days"]
    assert details["matched_dates"] == [(NOW.date() - timedelta(days=1)).isoformat()]
    assert len(details["excluded_dates"]) == 6
    assert details["no_kems"] == p["no_kems"]
    assert p["live_data"]["grid_import_kwh"] == 56
    assert "total_saving_pence" not in p["no_kems"]
    subset = p["no_kems"]["matched_subset"]
    assert subset["days"] == 1
    assert subset["live"]["grid_import_kwh"] == 28
    assert subset["no_kems"]["grid_import_kwh"] == 31
    assert subset["no_kems"]["total_saving_pence"] == 285


def test_closed_bill_recovery_preserves_sources_and_unknowns():
    day = NOW.date() - timedelta(days=1)
    meters = {
        "electricity_import": {day.isoformat(): 5},
        "electricity_export": {day.isoformat(): 8},
    }
    native = dict(
        grid_export_kwh=2, actual_system_value_pence=25, export_income_pence=4
    )
    rows = {day: native.copy(), NOW.date(): native.copy()}
    recovered = energy_bill._recover_history(rows, meters, NOW.date())
    assert set(recovered[day.isoformat()]) == {
        "grid_import_kwh",
        "actual_avoided_import_value_pence",
    }
    assert rows[day]["actual_avoided_import_value_pence"] == 21
    assert rows[day]["grid_export_kwh"] == 2
    assert rows[NOW.date()] == native
    assert not energy_bill._recover_history(rows, meters, NOW.date())
    assert not energy_bill._recover_history(
        {day: {"__data_complete": 0}}, meters, NOW.date()
    )
