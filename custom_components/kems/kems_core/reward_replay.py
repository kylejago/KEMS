"""Independent reward-hour inputs for historical Agile model replay.

These helpers never read live SOC, metered reward consumption or hardware
commands. A supplier-joined window is a model opportunity, not proof of a
supplier refund, physical control authority or actual battery routing.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any

REWARD_CAP_KWH = 16.0
MAX_BOUNDARY_SAMPLE_SECONDS = 120.0
RewardWindow = tuple[datetime, datetime]


def _utc(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else None


def confirmed_reward_replay_windows(
    observations: Iterable[dict[str, Any]], *, now: datetime
) -> tuple[RewardWindow, ...]:
    """Accept only elapsed, exact independently joined one-hour windows."""
    windows = set()
    for observation in observations:
        if not isinstance(observation, dict):
            continue
        if observation.get("booking_source") != "octopus_joined_events":
            continue
        start = _utc(observation.get("start"))
        end = _utc(observation.get("end"))
        if (
            start is not None
            and end is not None
            and end - start == timedelta(hours=1)
            and start < now.astimezone(UTC)
        ):
            windows.add((start, end))
    ordered = sorted(windows)
    # Conflicting overlapping receipts cannot create two reward allowances.
    return tuple(
        window
        for window in ordered
        if not any(
            other != window and other[0] < window[1] and other[1] > window[0]
            for other in ordered
        )
    )


def reward_windows_for_records(
    windows: tuple[RewardWindow, ...], records: list[Any]
) -> tuple[RewardWindow, ...]:
    """Restrict cache identity and replay to the actual represented time span."""
    if not windows or len(records) < 2:
        return ()
    # Collect the timestamps once. min/max still inspect every record, so
    # unsorted history, late backfill and exact boundary semantics are intact.
    stamps = [record.timestamp for record in records]
    start = min(stamps)
    end = max(stamps)
    return tuple(window for window in windows if window[0] < end and window[1] > start)


def reward_replay_step(
    *,
    battery_kwh: float,
    capacity_kwh: float,
    remaining_reward_kwh: float,
    hours: float,
    load_kwh: float,
    solar_kwh: float,
    charge_efficiency: float,
    max_charge_kw: float,
    inverter_limit_kw: float,
    site_import_limit_kw: float | None,
    ev_charging: bool,
) -> dict[str, float] | None:
    """Model one elapsed joined interval, respecting its own import budget.

    Energy stored in the battery is DC-equivalent, matching Agile replay's
    existing accounting convention. Household demand is not curtailed; only
    discretionary grid charge is bounded by the remaining reward allowance.
    """
    values = (
        battery_kwh,
        capacity_kwh,
        remaining_reward_kwh,
        hours,
        load_kwh,
        solar_kwh,
        charge_efficiency,
        max_charge_kw,
        inverter_limit_kw,
    )
    if (
        not all(isfinite(value) and value >= 0.0 for value in values)
        or not 0.0 < hours <= 0.5
        or not 0.0 < charge_efficiency <= 1.0
        or not 0.0 <= battery_kwh <= capacity_kwh
        or capacity_kwh <= 0.0
        or remaining_reward_kwh <= 0.0
        or (
            site_import_limit_kw is not None
            and (not isfinite(site_import_limit_kw) or site_import_limit_kw <= 0.0)
        )
    ):
        return None
    solar_home = min(load_kwh, solar_kwh, inverter_limit_kw * hours)
    home_import = max(load_kwh - solar_home, 0.0)
    solar_left = max(solar_kwh - solar_home, 0.0)
    power_limit = min(max_charge_kw, inverter_limit_kw)
    if ev_charging:
        power_limit = min(power_limit, 5.0)
    input_headroom = max(capacity_kwh - battery_kwh, 0.0) / charge_efficiency
    solar_charge = min(solar_left, power_limit * hours, input_headroom)
    grid_charge = min(
        max(power_limit * hours - solar_charge, 0.0),
        max(input_headroom - solar_charge, 0.0),
        max(remaining_reward_kwh - home_import, 0.0),
    )
    if site_import_limit_kw is not None:
        grid_charge = min(
            grid_charge,
            max((site_import_limit_kw - 0.75) * hours - home_import, 0.0),
        )
    grid_import = home_import + grid_charge
    return {
        "grid_import": grid_import,
        "solar_home": solar_home,
        "solar_battery": solar_charge * charge_efficiency,
        "grid_battery": grid_charge * charge_efficiency,
        "curtailed": max(solar_left - solar_charge, 0.0),
        "remaining_reward_kwh": max(remaining_reward_kwh - grid_import, 0.0),
    }
