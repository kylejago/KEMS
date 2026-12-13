"""Bounded local historical household power export, reporting-only."""

from __future__ import annotations

from bisect import bisect_right
from datetime import timedelta

from .supplier_charges import _finite
from .supplier_intervals import _utc

FORMAT = "kems-house-demand-history-v1"
MAX_GAP = timedelta(seconds=90)


class HouseDemandHistory:
    """An explicitly mapped state export, never hourly statistic interpolation."""

    def __init__(self, payload, *, entity_id, now):
        if (
            not isinstance(payload, dict)
            or payload.get("format") != FORMAT
            or not entity_id
            or payload.get("entity_id") != entity_id
            or payload.get("unit") != "kW"
            or payload.get("source") != "ha_history_state_export"
        ):
            raise ValueError("Invalid or unbound house history")
        rows = payload.get("rows")
        if not isinstance(rows, list) or not 2 <= len(rows) <= 100000:
            raise ValueError("Invalid history length")
        stamps = []
        values = []
        for row in rows:
            if not isinstance(row, list) or len(row) != 2:
                raise ValueError("Invalid history row")
            stamp = _utc(row[0])
            value = _finite(row[1])
            if (
                stamp is None
                or stamp > now
                or (stamps and stamp <= stamps[-1])
                or (row[1] is not None and (value is None or not 0 <= value <= 100))
            ):
                raise ValueError("Invalid history observation")
            stamps.append(stamp)
            values.append(value)
        self._stamps = tuple(stamps)
        self._values = tuple(values)
        self.status = {
            "status": "accepted_reporting_only",
            "entity_id": entity_id,
            "observations": len(stamps),
            "first": stamps[0].isoformat(),
            "last": stamps[-1].isoformat(),
            "max_gap_seconds": 90,
            "hardware_write_authorised": False,
        }

    def overlaps(self, start, end):
        """Cheap bound check only; not evidence of valid interior samples."""
        return start < self._stamps[-1] and end > self._stamps[0]

    def energy(self, start, end):
        """Integrate only fully bracketed, valid short state intervals."""
        if not start < end or end - start > timedelta(minutes=6):
            return None
        index = bisect_right(self._stamps, start) - 1
        if index < 0:
            return None
        cursor = start
        energy = 0.0
        while cursor < end:
            if index + 1 >= len(self._stamps):
                return None
            left, right = self._stamps[index : index + 2]
            value = self._values[index]
            if (
                right - left > MAX_GAP
                or value is None
                or self._values[index + 1] is None
                or not left <= cursor < right
            ):
                return None
            stop = min(right, end)
            energy += value * (stop - cursor).total_seconds() / 3600
            cursor = stop
            index += 1
        return energy
