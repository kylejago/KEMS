"""Regression coverage for Alpha7.36 reporting plus later release coordination."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
LEGACY_RUNTIME = ROOT / "tests" / "fixtures" / "legacy_runtime"
KEMS = ROOT / "custom_components" / "kems"


def test_alpha8_release_targets_coordinated_panel_and_web() -> None:
    """Core, bundle and verifier must use one coordinated Alpha8 family."""
    manifest = json.loads((KEMS / "manifest.json").read_text(encoding="utf-8"))
    bundle = json.loads(
        (ROOT / "release" / "kems-bundle.template.json").read_text(encoding="utf-8")
    )
    panel_py = (KEMS / "panel.py").read_text(encoding="utf-8")
    panel_yaml = (KEMS / "kems16x16.yaml").read_text(encoding="utf-8")
    dashboard = (KEMS / "dashboard.py").read_text(encoding="utf-8")

    assert str(manifest["version"]).startswith(("0.8.0-alpha8.", "0.9.0-alpha9."))
    assert bundle["components"]["panel"]["version"] == "0.9.0-alpha9-panel.4"

    property_web = str(bundle["components"]["property_web"]["version"])
    pi_agent = str(bundle["components"]["pi_agent"]["version"])
    public_web = str(bundle["components"]["public_web"]["version"])
    assert property_web == pi_agent
    assert public_web == property_web or public_web.startswith("0.9.0-alpha9-public.")
    assert property_web.startswith(
        ("0.8.0-alpha8-web.", "0.9.0-alpha9-web.", "0.9.0-alpha9-public.")
    )
    assert (
        property_web.startswith("0.9.0-alpha9-web.")
        or int(property_web.rsplit(".", 1)[1]) >= 2
    )

    assert 'PANEL_CONFIG_VERSION = "0.9.0-alpha9-panel.4"' in panel_py
    assert 'panel_config_version: "0.9.0-alpha9-panel.4"' in panel_yaml
    assert not (KEMS / "panel_ev_policy.py").exists()
    assert "PANEL6_VERSION_LINE" not in dashboard
    assert "PANEL7_VERSION_LINE" not in dashboard
    assert "return PACKAGED_PANEL_PATH.read_bytes()" in dashboard


def test_alpha736_panel_flow_comes_from_final_current_routing_snapshot() -> None:
    """Panel flow must mirror the same coherent Agile route used by the dashboard."""
    source = (LEGACY_RUNTIME / "agile_alpha736_panel_flow.py").read_text(
        encoding="utf-8"
    )
    ast.parse(source)
    assert 'state.get("current_routing_snapshot")' in source
    assert '"sensor.kems_panel_full_kems_agile_flow_now"' in source
    assert '"sensor.kems_agile_smart_export_flow_now"' in source
    assert 'live_attributes["simulated_soc_percent"]' in source
    assert "H=-1,S=-1,GI=-1,GE=-1" in source
    assert "safe_to_write_hardware = True" not in source
    assert ".services.async_call(" not in source


def test_alpha736_panel_selector_matches_two_display_faces() -> None:
    """Live Data is measured, KEMS retains the Agile comparison feed."""
    source = (KEMS / "kems16x16.yaml").read_text(encoding="utf-8")
    options = re.search(r"    options:\n(?P<body>(?:      - .*\n)+)", source)
    assert options is not None
    assert options.group("body").splitlines() == [
        '      - "Live Data"',
        '      - "KEMS"',
    ]
    assert 'const bool live_mode = display_mode != "KEMS";' in source
    assert "const int selected_scenario = live_mode ? -1 : 7;" in source
    assert "scenario_agile_flow: sensor.kems_panel_full_kems_agile_flow_now" in source
    assert "scenario_solar_battery_flow:" not in source
    assert "scenario_full_kems_forecast_flow:" not in source


def test_alpha736_dashboard_repairs_missing_compare_values_and_adds_finance() -> None:
    """Compare must use real period data and expose winner/ROI history."""
    source = (LEGACY_RUNTIME / "dashboard_alpha736_finance.py").read_text(
        encoding="utf-8"
    )
    ast.parse(source)
    assert "sensor.kems_today_energy_summary" in source
    assert "import_cost_pence" in source
    assert "current_routing_snapshot" in source
    assert "Awaiting battery data" in source
    assert "Awaiting solar data" in source
    assert "Winner by period" in source
    assert "Last 7 days" in source
    assert "Last 30 days" in source
    assert "Rolling 365 evidence" in source
    assert "All tracked Agile evidence" in source
    assert "title: Cost & ROI" in source
    assert "Actual vs core KEMS simulation" in source
    assert "sensor.kems_actual_roi" in source
    assert "sensor.kems_actual_system_value_total" in source
    assert "sensor.kems_lifetime_simulated_system_value" in source


def test_alpha736_reporting_patches_install_after_alpha735() -> None:
    """The reporting layers must not disturb the proven dispatch ordering."""
    runtime = (KEMS / "agile_smart_export_runtime.py").read_text(encoding="utf-8")
    assert runtime.rindex("install_alpha736_panel_flow_patch()") > runtime.rindex(
        "install_alpha735_cheap_handover_patch()"
    )
    assert runtime.rindex(
        "install_alpha736_finance_dashboard_patch()"
    ) > runtime.rindex("install_alpha736_panel_flow_patch()")
    assert "alpha736_optimizer" not in runtime
