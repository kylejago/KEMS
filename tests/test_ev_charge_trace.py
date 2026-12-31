"""Read-only, persisted EV transition trace contracts."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from kems_core import ControlConfig, Snapshot

KEMS = Path(__file__).parents[1] / "custom_components" / "kems"
NOW = datetime(2026, 9, 27, 20, 0, tzinfo=UTC)


def _load_trace_module():
    package = ModuleType("kems_ev_trace_test")
    package.__path__ = [str(KEMS)]
    fake_ha = ModuleType("homeassistant")
    fake_ha.__path__ = []
    fake_core = ModuleType("homeassistant.core")
    fake_core.HomeAssistant = type("HomeAssistant", (), {})
    fake_helpers = ModuleType("homeassistant.helpers")
    fake_helpers.__path__ = []
    fake_storage = ModuleType("homeassistant.helpers.storage")

    class FakeStore:
        saved = {}

        def __init__(self, _hass, _version, key):
            self.key = key

        async def async_load(self):
            return self.saved.get(self.key)

        async def async_save(self, value):
            self.saved[self.key] = value

    fake_storage.Store = FakeStore
    fake_const = ModuleType("kems_ev_trace_test.const")
    fake_const.DOMAIN = "kems"
    fake_const.STORAGE_NAMESPACE = "kems_test"
    import kems_core
    from kems_core import shared_bus_balance

    spec = importlib.util.spec_from_file_location(
        "kems_ev_trace_test.ev_charge_trace", KEMS / "ev_charge_trace.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    modules = {
        "kems_ev_trace_test": package,
        "kems_ev_trace_test.const": fake_const,
        "kems_ev_trace_test.kems_core": kems_core,
        "kems_ev_trace_test.kems_core.models": sys.modules["kems_core.models"],
        "kems_ev_trace_test.kems_core.shared_bus_balance": shared_bus_balance,
        "homeassistant": fake_ha,
        "homeassistant.core": fake_core,
        "homeassistant.helpers": fake_helpers,
        "homeassistant.helpers.storage": fake_storage,
    }
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module, FakeStore


def _snapshot(minutes=0, *, connected=False, charging=False, cheap=False):
    return Snapshot(
        timestamp=NOW + timedelta(minutes=minutes),
        ev_connected=connected,
        ev_charging=charging,
        ev_power_kw=6.7 if charging else 0.0,
        ev_power_age_seconds=8.0,
        house_load_kw=7.7 if charging else 1.0,
        solar_power_kw=0.0,
        battery_power_kw=1.0,
        battery_soc=60.0,
        grid_import_kw=6.7 if charging else 0.0,
        grid_export_kw=0.0,
        off_peak=cheap,
        source_age_seconds={"house_load_kw": 8.0},
        shared_bus_ev_audit={"status": "net_allocation_consistent"},
    )


def test_event_trace_preserves_ohme_foxess_and_actual_readback_provenance():
    module, _ = _load_trace_module()
    sample = module.build_ev_trace_sample(
        _snapshot(connected=True, charging=True, cheap=True),
        event="charge_start",
        foxess_control={"decision_action": "self_use", "commands_permitted": True},
        command_shadow={
            "entity_binding": {
                "status": "PASS",
                "entities": {
                    "work_mode": {
                        "normalised_observation": "Self Use",
                        "observation_source": "sensor_readback",
                        "status": "PASS",
                    }
                },
            }
        },
    )
    assert sample["ev_power_kw"] == 6.7
    assert sample["battery_soc"] == 60.0
    assert sample["cheap_period_confirmed"] is True
    assert sample["foxess_readback"]["work_mode"]["value"] == "Self Use"
    assert sample["foxess_readback"]["work_mode"]["source"] == "sensor_readback"
    assert sample["existing_live_control"]["decision_action"] == "self_use"
    assert sample["new_ev_routing_hardware_authorised"] is False


def test_plug_charge_stop_and_slot_edges_are_retained_across_restart():
    module, _ = _load_trace_module()
    recorder = module.EVChargeTraceRecorder(object(), "sample")

    async def exercise():
        await recorder.async_load()
        await recorder.async_record(_snapshot())
        await recorder.async_record(_snapshot(1))
        await recorder.async_record(_snapshot(2, connected=True))
        await recorder.async_record(_snapshot(3, connected=True, cheap=True))
        await recorder.async_record(
            _snapshot(4, connected=True, charging=True, cheap=True)
        )
        await recorder.async_record(
            _snapshot(5, connected=True, charging=True, cheap=True)
        )
        await recorder.async_record(_snapshot(6, connected=True, cheap=True))
        await recorder.async_record(_snapshot(7, connected=False, cheap=True))
        await recorder.async_save()
        recovered = module.EVChargeTraceRecorder(object(), "sample")
        await recovered.async_load()
        return recovered.state

    result = asyncio.run(exercise())
    events = [item["event"] for item in result["samples"]]
    assert "plugged" in events
    assert "cheap_slot_transition" in events
    assert "charge_start" in events
    assert "charge_stop" in events
    assert "unplugged" in events
    assert result["sample_count"] >= 7
    assert result["new_ev_routing_hardware_authorised"] is False


def test_cheap_ev_charge_trace_records_plan_and_flags_discharge_without_writes():
    module, _ = _load_trace_module()
    base = _snapshot(connected=True, charging=True, cheap=True)
    charging = replace(
        base, ev_power_kw=7.558, battery_power_kw=-4.7, grid_import_kw=13.5
    )
    plan = SimpleNamespace(
        desired_charge_power_kw=4.7,
        ev_grid_guard_status="ev_battery_hold_grid_charging",
        site_import_limit_kw=14.5,
        site_import_headroom_kw=1.0,
    )
    sample = module.build_ev_trace_sample(
        charging, event="charge_start", planned_control=plan
    )
    audit = sample["ev_cheap_charge_cap_audit"]
    assert audit["confirmed_cheap_ev_charging"] is True
    assert audit["desired_battery_charge_power_kw"] == 4.7
    assert audit["charge_cap_kw_when_ev_charging"] == 5.0
    assert audit["site_import_headroom_kw"] == 1.0
    assert audit["battery_discharging_during_ev_charge"] is False
    assert audit["cap_target_exceeded"] is False
    assert audit["reporting_only"] is True
    reversed_power = replace(charging, battery_power_kw=7.56)
    sample = module.build_ev_trace_sample(
        reversed_power, event="scan", planned_control=plan
    )
    assert (
        sample["ev_cheap_charge_cap_audit"]["battery_discharging_during_ev_charge"]
        is True
    )
    assert sample["new_ev_routing_hardware_authorised"] is False


def test_cheap_ev_charge_trace_summary_persists_violations_across_restart():
    module, _ = _load_trace_module()
    recorder = module.EVChargeTraceRecorder(object(), "charge-audit")
    plan = SimpleNamespace(
        desired_charge_power_kw=4.5,
        ev_grid_guard_status="ev_battery_hold_grid_charging",
        site_import_limit_kw=14.5,
        site_import_headroom_kw=0.9,
    )

    async def exercise():
        healthy = replace(
            _snapshot(connected=True, charging=True, cheap=True),
            battery_power_kw=-4.5,
        )
        await recorder.async_record(healthy, planned_control=plan)
        spike = replace(
            _snapshot(1, connected=True, charging=True, cheap=True),
            battery_power_kw=7.56,
        )
        await recorder.async_record(spike, planned_control=plan)
        await recorder.async_save()
        resumed = module.EVChargeTraceRecorder(object(), "charge-audit")
        await resumed.async_load()
        return resumed.state["ev_cheap_charge_cap_summary"]

    summary = asyncio.run(exercise())
    assert summary["confirmed_cheap_ev_samples"] == 2
    assert summary["unexpected_battery_discharge_samples"] == 1
    assert summary["charge_target_above_5kw_samples"] == 0
    assert summary["above_5kw_counter_is_informational"] is True
    assert summary["charge_cap_basis_counts"] == {"legacy_fixed": 2}
    assert summary["dynamic_above_5kw_within_cap_samples"] == 0
    assert summary["samples_missing_planned_target"] == 0
    assert summary["status"] == "unexpected_battery_discharge_observed"
    assert summary["independent_ev_isolation_proven"] is False


def test_unconfirmed_daytime_ohme_charging_never_claims_cheap_charge_cap():
    module, _ = _load_trace_module()
    sample = module.build_ev_trace_sample(
        _snapshot(connected=True, charging=True, cheap=False),
        event="charge_start",
        planned_control=SimpleNamespace(desired_charge_power_kw=7.0),
    )
    audit = sample["ev_cheap_charge_cap_audit"]
    assert audit["confirmed_cheap_ev_charging"] is False
    assert audit["charge_cap_kw_when_ev_charging"] is None
    assert audit["cap_target_exceeded"] is False
    assert sample["extra_slot_house_routing_candidate"]["status"] == (
        "hold_fallback_required"
    )


def test_trace_fails_safe_when_not_installed_or_ev_data_missing():
    module, _ = _load_trace_module()
    rec = module.EVChargeTraceRecorder(object(), "another")
    assert rec.wants_capture(_snapshot()) is False
    assert rec.wants_capture(_snapshot(connected=True)) is True
    assert rec.wants_capture(_snapshot(charging=True)) is True
    source = (KEMS / "ev_charge_trace.py").read_text(encoding="utf-8")
    assert "number.set_value" not in source
    assert "select.select_option" not in source
    assert "async_call(" not in source
    coordinator = (KEMS / "coordinator.py").read_text(encoding="utf-8")
    assert "await self._ev_charge_trace.async_record(" in coordinator
    assert "await self._ev_charge_trace.async_load()" in coordinator
    assert "await self._ev_charge_trace.async_save()" in coordinator
    diagnostics = (KEMS / "diagnostics.py").read_text(encoding="utf-8")
    assert "ev_trace = dict(coordinator.ev_charge_trace_state)" in diagnostics
    assert 'ev_trace["samples"] = ev_trace_samples[-64:]' in diagnostics
    assert '"ev_charge_trace": ev_trace' in diagnostics


def test_cheap_charge_exception_survives_regular_trace_rollover_and_restart():
    module, _ = _load_trace_module()
    module.MAX_RECORDS = 3
    recorder = module.EVChargeTraceRecorder(object(), "exception_rollover")

    async def exercise():
        await recorder.async_record(
            _snapshot(connected=True, charging=True, cheap=True)
        )
        for minute in range(1, 6):
            await recorder.async_record(
                replace(
                    _snapshot(minute, connected=True, charging=True, cheap=True),
                    battery_power_kw=-4.0,
                )
            )
        await recorder.async_save()
        recovered = module.EVChargeTraceRecorder(object(), "exception_rollover")
        await recovered.async_load()
        return recovered.state

    state = asyncio.run(exercise())
    assert len(state["samples"]) == 3
    assert len(state["exception_samples"]) == 1
    exception = state["exception_samples"][0]
    assert exception["timestamp"] == NOW.isoformat()
    assert exception["battery_power_kw"] == 1.0
    assert state["new_ev_routing_hardware_authorised"] is False


def test_outside_cheap_grid_shortfall_is_retained_without_tariff_authority():
    module, _ = _load_trace_module()
    recorder = module.EVChargeTraceRecorder(object(), "extra_slot_risk")

    async def exercise():
        await recorder.async_record(
            replace(
                _snapshot(connected=True, charging=True),
                battery_power_kw=7.6,
                grid_import_kw=3.0,
            )
        )
        recovered = module.EVChargeTraceRecorder(object(), "extra_slot_risk")
        await recovered.async_load()
        return recovered.state

    state = asyncio.run(exercise())
    assert state["outside_cheap_ev_risk_samples_retained"] == 1
    sample = state["exception_samples"][0]
    assert sample["outside_cheap_ev_startup_risk"] is True
    assert sample["cheap_period_confirmed"] is False
    assert sample["new_ev_routing_hardware_authorised"] is False


def test_discharge_context_distinguishes_post_sample_command_readback():
    module, _ = _load_trace_module()
    row = {
        "timestamp": NOW.isoformat(),
        "ev_cheap_charge_cap_audit": {"battery_discharging_during_ev_charge": True},
        "existing_live_control": {
            "decision_action": "force_charge",
            "last_write_at": (NOW + timedelta(seconds=4)).isoformat(),
        },
        "foxess_readback": {"work_mode": {"value": "Force Charge"}},
    }
    audit = module._discharge_exception_context([row, {}])
    assert audit["samples"] == 1
    assert audit["command_written_after_physical_sample"] == 1
    assert audit["control_action_counts"] == {"force_charge": 1}
    assert audit["persistent_discharge_proven"] is False
    assert audit["hardware_write_authorised"] is False


def test_extra_slot_cost_estimates_only_qualified_adjacent_samples():
    module, _ = _load_trace_module()
    policy = {"estimated_ev_only_discount_candidate": True}
    ages = {
        field: 8.0
        for field in (
            "grid_import_kw",
            "grid_export_kw",
            "battery_power_kw",
            "solar_power_kw",
        )
    }
    snap = replace(
        _snapshot(connected=True, charging=True),
        battery_power_kw=-0.03,
        current_import_rate=35.88,
        next_import_rate=6.6,
        intelligent_slot_evidence={"effective_fallback_offpeak_rate_pence": 6.6},
        source_age_seconds=ages,
        tariff_source_age_seconds={
            "current_import_rate": 8,
            "next_import_rate": 8,
            "off_peak": 8,
        },
    )
    a = module.build_ev_trace_sample(
        snap, event="charge_start", extra_slot_policy=policy
    )
    b = module.build_ev_trace_sample(
        replace(snap, timestamp=NOW + timedelta(seconds=60)),
        event="scan",
        extra_slot_policy=policy,
    )
    result = module.summarise_extra_slot_cost([a, b])
    assert result["qualified_sample_interval_seconds"] == 60
    assert result["estimated_candidate_ev_kwh"] == 0.111667
    assert result["estimated_discount_pence"] == 3.2696
    assert result["supplier_discount_confirmed"] is False
    assert result["roi_or_ledger_write_authorised"] is False
    assert (
        module.extra_slot_cost_sample(snap, policy, reward_event_active=True)["status"]
        == "other_event_or_tariff"
    )
    assert (
        module.extra_slot_cost_sample(replace(snap, battery_power_kw=7.0), policy)[
            "status"
        ]
        == "ambiguous_grid_allocation"
    )
    assert (
        module.extra_slot_cost_sample(replace(snap, source_age_seconds={}), policy)[
            "status"
        ]
        == "stale_power"
    )
    assert module.extra_slot_cost_sample(snap, None)["status"] == "not_qualified"
    repeated = module.build_ev_trace_sample(
        replace(
            snap,
            timestamp=NOW + timedelta(seconds=60),
            ev_power_age_seconds=68.0,
        ),
        event="scan",
        extra_slot_policy=policy,
    )
    assert (
        module.summarise_extra_slot_cost([a, repeated])["estimated_candidate_ev_kwh"]
        == 0
    )
    assert (
        module.extra_slot_cost_sample(
            replace(snap, battery_power_kw=-7.0), policy, positive_is_discharge=False
        )["status"]
        == "ambiguous_grid_allocation"
    )
    assert (
        module.extra_slot_cost_sample(replace(snap, ev_power_age_seconds=91.0), policy)[
            "status"
        ]
        == "stale_ev_power"
    )
    b["timestamp"] = (NOW + timedelta(minutes=2)).isoformat()
    assert module.summarise_extra_slot_cost([a, b])["estimated_candidate_ev_kwh"] == 0


def test_ev_cost_evidence_persists_and_never_bridges_restart():
    module, _ = _load_trace_module()
    policy = {"estimated_ev_only_discount_candidate": True}
    now = datetime.now(UTC).replace(minute=1, second=0, microsecond=0) - timedelta(
        hours=1
    )
    snap = replace(
        _snapshot(connected=True, charging=True),
        timestamp=now,
        battery_power_kw=0.0,
        current_import_rate=35.88,
        next_import_rate=6.6,
        intelligent_slot_evidence={"effective_fallback_offpeak_rate_pence": 6.6},
        source_age_seconds={
            field: 8.0
            for field in (
                "grid_import_kw",
                "grid_export_kw",
                "battery_power_kw",
                "solar_power_kw",
            )
        },
        tariff_source_age_seconds={
            "current_import_rate": 8,
            "next_import_rate": 8,
            "off_peak": 8,
        },
    )

    async def exercise():
        recorder = module.EVChargeTraceRecorder(object(), "cost_evidence")
        await recorder.async_record(snap, extra_slot_policy=policy)
        await recorder.async_record(
            replace(snap, timestamp=now + timedelta(seconds=30)),
            extra_slot_policy=policy,
        )
        await recorder.async_save()
        before = recorder.state["extra_slot_cost_evidence"]
        assert before["qualified_sample_interval_seconds"] == 30
        assert before["retained_half_hours"] == 1

        recovered = module.EVChargeTraceRecorder(object(), "cost_evidence")
        await recovered.async_load()
        assert (
            recovered.state["extra_slot_cost_evidence"][
                "qualified_sample_interval_seconds"
            ]
            == 30
        )
        await recovered.async_record(
            replace(snap, timestamp=now + timedelta(seconds=60)),
            extra_slot_policy=policy,
        )
        assert (
            recovered.state["extra_slot_cost_evidence"][
                "qualified_sample_interval_seconds"
            ]
            == 30
        )
        await recovered.async_record(
            replace(snap, timestamp=now + timedelta(seconds=90)),
            extra_slot_policy=policy,
        )
        assert (
            recovered.state["extra_slot_cost_evidence"][
                "qualified_sample_interval_seconds"
            ]
            == 60
        )
        # Repeated/reordered observations cannot accrue the same seconds.
        await recovered.async_record(
            replace(snap, timestamp=now + timedelta(seconds=60)),
            extra_slot_policy=policy,
        )
        await recovered.async_record(
            replace(snap, timestamp=now + timedelta(seconds=90)),
            extra_slot_policy=policy,
        )
        assert (
            recovered.state["extra_slot_cost_evidence"][
                "qualified_sample_interval_seconds"
            ]
            == 60
        )

    asyncio.run(exercise())


def test_qualified_dynamic_charging_trace_does_not_flag_legacy_cap():
    module, _ = _load_trace_module()
    snapshot = replace(
        _snapshot(connected=True, charging=True, cheap=True),
        ev_load_in_house_load=True,
        ev_power_kw=7.6,
        house_load_kw=9.1,
        battery_power_kw=-7.0,
        grid_import_kw=16.1,
        source_age_seconds={
            "house_load_kw": 8.0,
            "grid_import_kw": 8.0,
            "battery_power_kw": 8.0,
        },
    )
    config = ControlConfig(
        site_import_limit_kw=18.4,
        approved_dynamic_site_import_limit_kw=18.4,
        approved_ev_max_charge_kw=7.6,
    )
    plan = SimpleNamespace(desired_charge_power_kw=7.0, site_import_limit_kw=18.4)
    sample = module.build_ev_trace_sample(
        snapshot, event="scan", planned_control=plan, control_config=config
    )
    audit = sample["ev_cheap_charge_cap_audit"]
    assert audit["charge_cap_kw_when_ev_charging"] == 7.0
    assert audit["charge_cap_basis"] == "dynamic_physical_upper_bound"
    assert not audit["cap_target_exceeded"]
    stale = module.build_ev_trace_sample(
        replace(snapshot, ev_power_age_seconds=31.0),
        event="scan",
        planned_control=plan,
        control_config=config,
    )["ev_cheap_charge_cap_audit"]
    assert stale["charge_cap_basis"] == "dynamic_unverified"
    assert stale["cap_target_exceeded"]


def test_dynamic_cap_summary_distinguishes_permitted_targets_from_violations():
    module, _ = _load_trace_module()
    recorder = module.EVChargeTraceRecorder(object(), "dynamic-cap-summary")
    base = {
        "confirmed_cheap_ev_charging": True,
        "desired_battery_charge_power_kw": 7.0,
        "battery_discharging_during_ev_charge": False,
    }
    recorder._records = [
        {
            "ev_cheap_charge_cap_audit": {
                **base,
                "charge_cap_basis": basis,
                "cap_target_exceeded": exceeded,
            }
        }
        for basis, exceeded in (
            ("dynamic_physical_upper_bound", False),
            ("dynamic_physical_upper_bound", True),
            ("dynamic_unverified", True),
            ("legacy_fixed", True),
        )
    ]
    summary = recorder.state["ev_cheap_charge_cap_summary"]
    assert summary["charge_target_above_5kw_samples"] == 4
    assert summary["above_5kw_counter_is_informational"] is True
    assert summary["dynamic_above_5kw_within_cap_samples"] == 1
    assert summary["charge_target_above_applicable_cap_samples"] == 3
    assert summary["charge_cap_basis_counts"] == {
        "dynamic_physical_upper_bound": 2,
        "dynamic_unverified": 1,
        "legacy_fixed": 1,
    }


def test_diagnostic_retains_outside_cheap_transitions_after_recent_tail_rolls():
    module, _ = _load_trace_module()
    rows = []
    for i in range(100):
        rows.append(
            {
                "timestamp": (NOW + timedelta(minutes=i)).isoformat(),
                "ev_charging": 2 <= i <= 20,
                "cheap_period_confirmed": i <= 4,
                "saving_session_active": False,
                "battery_power_kw": 0.0,
            }
        )
    report = module.outside_cheap_ev_diagnostic_evidence(rows)
    assert report["active_samples"] == 16
    assert report["active_samples_omitted"] == 0
    assert report["recent_active_samples"] == rows[5:21]
    assert report["recent_boundary_pairs"] == [
        {"before": rows[4], "after": rows[5]},
        {"before": rows[20], "after": rows[21]},
    ]
    assert report["continuous_session_proven"] is False
    assert report["supplier_discount_confirmed"] is False
    assert report["independent_ev_isolation_proven"] is False
    assert report["hardware_write_authorised"] is False
    assert len(rows) == 100


def test_diagnostic_outside_cheap_evidence_is_bounded_and_excludes_power_down():
    module, _ = _load_trace_module()
    rows = [
        {
            "ev_charging": i % 2 == 1,
            "cheap_period_confirmed": False,
            "saving_session_active": i == 1,
            "timestamp": (NOW + timedelta(minutes=i)).isoformat(),
        }
        for i in range(80)
    ]
    report = module.outside_cheap_ev_diagnostic_evidence(rows)
    assert report["active_samples"] == 39
    assert len(report["recent_active_samples"]) == 16
    assert report["active_samples_omitted"] == 23
    assert len(report["recent_boundary_pairs"]) == 8
    assert report["observed_boundary_pairs"] == 77
    assert report["boundary_pairs_omitted"] == 69


def test_static_zero_cost_requires_fresh_balanced_provider_cohort():
    module, _ = _load_trace_module()
    policy = {"estimated_ev_only_discount_candidate": True}
    snap = replace(
        _snapshot(connected=True, charging=True),
        ev_load_in_house_load=True,
        ev_power_kw=3.025,
        house_load_kw=3.789,
        grid_import_kw=3.829,
        battery_power_kw=-0.046,
        current_import_rate=35.8828,
        next_import_rate=6.6,
        intelligent_slot_evidence={"effective_fallback_offpeak_rate_pence": 6.6},
        source_data_age_seconds=6.8,
        source_age_seconds={
            "house_load_kw": 6.8,
            "grid_import_kw": 6.8,
            "battery_power_kw": 6.8,
            "solar_power_kw": 23227.6,
            "grid_export_kw": 557.2,
        },
        tariff_source_age_seconds={
            "current_import_rate": 1.1,
            "next_import_rate": 1.1,
            "off_peak": 1.1,
        },
    )
    assert module.extra_slot_cost_sample(snap, policy)["status"] == "candidate"
    for bad in (
        replace(snap, source_data_age_seconds=121),
        replace(snap, stale_fields=("solar_power_kw",)),
        replace(snap, house_load_kw=0.9),
        replace(snap, ev_load_in_house_load=None),
        replace(snap, solar_power_kw=0.05),
        replace(snap, battery_power_kw=1.0),
    ):
        assert module.extra_slot_cost_sample(bad, policy)["status"] != "candidate"
    a = module.build_ev_trace_sample(snap, event="scan", extra_slot_policy=policy)
    later = replace(snap, timestamp=snap.timestamp + timedelta(seconds=60))
    b = module.build_ev_trace_sample(later, event="scan", extra_slot_policy=policy)
    for row in (a, b):
        row["extra_slot_cost_sample"] = {"status": "stale_power"}
    buckets = {}
    kwargs = {"now": later.timestamp, "config": ControlConfig()}
    assert (
        module.recover_stale_zero_cost_buckets(buckets, [a, b], [snap, later], **kwargs)
        == 1
    )
    assert (
        module.recover_stale_zero_cost_buckets(buckets, [a, b], [snap, later], **kwargs)
        == 0
    )
    assert module.recover_stale_zero_cost_buckets({}, [a, b], [], **kwargs) == 0


def test_independent_overnight_audit_retains_unplugged_samples_across_restart():
    module, _ = _load_trace_module()
    recorder = module.EVChargeTraceRecorder(object(), "overnight-unplugged")
    plan = SimpleNamespace(
        desired_charge_power_kw=7.0,
        next_action="Regular overnight: requested_or_hardware_ceiling",
    )

    async def exercise():
        await recorder.async_load()
        for minute in range(4):
            sample = replace(
                _snapshot(minute, cheap=True),
                battery_power_kw=-6.5,
                source_age_seconds={"battery_power_kw": 3.0},
            )
            await recorder.async_record(sample, planned_control=plan)
        await recorder.async_save()
        recovered = module.EVChargeTraceRecorder(object(), "overnight-unplugged")
        await recovered.async_load()
        return recovered.state

    result = asyncio.run(exercise())
    assert result["sample_count"] == 0
    assert result["overnight_independent_sample_count"] == 4
    row = result["regular_overnight_charge_summary"]["half_hours"][0]
    assert row["target_samples"] == 4
    assert row["mean_target_kw"] == 7.0
    assert row["fresh_delivery_samples"] == 4
    assert row["mean_observed_charge_kw"] == 6.5
    assert row["ev_charging_samples"] == 0


def test_overnight_exit_audit_retains_unplugged_physical_observations():
    module, _ = _load_trace_module()
    recorder = module.EVChargeTraceRecorder(object(), "overnight-exit")
    plan = SimpleNamespace(desired_charge_power_kw=0.0)

    async def exercise():
        await recorder.async_load()
        await recorder.async_record(_snapshot(0, cheap=True))
        for minute, charge in ((1, -6.5), (2, 0.0), (91, -6.5)):
            sample = replace(
                _snapshot(minute, cheap=False),
                battery_power_kw=charge,
                source_age_seconds={"battery_power_kw": 3.0},
            )
            await recorder.async_record(sample, planned_control=plan)
        await recorder.async_save()
        recovered = module.EVChargeTraceRecorder(object(), "overnight-exit")
        await recovered.async_load()
        return recovered.state

    state = asyncio.run(exercise())
    assert state["sample_count"] == 0
    rows = state["regular_overnight_charge_summary"]["post_window_samples"]
    assert len(rows) == 2
    assert (
        rows[0]["ev_cheap_charge_cap_audit"]["fresh_observed_battery_charge_kw"] == 6.5
    )
    assert (
        rows[1]["ev_cheap_charge_cap_audit"]["fresh_observed_battery_charge_kw"] == 0.0
    )


def test_extra_slot_evidence_separates_release_and_source_from_regular_summary():
    module, _ = _load_trace_module()
    regular = _snapshot(connected=True, charging=True, cheap=True)
    extra = replace(
        regular,
        intelligent_slot_confirmation="qualified_sampled_whole_home_cheap",
        intelligent_slot_evidence={
            "whole_home_extra_source": "octopus_intelligent_tariff"
        },
    )
    plan = SimpleNamespace(
        desired_min_soc_percent=100.0,
        desired_total_discharge_power_kw=0.0,
        desired_grid_export_allowed=False,
        desired_charge_power_kw=7.0,
    )
    old = module.build_ev_trace_sample(extra, event="scan")
    sample = module.build_ev_trace_sample(
        extra,
        event="scan",
        planned_control=plan,
        foxess_control={"observed_min_soc_on_grid": 100.0},
        manifest_version_at_setup="test-release",
    )
    fallback = {**sample, "whole_home_extra_source": "kems_ohme_plan_fallback"}
    standard = module.build_ev_trace_sample(
        regular, event="scan", manifest_version_at_setup="test-release"
    )
    legacy = {
        "timestamp": standard["timestamp"],
        "off_peak": True,
        "cheap_period_confirmed": True,
    }
    audit = module._extra_slot_qualification_summary(
        [old, sample, fallback, standard, legacy]
    )
    assert len(audit["groups"]) == 3
    assert sum(row["hold_intent_samples"] for row in audit["groups"]) == 2
    assert (
        sum(row["backend_observed_100_percent_samples"] for row in audit["groups"]) == 2
    )
    assert audit["continuous_grid_supply_verified"] is False
    assert audit["hardware_write_authorised"] is False
    summary = module._overnight_charge_summary(
        [old, sample, fallback, standard, legacy]
    )
    assert summary["half_hours"][0]["samples"] == 2
    assert summary["half_hours"][0]["legacy_unspecified_samples"] == 1


def test_extra_slot_does_not_extend_regular_exit_capture_after_restart():
    module, _ = _load_trace_module()
    recorder = module.EVChargeTraceRecorder(object(), "separate-extra-exit")

    async def exercise():
        await recorder.async_load()
        await recorder.async_record(_snapshot(0, cheap=True))
        await recorder.async_record(_snapshot(1, cheap=False))
        extra = replace(
            _snapshot(100, connected=True, charging=True, cheap=True),
            intelligent_slot_confirmation="qualified_sampled_whole_home_cheap",
        )
        await recorder.async_record(extra)
        await recorder.async_save()
        recovered = module.EVChargeTraceRecorder(object(), "separate-extra-exit")
        await recovered.async_load()
        await recovered.async_record(_snapshot(101, cheap=False))
        return recovered.state

    state = asyncio.run(exercise())
    assert state["overnight_independent_sample_count"] == 3
    assert len(state["regular_overnight_charge_summary"]["post_window_samples"]) == 1
    assert state["extra_slot_physical_qualification"]["groups"][0]["samples"] == 1


def test_regular_summary_preserves_connection_and_excludes_reward_overlap():
    module, _ = _load_trace_module()
    recorder = module.EVChargeTraceRecorder(object(), "connection-scope")

    async def exercise():
        await recorder.async_load()
        await recorder.async_record(_snapshot(0, cheap=True))
        await recorder.async_record(_snapshot(1, connected=True, cheap=True))
        await recorder.async_record(
            _snapshot(2, connected=True, charging=True, cheap=True)
        )
        await recorder.async_record(_snapshot(3, cheap=True), reward_event_active=True)
        await recorder.async_save()
        recovered = module.EVChargeTraceRecorder(object(), "connection-scope")
        await recovered.async_load()
        return recovered.state

    state = asyncio.run(exercise())
    row = state["regular_overnight_charge_summary"]["half_hours"][0]
    assert row["samples"] == 3
    assert row["ev_connection_scope_counts"] == {
        "disconnected_idle": 1,
        "connected_idle": 1,
        "connected_charging": 1,
    }
    assert state["overnight_independent_sample_count"] == 3


def test_legacy_unknown_or_reward_rows_cannot_rearm_regular_exit():
    module, _ = _load_trace_module()
    at = NOW.isoformat()
    for row in (
        {"timestamp": at, "off_peak": True, "cheap_period_confirmed": True},
        {
            "timestamp": at,
            "off_peak": True,
            "cheap_period_confirmed": True,
            "cheap_trace_scope": "regular",
            "reward_event_active": True,
        },
    ):
        assert module._regular_capture_anchor([row], NOW) is None
        assert module._ev_connection_scope(row) == "unknown_or_conflicting"


def test_ev_exit_uses_fresh_power_only_after_measured_deadline():
    trace, _ = _load_trace_module()
    rows = [
        dict(
            timestamp=(NOW - timedelta(seconds=25)).isoformat(),
            capture_scope="regular",
            cheap_trace_scope="regular",
            cheap_period_confirmed=True,
            off_peak=True,
            offpeak_end=NOW.isoformat(),
        )
    ]

    def exit_sample(seconds, age, power):
        rows.append(
            dict(
                timestamp=(NOW + timedelta(seconds=seconds)).isoformat(),
                capture_scope="regular_exit",
                cheap_period_confirmed=False,
                ev_power_age_seconds=age,
                ev_power_kw=power,
            )
        )
        return trace._regular_exit_evidence(rows)

    assert exit_sample(1, 10, 3.038)["status"] == "awaiting_fresh_exit"
    assert exit_sample(27, 5, 1.438)["last_active_seconds"] == 22
    assert exit_sample(81, 5, 0)["status"] == "tail_ended"
    rows.pop()
    assert exit_sample(125, 4, 1)["status"] == "extended_activity"
    rows[0].pop("offpeak_end")
    assert exit_sample(130, 1, 0)["status"] == "no_verified_boundary"
