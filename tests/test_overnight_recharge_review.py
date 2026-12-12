"""Tests for the read-only recharge model comparison."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

from kems_core.overnight_recharge_review import overnight_recharge_model_review

START = datetime(2026, 12, 11, 23, 30, tzinfo=UTC)


def _summary():
    return {
        "half_hours": [
            {
                "slot": (START + timedelta(minutes=30 * i)).isoformat(),
                "samples": 28,
                "legacy_unspecified_samples": 0,
                "manifest_version_counts": {"test-release": 28},
                "ev_connection_scope_counts": {"disconnected_idle": 28},
                "first_soc_sample_at": (
                    START + timedelta(minutes=30 * i, seconds=40)
                ).isoformat(),
                "last_soc_sample_at": (
                    START + timedelta(minutes=30 * i + 29)
                ).isoformat(),
                "first_observed_soc_percent": 15 + i * 7,
                "last_observed_soc_percent": min(100, 22 + i * 7 + (i == 11)),
            }
            for i in range(12)
        ]
    }


def _review(summary, **overrides):
    kwargs = {
        "now": START + timedelta(hours=9),
        "window_hours": 6,
        "capacity_kwh": 49.28,
        "charge_kw": 7,
        "charge_efficiency": 0.95,
        **overrides,
    }
    return overnight_recharge_model_review(summary, **kwargs)


def test_model_comparison_is_sampled_not_capacity_calibration():
    summary = _summary()
    original = deepcopy(summary)
    review = _review(summary)
    assert summary == original
    assert review["status"] == "sampled_model_comparison_available"
    assert review["sampled_start_soc_percent"] == 15
    assert review["sampled_end_soc_percent"] == 100
    assert review["ideal_model_stored_kwh"] == 39.9
    assert review["current_model_end_soc_percent"] == 95.966
    assert review["sampled_minus_model_percentage_points"] == 4.034
    assert review["capacity_or_efficiency_change_authorised"] is False
    assert review["continuous_energy_verified"] is False
    assert review["historical_configuration_verified"] is False


def test_model_comparison_withholds_incomplete_or_unattributed_windows():
    for key, value in (
        ("legacy_unspecified_samples", 1),
        ("manifest_version_counts", {"another-release": 28}),
        ("last_soc_sample_at", (START + timedelta(hours=5)).isoformat()),
        ("slot", (START + timedelta(hours=7)).isoformat()),
        ("ev_connection_scope_counts", {}),
    ):
        summary = _summary()
        summary["half_hours"][-1][key] = value
        assert _review(summary)["status"] == (
            "insufficient_attributed_boundary_samples"
        )
    summary = _summary()
    assert _review(summary, now=START + timedelta(hours=5))["status"] == (
        "insufficient_attributed_boundary_samples"
    )
    assert _review(summary, charge_efficiency=1.1)["status"] == (
        "invalid_or_unsupported_configured_model"
    )
