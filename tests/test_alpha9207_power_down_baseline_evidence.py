"""Power Down bonus estimate is withheld unless both net-baseline meters agree."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from kems_core.supplier_charges import baseline_capture_diagnostic

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "custom_components" / "kems" / "power_down.py"


def _baseline():
    """Import the pure physical-basis calculation without loading HA dispatch."""
    source = ast.parse(SOURCE.read_text(encoding="utf-8"))
    definitions = [
        node
        for node in source.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_number", "_baseline_net_power_kw"}
    ]
    # With postponed annotations, no Home Assistant installation is required.
    module = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__", names=[ast.alias(name="annotations")], level=0
            ),
            *definitions,
        ],
        type_ignores=[],
    )
    namespace = {"math": __import__("math")}
    exec(compile(ast.fix_missing_locations(module), str(SOURCE), "exec"), namespace)
    return namespace["_baseline_net_power_kw"]


def _sample(**overrides):
    beginning = datetime(2026, 11, 12, 17, tzinfo=UTC)
    data = {
        "saving_session_baseline_incomplete": False,
        "saving_session_import_baseline_period_kwh": 0.5,
        "saving_session_export_baseline_period_kwh": 0.2,
        "saving_session_baseline_period_start": beginning,
        "saving_session_baseline_period_end": beginning + timedelta(minutes=30),
        "saving_session_import_baseline_total_kwh": 1.0,
        "saving_session_export_baseline_total_kwh": 0.4,
        "saving_session_start": beginning,
        "saving_session_end": beginning + timedelta(hours=1),
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def test_both_import_export_baseline_required_before_bonus_estimate():
    baseline = _baseline()
    assert baseline(_sample()) == 0.6
    no_export = _sample(
        saving_session_export_baseline_period_kwh=None,
        saving_session_export_baseline_total_kwh=None,
    )
    no_import = _sample(
        saving_session_import_baseline_period_kwh=None,
        saving_session_import_baseline_total_kwh=None,
    )
    invalid_export = _sample(
        saving_session_export_baseline_period_kwh=float("nan"),
        saving_session_export_baseline_total_kwh=None,
    )
    assert baseline(no_export) is None
    assert baseline(no_import) is None
    assert baseline(_sample(saving_session_baseline_incomplete=True)) is None
    assert baseline(invalid_export) is None


def test_valid_matched_total_fallback_remains_conservative():
    baseline = _baseline()
    assert baseline(_sample(saving_session_export_baseline_period_kwh=None)) == 0.6
    no_export = _sample(
        saving_session_export_baseline_period_kwh=None,
        saving_session_export_baseline_total_kwh=None,
    )
    negative_net = _sample(
        saving_session_import_baseline_period_kwh=0.0,
        saving_session_export_baseline_period_kwh=1.0,
    )
    assert baseline(no_export) is None
    assert baseline(negative_net) == -2.0


def test_baseline_diagnostic_distinguishes_other_event_from_incomplete_rows():
    start = datetime(2026, 11, 12, 17, tzinfo=UTC)
    end = start + timedelta(hours=1)
    row = {
        "start": start.isoformat(),
        "end": (start + timedelta(minutes=30)).isoformat(),
        "baseline": 1.0,
        "is_incomplete_calculation": True,
    }
    attributes = {"baselines": [row]}
    current = baseline_capture_diagnostic(attributes, start, end)
    assert current["rows_matching_event"] == 1
    assert current["baseline_rejection_reason"] == "event_rows_not_explicitly_complete"
    assert current["accepted_half_hours"] == 0
    previous = baseline_capture_diagnostic(
        attributes, start - timedelta(days=1), end - timedelta(days=1)
    )
    assert previous["rows_matching_event"] == 0
    assert previous["rows_outside_event_or_invalid"] == 1
    assert previous["baseline_rejection_reason"] == "provider_rows_do_not_match_event"
    assert previous["exact_total_available"] is False
    assert previous["supplier_settlement_verified"] is False
