"""Exercise the HA-independent trace projection with current and legacy rows."""

import ast
from collections import Counter, defaultdict
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path

from kems_core.diagnostic_summary import summary


def test_overnight_stops_distinguish_full_hold_and_measured_delivery():
    path = Path(__file__).parents[1] / "custom_components/kems/ev_charge_trace.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {
        "_cheap_trace_scope",
        "_finite_number",
        "_ev_connection_scope",
        "_charge_stop",
        "_regular_exit_evidence",
        "_overnight_charge_summary",
    }
    tree.body = [
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names
    ]
    scope = {
        "Counter": Counter,
        "defaultdict": defaultdict,
        "datetime": datetime,
        "UTC": UTC,
        "isfinite": isfinite,
    }
    exec(compile(tree, str(path), "exec"), scope)
    rows = []
    for i in range(7):
        rows.append(
            {
                "off_peak": True,
                "cheap_period_confirmed": True,
                "timestamp": f"2026-12-20T03:0{i}:00+00:00",
                "ev_cheap_charge_cap_audit": {
                    "control_next_action": (
                        "physical_battery_full" if i == 0 else "meter discrepancy"
                    ),
                    "desired_battery_charge_power_kw": 0.0,
                    "fresh_observed_battery_charge_kw": 4.7,
                },
            }
        )
    rows[-1].update(house_load_kw=7.0, source_age_seconds={"house_load_kw": 5})
    rows[1]["ev_cheap_charge_cap_audit"]["fresh_observed_battery_charge_kw"] = None
    rows[2]["ev_cheap_charge_cap_audit"]["fresh_observed_battery_charge_kw"] = 0.0
    result = scope["_overnight_charge_summary"](rows)
    stops = result["half_hours"][0]["recent_other_zero_targets"]
    assert len(stops) == 5
    assert stops[0]["house_load_kw"] is None
    assert stops[-1]["house_load_kw"] == 7.0
    assert stops[-1]["source_age_seconds"]["house_load_kw"] == 5
    assert stops[-1]["fresh_observed_battery_charge_kw"] == 4.7
    data = summary({"ev_charge_trace": {"regular_overnight_charge_summary": result}})
    assert data["overnight.other_zero_target_samples"] == 6
    assert data["overnight.full_hold_samples"] == 1
    assert summary({})["overnight.full_hold_samples"] is None
    assert data["overnight.zero_while_charging_samples"] == 4
    assert data["overnight.zero_without_charge_samples"] == 1
    assert data["overnight.zero_delivery_unknown_samples"] == 1


def test_review_preserves_off_and_missing_evidence():
    result = summary(
        {
            "whole_home_cheap_slot_detection": {"primary": {"state": False}},
            "roi_reward_audit": {"supplier_settled_pence": 521},
            "recent_household_import_review": {"eligible_bracketed_seconds": 0},
        }
    )
    assert result["whole_home_cheap_slot_detection.primary.state"] is False
    assert result["roi_reward_audit.supplier_settled_pence"] == 521
    assert result["roi_reward_audit.unsettled_total_pence"] is None
    assert result["recent_household_import_review.eligible_bracketed_seconds"] == 0
    assert result["overnight.zero_delivery_unknown_samples"] is None


def test_pending_reward_review_requires_unique_archived_window():
    from kems_core.diagnostic_evidence import pending_reward_review

    event = dict(
        type="happy_hour",
        start="2026-11-01T12:00:00+00:00",
        end="2026-11-01T13:00:00+00:00",
        event_id="8067",
    )
    archived = dict(
        start=event["start"],
        end=event["end"],
        saved_credit_pence=261.729,
        status="verified_archived_receipt",
    )
    audit = dict(completed_event_recovery=dict(unresolved_events=[event]))

    def check(rows):
        return pending_reward_review(audit, {}, dict(hour_evidence=rows))["events"][0]

    assert check([archived])["estimate_pence"] == 261.729
    assert check([archived, archived])["estimate_pence"] is None
    assert check([dict(archived, event_id="other")])["estimate_pence"] is None
