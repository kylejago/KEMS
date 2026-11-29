"""Meter-backed *completed* Happy Hour slot flow presentation.

This is reporting only. The independent reward-hour financial ledger remains
unchanged and is authoritative for credit estimates. Source-side routing is
explicitly inferred from validated physical energy balances, not measured
as a grid/solar-to-house/battery separation.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any

from .kems_core.slot_flow import build_slot_flow

_MAX_GAP = timedelta(minutes=10)
_EPSILON = 1e-6


def _dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else None
    if isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return result.astimezone(UTC) if result.tzinfo else None
        except ValueError:
            pass
    return None


def _value(item: Any, field: str) -> float | None:
    try:
        value = float(getattr(item, field, None))
    except (TypeError, ValueError, OverflowError):
        return None
    return value if isfinite(value) else None


def _integrate(
    records: list[Any],
    *,
    start: datetime,
    end: datetime,
    field: str,
    sign: int = 0,
) -> tuple[float, bool]:
    """Integrate sampled power with a bounded ten-minute coverage gap."""
    samples: list[tuple[datetime, float]] = []
    for item in records:
        timestamp = _dt(getattr(item, "timestamp", None))
        # Future observations cannot be the <=start seed or contribute to a
        # bounded [start, end] integral. Filter before parsing value or sorting.
        # Retain all <=end points (including duplicates and late past samples)
        # so the stable timestamp+value sort and gap rules stay unchanged.
        if timestamp is None or timestamp > end:
            continue
        value = _value(item, field)
        if value is None:
            continue
        if sign == -1:
            value = max(-value, 0.0)
        elif sign == 1:
            value = max(value, 0.0)
        else:
            value = max(value, 0.0)
        samples.append((timestamp, value))
    samples.sort()
    seed = next((v for v in reversed(samples) if v[0] <= start), None)
    if seed is None or start - seed[0] > _MAX_GAP:
        return 0.0, False
    cursor, power = start, seed[1]
    energy = 0.0
    for at, new_power in samples:
        if at <= start or at <= cursor:
            continue
        if at > end:
            break
        if at - cursor > _MAX_GAP:
            return 0.0, False
        energy += power * (at - cursor).total_seconds() / 3600.0
        cursor, power = at, new_power
    if end - cursor > _MAX_GAP:
        return 0.0, False
    return energy + power * (end - cursor).total_seconds() / 3600.0, True


def _mask_unreconciled_flow(
    slot: dict[str, Any],
    *,
    booking_id: str | None,
    import_kwh: float | None,
    reason: str,
    balance_kwh: float | None = None,
) -> None:
    """Do not present stale simulated Home discharge as observed Happy Hour flow.

    Preserve independently observed import, when available. All other
    physical source routes remain unknown until the site balance reconciles.
    Never modify optimiser/settlement slot fields or credit receipts.
    """
    for key in (
        "flow_grid_kwh",
        "flow_grid_export_kwh",
        "flow_solar_kwh",
        "flow_solar_to_home_kwh",
        "flow_solar_to_battery_kwh",
        "flow_solar_export_kwh",
        "flow_battery_kwh",
        "flow_battery_charge_kwh",
        "flow_grid_to_battery_kwh",
        "flow_battery_to_home_kwh",
        "flow_battery_export_kwh",
        "flow_estimated_soc_percent",
        "flow_soc_pre_settlement_backcast_percent",
    ):
        slot[key] = None
    slot["flow_grid_import_kwh"] = (
        round(import_kwh, 3) if import_kwh is not None else None
    )
    slot["flow_grid_action"] = (
        "IMPORT" if import_kwh is not None and import_kwh > _EPSILON else "UNVERIFIED"
    )
    slot["flow_solar_action"] = "UNVERIFIED"
    slot["flow_battery_action"] = "UNVERIFIED"
    slot["flow_basis"] = (
        "completed Happy Hour: physically observed import only; "
        "remaining source routes unreconciled"
        if import_kwh is not None
        else "completed Happy Hour: insufficient physical meter coverage"
    )
    slot["flow_scope"] = "partial physical observation; no inferred routing"
    slot["flow_checks"] = {"physical_energy_balance_verified": False}
    slot["flow_happy_hour_booking_id"] = booking_id
    slot["flow_happy_hour_meter_import_kwh"] = (
        round(import_kwh, 3) if import_kwh is not None else None
    )
    slot["flow_happy_hour_unreconciled"] = True
    slot["flow_happy_hour_unreconciled_reason"] = reason
    slot["flow_happy_hour_energy_balance_gap_kwh"] = (
        round(balance_kwh, 3) if balance_kwh is not None else None
    )
    slot["flow_happy_hour_authority"] = (
        "independent meter observation only; no physical routing claim or live write"
    )
    slot["flow_settled_soc_backcast_applied"] = False
    slot["flow_settled_soc_backcast_source"] = "unreconciled physical reward slot"


def overlay_completed_happy_hour_flow(
    state: dict[str, Any],
    *,
    completed_booked_hours: list[dict[str, Any]],
    meter_samples: list[Any],
    physical_history: list[Any],
    now: datetime,
) -> dict[str, Any]:
    """Replace completed simulator flow only where physical sources agree.

    Never edit raw optimisation/settlement keys, claim inferred routing as
    physical circuit measurements, or allocate import to a missing interval.
    """
    audit: dict[str, Any] = {
        "status": "no_verified_completed_slots",
        "hardware_writes": "none",
        "completed_slots_with_physical_flow": 0,
        "incomplete_meter_slots": 0,
        "energy_balance_failed_slots": 0,
        "partial_meter_import_slots": 0,
        "scope": "flow_* display only; no financial settlement edits",
    }
    slots = state.get("today_slots")
    if not isinstance(slots, list) or now.tzinfo is None:
        return audit
    now_utc = now.astimezone(UTC)
    windows: list[tuple[datetime, datetime, str | None]] = []
    for record in completed_booked_hours:
        if (
            not isinstance(record, dict)
            or record.get("booking_source") != "octopus_joined_events"
        ):
            continue
        begin, end = _dt(record.get("start")), _dt(record.get("end"))
        if (
            begin is not None
            and end is not None
            and abs((end - begin).total_seconds() - 3600.0) < 1
            and end <= now_utc
        ):
            event_id = record.get("event_id")
            windows.append((begin, end, str(event_id) if event_id else None))
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        begin, end = _dt(slot.get("valid_from")), _dt(slot.get("valid_to"))
        if begin is None or end is None or end > now_utc:
            continue
        match = next(
            (item for item in windows if item[0] <= begin < end <= item[1]),
            None,
        )
        if match is None:
            continue
        # Retain exact joined-window identity independently of a supplier
        # event code, and replace (never carry forward) prior scan evidence.
        slot["flow_happy_hour_booking_window"] = {
            "start": match[0].isoformat(),
            "end": match[1].isoformat(),
        }
        slot["flow_happy_hour_source_energy_kwh"] = {}
        slot["flow_happy_hour_signed_balance_kwh"] = None
        slot["flow_happy_hour_balance_tolerance_kwh"] = None
        import_kwh, import_ok = _integrate(
            meter_samples, start=begin, end=end, field="grid_import_kw"
        )
        if not import_ok:
            audit["incomplete_meter_slots"] += 1
            _mask_unreconciled_flow(
                slot,
                booking_id=match[2],
                import_kwh=None,
                reason="physical grid-import sample coverage incomplete",
            )
            continue
        sources: dict[str, float] = {"import": import_kwh}
        slot["flow_happy_hour_source_energy_kwh"] = {"import": round(import_kwh, 3)}
        for label, field, sign in (
            ("solar", "solar_power_kw", 0),
            ("house", "house_load_kw", 0),
            ("battery_charge", "battery_power_kw", -1),
            ("battery_discharge", "battery_power_kw", 1),
            ("export", "grid_export_kw", 0),
        ):
            value, coverage = _integrate(
                physical_history,
                start=begin,
                end=end,
                field=field,
                sign=sign,
            )
            if not coverage:
                audit["incomplete_meter_slots"] += 1
                audit["partial_meter_import_slots"] += 1
                _mask_unreconciled_flow(
                    slot,
                    booking_id=match[2],
                    import_kwh=import_kwh,
                    reason=f"{field} physical sample coverage incomplete",
                )
                break
            sources[label] = value
            slot["flow_happy_hour_source_energy_kwh"][label] = round(value, 3)
        else:
            signed_balance = (
                sources["import"]
                + sources["solar"]
                + sources["battery_discharge"]
                - sources["house"]
                - sources["battery_charge"]
                - sources["export"]
            )
            balance = abs(signed_balance)
            tolerance = max(0.2, 0.07 * sources["house"])
            slot["flow_happy_hour_signed_balance_kwh"] = round(signed_balance, 3)
            slot["flow_happy_hour_balance_tolerance_kwh"] = round(tolerance, 3)
            if balance > tolerance:
                audit["energy_balance_failed_slots"] += 1
                audit["partial_meter_import_slots"] += 1
                _mask_unreconciled_flow(
                    slot,
                    booking_id=match[2],
                    import_kwh=import_kwh,
                    reason="physical source energy balance disagrees",
                    balance_kwh=balance,
                )
                continue
            # Allocate solar to house first for a *labelled estimate*,
            # leaving any solar surplus free to charge battery. The energy
            # values themselves came from independent physical power streams.
            solar_export = min(sources["export"], sources["solar"])
            battery_export = sources["export"] - solar_export
            battery_home = max(sources["battery_discharge"] - battery_export, 0.0)
            available_solar = max(sources["solar"] - solar_export, 0.0)
            solar_home = min(available_solar, sources["house"])
            solar_battery = min(
                max(available_solar - solar_home, 0.0),
                sources["battery_charge"],
            )
            grid_battery = min(
                max(sources["battery_charge"] - solar_battery, 0.0),
                sources["import"],
            )
            slot.update(
                build_slot_flow(
                    grid_import_kwh=sources["import"],
                    solar_generation_kwh=sources["solar"],
                    solar_to_home_kwh=solar_home,
                    solar_to_battery_kwh=solar_battery,
                    solar_export_kwh=solar_export,
                    grid_to_battery_kwh=grid_battery,
                    battery_to_home_kwh=battery_home,
                    battery_export_kwh=battery_export,
                    estimated_soc_percent=None,
                    basis=(
                        "completed Happy Hour physical energy; "
                        "solar routing inferred, SOC not backcast"
                    ),
                    scope="observed completed reward half-hour",
                )
            )
            slot["flow_happy_hour_unreconciled"] = False
            # A completed physical reward row deliberately has no reconstructed
            # SOC. Remove any earlier settled-twin backcast claim as well.
            slot["flow_settled_soc_backcast_applied"] = False
            slot["flow_soc_pre_settlement_backcast_percent"] = None
            slot["flow_settled_soc_backcast_source"] = (
                "physical reward energy only; no independently proven SOC anchor"
            )
            slot["flow_happy_hour_booking_id"] = match[2]
            slot["flow_happy_hour_meter_import_kwh"] = round(import_kwh, 3)
            slot["flow_happy_hour_energy_balance_gap_kwh"] = round(balance, 3)
            slot["flow_happy_hour_authority"] = (
                "physical meter-backed display only; no live write"
            )
            audit["completed_slots_with_physical_flow"] += 1
    if audit["completed_slots_with_physical_flow"]:
        audit["status"] = "verified_completed_happy_hour_flows"
    if audit["partial_meter_import_slots"] or audit["incomplete_meter_slots"]:
        audit["status"] = "partially_verified_completed_happy_hour_flows"
    return audit
