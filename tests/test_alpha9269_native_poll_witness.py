"""Exact-version native poll evidence is distinct from raw HA timestamps."""

from datetime import UTC, datetime, timedelta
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
    now = datetime(2026, 11, 29, 10, tzinfo=UTC)
    snapshot = Snapshot(
        timestamp=now,
        battery_soc=86,
        battery_power_kw=-7.0,
        source_age_seconds={"battery_soc": 600.0, "battery_power_kw": 300.0},
        native_poll_evidence={
            "source": "foxess_modbus_1.16.0_KH_133",
            "oldest_observation_age_seconds": 12.0,
            "completed_at": (now - timedelta(seconds=5)).isoformat(),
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


def test_poll_witness_binds_exact_device_and_invalidates_after_reload(monkeypatch):
    module = _witness_module()
    base = datetime(2026, 11, 29, 10, tzinfo=UTC)
    clock = SimpleNamespace(now=lambda tz: base)
    monkeypatch.setattr(module, "datetime", clock)
    keys = module._NATIVE_KEYS
    entities = SimpleNamespace(
        **{key: "sensor." + native for key, native in keys.items()}
    )
    entries = {
        getattr(entities, key): SimpleNamespace(
            device_id="device",
            config_entry_id="entry",
            platform="foxess_modbus",
            unique_id="foxess_modbus_kh7_" + native,
        )
        for key, native in keys.items()
    }
    raw = {
        31016: 2000,
        31022: -7000,
        31024: 86,
        31027: 4,
        41011: 10,
        (39280, 39279): 0,
        (39282, 39281): 0,
        (39284, 39283): 0,
        (39286, 39285): 0,
        37002: 1,
        (39169, 39168): -9000,
    }
    states = {
        getattr(entities, key): SimpleNamespace(
            state=str(value),
            attributes={"unit_of_measurement": "%" if key == "battery_soc" else "kW"},
        )
        for key, value in {
            "house_load_kw": 2.0,
            "battery_power_kw": -7.0,
            "battery_soc": 86.0,
            "grid_import_kw": 9.0,
            "grid_export_kw": 0.0,
        }.items()
    }
    states[entities.solar_power_kw] = SimpleNamespace(
        state="0", attributes={"unit_of_measurement": "kW"}
    )
    controller_type = type(
        "ModbusController",
        (),
        {"__module__": "custom_components.foxess_modbus.modbus_controller"},
    )

    def controller():
        instance = controller_type()
        instance.inverter_details = {
            "inverter_base": "KH",
            "unique_id_prefix": "kh7",
        }
        instance._connection_type_profile = SimpleNamespace(
            register_type=SimpleNamespace(name="HOLDING"),
            _get_inv=lambda c: SimpleNamespace(name="KH_133"),
        )
        instance.is_connected = True
        instance._num_failed_poll_attempts = 0
        instance.listeners = set()
        instance.register_modbus_entity = instance.listeners.add
        instance.remove_modbus_entity = instance.listeners.discard
        instance.read = lambda address, signed: raw[
            tuple(address) if isinstance(address, list) else address
        ]
        return instance

    native = controller()
    hass = SimpleNamespace(
        data={"foxess_modbus": {"entry": {"controllers": [native]}}},
        states=SimpleNamespace(get=states.get),
    )
    entries["sensor.min_soc_on_grid"] = SimpleNamespace(
        device_id="device",
        config_entry_id="entry",
        platform="foxess_modbus",
        unique_id="foxess_modbus_kh7_min_soc_on_grid",
    )
    states["sensor.min_soc_on_grid"] = SimpleNamespace(
        state="10", attributes={"unit_of_measurement": "%"}
    )
    registry = SimpleNamespace(
        async_get=entries.get,
        async_get_entity_id=lambda domain, platform, unique_id: (
            "sensor.min_soc_on_grid"
            if (domain, platform, unique_id)
            == ("sensor", "foxess_modbus", "foxess_modbus_kh7_min_soc_on_grid")
            else None
        ),
    )
    witness = module.FoxESSNativePollWitness(hass, entities, "1.16.0")
    assert not witness.observe(base, registry)
    assert witness in native.listeners
    assert witness.addresses == []
    witness.update_callback(set(module._REQUIRED_REGISTERS))
    next_poll = base + timedelta(seconds=10)
    clock.now = lambda tz: next_poll
    witness.update_callback(
        set(module._REQUIRED_REGISTERS | module._PV_REGISTERS) | {41011}
    )
    proof = witness.observe(next_poll, registry)
    assert proof["oldest_observation_age_seconds"] == 10.0
    assert proof["values"]["battery_power_kw"] == -7.0
    assert proof["independent_min_soc_on_grid"] == {
        "entity_id": "sensor.min_soc_on_grid",
        "value": 10.0,
    }
    states["sensor.min_soc_on_grid"].state = "100"
    assert "independent_min_soc_on_grid" not in witness.observe(next_poll, registry)
    states["sensor.min_soc_on_grid"].state = "10"
    entries["sensor.min_soc_on_grid"].device_id = "other"
    assert "independent_min_soc_on_grid" not in witness.observe(next_poll, registry)
    entries["sensor.min_soc_on_grid"].device_id = "device"
    assert proof["values"]["solar_power_kw"] == 0.0
    states[entities.solar_power_kw].state = "0.1"
    assert "solar_power_kw" not in witness.observe(next_poll, registry)["values"]
    states[entities.solar_power_kw].state = "0"
    witness.update_callback({41011})
    assert "independent_min_soc_on_grid" not in witness.observe(next_poll, registry)
    assert witness.observe(next_poll, registry)["values"]["battery_power_kw"] == -7.0
    # Independent grid proof does not need an available battery BMS.
    raw[37002] = 2
    transitions = []
    witness.set_grid_state_callback(lambda: transitions.append(True))
    witness.update_callback(set(module._GRID_REGISTERS))
    clock.now = lambda tz: next_poll + timedelta(seconds=10)
    witness.update_callback(set(module._GRID_REGISTERS))
    grid_at = next_poll + timedelta(seconds=10)
    assert witness.observe_grid_state(grid_at, registry)["state_code"] == 4
    assert len(transitions) == 1
    raw[31027] = 3
    recovery_at = grid_at + timedelta(seconds=10)
    clock.now = lambda tz: recovery_at
    witness.update_callback(set(module._GRID_REGISTERS))
    assert len(transitions) == 2
    assert (
        witness.observe_grid_state(recovery_at, registry)["continuous_on_grid_since"]
        == recovery_at.isoformat()
    )
    native._num_failed_poll_attempts = 1
    assert not witness.observe_grid_state(recovery_at, registry)
    clock.now = lambda tz: recovery_at + timedelta(seconds=10)
    witness.update_callback(set(module._GRID_REGISTERS))
    native._num_failed_poll_attempts = 0
    failed_at = recovery_at + timedelta(seconds=10)
    assert not witness.observe_grid_state(failed_at, registry)
    assert not witness.observe(failed_at, registry)
    # A subsequent good battery cohort needs two new complete polls.
    raw[37002] = 1
    good_at = failed_at + timedelta(seconds=10)
    clock.now = lambda tz: good_at
    witness.update_callback(set(module._REQUIRED_REGISTERS))
    assert not witness.observe(good_at, registry)
    second_good = good_at + timedelta(seconds=10)
    clock.now = lambda tz: second_good
    witness.update_callback(set(module._REQUIRED_REGISTERS))
    assert witness.observe(second_good, registry)
    states[entities.battery_power_kw].state = "7"
    assert not witness.observe(second_good, registry)
    states[entities.battery_power_kw].state = "-7"
    expired = good_at + timedelta(seconds=61)
    assert not witness.observe(expired, registry)
    new = controller()
    hass.data["foxess_modbus"]["entry"]["controllers"] = [new]
    assert not witness.observe(expired, registry)
    assert witness not in native.listeners
    assert witness in new.listeners
    entries[entities.battery_power_kw].device_id = "another-device"
    assert not witness.observe(expired, registry)
    assert witness not in new.listeners
    unsupported = module.FoxESSNativePollWitness(hass, entities, "1.17.0")
    assert not unsupported.observe(expired, registry)
    assert not new.listeners


def test_optional_native_pv_requires_all_four_string_registers(monkeypatch):
    module = _witness_module()
    base = datetime(2026, 12, 4, tzinfo=UTC)
    clock = SimpleNamespace(now=lambda tz: base)
    monkeypatch.setattr(module, "datetime", clock)
    raw = {
        31016: 2000,
        31022: -7000,
        31024: 86,
        37002: 1,
        (39169, 39168): -9000,
        (39280, 39279): 1234,
        (39282, 39281): 567,
        (39284, 39283): -10,
        (39286, 39285): 0,
    }
    witness = module.FoxESSNativePollWitness(None, None, "1.16.0")
    witness._controller = SimpleNamespace(
        read=lambda address, signed: raw[
            tuple(address) if isinstance(address, list) else address
        ]
    )
    full = set(module._REQUIRED_REGISTERS | module._PV_REGISTERS)
    witness.update_callback(full)
    clock.now = lambda tz: base + timedelta(seconds=10)
    witness.update_callback(full)
    assert abs(witness._values["solar_power_kw"] - 1.8) < 0.000001
    clock.now = lambda tz: base + timedelta(seconds=20)
    witness.update_callback(full - {39285})
    assert "solar_power_kw" not in witness._values
    assert witness._values["grid_import_kw"] == 9.0
    clock.now = lambda tz: base + timedelta(seconds=30)
    raw[(39286, 39285)] = None
    witness.update_callback(full)
    assert "solar_power_kw" not in witness._values
    assert witness._values["battery_power_kw"] == -7.0
