"""Exact-write coalescing exclusively inside one synchronous Agile settlement pass.

All settlement math, every reporting overlay and every publication function still
run in their original order. Any exact unchanged state/attribute HA write is
suppressed, including an unchanged first publication of an entity this scan.
No time-based cache: new SOC, tariff or other attribute changes pass through.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SettlementPublicationScope:
    """Bounded, read-only counters; never saved or involved in control."""

    seen: set[str] = field(default_factory=set)
    attempted: int = 0
    publish_passes: int = 0
    publish_wall_seconds: float = 0.0
    publish_thread_cpu_seconds: float = 0.0
    compared: int = 0
    skipped_identical: int = 0
    skipped_existing_identical: int = 0
    written: int = 0
    comparison_seconds: float = 0.0
    deferred_canonical_flow_publications: int = 0
    deferred_flow_presentations: int = 0
    layer_seconds: dict[str, float] = field(default_factory=dict)
    layer_calls: dict[str, int] = field(default_factory=dict)

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def __setitem__(self, key: str, value: Any) -> None:
        setattr(self, key, value)

    def record_layer(self, key: str, seconds: float) -> None:
        """Count a reporting layer's elapsed time without changing publication."""
        self.layer_seconds[key] = self.layer_seconds.get(key, 0.0) + max(seconds, 0.0)
        self.layer_calls[key] = self.layer_calls.get(key, 0) + 1

    def summary(self) -> dict[str, Any]:
        return {
            "attempted": self.attempted,
            "publish_passes": self.publish_passes,
            "publish_wall_seconds": round(self.publish_wall_seconds, 3),
            "publish_thread_cpu_seconds": round(self.publish_thread_cpu_seconds, 3),
            "compared": self.compared,
            "skipped_identical": self.skipped_identical,
            "skipped_existing_identical": self.skipped_existing_identical,
            "written": self.written,
            "comparison_seconds": round(self.comparison_seconds, 3),
            "deferred_canonical_flow_publications": (
                self.deferred_canonical_flow_publications
            ),
            "deferred_flow_presentations": self.deferred_flow_presentations,
            "layer_seconds": {
                key: round(value, 3) for key, value in self.layer_seconds.items()
            },
            "layer_calls": dict(self.layer_calls),
        }


@contextmanager
def coalesce_identical_settlement_publications(
    manager: Any,
) -> Iterator[SettlementPublicationScope]:
    """Keep exact-value checking strictly scoped to one synchronous scan phase.

    No async boundary, global monkey patch, delayed queue, or reordered write.
    On any exception, reset the scope and preserve the existing failure path.
    """
    previous = getattr(manager, "_kems_settlement_publication_scope", None)
    if previous is not None:
        yield previous
        return
    scope = SettlementPublicationScope()
    manager._kems_settlement_publication_scope = scope
    try:
        yield scope
    finally:
        manager._kems_settlement_publication_scope = None


def publish_live_overlay(manager: Any) -> None:
    """Share the exact unchanged-write guard, not the state-mutating pipeline."""
    previous = getattr(manager, "_kems_suppress_identical_base_publication", False)
    manager._kems_suppress_identical_base_publication = True
    try:
        manager._publish(manager._state)
    finally:
        manager._kems_suppress_identical_base_publication = previous
