"""Bounded exact-input reuse for settled Agile historical comparison days.

Live/current-day and tomorrow projections never use this cache. It changes
no prices, export dispatch, physical energy authority, or hardware writes.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from copy import deepcopy
from dataclasses import fields, is_dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from operator import attrgetter
from pickle import HIGHEST_PROTOCOL, Pickler, PicklingError, dumps, loads
from struct import pack
from time import perf_counter
from typing import Any


def exact_snapshot_values_equal(previous: Any, current: Any) -> bool:
    """Return True only for recursively identical supported replay values."""
    if type(previous) is not type(current):
        return False
    if isinstance(previous, float):
        # Float equality ignores -0.0 vs +0.0 and can treat an identical
        # NaN object's payload as equal in tuple/list comparisons.
        return pack("!d", previous) == pack("!d", current)
    if isinstance(previous, datetime):
        # Python datetime equality ignores the fold bit for two London times.
        return (
            previous.isoformat() == current.isoformat()
            and previous.fold == current.fold
            and str(previous.tzinfo) == str(current.tzinfo)
        )
    if isinstance(previous, time):
        return (
            previous.isoformat() == current.isoformat()
            and previous.fold == current.fold
            and str(previous.tzinfo) == str(current.tzinfo)
        )
    if isinstance(previous, (str, int, bool, bytes, type(None), date, timedelta)):
        return previous == current
    if isinstance(previous, (list, tuple)):
        return len(previous) == len(current) and all(
            exact_snapshot_values_equal(left, right)
            for left, right in zip(previous, current, strict=True)
        )
    if isinstance(previous, dict):
        # Python dict equality ignores insertion order.
        return len(previous) == len(current) and all(
            exact_snapshot_values_equal(left_key, right_key)
            and exact_snapshot_values_equal(left_value, right_value)
            for (left_key, left_value), (right_key, right_value) in zip(
                previous.items(), current.items(), strict=True
            )
        )
    if is_dataclass(previous) and not isinstance(previous, type):
        return all(
            exact_snapshot_values_equal(
                getattr(previous, field.name), getattr(current, field.name)
            )
            for field in fields(previous)
        )
    # Unknown/custom source type: never claim equivalence. The SHA-256
    # fingerprint path remains authoritative for everything unsupported.
    return False


# A release-scoped format identifier prevents replay results produced by earlier
# simulation code from silently becoming authoritative after an integration upgrade.
# Bump this whenever the historical comparison algorithm changes.
PERSISTED_REPLAY_FORMAT = "alpha9.322-historical-replay-v2"

# Preserve the historical cache across the digest optimisation. Each persisted
# entry declares its exact hash scheme; old unlabelled entries are validated
# using their original full SHA-256 before being upgraded in place.
_LEGACY_FINGERPRINT_SCHEME = "binary_pickle_sha256_v1"
_COMPACT_FINGERPRINT_SCHEME = "snapshot_fields_pickle_sha256_v1"
_VECTOR_FINGERPRINT_SCHEME = "snapshot_field_vector_pickle_sha256_v1"


@lru_cache(maxsize=4)
def _snapshot_field_vector(snapshot_type: type):
    """Return a full field vector and its explicit schema, not a subset."""
    names = tuple(field.name for field in fields(snapshot_type))
    return names, attrgetter(*names)


@lru_cache(maxsize=4)
def _snapshot_field_reducer(snapshot_type: type):
    """Serialize *all* slots fields, never a selected or partial input subset."""
    getter = attrgetter(*(field.name for field in fields(snapshot_type)))

    def reduce_snapshot(snapshot):
        return snapshot_type, getter(snapshot)

    return reduce_snapshot


def _replay_snapshot_type(inputs: tuple[Any, ...]) -> type | None:
    """Identify exactly KEMS' slots Snapshot, not arbitrary mutable objects."""
    if not inputs or not isinstance(inputs[0], (list, tuple)) or not inputs[0]:
        return None
    snapshot_type = type(inputs[0][0])
    if (
        snapshot_type.__name__ == "Snapshot"
        and snapshot_type.__module__.endswith("kems_core.models")
        and is_dataclass(snapshot_type)
        and "__slots__" in snapshot_type.__dict__
    ):
        return snapshot_type
    return None


class HistoricalReplayCache:
    """Cache historical day results only when every explicit input is unchanged."""

    def __init__(
        self, max_days: int = 400, *, field_vector_fingerprints: bool = False
    ) -> None:
        if max_days < 1:
            raise ValueError("max_days must be positive")
        self._max_days = max_days
        self._entries: OrderedDict[str, tuple[bytes, dict[str, Any]]] = OrderedDict()
        # Binary copies are produced from verified, local JSON-like replay
        # results; persisted cache remains normal JSON, never pickle bytes.
        # Keeping a private serialized representation makes read isolation much
        # cheaper than recursively deepcopying every historic slot per scan.
        self._encoded_results: dict[str, bytes] = {}
        self._lazy_encoded_days: set[str] = set()
        self._encoded_summaries: dict[str, bytes] = {}
        self._summary_hits = 0
        self._fast_result_copies = 0
        self._fallback_result_copies = 0
        self._snapshot_hits = 0
        self._snapshot_checks = 0
        self._snapshot_comparison_seconds = 0.0
        self._snapshot_capture_failures = 0
        self._hits = 0
        self._misses = 0
        self._live_evaluations = 0
        self._fingerprint_seconds = 0.0
        self._compact_serialization_seconds = 0.0
        self._compact_digest_seconds = 0.0
        self._pickle_fingerprints = 0
        self._legacy_fingerprints = 0
        self._compact_snapshot_fingerprints = 0
        self._legacy_digest_days: set[str] = set()
        self._vector_digest_days: set[str] = set()
        self._field_vector_fingerprints = field_vector_fingerprints
        self._vector_fingerprints = 0
        self._vector_migrations = 0
        self._legacy_migrations = 0
        self._persist_dirty = False
        self._restored_days = 0

    @property
    def status(self) -> dict[str, int | str]:
        return {
            "scope": "historical_day_comparison_only",
            "cached_days": len(self._entries),
            "restored_days": self._restored_days,
            "pending_persist": self._persist_dirty,
            "max_days": self._max_days,
            "hits": self._hits,
            "misses": self._misses,
            "live_evaluations": self._live_evaluations,
            "hardware_writes": "unchanged",
            "result_copy_method": "local_pickle_loads_with_deepcopy_fallback",
            "encoded_result_days": len(self._encoded_results),
            "historical_summary_hits": self._summary_hits,
            "fast_result_copies": self._fast_result_copies,
            "fallback_result_copies": self._fallback_result_copies,
            "fingerprint_method": (
                "full_sha256_compact_snapshot_pickle_with_legacy_fallback"
            ),
            "compact_snapshot_fingerprints": self._compact_snapshot_fingerprints,
            "field_vector_enabled": self._field_vector_fingerprints,
            "field_vector_fingerprints": self._vector_fingerprints,
            "field_vector_migrations": self._vector_migrations,
            "field_vector_cached_days": len(self._vector_digest_days),
            "compact_serialization_seconds_total": round(
                self._compact_serialization_seconds, 3
            ),
            "compact_digest_seconds_total": round(self._compact_digest_seconds, 3),
            "legacy_digest_days_pending_migration": len(self._legacy_digest_days),
            "legacy_digest_days_migrated": self._legacy_migrations,
            "fingerprint_seconds_total": round(self._fingerprint_seconds, 3),
            "pickle_fingerprints": self._pickle_fingerprints,
            "legacy_fingerprints": self._legacy_fingerprints,
            "input_snapshot_hits": self._snapshot_hits,
            "input_snapshot_checks": self._snapshot_checks,
            "input_snapshot_comparison_seconds_total": round(
                self._snapshot_comparison_seconds, 3
            ),
            "input_snapshot_days": 0,
            "input_snapshot_capture_failures": self._snapshot_capture_failures,
            "input_snapshot_policy": "binary_sha256_only_per_historical_day",
        }

    def _remember_encoded_result(self, day: str, value: dict[str, Any]) -> None:
        """Encode only a privately owned result; failure retains deep-copy path."""
        self._lazy_encoded_days.discard(day)
        self._encoded_summaries.pop(day, None)
        try:
            self._encoded_results[day] = dumps(value, protocol=HIGHEST_PROTOCOL)
        except (PicklingError, TypeError, AttributeError, ValueError, OverflowError):
            self._encoded_results.pop(day, None)

    def _isolated_result(
        self, day: str, result: dict[str, Any], *, count_copy: bool = True
    ) -> dict[str, Any]:
        """Never hand callers the cached result or a shared mutable child."""
        encoded = self._encoded_results.get(day)
        if encoded is None and day in self._lazy_encoded_days:
            # Private result already belongs to the cache. Encode lazily only
            # on the full-result path, not when restoring every settled day.
            self._remember_encoded_result(day, result)
            encoded = self._encoded_results.get(day)
        if encoded is not None:
            try:
                isolated = loads(encoded)
                if isinstance(isolated, dict):
                    if count_copy:
                        self._fast_result_copies += 1
                    return isolated
            except (TypeError, ValueError, EOFError, ImportError, AttributeError):
                # Result copy only. Cached SHA-256 verification stays intact.
                self._encoded_results.pop(day, None)
        if count_copy:
            self._fallback_result_copies += 1
        return deepcopy(result)

    def _isolated_summary(self, day: str, result: dict[str, Any]) -> dict[str, Any]:
        """Copy only the exact settled-day fields consumed by aggregation."""
        try:
            encoded = self._encoded_summaries.get(day)
            if encoded is None:
                summary = {
                    key: value for key, value in result.items() if key != "slot_plan"
                }
                encoded = dumps(summary, protocol=HIGHEST_PROTOCOL)
                self._encoded_summaries[day] = encoded
            isolated = loads(encoded)
            if isinstance(isolated, dict):
                self._summary_hits += 1
                return isolated
        except (
            PicklingError,
            TypeError,
            ValueError,
            EOFError,
            ImportError,
            AttributeError,
        ):
            self._encoded_summaries.pop(day, None)
        return deepcopy(
            {key: value for key, value in result.items() if key != "slot_plan"}
        )

    @property
    def needs_persist(self) -> bool:
        """Whether new historical calculations require a storage checkpoint."""
        return self._persist_dirty

    def mark_persisted(self) -> None:
        """Acknowledge persistence only after Home Assistant's store saves."""
        self._persist_dirty = False

    def export_state(self) -> dict[str, Any]:
        """Save only bounded historical results and SHA-256 digests, never pickle.

        The stored result is read-only advisory reporting. A restored entry is
        never trusted without recomputing its exact current input fingerprint.
        """
        return {
            "format": PERSISTED_REPLAY_FORMAT,
            "entries": [
                {
                    "day": day,
                    "sha256": fingerprint.hex(),
                    "fingerprint_scheme": (
                        _LEGACY_FINGERPRINT_SCHEME
                        if day in self._legacy_digest_days
                        else (
                            _VECTOR_FINGERPRINT_SCHEME
                            if day in self._vector_digest_days
                            else _COMPACT_FINGERPRINT_SCHEME
                        )
                    ),
                    # Reuse the private local encoding for checkpoint copies.
                    # The persisted format stays JSON and cache-hit metrics
                    # continue to describe replay lookups only.
                    "result": self._isolated_result(day, result, count_copy=False),
                }
                for day, (fingerprint, result) in self._entries.items()
            ],
        }

    def restore_state(self, payload: Any) -> None:
        """Restore a bounded, validated warm cache after an HA/KEMS restart.

        Corrupt, foreign-version, or malformed entries are ignored. Entries
        cannot authorise physical dispatch: every cache hit still verifies the
        full exact-input SHA-256 fingerprint and only settled days are eligible.
        """
        self._entries.clear()
        self._encoded_results.clear()
        self._lazy_encoded_days.clear()
        self._encoded_summaries.clear()
        self._legacy_digest_days.clear()
        self._vector_digest_days.clear()
        self._restored_days = 0
        self._persist_dirty = False
        if (
            not isinstance(payload, dict)
            or payload.get("format") != PERSISTED_REPLAY_FORMAT
        ):
            return
        records = payload.get("entries")
        if not isinstance(records, list):
            return
        for item in records[-self._max_days :]:
            if not isinstance(item, dict):
                continue
            day = item.get("day")
            digest = item.get("sha256")
            result = item.get("result")
            # Previous release JSON carries no per-entry marker. A marker from
            # an unknown future format cannot be trusted as our current hash.
            scheme = item.get("fingerprint_scheme", _LEGACY_FINGERPRINT_SCHEME)
            if scheme not in {
                _LEGACY_FINGERPRINT_SCHEME,
                _COMPACT_FINGERPRINT_SCHEME,
                _VECTOR_FINGERPRINT_SCHEME,
            }:
                continue
            if not isinstance(day, str) or not isinstance(digest, str):
                continue
            if not isinstance(result, dict) or len(digest) != 64:
                continue
            try:
                parsed_day = date.fromisoformat(day)
                fingerprint = bytes.fromhex(digest)
            except ValueError:
                continue
            if parsed_day.isoformat() != day or len(fingerprint) != 32:
                continue
            self._entries[day] = (fingerprint, deepcopy(result))
            if scheme == _LEGACY_FINGERPRINT_SCHEME:
                self._legacy_digest_days.add(day)
            elif scheme == _VECTOR_FINGERPRINT_SCHEME:
                self._vector_digest_days.add(day)
            # Restored entries may never be used, or need summaries only.
            # Defer the full binary copy until an exact hit needs the full result.
            self._lazy_encoded_days.add(day)
            self._entries.move_to_end(day)
        self._restored_days = len(self._entries)

    def _legacy_fingerprint(self, inputs: tuple[Any, ...]) -> bytes:
        """Verify legacy persisted entries using their original full digest."""
        started = perf_counter()
        try:
            fingerprint = sha256(dumps(inputs, protocol=HIGHEST_PROTOCOL)).digest()
            self._pickle_fingerprints += 1
        except (PicklingError, TypeError, AttributeError, ValueError, OverflowError):
            fingerprint = sha256(repr(inputs).encode("utf-8")).digest()
            self._legacy_fingerprints += 1
        finally:
            self._fingerprint_seconds += perf_counter() - started
        return fingerprint

    def _fingerprint(self, inputs: tuple[Any, ...]) -> bytes:
        """SHA-256 every value, with a compact reducer for complete Snapshots.

        The per-call private Pickler does not change Snapshot's application-wide
        pickle representation. No object identity, timestamps alone, cached
        source slices, deep-snapshot shortcut, or input-generation guesses are
        used: all nested values are re-serialized on every hit.
        """
        snapshot_type = _replay_snapshot_type(inputs)
        if snapshot_type is None:
            return self._legacy_fingerprint(inputs)
        started = perf_counter()
        try:
            stream = BytesIO()
            pickler = Pickler(stream, protocol=HIGHEST_PROTOCOL)
            pickler.dispatch_table = {
                snapshot_type: _snapshot_field_reducer(snapshot_type)
            }
            pickler.dump(inputs)
            digest_started = perf_counter()
            self._compact_serialization_seconds += digest_started - started
            fingerprint = sha256(stream.getbuffer()).digest()
            self._compact_digest_seconds += perf_counter() - digest_started
            self._pickle_fingerprints += 1
            self._compact_snapshot_fingerprints += 1
        except (PicklingError, TypeError, AttributeError, ValueError, OverflowError):
            # Never skip historical input verification if a provider introduces
            # an unusual type; use the original proven full-input digest.
            self._fingerprint_seconds += perf_counter() - started
            return self._legacy_fingerprint(inputs)
        self._fingerprint_seconds += perf_counter() - started
        return fingerprint

    def _lookup_fingerprint(self, inputs: tuple[Any, ...]) -> tuple[bytes, bool]:
        """Serialize every input on every hit, with fewer per-row pickle calls.

        The vector is process-local only; no mutable object identity or
        timestamp-only shortcut is trusted. The explicit version and shape
        separate the vector from older digest schemes. Heterogeneous and
        custom providers retain their original full-input verification.
        """
        snapshot_type = _replay_snapshot_type(inputs)
        if (
            not self._field_vector_fingerprints
            or snapshot_type is None
            or type(inputs[0]) not in (list, tuple)
            or any(type(row) is not snapshot_type for row in inputs[0])
        ):
            return self._fingerprint(inputs), False
        started = perf_counter()
        try:
            names, getter = _snapshot_field_vector(snapshot_type)
            encoded = dumps(
                (
                    _VECTOR_FINGERPRINT_SCHEME,
                    snapshot_type,
                    type(inputs[0]),
                    names,
                    tuple(map(getter, inputs[0])),
                    inputs[1:],
                ),
                protocol=HIGHEST_PROTOCOL,
            )
            digest_started = perf_counter()
            self._compact_serialization_seconds += digest_started - started
            fingerprint = sha256(encoded).digest()
            self._compact_digest_seconds += perf_counter() - digest_started
            self._vector_fingerprints += 1
            self._pickle_fingerprints += 1
        except (PicklingError, TypeError, AttributeError, ValueError, OverflowError):
            self._fingerprint_seconds += perf_counter() - started
            return self._fingerprint(inputs), False
        self._fingerprint_seconds += perf_counter() - started
        return fingerprint, True

    def _fingerprint_matches(
        self,
        key: str,
        cached: tuple[bytes, dict[str, Any]],
        inputs: tuple[Any, ...],
        fingerprint: bytes,
        vector: bool = False,
    ) -> bool:
        """Migrate an older entry only after verifying its original full digest."""
        if key in self._legacy_digest_days:
            if cached[0] != self._legacy_fingerprint(inputs):
                return False
            self._legacy_digest_days.discard(key)
            self._legacy_migrations += 1
        elif key in self._vector_digest_days:
            # A disabled or unsupported vector path cannot validate that entry.
            return vector and cached[0] == fingerprint
        elif vector:
            if cached[0] != self._fingerprint(inputs):
                return False
        else:
            return cached[0] == fingerprint
        if vector:
            self._vector_digest_days.add(key)
            self._vector_migrations += 1
        self._entries[key] = (fingerprint, cached[1])
        self._persist_dirty = True
        return True

    def get_cached(
        self,
        *,
        day: date,
        today: date | None,
        projection: bool,
        inputs: tuple[Any, ...],
        summary_only: bool = False,
    ) -> dict[str, Any] | None:
        """Return an exact settled-day hit without scheduling an executor job.

        A miss leaves the normal executor-based evaluation untouched. The
        live day and tomorrow are never served from cache, and changed prices,
        SOC, tariff, configuration or late backfill never reuse stale output.
        """
        if today is None or day >= today or projection:
            return None
        key = day.isoformat()
        cached = self._entries.get(key)
        if cached is None:
            return None
        # Preserve full SHA-256 validation on every historical cache hit;
        # this is cheaper than the recursive deep-snapshot comparison.
        fingerprint, vector = self._lookup_fingerprint(inputs)
        if not self._fingerprint_matches(key, cached, inputs, fingerprint, vector):
            return None
        self._hits += 1
        self._entries.move_to_end(key)
        if summary_only:
            return self._isolated_summary(key, cached[1])
        return self._isolated_result(key, cached[1])

    def evaluate(
        self,
        *,
        day: date,
        today: date | None,
        projection: bool,
        inputs: tuple[Any, ...],
        calculate: Callable[[], dict[str, Any]],
        summary_only: bool = False,
    ) -> dict[str, Any]:
        """Return isolated historical results, recomputing on any input change.

        Hash the exact repr of source records and the full configuration,
        tariff, independent SOCs and day prices, rather than relying on
        timestamps or object identities. Even incomplete old days are cached
        only until their inputs change; late/backfilled data invalidates them.
        """
        if today is None or day >= today or projection:
            self._live_evaluations += 1
            return calculate()

        # repr() recursively formats every dataclass, datetime and dict into
        # a large temporary string on every cache hit. Binary serialisation
        # preserves the exact input values while avoiding that formatting
        # cost. Only settled historical comparisons use this optimisation:
        # today's physical dispatch and tomorrow's projection always replay.
        key = day.isoformat()
        cached = self._entries.get(key)
        fingerprint, vector = self._lookup_fingerprint(inputs)
        if cached is not None and self._fingerprint_matches(
            key, cached, inputs, fingerprint, vector
        ):
            self._hits += 1
            self._entries.move_to_end(key)
            if summary_only:
                return self._isolated_summary(key, cached[1])
            return self._isolated_result(key, cached[1])

        self._misses += 1
        result = calculate()
        self._entries[key] = (fingerprint, deepcopy(result))
        self._legacy_digest_days.discard(key)
        if vector:
            self._vector_digest_days.add(key)
        else:
            self._vector_digest_days.discard(key)
        self._remember_encoded_result(key, self._entries[key][1])
        self._persist_dirty = True
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_days:
            evicted_day, _ = self._entries.popitem(last=False)
            self._legacy_digest_days.discard(evicted_day)
            self._vector_digest_days.discard(evicted_day)
            self._encoded_results.pop(evicted_day, None)
            self._lazy_encoded_days.discard(evicted_day)
            self._encoded_summaries.pop(evicted_day, None)
        if summary_only:
            return {
                name: value for name, value in result.items() if name != "slot_plan"
            }
        return result
