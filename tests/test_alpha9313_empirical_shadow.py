"""Empirical prediction and exact publication guard regression tests."""

from types import SimpleNamespace

import pytest
from kems_core.historical_physical_calibration import _empirical_charge_prediction
from kems_core.settlement_publication_coalescing import publish_live_overlay


def test_chronological_shadow_holdout_does_not_train_on_future_nights():
    windows = [
        {
            "date": f"2026-12-{day:02}",
            "mid_soc_candidate": True,
            "sampled_charge_kwh": 27.0,
            "soc_rise_percent": 60,
        }
        for day in range(1, 8)
    ]
    result = _empirical_charge_prediction(windows)
    assert result["status"] == "shadow_candidate"
    assert result["training_dates"] == [f"2026-12-{day:02}" for day in range(1, 6)]
    assert result["fitted_sampled_kwh_per_soc_percent"] == 0.45
    assert result["holdout_max_absolute_error_percentage_points"] == 0
    assert not result["control_authorised"]
    windows[-1]["sampled_charge_kwh"] = 30
    failed = _empirical_charge_prediction(windows)
    assert failed["status"] == "shadow_validation_failed"
    assert failed["fitted_sampled_kwh_per_soc_percent"] == 0.45
    assert not failed["full_charge_time_prediction_approved"]
    assert _empirical_charge_prediction(windows[:4])["status"] == (
        "insufficient_distinct_nights"
    )


def test_shared_publication_guard_restores_prior_state_on_exception():
    manager = SimpleNamespace(
        _state={}, _kems_suppress_identical_base_publication=False
    )

    def publish(state):
        assert manager._kems_suppress_identical_base_publication
        state["called"] = True
        raise RuntimeError("test")

    manager._publish = publish
    with pytest.raises(RuntimeError):
        publish_live_overlay(manager)
    assert manager._state["called"]
    assert not manager._kems_suppress_identical_base_publication
