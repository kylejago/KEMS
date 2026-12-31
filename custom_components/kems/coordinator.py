"""Data update coordinator for KEMS."""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from time import perf_counter, thread_time
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_START, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .agile_control_alignment import (
    align_agile_control_state,
    aligned_agile_control_views,
)
from .agile_current_day_presentation import reconciled_current_day_simulation
from .agile_history_backfill import AgileHistoryBackfill
from .agile_smart_export_runtime import EfficientAgileSmartExportManager
from .collector import Collector
from .commissioning import build_commissioning_snapshot
from .commissioning_restart_proof import (
    CommissioningRestartProof,
    restart_local_household_recovery_ready,
)
from .const import CONF_DETAILED_COMPARISONS_ENABLED, NAME
from .entity_discovery import SourceValidationResult
from .ev_charge_trace import EVChargeTraceRecorder
from .ev_grid_hold_session import EVGridHoldSession
from .ev_soc_sync import EVSOCSyncController
from .export_accounting import (
    actual_export_income_pence,
    async_repair_no_paid_export_income,
    current_export_rate_pence,
    revalue_actual_export_income,
)
from .export_commissioning_test import ExportCommissioningTestController
from .forecast_validation import ForecastValidationRecorder
from .forecasting import SolarForecastCoordinator
from .foxess_command_shadow import build_foxess_command_shadow_snapshot
from .foxess_control_backend import FoxESSControlBackend
from .foxess_counter_evidence import FoxESSCounterEvidenceRecorder
from .happy_hour_auto_join import (
    _controller_for,
    independently_confirmed_reward_hours,
    verified_octopus_joined_bookings,
)
from .happy_hour_budget import (
    apply_happy_hour_control,
    restore_completed_financial_reward_receipts,
    verified_happy_hour_automation_active,
    verified_live_happy_hour_charge_kw,
    verified_live_happy_hour_house_grid_hold,
    verified_reward_shadow_outcome,
)
from .happy_hour_import_ledger import HappyHourImportLedgerRecorder
from .happy_hour_ohme_control import OhmeHappyHourController
from .happy_hour_physical_preparation import (
    apply_verified_happy_hour_preparation,
)
from .historical_tariff_revaluation import financial_replay_records
from .history import HistoryRecorder
from .kems_core import (
    AdviceEngine,
    ControlEngine,
    ForecastObservation,
    ForecastPlanningEngine,
    ForecastValidationState,
    GasEngine,
    KEMSData,
    LearningEngine,
    LifetimeLedger,
    ROIEngine,
    ScenarioComparisonEngine,
    ScenarioComparisonState,
    SimulationEngine,
    WholeHomeEngine,
    assess_quality,
    critical_control_refresh_entity_ids,
    meaningful_control_state_transition,
)
from .kems_core.agile_live_reserve import (
    PaidAgileConnectedIdleContinuity,
    PaidAgileUnpluggedContinuity,
    allow_paid_agile_house_discharge_to_ten_percent,
    assess_paid_agile_ev_continuity,
    guard_paid_agile_physical_export,
)
from .kems_core.agile_physical_energy import PaidAgilePhysicalEnergyTracker
from .kems_core.control_event_refresh import (
    control_source_state_uncertain,
    meaningful_ev_power_transition,
)
from .kems_core.control_write_authority import active_joined_power_down_window
from .kems_core.ev_grid_guard import (
    measured_ohme_ev_charge_active,
    protect_fixed_overnight_grid_supply,
)
from .kems_core.grid_transfer_guard import physical_grid_dispatch_blocked
from .kems_core.happy_hour_financial import estimate_happy_hour_credit
from .kems_core.historical_reward_backfill import (
    estimate_historical_happy_hour_credits,
)
from .kems_core.roi import recent_recorded_export_yield
from .kems_core.roi_history_reconciliation import apply_historical_roi_projection
from .kems_core.roi_provisional_happy_hour import estimate_partial_reward_hours
from .kems_core.roi_rewards import apply_reward_roi
from .kems_core.scenario_report_gate import ScenarioReportGate
from .kems_core.settlement_publication_coalescing import (
    coalesce_identical_settlement_publications,
)
from .kems_core.settlement_reconciliation_cadence import (
    settled_half_hour_snapshot,
    settled_half_hours_changed,
)
from .kems_core.shared_bus_balance import (
    assess_shared_bus_balance,
    summarise_shared_bus_audits,
)
from .kems_core.whole_home_cheap import (
    registered_dispatch_refresh_entities,
    registered_primary_dispatch,
    resolve_whole_home_extra,
)
from .lifecycle_evidence import CoreLifecycleEvidenceRecorder
from .lifetime import LifetimeLedgerRecorder
from .ohme_charge_slot_observer import OhmeChargeSlotObserver
from .ohme_extra_slot_policy import observe_extra_slot_policy
from .power_down import PowerDownHistoryRecorder
from .product_types import (
    EXPORT_TARIFF_TYPE_AGILE,
    EXPORT_TARIFF_TYPE_NONE,
    export_tariff_type_from_options,
)
from .providers.entity_map import KEMSEntities
from .restart_request_observability import classify_restart_service_call
from .roi_accounting import async_reconcile_financial_commissioning
from .roi_reward_recorder import ROIRewardRecorder
from .settings import KEMSSettings
from .shadow_validation import ShadowValidationRecorder
from .solar_routing_pilot import assess_solar_pilot_readiness
from .solar_routing_shadow import (
    evaluate_solar_routing_shadow,
    publish_solar_routing_shadow,
)
from .supplier_interval_recorder import SupplierIntervalRecorder

LOGGER = logging.getLogger(__name__)

_ALPHA975_FOLLOW_UP_REFRESH_SECONDS = 2
_ALPHA975_EV_HOLD_SOURCE_GRACE_SECONDS = 90


class KEMSCoordinator(DataUpdateCoordinator[KEMSData]):
    """Coordinate Observe, Learn, Advise, and Simulate stages."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        collector: Collector,
        entities: KEMSEntities,
        settings: KEMSSettings,
        source_validation: SourceValidationResult,
    ) -> None:
        """Initialise the coordinator."""
        self.entry = entry
        self.entities = entities
        self.settings = settings
        self.source_validation = source_validation
        self._collector = collector
        self._recent_import_observations = deque(maxlen=256)
        self._history = HistoryRecorder(
            hass,
            entry.entry_id,
            settings.history_days,
        )
        self._counter_evidence = FoxESSCounterEvidenceRecorder(
            hass, entry.entry_id, entities.grid_import_kw or ""
        )
        self._export_counter_evidence = FoxESSCounterEvidenceRecorder(
            hass, entry.entry_id, entities.grid_export_kw or "", direction="export"
        )
        self._lifecycle_evidence = CoreLifecycleEvidenceRecorder(hass, entry.entry_id)
        entry.async_on_unload(
            hass.bus.async_listen(
                EVENT_HOMEASSISTANT_START,
                lambda _event: self._lifecycle_evidence.observe(
                    "core_started_event_observed"
                ),
            )
        )
        entry.async_on_unload(
            hass.bus.async_listen(
                EVENT_HOMEASSISTANT_STOP,
                lambda _event: self._lifecycle_evidence.observe(
                    "core_stopping_event_observed"
                ),
            )
        )
        self._ev_charge_trace = EVChargeTraceRecorder(hass, entry.entry_id)
        # Independent Ohme read-only observer; its network calls never hold up
        # the physical KEMS control scan or provide cheap tariff authority.
        self._ohme_charge_plan = OhmeChargeSlotObserver(hass, entities, entry.entry_id)
        self._happy_hour_import_ledger = HappyHourImportLedgerRecorder(
            hass, entry.entry_id, grid_import_entity=entities.grid_import_kw
        )
        self._ev_soc_sync = EVSOCSyncController(
            hass,
            entry,
            vehicle_soc_entity=entities.vehicle_soc_source,
            ohme_soc_input_entity=entities.ohme_soc_input,
            ev_status_entity=entities.ev_status,
        )
        self._commissioning_restart_proof = CommissioningRestartProof(
            hass, entry.entry_id
        )
        self._ev_grid_hold = EVGridHoldSession(hass, entry.entry_id)
        # Short-lived, non-persistent proof; cannot survive KEMS restart.
        self._paid_agile_last_unplugged_at: datetime | None = None
        self._paid_agile_connected_idle_continuity = PaidAgileConnectedIdleContinuity()
        self._paid_agile_unplugged_continuity = PaidAgileUnpluggedContinuity()
        # Read-only physical-energy evidence; paid Agile only, never a generic
        # SoC replacement for charging, No Paid Export or simulation.
        self._paid_agile_physical_energy = PaidAgilePhysicalEnergyTracker()
        self._paid_agile_energy_evidence = None
        self._happy_hour_preparation_dispatch: dict[str, object] = {
            "status": "not_evaluated"
        }
        self._learning = LearningEngine()
        self._forecast = SolarForecastCoordinator(hass, settings.forecast)
        self._forecast_planning = ForecastPlanningEngine()
        self._forecast_validation = ForecastValidationRecorder(hass, entry.entry_id)
        self._gas = GasEngine()
        self._advice = AdviceEngine()
        self._simulation = SimulationEngine()
        self._scenarios = ScenarioComparisonEngine()
        # Optional 30-day what-if replay must not block the event loop or
        # delay FoxESS decisions. Only immutable captured inputs enter executor.
        self._scenario_report_gate = ScenarioReportGate[ScenarioComparisonState]()
        self._scenario_report_task = None
        self._scenario_report_runtime: dict[str, object] = {}
        self._coordinator_performance: dict[str, object] = {}
        self._coordinator_slow_scans: list[dict[str, object]] = []
        # Preserve early-morning outliers after the rolling 12 slow scans
        # have expired. Diagnostics only; never schedule or authorise control.
        self._coordinator_slow_hourly: dict[str, dict[str, object]] = {}
        self._coordinator_scan_samples: list[float] = []
        # Restart-local index for diagnosing first-scan outliers; telemetry only.
        self._coordinator_scan_index_since_setup = 0
        self._coordinator_slow_log_at: datetime | None = None
        self._agile_history_backfill = AgileHistoryBackfill(hass, entities)
        self._agile_smart_export = EfficientAgileSmartExportManager(
            hass,
            entry.entry_id,
            max(settings.history_days, 365),
        )
        self._whole_home = WholeHomeEngine()
        self._control = ControlEngine()
        self._foxess_control = FoxESSControlBackend(hass, entry)
        self._export_commissioning_test = ExportCommissioningTestController(
            hass,
            entry.entry_id,
        )
        self._happy_hour_ohme = OhmeHappyHourController(
            hass, entry, ev_status_entity=entities.ev_status
        )
        self._shadow_validation = ShadowValidationRecorder(hass, entry.entry_id)
        self._agile_smart_export.bind_persisted_agile_decision_provider(
            lambda: getattr(self._shadow_validation, "_agile_decisions", [])
        )
        self._lifetime = LifetimeLedgerRecorder(hass, entry.entry_id)
        self._supplier_intervals = SupplierIntervalRecorder(hass, entry.entry_id)
        self._power_down = PowerDownHistoryRecorder(hass, entry.entry_id)
        self._roi = ROIEngine()
        self._roi_rewards = ROIRewardRecorder(hass, entry.entry_id)

        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=NAME,
            update_interval=timedelta(seconds=settings.scan_interval_seconds),
            always_update=False,
        )

        # Alpha9.73 keeps the configured analysis cadence but no longer makes
        # EV/Intelligent control wait for that poll. These discrete state
        # transitions are low-frequency authority inputs; requesting an
        # immediate coordinator refresh lets the existing Alpha9.72 safety
        # gates react as soon as Home Assistant publishes the transition.
        self._intelligent_dispatch_refresh_entities = (
            registered_dispatch_refresh_entities(er.async_get(hass))
        )
        self._critical_refresh_entities = critical_control_refresh_entity_ids(
            *self._intelligent_dispatch_refresh_entities,
            entities.ev_status,
            entities.ev_connected,
            entities.ev_charging,
            entities.ev_power_kw,
            entities.intelligent_slot,
            entities.off_peak,
            entities.next_offpeak_start,
            entities.offpeak_end,
        )
        self._last_critical_refresh_event: dict[str, str] | None = None
        self._critical_refresh_retry_cancel: object | None = None
        self._export_commissioning_timeout_cancel: object | None = None
        self._ev_boundary_cancel = None
        self._ev_boundary_at = None
        self._reward_boundary_cancel: object | None = None
        self._reward_boundary_at: datetime | None = None
        self._cheap_exit_refresh_cancel: object | None = None
        if self._critical_refresh_entities:
            entry.async_on_unload(
                async_track_state_change_event(
                    hass,
                    self._critical_refresh_entities,
                    self._handle_critical_control_source_change,
                )
            )

        # One low-frequency event listener, read-only: log the call-service
        # provenance before Core shuts down. The snapshot itself is ephemeral,
        # while HA logs can preserve the previous process's warning.
        self._last_restart_service_call: dict[str, object] = {
            "status": "none_observed_since_kems_setup"
        }
        entry.async_on_unload(
            hass.bus.async_listen("call_service", self._handle_restart_service_call)
        )

        self._last_ev_soc_sync_event: dict[str, str] | None = None
        self._ev_soc_sync_refresh_entities = tuple(
            entity_id
            for entity_id in (
                entities.vehicle_soc_source,
                entities.ohme_soc_input,
            )
            if entity_id
        )
        if self._ev_soc_sync_refresh_entities:
            entry.async_on_unload(
                async_track_state_change_event(
                    hass,
                    self._ev_soc_sync_refresh_entities,
                    self._handle_ev_soc_sync_source_change,
                )
            )

    @property
    def restart_service_call_state(self) -> dict[str, object]:
        """Most recent service-origin restart request during this Core session."""
        return dict(self._last_restart_service_call)

    @property
    def lifecycle_evidence_state(self) -> dict[str, object]:
        """Read-only bounded Core / KEMS setup lifecycle observations."""
        return self._lifecycle_evidence.status

    @callback
    def _handle_restart_service_call(self, event: Event) -> None:
        """Record service-request origin flags, never an identity or a restart."""
        evidence = classify_restart_service_call(event, now=dt_util.now())
        if evidence is None:
            return
        self._last_restart_service_call = evidence
        self._lifecycle_evidence.observe("core_restart_service_requested")
        LOGGER.warning(
            "KEMS restart audit: Home Assistant restart SERVICE requested; "
            "user context=%s, parent context=%s; actor is not proven",
            evidence["user_context_present"],
            evidence["parent_context_present"],
        )

    @callback
    def _handle_critical_control_source_change(self, event: Event) -> None:
        """Request a prompt control scan for a meaningful discrete source change."""
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if old_state is None or new_state is None:
            return
        entity_id = str(event.data.get("entity_id") or new_state.entity_id)
        # Ohme status can remain plugged_in when charging starts. Watch
        # only zero/positive/unknown power *threshold crossings*, not every
        # charger wattage update, and reuse the immediate + 2-second refresh.
        if entity_id == self.entities.ev_power_kw:
            if not meaningful_ev_power_transition(
                str(old_state.state), str(new_state.state)
            ):
                return
        elif not meaningful_control_state_transition(
            str(old_state.state), str(new_state.state)
        ) and not (
            entity_id in self._intelligent_dispatch_refresh_entities
            and old_state.attributes.get("plannedDispatches")
            != new_state.attributes.get("plannedDispatches")
        ):
            return
        self._last_critical_refresh_event = {
            "entity_id": entity_id,
            "old_state": str(old_state.state),
            "new_state": str(new_state.state),
            "requested_at": dt_util.now().isoformat(),
        }
        if entity_id in {
            self.entities.ev_status,
            self.entities.ev_connected,
            self.entities.ev_charging,
        }:
            self._last_ev_soc_sync_event = {
                **self._last_critical_refresh_event,
                "trigger": "ev_connection_state",
            }
        self.hass.async_create_task(self.async_request_refresh())

        cancel = self._critical_refresh_retry_cancel
        if callable(cancel):
            cancel()

        @callback
        def _follow_up_refresh(_now: object) -> None:
            self._critical_refresh_retry_cancel = None
            self.hass.async_create_task(self.async_request_refresh())

        self._critical_refresh_retry_cancel = async_call_later(
            self.hass,
            _ALPHA975_FOLLOW_UP_REFRESH_SECONDS,
            _follow_up_refresh,
        )

    @callback
    def _handle_ev_soc_sync_source_change(self, event: Event) -> None:
        """Refresh promptly when the authoritative vehicle SOC changes."""
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if old_state is None or new_state is None:
            return
        if str(old_state.state) == str(new_state.state):
            return
        entity_id = str(event.data.get("entity_id") or new_state.entity_id)
        self._last_ev_soc_sync_event = {
            "entity_id": entity_id,
            "old_state": str(old_state.state),
            "new_state": str(new_state.state),
            "requested_at": dt_util.now().isoformat(),
            "trigger": (
                "vehicle_soc_change"
                if entity_id == self.entities.vehicle_soc_source
                else "ohme_soc_input_change"
            ),
        }
        self.hass.async_create_task(self.async_request_refresh())

    def _schedule_reward_boundary_refresh(self, end: datetime | None) -> None:
        """Request a separate scan at the exact joined-hour boundary."""
        if end == self._reward_boundary_at:
            return
        if callable(self._reward_boundary_cancel):
            self._reward_boundary_cancel()
        self._reward_boundary_cancel = None
        self._reward_boundary_at = None
        if end is None or end.tzinfo is None or end <= dt_util.now():
            return
        self._reward_boundary_at = end

        @callback
        def _refresh(_now: object) -> None:
            self._reward_boundary_cancel = None
            self._reward_boundary_at = None
            self.hass.async_create_task(self.async_request_refresh())

        self._reward_boundary_cancel = async_call_later(
            self.hass, max(0.0, (end - dt_util.now()).total_seconds()), _refresh
        )

    def _schedule_ev_boundary(self, end):
        """Wake the ordinary controller at tariff expiry, with no new authority."""
        end = end.astimezone(UTC) if end and end.utcoffset() is not None else None
        if end == self._ev_boundary_at:
            return
        if callable(self._ev_boundary_cancel):
            self._ev_boundary_cancel()
        self._ev_boundary_cancel = self._ev_boundary_at = None
        if end is None:
            return
        delay = (end - dt_util.now().astimezone(UTC)).total_seconds()
        if delay <= 0:
            return
        self._ev_boundary_at = end

        @callback
        def refresh(_now):
            if self._ev_boundary_at != end:
                return
            self._ev_boundary_cancel = self._ev_boundary_at = None
            self.hass.async_create_task(self.async_request_refresh())

        self._ev_boundary_cancel = async_call_later(self.hass, delay, refresh)

    def _schedule_cheap_exit_refresh(self) -> None:
        """Keep the stop-only phase; request a distinct verification scan."""
        if callable(self._cheap_exit_refresh_cancel):
            return

        @callback
        def _refresh(_now: object) -> None:
            self._cheap_exit_refresh_cancel = None
            self.hass.async_create_task(self.async_request_refresh())

        self._cheap_exit_refresh_cancel = async_call_later(self.hass, 5, _refresh)

    def _ev_hold_source_uncertain(self) -> bool:
        """Return whether an extra-slot authority source is temporarily unusable."""
        entity_ids = (
            self.entities.ev_status,
            self.entities.ev_connected,
            self.entities.ev_charging,
            self.entities.intelligent_slot,
            self.entities.next_offpeak_start,
            self.entities.offpeak_end,
        )
        for entity_id in entity_ids:
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            if control_source_state_uncertain(
                str(state.state) if state is not None else None
            ):
                return True
        return False

    @property
    def control_event_refresh_state(self) -> dict[str, object]:
        """Expose the fast discrete-source refresh path for diagnostics."""
        return {
            "registered": bool(self._critical_refresh_entities),
            "entities": list(self._critical_refresh_entities),
            "normal_poll_interval_seconds": self.settings.scan_interval_seconds,
            "follow_up_refresh_seconds": _ALPHA975_FOLLOW_UP_REFRESH_SECONDS,
            "ev_hold_source_grace_seconds": _ALPHA975_EV_HOLD_SOURCE_GRACE_SECONDS,
            "ev_hold_source_uncertain": self._ev_hold_source_uncertain(),
            "agile_unplugged_source_proof": (
                self._paid_agile_unplugged_continuity.status
            ),
            "last_trigger": (
                dict(self._last_critical_refresh_event)
                if self._last_critical_refresh_event is not None
                else None
            ),
        }

    @property
    def history_persistence_state(self) -> dict[str, object]:
        """Read-only background checkpoint timing and outstanding durability."""
        return self._history.status

    @property
    def ev_soc_sync_state(self) -> dict[str, object]:
        """Return the narrow EV SOC sync audit state."""
        return self._ev_soc_sync.status

    @property
    def commissioning_restart_proof(self) -> dict[str, object] | None:
        """Return the loaded restart-safe physical commissioning certificate."""
        return self._commissioning_restart_proof.proof

    @property
    def forecast_validation_state(self) -> ForecastValidationState:
        """Return the latest retained forecast-vs-actual validation state."""
        return self._forecast_validation.state

    @property
    def forecast_validation_observations(self) -> list[ForecastObservation]:
        """Return retained pre-target-day forecast evidence for diagnostics."""
        return self._forecast_validation.forecasts

    @property
    def agile_smart_export_state(self) -> dict:
        """Return live Region L Agile Smart Export comparison diagnostics."""
        return self._agile_smart_export.state

    @property
    def happy_hour_ohme_control_state(self) -> dict:
        """Return the narrow Happy Hour Ohme-control audit state."""
        return self._happy_hour_ohme.status

    @property
    def shared_bus_ev_evidence(self) -> dict:
        """Summarise recent read-only EV/house balance from retained KEMS history."""
        return summarise_shared_bus_audits(self._history.records, dt_util.now())

    @property
    def ev_charge_trace_state(self) -> dict:
        """Return retained event-frequency EV evidence from existing sensors."""
        return self._ev_charge_trace.state

    @property
    def ev_grid_hold_state(self) -> dict:
        """Report a restart-safe battery-floor latch, not circuit isolation."""
        return self._ev_grid_hold.status

    @property
    def foxess_control_state(self) -> dict:
        """Return the bounded FoxESS real-control audit state."""
        return self._foxess_control.status

    @property
    def agile_history_backfill_state(self) -> dict:
        """Return Home Assistant statistics backfill diagnostics."""
        return self._agile_history_backfill.state

    @property
    def export_commissioning_test_state(self) -> dict[str, object]:
        """Return the manual export commissioning/ROI audit state."""
        return self._export_commissioning_test.status

    def _export_commissioning_ev_hold_active(self) -> bool:
        state = self._ev_grid_hold.status
        return bool(
            state.get("latched_min_soc_percent") is not None
            or state.get("source_uncertainty_grace_active")
            or state.get("pending_intelligent_ev_hold_active")
        )

    async def async_start_export_commissioning_test(self) -> tuple[bool, str]:
        """Start the manual 1 kW -> Agile physical export test."""
        data = self.data
        if data is None:
            return False, "KEMS has no current coordinator data yet"
        readiness = build_commissioning_snapshot(self.hass, self)
        selected_export_tariff = export_tariff_type_from_options(self.entry.options)
        started, reason = await self._export_commissioning_test.async_start(
            snapshot=data.snapshot,
            control=data.control,
            agile_state=self._agile_smart_export.state,
            no_paid_export_mode=selected_export_tariff == EXPORT_TARIFF_TYPE_NONE,
            paid_agile_mode=selected_export_tariff == EXPORT_TARIFF_TYPE_AGILE,
            technical_ready=bool(readiness.get("ready_for_control")),
            emergency_stop=bool(self.settings.control.emergency_stop),
            ev_hold_active=self._export_commissioning_ev_hold_active(),
            now=dt_util.now(),
        )
        if started:
            self.hass.async_create_task(self.async_request_refresh())
        return started, reason

    async def async_stop_export_commissioning_test(
        self,
        reason: str = "User cancelled export commissioning",
    ) -> None:
        """Withdraw commissioning authority and restore FoxESS."""
        cancel = self._export_commissioning_timeout_cancel
        if callable(cancel):
            cancel()
            self._export_commissioning_timeout_cancel = None
        await self._export_commissioning_test.async_request_stop(reason)
        self.hass.async_create_task(self.async_request_refresh())

    def _schedule_export_commissioning_timeout(self) -> None:
        """Schedule the exact end of the 60 second Agile stress phase."""
        cancel = self._export_commissioning_timeout_cancel
        if callable(cancel):
            cancel()

        @callback
        def _timeout(_now: object) -> None:
            self._export_commissioning_timeout_cancel = None
            self.hass.async_create_task(
                self._async_finish_export_commissioning_stress()
            )

        self._export_commissioning_timeout_cancel = async_call_later(
            self.hass,
            self._export_commissioning_test.stress_seconds,
            _timeout,
        )

    async def _async_finish_export_commissioning_stress(self) -> None:
        await self._export_commissioning_test.async_request_stop(
            "Completed 60 second Agile-following export stress test",
            successful=True,
        )
        await self.async_request_refresh()

    async def _async_setup(self) -> None:
        """Load retained learning history and permanent supporting ledgers."""
        await self._commissioning_restart_proof.async_load()
        await self._ev_soc_sync.async_setup()
        await self._ohme_charge_plan.async_setup()
        await self._happy_hour_ohme.async_setup()
        await self._foxess_control.async_setup()
        await self._export_commissioning_test.async_load()
        await self._history.async_load()
        await self._counter_evidence.async_load()
        await self._export_counter_evidence.async_load()
        await self._lifecycle_evidence.async_load()
        await self._happy_hour_import_ledger.async_load()
        # The existing five-minute history can warm-start the physical ledger,
        # but *each missing historical minute* consumes worst-case battery
        # energy. A restart never trusts a saved simulated/ledger SOC figure.
        if (
            export_tariff_type_from_options(self.entry.options)
            == EXPORT_TARIFF_TYPE_AGILE
        ):
            self._paid_agile_physical_energy.replay(
                self._history.records,
                self.settings.simulation,
                self.settings.control,
                now=dt_util.now(),
            )
        await self._ev_charge_trace.async_load()
        try:
            await self._ev_charge_trace.async_recover_financial_history(
                self._history.records, now=dt_util.now(), config=self.settings.control
            )
        except Exception:
            LOGGER.exception("KEMS retained EV financial recovery unavailable")
        await self._ev_grid_hold.async_load()
        await self._forecast_validation.async_load()
        await self._lifetime.async_load()
        await self._supplier_intervals.async_load()
        if (
            export_tariff_type_from_options(self.entry.options)
            == EXPORT_TARIFF_TYPE_NONE
        ):
            await async_repair_no_paid_export_income(self._lifetime)
        await async_reconcile_financial_commissioning(
            self._lifetime,
            self.settings.roi.commissioning_date,
        )
        await self._power_down.async_load()
        await self._roi_rewards.async_load()
        await self._agile_smart_export.async_load()
        await self._shadow_validation.async_load()
        await self._lifetime.async_bootstrap(
            self._history.records,
            self._simulation,
            self._gas,
            self.settings.simulation,
            self.settings.roi,
        )
        loyal_oct6_confirmed = any(
            change.effective_from == date(2026, 10, 6)
            and abs(change.day_rate_pence - 35.88) < 0.001
            and abs(change.offpeak_rate_pence - 6.60) < 0.001
            for change in self.settings.tariff.scheduled_changes
        )
        if (
            loyal_oct6_confirmed
            and export_tariff_type_from_options(self.entry.options)
            == EXPORT_TARIFF_TYPE_NONE
        ):
            try:
                corrected = (
                    await self._lifetime.async_revalue_october_2026_financial_history(
                        self._history.records,
                        self.settings.simulation,
                    )
                )
                if corrected:
                    await async_reconcile_financial_commissioning(
                        self._lifetime,
                        self.settings.roi.commissioning_date,
                    )
            except (TypeError, ValueError, ArithmeticError) as err:
                # Historical finance must never prevent live KEMS startup or
                # grant/revoke inverter control. Leave uncertain days untouched.
                LOGGER.warning("Historical Loyal tariff replay skipped: %s", err)

    @property
    def coordinator_performance_state(self) -> dict[str, object]:
        """Read-only performance evidence for the diagnostic download."""
        return {
            **self._coordinator_performance,
            "recent_slow_scans": list(self._coordinator_slow_scans),
            "slow_hourly": dict(self._coordinator_slow_hourly),
            "scenario_replay": {
                **self._scenario_report_gate.status,
                **self._scenario_report_runtime,
            },
        }

    async def _async_refresh_scenario_reporting(
        self,
        records,
        now: datetime,
        config,
        forecast_energy: float | None,
        snapshot,
        detailed: bool,
    ) -> None:
        """Run only pure what-if comparisons in HA's executor.

        No HA state, live control backend, mutable coordinator setting or
        physical write is accessed inside the worker. At most one job can be
        outstanding; report errors never fail a safety-critical coordinator scan.
        """
        started = perf_counter()
        try:
            if detailed:
                result = await self.hass.async_add_executor_job(
                    self._scenarios.compare,
                    records,
                    now,
                    config,
                    forecast_energy,
                    snapshot,
                )
            else:
                result = await self.hass.async_add_executor_job(
                    self._scenarios.baseline_only,
                    records,
                    now,
                    config,
                    snapshot,
                )
        except Exception as err:
            self._scenario_report_gate.fail(err)
            LOGGER.exception("Read-only KEMS scenario replay failed")
        else:
            self._scenario_report_gate.complete(
                result, now=dt_util.now(), detailed=detailed
            )
        finally:
            self._scenario_report_runtime = {
                "last_duration_seconds": round(perf_counter() - started, 3),
                "worker": "home_assistant_executor",
                "live_control_waits_for_replay": False,
                "live_control_writer_changed": False,
            }
            self._scenario_report_task = None

    async def _async_update_data(self) -> KEMSData:
        """Refresh physical control first; run optional what-if work separately."""
        scan_started = perf_counter()
        scan_thread_cpu_started = thread_time()
        agile_backfill_seconds = 0.0
        agile_planning_seconds = 0.0
        checkpoint_at = scan_started
        stage_seconds: dict[str, float] = {}
        detail_seconds: dict[str, float] = {}
        post_shadow_settlement_changed = False
        settlement_publication_stats: dict[str, dict[str, object]] = {}

        def checkpoint(name: str) -> None:
            nonlocal checkpoint_at
            current = perf_counter()
            stage_seconds[name] = round(current - checkpoint_at, 3)
            checkpoint_at = current

        try:
            snapshot = self._collector.collect()
            extra_slot_policy = None
            # One resolved cheap policy for fixed and qualified managed slots.
            # The optional legacy registry lookup and native plan never write
            # entities or grant hardware authority independently.
            if (
                self.settings.tariff.mode == "automatic"
                and snapshot.off_peak is False
                and snapshot.ev_connected is True
            ):
                try:
                    primary = registered_primary_dispatch(
                        er.async_get(self.hass), self.hass.states, snapshot.timestamp
                    )
                    extra_slot_policy = observe_extra_slot_policy(
                        self.hass, self.entities, self.entry.options, snapshot
                    )
                    snapshot = resolve_whole_home_extra(
                        snapshot,
                        primary=primary,
                        plan=self._ohme_charge_plan.status,
                        policy=extra_slot_policy,
                        history=self._history.records,
                    )
                except Exception:
                    LOGGER.exception("Whole-home extra-slot qualification unavailable")
            await self._collector.async_persist_grid_transfer_latch()
            # Outage stop precedes forecasting/reporting and inverter dispatch.
            # Recovery keeps verifying the pause until cheap supply and the
            # physical FoxESS discharge hold independently permit restoration.
            if self.settings.control.operating_mode == "control" and (
                physical_grid_dispatch_blocked(snapshot)
                or self._foxess_control.ohme_outage_pause_owned
            ):
                try:
                    await self._foxess_control.async_ohme_outage_pause(
                        snapshot=snapshot,
                        entities=self.entities,
                        happy_hour_previous_mode=(
                            self._happy_hour_ohme.previous_owned_mode
                        ),
                    )
                except Exception:
                    # A failed pause/storage call must not bypass the final
                    # independent inverter and EV permission veto.
                    LOGGER.exception("Ohme outage pause could not be processed")
            # Capture mode and tariff evidence alongside the physical snapshot,
            # before the asynchronous control and reporting stages.
            self._schedule_ev_boundary(
                snapshot.offpeak_end
                if snapshot.cheap_period_confirmed
                and (snapshot.ev_connected or snapshot.ev_charging)
                else None
            )
            if snapshot.ev_charging is True:
                try:
                    if extra_slot_policy is None:
                        extra_slot_policy = observe_extra_slot_policy(
                            self.hass, self.entities, self.entry.options, snapshot
                        )
                    if self.settings.tariff.mode == "automatic":
                        # The supported managed extra tariff is whole-home.
                        # Unknown qualification is not an EV-only discount.
                        extra_slot_policy["estimated_ev_only_discount_candidate"] = (
                            False
                        )
                        extra_slot_policy["whole_home_discount_verified"] = False
                        extra_slot_policy["whole_home_operationally_qualified"] = bool(
                            snapshot.intelligent_slot_evidence.get(
                                "whole_home_extra_slot"
                            )
                        )
                except Exception:
                    LOGGER.exception("Read-only Ohme tariff observation failed")
            # Read-only timing correlation for commissioning outliers. This
            # captures the inverter command mode alongside each physical
            # observation; its metadata never participates in readiness.
            # The command readback is sampled just AFTER the physical meters,
            # so record this distinction instead of claiming simultaneity.
            last_backend = self._foxess_control.status
            balance_probe = {
                "observed_after_snapshot_at": dt_util.now().isoformat(),
                "last_applied_action": last_backend.get("last_applied_action"),
                "last_write_at": last_backend.get("last_write_at"),
                "last_write_result": last_backend.get("last_write_result"),
                "paid_export_stage_samples": last_backend.get(
                    "paid_export_stage_samples"
                ),
                "paid_export_live_proven": last_backend.get("paid_export_live_proven"),
                "force_discharge_stage_kw": last_backend.get("paid_export_stage_kw"),
                "commands_permitted_previous_cycle": last_backend.get(
                    "commands_permitted"
                ),
            }
            if self.data is not None:
                parity = build_foxess_command_shadow_snapshot(self.hass, self)
                bindings = parity.get("entity_binding", {}).get("entities", {})
                for key in ("work_mode", "force_discharge_power"):
                    bound = bindings.get(key) or {}
                    balance_probe[key] = {
                        "value": bound.get("normalised_observation"),
                        "entity_id": bound.get("observation_entity_id"),
                        "observation_source": bound.get("observation_source"),
                        "status": bound.get("status"),
                    }
            # KH7's battery power is on the battery/DC side while the
            # inverter AC-output register is a distinct physical quantity.
            # Correlate both without assuming AC == DC or using this evidence
            # to bypass commissioning. Scope optional registers to the same
            # FoxESS device as the configured battery source.
            registry = er.async_get(self.hass)
            battery_entry = registry.async_get(self.entities.battery_power_kw or "")
            battery_entity_id = self.entities.battery_power_kw or ""
            if (
                battery_entry is not None
                and battery_entry.device_id
                and (
                    battery_entity_id.startswith("sensor.")
                    and battery_entity_id.endswith("_invbatpower")
                )
            ):
                prefix = battery_entity_id.removesuffix("_invbatpower")
                for role, candidate_id in (
                    ("inverter_ac_output", prefix + "_rpower"),
                    ("grid_ct", prefix + "_grid_ct"),
                    # The owner confirms one shared grid/EPS/Henley path.
                    # CT2 is physically disconnected. Only correlate the
                    # meaningful same-device AC/load observations with the
                    # work-mode / Force Discharge probe recorded above.
                    # No optional register provides write authority.
                    ("inverter_reported_load", prefix + "_load_power"),
                ):
                    match = registry.async_get(candidate_id)
                    if (
                        match is None
                        or match.device_id != battery_entry.device_id
                        or match.platform != battery_entry.platform
                    ):
                        continue
                    state = self.hass.states.get(candidate_id)
                    if state is None:
                        continue
                    try:
                        value = float(state.state)
                    except (TypeError, ValueError):
                        value = None
                    if value is not None and not isfinite(value):
                        value = None
                    balance_probe[role] = {
                        "entity_id": candidate_id,
                        "value": value,
                        "unit": state.attributes.get("unit_of_measurement"),
                        "last_updated": state.last_updated.isoformat(),
                        "last_reported": (
                            state.last_reported.isoformat()
                            if getattr(state, "last_reported", None) is not None
                            else None
                        ),
                    }
            snapshot.foxess_balance_probe = balance_probe
            # Use the same already-collected physical snapshot as every other
            # KEMS flow. This read-only audit never enters hardware authority.
            snapshot.shared_bus_ev_audit = assess_shared_bus_balance(
                snapshot,
                no_paid_export_mode=(
                    self.settings.simulation.export_tariff_status != "active"
                ),
                battery_positive_is_discharge=(
                    self.settings.simulation.battery_power_positive_is_discharge
                ),
                inverter_limit_kw=self.settings.control.inverter_limit_kw,
            ).to_dict()
            await self._ev_soc_sync.async_update(
                snapshot=snapshot,
                emergency_stop=self.settings.control.emergency_stop,
                trigger=self._last_ev_soc_sync_event,
            )
            self._last_ev_soc_sync_event = None
            now = dt_util.now()
            await self._export_commissioning_test.async_observe_snapshot(
                snapshot,
                now,
                self.settings.simulation,
            )

            # Forecast planning is calculated before history recording so the
            # exact decision that KEMS made at this point in time is retained
            # with the observation. That lets Full KEMS Forecast be replayed
            # historically without applying today's forecast to yesterday.
            planning_records = financial_replay_records(self._history.records)
            if (
                not planning_records
                or snapshot.timestamp > planning_records[-1].timestamp
            ):
                planning_records = [*planning_records, snapshot]
            planning_learned = self._learning.analyse(planning_records, now)
            planning_simulation = self._simulation.simulate_today(
                planning_records,
                now,
                self.settings.simulation,
                planning_learned.predicted_energy_until_offpeak_kwh,
                current_snapshot=snapshot,
            )
            forecast_started = perf_counter()
            forecast = await self._forecast.async_update(now)
            detail_seconds["forecast_refresh"] = round(
                perf_counter() - forecast_started, 3
            )
            forecast_plan = self._forecast_planning.plan(
                simulation=planning_simulation,
                learned=planning_learned,
                forecast=forecast,
                simulation_config=self.settings.simulation,
                forecast_config=self.settings.forecast,
                cheap_window_hours=self._cheap_window_hours(now),
            )
            self._annotate_snapshot_with_forecast(snapshot, forecast_plan)
            captured = await self._forecast_validation.async_capture(
                now,
                forecast,
                forecast_plan,
                planning_learned,
            )
            if captured:
                await self._forecast_validation.async_save()

            history_record_started = perf_counter()
            self._recent_import_observations.append(snapshot)
            await self._history.async_record(snapshot)
            # The independent cumulative-counter evidence must observe fresh
            # HA reports even when the separate sampled-history recorder does
            # not accept a snapshot. This is read-only; never use it for
            # dispatch, Happy Hour credits or speculative gap backfill.
            self._counter_evidence.observe(now=snapshot.timestamp)
            self._export_counter_evidence.observe(now=snapshot.timestamp)
            detail_seconds["history_record"] = round(
                perf_counter() - history_record_started, 3
            )
            checkpoint("physical_snapshot_forecast_history")
            # Dedicated short, restart-safe physical meter trace for booked
            # reward hours. Never substitute a digital-twin estimate for an
            # unknown section of the 16kWh per-hour import allowance.
            external_bookings = verified_octopus_joined_bookings(self.hass, now=now)
            # Read-only financial discovery since commissioning. Never pass
            # historical joined hours into the live controller or import gate.
            historical_reward_bookings = verified_octopus_joined_bookings(
                self.hass,
                now=now,
                historical_since=self.settings.roi.commissioning_date,
            )
            # Reporting proof: retain every independently joined one-hour
            # receipt before the controller aggregates adjacent sessions.
            # This changes no live charge or export authority.
            independent_hours = independently_confirmed_reward_hours(
                _controller_for(self).state
            )
            external_hours = independently_confirmed_reward_hours(
                {"bookings": external_bookings}
            )
            await self._happy_hour_import_ledger.async_observe(
                snapshot,
                now=now,
                confirmed_windows=[*independent_hours, *external_hours],
                historical_windows=[
                    *historical_reward_bookings,
                    *self._roi_rewards.historical_joined_bookings,
                ],
            )
            # Only independently joined Octopus hours may change the
            # customer-facing Happy Hour forecast. This is reporting-only:
            # it never changes Agile source slots or the FoxESS write gate.
            self._agile_smart_export._kems_confirmed_happy_hour_bookings = [
                dict(booking)
                for booking in external_bookings
                if isinstance(booking, dict)
                and booking.get("booking_source") == "octopus_joined_events"
                and booking.get("event_id")
            ]
            self._agile_smart_export._kems_happy_hour_display_control_config = (
                self.settings.control
            )
            self._agile_smart_export._kems_happy_hour_meter_samples = (
                self._happy_hour_import_ledger.samples
            )
            # Model replay consumes only independent exact booking identity,
            # never the physical import ledger's consumed kWh or battery SOC.
            from .kems_core.reward_replay import confirmed_reward_replay_windows

            self._agile_smart_export._kems_reward_replay_windows = (
                confirmed_reward_replay_windows(
                    self._happy_hour_import_ledger.replay_bookings,
                    now=now,
                )
            )
            self._agile_smart_export._kems_completed_happy_hour_bookings = [
                dict(record)
                for record in self._happy_hour_import_ledger.status.get(
                    "persisted_reward_windows", []
                )
                if record.get("booking_source") == "octopus_joined_events"
                and record.get("event_id")
            ]
            self._agile_smart_export._verified_happy_hour_grid_samples = (
                self._happy_hour_import_ledger.samples
            )
            self._agile_smart_export._latest_live_happy_hour_snapshot = snapshot
            records = financial_replay_records(self._history.records)
            self._forecast_validation.analyse(records, now)
            learned = self._learning.analyse(records, now)
            gas = self._gas.summarise(records, now)
            base_simulation = self._simulation.simulate_today(
                records,
                now,
                self.settings.simulation,
                learned.predicted_energy_until_offpeak_kwh,
                current_snapshot=snapshot,
            )
            checkpoint("live_simulation_and_learning")
            # Alpha9.125: 30-day multi-scenario and baseline-only replay are
            # reporting-only. Schedule a bounded executor run without awaiting
            # it: the live planner, physical SOC, Agile export and FoxESS writes
            # must never wait on a comparison that may take 25+ seconds.
            # Create a shallow immutable observation slice; scenario engines
            # read history only. Live snapshot is a separate dataclass copy
            # because later financial revaluation changes its export rate.
            detailed = bool(
                self.entry.options.get(CONF_DETAILED_COMPARISONS_ENABLED, True)
            )
            if self._scenario_report_gate.claim(now, detailed=detailed):
                try:
                    report_records = list(records)
                    report_snapshot = replace(snapshot)
                    if report_records and report_records[-1] is snapshot:
                        report_records[-1] = report_snapshot
                    self._scenario_report_task = self.hass.async_create_task(
                        self._async_refresh_scenario_reporting(
                            report_records,
                            now,
                            self.settings.simulation,
                            learned.predicted_energy_until_offpeak_kwh,
                            report_snapshot,
                            detailed,
                        )
                    )
                except Exception as err:
                    self._scenario_report_gate.fail(err)
                    LOGGER.exception("Could not start read-only scenario replay")
            scenarios = self._scenario_report_gate.cached(
                now, detailed=detailed
            ) or ScenarioComparisonState(generated_at=now)
            checkpoint("scenario_reporting_schedule")
            agile_backfill_started = perf_counter()
            agile_records = await self._agile_history_backfill.async_records(
                native_records=records,
                now=now,
                tariff=self.settings.tariff,
                config=self.settings.simulation,
            )
            agile_backfill_seconds = round(perf_counter() - agile_backfill_started, 3)
            # Alpha9.96: bind one scan-scoped verified physical battery
            # energy lower bound before price/deadline plan construction.
            # The independent settled digital twin remains unchanged.
            selected_export_tariff = export_tariff_type_from_options(self.entry.options)
            if selected_export_tariff == EXPORT_TARIFF_TYPE_AGILE:
                self._paid_agile_energy_evidence = (
                    self._paid_agile_physical_energy.observe(
                        snapshot,
                        self.settings.simulation,
                        self.settings.control,
                        now=now,
                    )
                )
            else:
                self._paid_agile_physical_energy.reset()
                self._paid_agile_energy_evidence = None
            self._agile_smart_export._kems_physical_planning_context = (
                {
                    "snapshot": snapshot,
                    "evidence": self._paid_agile_energy_evidence,
                    "control": self.settings.control,
                    "forecast_plan": forecast_plan,
                    "learned": planning_learned,
                }
                if (
                    selected_export_tariff == EXPORT_TARIFF_TYPE_AGILE
                    and self.settings.control.operating_mode == "control"
                    and not self.settings.control.emergency_stop
                    and not snapshot.saving_session_active
                    and not snapshot.cheap_period_confirmed
                )
                else None
            )
            # Reset bounded per-scan reporting timings before the Agile
            # publication sequence; no intermediate state is reused.
            self._agile_smart_export._kems_agile_publication_profile = {}
            agile_planning_started = perf_counter()
            agile_planning_thread_cpu_started = thread_time()
            # The authoritative settled-day pass below republishes the entire
            # read-only Agile presentation in this *same* scan. Defer only the
            # redundant first manager publication, NOT its calculations, rates,
            # cache verification, or any physical-control gate. The manager's
            # standalone callers retain immediate publication by default.
            self._agile_smart_export._kems_defer_initial_agile_publication = True
            try:
                await self._agile_smart_export.async_update(
                    records=agile_records,
                    now=now,
                    config=self.settings.simulation,
                    learned=learned,
                    forecast=forecast,
                    forecast_plan=forecast_plan,
                    tariff=self.settings.tariff,
                )
            finally:
                self._agile_smart_export._kems_defer_initial_agile_publication = False
            agile_planning_seconds = round(perf_counter() - agile_planning_started, 3)
            agile_planning_thread_cpu_seconds = max(
                thread_time() - agile_planning_thread_cpu_started, 0.0
            )
            manager_base_seconds = float(
                getattr(self._agile_smart_export, "_performance_detail", {}).get(
                    "total_manager_base_seconds", agile_planning_seconds
                )
            )
            detail_seconds["agile_manager_wrapper_seconds"] = round(
                max(agile_planning_seconds - manager_base_seconds, 0.0), 3
            )
            manager_base_cpu_seconds = float(
                getattr(self._agile_smart_export, "_performance_detail", {}).get(
                    "manager_base_thread_cpu_seconds", 0.0
                )
            )
            wrapper_cpu_seconds = max(
                agile_planning_thread_cpu_seconds - manager_base_cpu_seconds, 0.0
            )
            detail_seconds["agile_manager_wrapper_thread_cpu_seconds"] = round(
                wrapper_cpu_seconds, 3
            )
            detail_seconds["agile_manager_wrapper_non_cpu_seconds"] = round(
                max(
                    agile_planning_seconds - manager_base_seconds - wrapper_cpu_seconds,
                    0.0,
                ),
                3,
            )
            # This is measured wall-minus-current-thread CPU, not evidence of
            # a specific asyncio task, rate provider, or causative bottleneck.
            # No replay, publication, or physical-control ordering changes.
            # Read-only, nested wall/CPU timings. All three _publish calls
            # remain in their original same-scan order because each enriches
            # the rolling/flow state used by later managers and live control.
            for owner, attribute in (
                ("flow", "_kems_flow_live_update_performance"),
                ("canonical", "_kems_canonical_live_update_performance"),
                ("solar", "_kems_solar_live_update_performance"),
            ):
                layer = getattr(self._agile_smart_export, attribute, None)
                if not isinstance(layer, dict):
                    continue
                for name, duration in layer.items():
                    if (
                        isinstance(duration, (int, float))
                        and not isinstance(duration, bool)
                        and isfinite(duration)
                    ):
                        detail_seconds[f"agile_live_{owner}_{name}"] = duration
            for phase, phase_stats in getattr(
                self._agile_smart_export, "_kems_agile_publication_profile", {}
            ).items():
                if not isinstance(phase_stats, dict):
                    continue
                seconds = phase_stats.get("seconds")
                calls = phase_stats.get("calls")
                if isinstance(seconds, (int, float)) and isfinite(seconds):
                    detail_seconds[f"agile_publish_{phase}_seconds"] = round(seconds, 3)
                if isinstance(calls, int):
                    detail_seconds[f"agile_publish_{phase}_calls"] = calls
            checkpoint("agile_rolling_price_optimisation")

            # Alpha9.123 financial solar-routing SHADOW. This is deliberately
            # outside the FoxESS write-authority and ControlState paths.
            # Never let advisory evaluation or sensor publication fail a
            # production control scan, and never feed its result to a writer.
            try:
                solar_shadow = evaluate_solar_routing_shadow(
                    now=now,
                    agile_state=self._agile_smart_export.state,
                    snapshot=snapshot,
                    forecast=forecast,
                    forecast_plan=forecast_plan,
                    config=self.settings.simulation,
                    paid_agile_selected=(
                        selected_export_tariff == EXPORT_TARIFF_TYPE_AGILE
                    ),
                )
                # #365: advisory pilot evidence is only a read-only overlay.
                # The KH7 mode select is currently a command_entity observation,
                # NOT an independent hardware readback. No feed-in-mode writer
                # consumes either the financial or physical pilot verdict.
                solar_shadow["pilot_readiness"] = assess_solar_pilot_readiness(
                    solar_shadow=solar_shadow,
                    snapshot=snapshot,
                    work_mode_observation=balance_probe.get("work_mode"),
                )
                publish_solar_routing_shadow(self._agile_smart_export, solar_shadow)
            except Exception as exc:
                LOGGER.exception("Read-only Alpha9.123 solar-routing shadow failed")
                # A missing advisory result is otherwise indistinguishable
                # from successful evaluation that found no solar opportunity.
                # Record an explicit fail-closed marker; never enter Control.
                try:
                    publish_solar_routing_shadow(
                        self._agile_smart_export,
                        {
                            "status": "evaluation_failed",
                            "reason": "Read-only solar routing evaluation unavailable",
                            "error_type": type(exc).__name__,
                            "generated_at": now.isoformat(),
                            "scope": "shadow_only",
                            "reporting_only": True,
                            "hardware_writes": "forbidden",
                        },
                    )
                except Exception:
                    LOGGER.exception(
                        "Read-only solar-routing failure status publication failed"
                    )

            # Reward-hour import cannot use a five-minute cached ledger near
            # the strict hourly cap. Refresh only the physical event budget
            # each scan, without replaying the expensive Agile simulation.
            self._agile_smart_export.refresh_live_happy_hour_budget(
                now=now,
                config=self.settings.simulation,
            )

            # Actual/live export money follows the user's selected tariff, not
            # the fixed 12p comparison benchmark used by legacy proposal replay.
            # Agile is valued interval-by-interval against published Region L
            # half-hour rates; no-paid-export is always zero and fixed retains
            # the configured fixed export rate.
            tariff_type = export_tariff_type_from_options(self.entry.options)
            agile_state = self._agile_smart_export.state
            paid_start_raw = self.entry.options.get("paid_export_accounting_started_at")
            paid_start = None
            if tariff_type != EXPORT_TARIFF_TYPE_NONE:
                try:
                    paid_start = datetime.fromisoformat(str(paid_start_raw))
                    if paid_start.tzinfo is None:
                        paid_start = None
                except (TypeError, ValueError):
                    paid_start = None
            actual_export_income = (
                actual_export_income_pence(
                    records,
                    now,
                    tariff_type=tariff_type,
                    fixed_rate_pence=self.settings.simulation.export_rate_pence,
                    agile_state=agile_state,
                    activation_cutoff=paid_start,
                )
                if tariff_type == EXPORT_TARIFF_TYPE_NONE or paid_start is not None
                else 0.0  # No verified cutoff: book no speculative income.
            )
            base_simulation = revalue_actual_export_income(
                base_simulation,
                actual_export_income,
            )
            selected_export_rate = current_export_rate_pence(
                tariff_type=tariff_type,
                fixed_rate_pence=self.settings.simulation.export_rate_pence,
                agile_state=agile_state,
            )
            if selected_export_rate is not None:
                snapshot.current_export_rate = selected_export_rate
            elif tariff_type == EXPORT_TARIFF_TYPE_AGILE:
                # Fail closed if Agile publication is temporarily unavailable;
                # never present the legacy fixed benchmark as a live Agile rate.
                snapshot.current_export_rate = None

            # Retain the authoritative pre-control settlement pass on every
            # scan. Capture settled evidence BEFORE the shadow recorder can
            # append or correct a half-hour during this scan.
            settled_before_shadow = settled_half_hour_snapshot(
                self._shadow_validation._settled
            )
            pre_settlement_started = perf_counter()
            pre_settlement_cpu_started = thread_time()
            with coalesce_identical_settlement_publications(
                self._agile_smart_export
            ) as pre_publication_stats:
                pre_settlement = (
                    self._agile_smart_export.reconcile_current_day_settlements(
                        settled_half_hours=list(self._shadow_validation._settled),
                        now=now,
                    )
                )
            settlement_publication_stats["precontrol"] = pre_publication_stats.summary()
            pre_detail = (
                pre_settlement.get("current_day_settlement_reconciliation", {})
                if isinstance(pre_settlement, dict)
                else {}
            )
            pre_timing = pre_detail.get("performance", {})
            if isinstance(pre_timing, dict):
                for key, value in pre_timing.items():
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        detail_seconds[f"precontrol_{key}"] = value
            pre_settlement_wall_seconds = perf_counter() - pre_settlement_started
            detail_seconds["precontrol_settlement_reconciliation"] = round(
                pre_settlement_wall_seconds, 3
            )
            detail_seconds["precontrol_settlement_thread_cpu_seconds"] = round(
                thread_time() - pre_settlement_cpu_started, 3
            )
            accounted = pre_timing.get("total_seconds", 0.0)
            if not isinstance(accounted, (int, float)) or not isfinite(accounted):
                accounted = 0.0
            detail_seconds["precontrol_settlement_unattributed_seconds"] = round(
                max(pre_settlement_wall_seconds - accounted, 0.0), 3
            )
            flow_timing = getattr(
                self._agile_smart_export, "_kems_flow_settlement_performance", {}
            )
            if isinstance(flow_timing, dict):
                for name, duration in flow_timing.items():
                    if isinstance(duration, (int, float)) and isfinite(duration):
                        detail_seconds[f"precontrol_flow_{name}"] = duration
            agile_state = self._agile_smart_export.state
            simulation = reconciled_current_day_simulation(
                base_simulation,
                agile_state,
            )

            quality = assess_quality(
                snapshot,
                self.entities.configured_snapshot_fields(),
            )
            if base_simulation.no_export_mode_active:
                control_simulation = (
                    self._simulation.legacy_no_export_control_view(
                        snapshot,
                        records,
                        self.settings.simulation,
                        learned.predicted_energy_until_offpeak_kwh,
                        base_simulation,
                    )
                    if self.settings.control.operating_mode == "control"
                    else base_simulation
                )
                _, shadow_simulation, _alignment = aligned_agile_control_views(
                    simulation,
                    agile_state,
                )
            elif tariff_type == EXPORT_TARIFF_TYPE_AGILE:
                # Agile Outgoing alone inherits the exact rolling Agile target.
                control_simulation, shadow_simulation, _alignment = (
                    aligned_agile_control_views(simulation, agile_state)
                )
            else:
                # Fixed export uses the normal fixed-rate KEMS simulation.
                # Never let the Agile comparison replay become physical intent
                # merely because any paid export tariff is active.
                control_simulation = simulation
                shadow_simulation = simulation
                _alignment = {
                    "active": False,
                    "basis": "fixed export uses fixed-rate KEMS simulation",
                    "hardware_writes": "separate bounded backend authority",
                }
            control_plan_started = perf_counter()
            control = self._control.plan(
                snapshot,
                control_simulation,
                now,
                self.settings.control,
            )
            physical_grid_veto = bool(
                control.operating_mode == "control"
                and physical_grid_dispatch_blocked(snapshot)
            )
            physical_grid_veto_plan = control
            alpha969_shadow_plan: dict[str, object] = {}
            if (
                control.operating_mode == "control"
                and base_simulation.no_export_mode_active
                and snapshot.cheap_period_confirmed
                and not snapshot.saving_session_active
            ):
                # This independent proposal is visible while the *legacy*
                # Control-mode plan continues through normal write authority.
                # Never feed the Alpha9.69 proposal into a FoxESS or Ohme
                # backend, including the Happy Hour overlay path.
                proposal = self._control.plan(
                    snapshot,
                    base_simulation,
                    now,
                    replace(self.settings.control, operating_mode="shadow"),
                )
                alpha969_shadow_plan = {
                    "status": (
                        "shadow_only"
                        if proposal.alpha969_routing_shadow_only
                        else "higher_priority"
                    ),
                    "operating_reason": proposal.operating_reason,
                    "desired_work_mode": proposal.desired_work_mode,
                    "desired_min_soc_percent": proposal.desired_min_soc_percent,
                    "desired_charge_power_kw": proposal.desired_charge_power_kw,
                    "desired_battery_to_home_power_kw": (
                        proposal.desired_battery_to_home_power_kw
                    ),
                    "desired_ev_charging_allowed": (
                        proposal.desired_ev_charging_allowed
                    ),
                    "blocked_reason": proposal.blocked_reason,
                    "next_action": proposal.next_action,
                    "hardware_write_authorised": False,
                }
            if (
                tariff_type == EXPORT_TARIFF_TYPE_AGILE
                and not snapshot.saving_session_active
            ):
                # Power Down remains outside Alpha9.82's new export authority.
                # Do not let the Agile overlay erase the ControlEngine's explicit
                # power_down_session reason before the backend can fail closed.
                control = align_agile_control_state(
                    control,
                    control_simulation,
                    agile_state,
                    self.settings.control,
                    snapshot=snapshot,
                )
            happy_hour_plan = agile_state.get("happy_hour_plan")
            if not isinstance(happy_hour_plan, dict):
                happy_hour_plan = {}
            power_down_plan = agile_state.get("power_down_priority")
            if not isinstance(power_down_plan, dict):
                power_down_plan = {}
            if snapshot.saving_session_active or power_down_plan.get("active"):
                # Independent override even if retained Happy Hour ledger data
                # is late: Power Down always owns event-time dispatch and EV.
                happy_hour_plan["happy_hour_import_authority_active"] = False
                happy_hour_plan["ev_happy_hour_allowed"] = False
            happy_hour_live_charge_kw = verified_live_happy_hour_charge_kw(
                booking=_controller_for(self).state,
                context=happy_hour_plan,
                snapshot=snapshot,
                simulation_config=self.settings.simulation,
                control_config=self.settings.control,
                now=now,
                power_down_active=bool(
                    snapshot.saving_session_active or power_down_plan.get("active")
                ),
                grid_available=bool(control.grid_available),
            )
            happy_hour_plan["physical_charge_authorised"] = bool(
                happy_hour_live_charge_kw > 0.001
            )
            happy_hour_plan["physical_charge_target_kw"] = happy_hour_live_charge_kw
            happy_hour_house_grid_hold = verified_live_happy_hour_house_grid_hold(
                booking=_controller_for(self).state,
                context=happy_hour_plan,
                snapshot=snapshot,
                control=control,
                now=now,
                power_down_active=bool(
                    snapshot.saving_session_active or power_down_plan.get("active")
                ),
            )
            happy_hour_plan["physical_house_grid_hold_authorised"] = (
                happy_hour_house_grid_hold
            )
            control = apply_happy_hour_control(control, snapshot, happy_hour_plan)
            # Alpha9.138: physical Happy Hour preparation must use a separately
            # confirmed joined window, physical FoxESS charge-space evidence,
            # and the SAME-SCAN conservative household export budget. Never
            # promote the independent simulated headroom forecast to a writer.
            # This only forms intent; the paid-Agile physical reserve guard and
            # downstream FoxESS EV/SOC/DNO/commissioning checks still decide.
            control, self._happy_hour_preparation_dispatch = (
                apply_verified_happy_hour_preparation(
                    control,
                    booking=_controller_for(self).state,
                    context=happy_hour_plan,
                    agile_state=agile_state,
                    snapshot=snapshot,
                    now=now,
                    config=self.settings.control,
                    simulation_config=self.settings.simulation,
                    power_down_active=bool(
                        snapshot.saving_session_active
                        or power_down_plan.get("active")
                        or power_down_plan.get("reserve_required_before_next_cheap")
                    ),
                    agile_selected=tariff_type == EXPORT_TARIFF_TYPE_AGILE,
                )
            )
            # An Octopus Power Down must be both joined and inside its actual
            # event window. Mere simulation intent never grants live authority.
            power_down_export_authorised = bool(
                tariff_type == EXPORT_TARIFF_TYPE_AGILE
                and control.operating_reason == "power_down_session"
                and active_joined_power_down_window(
                    joined=bool(snapshot.saving_session_joined),
                    active=bool(snapshot.saving_session_active),
                    start=snapshot.saving_session_start,
                    end=snapshot.saving_session_end,
                    now=now,
                )
            )
            detail_seconds["control_plan_and_event_overlays"] = round(
                perf_counter() - control_plan_started, 3
            )
            physical_guard_started = perf_counter()
            # Physically constrain paid Agile before any FoxESS writes. The
            # simulation / financial / shadow plan remains unchanged.
            if tariff_type == EXPORT_TARIFF_TYPE_AGILE:
                (
                    ev_export_safe,
                    self._paid_agile_last_unplugged_at,
                    ev_export_evidence,
                ) = assess_paid_agile_ev_continuity(
                    snapshot,
                    now=now,
                    last_confirmed_unplugged_at=self._paid_agile_last_unplugged_at,
                )
                connected_idle_grace = (
                    self._paid_agile_connected_idle_continuity.assess(snapshot, now=now)
                )
                if not ev_export_safe and connected_idle_grace:
                    ev_export_safe = True
                    ev_export_evidence = "bounded_connected_idle_source_grace"
                unplugged_grace = self._paid_agile_unplugged_continuity.assess(
                    snapshot, now=now
                )
                if not ev_export_safe and unplugged_grace:
                    ev_export_safe = True
                    ev_export_evidence = "bounded_unplugged_physical_source_grace"
                control, self._agile_live_reserve_status = (
                    guard_paid_agile_physical_export(
                        control,
                        snapshot,
                        forecast_plan,
                        self.settings.simulation,
                        self.settings.control,
                        now=now,
                        ev_export_safe=ev_export_safe,
                        ev_export_evidence=ev_export_evidence,
                        power_down_export_authorised=power_down_export_authorised,
                        learned=planning_learned,
                        physical_energy_evidence=self._paid_agile_energy_evidence,
                        connected_idle_continuity=(
                            self._paid_agile_connected_idle_continuity
                        ),
                        unplugged_continuity=self._paid_agile_unplugged_continuity,
                    )
                )
                self._happy_hour_preparation_dispatch["authorised_final_export_kw"] = (
                    control.desired_battery_export_power_kw
                )
                self._happy_hour_preparation_dispatch["physical_guard_status"] = (
                    self._agile_live_reserve_status.get("status")
                )
                self._happy_hour_preparation_dispatch["physical_guard_reason"] = (
                    self._agile_live_reserve_status.get("reason")
                )
            else:
                self._paid_agile_last_unplugged_at = None
                self._paid_agile_connected_idle_continuity.clear()
                self._paid_agile_unplugged_continuity.clear()
                self._paid_agile_physical_energy.reset()
                self._paid_agile_energy_evidence = None
                self._agile_live_reserve_status = {
                    "status": "not_agile",
                    "permitted_export_kw": 0.0,
                }

            detail_seconds["physical_export_reserve_guard"] = round(
                perf_counter() - physical_guard_started, 3
            )
            ev_hold_started = perf_counter()
            # Paid Agile's confirmed-cheap Force Charge may need the same
            # already-reviewed EV/MinSOC hold as No paid export. This never
            # grants Force Charge on an unconfirmed Intelligent slot.
            ev_hold_source_uncertain = self._ev_hold_source_uncertain()
            previous_ev_floor = self._ev_grid_hold.status.get("latched_min_soc_percent")
            measured_ohme_hold = measured_ohme_ev_charge_active(snapshot)
            observed_ohme_hold_latched = bool(
                self._ev_grid_hold.status.get("observed_ohme_hold_active")
            )
            paid_agile_ev_hold_eligible = bool(
                tariff_type == EXPORT_TARIFF_TYPE_AGILE
                and not snapshot.saving_session_active
                and control.desired_battery_export_power_kw <= 0.001
                and control.desired_work_mode in {"Force Charge", "Self Use"}
                and (
                    snapshot.cheap_period_confirmed
                    or measured_ohme_hold
                    or observed_ohme_hold_latched
                    or (previous_ev_floor is not None and ev_hold_source_uncertain)
                )
            )
            ohme_status_state = self.hass.states.get(self.entities.ev_status)
            ohme_finished = bool(
                ohme_status_state is not None
                and str(ohme_status_state.state).strip().lower()
                in {"finished", "completed", "unplugged", "disconnected"}
            )
            # The asynchronous charging-report fallback may only preserve
            # an already owned and physically verified regular overnight hold.
            prior_foxess = self._foxess_control.status
            verified_overnight_hold = bool(
                prior_foxess.get("owned_by_kems") is True
                and prior_foxess.get("cheap_period_confirmed") is True
                and prior_foxess.get("last_applied_action")
                in {"self_use", "force_charge"}
                and prior_foxess.get("last_verified_min_soc_on_grid") == 100.0
                and prior_foxess.get("observed_min_soc_on_grid") == 100.0
            )
            control = await self._ev_grid_hold.async_apply(
                snapshot,
                control,
                self.settings.control,
                no_paid_export_mode=(
                    base_simulation.no_export_mode_active or paid_agile_ev_hold_eligible
                ),
                source_uncertain=ev_hold_source_uncertain,
                source_grace_seconds=_ALPHA975_EV_HOLD_SOURCE_GRACE_SECONDS,
                ohme_finished=ohme_finished,
                verified_overnight_hold=verified_overnight_hold,
            )
            control = protect_fixed_overnight_grid_supply(
                snapshot, control, self.settings.control
            )
            ev_hold_state = self._ev_grid_hold.status
            control, stress_started = (
                await self._export_commissioning_test.async_control_override(
                    control=control,
                    snapshot=snapshot,
                    agile_state=agile_state,
                    config=self.settings.control,
                    backend_status=self._foxess_control.status,
                    no_paid_export_mode=base_simulation.no_export_mode_active,
                    paid_agile_mode=tariff_type == EXPORT_TARIFF_TYPE_AGILE,
                    emergency_stop=bool(self.settings.control.emergency_stop),
                    ev_hold_active=self._export_commissioning_ev_hold_active(),
                    now=now,
                )
            )
            if stress_started:
                self._schedule_export_commissioning_timeout()
            # The 15% floor protects deliberate export; once the FoxESS
            # decision is genuinely house-only Self Use, the battery can
            # serve the house down to the independent 10% hard floor. Do
            # this after higher-priority EV, event and commissioning overlays.
            if tariff_type == EXPORT_TARIFF_TYPE_AGILE:
                control, house_floor_applied = (
                    allow_paid_agile_house_discharge_to_ten_percent(
                        control,
                        snapshot,
                        ev_export_safe=ev_export_safe,
                        power_down_active=bool(
                            snapshot.saving_session_active
                            or power_down_plan.get("active")
                            or power_down_plan.get("reserve_required_before_next_cheap")
                        ),
                    )
                )
                self._agile_live_reserve_status["house_only_min_soc_ten_applied"] = (
                    house_floor_applied
                )
            if physical_grid_veto:
                # Final independent veto after all tariff, event and EV
                # overlays: no discretionary grid dispatch can reappear.
                control = replace(
                    physical_grid_veto_plan,
                    desired_charge_power_kw=0.0,
                    desired_battery_export_power_kw=0.0,
                    desired_total_discharge_power_kw=(
                        physical_grid_veto_plan.desired_battery_to_home_power_kw
                    ),
                    desired_grid_export_allowed=False,
                    desired_ev_charging_allowed=False,
                    grid_available=False,
                    island_mode_active=True,
                )
                happy_hour_live_charge_kw = 0.0
                happy_hour_house_grid_hold = False
                happy_hour_plan.update(
                    happy_hour_import_authority_active=False,
                    physical_charge_authorised=False,
                    physical_charge_target_kw=0.0,
                    physical_house_grid_hold_authorised=False,
                    ev_happy_hour_allowed=False,
                )
                power_down_export_authorised = False
            detail_seconds["ev_hold_and_export_commissioning"] = round(
                perf_counter() - ev_hold_started, 3
            )
            shadow_started = perf_counter()
            # The ordinary Agile routing is not the reward-hour twin outcome.
            # Apply the independent model only to this transient shadow view.
            if control.operating_reason == "happy_hour_reward_hour":
                shadow_simulation = verified_reward_shadow_outcome(
                    shadow_simulation,
                    booking=_controller_for(self).state,
                    context=happy_hour_plan,
                    now=now,
                    config=self.settings.simulation,
                    power_down_active=bool(
                        snapshot.saving_session_active or power_down_plan.get("active")
                    ),
                )
            await self._shadow_validation.async_update(
                snapshot=snapshot,
                simulation=shadow_simulation,
                control=control,
                now=now,
                config=self.settings.control,
                agile_state=agile_state,
            )
            detail_seconds["shadow_recorder"] = round(
                perf_counter() - shadow_started, 3
            )
            checkpoint("control_and_physical_safety_planning")
            # The authoritative pre-control settlement pass already rebuilt
            # and republished today's state. Avoid a redundant second publish
            # unless the recorder appended or corrected a settled half-hour.
            # Deep copying the pre-shadow evidence also detects nested edits.
            post_shadow_settlement_changed = settled_half_hours_changed(
                settled_before_shadow,
                self._shadow_validation._settled,
            )
            if post_shadow_settlement_changed:
                post_settlement_started = perf_counter()
                with coalesce_identical_settlement_publications(
                    self._agile_smart_export
                ) as post_publication_stats:
                    post_settlement = (
                        self._agile_smart_export.reconcile_current_day_settlements(
                            settled_half_hours=list(self._shadow_validation._settled),
                            now=now,
                        )
                    )
                settlement_publication_stats["postshadow"] = (
                    post_publication_stats.summary()
                )
                post_detail = (
                    post_settlement.get("current_day_settlement_reconciliation", {})
                    if isinstance(post_settlement, dict)
                    else {}
                )
                post_timing = post_detail.get("performance", {})
                if isinstance(post_timing, dict):
                    for key, value in post_timing.items():
                        if isinstance(value, (int, float)) and not isinstance(
                            value, bool
                        ):
                            detail_seconds[f"postshadow_{key}"] = value
                detail_seconds["postshadow_settlement_reconciliation"] = round(
                    perf_counter() - post_settlement_started, 3
                )
            else:
                detail_seconds["postshadow_settlement_reconciliation"] = 0.0
            agile_state = self._agile_smart_export.state
            simulation = reconciled_current_day_simulation(
                base_simulation,
                agile_state,
            )

            reporting_started = perf_counter()
            advice = self._advice.evaluate(
                snapshot,
                learned,
                self.settings.simulation,
                gas,
                happy_hour_reward_active=bool(
                    happy_hour_house_grid_hold or happy_hour_live_charge_kw > 0.001
                ),
            )
            whole_home = self._whole_home.summarise(snapshot, simulation, gas)
            roi_simulation = self._export_commissioning_test.roi_adjusted_simulation(
                simulation,
                now,
            )
            detail_seconds["financial_snapshot_advice"] = round(
                perf_counter() - reporting_started, 3
            )
            lifetime_started = perf_counter()
            # Alpha9.168: once confirmed one-hour physical meter windows are
            # recovered after a guarded restart, restore their original-day
            # financial receipts using retained historical import rates only.
            # No historical observation grants live charge/export authority.
            stored_windows = self._happy_hour_import_ledger.status[
                "persisted_reward_windows"
            ]
            retained_receipts = self._lifetime.happy_hour_verified_receipts
            incomplete_windows = [
                window
                for window in stored_windows
                if (str(window.get("start")), str(window.get("end")))
                not in {
                    (str(item.get("start")), str(item.get("end")))
                    for item in retained_receipts
                    if item.get("completed")
                }
            ]
            recovery_key = (
                tuple(
                    (str(w.get("start")), str(w.get("end"))) for w in incomplete_windows
                ),
                len(records),
                len(self._happy_hour_import_ledger.samples),
            )
            if incomplete_windows and recovery_key != getattr(
                self, "_last_happy_hour_financial_recovery_key", None
            ):
                recovered = restore_completed_financial_reward_receipts(
                    confirmed_windows=incomplete_windows,
                    physical_samples=self._happy_hour_import_ledger.samples,
                    historical_snapshots=records,
                    now=now,
                )
                if recovered:
                    await self._lifetime.async_reconcile_completed_happy_hour_receipts(
                        recovered, now=now
                    )
                self._last_happy_hour_financial_recovery_key = recovery_key

            # Read-only settlement estimate; never changes FoxESS authority,
            # quoted import tariff, meter energy or supplier payment status.
            happy_hour_credit = estimate_happy_hour_credit(
                plan=happy_hour_plan,
                bookings=_controller_for(self).state,
                now=now,
                import_rate_pence=snapshot.current_import_rate,
                gross_import_cost_pence=simulation.actual_import_cost_pence,
                persisted_confirmed_windows=(
                    self._happy_hour_import_ledger.status["persisted_reward_windows"]
                ),
                verified_receipts=self._lifetime.happy_hour_verified_receipts,
            )
            stored_lifetime = await self._lifetime.async_update(
                roi_simulation,
                gas,
                now,
                self.settings.roi,
                happy_hour_estimated_credit_pence=(
                    happy_hour_credit["estimated_credit_pence"]
                ),
                happy_hour_credited_import_kwh=(
                    happy_hour_credit["credited_import_kwh"]
                ),
                happy_hour_verified_receipts=(
                    happy_hour_credit["verified_hour_receipts"]
                ),
            )
            lifetime = LifetimeLedger.from_dict(stored_lifetime.to_dict())
            periods = self._lifetime.period_summaries(now)
            # Only the long-term projection uses a completed-day yield.
            # Keep today's replay, lifetime ledger and physical control unchanged.
            projection_simulation = roi_simulation
            projection_basis = "current_model_rate"
            projection_days = 0
            if (
                selected_export_tariff == EXPORT_TARIFF_TYPE_AGILE
                and roi_simulation.export_tariff_active
            ):
                yield_pence, projection_days = recent_recorded_export_yield(
                    self._lifetime.completed_daily_meter_totals,
                    today=now.date(),
                    commissioning_date=self.settings.roi.commissioning_date,
                )
                if yield_pence is not None:
                    projection_simulation = replace(
                        roi_simulation,
                        effective_export_rate_pence=max(yield_pence, 0.0),
                    )
                    projection_basis = "recent_recorded_gross_export_yield"
                else:
                    projection_basis = "current_model_rate_insufficient_history"
            roi = self._roi.evaluate(
                lifetime,
                projection_simulation,
                now,
                self.settings.roi,
            )
            roi = replace(
                roi,
                projection_export_rate_pence=(
                    projection_simulation.effective_export_rate_pence
                    if projection_simulation.export_tariff_active
                    else 0.0
                ),
                projection_export_rate_basis=projection_basis,
                projection_export_rate_days=projection_days,
            )
            detail_seconds["lifetime_periods_and_roi"] = round(
                perf_counter() - lifetime_started, 3
            )
            power_down_started = perf_counter()
            last_power_down = await self._power_down.async_update(
                snapshot,
                simulation,
                control,
                now,
                agile_state=agile_state,
            )
            detail_seconds["power_down_reporting"] = round(
                perf_counter() - power_down_started, 3
            )
            # Reward accounting remains a separate read-only financial store.
            # Never add normal Agile export income again. Each completed
            # Happy Hour or independently supported Power Down bonus has a
            # stable event identity across scans, restarts and day rollover.
            completed_power_downs = getattr(
                self._power_down, "_completed_history", None
            )
            if completed_power_downs is None:
                completed_power_downs = [last_power_down]
            # Do not infer full-hour kWh from a partial or missing meter log.
            # The provisional ROI entry is independently keyed by joined
            # hour, then *replaced* by its completed meter-backed receipt.
            verified_happy_hour_receipts = self._lifetime.happy_hour_verified_receipts
            witnessed_reward_windows = [
                *(_controller_for(self).state.get("bookings", []) or []),
                *(
                    self._happy_hour_import_ledger.status.get(
                        "persisted_reward_windows", []
                    )
                    or []
                ),
            ]
            provisional_happy_hours = estimate_partial_reward_hours(
                windows=witnessed_reward_windows,
                readings=self._happy_hour_import_ledger.samples,
                completed_receipts=verified_happy_hour_receipts,
                now=now,
            )
            # Historical five-minute readings are lower-confidence estimates;
            # calculate only when newly completed joined-hour identities appear,
            # not on every five-minute history append or fast control scan.
            historical_completed = [
                booking
                for booking in historical_reward_bookings
                if datetime.fromisoformat(str(booking["end"])) <= now
            ]
            historical_credit_key = tuple(
                sorted(
                    (str(item["start"]), str(item["end"]))
                    for item in historical_completed
                )
            )
            if historical_credit_key != getattr(
                self, "_historical_reward_backfill_key", None
            ):
                self._historical_reward_credit_cache = (
                    estimate_historical_happy_hour_credits(
                        confirmed_bookings=historical_completed,
                        history=records,
                        completed_receipts=verified_happy_hour_receipts,
                        now=now,
                    )
                )
                self._historical_reward_backfill_key = historical_credit_key
            historical_estimates = getattr(self, "_historical_reward_credit_cache", [])
            # Read the configured Octopus Power Down event's already-published
            # joined history; no extra API calls, event joins or hardware writes.
            supplier_event_id = self.entities.saving_session_events
            supplier_event_state = (
                self.hass.states.get(supplier_event_id) if supplier_event_id else None
            )
            supplier_joined_events = (
                supplier_event_state.attributes.get("joined_events", ())
                if supplier_event_state is not None
                else ()
            )
            await self._roi_rewards.async_observe(
                verified_happy_hour_receipts,
                list(completed_power_downs),
                now=now,
                late_power_down_estimates=self._supplier_intervals.late_power_down_evidence[
                    "events"
                ],
                supplier_power_down_events=(
                    supplier_joined_events
                    if isinstance(supplier_joined_events, (list, tuple))
                    else ()
                ),
                provisional_happy_hours=[
                    *historical_estimates,
                    *provisional_happy_hours,
                ],
                historical_bookings=historical_reward_bookings,
            )
            # Rebuild a separate reporting projection from native closed-day
            # rows. Never chain corrections or rewrite control/settlement data.
            try:
                historical_roi = self._supplier_intervals.reviewed_historical_roi(
                    self._lifetime.completed_daily_financial_totals,
                    records,
                    now=now,
                    commissioning_date=self.settings.roi.commissioning_date,
                    ev_cost_buckets=self._ev_charge_trace.financial_cost_buckets,
                )
                roi = apply_historical_roi_projection(roi, historical_roi)
            except Exception:
                LOGGER.exception(
                    "KEMS historical ROI review unavailable; native value retained"
                )
            roi = apply_reward_roi(
                roi,
                self._roi_rewards.totals(now, self.settings.roi.commissioning_date),
            )
            roi = replace(
                roi,
                reward_audit=self._roi_rewards.audit(
                    now,
                    self.settings.roi.commissioning_date,
                    bookings=[
                        *historical_reward_bookings,
                        *(_controller_for(self).state.get("bookings", []) or []),
                    ],
                    events=completed_power_downs,
                ),
            )
            phase = self._phase(
                learned.ready,
                simulation.ready,
                control.operating_mode,
            )
            provisional = KEMSData(
                snapshot=snapshot,
                learned=learned,
                gas=gas,
                advice=advice,
                simulation=simulation,
                scenarios=scenarios,
                whole_home=whole_home,
                lifetime=lifetime,
                roi=roi,
                quality=quality,
                control=control,
                forecast=forecast,
                forecast_plan=forecast_plan,
                last_power_down=last_power_down,
                periods=periods,
                # A booking alone or a simulated charge never switches an
                # appliance automation on. Read-only independent authority
                # also requires the current supplier-joined reward hour.
                happy_hour_active=verified_happy_hour_automation_active(
                    booking=_controller_for(self).state,
                    context=happy_hour_plan,
                    now=now,
                    physical_charge_target_kw=happy_hour_live_charge_kw,
                    physical_house_grid_hold=happy_hour_house_grid_hold,
                    power_down_active=bool(
                        snapshot.saving_session_active or power_down_plan.get("active")
                    ),
                ),
                history_samples=len(records),
                phase=phase,
                alpha969_shadow_plan=alpha969_shadow_plan,
            )
            checkpoint("financial_and_reporting_ledgers")
            commissioning = build_commissioning_snapshot(
                self.hass,
                self,
                data_override=provisional,
            )
            await self._commissioning_restart_proof.async_capture(commissioning)
            # Reporting and storage can span the end of a reward hour.
            # Recheck exact joined-hour authority at the hardware boundary.
            if (
                happy_hour_house_grid_hold or happy_hour_live_charge_kw > 0.001
            ) and not verified_happy_hour_automation_active(
                booking=_controller_for(self).state,
                context=happy_hour_plan,
                now=dt_util.now(),
                physical_charge_target_kw=happy_hour_live_charge_kw,
                physical_house_grid_hold=happy_hour_house_grid_hold,
                power_down_active=bool(
                    snapshot.saving_session_active or power_down_plan.get("active")
                ),
            ):
                # Do not reuse an old reward plan as paid-period dispatch.
                # The backend's existing release path owns the safe rollback.
                control = replace(
                    control,
                    plan_safe=False,
                    desired_work_mode="No change",
                    desired_charge_power_kw=0.0,
                    desired_battery_export_power_kw=0.0,
                    desired_grid_export_allowed=False,
                    desired_ev_charging_allowed=False,
                )
                happy_hour_live_charge_kw = 0.0
                happy_hour_house_grid_hold = False
                happy_hour_plan.update(
                    happy_hour_import_authority_active=False,
                    physical_charge_authorised=False,
                    physical_charge_target_kw=0.0,
                    physical_house_grid_hold_authorised=False,
                    ev_happy_hour_allowed=False,
                )
                provisional = replace(provisional, happy_hour_active=False)
                self.hass.async_create_task(self.async_request_refresh())
            foxess_control = await self._foxess_control.async_update(
                coordinator=self,
                control=control,
                snapshot=snapshot,
                technical_ready=bool(commissioning.get("ready_for_control")),
                restart_local_recovery_ready=restart_local_household_recovery_ready(
                    commissioning
                ),
                no_paid_export_mode=bool(simulation.no_export_mode_active),
                cheap_period_confirmed=bool(snapshot.cheap_period_confirmed),
                ev_hold_floor_percent=ev_hold_state.get("latched_min_soc_percent"),
                ev_connected=snapshot.ev_connected,
                paid_agile_ev_hold_eligible=paid_agile_ev_hold_eligible,
                ev_hold_source_grace_active=bool(
                    ev_hold_state.get("source_uncertainty_grace_active")
                ),
                pending_intelligent_ev_hold_active=bool(
                    ev_hold_state.get("pending_intelligent_ev_hold_active")
                ),
                observed_ohme_hold_active=bool(
                    ev_hold_state.get("observed_ohme_hold_active")
                ),
                commissioning_export_test=(
                    self._export_commissioning_test.hardware_authority_active
                ),
                force_restore=self._export_commissioning_test.restore_requested,
                power_down_export_authorised=power_down_export_authorised,
                happy_hour_charge_authorised=happy_hour_live_charge_kw > 0.001,
                happy_hour_house_grid_hold_authorised=happy_hour_house_grid_hold,
            )
            reward_end = None
            if happy_hour_plan.get("happy_hour_import_authority_active") is True:
                raw_end = happy_hour_plan.get("current_reward_hour_end")
                if isinstance(raw_end, str):
                    reward_end = dt_util.parse_datetime(raw_end)
            self._schedule_reward_boundary_refresh(reward_end)
            if foxess_control.get("cheap_boundary_stop_mode_acknowledged") is True:
                self._schedule_cheap_exit_refresh()
            if foxess_control.get("regular_cheap_window_expired") is True:
                control = replace(
                    control,
                    desired_ev_charging_allowed=False,
                    desired_charge_power_kw=0.0,
                    desired_work_mode="No change",
                    plan_safe=False,
                )
                self.hass.async_create_task(self.async_request_refresh())
            # Never start Ohme Max Charge before the *physical* FoxESS
            # command is applied and reported. Safe order: battery/grid first,
            # discretionary EV load second.
            if (
                happy_hour_house_grid_hold or happy_hour_live_charge_kw > 0.001
            ) and not verified_happy_hour_automation_active(
                booking=_controller_for(self).state,
                context=happy_hour_plan,
                now=dt_util.now(),
                physical_charge_target_kw=happy_hour_live_charge_kw,
                physical_house_grid_hold=happy_hour_house_grid_hold,
                power_down_active=bool(
                    snapshot.saving_session_active or power_down_plan.get("active")
                ),
            ):
                # FoxESS service latency may itself cross the boundary.
                happy_hour_plan["happy_hour_import_authority_active"] = False
                happy_hour_plan["ev_happy_hour_allowed"] = False
                provisional = replace(provisional, happy_hour_active=False)
                self.hass.async_create_task(self.async_request_refresh())
            await self._happy_hour_ohme.async_update(
                snapshot=snapshot,
                control=control,
                happy_hour=happy_hour_plan,
                power_down=power_down_plan,
                scan_interval_seconds=self.settings.scan_interval_seconds,
                emergency_stop=self.settings.control.emergency_stop,
                foxess_control=foxess_control,
                external_pause_guard=(
                    physical_grid_dispatch_blocked(snapshot)
                    or self._foxess_control.ohme_pause_owned
                ),
            )
            promoted_to_stress = (
                await self._export_commissioning_test.async_after_backend(
                    foxess_control,
                    now=now,
                    config=self.settings.control,
                )
            )
            if promoted_to_stress:
                self._schedule_export_commissioning_timeout()
                self.hass.async_create_task(self.async_request_refresh())
            technical_commissioned = bool(
                commissioning.get("ready_for_control")
                and self.settings.control.commissioned
            )
            # Record actual charging transitions at coordinator scan cadence,
            # not just the five-minute summary history. No extra hardware
            # commands: the command shadow is a read-only source/readback view.
            try:
                trace_shadow = (
                    build_foxess_command_shadow_snapshot(
                        self.hass, self, control_override=control
                    )
                    if self._ev_charge_trace.wants_capture(snapshot)
                    else None
                )
                await self._ev_charge_trace.async_record(
                    snapshot,
                    foxess_control=foxess_control,
                    command_shadow=trace_shadow,
                    planned_control=control,
                    control_config=self.settings.control,
                    extra_slot_policy=extra_slot_policy,
                    reward_event_active=bool(
                        happy_hour_plan.get("happy_hour_import_authority_active")
                        or happy_hour_house_grid_hold
                        or happy_hour_live_charge_kw > 0.001
                        or power_down_plan.get("active")
                    ),
                )
            except Exception:
                LOGGER.exception("Read-only EV charge trace capture failed")
            control = replace(
                control,
                commissioned=technical_commissioned,
                real_backend_available=bool(foxess_control.get("backend_available")),
                commands_permitted=bool(foxess_control.get("commands_permitted")),
                blocked_reason=(
                    str(foxess_control.get("decision_reason") or "")
                    if control.operating_mode == "control"
                    else control.blocked_reason
                ),
            )
            # Shadow half-hour settlement ran before hardware control by design.
            # Reconcile only its UI status with the actual controller result.
            self._shadow_validation.sync_live_backend_status(
                control=control,
                emergency_stop=bool(self.settings.control.emergency_stop),
            )
            checkpoint("commissioning_foxess_and_ev_actions")
            # A projection *at cheap start* expires once the cheap window is
            # active. Never show an old simulated 15% SOC as the current
            # physical SOC; do not change the forecast used by live control.
            display_forecast = (
                replace(forecast_plan, projected_soc_at_cheap_start_percent=None)
                if snapshot.cheap_period_confirmed and forecast_plan.ready
                else forecast_plan
            )
            await self._supplier_intervals.async_observe(
                now,
                self.entities,
                getattr(self._power_down, "_completed_history", ()),
                commissioning_date=self.settings.roi.commissioning_date,
            )
            return replace(provisional, control=control, forecast_plan=display_forecast)
        except Exception as err:
            raise UpdateFailed(f"KEMS analysis failed: {err}") from err
        finally:
            checkpoint("other_and_finalisation")
            elapsed = round(perf_counter() - scan_started, 3)
            biggest = max(stage_seconds, key=stage_seconds.get)
            self._coordinator_scan_index_since_setup += 1
            self._coordinator_scan_samples.append(elapsed)
            self._coordinator_scan_samples = self._coordinator_scan_samples[-60:]
            sorted_samples = sorted(self._coordinator_scan_samples)
            p95_index = max(0, (95 * len(sorted_samples) + 99) // 100 - 1)
            self._coordinator_performance = {
                "scan_elapsed_seconds": elapsed,
                "scan_index_since_setup": self._coordinator_scan_index_since_setup,
                "first_three_after_setup": (
                    self._coordinator_scan_index_since_setup <= 3
                ),
                "scan_thread_cpu_seconds": round(
                    thread_time() - scan_thread_cpu_started, 3
                ),
                "scan_wall_minus_thread_cpu_seconds": round(
                    max(elapsed - (thread_time() - scan_thread_cpu_started), 0.0), 3
                ),
                "stage_seconds": dict(stage_seconds),
                "longest_stage": biggest,
                "longest_stage_seconds": stage_seconds[biggest],
                "recent_sample_count": len(sorted_samples),
                "recent_mean_seconds": round(
                    sum(sorted_samples) / len(sorted_samples), 3
                ),
                "recent_p95_seconds": sorted_samples[p95_index],
                "recent_max_seconds": sorted_samples[-1],
                "agile_optimisation_seconds": stage_seconds.get(
                    "agile_rolling_price_optimisation", 0.0
                ),
                "agile_history_backfill_seconds": agile_backfill_seconds,
                "agile_manager_update_seconds": agile_planning_seconds,
                "agile_manager_internal_seconds": dict(
                    getattr(self._agile_smart_export, "_performance_detail", {})
                ),
                "stage_detail_seconds": detail_seconds,
                "settlement_publication_coalescing": settlement_publication_stats,
                "post_shadow_settlement_changed": post_shadow_settlement_changed,
                "timing_clock": "monotonic_perf_counter",
                "control_execution_model": "unchanged",
                "reporting_replay_blocks_control": False,
            }
            if elapsed >= 5.0:
                record = {
                    "at": dt_util.now().isoformat(),
                    "seconds": elapsed,
                    "scan_index_since_setup": (
                        self._coordinator_scan_index_since_setup
                    ),
                    "scan_thread_cpu_seconds": round(
                        thread_time() - scan_thread_cpu_started, 3
                    ),
                    "longest_stage": biggest,
                    "longest_stage_seconds": stage_seconds[biggest],
                    "stage_seconds": dict(stage_seconds),
                    "stage_detail_seconds": dict(detail_seconds),
                    "agile_manager_internal_seconds": dict(
                        getattr(self._agile_smart_export, "_performance_detail", {})
                    ),
                }
                self._coordinator_slow_scans.append(record)
                self._coordinator_slow_scans = self._coordinator_slow_scans[-12:]
                # Retain each UTC hour's most severe outlier until the next
                # day, even after the last-12-scan ring buffer rotates away.
                # A slow scan is elapsed wall time, NOT event-loop block time.
                if elapsed >= 10.0:
                    hour = dt_util.now().strftime("%Y-%m-%dT%H:00Z")
                    prev = self._coordinator_slow_hourly.get(hour)
                    sample_count = int(prev.get("count", 0)) if prev else 0
                    if prev is None or elapsed > float(prev.get("max_seconds", 0.0)):
                        self._coordinator_slow_hourly[hour] = {
                            "count": sample_count + 1,
                            "max_seconds": elapsed,
                            "example": record,
                        }
                    else:
                        prev["count"] = sample_count + 1
                    self._coordinator_slow_hourly = dict(
                        sorted(self._coordinator_slow_hourly.items())[-24:]
                    )
                # Preserve every slow scan in diagnostics, but do not flood
                # Core logs while a long user-visible reporting replay settles.
                current_log_at = dt_util.now()
                if (
                    self._coordinator_slow_log_at is None
                    or current_log_at - self._coordinator_slow_log_at
                    >= timedelta(minutes=10)
                ):
                    self._coordinator_slow_log_at = current_log_at
                    LOGGER.warning(
                        "KEMS refresh %.2fs; slowest stage %s %.2fs; "
                        "substage=%s; Agile historical worker=%.2fs, "
                        "executor overhead=%.2fs",
                        elapsed,
                        biggest,
                        stage_seconds[biggest],
                        (
                            max(detail_seconds, key=detail_seconds.get)
                            if detail_seconds
                            else "not_recorded"
                        ),
                        float(
                            getattr(
                                self._agile_smart_export, "_performance_detail", {}
                            ).get("historical_batch_worker_seconds", 0.0)
                        ),
                        float(
                            getattr(
                                self._agile_smart_export, "_performance_detail", {}
                            ).get("historical_batch_wait_overhead_seconds", 0.0)
                        ),
                    )

    def _cheap_window_hours(self, now: datetime | None = None) -> float:
        """Physical elapsed normal cheap-window hours, not clock-face hours."""
        london = ZoneInfo("Europe/London")
        local_date = (now or dt_util.now()).astimezone(london).date()
        start = self.settings.tariff.offpeak_start
        end = self.settings.tariff.offpeak_end
        start_at = datetime.combine(local_date, start, tzinfo=london)
        end_day = local_date + (timedelta(days=1) if end <= start else timedelta())
        end_at = datetime.combine(end_day, end, tzinfo=london)
        return round(
            max(
                (end_at.astimezone(UTC) - start_at.astimezone(UTC)).total_seconds()
                / 3600.0,
                0.0,
            ),
            3,
        )

    @staticmethod
    def _annotate_snapshot_with_forecast(snapshot, plan) -> None:
        """Persist the current explainable forecast decision on the observation."""
        snapshot.forecast_source = plan.forecast_source
        snapshot.forecast_expected_solar_remaining_today_kwh = (
            plan.expected_solar_remaining_today_kwh
        )
        snapshot.forecast_expected_solar_tomorrow_kwh = plan.expected_solar_tomorrow_kwh
        snapshot.forecast_expected_house_remaining_today_kwh = (
            plan.expected_house_remaining_today_kwh
        )
        snapshot.forecast_expected_house_tomorrow_kwh = plan.expected_house_tomorrow_kwh
        snapshot.forecast_required_morning_soc_percent = (
            plan.required_morning_soc_percent
        )
        snapshot.forecast_minimum_precheap_soc_percent = (
            plan.minimum_precheap_soc_percent
        )
        snapshot.forecast_solar_recovery_target_percent = (
            plan.solar_recovery_target_percent
        )
        snapshot.forecast_maximum_overnight_soc_percent = (
            plan.maximum_overnight_soc_percent
        )
        snapshot.forecast_recharge_shortfall_kwh = plan.recharge_shortfall_kwh
        snapshot.forecast_recharge_target_feasible = plan.recharge_target_feasible
        snapshot.forecast_protection_state = plan.state
        snapshot.forecast_confidence_percent = plan.confidence_percent

    async def async_shutdown(self) -> None:
        """Release live control and flush retained KEMS state before unloading."""
        cancel = self._critical_refresh_retry_cancel
        if callable(cancel):
            cancel()
            self._critical_refresh_retry_cancel = None
        self._ev_boundary_at = None
        for cancel in (
            self._reward_boundary_cancel,
            self._cheap_exit_refresh_cancel,
            getattr(self, "_ev_boundary_cancel", None),
        ):
            if callable(cancel):
                cancel()
        self._reward_boundary_cancel = None
        self._reward_boundary_at = None
        self._cheap_exit_refresh_cancel = None
        self._ev_boundary_cancel = None
        export_cancel = self._export_commissioning_timeout_cancel
        if callable(export_cancel):
            export_cancel()
            self._export_commissioning_timeout_cancel = None
        # The queued report is optional. Cancel the HA coroutine and keep
        # workers away from HA state; a running pure executor may finish later.
        task = self._scenario_report_task
        if task is not None and not task.done():
            task.cancel()
        await self._export_commissioning_test.async_shutdown()
        await self._foxess_control.async_shutdown(self)
        await self._ev_soc_sync.async_shutdown()
        await self._ohme_charge_plan.async_shutdown()
        await self._happy_hour_ohme.async_shutdown(
            external_pause_guard=(
                self.data is None
                or physical_grid_dispatch_blocked(self.data.snapshot)
                or self._foxess_control.ohme_pause_owned
            )
        )
        await self._history.async_save()
        await self._counter_evidence.async_shutdown()
        await self._export_counter_evidence.async_shutdown()
        await self._lifecycle_evidence.async_save()
        await self._ev_charge_trace.async_save()
        await self._ev_grid_hold.async_save()
        await self._forecast_validation.async_save()
        await self._lifetime.async_save()
        await self._power_down.async_save()
        await self._shadow_validation.async_shutdown()
        await self._agile_smart_export.async_shutdown()
        await self._agile_history_backfill.async_shutdown()

    @staticmethod
    def _phase(
        learning_ready: bool,
        simulation_ready: bool,
        operating_mode: str,
    ) -> str:
        """Return the furthest currently active phase."""
        base = (
            "Observe → Learn → Advise → Simulate"
            if (simulation_ready and learning_ready)
            else "Observe → Learn → Advise" if learning_ready else "Observe → Learn"
        )
        if operating_mode == "shadow":
            return f"{base} → Shadow"
        if operating_mode == "control":
            return f"{base} → Control"
        if operating_mode == "simulate":
            return f"{base} → Control Lab"
        return base
