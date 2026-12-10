"""Alpha9.239: exact full-input SHA-256 with compact Snapshot pickling.

The faster path is historical reporting only. It must validate every field,
including nested mutable dictionaries, signed floats and London fold timestamps;
old persisted SHA-256 entries must migrate without recomputing settled days.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from hashlib import sha256
from pickle import HIGHEST_PROTOCOL, dumps
from zoneinfo import ZoneInfo

from kems_core.agile_historical_replay_cache import (
    PERSISTED_REPLAY_FORMAT,
    HistoricalReplayCache,
)
from kems_core.models import Snapshot

TODAY = date(2026, 11, 20)
DAY = date(2026, 11, 19)


def _inputs(*, price: float = 18.2):
    return (
        [
            Snapshot(
                timestamp=datetime(2026, 11, 19, 7, tzinfo=UTC),
                battery_soc=80.0,
                house_load_kw=2.5,
                source_age_seconds={"battery_soc": 16.2},
                intelligent_slot_evidence={"nested": [False, {"power": 2.3}]},
            ),
            Snapshot(
                timestamp=datetime(2026, 11, 19, 7, 30, tzinfo=UTC),
                battery_soc=79.8,
                house_load_kw=2.7,
            ),
        ],
        {"reserve": 15.0, "plan": ["stay", "export"]},
        {"cheap": 6.6},
        50.0,
        49.0,
        None,
        [{"price": price, "valid_from": "2026-11-19T07:00:00Z"}],
        "product",
        "tariff",
    )


def _put(cache, inputs, calculate=None):
    return cache.evaluate(
        day=DAY,
        today=TODAY,
        projection=False,
        inputs=inputs,
        calculate=calculate or (lambda: {"slots": [{"value": 4.5}]}),
    )


def _hit(cache, inputs):
    return cache.get_cached(day=DAY, today=TODAY, projection=False, inputs=inputs)


def test_compact_full_sha_and_mutable_result_isolation() -> None:
    cache = HistoricalReplayCache()
    inputs = _inputs()
    _put(cache, inputs)
    assert cache.status["compact_snapshot_fingerprints"] == 1
    assert cache.status["pickle_fingerprints"] == 1
    restored = _hit(cache, _inputs())
    assert restored is not None
    restored["slots"][0]["value"] = 99
    assert _hit(cache, _inputs())["slots"][0]["value"] == 4.5
    assert cache.status["compact_snapshot_fingerprints"] == 3
    assert len(cache.export_state()["entries"][0]["sha256"]) == 64


def test_every_mutation_and_price_and_carried_soc_invalidates() -> None:
    cache = HistoricalReplayCache()
    inputs = _inputs()
    _put(cache, inputs)
    inputs[0][0].intelligent_slot_evidence["nested"][1]["power"] = 2.4
    assert _hit(cache, inputs) is None
    assert _hit(cache, _inputs(price=18.3)) is None
    changed = list(_inputs())
    changed[3] = 50.1
    assert _hit(cache, tuple(changed)) is None
    changed = _inputs()
    changed[0][0].source_age_seconds["battery_soc"] = 16.3
    assert _hit(cache, changed) is None


def test_signed_zero_and_london_dst_fold_invalidate() -> None:
    london = ZoneInfo("Europe/London")
    inputs = _inputs()
    before = datetime(2026, 10, 25, 1, 30, tzinfo=london, fold=0)
    after = datetime(2026, 10, 25, 1, 30, tzinfo=london, fold=1)
    inputs[0][0].timestamp = before
    _put(cache := HistoricalReplayCache(), inputs)
    inputs[0][0].timestamp = after
    assert _hit(cache, inputs) is None
    inputs = _inputs()
    inputs[0][0].battery_soc = -0.0
    _put(cache := HistoricalReplayCache(), inputs)
    inputs[0][0].battery_soc = +0.0
    assert _hit(cache, inputs) is None


def test_legacy_restored_full_sha_migrates_without_historical_replay() -> None:
    original = _inputs()
    legacy_digest = sha256(dumps(original, protocol=HIGHEST_PROTOCOL)).hexdigest()
    cache = HistoricalReplayCache()
    cache.restore_state(
        {
            "format": PERSISTED_REPLAY_FORMAT,
            "entries": [
                {
                    "day": DAY.isoformat(),
                    "sha256": legacy_digest,
                    "result": {"slots": [{"value": 4.5}]},
                }
            ],
        }
    )
    assert cache.status["legacy_digest_days_pending_migration"] == 1
    assert _hit(cache, _inputs())["slots"][0]["value"] == 4.5
    assert cache.status["legacy_digest_days_pending_migration"] == 0
    assert cache.status["legacy_digest_days_migrated"] == 1
    assert cache.status["misses"] == 0
    assert cache.needs_persist
    state = json.loads(json.dumps(cache.export_state()))
    assert state["entries"][0]["fingerprint_scheme"] == (
        "snapshot_fields_pickle_sha256_v1"
    )
    cache.mark_persisted()
    assert not cache.needs_persist
    restarted = HistoricalReplayCache()
    restarted.restore_state(state)
    assert _hit(restarted, _inputs())["slots"][0]["value"] == 4.5
    assert restarted.status["legacy_digest_days_pending_migration"] == 0


def test_legacy_modified_input_misses_and_recalculates_normally() -> None:
    cache = HistoricalReplayCache()
    digest = sha256(dumps(_inputs(), protocol=HIGHEST_PROTOCOL)).hexdigest()
    cache.restore_state(
        {
            "format": PERSISTED_REPLAY_FORMAT,
            "entries": [
                {"day": DAY.isoformat(), "sha256": digest, "result": {"value": 1}}
            ],
        }
    )
    calls = []
    result = _put(
        cache,
        _inputs(price=19.4),
        calculate=lambda: calls.append(True) or {"value": 2},
    )
    assert calls == [True]
    assert result == {"value": 2}
    assert cache.status["legacy_digest_days_pending_migration"] == 0
    assert cache.status["misses"] == 1


def test_today_and_tomorrow_are_never_cached_and_physical_control_untouched() -> None:
    cache = HistoricalReplayCache()
    _put(cache, _inputs())
    assert (
        cache.get_cached(day=TODAY, today=TODAY, projection=False, inputs=_inputs())
        is None
    )
    assert (
        cache.get_cached(day=DAY, today=TODAY, projection=True, inputs=_inputs())
        is None
    )


def test_field_vector_migrates_only_after_exact_previous_digest_match():
    old = HistoricalReplayCache()
    _put(old, _inputs())
    new = HistoricalReplayCache(field_vector_fingerprints=True)
    new.restore_state(old.export_state())
    assert _hit(new, _inputs(price=19.0)) is None
    assert new.status["field_vector_migrations"] == 0
    assert _hit(new, _inputs())["slots"][0]["value"] == 4.5
    assert new.status["field_vector_migrations"] == 1
    assert new.needs_persist
    state = json.loads(json.dumps(new.export_state()))
    assert state["entries"][0]["fingerprint_scheme"] == (
        "snapshot_field_vector_pickle_sha256_v1"
    )
    restarted = HistoricalReplayCache(field_vector_fingerprints=True)
    restarted.restore_state(state)
    assert _hit(restarted, _inputs()) == {"slots": [{"value": 4.5}]}
    assert restarted.status["compact_snapshot_fingerprints"] == 0
    assert restarted.status["field_vector_fingerprints"] == 1
    assert restarted.status["field_vector_migrations"] == 0
    disabled = HistoricalReplayCache()
    disabled.restore_state(state)
    assert _hit(disabled, _inputs()) is None


def test_field_vector_hash_covers_nested_fields_order_and_carried_inputs():
    cache = HistoricalReplayCache(field_vector_fingerprints=True)
    _put(cache, _inputs())
    inputs = _inputs()
    inputs[0][0].intelligent_slot_evidence["nested"][1]["power"] = 2.4
    assert _hit(cache, inputs) is None
    inputs = _inputs()
    inputs[0][0].native_poll_evidence["unknown_future_key"] = [1, 2]
    assert _hit(cache, inputs) is None
    inputs = _inputs()
    inputs[0].reverse()
    assert _hit(cache, inputs) is None
    inputs = list(_inputs())
    inputs[0] = tuple(inputs[0])
    assert _hit(cache, tuple(inputs)) is None
    for index, value in (
        (1, {"reserve": 16.0}),
        (2, {"cheap": 6.7}),
        (3, 50.1),
        (4, 49.1),
        (5, 1.0),
        (6, [{"price": 19.0}]),
        (7, "other-product"),
        (8, "other-tariff"),
    ):
        inputs = list(_inputs())
        inputs[index] = value
        assert _hit(cache, tuple(inputs)) is None
    result = _hit(cache, _inputs())
    result["slots"][0]["value"] = 99
    assert _hit(cache, _inputs())["slots"][0]["value"] == 4.5


def test_field_vector_signed_zero_fold_and_legacy_provider_fallback():
    cache = HistoricalReplayCache(field_vector_fingerprints=True)
    inputs = _inputs()
    inputs[0][0].battery_soc = -0.0
    _put(cache, inputs)
    inputs[0][0].battery_soc = 0.0
    assert _hit(cache, inputs) is None
    london = ZoneInfo("Europe/London")
    inputs[0][0].timestamp = datetime(2026, 10, 25, 1, 30, tzinfo=london, fold=0)
    _put(cache, inputs)
    inputs[0][0].timestamp = datetime(2026, 10, 25, 1, 30, tzinfo=london, fold=1)
    assert _hit(cache, inputs) is None
    _put(cache, ({"custom": [1, 2]},))
    assert _hit(cache, ({"custom": [1, 2]},)) is not None
    assert cache.status["field_vector_cached_days"] == 0
    assert _hit(cache, ({"custom": [2, 1]},)) is None
    assert (
        cache.get_cached(day=TODAY, today=TODAY, projection=False, inputs=_inputs())
        is None
    )
    assert (
        cache.get_cached(day=DAY, today=TODAY, projection=True, inputs=_inputs())
        is None
    )
