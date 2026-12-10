"""Read-only projection of the retired Intelligent migration checkpoint."""

from __future__ import annotations

from typing import Any


def retired_intelligent_archive_status(checkpoint: Any) -> dict[str, Any]:
    """Preserve bounded historical counts without creating a live monitor."""
    counts = {}
    if isinstance(checkpoint, dict):
        for key in ("both_active", "legacy_only", "ohme_only"):
            value = checkpoint.get(key)
            if type(value) is int and 0 <= value <= 10_000_000:
                counts[key] = value
    return {
        "read_only": True,
        "available_only_while_legacy_integration_installed": False,
        "legacy_version_requirement": None,
        "sampling_seconds": None,
        "counts": {},
        "retained_active_daytime_counts": counts,
        "retained_active_daytime_samples": sum(counts.values()),
        "active_daytime_comparable_samples": 0,
        "daytime_active_agreement_samples": 0,
        "daytime_disagreement_samples": 0,
        "note": (
            "Retired migration evidence only; agreement does not prove supplier "
            "settlement or whole-home discount. The current primary/fallback "
            "slot resolver is independent."
        ),
        "legacy_entity_ids": {},
        "last_observation": {},
        "recent_transitions": [],
        "used_for_tariff_or_control": False,
        "safe_to_remove_old_integration": "not_evaluated",
        "status": "retired_archive_only",
    }
