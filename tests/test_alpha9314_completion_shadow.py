"""Test bounded high-SOC completion without dispatch authority."""

from datetime import UTC, datetime, timedelta

from kems_core.historical_physical_calibration import _high_soc_completion_shadow


def _history():
    power_stamps, power_values = [], []
    soc_stamps, soc_values = [], []
    for day in range(1, 7):
        start = datetime(2026, 12, day, 1, tzinfo=UTC)
        for minute in range(51):
            power_stamps.append(start + timedelta(minutes=minute))
            power_values.append(-6.0)
        for step in range(11):
            soc_stamps.append(start + timedelta(minutes=step * 5))
            soc_values.append(80 + step * 2)
    return (power_stamps, power_values), (soc_stamps, soc_values)


def test_completion_shadow_uses_last_two_nights_as_holdout():
    power, soc = _history()
    now = datetime(2026, 12, 7, 12, tzinfo=UTC)
    result = _high_soc_completion_shadow(power, soc, now)
    assert result["status"] == "shadow_candidate"
    assert result["candidate_nights"] == 6
    assert result["training_dates"] == [
        "2026-12-01",
        "2026-12-02",
        "2026-12-03",
        "2026-12-04",
    ]
    assert result["fitted_minutes"] == 50
    assert result["holdout_max_absolute_error_minutes"] == 0
    assert not result["control_authorised"]
    assert not result["full_charge_time_prediction_approved"]


def test_completion_shadow_rejects_missing_power_and_missing_exact_anchor():
    power, soc = _history()
    power[1][10] = None
    soc[1][11] = 81
    result = _high_soc_completion_shadow(
        power, soc, datetime(2026, 12, 7, 12, tzinfo=UTC)
    )
    assert result["candidate_nights"] == 4
    assert result["status"] == "insufficient_distinct_nights"
    assert not result["control_authorised"]
