"""Passive, exact-version KH_133 native Modbus poll evidence.

Reviewed against nathanmarlor/foxess_modbus v1.16.0:
ModbusController._refresh publishes all successfully read addresses only after
a complete poll. update_callback also receives writes, so require the complete
read-only telemetry set, not a generic callback or connection status. Two
consecutive successful callbacks bound the acquisition window. No new register
subscription, network read, integration monkeypatch or hardware write.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from math import isfinite
from typing import Any

_VERSION = "1.16.0"
_SOURCE = "foxess_modbus_1.16.0_KH_133"
_REQUIRED_REGISTERS = frozenset({31016, 31022, 31024, 37002, 39168, 39169})
# Independent read-only cohort; battery/BMS availability is not required.
_GRID_REGISTERS = frozenset({31016, 31027, 39168, 39169})
# v1.16.0 KH_133 pv_power_now sums four signed 32-bit PV string
# sensors, individually scaled, rounded and clamped at zero.
_PV_WORDS = ((39280, 39279), (39282, 39281), (39284, 39283), (39286, 39285))
_PV_REGISTERS = frozenset(word for pair in _PV_WORDS for word in pair)
_NATIVE_KEYS = {
    "house_load_kw": "load_power",
    "battery_power_kw": "invbatpower",
    "battery_soc": "battery_soc",
    "grid_import_kw": "grid_consumption",
    "grid_export_kw": "feed_in",
    "solar_power_kw": "pv_power_now",
}


class FoxESSNativePollWitness:
    """Observe reviewed native callbacks; unsupported versions fail closed."""

    addresses: list[int] = []

    def __init__(self, hass: Any, entities: Any, version: str | None) -> None:
        self._hass = hass
        self._entities = entities
        self._version = version
        self._controller: Any = None
        self._device_id: str | None = None
        self._entry_id: str | None = None
        self._previous_at: datetime | None = None
        self._oldest_at: datetime | None = None
        self._completed_at: datetime | None = None
        self._values: dict[str, float] = {}
        self._floor_value: float | None = None
        self._grid_previous_at: datetime | None = None
        self._grid_oldest_at: datetime | None = None
        self._grid_completed_at: datetime | None = None
        self._grid_state_code: int | None = None
        self._grid_last_code: int | None = None
        self._grid_on_grid_since: datetime | None = None
        self._grid_state_changed: Callable[[], Any] | None = None

    def set_grid_state_callback(self, callback: Callable[[], Any]) -> None:
        self._grid_state_changed = callback

    def _notify_grid_state_changed(self) -> None:
        if self._grid_state_changed is not None:
            with suppress(Exception):
                self._grid_state_changed()

    def _clear_grid(self) -> None:
        self._grid_previous_at = None
        self._grid_oldest_at = None
        self._grid_completed_at = None
        self._grid_state_code = None
        self._grid_last_code = None
        self._grid_on_grid_since = None

    def _clear(self) -> None:
        self._previous_at = None
        self._oldest_at = None
        self._completed_at = None
        self._values = {}
        self._floor_value = None

    def close(self) -> None:
        controller, self._controller = self._controller, None
        self._clear()
        self._clear_grid()
        self._device_id = None
        self._entry_id = None
        if controller is not None:
            # External integration may already have unloaded.
            with suppress(Exception):
                controller.remove_modbus_entity(self)

    def _binding(self, registry: Any) -> tuple[Any, str, str] | None:
        if self._version != _VERSION:
            return None
        entries = {
            key: registry.async_get(getattr(self._entities, key, "") or "")
            for key in _NATIVE_KEYS
        }
        origin = entries["battery_power_kw"]
        device = getattr(origin, "device_id", None)
        entry_id = getattr(origin, "config_entry_id", None)
        if (
            not device
            or not entry_id
            or not all(
                getattr(item, "platform", None) == "foxess_modbus"
                and getattr(item, "device_id", None) == device
                and getattr(item, "config_entry_id", None) == entry_id
                for item in entries.values()
            )
        ):
            return None
        data = self._hass.data.get("foxess_modbus", {}).get(entry_id, {})
        candidates = []
        for controller in data.get("controllers", []):
            if (
                type(controller).__module__
                != "custom_components.foxess_modbus.modbus_controller"
            ):
                continue
            details = controller.inverter_details
            if details.get("inverter_base") != "KH":
                continue
            profile = controller._connection_type_profile
            if (
                profile.register_type.name != "HOLDING"
                or profile._get_inv(controller).name != "KH_133"
            ):
                continue
            prefix = details.get("unique_id_prefix")
            if not isinstance(prefix, str):
                continue
            unique_prefix = "foxess_modbus_" + (prefix + "_" if prefix else "")
            if all(
                getattr(entries[key], "unique_id", None) == unique_prefix + native
                for key, native in _NATIVE_KEYS.items()
            ):
                candidates.append(controller)
        if len(candidates) != 1:
            return None
        return candidates[0], device, entry_id

    def _bind(self, registry: Any) -> bool:
        try:
            binding = self._binding(registry)
            if binding is None:
                self.close()
                return False
            controller, device, entry_id = binding
            if (
                self._controller is controller
                and self._device_id == device
                and self._entry_id == entry_id
            ):
                return True
            self.close()
            self._controller = controller
            self._device_id = device
            self._entry_id = entry_id
            controller.register_modbus_entity(self)
            return True
        except Exception:
            self.close()
            return False

    def is_connected_changed_callback(self) -> None:
        had_grid_proof = self._grid_state_code is not None
        self._clear()
        self._clear_grid()
        if had_grid_proof:
            self._notify_grid_state_changed()

    def _observe_grid_callback(self, changed_addresses: set[int]) -> None:
        try:
            if self._controller is None or not changed_addresses >= _GRID_REGISTERS:
                return
            code = self._controller.read(31027, signed=False)
            if code not in range(7):
                self._clear_grid()
                return
            now = datetime.now(UTC)
            previous = self._grid_previous_at
            old_proof = self._grid_state_code
            consecutive = bool(
                previous is not None
                and 0 < (now - previous).total_seconds() <= 30
                and self._controller._num_failed_poll_attempts == 0
            )
            if code != 3:
                self._grid_on_grid_since = None
            elif not consecutive or self._grid_last_code != 3:
                self._grid_on_grid_since = now
            self._grid_last_code = code
            self._grid_previous_at = now
            self._grid_oldest_at = None
            self._grid_completed_at = None
            self._grid_state_code = None
            if consecutive:
                self._grid_oldest_at = previous
                self._grid_completed_at = now
                self._grid_state_code = code
            if old_proof != self._grid_state_code:
                self._notify_grid_state_changed()
        except Exception:
            self._clear_grid()

    def observe_grid_state(self, now: datetime, registry: Any) -> dict[str, Any]:
        """Bound the native enum register separately from battery telemetry."""
        if not self._bind(registry):
            return {}
        try:
            if (
                self._grid_oldest_at is None
                or self._grid_completed_at is None
                or self._grid_state_code is None
                or not self._controller.is_connected
                or self._controller._num_failed_poll_attempts != 0
            ):
                return {}
            age = (now - self._grid_oldest_at).total_seconds()
            if not 0 <= age <= 60 or now < self._grid_completed_at:
                return {}
            return {
                "source": "foxess_modbus_1.16.0_KH_133_inverter_state",
                "state_code": self._grid_state_code,
                "continuous_on_grid_since": (
                    self._grid_on_grid_since.isoformat()
                    if self._grid_on_grid_since is not None
                    else None
                ),
                "completed_at": self._grid_completed_at.isoformat(),
                "oldest_observation_age_seconds": round(age, 3),
            }
        except Exception:
            return {}

    def update_callback(self, changed_addresses: set[int]) -> None:
        """Never let an optional witness interfere with upstream polling."""
        self._observe_grid_callback(changed_addresses)
        try:
            # Upstream resets this counter after notifying listeners of the
            # first successful poll. Never reuse an earlier battery proof.
            if self._controller is not None and getattr(
                self._controller, "_num_failed_poll_attempts", 0
            ):
                self._clear()
            if self._controller is None or not changed_addresses >= _REQUIRED_REGISTERS:
                # A standalone register update can be a write, not a poll.
                # Invalidate earlier floor proof immediately, even for a
                # command originating outside KEMS.
                if 41011 in changed_addresses:
                    self._floor_value = None
                return
            read = self._controller.read
            soc = read(31024, signed=False)
            bms = read(37002, signed=False)
            house = read(31016, signed=True)
            battery = read(31022, signed=True)
            grid = read([39169, 39168], signed=True)
            if (
                bms != 1
                or soc is None
                or not 0 <= soc <= 100
                or house is None
                or not 0 <= house <= 100000
                or battery is None
                or abs(battery) > 100000
                or grid is None
                or abs(grid) > 100000
            ):
                self._clear()
                return
            now = datetime.now(UTC)
            previous = self._previous_at
            self._previous_at = now
            self._oldest_at = None
            self._completed_at = None
            self._values = {}
            self._floor_value = None
            # Read acquisition is sequential, not atomic. A previous full
            # callback bounds the oldest possible read of this next poll.
            if previous is None or not 0 < (now - previous).total_seconds() <= 30:
                return
            self._oldest_at = previous
            self._completed_at = now
            self._values = {
                "house_load_kw": house / 1000.0,
                "battery_power_kw": battery / 1000.0,
                "battery_soc": float(soc),
                "grid_import_kw": max(-grid, 0) / 1000.0,
                "grid_export_kw": max(grid, 0) / 1000.0,
            }
            # Register 41011 is the reviewed KH_133 on-grid MinSOC
            # register. Only the complete telemetry poll, never an isolated
            # number-write callback, can establish this optional evidence.
            if 41011 in changed_addresses:
                with suppress(Exception):
                    floor = read(41011, signed=False)
                    if floor is not None and 0 <= floor <= 100:
                        self._floor_value = float(floor)
            # Optional read-only proof; missing PV words must not invalidate
            # the existing battery/CT witness or request any new reads.
            if changed_addresses >= _PV_REGISTERS:
                try:
                    strings = [read(list(pair), signed=True) for pair in _PV_WORDS]
                    if all(
                        value is not None and abs(value) <= 100000 for value in strings
                    ):
                        self._values["solar_power_kw"] = sum(
                            max(round(value / 1000.0, 2), 0.0) for value in strings
                        )
                except Exception:
                    pass
        except Exception:
            self._clear()

    def matches_device(self, item: Any) -> bool:
        return bool(
            self._device_id
            and self._entry_id
            and getattr(item, "platform", None) == "foxess_modbus"
            and getattr(item, "device_id", None) == self._device_id
            and getattr(item, "config_entry_id", None) == self._entry_id
        )

    def observe(self, now: datetime, registry: Any) -> dict[str, Any]:
        """Keep the conservative poll age separate from every HA report age."""
        if not self._bind(registry):
            return {}
        try:
            if (
                self._oldest_at is None
                or self._completed_at is None
                or not self._controller.is_connected
                or self._controller._num_failed_poll_attempts != 0
                or not self._values
            ):
                return {}
            age = (now - self._oldest_at).total_seconds()
            if not 0 <= age <= 60 or now < self._completed_at:
                return {}
            # Native entity availability and matching values are also needed.
            # Do not promote a disconnected BMS, a changed mapping, or a
            # filtered/lagging HA value which disagrees with the physical poll.
            values = dict(self._values)
            for key, value in self._values.items():
                state = self._hass.states.get(getattr(self._entities, key))
                if key == "solar_power_kw":
                    # Optional PV evidence must match the bound aggregate.
                    # A missing or mismatched aggregate does not discard the
                    # independent CT/battery evidence.
                    try:
                        unit = state.attributes.get("unit_of_measurement")
                        actual = float(state.state)
                        if unit == "W":
                            actual /= 1000.0
                        elif unit != "kW":
                            raise ValueError("Unexpected PV unit")
                        if not isfinite(actual) or abs(actual - value) > 0.05:
                            raise ValueError("PV aggregate disagrees")
                    except (AttributeError, TypeError, ValueError):
                        values.pop(key)
                    continue
                if state is None:
                    return {}
                unit = state.attributes.get("unit_of_measurement")
                actual = float(state.state)
                if key == "battery_soc":
                    if unit != "%" or actual != value:
                        return {}
                else:
                    if unit == "W":
                        actual /= 1000.0
                    elif unit != "kW":
                        return {}
                    if abs(actual - value) > 0.05:
                        return {}
                if not isfinite(actual):
                    return {}
            result = {
                "source": _SOURCE,
                "oldest_observation_age_seconds": round(age, 3),
                "completed_at": self._completed_at.isoformat(),
                "values": values,
            }
            if self._floor_value is not None:
                # Resolve the independent sensor, not the number entity.
                # Optional evidence cannot invalidate the core witness.
                with suppress(Exception):
                    prefix = self._controller.inverter_details["unique_id_prefix"]
                    unique_id = (
                        "foxess_modbus_"
                        + (prefix + "_" if prefix else "")
                        + "min_soc_on_grid"
                    )
                    entity_id = registry.async_get_entity_id(
                        "sensor", "foxess_modbus", unique_id
                    )
                    item = registry.async_get(entity_id)
                    state = self._hass.states.get(entity_id)
                    if (
                        isinstance(entity_id, str)
                        and entity_id.startswith("sensor.")
                        and self.matches_device(item)
                        and item.unique_id == unique_id
                        and state.attributes.get("unit_of_measurement") == "%"
                        and float(state.state) == self._floor_value
                    ):
                        result["independent_min_soc_on_grid"] = {
                            "entity_id": entity_id,
                            "value": self._floor_value,
                        }
            return result
        except Exception:
            return {}
