"""Local high-resolution physical history comparisons, never control authority."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import UTC, date, datetime, time, timedelta
from statistics import median

from .supplier_charges import _finite
from .supplier_intervals import _LONDON, _utc

FORMAT = "kems-physical-calibration-v1"
_UNITS = {
    "battery_power": "kW",
    "battery_soc": "%",
    "import_total": "kWh",
    "export_total": "kWh",
}
_POWER_GAP = timedelta(seconds=90)
_SOC_GAP = timedelta(minutes=15)
_COUNTER_ANCHOR = timedelta(minutes=30)


def _parse_series(raw, key, entity, now):
    if (
        not isinstance(raw, dict)
        or not entity
        or raw.get("entity_id") != entity
        or raw.get("unit") != _UNITS[key]
    ):
        raise ValueError("Unbound physical calibration source")
    rows = raw.get("rows")
    if not isinstance(rows, list) or not 2 <= len(rows) <= 100000:
        raise ValueError("Invalid physical history size")
    stamps = []
    values = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError("Invalid physical observation")
        stamp = _utc(row[0])
        value = _finite(row[1])
        if (
            stamp is None
            or stamp > now
            or (stamps and stamp <= stamps[-1])
            or (row[1] is not None and value is None)
            or (
                value is not None
                and (
                    (key == "battery_power" and abs(value) > 100)
                    or (key == "battery_soc" and not 0 <= value <= 100)
                    or (key.endswith("_total") and not 0 <= value <= 1e9)
                )
            )
        ):
            raise ValueError("Invalid physical history value or timestamp")
        stamps.append(stamp)
        values.append(value)
    return stamps, values


def _charge_kwh(power, start, end):
    """State-hold integration only across short, bracketed charging observations."""
    stamps, values = power
    index = bisect_right(stamps, start) - 1
    if index < 0:
        return None
    cursor = start
    kwh = 0.0
    while cursor < end:
        if index + 1 >= len(stamps):
            return None
        left, right = stamps[index : index + 2]
        v, next_v = values[index : index + 2]
        if (
            right - left > _POWER_GAP
            or v is None
            or next_v is None
            or v > 0.05
            or next_v > 0.05
            or not left <= cursor < right
        ):
            return None
        stop = min(right, end)
        kwh += max(-v, 0.0) * (stop - cursor).total_seconds() / 3600
        cursor = stop
        index += 1
    return kwh


def _overnight_blocks(power, soc, now):
    """Find contiguous measured mid-SOC rises; no full-window extrapolation."""
    stamps, values = soc
    today = now.astimezone(_LONDON).date()
    day = max(stamps[0].astimezone(_LONDON).date(), today - timedelta(days=30))
    results = []
    while day <= today:
        start = datetime.combine(day - timedelta(days=1), time(23, 30), _LONDON)
        end = datetime.combine(day, time(5, 30), _LONDON)
        if end > now:
            break
        lo = bisect_left(stamps, start.astimezone(UTC))
        hi = bisect_right(stamps, end.astimezone(UTC))
        best = None
        block = None
        for i in range(lo, hi - 1):
            a, b = stamps[i : i + 2]
            x, y = values[i : i + 2]
            kwh = None
            if (
                x is not None
                and y is not None
                and 20 <= x < y <= 80
                and y - x <= 4
                and b - a <= _SOC_GAP
            ):
                kwh = _charge_kwh(power, a, b)
            if kwh is None or kwh <= 0:
                block = None
                continue
            if block is None:
                block = {"start": a, "end": b, "start_soc": x, "end_soc": y, "kwh": kwh}
            else:
                block["end"] = b
                block["end_soc"] = y
                block["kwh"] += kwh
            if best is None or block["end_soc"] - block["start_soc"] > (
                best["end_soc"] - best["start_soc"]
            ):
                best = dict(block)
        if hi > lo:
            row = {"date": day.isoformat(), "soc_observations": hi - lo}
            if best is not None:
                delta = best["end_soc"] - best["start_soc"]
                row.update(
                    start=best["start"].isoformat(),
                    end=best["end"].isoformat(),
                    soc_rise_percent=delta,
                    sampled_charge_kwh=round(best["kwh"], 6),
                    mid_soc_candidate=delta >= 20,
                    implied_sampled_kwh_per_soc_percent=(
                        round(best["kwh"] / delta, 6) if delta >= 20 else None
                    ),
                )
            else:
                row["mid_soc_candidate"] = False
            results.append(row)
        day += timedelta(days=1)
    return results[-31:]


def _empirical_charge_prediction(windows):
    """Chronological holdout evaluation of observed mid-SOC energy response."""
    candidates = [row for row in windows if row.get("mid_soc_candidate") is True]
    result = {
        "status": "insufficient_distinct_nights",
        "candidate_nights": len(candidates),
        "control_authorised": False,
        "capacity_or_efficiency_change_authorised": False,
        "scope": "sampled_mid_soc_charge_response_only",
    }
    if len(candidates) < 5:
        return result
    training = candidates[:-2]
    holdout = candidates[-2:]
    ratios = [row["sampled_charge_kwh"] / row["soc_rise_percent"] for row in training]
    fitted = median(ratios)
    checks = []
    for row in holdout:
        predicted = row["sampled_charge_kwh"] / fitted
        checks.append(
            {
                "date": row["date"],
                "observed_soc_rise_percent": row["soc_rise_percent"],
                "predicted_soc_rise_percent": round(predicted, 4),
                "absolute_error_percentage_points": round(
                    abs(predicted - row["soc_rise_percent"]), 4
                ),
            }
        )
    maximum_error = max(row["absolute_error_percentage_points"] for row in checks)
    spread = (max(ratios) - min(ratios)) / fitted
    qualified = maximum_error <= 2 and spread <= 0.05
    result.update(
        status="shadow_candidate" if qualified else "shadow_validation_failed",
        training_dates=[row["date"] for row in training],
        holdout=checks,
        fitted_sampled_kwh_per_soc_percent=round(fitted, 6),
        training_relative_spread=round(spread, 6),
        holdout_max_absolute_error_percentage_points=maximum_error,
        validated_mid_soc_only=True,
        full_charge_time_prediction_approved=False,
    )
    return result


def _high_soc_completion_shadow(power, soc, now):
    """Measure first reported 80-to-100% completion, never extrapolate."""
    stamps, values = soc
    today = now.astimezone(_LONDON).date()
    day = max(stamps[0].astimezone(_LONDON).date(), today - timedelta(days=30))
    windows = []
    while day <= today:
        start = datetime.combine(day - timedelta(days=1), time(23, 30), _LONDON)
        end = datetime.combine(day, time(5, 30), _LONDON)
        if end > now:
            break
        lo = bisect_left(stamps, start.astimezone(UTC))
        hi = bisect_right(stamps, end.astimezone(UTC))
        anchor = None
        energy = 0.0
        for i in range(lo, hi - 1):
            a, b = stamps[i : i + 2]
            x, y = values[i : i + 2]
            if anchor is None:
                if x != 80:
                    continue
                anchor = a
                energy = 0.0
            if (
                x is None
                or y is None
                or not 80 <= x <= y <= 100
                or y - x > 4
                or b - a > _SOC_GAP
            ):
                anchor = None
                continue
            kwh = _charge_kwh(power, a, b)
            if kwh is None:
                anchor = None
                continue
            energy += kwh
            if y == 100:
                if energy > 0:
                    windows.append(
                        {
                            "date": day.isoformat(),
                            "start": anchor.isoformat(),
                            "end": b.isoformat(),
                            "observed_minutes": (b - anchor).total_seconds() / 60,
                            "sampled_charge_kwh": round(energy, 6),
                        }
                    )
                break
        day += timedelta(days=1)
    result = {
        "status": "insufficient_distinct_nights",
        "scope": "observed_80_to_first_reported_100_only",
        "windows": windows,
        "candidate_nights": len(windows),
        "control_authorised": False,
        "capacity_or_efficiency_change_authorised": False,
        "full_charge_time_prediction_approved": False,
    }
    if len(windows) < 5:
        return result
    training, holdout = windows[:-2], windows[-2:]
    durations = [row["observed_minutes"] for row in training]
    fitted = median(durations)
    spread = (max(durations) - min(durations)) / fitted
    checks = [
        {
            "date": row["date"],
            "observed_minutes": round(row["observed_minutes"], 3),
            "predicted_minutes": round(fitted, 3),
            "absolute_error_minutes": round(abs(row["observed_minutes"] - fitted), 3),
        }
        for row in holdout
    ]
    maximum_error = max(abs(row["observed_minutes"] - fitted) for row in holdout)
    result.update(
        status=(
            "shadow_candidate"
            if maximum_error <= 15 and spread <= 0.20
            else "shadow_validation_failed"
        ),
        training_dates=[row["date"] for row in training],
        fitted_minutes=round(fitted, 3),
        training_relative_spread=round(spread, 6),
        holdout=checks,
        holdout_max_absolute_error_minutes=round(maximum_error, 3),
    )
    return result


def _combined_charge_shadow(mid_windows, high):
    """Join only same-night, exactly contiguous measured 20-to-100% blocks."""
    mid = {row["date"]: row for row in mid_windows if row.get("mid_soc_candidate")}
    pairs = []
    for row in high["windows"]:
        lower = mid.get(row["date"])
        if (
            lower is None
            or lower["soc_rise_percent"] != 60
            or lower["end"] != row["start"]
        ):
            continue
        duration = (
            datetime.fromisoformat(lower["end"])
            - datetime.fromisoformat(lower["start"])
        ).total_seconds() / 60
        if duration > 0:
            pairs.append(
                {
                    "date": row["date"],
                    "mid_minutes": duration,
                    "high_minutes": row["observed_minutes"],
                    "observed_minutes": duration + row["observed_minutes"],
                }
            )
    result = {
        "status": "insufficient_distinct_nights",
        "scope": "contiguous_reported_20_to_first_100_only",
        "candidate_nights": len(pairs),
        "windows": pairs,
        "control_authorised": False,
        "full_charge_time_prediction_approved": False,
    }
    if len(pairs) < 5:
        return result
    train, holdout = pairs[:-2], pairs[-2:]
    mid_fit = median(row["mid_minutes"] for row in train)
    high_fit = median(row["high_minutes"] for row in train)
    errors = [abs(row["observed_minutes"] - mid_fit - high_fit) for row in holdout]
    # Component errors must not cancel each other in the total.
    component_error = max(
        abs(row[key] - fit)
        for row in holdout
        for key, fit in (("mid_minutes", mid_fit), ("high_minutes", high_fit))
    )
    result.update(
        status=(
            "shadow_candidate"
            if max(errors) <= 20 and component_error <= 15
            else "shadow_validation_failed"
        ),
        training_dates=[row["date"] for row in train],
        predicted_minutes=round(mid_fit + high_fit, 3),
        holdout_max_absolute_error_minutes=round(max(errors), 3),
        holdout_max_component_error_minutes=round(component_error, 3),
    )
    return result


def _counter_days(series, complete, now):
    stamps, values = series
    rows = []
    first_day = stamps[0].astimezone(_LONDON).date()
    last_day = stamps[-1].astimezone(_LONDON).date()
    for label, supplier in sorted(complete.items()):
        day = date.fromisoformat(label)
        if not first_day <= day < last_day or day >= now.astimezone(_LONDON).date():
            continue
        start = datetime.combine(day, time.min, _LONDON).astimezone(UTC)
        end = datetime.combine(day + timedelta(days=1), time.min, _LONDON).astimezone(
            UTC
        )
        a = bisect_right(stamps, start) - 1
        b = bisect_left(stamps, start)
        c = bisect_right(stamps, end) - 1
        d = bisect_left(stamps, end)
        row = {"date": label, "supplier_kwh": supplier}
        if (
            a < 0
            or d >= len(stamps)
            or start - stamps[a] > _COUNTER_ANCHOR
            or stamps[b] - start > _COUNTER_ANCHOR
            or end - stamps[c] > _COUNTER_ANCHOR
            or stamps[d] - end > _COUNTER_ANCHOR
        ):
            row["status"] = "boundary_anchors_missing"
        else:
            observed = values[a : d + 1]
            unknown = sum(value is None for value in observed)
            decreases = sum(
                x is not None and y is not None and y < x
                for x, y in zip(observed, observed[1:], strict=False)
            )
            row["unavailable_observations"] = unknown
            row["adjacent_numeric_decreases"] = decreases
            numeric = [value for value in observed if value is not None]
            row["numeric_decreases_including_across_outages"] = sum(
                y < x for x, y in zip(numeric, numeric[1:], strict=False)
            )
            if unknown or decreases:
                row["status"] = "unknown_or_decreasing_counter"
                row["rejection_detail"] = (
                    "unavailable_and_decreasing"
                    if unknown and decreases
                    else "unavailable_states" if unknown else "numeric_decrease"
                )
            else:
                # Counter timestamps bracket rather than measure midnight.
                # Allow one 0.1 kWh register increment for the two endpoints.
                lower = max(values[c] - values[b] - 0.1, 0.0)
                upper = max(values[d] - values[a] + 0.1, 0.0)
                row.update(
                    status=(
                        "supplier_within_candidate_bounds"
                        if lower <= supplier <= upper
                        else "supplier_outside_candidate_bounds"
                    ),
                    counter_lower_kwh=round(lower, 6),
                    counter_upper_kwh=round(upper, 6),
                    start_bracket=[stamps[a].isoformat(), stamps[b].isoformat()],
                    end_bracket=[stamps[c].isoformat(), stamps[d].isoformat()],
                )
        rows.append(row)
    return rows[-31:]


def review_physical_calibration(payload, *, sources, supplier_days, now):
    if (
        not isinstance(payload, dict)
        or payload.get("format") != FORMAT
        or payload.get("source") != "ha_history_state_export"
        or not isinstance(payload.get("series"), dict)
        or set(payload["series"]) != set(_UNITS)
    ):
        raise ValueError("Invalid physical calibration reference")
    series = {
        key: _parse_series(payload["series"][key], key, sources.get(key), now)
        for key in _UNITS
    }
    battery = _overnight_blocks(series["battery_power"], series["battery_soc"], now)
    high = _high_soc_completion_shadow(
        series["battery_power"], series["battery_soc"], now
    )
    return {
        "status": "reviewed_reporting_only",
        "observations": {key: len(value[0]) for key, value in series.items()},
        "battery": {
            "overnight_windows": battery,
            "mid_soc_candidates": sum(row["mid_soc_candidate"] for row in battery),
            "empirical_shadow_prediction": _empirical_charge_prediction(battery),
            "high_soc_completion_shadow": high,
            "combined_completion_shadow": _combined_charge_shadow(battery, high),
            "window_basis": "local_2330_to_0530_analysis_not_tariff_confirmation",
            "continuous_physical_energy_verified": False,
            "capacity_or_efficiency_change_authorised": False,
        },
        "import_counter": _counter_days(
            series["import_total"], supplier_days.get("electricity_import", {}), now
        ),
        "export_counter": _counter_days(
            series["export_total"], supplier_days.get("electricity_export", {}), now
        ),
        "counter_physical_provenance_verified": False,
        "meter_backfill_approved": False,
        "reward_or_roi_write_authorised": False,
        "hardware_write_authorised": False,
    }
