"""Alpha9.99: fail-closed household-aware paid-export staging regressions.

Extract the production functions by AST to exercise physical control math
without importing Home Assistant or creating any real inverter writes.
"""

from __future__ import annotations

import ast
import asyncio
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from kems_core.cheap_grid_policy import native_poll_observation
from kems_core.foxess_ac_balance import paid_export_stage_ct_conflict

BACKEND = (
    Path(__file__).parents[1]
    / "custom_components"
    / "kems"
    / "foxess_control_backend.py"
)


def _production():
    tree = ast.parse(BACKEND.read_text(encoding="utf-8"), filename=str(BACKEND))
    wanted = {
        "_number",
        "_paid_export_physical_observed_at",
        "_paid_export_native_stage_sample",
        "_paid_export_qualification_record",
        "_bounded_paid_export_discharge_setpoint",
    }
    methods = {"async_setup", "_async_save", "_async_observe_paid_export_stage"}
    selected = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in wanted
    ]
    backend = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "FoxESSControlBackend"
    )
    selected.extend(
        node
        for node in backend.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name in methods
    )
    assert len(selected) == len(wanted) + len(methods)
    scope = {
        "Any": Any,
        "isfinite": isfinite,
        "paid_export_stage_ct_conflict": paid_export_stage_ct_conflict,
        "native_poll_observation": native_poll_observation,
        "_PAID_EXPORT_STAGE_KW": 1.0,
        "_PAID_EXPORT_MIN_GRID_EXPORT_KW": 0.2,
        "_PAID_EXPORT_MIN_BATTERY_DISCHARGE_KW": 0.25,
        "_PAID_EXPORT_MAX_SOLAR_KW": 0.5,
        "_PAID_EXPORT_PROOF_SAMPLES": 2,
        "_PAID_EXPORT_FAILURE_SAMPLES": 3,
        "_PAID_EXPORT_PROOF_PROTOCOL": 3,
        "_PAID_EXPORT_GOOD_SAMPLE_WINDOW_SECONDS": 180,
        "datetime": datetime,
        "timedelta": timedelta,
        "_LOCAL_WORK_MODES": {"Self Use", "Feed-in First", "Back-up"},
    }
    exec(
        compile(ast.Module(body=selected, type_ignores=[]), str(BACKEND), "exec"), scope
    )
    return scope


PRODUCTION = _production()
SETPOINT = PRODUCTION["_bounded_paid_export_discharge_setpoint"]
OBSERVE = PRODUCTION["_async_observe_paid_export_stage"]
SETUP = PRODUCTION["async_setup"]
SAVE = PRODUCTION["_async_save"]


def _setpoint(**overrides):
    data = {
        "requested_grid_export_kw": 2.8,
        "planned_total_discharge_kw": 4.0,
        "observed_house_load_kw": 1.2,
        "observed_solar_kw": 0.0,
        "max_discharge_kw": 10.0,
        "inverter_limit_kw": 10.0,
        "effective_export_limit_kw": 7.0,
        "staging": True,
    }
    data.update(overrides)
    return SETPOINT(**data)


def test_proof_commands_one_kw_net_export_not_one_kw_total_discharge():
    assert _setpoint() == 2.2
    assert _setpoint(staging=False) == 4.0
    assert _setpoint(observed_house_load_kw=0) == 1.0


def test_export_ceiling_limits_net_export_without_truncating_house_power():
    assert (
        _setpoint(
            requested_grid_export_kw=9,
            planned_total_discharge_kw=9,
            observed_house_load_kw=1.2,
            effective_export_limit_kw=7,
            staging=False,
        )
        == 8.2
    )
    assert (
        _setpoint(
            requested_grid_export_kw=9,
            planned_total_discharge_kw=9,
            observed_house_load_kw=1.2,
            effective_export_limit_kw=7,
            staging=True,
        )
        == 2.2
    )


def test_solar_and_inverter_limits_remain_bounded():
    assert _setpoint(observed_house_load_kw=1.2, observed_solar_kw=1.5) == 2.5
    assert _setpoint(max_discharge_kw=1.6) == 1.6
    assert _setpoint(inverter_limit_kw=1.4) == 1.4


def test_daytime_actual_telemetry_commands_ac_output_above_solar():
    # 16 October FoxESS: old 1 kW command absorbed 2.32 kW into the battery.
    # Battery power is incremental to solar when setting the AC limit.
    readings = {
        "requested_grid_export_kw": 3.691,
        "planned_total_discharge_kw": 3.691,
        "observed_house_load_kw": 1.254,
        "observed_solar_kw": 3.309,
    }
    assert _setpoint(**readings) == 4.309
    assert _setpoint(**readings, staging=False) == 7.0


def test_solar_included_in_both_dno_ceiling_and_inverter_limit():
    assert (
        _setpoint(
            observed_solar_kw=6.8,
            observed_house_load_kw=0.2,
            requested_grid_export_kw=3.0,
            planned_total_discharge_kw=5.0,
            staging=False,
        )
        == 7.2
    )
    assert _setpoint(observed_solar_kw=9.0, observed_house_load_kw=1.0) is None
    assert _setpoint(observed_solar_kw=3.3, inverter_limit_kw=3.0) is None


def test_small_requested_export_never_increases_battery_beyond_request():
    assert _setpoint(requested_grid_export_kw=0.3, observed_solar_kw=2.0) == 2.3
    assert _setpoint(requested_grid_export_kw=0.2, observed_solar_kw=2.0) is None


def test_unverified_or_insufficient_headroom_never_commands_discharge():
    assert _setpoint(planned_total_discharge_kw=1.2) is None
    assert _setpoint(observed_house_load_kw=8.0, inverter_limit_kw=7.0) is None
    assert _setpoint(observed_house_load_kw=None) is None
    assert _setpoint(observed_house_load_kw=float("nan")) is None
    assert _setpoint(observed_solar_kw=-1.0) is None
    assert _setpoint(effective_export_limit_kw=0.0) is None
    assert _setpoint(requested_grid_export_kw=0.1) is None


class _MemoryStore:
    def __init__(self, value):
        self.value = dict(value)
        self.saves = []

    async def async_load(self):
        return dict(self.value)

    async def async_save(self, payload):
        self.saves.append(dict(payload))
        self.value = dict(payload)


def _backend(store=None):
    backend = SimpleNamespace(
        _store=store,
        _owned=False,
        _previous_work_mode=None,
        _previous_min_soc_on_grid=None,
        _previous_force_discharge_power_kw=None,
        _previous_export_power_limit_w=None,
        _paid_export_live_proven=False,
        _paid_export_stage_samples=0,
        _paid_export_first_sample_at=None,
        _paid_export_last_physical_at=None,
        _paid_export_stage_failures=0,
        _paid_export_stage_blocked=False,
        _paid_export_stage_reason=None,
        _last_applied_action=None,
        _last_verified_min_soc_on_grid=None,
        _last_verified_min_soc_at=None,
    )
    backend._async_save = lambda: SAVE(backend)
    return backend


def test_legacy_failure_latch_requalified_once_preserving_rollback_baseline():
    store = _MemoryStore(
        {
            "paid_export_stage_blocked": True,
            "paid_export_stage_reason": "Failed legacy 1 kW proof",
            "owned": True,
            "previous_work_mode": "Self Use",
            "previous_min_soc_on_grid": 10,
            "previous_force_discharge_power_kw": 0.666,
            "previous_export_power_limit_w": 7000,
            "last_applied_action": "force_discharge",
            "last_verified_min_soc_on_grid": 10,
            "last_verified_min_soc_at": "2026-10-14T23:00:00+00:00",
        }
    )
    backend = _backend(store)
    asyncio.run(SETUP(backend))
    assert not backend._paid_export_stage_blocked
    assert not backend._paid_export_live_proven
    assert store.saves and store.value["paid_export_proof_protocol"] == 3
    assert store.value["previous_work_mode"] == "Self Use"
    assert store.value["previous_min_soc_on_grid"] == 10
    assert store.value["last_applied_action"] == "force_discharge"
    assert store.value["last_verified_min_soc_on_grid"] == 10

    store.value["paid_export_stage_blocked"] = True
    backend_again = _backend(store)
    count = len(store.saves)
    asyncio.run(SETUP(backend_again))
    assert backend_again._paid_export_stage_blocked
    assert len(store.saves) == count


def test_home_demand_absorbing_battery_does_not_count_as_direction_failure():
    backend = _backend()
    backend._last_applied_action = "force_discharge"

    async def save_observation():
        return None

    backend._async_save = save_observation
    snapshot = SimpleNamespace(
        stale_fields=(),
        house_load_kw=1.2,
        solar_power_kw=0.0,
        battery_power_kw=1.0,
        grid_export_kw=0.0,
    )
    entities = {
        "work_mode": {"normalised_observation": "Force Discharge"},
        "export_power_limit": {"normalised_observation": 7000.0},
    }
    config = SimpleNamespace(
        battery_power_positive_is_discharge=True,
        export_limit_kw=7.0,
    )
    asyncio.run(OBSERVE(backend, snapshot=snapshot, entities=entities, config=config))
    assert backend._paid_export_stage_failures == 0
    assert not backend._paid_export_stage_blocked
    assert "house demand" in backend._paid_export_stage_reason

    snapshot.battery_power_kw = 2.2
    snapshot.grid_export_kw = 0.9
    asyncio.run(OBSERVE(backend, snapshot=snapshot, entities=entities, config=config))
    assert backend._paid_export_stage_samples == 1
    asyncio.run(OBSERVE(backend, snapshot=snapshot, entities=entities, config=config))
    assert backend._paid_export_live_proven


def test_high_solar_proof_requires_measured_battery_discharge_and_export():
    backend = _backend()
    backend._last_applied_action = "force_discharge"
    called = []

    async def record():
        called.append(True)

    backend._async_save = record
    snapshot = SimpleNamespace(
        stale_fields=(),
        house_load_kw=1.254,
        solar_power_kw=3.309,
        battery_power_kw=-2.320,
        grid_export_kw=3.0,
    )
    entities = {
        "work_mode": {"normalised_observation": "Force Discharge"},
        "export_power_limit": {"normalised_observation": 7000.0},
    }
    config = SimpleNamespace(
        battery_power_positive_is_discharge=True,
        export_limit_kw=7.0,
    )
    asyncio.run(OBSERVE(backend, snapshot=snapshot, entities=entities, config=config))
    assert backend._paid_export_stage_samples == 0
    assert backend._paid_export_stage_failures == 0
    assert not backend._paid_export_live_proven
    assert "PV-only" in backend._paid_export_stage_reason

    # Distinct checks on physically discharging battery + exporting grid.
    snapshot.battery_power_kw = 0.8
    asyncio.run(OBSERVE(backend, snapshot=snapshot, entities=entities, config=config))
    assert backend._paid_export_stage_samples == 1
    asyncio.run(OBSERVE(backend, snapshot=snapshot, entities=entities, config=config))
    assert backend._paid_export_live_proven
    assert called


def test_decisive_direction_mismatch_still_latches_after_three_samples():
    backend = _backend()
    backend._last_applied_action = "force_discharge"
    calls = []

    async def record():
        calls.append(True)

    backend._async_save = record
    snapshot = SimpleNamespace(
        stale_fields=(),
        house_load_kw=1.0,
        solar_power_kw=0.0,
        battery_power_kw=2.5,
        grid_export_kw=0.0,
    )
    entities = {
        "work_mode": {"normalised_observation": "Force Discharge"},
        "export_power_limit": {"normalised_observation": 7000.0},
    }
    config = SimpleNamespace(
        battery_power_positive_is_discharge=True,
        export_limit_kw=7.0,
    )
    for _ in range(3):
        asyncio.run(
            OBSERVE(backend, snapshot=snapshot, entities=entities, config=config)
        )
    assert backend._paid_export_stage_blocked
    assert backend._paid_export_stage_failures == 3
    assert calls


def test_live_ct_disagreement_does_not_latch_and_two_good_samples_recover():
    """Exercise the real backend method, not just a pure helper or string test."""
    backend = _backend()
    backend._last_applied_action = "force_discharge"
    backend._paid_export_stage_failures = 1

    async def save_observation():
        return None

    backend._async_save = save_observation
    timestamp = datetime(2026, 10, 21, 5, 34, 24, tzinfo=UTC)
    snapshot = SimpleNamespace(
        timestamp=timestamp,
        stale_fields=(),
        source_age_seconds={
            "house_load_kw": 9.0,
            "battery_power_kw": 1.0,
            "grid_export_kw": 1.0,
        },
        house_load_kw=0.346,
        solar_power_kw=0.0,
        battery_power_kw=1.516,
        grid_import_kw=0.006,
        grid_export_kw=0.0,
        foxess_balance_probe={
            "observed_after_snapshot_at": (
                timestamp + timedelta(seconds=1)
            ).isoformat(),
            "inverter_ac_output": {
                "value": 1.397,
                "unit": "kW",
                "last_reported": (timestamp - timedelta(seconds=1)).isoformat(),
            },
            "grid_ct": {
                "value": -0.006,
                "unit": "kW",
                "last_reported": (timestamp - timedelta(seconds=1)).isoformat(),
            },
        },
    )
    entities = {
        "work_mode": {"normalised_observation": "Force Discharge"},
        "export_power_limit": {"normalised_observation": 7000.0},
    }
    config = SimpleNamespace(
        battery_power_positive_is_discharge=True,
        export_limit_kw=7.0,
    )
    for _ in range(5):
        asyncio.run(
            OBSERVE(backend, snapshot=snapshot, entities=entities, config=config)
        )
    assert backend._paid_export_stage_failures == 1
    assert backend._paid_export_stage_samples == 0
    assert not backend._paid_export_live_proven
    assert not backend._paid_export_stage_blocked
    assert "inconclusive" in backend._paid_export_stage_reason

    # CT recovers and shows physical 1kW export with battery discharge.
    snapshot.battery_power_kw = 1.513
    snapshot.house_load_kw = 0.345
    snapshot.grid_import_kw = 0.0
    snapshot.grid_export_kw = 1.052
    snapshot.foxess_balance_probe["grid_ct"]["value"] = 1.052
    for sample_number in range(2):
        snapshot.timestamp = timestamp + timedelta(seconds=60 * (sample_number + 1))
        asyncio.run(
            OBSERVE(backend, snapshot=snapshot, entities=entities, config=config)
        )
        assert backend._paid_export_stage_samples == sample_number + 1
        assert not backend._paid_export_stage_blocked
    assert backend._paid_export_live_proven
    assert backend._paid_export_stage_failures == 0


def _physical_proof_stage():
    """Replay 4 November's house-demand interruption on independent scans."""
    backend = _backend()
    backend._last_applied_action = "force_discharge"

    async def record():
        return None

    backend._async_save = record
    now = datetime(2026, 11, 4, 18, 27, 0, tzinfo=UTC)
    snapshot = SimpleNamespace(
        timestamp=now,
        stale_fields=(),
        source_age_seconds={"battery_power_kw": 5.0, "grid_export_kw": 5.0},
        house_load_kw=1.2,
        solar_power_kw=0.0,
        battery_power_kw=2.3,
        grid_export_kw=1.1,
    )
    entities = {
        "work_mode": {"normalised_observation": "Force Discharge"},
        "export_power_limit": {"normalised_observation": 7000.0},
    }
    config = SimpleNamespace(
        battery_power_positive_is_discharge=True,
        export_limit_kw=7.0,
    )
    return backend, snapshot, entities, config, now


def _observe_proof(backend, snapshot, entities, config):
    asyncio.run(OBSERVE(backend, snapshot=snapshot, entities=entities, config=config))


def test_house_demand_jump_preserves_one_short_lived_valid_physical_sample():
    backend, snapshot, entities, config, now = _physical_proof_stage()
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_stage_samples == 1
    assert not backend._paid_export_live_proven

    # The actual 4 Nov pattern: the house consumed the 1 kW export margin.
    snapshot.timestamp = now + timedelta(seconds=60)
    snapshot.house_load_kw = 2.492
    snapshot.battery_power_kw = 2.246
    snapshot.grid_export_kw = 0.0
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_stage_samples == 1
    assert backend._paid_export_stage_failures == 0
    assert not backend._paid_export_live_proven
    assert "retaining 1/2" in backend._paid_export_stage_reason

    snapshot.timestamp = now + timedelta(seconds=120)
    snapshot.house_load_kw = 1.2
    snapshot.battery_power_kw = 2.3
    snapshot.grid_export_kw = 1.1
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_live_proven
    assert backend._paid_export_stage_samples == 2


def test_duplicate_physical_sensor_reports_cannot_prove_two_directions():
    backend, snapshot, entities, config, now = _physical_proof_stage()
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_stage_samples == 1
    snapshot.timestamp = now + timedelta(seconds=60)
    # The KEMS snapshot is newer, but underlying FoxESS battery/grid data
    # remains the exact same sensor observation as the first sample.
    snapshot.source_age_seconds = {
        "battery_power_kw": 65.0,
        "grid_export_kw": 65.0,
    }
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_stage_samples == 1
    assert not backend._paid_export_live_proven
    assert "independently updated" in backend._paid_export_stage_reason

    # Only a separately published report from both physical meters qualifies.
    snapshot.timestamp = now + timedelta(seconds=120)
    snapshot.source_age_seconds = {
        "battery_power_kw": 5.0,
        "grid_export_kw": 5.0,
    }
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_live_proven


def test_partial_proof_expires_without_relaxing_the_two_sample_threshold():
    backend, snapshot, entities, config, now = _physical_proof_stage()
    _observe_proof(backend, snapshot, entities, config)
    snapshot.timestamp = now + timedelta(seconds=181)
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_stage_samples == 1
    assert not backend._paid_export_live_proven
    assert backend._paid_export_first_sample_at == snapshot.timestamp


def test_mode_exit_cannot_carry_first_sample_into_another_export_session():
    backend, snapshot, entities, config, now = _physical_proof_stage()
    _observe_proof(backend, snapshot, entities, config)
    backend._last_applied_action = "self_use"
    snapshot.timestamp = now + timedelta(seconds=30)
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_stage_samples == 0
    assert backend._paid_export_first_sample_at is None
    backend._last_applied_action = "force_discharge"
    snapshot.timestamp = now + timedelta(seconds=60)
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_stage_samples == 1
    assert not backend._paid_export_live_proven


def test_invalid_export_limit_is_not_treated_as_harmless_house_headroom():
    backend, snapshot, entities, config, now = _physical_proof_stage()
    _observe_proof(backend, snapshot, entities, config)
    snapshot.timestamp = now + timedelta(seconds=60)
    snapshot.house_load_kw = 2.492
    snapshot.battery_power_kw = 2.246
    snapshot.grid_export_kw = 0.0
    entities["export_power_limit"]["normalised_observation"] = 6400.0
    _observe_proof(backend, snapshot, entities, config)
    assert backend._paid_export_stage_samples == 0
    assert backend._paid_export_stage_failures == 1
    assert not backend._paid_export_live_proven


def test_reviewed_native_stage_uses_distinct_post_command_acquisitions():
    now = datetime(2026, 12, 4, 16, 1, tzinfo=UTC)
    native_stage = PRODUCTION["_paid_export_native_stage_sample"]
    values = {
        "battery_power_kw": 2.0,
        "grid_export_kw": 0.8,
        "grid_import_kw": 0.0,
        "house_load_kw": 1.1,
        "solar_power_kw": 0.0,
    }
    snapshot = SimpleNamespace(
        timestamp=now,
        stale_fields=(),
        native_poll_evidence={
            "source": "foxess_modbus_1.16.0_KH_133",
            "oldest_observation_age_seconds": 20.0,
            "completed_at": (now - timedelta(seconds=5)).isoformat(),
            "values": values,
        },
        **values,
    )
    kwargs = {
        "stage_applied_at": now - timedelta(seconds=30),
        "previous_sample_upper_at": None,
        "positive_is_discharge": True,
    }
    result = native_stage(snapshot, **kwargs)
    assert result == (
        now - timedelta(seconds=20),
        now - timedelta(seconds=5),
    )
    assert (
        native_stage(snapshot, **dict(kwargs, previous_sample_upper_at=result[1]))
        is None
    )
    assert (
        native_stage(
            snapshot, **dict(kwargs, stage_applied_at=now - timedelta(seconds=10))
        )
        is None
    )
    snapshot.native_poll_evidence["values"] = dict(values, grid_export_kw=0)
    assert native_stage(snapshot, **kwargs) is None


def test_historical_export_qualification_does_not_restore_authority():
    store = _MemoryStore(
        {
            "paid_export_proof_protocol": 3,
            "paid_export_last_qualification": {
                "verified_at": "2026-12-04T16:03:00+00:00",
                "historical_only": True,
            },
        }
    )
    backend = _backend(store)
    asyncio.run(SETUP(backend))
    assert backend._paid_export_last_qualification["historical_only"]
    assert not backend._paid_export_live_proven
    assert backend._paid_export_stage_samples == 0


def test_unchanged_ha_reports_can_qualify_with_two_separate_native_polls():
    now = datetime(2026, 12, 4, 16, 2, tzinfo=UTC)
    backend = _backend(_MemoryStore({}))
    backend._last_applied_action = "force_discharge"
    backend._paid_export_stage_applied_at = now - timedelta(seconds=30)
    values = {
        "battery_power_kw": 2.0,
        "grid_export_kw": 0.8,
        "grid_import_kw": 0.0,
        "house_load_kw": 1.2,
        "solar_power_kw": 0.0,
    }
    snapshot = SimpleNamespace(
        timestamp=now,
        stale_fields=(),
        source_age_seconds={"battery_power_kw": 15, "grid_export_kw": 15},
        native_poll_evidence={
            "source": "foxess_modbus_1.16.0_KH_133",
            "oldest_observation_age_seconds": 20.0,
            "completed_at": (now - timedelta(seconds=5)).isoformat(),
            "values": values,
        },
        **values,
    )
    entities = {
        key: {
            "status": "PASS",
            "entity_id": "test." + key,
            "unique_id": "KH7_" + key,
            "device_id": "test-device",
            "normalised_observation": value,
        }
        for key, value in (
            ("work_mode", "Force Discharge"),
            ("export_power_limit", 7000),
            ("min_soc_on_grid", 15),
            ("force_discharge_power", 2),
        )
    }
    config = SimpleNamespace(
        battery_power_positive_is_discharge=True, export_limit_kw=7.0
    )

    def observe():
        asyncio.run(
            OBSERVE(backend, snapshot=snapshot, entities=entities, config=config)
        )

    observe()
    assert backend._paid_export_stage_samples == 1
    assert backend._paid_export_sample_basis == "native_complete_poll"
    observe()
    assert backend._paid_export_stage_samples == 1
    snapshot.timestamp = now + timedelta(seconds=40)
    snapshot.source_age_seconds = {"battery_power_kw": 55, "grid_export_kw": 55}
    snapshot.native_poll_evidence["completed_at"] = (
        snapshot.timestamp - timedelta(seconds=5)
    ).isoformat()
    observe()
    assert backend._paid_export_stage_samples == 2
    assert backend._paid_export_live_proven
    saved = backend._store.value
    assert saved["paid_export_last_qualification"]["historical_only"]
    assert "paid_export_live_proven" not in saved
