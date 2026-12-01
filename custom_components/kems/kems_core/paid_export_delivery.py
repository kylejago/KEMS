"""Temporal proof of absent delivery in a single confirmed export session."""

from __future__ import annotations

from datetime import datetime


def advance_no_delivery_watchdog(
    *,
    session_started_at: datetime | None,
    first_at: datetime | None,
    observed_at: datetime | None,
) -> tuple[datetime | None, bool]:
    """Require two distinct post-command observations, 30–180 seconds apart.

    This helper grants no write authority. A physical observation with missing
    or inconsistent timing resets evidence rather than indicating failure.
    """
    if (
        not isinstance(session_started_at, datetime)
        or session_started_at.utcoffset() is None
        or not isinstance(observed_at, datetime)
        or observed_at.utcoffset() is None
        or observed_at <= session_started_at
    ):
        return None, False
    if (
        not isinstance(first_at, datetime)
        or first_at.utcoffset() is None
        or first_at <= session_started_at
    ):
        return observed_at, False
    elapsed = (observed_at - first_at).total_seconds()
    if elapsed < 0:
        return None, False
    if elapsed > 180:
        return observed_at, False
    if elapsed >= 30:
        return None, True
    return first_at, False
