"""Independent physical grid-transfer safety veto.

An off-grid inverter indication is not proof of a street-wide outage.
This tracker never uses CT zero as outage evidence and never grants tariff,
inverter-write or EV permissions. An observed off-grid state remains latched
through telemetry loss until continuous native on-grid polls prove recovery.
"""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any


def _proof_time(evidence: dict[str, Any], now: datetime) -> datetime | None:
    if evidence.get("source") != "foxess_modbus_1.16.0_KH_133_inverter_state":
        return None
    try:
        completed = datetime.fromisoformat(evidence["completed_at"])
        age = float(evidence["oldest_observation_age_seconds"])
        elapsed = (now - completed).total_seconds()
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not isfinite(age) or not 0.0 <= elapsed <= age <= 60.0:
        return None
    return completed


class GridTransferGuard:
    """Persistable safety latch; historical replay cannot advance it."""

    def __init__(self) -> None:
        self._blocked = False
        self._on_grid_since: datetime | None = None
        self._recovery_not_before: datetime | None = None

    @property
    def blocked(self) -> bool:
        return self._blocked

    def restore_latch(self, *, blocked: bool, now: datetime | None = None) -> None:
        self._blocked = blocked is True
        # A saved block is not saved recovery proof.
        self._on_grid_since = None
        self._recovery_not_before = now if self._blocked else None

    def observe(
        self, evidence: dict[str, Any], now: datetime, stability_seconds: int
    ) -> dict[str, Any]:
        completed = _proof_time(evidence, now)
        code = evidence.get("state_code") if completed is not None else None
        if code == 4:
            self._blocked = True
            self._on_grid_since = None
            # A delayed off-grid sample must not rewind the recovery floor
            # established by a more recent telemetry loss or restart.
            self._recovery_not_before = (
                max(self._recovery_not_before, completed)
                if self._recovery_not_before is not None
                else completed
            )
            status = "off_grid_eps"
        elif code == 3:
            status = "on_grid"
            if self._blocked:
                try:
                    since = datetime.fromisoformat(
                        evidence.get("continuous_on_grid_since") or ""
                    )
                    if since.tzinfo is None or since > completed:
                        since = None
                except (TypeError, ValueError):
                    since = None
                if since is not None and self._recovery_not_before is not None:
                    since = max(since, self._recovery_not_before)
                self._on_grid_since = since
                if since is not None and (completed - since).total_seconds() >= max(
                    stability_seconds, 30
                ):
                    self._blocked = False
                    self._on_grid_since = None
                    self._recovery_not_before = None
                else:
                    status = "grid_recovery_hold"
        else:
            self._on_grid_since = None
            if self._blocked:
                self._recovery_not_before = now
            status = "unverified_after_off_grid" if self._blocked else "unverified"
        return {
            "status": status,
            "blocks_grid_dispatch": self._blocked,
            "physical_evidence": dict(evidence) if completed is not None else {},
            "recovery_since": (
                self._on_grid_since.isoformat() if self._on_grid_since else None
            ),
            "required_stability_seconds": max(stability_seconds, 30),
        }


def physical_grid_dispatch_blocked(snapshot: Any) -> bool:
    """A veto only, never positive proof that grid supply is available."""
    evidence = getattr(snapshot, "physical_grid_transfer", None)
    return bool(
        isinstance(evidence, dict)
        and evidence.get("blocks_grid_dispatch") is True
        and evidence.get("status")
        in {"off_grid_eps", "grid_recovery_hold", "unverified_after_off_grid"}
    )



def native_grid_recovery_verified(
    snapshot: Any, *, now: datetime | None = None
) -> bool:
    """Positive fresh native on-grid evidence, only for outage pause release."""
    evidence = getattr(snapshot, "physical_grid_transfer", None)
    captured = getattr(snapshot, "timestamp", None)
    if (
        not isinstance(evidence, dict)
        or evidence.get("status") != "on_grid"
        or evidence.get("blocks_grid_dispatch") is not False
        or not isinstance(captured, datetime)
        or captured.tzinfo is None
    ):
        return False
    physical = evidence.get("physical_evidence")
    if not isinstance(physical, dict) or physical.get("state_code") != 3:
        return False
    if _proof_time(physical, captured) is None:
        return False
    try:
        elapsed = ((now or captured) - captured).total_seconds()
        age = float(physical["oldest_observation_age_seconds"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return 0 <= elapsed and age + elapsed <= 60.0
