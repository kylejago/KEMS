"""Collect observations from KEMS providers."""

from __future__ import annotations

import logging

from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .kems_core import Snapshot
from .kems_core.grid_transfer_guard import GridTransferGuard
from .kems_core.no_export_cheap import infer_ev_load_in_house_load
from .kems_core.simulation_fallback import apply_simulation_demand_fallback
from .providers.foxess import FoxESSProvider
from .providers.gas import GasProvider
from .providers.octoplus import OctoplusProvider
from .providers.octopus import OctopusProvider
from .providers.ohme import OhmeProvider
from .settings import KEMSSettings
from .tariff import resolve_tariff

_LOGGER = logging.getLogger(__name__)


class Collector:
    """Collect read-only data from all configured providers."""

    def __init__(
        self,
        octopus: OctopusProvider,
        gas: GasProvider,
        ohme: OhmeProvider,
        foxess: FoxESSProvider,
        octoplus: OctoplusProvider,
        settings: KEMSSettings,
    ) -> None:
        """Initialise the collector."""
        self._octopus = octopus
        self._gas = gas
        self._ohme = ohme
        self._foxess = foxess
        self._octoplus = octoplus
        self._settings = settings
        self._grid_transfer_guard = GridTransferGuard()
        self._grid_transfer_store = None
        self._saved_grid_transfer_block = False
        # Simulation-only provenance: require three consecutive physical balances.
        # This does not prove the KH7 can isolate EV demand for live control.
        self._ev_load_candidate: bool | None = None
        self._ev_load_candidate_count = 0

    async def async_setup_grid_transfer_store(self, hass, entry_id: str) -> None:
        self._grid_transfer_store = Store(hass, 1, f"kems.{entry_id}.grid_transfer")
        try:
            data = await self._grid_transfer_store.async_load()
            blocked = data is not None and (
                not isinstance(data, dict) or data.get("blocked") is not False
            )
        except Exception:
            _LOGGER.exception("KEMS grid-transfer safety latch could not be loaded")
            blocked = True
        self._grid_transfer_guard.restore_latch(blocked=blocked, now=dt_util.now())
        self._saved_grid_transfer_block = blocked

    async def async_persist_grid_transfer_latch(self) -> None:
        blocked = self._grid_transfer_guard.blocked
        if (
            self._grid_transfer_store is None
            or blocked == self._saved_grid_transfer_block
        ):
            return
        try:
            await self._grid_transfer_store.async_save({"blocked": blocked})
        except Exception:
            _LOGGER.exception("KEMS grid-transfer safety latch could not be saved")
            return
        self._saved_grid_transfer_block = blocked

    def collect(self) -> Snapshot:
        """Create a complete whole-home monitoring snapshot."""
        now = dt_util.now()
        octopus = self._octopus.get_state(now)
        gas = self._gas.get_state()
        ohme = self._ohme.get_state(now)
        foxess = self._foxess.get_state(now)
        octoplus = self._octoplus.get_state(now)
        physical_grid_transfer = self._grid_transfer_guard.observe(
            getattr(foxess, "native_grid_state", {}),
            now,
            self._settings.control.grid_stability_seconds,
        )
        tariff = resolve_tariff(
            settings=self._settings.tariff,
            now=now,
            live_current_import_rate=octopus.current_import_rate,
            live_next_import_rate=octopus.next_import_rate,
            live_current_export_rate=octopus.current_export_rate,
            live_standing_charge=octopus.electricity_standing_charge,
            live_off_peak=octopus.off_peak,
            live_intelligent_slot=octopus.intelligent_slot,
            live_next_offpeak_start=octopus.next_offpeak_start,
            live_offpeak_end=octopus.offpeak_end,
            ev_charging=ohme.charging,
            fallback_export_rate=self._settings.simulation.export_rate_pence,
            ev_connected=ohme.connected,
            ev_power_kw=ohme.power_kw,
            ev_soc=ohme.vehicle_soc,
            ev_charge_mode=ohme.charge_mode,
            live_current_demand_kw=octopus.current_demand_kw,
        )

        # Keep physical FoxESS source authority intact for commissioning and
        # control, but do not let an uncommissioned/unavailable Modbus mapping
        # remove the fresh Octopus demand evidence used by virtual replay. The
        # helper retains/adds the physical stale flags while recording a separate
        # simulation-only provenance marker in source_age_seconds.
        demand = apply_simulation_demand_fallback(
            physical_house_load_kw=foxess.house_load_kw,
            physical_grid_import_kw=foxess.grid_import_kw,
            physical_source_age_seconds=foxess.source_age_seconds,
            physical_stale_fields=foxess.stale_fields,
            fallback_demand_kw=octopus.current_demand_kw,
            fallback_age_seconds=octopus.current_demand_age_seconds,
        )

        # The cloud Ohme sample and local Modbus samples are not atomic.
        # Do not accumulate a measurement-scope proof from aged Ohme data or
        # stale physical sources.
        scope_fresh = not any(
            key in foxess.stale_fields
            for key in (
                "house_load_kw",
                "battery_power_kw",
                "solar_power_kw",
                "grid_import_kw",
                "grid_export_kw",
            )
        ) and (ohme.power_age_seconds is not None and ohme.power_age_seconds <= 90.0)
        candidate = infer_ev_load_in_house_load(
            house_kw=foxess.house_load_kw if scope_fresh else None,
            ev_kw=ohme.power_kw if scope_fresh and ohme.charging is True else None,
            solar_kw=foxess.solar_power_kw,
            battery_kw=foxess.battery_power_kw,
            grid_import_kw=foxess.grid_import_kw,
            grid_export_kw=foxess.grid_export_kw,
            battery_positive_is_discharge=(
                self._settings.simulation.battery_power_positive_is_discharge
            ),
        )
        if candidate is None:
            self._ev_load_candidate = None
            self._ev_load_candidate_count = 0
        elif candidate == self._ev_load_candidate:
            self._ev_load_candidate_count += 1
        else:
            self._ev_load_candidate = candidate
            self._ev_load_candidate_count = 1
        proven_ev_scope = candidate if self._ev_load_candidate_count >= 3 else None

        return Snapshot(
            timestamp=now,
            current_import_rate=tariff.current_import_rate,
            next_import_rate=tariff.next_import_rate,
            current_export_rate=(
                tariff.current_export_rate
                if self._settings.simulation.export_tariff_status == "active"
                else 0.0
            ),
            electricity_standing_charge=tariff.electricity_standing_charge,
            off_peak=tariff.off_peak,
            intelligent_slot=tariff.intelligent_slot,
            next_offpeak_start=tariff.next_offpeak_start,
            offpeak_end=tariff.offpeak_end,
            intelligent_slot_confirmation=tariff.intelligent_slot_confirmation,
            intelligent_slot_evidence=tariff.intelligent_slot_evidence,
            saving_session_joined=octoplus.joined,
            saving_session_active=octoplus.active,
            saving_session_id=octoplus.event_id,
            saving_session_start=octoplus.start,
            saving_session_end=octoplus.end,
            saving_session_octopoints_per_kwh=octoplus.octopoints_per_kwh,
            saving_session_import_baseline_period_kwh=(
                octoplus.import_baseline_period_kwh
            ),
            saving_session_export_baseline_period_kwh=(
                octoplus.export_baseline_period_kwh
            ),
            saving_session_import_baseline_total_kwh=(
                octoplus.import_baseline_total_kwh
            ),
            saving_session_export_baseline_total_kwh=(
                octoplus.export_baseline_total_kwh
            ),
            saving_session_baseline_period_start=octoplus.baseline_period_start,
            saving_session_baseline_period_end=octoplus.baseline_period_end,
            saving_session_baseline_incomplete=octoplus.baseline_incomplete,
            gas_current_rate=gas.current_rate,
            gas_standing_charge=gas.standing_charge,
            gas_meter_total_kwh=gas.meter_total_kwh,
            gas_usage_today_kwh=gas.usage_today_kwh,
            gas_cost_today_pence=gas.cost_today_pence,
            ev_connected=ohme.connected,
            ev_charging=ohme.charging,
            ev_power_kw=ohme.power_kw,
            ev_power_age_seconds=ohme.power_age_seconds,
            ev_soc=ohme.vehicle_soc,
            ev_load_in_house_load=proven_ev_scope,
            house_load_kw=demand.house_load_kw,
            battery_soc=foxess.battery_soc,
            battery_power_kw=foxess.battery_power_kw,
            solar_power_kw=foxess.solar_power_kw,
            grid_import_kw=demand.grid_import_kw,
            grid_export_kw=foxess.grid_export_kw,
            raw_grid_import_kw=foxess.raw_grid_import_kw,
            raw_grid_export_kw=foxess.raw_grid_export_kw,
            grid_flow_mode=foxess.grid_flow_mode,
            source_age_seconds=demand.source_age_seconds,
            battery_power_corroboration=getattr(
                foxess, "battery_power_corroboration", {}
            ),
            native_poll_evidence=getattr(foxess, "native_poll_evidence", {}),
            physical_grid_transfer=physical_grid_transfer,
            stale_fields=demand.stale_fields,
            source_data_age_seconds=foxess.source_data_age_seconds,
            tariff_source_age_seconds=octopus.source_age_seconds,
            tariff_stale_fields=octopus.stale_fields,
            tariff_source_data_age_seconds=octopus.source_data_age_seconds,
        )
