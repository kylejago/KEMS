"""FoxESS Modbus state provider."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from math import isfinite
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..kems_core import calculate_battery_power_kw, normalise_grid_power
from .base import HomeAssistantStateReader
from .entity_map import KEMSEntities
from .foxess_poll_witness import FoxESSNativePollWitness


@dataclass(frozen=True, slots=True)
class FoxESSState:
    """Current inverter, battery, solar, and grid observation."""

    house_load_kw: float | None = None
    battery_soc: float | None = None
    battery_power_kw: float | None = None
    solar_power_kw: float | None = None
    grid_import_kw: float | None = None
    grid_export_kw: float | None = None
    raw_grid_import_kw: float | None = None
    raw_grid_export_kw: float | None = None
    grid_flow_mode: str = "no_grid_source"
    source_age_seconds: dict[str, float] = field(default_factory=dict)
    battery_power_corroboration: dict[str, float] = field(default_factory=dict)
    native_poll_evidence: dict[str, Any] = field(default_factory=dict)
    native_grid_state: dict[str, Any] = field(default_factory=dict)
    stale_fields: tuple[str, ...] = ()
    source_data_age_seconds: float | None = None


class FoxESSProvider(HomeAssistantStateReader):
    """Read data from configured FoxESS Modbus entities."""

    def __init__(
        self,
        hass: HomeAssistant,
        entities: KEMSEntities,
        stale_data_seconds: int = 180,
    ) -> None:
        """Initialise the provider."""
        super().__init__(hass)
        self._entities = entities
        self._stale_data_seconds = max(int(stale_data_seconds), 30)
        self._poll_witness: FoxESSNativePollWitness | None = None

    async def async_setup_poll_witness(self) -> None:
        """Bind only a reviewed native integration, without new Modbus reads."""
        from homeassistant.loader import async_get_integration

        try:
            integration = await async_get_integration(self._hass, "foxess_modbus")
        except Exception:
            return
        self._poll_witness = FoxESSNativePollWitness(
            self._hass, self._entities, str(getattr(integration, "version", "") or "")
        )

    def set_grid_state_callback(self, callback: Callable[[], Any]) -> None:
        if self._poll_witness is not None:
            self._poll_witness.set_grid_state_callback(callback)

    def close_poll_witness(self) -> None:
        if self._poll_witness is not None:
            self._poll_witness.close()
            self._poll_witness = None

    def get_state(self, now: datetime | None = None) -> FoxESSState:
        """Return the current FoxESS observation, rejecting stale live data."""
        reference = now or dt_util.now()
        ages: dict[str, float] = {}
        effective_ages: dict[str, float] = {}
        stale: set[str] = set()
        registry = er.async_get(self._hass)
        native_poll = (
            self._poll_witness.observe(reference, registry)
            if self._poll_witness is not None
            else {}
        )
        native_grid = (
            self._poll_witness.observe_grid_state(reference, registry)
            if self._poll_witness is not None
            else {}
        )
        cohort_entity_ids = tuple(
            dict.fromkeys(
                entity_id
                for entity_id in (
                    self._entities.house_load_kw,
                    self._entities.battery_soc,
                    self._entities.battery_power_kw,
                    self._entities.battery_voltage,
                    self._entities.battery_current,
                    self._entities.solar_power_kw,
                    self._entities.grid_import_kw,
                    self._entities.grid_export_kw,
                )
                if entity_id
            )
        )

        def age_for(logical_name: str, entity_id: str | None) -> float | None:
            age = self._report_age_seconds(entity_id, reference)
            if age is not None:
                ages[logical_name] = round(age, 1)
            return age

        def same_device_cohort_age(entity_id: str | None) -> float | None:
            """Return a fresh sibling age proving this FoxESS device is still live.

            FoxESS Modbus only writes a Home Assistant sensor state when its value
            changes. Therefore an unchanged sensor can have an old ``last_reported``
            timestamp even while the inverter is being polled successfully. A stale
            looking value is accepted only when another numeric entity from the same
            ``foxess_modbus`` device has reported within the normal freshness window.
            """
            if not entity_id:
                return None
            target = registry.async_get(entity_id)
            if (
                target is None
                or target.platform != "foxess_modbus"
                or target.device_id is None
            ):
                return None

            sibling_ages: list[float] = []
            if (
                native_poll
                and self._poll_witness is not None
                and self._poll_witness.matches_device(target)
            ):
                sibling_ages.append(native_poll["oldest_observation_age_seconds"])
            for sibling_id in cohort_entity_ids:
                if sibling_id == entity_id:
                    continue
                sibling = registry.async_get(sibling_id)
                if (
                    sibling is None
                    or sibling.platform != "foxess_modbus"
                    or sibling.device_id != target.device_id
                    or self._float(sibling_id) is None
                ):
                    continue
                sibling_age = self._report_age_seconds(sibling_id, reference)
                if sibling_age is not None and sibling_age <= self._stale_data_seconds:
                    sibling_ages.append(sibling_age)
            return min(sibling_ages) if sibling_ages else None

        def effective_age(
            entity_id: str | None,
            raw_age: float | None,
        ) -> float | None:
            if raw_age is None or raw_age <= self._stale_data_seconds:
                return raw_age
            return same_device_cohort_age(entity_id)

        def source_is_usable(
            logical_name: str,
            entity_id: str | None,
        ) -> bool:
            age = age_for(logical_name, entity_id)
            if age is None:
                return True
            usable_age = effective_age(entity_id, age)
            if usable_age is not None:
                effective_ages[logical_name] = round(usable_age, 1)
                return True
            effective_ages[logical_name] = round(age, 1)
            stale.add(logical_name)
            return False

        def fresh_power(logical_name: str, entity_id: str | None) -> float | None:
            if not source_is_usable(logical_name, entity_id):
                return None
            return self._power_kw(entity_id)

        def fresh_float(logical_name: str, entity_id: str | None) -> float | None:
            if not source_is_usable(logical_name, entity_id):
                return None
            return self._float(entity_id)

        house_load = fresh_power("house_load_kw", self._entities.house_load_kw)
        battery_soc = fresh_float("battery_soc", self._entities.battery_soc)
        solar_power = fresh_power("solar_power_kw", self._entities.solar_power_kw)
        raw_grid_import = fresh_power("grid_import_kw", self._entities.grid_import_kw)
        raw_grid_export = fresh_power("grid_export_kw", self._entities.grid_export_kw)

        battery_power = fresh_power(
            "battery_power_kw",
            self._entities.battery_power_kw,
        )
        if battery_power is None:
            voltage_age = self._report_age_seconds(
                self._entities.battery_voltage,
                reference,
            )
            current_age = self._report_age_seconds(
                self._entities.battery_current,
                reference,
            )
            component_ages = [
                age for age in (voltage_age, current_age) if age is not None
            ]
            component_effective_ages = [
                effective_age(entity_id, age)
                for age, entity_id in (
                    (voltage_age, self._entities.battery_voltage),
                    (current_age, self._entities.battery_current),
                )
                if age is not None
            ]
            components_usable = component_ages and all(
                age is not None for age in component_effective_ages
            )
            if components_usable:
                derived = calculate_battery_power_kw(
                    self._float(self._entities.battery_voltage),
                    self._float(self._entities.battery_current),
                )
                if derived is not None:
                    battery_power = derived
                    ages["battery_power_kw"] = round(max(component_ages), 1)
                    effective_ages["battery_power_kw"] = round(
                        max(age for age in component_effective_ages if age is not None),
                        1,
                    )
                    stale.discard("battery_power_kw")
            elif component_ages and battery_power is None:
                ages["battery_power_kw"] = round(max(component_ages), 1)
                effective_ages["battery_power_kw"] = round(max(component_ages), 1)
                stale.add("battery_power_kw")

        # A directly reported voltage/current pair can independently corroborate
        # a constant battery-power value. Never refresh invbatpower's timestamp.
        # Only use the configured native sensors from the very same device and
        # config entry; derived/foreign mappings do not provide this proof.
        corroboration: dict[str, float] = {}
        if battery_power is not None and isfinite(battery_power):
            ids = (
                self._entities.battery_power_kw,
                self._entities.battery_voltage,
                self._entities.battery_current,
            )
            if all(ids) and len(set(ids)) == 3:
                entries = [registry.async_get(entity_id) for entity_id in ids]
                origin = entries[0]
                device = getattr(origin, "device_id", None)
                entry_id = getattr(origin, "config_entry_id", None)
                if (
                    device
                    and entry_id
                    and all(
                        getattr(item, "platform", None) == "foxess_modbus"
                        and getattr(item, "device_id", None) == device
                        and getattr(item, "config_entry_id", None) == entry_id
                        for item in entries
                    )
                ):
                    volts = self._float(ids[1])
                    amps = self._float(ids[2])
                    v_age = self._report_age_seconds(ids[1], reference)
                    a_age = self._report_age_seconds(ids[2], reference)
                    v_state = self._hass.states.get(ids[1])
                    a_state = self._hass.states.get(ids[2])
                    if (
                        volts is not None
                        and amps is not None
                        and isfinite(volts)
                        and isfinite(amps)
                        and volts > 0.0
                        and v_state is not None
                        and a_state is not None
                        and v_state.attributes.get("unit_of_measurement") == "V"
                        and a_state.attributes.get("unit_of_measurement") == "A"
                        and v_age is not None
                        and a_age is not None
                        and 0.0 <= v_age <= 90.0
                        and 0.0 <= a_age <= 90.0
                        and abs(v_age - a_age) <= 30.0
                    ):
                        corroboration = {
                            "component_power_kw": volts * amps / 1000.0,
                            "voltage_report_age_seconds": round(v_age, 1),
                            "current_report_age_seconds": round(a_age, 1),
                        }
        grid = normalise_grid_power(raw_grid_import, raw_grid_export)
        max_age = max(effective_ages.values()) if effective_ages else None
        return FoxESSState(
            house_load_kw=house_load,
            battery_soc=battery_soc,
            battery_power_kw=battery_power,
            solar_power_kw=solar_power,
            grid_import_kw=grid.import_kw,
            grid_export_kw=grid.export_kw,
            raw_grid_import_kw=grid.raw_import_kw,
            raw_grid_export_kw=grid.raw_export_kw,
            grid_flow_mode=grid.mode,
            source_age_seconds=ages,
            battery_power_corroboration=corroboration,
            native_poll_evidence=native_poll,
            native_grid_state=native_grid,
            stale_fields=tuple(sorted(stale)),
            source_data_age_seconds=max_age,
        )
