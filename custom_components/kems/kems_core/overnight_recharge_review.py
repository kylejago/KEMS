"""Read-only recharge model comparison; never infer usable battery capacity."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if isfinite(result) else None


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(UTC) if parsed.utcoffset() is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def overnight_recharge_model_review(
    summary: dict[str, Any],
    *,
    now: datetime,
    window_hours: Any,
    capacity_kwh: Any,
    charge_kw: Any,
    charge_efficiency: Any,
) -> dict[str, Any]:
    """Compare sampled boundary SOC with today's configured ideal charge model.

    The retained samples are not an independent energy meter or a persisted
    pre-window forecast. Never adjust capacity, efficiency or dispatch from
    this comparison, even when multiple observations agree.
    """
    result: dict[str, Any] = {
        "status": "insufficient_attributed_boundary_samples",
        "reporting_only": True,
        "historical_configuration_verified": False,
        "continuous_energy_verified": False,
        "capacity_or_efficiency_change_authorised": False,
        "hardware_write_authorised": False,
    }
    hours = _number(window_hours)
    capacity = _number(capacity_kwh)
    power = _number(charge_kw)
    efficiency = _number(charge_efficiency)
    if (
        hours is None
        or not 0 < hours <= 6
        or hours * 2 != int(hours * 2)
        or capacity is None
        or capacity <= 0
        or power is None
        or power <= 0
        or efficiency is None
        or not 0 < efficiency <= 1
        or now.utcoffset() is None
    ):
        result["status"] = "invalid_or_unsupported_configured_model"
        return result
    rows = summary.get("half_hours")
    count = int(hours * 2)
    if not isinstance(rows, list) or len(rows) < count:
        return result
    rows = rows[-count:]
    if not all(isinstance(row, dict) for row in rows):
        return result
    slots = [_timestamp(row.get("slot")) for row in rows]
    start = slots[0]
    if start is None or any(
        at != start + timedelta(minutes=30 * i) for i, at in enumerate(slots)
    ):
        return result
    end = start + timedelta(hours=hours)
    if not end <= now.astimezone(UTC) <= end + timedelta(hours=24):
        return result
    versions = set()
    connections: Counter[str] = Counter()
    for row in rows:
        version_counts = row.get("manifest_version_counts")
        connection_counts = row.get("ev_connection_scope_counts")
        samples = row.get("samples")
        if (
            row.get("legacy_unspecified_samples") != 0
            or not isinstance(samples, int)
            or samples <= 0
            or not isinstance(version_counts, dict)
            or len(version_counts) != 1
            or not isinstance(connection_counts, dict)
            or any(
                not isinstance(value, int) or value < 0
                for value in connection_counts.values()
            )
            or sum(connection_counts.values()) != samples
        ):
            return result
        version, version_count = next(iter(version_counts.items()))
        if (
            not isinstance(version, str)
            or version == "unknown"
            or version_count != samples
        ):
            return result
        versions.add(version)
        connections.update(connection_counts)
    if len(versions) != 1:
        return result
    first_at = _timestamp(rows[0].get("first_soc_sample_at"))
    last_at = _timestamp(rows[-1].get("last_soc_sample_at"))
    first_soc = _number(rows[0].get("first_observed_soc_percent"))
    last_soc = _number(rows[-1].get("last_observed_soc_percent"))
    if (
        first_at is None
        or last_at is None
        or not start <= first_at <= start + timedelta(minutes=2)
        or not end - timedelta(minutes=2) <= last_at < end
        or first_soc is None
        or last_soc is None
        or not 0 <= first_soc <= 100
        or not 0 <= last_soc <= 100
    ):
        return result

    stored_model = power * hours * efficiency
    predicted = min(100.0, first_soc + 100.0 * stored_model / capacity)
    result.update(
        {
            "status": "sampled_model_comparison_available",
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "first_soc_sample_at": first_at.isoformat(),
            "last_soc_sample_at": last_at.isoformat(),
            "manifest_version_at_setup": next(iter(versions)),
            "samples": sum(connections.values()),
            "ev_connection_scope_counts": dict(connections),
            "configured_capacity_kwh": capacity,
            "configured_charge_kw": power,
            "configured_charge_efficiency": efficiency,
            "ideal_model_stored_kwh": round(stored_model, 3),
            "sampled_start_soc_percent": first_soc,
            "sampled_end_soc_percent": last_soc,
            "current_model_end_soc_percent": round(predicted, 3),
            "sampled_minus_model_percentage_points": round(last_soc - predicted, 3),
            "note": (
                "Current configured ideal full-power model, not the historical "
                "forecast or measured stored energy. Sampled SOC may be rounded, "
                "delayed or affected by BMS calibration, taper and unavailable "
                "intervals. No battery capacity or efficiency inferred."
            ),
        }
    )
    return result
