"""Physically read-back-gated Ohme pause for house Self Use and grid loss.

The whole-house FoxESS Min SoC is not circuit-specific. This legacy bridge
retains the separately verified Paused route for unresolved ownership and
restart handovers. Ordinary fresh connected-idle control is qualified by the
FoxESS backend, not by this bridge. The native outage pause is an independent
safety veto and cannot authorise charging.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any

from homeassistant.helpers.storage import Store

from .const import CONF_OHME_IDLE_HOUSE_BRIDGE_ENABLED, DOMAIN, STORAGE_NAMESPACE

_MODE_ENTITY = "select.ohme_epod_charge_mode"
_STATUS_ENTITY = "sensor.ohme_epod_status"
_REQUIRED_OPTIONS = {"smart charge", "max charge", "paused"}
_MAX_AGE_SECONDS = 120
_MIN_DISTINCT_PROOF_SECONDS = 20
# Pre-arm the opt-in charger pause before reaching the 15% export reserve.
# Never lower the physical floor until separately verified near reserve.
_EARLY_PAUSE_MARGIN_PERCENT = 3.5


def _normalise(value: Any) -> str:
    return " ".join(str(value or "").replace("_", " ").split()).casefold()


def _fresh(state: Any, *, now: datetime) -> bool:
    if state is None:
        return False
    reported = getattr(state, "last_reported", None)
    return bool(
        isinstance(reported, datetime)
        and reported.tzinfo is not None
        and 0 <= (now - reported).total_seconds() <= _MAX_AGE_SECONDS
    )


def _real_number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if isfinite(result) else None


def household_bridge_eligible(
    *,
    opted_in: bool,
    control_authorised: bool,
    paid_agile_selected: bool,
    cheap_period: bool,
    active_session: bool,
    ev_connected: bool | None,
    ev_charging: bool | None,
    ev_power_kw: float | None,
    ev_power_age_seconds: float | None,
    battery_soc: float | None,
    desired_export_kw: float | None,
    normal_reserve_percent: float | None,
    owned_paused_at_floor: bool = False,
    high_rollback_floor_recovery: bool = False,
) -> bool:
    """Never lower the bus floor on a merely idle, unisolated charger."""
    ev_kw = _real_number(ev_power_kw)
    age = _real_number(ev_power_age_seconds)
    soc = _real_number(battery_soc)
    export = _real_number(desired_export_kw)
    reserve = _real_number(normal_reserve_percent)
    return bool(
        opted_in
        and control_authorised
        and paid_agile_selected
        and not cheap_period
        and not active_session
        and ev_connected is True
        and ev_charging is False
        and ev_kw is not None
        and 0 <= ev_kw <= 0.05
        and age is not None
        and 0 <= age <= 60
        and soc is not None
        and reserve is not None
        # A new bridge must pre-arm above 10%.  Once KEMS already owns the
        # pause, allow the exact 10% boundary so we do not restore 15% and
        # trigger expensive automatic FoxESS reserve replenishment.
        # This flag alone is NOT proof: async_prepare still requires fresh,
        # independent post-pause mode and zero-power observations each scan.
        and (
            10.0 < soc <= reserve + _EARLY_PAUSE_MARGIN_PERCENT
            or (high_rollback_floor_recovery and 10.0 < soc <= 100.0)
            or (owned_paused_at_floor and soc == 10.0)
        )
        and abs(reserve - 15.0) <= 0.05
        and export is not None
        and export <= 0.001
    )


class OhmeIdleHouseholdBridge:
    """Pause the confirmed ePod before authorising the 10% house-only floor."""

    def __init__(self, hass: Any, entry: Any) -> None:
        self._hass = hass
        self._entry = entry
        self._store = Store(
            hass,
            1,
            f"{DOMAIN}.{entry.entry_id}.{STORAGE_NAMESPACE}.ohme_idle_house_bridge",
        )
        self._owned = False
        self._outage_owned = False
        self._outage_ownership_persisted = False
        self._outage_zero_report: datetime | None = None
        self._outage_resume_requested_at: datetime | None = None
        self._previous_mode: str | None = None
        self._first_paused_at: datetime | None = None
        self._first_power_report_at: datetime | None = None
        self._pause_requested_at: datetime | None = None
        self._idle_reconcile_after = datetime.now(UTC) + timedelta(
            seconds=_MAX_AGE_SECONDS
        )
        self._idle_reconcile_report: datetime | None = None
        self._last_result = "Not requested"
        self._status: dict[str, Any] = {}

    @property
    def owned(self) -> bool:
        """Whether this bridge owns the charger pause (not physical proof)."""
        return self._owned

    @property
    def outage_owned(self) -> bool:
        """A persisted outage pause obligation, not physical proof."""
        return self._outage_owned

    @property
    def status(self) -> dict[str, Any]:
        return {
            "enabled": bool(
                self._entry.options.get(CONF_OHME_IDLE_HOUSE_BRIDGE_ENABLED, False)
            ),
            "owned": self._owned,
            "outage_owned": self._outage_owned,
            "outage_ownership_persisted": self._outage_ownership_persisted,
            "outage_resume_pending": self._outage_resume_requested_at is not None,
            "previous_mode": self._previous_mode,
            "last_result": self._last_result,
            **self._status,
        }

    async def async_setup(self) -> None:
        data = await self._store.async_load()
        if isinstance(data, dict):
            self._owned = bool(data.get("owned"))
            self._outage_owned = self._owned and data.get("outage_owned") is True
            self._outage_ownership_persisted = self._outage_owned
            try:
                requested = datetime.fromisoformat(data.get("outage_resume_at") or "")
                if self._outage_owned and requested.tzinfo is not None:
                    self._outage_resume_requested_at = requested
            except (TypeError, ValueError):
                self._outage_resume_requested_at = None
            previous = data.get("previous_mode")
            self._previous_mode = (
                str(previous)
                if _normalise(previous) in {"smart charge", "paused"}
                else None
            )
        # A restart never inherits proof of a paused or resumed charger.
        self._idle_reconcile_after = datetime.now(UTC) + timedelta(
            seconds=_MAX_AGE_SECONDS
        )
        self._idle_reconcile_report = None
        self._first_paused_at = None
        self._first_power_report_at = None
        self._pause_requested_at = None
        self._outage_zero_report = None

    async def _save(self) -> None:
        await self._store.async_save(
            {
                "owned": self._owned,
                "previous_mode": self._previous_mode,
                "outage_owned": self._outage_owned,
                "outage_resume_at": (
                    self._outage_resume_requested_at.isoformat()
                    if self._outage_resume_requested_at is not None
                    else None
                ),
            }
        )

    def _valid_mode_state(self, now: datetime) -> Any:
        state = self._hass.states.get(_MODE_ENTITY)
        if not _fresh(state, now=now):
            return None
        options = {_normalise(v) for v in (state.attributes.get("options") or [])}
        if not _REQUIRED_OPTIONS.issubset(options):
            return None
        return state if _normalise(state.state) in _REQUIRED_OPTIONS else None

    async def _set_mode(self, mode: str, state: Any) -> bool:
        option = next(
            (
                str(value)
                for value in state.attributes.get("options", [])
                if _normalise(value) == _normalise(mode)
            ),
            None,
        )
        if option is None:
            self._last_result = "Ohme target mode is not available"
            return False
        try:
            async with asyncio.timeout(15):
                await self._hass.services.async_call(
                    "select",
                    "select_option",
                    {"entity_id": _MODE_ENTITY, "option": option},
                    blocking=True,
                )
        except Exception as err:
            self._last_result = f"Ohme mode command failed: {err}"
            return False
        self._last_result = f"Ohme {option} requested; physical readback required"
        return True

    async def async_outage_pause(
        self,
        *,
        snapshot: Any,
        ev_status_entity: str | None,
        ev_power_entity: str | None,
        happy_hour_previous_mode: str | None,
        resume_window_open: bool = False,
        now: datetime | None = None,
    ) -> None:
        """Stop the reviewed ePod on a latched native grid transfer.

        The caller owns the physical veto. This method grants no tariff or
        inverter authority and never treats a successful service as a stop.
        """
        now = now or datetime.now(UTC)
        self._status["outage_pause_verified"] = False
        if ev_status_entity != _STATUS_ENTITY or not ev_power_entity:
            self._outage_zero_report = None
            self._last_result = "Outage pause: unreviewed Ohme binding"
            return
        mode = self._valid_mode_state(now)
        if mode is None:
            self._outage_zero_report = None
            self._last_result = "Outage pause: fresh mode unavailable"
            return
        current = _normalise(mode.state)
        if self._outage_resume_requested_at is not None:
            target = _normalise(self._previous_mode or "smart charge")
            if resume_window_open and current in {"paused", target}:
                # Do not undo a delayed safe resume on the next scan. The
                # backend still has to re-prove the physical protection.
                return
            await self._cancel_outage_resume(now=now)
            return
        if not self._owned:
            if current == "paused":
                # An external pause is not ours to resume.
                self._last_result = "Outage: externally paused"
                return
            if getattr(snapshot, "ev_connected", None) is not True:
                self._last_result = "Outage pause: EV connection unverified"
                return
            previous = _normalise(happy_hour_previous_mode)
            self._previous_mode = (
                happy_hour_previous_mode
                if previous in {"smart charge", "paused"}
                else "smart charge"
            )
            self._owned = True
        if not self._outage_owned:
            self._outage_owned = True
            self._outage_zero_report = None
            # The initial request is not a retry. Discard any prior idle
            # bridge throttle, and persist ownership before the new command.
            self._pause_requested_at = None
            self._outage_ownership_persisted = False
        if not self._outage_ownership_persisted:
            try:
                await self._save()
            except Exception:
                # A storage fault must not prevent requesting a safe stop.
                # Never grant automatic resume without durable ownership.
                self._last_result = "Outage pause: ownership storage unavailable"
            else:
                self._outage_ownership_persisted = True
        if current != "paused":
            self._outage_zero_report = None
            last = self._pause_requested_at
            if last is not None and 0 <= (now - last).total_seconds() < 20:
                return
            self._pause_requested_at = now
            await self._set_mode("paused", mode)
            return

        power = self._hass.states.get(ev_power_entity)
        status = self._hass.states.get(ev_status_entity)
        kw = _real_number(getattr(snapshot, "ev_power_kw", None))
        age = _real_number(getattr(snapshot, "ev_power_age_seconds", None))
        if (
            not _fresh(power, now=now)
            or not _fresh(status, now=now)
            or _normalise(status.state) not in {"paused", "plugged in", "finished"}
            or kw is None
            or not 0 <= kw <= 0.05
            or age is None
            or not 0 <= age <= 60
        ):
            self._outage_zero_report = None
            self._last_result = "Outage: independent zero-power proof pending"
            return
        report = power.last_reported
        captured = getattr(snapshot, "timestamp", None)
        if (
            not isinstance(captured, datetime)
            or captured.tzinfo is None
            or abs((captured - report).total_seconds() - age) > 2.0
        ):
            self._outage_zero_report = None
            return
        if self._pause_requested_at is not None and (
            report <= self._pause_requested_at
            or mode.last_reported <= self._pause_requested_at
        ):
            return
        if self._outage_zero_report is None:
            self._outage_zero_report = report
        elif (report - self._outage_zero_report).total_seconds() >= 20:
            self._status["outage_pause_verified"] = True
            self._last_result = "Outage pause: distinct zero-power reports verified"

    async def async_reconcile_idle_ownership(
        self, *, now: datetime | None = None
    ) -> bool:
        """Retire only stale non-outage ownership after a proven external resume.

        The backend calls this only during a qualified ordinary idle window.
        Never change the charger mode, release a real pause or clear an outage
        obligation. Two distinct fresh Smart Charge reports, after the old
        command or restart has had time to settle, are required.
        """
        now = now or datetime.now(UTC)
        mode = self._valid_mode_state(now)
        pending = self._pause_requested_at
        if (
            not self._owned
            or self._outage_owned
            or _normalise(self._previous_mode) != "smart charge"
            or mode is None
            or _normalise(mode.state) != "smart charge"
            or now < self._idle_reconcile_after
            or mode.last_reported < self._idle_reconcile_after
            or (
                pending is not None
                and (
                    (now - pending).total_seconds() < _MAX_AGE_SECONDS
                    or mode.last_reported <= pending
                )
            )
        ):
            self._idle_reconcile_report = None
            return False
        first = self._idle_reconcile_report
        if first is None:
            self._idle_reconcile_report = mode.last_reported
            return False
        if (mode.last_reported - first).total_seconds() < _MIN_DISTINCT_PROOF_SECONDS:
            return False

        # No service calls: the charger has already resumed independently.
        previous = self._previous_mode
        self._owned = False
        self._previous_mode = None
        try:
            await self._save()
        except Exception:
            self._owned = True
            self._previous_mode = previous
            self._last_result = "Idle ownership reconciliation could not persist"
            return False
        self._pause_requested_at = None
        self._first_paused_at = None
        self._first_power_report_at = None
        self._idle_reconcile_report = None
        self._last_result = "Stale idle pause ownership retired without a charger write"
        return True

    async def async_prepare(
        self,
        *,
        snapshot: Any,
        eligible: bool,
        ev_status_entity: str | None,
        ev_power_entity: str | None,
        now: datetime | None = None,
        safe_rearm_floor_entity: str | None = None,
    ) -> bool:
        """Return true only after TWO distinct fresh zero-power pause observations."""
        now = now or datetime.now(UTC)
        self._status.update(eligible=eligible, pause_verified=False)
        if self._outage_owned:
            return False
        if not eligible:
            self._first_paused_at = None
            self._first_power_report_at = None
            self._last_result = "Household bridge not authorised this scan"
            return False

        if ev_status_entity != _STATUS_ENTITY or not ev_power_entity:
            self._last_result = "Unreviewed Ohme source binding"
            return False
        ev_status = self._hass.states.get(ev_status_entity)
        ev_power = self._hass.states.get(ev_power_entity)
        if (
            not _fresh(ev_status, now=now)
            or _normalise(ev_status.state) not in {"plugged in", "paused", "finished"}
            or not _fresh(ev_power, now=now)
        ):
            self._first_paused_at = None
            self._first_power_report_at = None
            self._last_result = "Charger status or power readback is stale"
            return False
        observed_power = _real_number(ev_power.state)
        if observed_power is None or not 0.0 <= observed_power <= 0.05:
            self._first_paused_at = None
            self._first_power_report_at = None
            self._last_result = "Ohme power readback invalid or nonzero"
            return False
        mode_state = self._valid_mode_state(now)
        if mode_state is None:
            self._first_paused_at = None
            self._first_power_report_at = None
            self._last_result = "No fresh, uniquely reviewed ePod mode select"
            return False
        current_mode = _normalise(mode_state.state)
        if current_mode != "paused":
            self._first_paused_at = None
            self._first_power_report_at = None
            if self._owned:
                # A completed Smart Charge resume can leave stale ownership
                # after restart or delayed readback. Never re-arm while a
                # previous Pause is in flight, or override a Max Charge.
                # The caller supplies only an independent reviewed physical
                # MinSOC sensor for this bounded high-rollback recovery.
                floor_state = (
                    self._hass.states.get(safe_rearm_floor_entity)
                    if safe_rearm_floor_entity
                    else None
                )
                floor = _real_number(floor_state.state if floor_state else None)
                soc = _real_number(getattr(snapshot, "battery_soc", None))
                pending = self._pause_requested_at
                if (
                    current_mode == "smart charge"
                    and _normalise(self._previous_mode) == current_mode
                    and not self._outage_owned
                    and (
                        pending is None
                        or (
                            (now - pending).total_seconds() >= _MAX_AGE_SECONDS
                            and mode_state.last_reported > pending
                        )
                    )
                    and _fresh(floor_state, now=now)
                    and floor is not None
                    and soc is not None
                    and 0.0 <= soc <= 100.0
                    and 15.0 <= floor <= 100.0
                    and floor + 0.05 >= soc
                ):
                    # Release stale metadata, not a charger command. The
                    # next eligible scan may acquire a new pause under the
                    # existing opt-in policy and two independent reports.
                    self._owned = False
                    self._previous_mode = None
                    self._pause_requested_at = None
                    await self._save()
                    self._last_result = (
                        "Ohme already resumed; stale idle ownership reconciled"
                    )
                    return False
                self._last_result = "Ohme mode changed externally; floor must rise"
                return False
            if current_mode != "smart charge":
                self._last_result = "Ohme Max charge is not safe to interrupt"
                return False
            # Persist ownership BEFORE sending any command: restart must never
            # forget a pause that the charger may have accepted.
            self._previous_mode = mode_state.state
            self._owned = True
            await self._save()
            self._pause_requested_at = now
            await self._set_mode("paused", mode_state)
            return False

        if not self._owned:
            self._last_result = "Externally Paused mode is not KEMS-owned"
            return False
        report = getattr(ev_power, "last_reported", None)
        mode_report = getattr(mode_state, "last_reported", None)
        if self._pause_requested_at is not None and (
            report <= self._pause_requested_at
            or mode_report <= self._pause_requested_at
        ):
            self._last_result = "Awaiting post-pause mode and power readback"
            return False
        if self._first_paused_at is None or self._first_power_report_at is None:
            self._first_paused_at = now
            self._first_power_report_at = report
            self._last_result = "First paused/zero-power observation"
            return False
        if (
            report == self._first_power_report_at
            or (now - self._first_paused_at).total_seconds()
            < _MIN_DISTINCT_PROOF_SECONDS
        ):
            self._last_result = "Awaiting distinct paused/zero-power observation"
            return False
        self._status["pause_verified"] = True
        self._last_result = "Two fresh paused/zero-power observations verified"
        return True

    async def _cancel_outage_resume(self, *, now: datetime) -> None:
        """Revoke a pending resume without releasing the pause obligation."""
        self._outage_resume_requested_at = None
        self._outage_zero_report = None
        self._status["outage_pause_verified"] = False
        self._pause_requested_at = None
        self._outage_ownership_persisted = False
        try:
            await self._save()
        except Exception:
            # Revoking a pending resume is a safety action even when the
            # storage backend is unavailable. Keep the in-memory obligation.
            self._last_result = "Outage resume cancellation storage unavailable"
        else:
            self._outage_ownership_persisted = True
        mode = self._valid_mode_state(now)
        if mode is not None:
            # A cached Paused mode may predate an in-flight resume command.
            self._pause_requested_at = now
            await self._set_mode("paused", mode)

    async def async_restore_if_safe(
        self,
        *,
        keep_paused: bool,
        min_soc_entity: str | None,
        battery_soc: float | None,
        now: datetime | None = None,
        outage_resume_allowed: bool = False,
    ) -> None:
        """Never unpause KEMS-owned Ohme while the physical floor is below SOC."""
        self._status["resume_blocked_reason"] = None
        if not self._owned:
            return
        now = now or datetime.now(UTC)
        if self._outage_owned and (
            keep_paused
            or not outage_resume_allowed
            or not self._outage_ownership_persisted
        ):
            if self._outage_resume_requested_at is not None:
                await self._cancel_outage_resume(now=now)
            self._status["resume_blocked_reason"] = "outage_cheap_grid_hold_unverified"
            self._last_result = "Outage pause retained until verified cheap grid hold"
            return
        if keep_paused:
            self._status["resume_blocked_reason"] = "control_requests_pause"
            return
        mode = self._valid_mode_state(now)
        floor_state = self._hass.states.get(min_soc_entity) if min_soc_entity else None
        floor = _real_number(floor_state.state if floor_state else None)
        soc = _real_number(battery_soc)
        blocked_reason = None
        if mode is None:
            blocked_reason = "charger_mode_unavailable_or_stale"
        elif floor_state is None or floor is None:
            blocked_reason = "independent_floor_unavailable"
        elif soc is None:
            blocked_reason = "battery_soc_unavailable"
        elif floor < 15.0 - 0.05:
            blocked_reason = "physical_floor_below_15_percent"
        elif floor + 0.05 < soc:
            blocked_reason = "physical_floor_below_battery_soc"
        elif not _fresh(floor_state, now=now):
            blocked_reason = "independent_floor_report_stale"
        if blocked_reason is not None:
            self._status["resume_blocked_reason"] = blocked_reason
            if self._outage_resume_requested_at is not None:
                await self._cancel_outage_resume(now=now)
            self._last_result = (
                "Ohme remains paused: restored physical MinSOC not yet proven"
            )
            return
        if self._outage_owned:
            target = _normalise(self._previous_mode or "smart charge")
            current = _normalise(mode.state)
            requested = self._outage_resume_requested_at
            if requested is not None:
                if current == target and mode.last_reported > requested:
                    pass  # Fresh matching readback; release below.
                elif current == "paused" and (now - requested).total_seconds() >= 20:
                    self._outage_resume_requested_at = now
                    await self._save()
                    await self._set_mode(target, mode)
                    return
                elif current not in {"paused", target}:
                    await self._cancel_outage_resume(now=now)
                    return
                else:
                    return
            elif current != "paused":
                return
            elif target != "paused":
                self._outage_resume_requested_at = now
                await self._save()
                await self._set_mode(target, mode)
                return
            # A pre-existing paused baseline requires no resume command.
        elif _normalise(mode.state) == "paused" and (
            _normalise(self._previous_mode or "smart charge") != "paused"
        ):
            if not await self._set_mode(self._previous_mode or "smart charge", mode):
                return
            observed = self._valid_mode_state(now)
            if observed is None or _normalise(observed.state) == "paused":
                self._last_result = "Ohme resume requested; readback pending"
                return
        # Do not overwrite a manual user mode change, and only clear
        # ownership after physical FoxESS protection has been verified.
        self._owned = False
        self._outage_owned = False
        self._outage_ownership_persisted = False
        self._outage_zero_report = None
        self._outage_resume_requested_at = None
        self._status["outage_pause_verified"] = False
        self._previous_mode = None
        self._first_paused_at = None
        self._first_power_report_at = None
        self._pause_requested_at = None
        self._last_result = "Ohme bridge released after physical floor proof"
        await self._save()
