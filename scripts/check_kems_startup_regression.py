"""Exercise installed compatibility and failed-startup cleanup with real HA APIs."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from custom_components.kems import alpha946_solar_actual as solar
from custom_components.kems.coordinator import KEMSCoordinator
from custom_components.kems.forecast_validation import ForecastValidationRecorder
from custom_components.kems.foxess_control_backend import FoxESSControlBackend
from custom_components.kems.kems_core.forecast_validation import (
    ForecastObservation,
    ForecastValidationEngine,
)
from custom_components.kems.kems_core.models import Snapshot
from scripts.check_kems_event_classification import check_event_classification


def check_forecast():
    target = date(2026, 12, 14)
    start = datetime(2026, 12, 14, tzinfo=UTC)
    records = [
        Snapshot(
            timestamp=start + timedelta(minutes=15 * index),
            solar_power_kw=1.0,
            house_load_kw=2.0,
        )
        for index in range(96)
    ]
    forecasts = [
        ForecastObservation(
            captured_at=start - timedelta(hours=1),
            target_date=target,
            fused_solar_kwh=25.0,
        )
    ]
    # Exercise the real recorder's explicit dependency, without a global patch.
    original = ForecastValidationEngine._validate_day
    with patch("custom_components.kems.forecast_validation.Store"):
        recorder = ForecastValidationRecorder(SimpleNamespace(), "startup-regression")
    recorder._forecasts = forecasts
    with patch.object(solar, "_direct_for_day", return_value=None):
        result = recorder.analyse(records, start + timedelta(days=1))
        assert result.latest.actual_solar_kwh == 23.75
    with patch.object(solar, "_direct_for_day", return_value=26.0):
        result = recorder.analyse(records, start + timedelta(days=1))
        assert result.latest.actual_solar_kwh == 26.0
        assert result.latest.solar_coverage_percent == 100.0
        assert result.latest.fused_solar_error_kwh == -1.0
    assert ForecastValidationEngine._validate_day is original


async def check_failed_refresh_shutdown():
    for owned in (False, True):
        backend = SimpleNamespace(
            _owned=owned,
            _status={},
            _ohme_idle_bridge=SimpleNamespace(async_restore_if_safe=AsyncMock()),
            _async_restore=AsyncMock(),
        )
        await FoxESSControlBackend.async_shutdown(backend, SimpleNamespace(data=None))
        assert backend._owned is owned
        assert backend._status["shutdown_release_attempted"] is False
        backend._async_restore.assert_not_awaited()
        backend._ohme_idle_bridge.async_restore_if_safe.assert_not_awaited()

    cancel_boundary = Mock()
    coordinator = SimpleNamespace(
        data=None,
        _critical_refresh_retry_cancel=None,
        _reward_boundary_cancel=None,
        _ev_boundary_cancel=cancel_boundary,
        _cheap_exit_refresh_cancel=None,
        _export_commissioning_timeout_cancel=None,
        _scenario_report_task=None,
    )
    for name in (
        "_export_commissioning_test",
        "_foxess_control",
        "_ev_soc_sync",
        "_ohme_charge_plan",
        "_happy_hour_ohme",
        "_counter_evidence",
        "_export_counter_evidence",
        "_shadow_validation",
        "_agile_smart_export",
        "_agile_history_backfill",
    ):
        setattr(coordinator, name, SimpleNamespace(async_shutdown=AsyncMock()))
    for name in (
        "_history",
        "_lifecycle_evidence",
        "_ev_charge_trace",
        "_ev_grid_hold",
        "_forecast_validation",
        "_lifetime",
        "_power_down",
    ):
        setattr(coordinator, name, SimpleNamespace(async_save=AsyncMock()))

    await KEMSCoordinator.async_shutdown(coordinator)
    cancel_boundary.assert_called_once_with()
    assert (
        coordinator._ev_boundary_at is None and coordinator._ev_boundary_cancel is None
    )
    coordinator._happy_hour_ohme.async_shutdown.assert_awaited_once_with(
        external_pause_guard=True
    )
    coordinator._history.async_save.assert_awaited_once()
    coordinator._agile_history_backfill.async_shutdown.assert_awaited_once()


if __name__ == "__main__":
    check_forecast()
    check_event_classification()
    asyncio.run(check_failed_refresh_shutdown())
    print("Installed forecast wrapper and failed-first-refresh cleanup passed")
