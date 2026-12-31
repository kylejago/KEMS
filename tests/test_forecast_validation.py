"""Tests for Full KEMS Forecast-vs-actual validation."""

from datetime import UTC, date, datetime, timedelta

from kems_core import ForecastObservation, ForecastValidationEngine, Snapshot


def _completed_day(
    target: date,
    *,
    solar_kw: float = 1.0,
    house_kw: float = 2.0,
    grid_import_kw: float = 0.0,
) -> list[Snapshot]:
    start = datetime(target.year, target.month, target.day, tzinfo=UTC)
    return [
        Snapshot(
            timestamp=start + timedelta(minutes=15 * index),
            solar_power_kw=solar_kw,
            house_load_kw=house_kw,
            grid_import_kw=grid_import_kw,
            battery_soc=60.0 - index * 0.1,
            off_peak=False,
        )
        for index in range(96)
    ]


def _observation(
    target: date,
    *,
    forecast_solar: float,
    open_meteo: float,
    fused: float,
    house: float = 48.0,
) -> ForecastObservation:
    captured = datetime(
        target.year,
        target.month,
        target.day,
        tzinfo=UTC,
    ) - timedelta(hours=1)
    return ForecastObservation(
        captured_at=captured,
        target_date=target,
        forecast_solar_kwh=forecast_solar,
        open_meteo_kwh=open_meteo,
        fused_solar_kwh=fused,
        house_kwh=house,
        protection_state="normal",
        required_morning_soc_percent=45.0,
        confidence_percent=80.0,
    )


def test_validation_ranks_sources_and_suggests_evidence_based_correction() -> None:
    start = date(2026, 8, 10)
    records: list[Snapshot] = []
    forecasts: list[ForecastObservation] = []
    for offset in range(3):
        target = start + timedelta(days=offset)
        records.extend(_completed_day(target))
        forecasts.append(
            _observation(
                target,
                forecast_solar=30.0,
                open_meteo=24.0,
                fused=25.0,
            )
        )

    state = ForecastValidationEngine().analyse(
        records,
        forecasts,
        datetime(2026, 8, 13, 12, tzinfo=UTC),
    )

    assert state.ready is True
    assert state.days_validated == 3
    assert state.solar_days_validated == 3
    assert state.house_days_validated == 3
    assert state.best_solar_source == "open_meteo"
    assert state.open_meteo_mae_kwh == 0.25
    assert state.fused_solar_mae_kwh == 1.25
    assert state.forecast_solar_mae_kwh == 6.25
    assert state.house_mae_kwh == 0.5
    assert state.suggested_fused_correction_factor == 0.95
    assert state.latest is not None
    assert state.latest.actual_solar_kwh == 23.75
    assert state.latest.actual_house_kwh == 47.5


def test_validation_rejects_incomplete_days_instead_of_learning_bad_bias() -> None:
    target = date(2026, 8, 10)
    records = _completed_day(target)[:12]
    forecast = _observation(
        target,
        forecast_solar=20.0,
        open_meteo=20.0,
        fused=20.0,
    )

    state = ForecastValidationEngine().analyse(
        records,
        [forecast],
        datetime(2026, 8, 11, 12, tzinfo=UTC),
    )

    assert state.ready is False
    assert state.status == "learning"
    assert state.days_validated == 0
    assert state.fused_solar_mae_kwh is None
    assert state.suggested_fused_correction_factor is None


def test_validation_reports_signed_bias_and_day_rate_import() -> None:
    target = date(2026, 8, 10)
    records = _completed_day(target, solar_kw=1.0, grid_import_kw=0.5)
    forecast = _observation(
        target,
        forecast_solar=28.0,
        open_meteo=26.0,
        fused=27.0,
    )

    state = ForecastValidationEngine().analyse(
        records,
        [forecast],
        datetime(2026, 8, 11, 12, tzinfo=UTC),
    )

    assert state.ready is False
    assert state.fused_solar_bias_kwh == 3.25
    assert state.latest is not None
    assert state.latest.actual_grid_import_kwh == 11.875
    assert state.latest.actual_day_rate_import_kwh == 11.875
    assert state.latest.actual_min_battery_soc_percent == 50.5


def test_forecast_validation_holdout_uses_only_prior_training_and_paired_days():
    start = date(2026, 11, 1)
    records = []
    forecasts = []
    for offset in range(22):
        target = start + timedelta(days=offset)
        records.extend(_completed_day(target))
        forecasts.append(
            _observation(
                target,
                forecast_solar=30.0,
                open_meteo=24.0,
                fused=30.0 if offset < 15 else 20.0,
                house=40.0 if offset < 15 else 48.0,
            )
        )
    state = ForecastValidationEngine().analyse(
        records, forecasts, datetime(2026, 11, 24, tzinfo=UTC)
    )
    review = state.qualified_holdout
    assert review["live_authority"] is False
    solar = review["solar"]
    assert solar["training_days"] == 15
    assert solar["holdout_start"] == "2026-11-16"
    assert solar["training_correction_factor"] == 0.792
    # A correction learned on earlier days can make later forecasts worse.
    assert solar["corrected_mae_kwh"] > solar["baseline_mae_kwh"]
    assert solar["open_meteo_mae_kwh"] == 0.25
    assert review["house"]["training_correction_factor"] == 1.188


def test_same_day_observation_cannot_replace_day_ahead_forecast():
    target = date(2026, 11, 1)
    from dataclasses import replace

    original = _observation(target, forecast_solar=30.0, open_meteo=24.0, fused=25.0)
    late = replace(
        original,
        captured_at=datetime(2026, 11, 1, 12, tzinfo=UTC),
        fused_solar_kwh=23.75,
    )
    state = ForecastValidationEngine().analyse(
        _completed_day(target), [original, late], datetime(2026, 11, 2, tzinfo=UTC)
    )
    assert state.latest.fused_solar_kwh == 25.0


def test_stale_and_unbracketed_gap_not_counted_as_forecast_actual():
    target = date(2026, 11, 1)
    records = _completed_day(target)
    records[0].stale_fields = ("solar_power_kw",)
    # 00:15 to 00:45 is unobserved and cannot be counted as a 15m reading.
    del records[2]
    state = ForecastValidationEngine().analyse(
        records,
        [_observation(target, forecast_solar=24.0, open_meteo=24.0, fused=24.0)],
        datetime(2026, 11, 2, tzinfo=UTC),
    )
    assert state.latest.actual_solar_kwh == 23.0
    assert state.latest.actual_house_kwh == 46.5
    assert state.qualified_holdout["solar"]["qualified_days"] == 0


def test_local_day_validation_uses_actual_dst_day_length():
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Europe/London")
    target = date(2026, 10, 25)
    start = datetime(2026, 10, 24, 23, tzinfo=UTC)
    records = [
        Snapshot(
            timestamp=start + timedelta(minutes=15 * index),
            solar_power_kw=1.0,
            house_load_kw=2.0,
        )
        for index in range(100)
    ]
    original = _observation(target, forecast_solar=25.0, open_meteo=25.0, fused=25.0)
    # Previous local day, not midnight at the beginning of the target day.
    from dataclasses import replace

    forecast = replace(original, captured_at=start - timedelta(hours=1))
    state = ForecastValidationEngine().analyse(
        records, [forecast], datetime(2026, 10, 26, 12, tzinfo=tz)
    )
    assert state.latest.actual_solar_kwh == 24.75
    assert state.latest.solar_coverage_percent == 99.0


def test_non_ev_validation_separates_only_observed_house_membership():
    target = date(2026, 11, 1)
    start = datetime(2026, 11, 1, tzinfo=UTC)
    forecast = _observation(target, forecast_solar=24, open_meteo=24, fused=24)
    records = [
        Snapshot(
            timestamp=start + timedelta(minutes=5 * index),
            house_load_kw=5.0,
            ev_connected=True,
            ev_charging=True,
            ev_power_kw=3.0,
            ev_power_age_seconds=5.0,
            ev_load_in_house_load=True,
            source_age_seconds={"house_load_kw": 5.0},
            solar_power_kw=1.0,
        )
        for index in range(288)
    ]

    def analyse():
        return (
            ForecastValidationEngine()
            .analyse(records, [forecast], start + timedelta(days=1))
            .latest
        )

    result = analyse()
    assert result.actual_house_kwh == 119.583
    assert result.actual_non_ev_house_kwh == 47.833
    assert result.observed_ev_in_house_kwh == 71.75
    assert result.non_ev_house_coverage_percent == 99.7
    assert result.non_ev_house_excluded_minutes == {"unbracketed_day_edges": 5.0}
    for record in records:
        record.ev_load_in_house_load = False
    assert analyse().actual_non_ev_house_kwh == 119.583
    for record in records:
        record.ev_load_in_house_load = None
    assert analyse().actual_non_ev_house_kwh is None
    assert (
        analyse().non_ev_house_excluded_minutes["missing_or_unverified_endpoint"]
        == 1435.0
    )
    for record in records:
        record.ev_charging = False
        record.ev_power_kw = 0.0
    assert analyse().actual_non_ev_house_kwh == 119.583
    for record in records:
        record.ev_power_age_seconds = 91.0
    assert analyse().actual_non_ev_house_kwh is None


def test_independent_household_candidate_uses_only_prior_qualified_days():
    from kems_core.forecast_validation import ForecastValidationDay, _qualified_holdout

    start = date(2026, 11, 1)
    days = [
        ForecastValidationDay(
            date=start + timedelta(days=index),
            actual_non_ev_house_kwh=24.0 if index < 14 else 30.0,
            non_ev_house_coverage_percent=99.0,
            house_forecast_kwh=40.0,
        )
        for index in range(21)
    ]
    report = _qualified_holdout(days)["house_non_ev"]
    assert report["independent_daily_mean_kwh"] == 24.0
    assert report["recent_median_training_kwh"] == 24
    assert report["recent_median_next_kwh"] == 30
    assert report["recent_median_max_shortfall_kwh"] == 6
    assert report["independent_daily_mean_mae_kwh"] == 6.0
    assert report["baseline_mae_kwh"] == 10.0
    assert report["holdout_start"] == "2026-11-15"


def test_weekday_weekend_candidate_is_prior_only_and_evidence_gated():
    from kems_core.forecast_validation import ForecastValidationDay, _qualified_holdout

    start = date(2026, 11, 1)
    days = [
        ForecastValidationDay(
            date=start + timedelta(days=index),
            actual_non_ev_house_kwh=(
                20.0 if (start + timedelta(days=index)).weekday() < 5 else 30.0
            ),
            non_ev_house_coverage_percent=99.0,
            house_forecast_kwh=40.0,
        )
        for index in range(21)
    ]
    pending = _qualified_holdout(days[:2])["house_non_ev"]
    assert pending["remaining_qualified_days"] == 19
    result = _qualified_holdout(days)["house_non_ev"]
    assert result["weekday_weekend_training_counts"] == {"weekday": 10, "weekend": 4}
    assert result["weekday_weekend_candidate_mae_kwh"] == 0.0
    assert result["selected_model"] == "weekday_weekend_candidate"
