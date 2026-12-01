"""Pure authority gate for bounded FoxESS control, including paid export."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from .models import ControlState

_EPSILON_KW = 0.001


@dataclass(frozen=True, slots=True)
class FoxESSControlDecision:
    """One deterministic decision about whether KEMS may write FoxESS."""

    backend_available: bool
    commands_permitted: bool
    action: str
    reason: str
    force_charge_power_kw: float | None = None
    force_discharge_power_kw: float | None = None
    export_power_limit_kw: float | None = None
    min_soc_on_grid_percent: float | None = None


def repair_contaminated_min_soc_baseline(
    previous_min_soc_on_grid: float | None,
    *,
    observed_min_soc_on_grid: float | None,
    last_verified_min_soc_on_grid: float | None,
    minimum_min_soc_on_grid: float | None,
    requested_noncheap_min_soc: float | None,
) -> float | None:
    """Repair a persisted baseline only when a prior EV hold proves contamination.

    Alpha9.81 must not let a temporary KEMS EV MinSOC hold become the remembered
    non-cheap baseline after restart. A repair is deliberately narrow: the
    stored baseline must be above the current normal non-cheap request, the live
    readback and KEMS' last physical EV-hold verification must both match that
    stored value, and the reviewed Home Assistant number entity must expose a
    lower minimum. Otherwise the existing captured baseline is preserved.
    """
    if previous_min_soc_on_grid is None:
        return None

    values = (
        previous_min_soc_on_grid,
        observed_min_soc_on_grid,
        last_verified_min_soc_on_grid,
        minimum_min_soc_on_grid,
        requested_noncheap_min_soc,
    )
    try:
        previous, observed, verified, minimum, requested = (
            float(value) if value is not None else None for value in values
        )
    except (TypeError, ValueError):
        return previous_min_soc_on_grid

    if any(
        value is None or not isfinite(value) or not 0.0 <= value <= 100.0
        for value in (previous, observed, verified, minimum, requested)
    ):
        return previous_min_soc_on_grid

    if previous <= requested + 0.05:
        return round(previous, 1)
    if abs(observed - previous) > 0.05:
        return round(previous, 1)
    if abs(verified - previous) > 0.05:
        return round(previous, 1)
    if minimum + 0.05 >= previous:
        return round(previous, 1)
    return round(minimum, 1)


def resolve_live_min_soc_on_grid(
    decision: FoxESSControlDecision,
    *,
    cheap_period_confirmed: bool,
    previous_min_soc_on_grid: float | None,
    pending_intelligent_ev_hold_active: bool = False,
    happy_hour_house_grid_hold_authorised: bool = False,
    paid_idle_household_10_percent_authorised: bool = False,
    regular_daytime_floor_authorised: bool = False,
    paid_idle_protection_floor_percent: float | None = None,
) -> float | None:
    """Return the physically safe MinSOC target for the reviewed live write.

    The normal reserve is not permission to buy daytime grid energy.
    Outside cheap periods, Self Use preserves the captured MinSOC baseline,
    except for an explicit 10% household-only request. Pending Intelligent EV
    holds may retain their requested floor without Force Charge authority.
    Confirmed cheap periods retain their requested MinSOC, including EV holds.
    """
    requested = decision.min_soc_on_grid_percent
    if (
        cheap_period_confirmed
        or pending_intelligent_ev_hold_active
        or (
            happy_hour_house_grid_hold_authorised
            and decision.action == "self_use"
            and decision.reason
            == "Verified Happy Hour household battery discharge hold"
            and requested == 100.0
        )
        or decision.action != "self_use"
    ):
        return requested
    if (
        regular_daytime_floor_authorised
        and decision.commands_permitted
        and requested is not None
        and isfinite(requested)
        and 10.0 <= requested <= 15.0
    ):
        # Active KEMS policy is separate from the original rollback settings.
        return requested
    # Alpha9.171: FoxESS' physical MinSOC must allow home-only Self Use to
    # reach 10%, separately from the 15% paid battery-export stop.
    # This is deliberately *not* a blanket reserve rewrite: the caller must
    # prove no EV is connected, no hold/session is active, and a writable
    # physical MinSOC lower limit of <=10%. Force Discharge and EV hold always
    # retain their requested higher floor.
    if (
        paid_idle_household_10_percent_authorised
        and decision.commands_permitted
        and decision.action == "self_use"
        and decision.reason
        == "Paid-export idle Self Use is inside the bounded live scope"
        and requested is not None
        and abs(float(requested) - 15.0) <= 0.05
    ):
        return 10.0
    # A live bounded EV protection target is distinct from the rollback
    # baseline. Only the backend's independently qualified daytime policy
    # supplies this value; no new Force Charge or export authority follows.
    if (
        decision.commands_permitted
        and paid_idle_protection_floor_percent is not None
        and isfinite(paid_idle_protection_floor_percent)
        and 15.0 <= paid_idle_protection_floor_percent <= 100.0
    ):
        return paid_idle_protection_floor_percent
    # Alpha9.163: honour explicit household-only 10% floor.
    # Paid export retains independent 15% physical reserve guard.
    if requested is not None and abs(float(requested) - 10.0) <= 0.05:
        return 10.0
    if previous_min_soc_on_grid is None:
        return None
    return round(float(previous_min_soc_on_grid), 1)


def should_freeze_owned_ev_hold(
    *,
    owned_by_kems: bool,
    latched_min_soc_percent: float | None,
    last_applied_action: str | None,
    observed_min_soc_on_grid_percent: float | None,
    last_verified_min_soc_on_grid_percent: float | None,
    cheap_period_confirmed: bool,
    source_uncertainty_grace_active: bool,
    no_paid_export_mode: bool,
    ev_connected: bool | None,
    operating_mode: str,
    master_control_enabled: bool,
    user_commissioned: bool,
    emergency_stop: bool,
    island_mode_active: bool,
    grid_available: bool,
    pending_intelligent_ev_hold_active: bool = False,
    write_authority_recovered: bool = False,
    ev_hold_guard_active: bool = True,
    force_charge_hold_authorised: bool = False,
    site_import_limit_exceeded: bool = False,
    eps_critical: bool = False,
    force_restore_requested: bool = False,
) -> bool:
    """Return whether an already-applied cheap-window EV hold must be frozen.

    Freeze means *no new FoxESS writes*. It preserves only a physically
    verified KEMS-owned Self Use + MinSOC state through transient telemetry or
    commissioning-readiness loss. A fresh readback below the latched floor
    always blocks freeze. A confirmed-session hold may fall back to its last
    persisted verification only when the live readback is unavailable; a new
    pending Intelligent hold always requires a live physical readback. A
    bounded source-uncertainty grace may retain an already-verified confirmed
    hold without becoming new cheap-period authority.
    """
    if write_authority_recovered or not ev_hold_guard_active or force_restore_requested:
        return False
    if site_import_limit_exceeded or eps_critical:
        return False
    if last_applied_action == "force_charge" and not force_charge_hold_authorised:
        return False
    if latched_min_soc_percent is None:
        return False
    try:
        floor = float(latched_min_soc_percent)
    except (TypeError, ValueError):
        return False
    if not 0.0 <= floor <= 100.0:
        return False

    observed = observed_min_soc_on_grid_percent
    verified = last_verified_min_soc_on_grid_percent
    try:
        observed_value = float(observed) if observed is not None else None
    except (TypeError, ValueError):
        observed_value = None
    try:
        verified_value = float(verified) if verified is not None else None
    except (TypeError, ValueError):
        verified_value = None

    live_hold_verified = observed_value is not None and observed_value + 0.05 >= floor
    physical_hold_verified = live_hold_verified or (
        not pending_intelligent_ev_hold_active
        and observed_value is None
        and verified_value is not None
        and verified_value + 0.05 >= floor
    )
    return bool(
        owned_by_kems
        # A physically verified MinSOC remains effective in Force Charge too.
        # Releasing to baseline Self Use mid-EV session can drain the battery.
        and last_applied_action in {"self_use", "force_charge"}
        and physical_hold_verified
        and (
            cheap_period_confirmed
            or source_uncertainty_grace_active
            or pending_intelligent_ev_hold_active
        )
        and no_paid_export_mode
        and ev_connected is not False
        and operating_mode == "control"
        and master_control_enabled
        and user_commissioned
        and not emergency_stop
        and not island_mode_active
        and grid_available
    )


def active_joined_power_down_window(
    *,
    joined: bool,
    active: bool,
    start: datetime | None,
    end: datetime | None,
    now: datetime,
) -> bool:
    """Independently verify an active, joined, time-bounded Power Down."""
    return bool(
        joined
        and active
        and start is not None
        and end is not None
        and start.tzinfo is not None
        and end.tzinfo is not None
        and now.tzinfo is not None
        and start < end
        and start <= now < end
        and (end - start).total_seconds() <= 4 * 3600
    )


def assess_happy_hour_charge_authority(
    *,
    joined_event_active: bool,
    reward_ledger_complete: bool,
    remaining_reward_kwh: float | None,
    battery_headroom_kwh: float | None,
    charge_target_kw: float | None,
    power_down_active: bool,
    grid_available: bool,
    emergency_stop: bool,
) -> bool:
    """Fail-closed independent prerequisite for future live reward-hour charging.

    This pure predicate never authorises a FoxESS service call by itself.
    Confirmed Intelligent cheap periods remain a distinct authority.
    """
    if (
        not joined_event_active
        or not reward_ledger_complete
        or power_down_active
        or not grid_available
        or emergency_stop
    ):
        return False
    quantities = (remaining_reward_kwh, battery_headroom_kwh, charge_target_kw)
    if any(value is None for value in quantities):
        return False
    try:
        remaining, headroom, target = (float(value) for value in quantities)
    except (TypeError, ValueError, OverflowError):
        return False
    return bool(
        all(isfinite(value) for value in (remaining, headroom, target))
        and _EPSILON_KW < remaining <= 16.0
        and headroom > _EPSILON_KW
        and target > _EPSILON_KW
    )


def assess_foxess_control_write_authority(
    control: ControlState,
    *,
    technical_ready: bool,
    binding_ready: bool,
    reviewed_version_matches: bool,
    no_paid_export_mode: bool,
    cheap_period_confirmed: bool,
    user_commissioned: bool,
    master_control_enabled: bool,
    emergency_stop: bool,
    effective_export_limit_kw: float | None = None,
    power_down_export_authorised: bool = False,
    happy_hour_charge_authorised: bool = False,
    happy_hour_house_grid_hold_authorised: bool = False,
) -> FoxESSControlDecision:
    """Return the bounded hardware action for the current physical policy.

    No-paid-export keeps the proven Self Use / confirmed-cheap Force Charge
    contract.  Once a paid export tariff is explicitly selected, deliberate
    export may use Force Discharge only inside the same commissioning/safety
    envelope and only below the independently proven effective export ceiling.
    Import Power Limit remains outside KEMS authority.
    """
    backend_available = bool(binding_ready and reviewed_version_matches)

    def blocked(reason: str, *, action: str = "release") -> FoxESSControlDecision:
        return FoxESSControlDecision(
            backend_available=backend_available,
            commands_permitted=False,
            action=action if backend_available else "none",
            reason=reason,
            min_soc_on_grid_percent=round(control.desired_min_soc_percent, 1),
        )

    if not reviewed_version_matches:
        return blocked("FoxESS Modbus version is outside the reviewed control contract")
    if not binding_ready:
        return blocked("Reviewed FoxESS command entities are not uniquely bound")
    if emergency_stop or control.operating_reason == "emergency_stop":
        return blocked("KEMS emergency stop is active")
    if control.operating_mode != "control":
        return blocked("KEMS is not in Control mode")
    if not master_control_enabled:
        return blocked("Master control enable is off")
    if not user_commissioned:
        return blocked("User commissioning acknowledgement is off")
    if not technical_ready:
        return blocked("Control-critical commissioning evidence is not ready")
    if not control.data_fresh or not control.plan_safe:
        return blocked("Current KEMS control plan is not fresh and safe")
    if (
        control.preflight_total <= 0
        or control.preflight_passed != control.preflight_total
    ):
        return blocked("KEMS preflight suite is not fully passing")
    if control.island_mode_active or not control.grid_available:
        return blocked(
            "Grid unavailable/island mode is owned by local inverter protection"
        )
    desired_export = max(float(control.desired_battery_export_power_kw), 0.0)
    if no_paid_export_mode and (
        control.desired_grid_export_allowed or desired_export > _EPSILON_KW
    ):
        return blocked("No-paid-export policy forbids deliberate battery/grid export")
    if (
        not no_paid_export_mode
        and desired_export > _EPSILON_KW
        and not control.desired_grid_export_allowed
    ):
        return blocked(
            "Paid export target is contradictory because grid export is disabled"
        )
    if (
        not no_paid_export_mode
        and control.operating_reason == "power_down_session"
        and desired_export > _EPSILON_KW
        and not power_down_export_authorised
    ):
        return blocked("Power Down deliberate export is not promoted by Alpha9.82")

    # Alpha9.69 introduces new SOC-floor and EV/load routing semantics. The
    # old Alpha9.67 live contract never validated their physical KH7 behaviour.
    # The sticky flag survives dataclasses.replace overlays (e.g. Happy Hour
    # replacing operating_reason); the reason check is defence in depth.
    if control.alpha969_routing_shadow_only or control.operating_reason.startswith(
        ("no_export_overnight", "no_export_extra_slot")
    ):
        return blocked(
            "Alpha9.69 no-export routing is shadow-only pending physical "
            "shared-bus EV/grid allocation and below-floor Force Charge validation"
        )

    min_soc = round(control.desired_min_soc_percent, 1)
    if control.desired_work_mode == "Force Charge":
        event_charge = bool(
            happy_hour_charge_authorised
            and control.operating_reason == "happy_hour_reward_hour"
            and not control.desired_grid_export_allowed
            and desired_export <= _EPSILON_KW
            and not control.site_import_limit_exceeded
        )
        if not cheap_period_confirmed and not event_charge:
            return blocked(
                "Force Charge is not backed by a confirmed cheap period "
                "or separately validated joined Happy Hour"
            )
        if control.desired_charge_power_kw <= _EPSILON_KW:
            return FoxESSControlDecision(
                backend_available=True,
                commands_permitted=True,
                action="self_use",
                reason="Cheap-period charge target is already satisfied",
                min_soc_on_grid_percent=min_soc,
            )
        return FoxESSControlDecision(
            backend_available=True,
            commands_permitted=True,
            action="force_charge",
            reason=(
                "Confirmed joined Happy Hour bounded reward charging"
                if event_charge and not cheap_period_confirmed
                else "Confirmed cheap-period charging is inside the bounded live scope"
            ),
            force_charge_power_kw=round(control.desired_charge_power_kw, 3),
            min_soc_on_grid_percent=min_soc,
        )

    if not no_paid_export_mode and desired_export > _EPSILON_KW:
        try:
            export_ceiling = float(effective_export_limit_kw)
        except (TypeError, ValueError):
            export_ceiling = 0.0
        if not isfinite(export_ceiling) or export_ceiling <= _EPSILON_KW:
            return blocked(
                "Paid export requires a positive proven FoxESS/KEMS export ceiling"
            )
        force_discharge = min(desired_export, export_ceiling)
        if force_discharge <= _EPSILON_KW:
            return blocked("Paid export target is below the usable control threshold")
        return FoxESSControlDecision(
            backend_available=True,
            commands_permitted=True,
            action="force_discharge",
            reason=(
                "Paid export Force Discharge is inside the Alpha9.82 bounded "
                "live scope"
            ),
            force_discharge_power_kw=round(force_discharge, 3),
            export_power_limit_kw=round(export_ceiling, 3),
            min_soc_on_grid_percent=min_soc,
        )

    if (
        happy_hour_house_grid_hold_authorised
        and control.operating_reason == "happy_hour_reward_hour"
        and control.desired_work_mode == "Self Use"
        and not control.desired_grid_export_allowed
        and desired_export <= _EPSILON_KW
        and not control.site_import_limit_exceeded
        and abs(min_soc - 100.0) <= 0.05
    ):
        # A full battery has no charging headroom but can still be protected
        # from household discharge. This is a verified event-scoped Self Use
        # MinSOC hold, not permission for unbounded Force Charge/import.
        return FoxESSControlDecision(
            backend_available=True,
            commands_permitted=True,
            action="self_use",
            reason="Verified Happy Hour household battery discharge hold",
            min_soc_on_grid_percent=100.0,
        )

    if control.desired_work_mode in {"Self Use", "Feed-in First"}:
        return FoxESSControlDecision(
            backend_available=True,
            commands_permitted=True,
            action="self_use",
            reason=(
                "No-paid-export Self Use is inside the bounded live scope"
                if no_paid_export_mode
                else "Paid-export idle Self Use is inside the bounded live scope"
            ),
            min_soc_on_grid_percent=min_soc,
        )

    if control.desired_work_mode in {"No change", "Stop KEMS writes"}:
        return blocked("Planner requested no hardware command")

    return blocked(
        f"Work mode {control.desired_work_mode!r} is outside the current live scope"
    )
