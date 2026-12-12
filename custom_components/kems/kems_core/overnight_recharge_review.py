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


def _delivery_evidence(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarise observed power without turning sample means into energy."""
    total = sum(row["samples"] for row in rows)
    slots = []
    for row in rows:
        slot = {"slot": row["slot"], "samples": row["samples"]}
        for count_key, mean_key in (
            ("target_samples", "mean_target_kw"),
            ("fresh_delivery_samples", "mean_observed_charge_kw"),
        ):
            count = row.get(count_key)
            mean = _number(row.get(mean_key))
            valid = (
                type(count) is int
                and 0 <= count <= row["samples"]
                and (count == 0 or (mean is not None and mean >= 0))
            )
            slot[count_key] = count if valid else None
            slot[mean_key] = mean if valid and count else None
        slots.append(slot)

    result: dict[str, Any] = {
        "scope": "independent_sample_weighted_power_not_energy",
        "samples": total,
        "half_hours": slots,
        "paired_sample_comparison_verified": False,
        "continuous_energy_verified": False,
        "capacity_or_efficiency_change_authorised": False,
        "hardware_write_authorised": False,
    }
    for prefix, count_key, mean_key in (
        ("target", "target_samples", "mean_target_kw"),
        ("delivery", "fresh_delivery_samples", "mean_observed_charge_kw"),
    ):
        counts_known = all(slot[count_key] is not None for slot in slots)
        count = sum(slot[count_key] for slot in slots) if counts_known else None
        result[f"{prefix}_samples"] = count
        result[f"{prefix}_missing_samples"] = (
            total - count if count is not None else None
        )
        result[f"{prefix}_sample_weighted_mean_kw"] = (
            round(
                sum(
                    slot[count_key] * slot[mean_key]
                    for slot in slots
                    if slot[count_key]
                )
                / count,
                3,
            )
            if count
            else None
        )
    result["note"] = (
        "Weighted by sample counts, not elapsed time; the target and delivery "
        "cohorts need not be paired. Rounded half-hour means are not a meter "
        "or a capacity/efficiency estimate."
    )
    return result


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
            "sampled_power_delivery": _delivery_evidence(rows),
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
