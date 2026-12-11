"""Bounded ISO timestamp parsing, with caller-owned timezone policy."""

from datetime import datetime
from functools import lru_cache


@lru_cache(maxsize=2048)
def _parse_short_slot_timestamp(value: str) -> datetime:
    """Reuse only immutable timestamp parsing, never planning or safety state."""
    return datetime.fromisoformat(value)


def parse_slot_timestamp(value: str) -> datetime:
    """Keep naive timestamps naive; callers retain their existing UTC policy."""
    if len(value) <= 80:
        return _parse_short_slot_timestamp(value)
    return datetime.fromisoformat(value)
