"""Forecast-vs-actual validation for Full KEMS Forecast."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from math import isfinite
from statistics import fmean, median

from .cheap_grid_policy import physical_source_age
from .models import Snapshot

MAX_SAMPLE_GAP_MINUTES = 15.0
MIN_DAY_COVERAGE_PERCENT = 75.0
MIN_READY_DAYS = 3
TARGET_CONFIDENCE_DAYS = 14


@dataclass(frozen=True, slots=True)
class ForecastObservation:
    """One persisted day-ahead forecast captured before its target day."""

    captured_at: datetime
    target_date: date
    forecast_solar_kwh: float | None = None
    open_meteo_kwh: float | None = None
    fused_solar_kwh: float | None = None
    house_kwh: float | None = None
    protection_state: str | None = None
    required_morning_soc_percent: float | None = None
    confidence_percent: float | None = None

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-compatible representation."""
        data = asdict(self)
        data["captured_at"] = self.captured_at.isoformat()
        data["target_date"] = self.target_date.isoformat()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> ForecastObservation:
        """Restore a persisted forecast observation."""
        values = dict(data)
        captured_at = values.get("captured_at")
        target_date = values.get("target_date")
        if isinstance(captured_at, str):
            values["captured_at"] = datetime.fromisoformat(captured_at)
        if isinstance(target_date, str):
            values["target_date"] = date.fromisoformat(target_date)
        return cls(**values)  # type: ignore[arg-type]


@dataclass(frozen=True, slots=True)
class ForecastValidationDay:
    """Forecast and actual energy comparison for one completed local day."""

    date: date
    samples: int = 0
    solar_coverage_percent: float = 0.0
    house_coverage_percent: float = 0.0
    grid_coverage_percent: float = 0.0
    actual_solar_kwh: float | None = None
    actual_house_kwh: float | None = None
    non_ev_house_coverage_percent: float = 0.0
    actual_non_ev_house_kwh: float | None = None
    observed_ev_in_house_kwh: float | None = None
    actual_grid_import_kwh: float | None = None
    actual_day_rate_import_kwh: float | None = None
    actual_min_battery_soc_percent: float | None = None
    forecast_solar_kwh: float | None = None
    open_meteo_kwh: float | None = None
    fused_solar_kwh: float | None = None
    house_forecast_kwh: float | None = None
    forecast_solar_error_kwh: float | None = None
    open_meteo_error_kwh: float | None = None
    fused_solar_error_kwh: float | None = None
    house_error_kwh: float | None = None
    protection_state: str | None = None
    required_morning_soc_percent: float | None = None
    forecast_confidence_percent: float | None = None
    non_ev_house_excluded_minutes: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        """Return JSON-compatible validation details."""
        data = asdict(self)
        data["date"] = self.date.isoformat()
        return data


@dataclass(frozen=True, slots=True)
class ForecastValidationState:
    """Rolling forecast accuracy and evidence-based correction guidance."""

    ready: bool = False
    status: str = "unavailable"
    days_validated: int = 0
    solar_days_validated: int = 0
    house_days_validated: int = 0
    confidence_percent: float = 0.0
    best_solar_source: str = "unavailable"
    forecast_solar_mae_kwh: float | None = None
    forecast_solar_bias_kwh: float | None = None
    forecast_solar_mape_percent: float | None = None
    open_meteo_mae_kwh: float | None = None
    open_meteo_bias_kwh: float | None = None
    open_meteo_mape_percent: float | None = None
    fused_solar_mae_kwh: float | None = None
    fused_solar_bias_kwh: float | None = None
    fused_solar_mape_percent: float | None = None
    house_mae_kwh: float | None = None
    house_bias_kwh: float | None = None
    house_mape_percent: float | None = None
    suggested_fused_correction_factor: float | None = None
    latest: ForecastValidationDay | None = None
    days: tuple[ForecastValidationDay, ...] = ()
    qualified_holdout: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        """Return JSON-compatible validation diagnostics."""
        data = asdict(self)
        data["latest"] = self.latest.to_dict() if self.latest is not None else None
        data["days"] = [item.to_dict() for item in self.days]
        return data


def _round(value: float | None, digits: int = 3) -> float | None:
    return None if value is None else round(float(value), digits)


def _error(predicted: float | None, actual: float | None) -> float | None:
    if predicted is None or actual is None:
        return None
    return round(float(predicted) - float(actual), 3)


def _usable_energy(value: float | None) -> bool:
    return value is not None and isfinite(value) and value >= 0.0


def _non_ev_house_observation(snapshot: Snapshot) -> tuple[float, float, str] | None:
    """Separate EV only with explicit membership or independently idle power."""
    house = snapshot.house_load_kw
    ev = snapshot.ev_power_kw
    house_age = physical_source_age(snapshot, "house_load_kw")
    ev_age = snapshot.ev_power_age_seconds
    if (
        not _usable_energy(house)
        or not _usable_energy(ev)
        or house_age is None
        or not 0 <= house_age <= 90
        or ev_age is None
        or not 0 <= ev_age <= 90
        or {"house_load_kw", "ev_power_kw", "ev_status"} & set(snapshot.stale_fields)
    ):
        return None
    if (
        snapshot.ev_connected in (True, False)
        and snapshot.ev_charging is False
        and ev <= 0.05
    ):
        return float(house), 0.0, "idle"
    if not (
        snapshot.ev_connected is True and snapshot.ev_charging is True and ev >= 0.25
    ):
        return None
    if snapshot.ev_load_in_house_load is False:
        return float(house), 0.0, "excluded"
    if snapshot.ev_load_in_house_load is True and ev <= house:
        return float(house - ev), float(ev), "included"
    return None


def _holdout_mae(
    days: list[ForecastValidationDay],
    key: str,
    actual_key: str,
    multiplier: float = 1.0,
) -> float:
    return round(
        fmean(
            abs(float(getattr(day, key)) * multiplier - float(getattr(day, actual_key)))
            for day in days
        ),
        3,
    )


def _qualified_holdout(days: list[ForecastValidationDay]) -> dict[str, object]:
    """Compare candidate corrections on identical, later, near-complete days.

    Never promote a provider, correction, or house reserve from this review.
    The last seven qualified days are untouched by the training calculation.
    """
    result: dict[str, object] = {
        "scope": "chronological_reporting_only",
        "minimum_day_coverage_percent": 98.0,
        "training_minimum_days": 14,
        "holdout_days": 7,
        "required_qualified_days": 21,
        "live_authority": False,
    }
    solar = [
        day
        for day in days
        if day.solar_coverage_percent >= 98.0
        and all(
            _usable_energy(getattr(day, key))
            for key in (
                "actual_solar_kwh",
                "forecast_solar_kwh",
                "open_meteo_kwh",
                "fused_solar_kwh",
            )
        )
    ]
    house = [
        day
        for day in days
        if day.house_coverage_percent >= 98.0
        and _usable_energy(day.actual_house_kwh)
        and _usable_energy(day.house_forecast_kwh)
    ]
    non_ev_house = [
        day
        for day in days
        if day.non_ev_house_coverage_percent >= 98.0
        and _usable_energy(day.actual_non_ev_house_kwh)
        and _usable_energy(day.house_forecast_kwh)
    ]
    result["house_non_ev_note"] = (
        "Compare existing house forecast with independently EV-separated "
        "observations; original forecast training may still include EV load."
    )
    for name, eligible in (
        ("solar", solar),
        ("house", house),
        ("house_non_ev", non_ev_house),
    ):
        if len(eligible) < 21:
            result[name] = {
                "status": "insufficient_evidence",
                "qualified_days": len(eligible),
                "remaining_qualified_days": 21 - len(eligible),
            }
            continue
        train, holdout = eligible[:-7], eligible[-7:]
        actual_key = {
            "solar": "actual_solar_kwh",
            "house": "actual_house_kwh",
            "house_non_ev": "actual_non_ev_house_kwh",
        }[name]
        baseline_key = "fused_solar_kwh" if name == "solar" else "house_forecast_kwh"
        actual_train = sum(float(getattr(day, actual_key)) for day in train)
        predicted_train = sum(float(getattr(day, baseline_key)) for day in train)
        if predicted_train < 1.0:
            result[name] = {
                "status": "insufficient_training_energy",
                "qualified_days": len(eligible),
            }
            continue
        factor = min(max(actual_train / predicted_train, 0.70), 1.30)

        report = {
            "status": "evaluated",
            "qualified_days": len(eligible),
            "training_days": len(train),
            "holdout_start": holdout[0].date.isoformat(),
            "holdout_end": holdout[-1].date.isoformat(),
            "training_correction_factor": round(factor, 3),
            "baseline_mae_kwh": _holdout_mae(holdout, baseline_key, actual_key),
            "corrected_mae_kwh": _holdout_mae(
                holdout, baseline_key, actual_key, factor
            ),
        }
        if name == "house_non_ev":
            # Independent constant-demand candidate trained ONLY on the prior
            # qualified EV-separated observations. The existing forecast may
            # include EV load, so scaling it is not the only useful comparator.
            recent = median(float(day.actual_non_ev_house_kwh) for day in train[-7:])
            errors = [float(day.actual_non_ev_house_kwh) - recent for day in holdout]
            report.update(
                recent_median_training_kwh=round(recent, 3),
                recent_median_mae_kwh=round(fmean(map(abs, errors)), 3),
                recent_median_max_shortfall_kwh=round(max(0.0, max(errors)), 3),
                recent_median_next_kwh=round(
                    median(float(day.actual_non_ev_house_kwh) for day in eligible[-7:]),
                    3,
                ),
            )
            independent_mean = actual_train / len(train)
            report["independent_daily_mean_kwh"] = round(independent_mean, 3)
            report["independent_daily_mean_mae_kwh"] = round(
                fmean(
                    abs(independent_mean - float(day.actual_non_ev_house_kwh))
                    for day in holdout
                ),
                3,
            )
        if name == "house_non_ev":
            # A second prior-only candidate can reflect weekday/weekend
            # demand without using EV demand, future actuals or a small bin.
            weekday = [
                float(day.actual_non_ev_house_kwh)
                for day in train
                if day.date.weekday() < 5
            ]
            weekend = [
                float(day.actual_non_ev_house_kwh)
                for day in train
                if day.date.weekday() >= 5
            ]
            report["weekday_weekend_training_counts"] = {
                "weekday": len(weekday),
                "weekend": len(weekend),
            }
            if min(len(weekday), len(weekend)) >= 3:
                weekday_mean, weekend_mean = fmean(weekday), fmean(weekend)
                report["weekday_weekend_candidate_mae_kwh"] = round(
                    fmean(
                        abs(
                            (weekday_mean if day.date.weekday() < 5 else weekend_mean)
                            - float(day.actual_non_ev_house_kwh)
                        )
                        for day in holdout
                    ),
                    3,
                )
        if name == "solar":
            report.update(
                forecast_solar_mae_kwh=_holdout_mae(
                    holdout, "forecast_solar_kwh", actual_key
                ),
                open_meteo_mae_kwh=_holdout_mae(holdout, "open_meteo_kwh", actual_key),
            )
        if name in ("house", "house_non_ev"):
            # Compare like-for-like errors on the same unseen days. Ties
            # retain the baseline. This selection has no dispatch authority.
            candidates = {
                key.removesuffix("_mae_kwh"): value
                for key, value in report.items()
                if key.endswith("_mae_kwh") and value is not None
            }
            winner = min(candidates, key=candidates.get)
            report["selected_model"] = winner
            report["selected_mae_kwh"] = candidates[winner]
            report["selected_factor"] = {
                "baseline": 1.0,
                "corrected": report["training_correction_factor"],
            }.get(winner)
        result[name] = report
    return result


def _metric(
    days: list[ForecastValidationDay],
    forecast_attribute: str,
    actual_attribute: str,
) -> tuple[int, float | None, float | None, float | None]:
    pairs: list[tuple[float, float]] = []
    for item in days:
        predicted = getattr(item, forecast_attribute)
        actual = getattr(item, actual_attribute)
        if predicted is None or actual is None:
            continue
        pairs.append((float(predicted), float(actual)))
    if not pairs:
        return 0, None, None, None
    errors = [predicted - actual for predicted, actual in pairs]
    percentages = [
        abs(predicted - actual) / actual * 100.0
        for predicted, actual in pairs
        if actual >= 0.5
    ]
    return (
        len(pairs),
        round(fmean(abs(value) for value in errors), 3),
        round(fmean(errors), 3),
        round(fmean(percentages), 1) if percentages else None,
    )


class ForecastValidationEngine:
    """Compare retained day-ahead forecasts with completed observed days."""

    def __init__(
        self,
        *,
        daily_solar_actual: (
            Callable[[list[Snapshot], date], float | None] | None
        ) = None,
    ) -> None:
        self._daily_solar_actual = daily_solar_actual

    def analyse(
        self,
        records: list[Snapshot],
        forecasts: list[ForecastObservation],
        now: datetime,
    ) -> ForecastValidationState:
        """Return rolling provider, fused-solar and house forecast accuracy."""
        if not forecasts:
            return ForecastValidationState()

        latest_by_date: dict[date, ForecastObservation] = {}
        for forecast in forecasts:
            if (
                forecast.target_date >= now.date()
                or forecast.captured_at.tzinfo is None
                or forecast.captured_at.astimezone(now.tzinfo).date()
                >= forecast.target_date
            ):
                continue
            existing = latest_by_date.get(forecast.target_date)
            if existing is None or forecast.captured_at > existing.captured_at:
                latest_by_date[forecast.target_date] = forecast

        records_by_date: dict[date, list[Snapshot]] = {}
        for record in records:
            local_date = record.timestamp.astimezone(now.tzinfo).date()
            if local_date >= now.date():
                continue
            records_by_date.setdefault(local_date, []).append(record)

        days: list[ForecastValidationDay] = []
        for target_date, forecast in sorted(latest_by_date.items()):
            day_records = sorted(
                records_by_date.get(target_date, []),
                key=lambda item: item.timestamp,
            )
            if len(day_records) < 2:
                continue
            item = self._validate_day(target_date, day_records, forecast, now.tzinfo)
            if self._daily_solar_actual is not None:
                direct = self._daily_solar_actual(day_records, target_date)
                if _usable_energy(direct):
                    actual = round(direct, 3)
                    item = replace(
                        item,
                        solar_coverage_percent=100.0,
                        actual_solar_kwh=actual,
                        forecast_solar_error_kwh=_error(
                            forecast.forecast_solar_kwh, actual
                        ),
                        open_meteo_error_kwh=_error(forecast.open_meteo_kwh, actual),
                        fused_solar_error_kwh=_error(forecast.fused_solar_kwh, actual),
                    )
            if (
                item.solar_coverage_percent >= MIN_DAY_COVERAGE_PERCENT
                or item.house_coverage_percent >= MIN_DAY_COVERAGE_PERCENT
            ):
                days.append(item)

        if not days:
            return ForecastValidationState(status="learning")

        fs_count, fs_mae, fs_bias, fs_mape = _metric(
            days, "forecast_solar_kwh", "actual_solar_kwh"
        )
        om_count, om_mae, om_bias, om_mape = _metric(
            days, "open_meteo_kwh", "actual_solar_kwh"
        )
        fused_count, fused_mae, fused_bias, fused_mape = _metric(
            days, "fused_solar_kwh", "actual_solar_kwh"
        )
        house_count, house_mae, house_bias, house_mape = _metric(
            days, "house_forecast_kwh", "actual_house_kwh"
        )

        source_mae = {
            source: mae
            for source, mae in (
                ("forecast_solar", fs_mae),
                ("open_meteo", om_mae),
                ("fused", fused_mae),
            )
            if mae is not None
        }
        best_source = (
            min(source_mae, key=source_mae.get) if source_mae else "unavailable"
        )

        fused_pairs = [
            (float(item.fused_solar_kwh), float(item.actual_solar_kwh))
            for item in days
            if item.fused_solar_kwh is not None and item.actual_solar_kwh is not None
        ]
        correction: float | None = None
        if len(fused_pairs) >= MIN_READY_DAYS:
            forecast_total = sum(predicted for predicted, _ in fused_pairs)
            actual_total = sum(actual for _, actual in fused_pairs)
            if forecast_total >= 1.0:
                correction = round(
                    min(max(actual_total / forecast_total, 0.70), 1.30),
                    3,
                )

        evidence_days = max(fused_count, fs_count, om_count, house_count)
        ready = evidence_days >= MIN_READY_DAYS
        confidence = round(
            min(evidence_days / TARGET_CONFIDENCE_DAYS, 1.0) * 100.0,
            1,
        )
        retained = tuple(days[-30:])
        return ForecastValidationState(
            ready=ready,
            status="ready" if ready else "learning",
            days_validated=len(days),
            solar_days_validated=max(fs_count, om_count, fused_count),
            house_days_validated=house_count,
            confidence_percent=confidence,
            best_solar_source=best_source,
            forecast_solar_mae_kwh=fs_mae,
            forecast_solar_bias_kwh=fs_bias,
            forecast_solar_mape_percent=fs_mape,
            open_meteo_mae_kwh=om_mae,
            open_meteo_bias_kwh=om_bias,
            open_meteo_mape_percent=om_mape,
            fused_solar_mae_kwh=fused_mae,
            fused_solar_bias_kwh=fused_bias,
            fused_solar_mape_percent=fused_mape,
            house_mae_kwh=house_mae,
            house_bias_kwh=house_bias,
            house_mape_percent=house_mape,
            suggested_fused_correction_factor=correction,
            latest=retained[-1] if retained else None,
            days=retained,
            qualified_holdout=_qualified_holdout(days),
        )

    def _validate_day(
        self,
        target_date: date,
        records: list[Snapshot],
        forecast: ForecastObservation,
        local_tz,
    ) -> ForecastValidationDay:
        solar_kwh = 0.0
        house_kwh = 0.0
        grid_import_kwh = 0.0
        day_rate_import_kwh = 0.0
        solar_minutes = 0.0
        house_minutes = 0.0
        non_ev_house_minutes = 0.0
        non_ev_house_kwh = 0.0
        ev_in_house_kwh = 0.0
        grid_minutes = 0.0
        previous_house = _non_ev_house_observation(records[0])
        excluded_minutes: dict[str, float] = {}

        for current, following in zip(records, records[1:], strict=False):
            seconds = (
                following.timestamp.astimezone(UTC) - current.timestamp.astimezone(UTC)
            ).total_seconds()
            left_house = previous_house
            previous_house = _non_ev_house_observation(following)
            if not 0 < seconds <= MAX_SAMPLE_GAP_MINUTES * 60:
                if seconds > 0:
                    excluded_minutes["sample_gap"] = (
                        excluded_minutes.get("sample_gap", 0.0) + seconds / 60.0
                    )
                continue
            minutes = seconds / 60.0
            hours = minutes / 60.0
            stale = current.stale_fields
            if _usable_energy(current.solar_power_kw) and "solar_power_kw" not in stale:
                solar_kwh += float(current.solar_power_kw) * hours
                solar_minutes += minutes
            if _usable_energy(current.house_load_kw) and "house_load_kw" not in stale:
                house_kwh += float(current.house_load_kw) * hours
                house_minutes += minutes
            if (
                left_house is not None
                and previous_house is not None
                and left_house[2] == previous_house[2]
                and seconds <= 360.0
            ):
                non_ev_house_kwh += left_house[0] * hours
                ev_in_house_kwh += left_house[1] * hours
                non_ev_house_minutes += minutes
            else:
                reason = (
                    "sample_gap"
                    if seconds > 360.0
                    else (
                        "missing_or_unverified_endpoint"
                        if left_house is None or previous_house is None
                        else "ev_scope_transition"
                    )
                )
                excluded_minutes[reason] = excluded_minutes.get(reason, 0.0) + minutes
            if _usable_energy(current.grid_import_kw) and "grid_import_kw" not in stale:
                imported = float(current.grid_import_kw) * hours
                grid_import_kwh += imported
                grid_minutes += minutes
                if not current.cheap_period_confirmed:
                    day_rate_import_kwh += imported

        start = datetime.combine(target_date, time.min, tzinfo=local_tz)
        end = datetime.combine(
            target_date + timedelta(days=1), time.min, tzinfo=local_tz
        )
        day_minutes = (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds() / 60
        solar_coverage = min(solar_minutes / day_minutes * 100.0, 100.0)
        house_coverage = min(house_minutes / day_minutes * 100.0, 100.0)
        grid_coverage = min(grid_minutes / day_minutes * 100.0, 100.0)
        non_ev_coverage = min(non_ev_house_minutes / day_minutes * 100.0, 100.0)
        unbracketed = max(
            day_minutes - non_ev_house_minutes - sum(excluded_minutes.values()), 0.0
        )
        if unbracketed > 0:
            excluded_minutes["unbracketed_day_edges"] = unbracketed
        actual_solar = (
            round(solar_kwh, 3) if solar_coverage >= MIN_DAY_COVERAGE_PERCENT else None
        )
        actual_house = (
            round(house_kwh, 3) if house_coverage >= MIN_DAY_COVERAGE_PERCENT else None
        )
        battery_values = [
            float(item.battery_soc) for item in records if item.battery_soc is not None
        ]

        return ForecastValidationDay(
            date=target_date,
            samples=len(records),
            solar_coverage_percent=round(solar_coverage, 1),
            house_coverage_percent=round(house_coverage, 1),
            grid_coverage_percent=round(grid_coverage, 1),
            actual_solar_kwh=actual_solar,
            actual_house_kwh=actual_house,
            non_ev_house_coverage_percent=round(non_ev_coverage, 1),
            non_ev_house_excluded_minutes={
                reason: round(minutes, 2)
                for reason, minutes in excluded_minutes.items()
            },
            actual_non_ev_house_kwh=(
                round(non_ev_house_kwh, 3)
                if non_ev_coverage >= MIN_DAY_COVERAGE_PERCENT
                else None
            ),
            observed_ev_in_house_kwh=(
                round(ev_in_house_kwh, 3)
                if non_ev_coverage >= MIN_DAY_COVERAGE_PERCENT
                else None
            ),
            actual_grid_import_kwh=(
                round(grid_import_kwh, 3)
                if grid_coverage >= MIN_DAY_COVERAGE_PERCENT
                else None
            ),
            actual_day_rate_import_kwh=(
                round(day_rate_import_kwh, 3)
                if grid_coverage >= MIN_DAY_COVERAGE_PERCENT
                else None
            ),
            actual_min_battery_soc_percent=(
                round(min(battery_values), 1) if battery_values else None
            ),
            forecast_solar_kwh=_round(forecast.forecast_solar_kwh),
            open_meteo_kwh=_round(forecast.open_meteo_kwh),
            fused_solar_kwh=_round(forecast.fused_solar_kwh),
            house_forecast_kwh=_round(forecast.house_kwh),
            forecast_solar_error_kwh=_error(forecast.forecast_solar_kwh, actual_solar),
            open_meteo_error_kwh=_error(forecast.open_meteo_kwh, actual_solar),
            fused_solar_error_kwh=_error(forecast.fused_solar_kwh, actual_solar),
            house_error_kwh=_error(forecast.house_kwh, actual_house),
            protection_state=forecast.protection_state,
            required_morning_soc_percent=_round(
                forecast.required_morning_soc_percent, 1
            ),
            forecast_confidence_percent=_round(forecast.confidence_percent, 1),
        )
