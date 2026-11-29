"""Exact-version native poll evidence is distinct from raw HA timestamps."""

from datetime import UTC, datetime
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

from kems_core.cheap_grid_policy import (
    native_poll_observation,
    observed_battery_power,
    physical_source_age,
)
from kems_core.models import Snapshot


def _witness_module():
    path = (
        Path(__file__).parents[1]
        / "custom_components"
        / "kems"
        / "providers"
        / "foxess_poll_witness.py"
    )
    spec = spec_from_file_location("test_native_poll_witness", path)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_native_poll_evidence_is_separate_from_unchanged_state_report():
    snapshot = Snapshot(
        battery_soc=86,
        battery_power_kw=-7.0,
        source_age_seconds={"battery_soc": 600.0, "battery_power_kw": 300.0},
        native_poll_evidence={
            "source": "foxess_modbus_1.16.0_KH_133",
            "oldest_observation_age_seconds": 12.0,
            "values": {"battery_soc": 86.0, "battery_power_kw": -7.0},
        },
    )
    assert physical_source_age(snapshot, "battery_soc") == 12.0
    assert observed_battery_power(snapshot) == (-7.0, 12.0)
    assert snapshot.source_age_seconds["battery_soc"] == 600.0
    assert snapshot.source_age_seconds["battery_power_kw"] == 300.0
    snapshot.native_poll_evidence["oldest_observation_age_seconds"] = 61.0
    assert native_poll_observation(snapshot, "battery_soc") is None
    assert observed_battery_power(snapshot) is None
    snapshot.native_poll_evidence["oldest_observation_age_seconds"] = 12.0
    snapshot.native_poll_evidence["values"]["battery_power_kw"] = 7.0
    assert observed_battery_power(snapshot) is None


def test_native_witness_requires_complete_read_only_register_cohort(monkeypatch):
    module = _witness_module()
    from datetime import timedelta

    base = datetime(2026, 11, 29, 10, tzinfo=UTC)
    clock = SimpleNamespace(now=lambda tz: base)
    monkeypatch.setattr(module, "datetime", clock)
    reads = {
        31016: 2000,
        31022: -7000,
        31024: 86,
        37002: 1,
        (39169, 39168): -9000,
    }
    calls = []

    def read(address, *, signed):
        calls.append(address)
        return reads[tuple(address) if isinstance(address, list) else address]

    witness = module.FoxESSNativePollWitness(None, None, "1.16.0")
    witness._controller = SimpleNamespace(read=read)
    witness.update_callback({41000})
    assert not calls
    witness.update_callback(set(module._REQUIRED_REGISTERS))
    assert not witness._values
    clock.now = lambda tz: base + timedelta(seconds=10)
    witness.update_callback(set(module._REQUIRED_REGISTERS))
    assert witness._values["battery_power_kw"] == -7.0
    assert witness._values["grid_import_kw"] == 9.0
    assert witness._oldest_at == base
    assert witness._completed_at == base + timedelta(seconds=10)
    reads[37002] = 2
    witness.update_callback(set(module._REQUIRED_REGISTERS))
    assert not witness._values
    assert witness._previous_at is None
