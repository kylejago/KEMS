"""Compact WhatsApp messages must retain source and financial provenance."""

from datetime import UTC, datetime, timedelta

from kems_core.whatsapp_message_plans import (
    completed_period_message,
    event_notifications,
    sampled_window_totals,
    update_notification,
)

NOW = datetime(2026, 12, 4, 17, tzinfo=UTC)


def test_event_money_and_missing_reward_are_distinct():
    event = {
        "joined": True,
        "event_id": "42",
        "start": NOW,
        "end": NOW + timedelta(hours=1),
        "reward_rate_pence": 18,
        "planned_export_kwh": 6.27,
        "physical_export_kwh": 6.1,
        "physical_import_kwh": 0.0,
        "export_income_pence": 299.0,
    }
    _, message = event_notifications(
        category="Power Down", joined_events=[event], now=NOW, sent_keys={}
    )[0]
    assert "18.00 p/kWh" in message
    assert "6.27 kWh" in message
    assert "Please try to use as little electricity as possible" in message
    assert "Joined with Octopus" not in message
    _, message = event_notifications(
        category="Power Down", joined_events=[event], now=event["end"], sent_keys={}
    )[0]
    assert "Estimated bonus: unavailable" in message
    assert "Total estimated earnings" not in message
    event["bonus_pence"] = 65
    _, message = event_notifications(
        category="Power Down", joined_events=[event], now=event["end"], sent_keys={}
    )[0]
    assert "Total estimated earnings: £3.64" in message


def test_weekly_canonical_total_and_partial_warning():
    period = {
        "start_date": "2026-11-23",
        "end_date": "2026-11-29",
        "days_included": 7,
        "complete_days": 6,
        "incomplete_days": 1,
        "grid_import_kwh": 20,
        "grid_export_kwh": 17,
        "solar_generation_kwh": 4,
    }
    bill = {
        **period,
        "live_data": {"ready": True, "total_energy_effective_cost_pence": -325},
    }
    _, text = completed_period_message(
        {"week": period}, NOW, weekly=True, bill_equivalent_periods={"week": bill}
    )
    assert "Energy total: −£3.25" in text
    assert "Partial coverage (6/7 complete days)" in text


def test_sampled_window_refuses_gaps_and_unconfirmed_cost():
    records = [
        {
            "timestamp": NOW + timedelta(minutes=5 * i),
            "ev_power_kw": 6,
            "ev_power_age_seconds": 10,
            "off_peak": True,
            "current_import_rate": 6.6,
        }
        for i in range(13)
    ]
    result = sampled_window_totals(
        records, NOW, NOW + timedelta(hours=1), "ev_power_kw"
    )
    assert abs(result["energy"] - 6) < 0.001
    assert abs(result["cost"] - 39.6) < 0.001
    records[5]["off_peak"] = False
    result = sampled_window_totals(
        records, NOW, NOW + timedelta(hours=1), "ev_power_kw"
    )
    assert result["cost"] is None
    assert result["energy"] is not None
    assert sampled_window_totals(
        records[:4], NOW, NOW + timedelta(hours=1), "ev_power_kw"
    ) == {"energy": None, "cost": None}


def test_update_success_requires_running_and_installed_identity():
    result = {
        "target": "0.9.0-alpha9.284",
        "result": "success",
        "completed_at": NOW.isoformat(),
    }
    status = {
        "last_result": result,
        "running_kems_version": result["target"],
        "installed_files_kems_version": result["target"],
        "restart_activation_pending": False,
    }
    assert "Update Successful" in update_notification(status, NOW)[1]
    assert (
        update_notification({**status, "restart_activation_pending": True}, NOW) is None
    )
    assert update_notification(status, NOW + timedelta(days=2)) is None
    result["result"] = "failed"
    text = update_notification(status, NOW)[1]
    assert "Update Failed" in text and "Restored version" not in text
