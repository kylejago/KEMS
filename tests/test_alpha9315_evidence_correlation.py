"""Read-only historical correlation and import observation contracts."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from kems_core.diagnostic_evidence import recent_household_import_review
from kems_core.historical_physical_calibration import _combined_charge_shadow


def test_combined_shadow_requires_exact_contiguous_nights():
    mid, high = [], []
    for day in range(1, 7):
        date = f"2026-12-{day:02}"
        mid.append(
            {
                "date": date,
                "mid_soc_candidate": True,
                "soc_rise_percent": 60,
                "start": f"{date}T00:00:00+00:00",
                "end": f"{date}T04:00:00+00:00",
            }
        )
        high.append(
            {
                "date": date,
                "start": f"{date}T04:00:00+00:00",
                "observed_minutes": 90,
            }
        )
    result = _combined_charge_shadow(mid, {"windows": high})
    assert result["status"] == "shadow_candidate"
    assert result["predicted_minutes"] == 330
    assert not result["control_authorised"]
    high[-1]["observed_minutes"] = 120
    assert (
        _combined_charge_shadow(mid, {"windows": high})["status"]
        == "shadow_validation_failed"
    )
    high[0]["start"] = "2026-12-01T04:01:00+00:00"
    mid[1]["soc_rise_percent"] = 59
    result = _combined_charge_shadow(mid, {"windows": high})
    assert result["candidate_nights"] == 4
    assert result["status"] == "insufficient_distinct_nights"


def test_import_review_requires_bounded_consecutive_pairs():
    start = datetime(2026, 12, 13, 17, tzinfo=UTC)
    rows = [
        SimpleNamespace(
            timestamp=start + timedelta(minutes=i),
            stale_fields=[],
            off_peak=False,
            ev_charging=False,
            grid_import_kw=1.0,
            grid_export_kw=0.0,
            battery_power_kw=4.0,
            battery_soc=37.0,
            house_load_kw=5.0,
            solar_power_kw=0.0,
            ev_power_kw=0.0,
        )
        for i in range(5)
    ]
    now = start + timedelta(minutes=5)
    result = recent_household_import_review(rows, now=now)
    assert result["status"] == "repeated_import_observations"
    assert result["longest_consecutive_import_observation_span_seconds"] == 240
    assert not result["hardware_fault_proven"]
    rows[2].stale_fields = ["grid_import_kw"]
    result = recent_household_import_review(rows, now=now)
    assert result["status"] == "insufficient_bounded_observations"
    assert result["longest_consecutive_import_observation_span_seconds"] == 60
