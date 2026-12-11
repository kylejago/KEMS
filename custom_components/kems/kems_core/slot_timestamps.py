"""Bounded ISO timestamp normalization, with caller-owned naive policy."""

from datetime import UTC, datetime
from functools import lru_cache


def _parse_aware_as_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else parsed


@lru_cache(maxsize=2048)
def _parse_short_slot_timestamp(value: str) -> datetime:
    """Reuse only immutable parsing and fixed-offset conversion."""
    return _parse_aware_as_utc(value)


def parse_slot_timestamp(value: str, *, assume_utc: bool = False) -> datetime:
    """Preserve each caller's prior naive policy without caching local timezones."""
    parsed = (
        _parse_short_slot_timestamp(value)
        if len(value) <= 80
        else _parse_aware_as_utc(value)
    )
    if parsed.tzinfo is UTC:
        return parsed
    if assume_utc:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)
