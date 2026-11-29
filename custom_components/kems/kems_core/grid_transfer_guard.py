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
    """Restart-local safety latch; historical replay cannot advance it."""

    def __init__(self) -> None:
        self._blocked = False
        self._on_grid_since: datetime | None = None
        self._last_on_grid: datetime | None = None

    def observe(
        self, evidence: dict[str, Any], now: datetime, stability_seconds: int
    ) -> dict[str, Any]:
        completed = _proof_time(evidence, now)
        code = evidence.get("state_code") if completed is not None else None
        if code == 4:
            self._blocked = True
            self._on_grid_since = None
            self._last_on_grid = None
            status = "off_grid_eps"
        elif code == 3:
            status = "on_grid"
            if self._blocked:
                if (
                    self._last_on_grid is None
                    or completed < self._last_on_grid
                    or (completed - self._last_on_grid).total_seconds() > 60
                ):
                    self._on_grid_since = completed
                self._last_on_grid = completed
                if (
                    self._on_grid_since is not None
                    and (completed - self._on_grid_since).total_seconds()
                    >= max(stability_seconds, 30)
                ):
                    self._blocked = False
                    self._on_grid_since = None
                    self._last_on_grid = None
                else:
                    status = "grid_recovery_hold"
        else:
            self._on_grid_since = None
            self._last_on_grid = None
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
