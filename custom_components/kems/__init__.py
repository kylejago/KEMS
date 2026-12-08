"""KEMS integration setup."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .agile_simulation_presentation import install_agile_simulation_presentation
from .alpha95_presentation import (
    install_alpha95_presentation,
    publish_alpha98_panel_projection,
)
from .alpha98_startup_recovery import async_recover_alpha98_startup_sources
from .alpha937_dashboard_contract import install_alpha937_dashboard_contract
from .alpha946_solar_actual import install_alpha946_solar_actual
from .alpha947_reporting_consistency import install_alpha947_reporting_consistency
from .alpha948_physical_daily_actual import install_alpha948_physical_daily_actual
from .alpha951_power_down_post_event import install_alpha951_power_down_post_event
from .collector import Collector
from .const import (
    CONF_BATTERY_RESERVE,
    CONF_EV_POWER,
    CONF_EXPORT_LIMIT,
    CONF_EXPORT_RATE,
    CONF_EXPORT_TARIFF_STATUS,
    CONF_INTELLIGENT_SLOTS_ENABLED,
    CONF_INVERTER_LIMIT,
    CONF_MANUAL_DAY_RATE,
    CONF_MANUAL_OFFPEAK_END,
    CONF_MANUAL_OFFPEAK_RATE,
    CONF_MANUAL_OFFPEAK_START,
    CONF_MANUAL_STANDING_CHARGE,
    CONF_MAX_CHARGE,
    CONF_MAX_DISCHARGE,
    CONF_OHME_EXTRA_SLOT_TARIFF,
    CONF_SIMULATION_STRATEGY,
    CONF_SITE_IMPORT_LIMIT,
    CONF_TARIFF_MODE,
    DEFAULT_OPTIONS,
    OHME_EXTRA_SLOT_EV_ONLY,
    OHME_EXTRA_SLOT_WHOLE_HOME,
)
from .coordinator import KEMSCoordinator
from .dashboard import async_sync_managed_dashboard
from .dashboard_pipeline import install_dashboard_pipeline
from .energy_bill_presentation import install_energy_bill_dashboard_patch
from .entity_discovery import (
    SourceValidationResult,
    async_discover_entities,
    async_validate_entity_mappings,
)
from .happy_hour_auto_join import (
    install_happy_hour_auto_join,
    release_happy_hour_auto_join,
)
from .kems_core import configure_ev_charge_policy
from .kems_core.octopus_source_consolidation import consolidate_octopus_sources
from .providers.entity_map import KEMSEntities
from .providers.foxess import FoxESSProvider
from .providers.gas import GasProvider
from .providers.octoplus import OctoplusProvider
from .providers.octopus import OctopusProvider
from .providers.ohme import OhmeProvider
from .recorder_hygiene import install_alpha916_recorder_hygiene
from .retired_intelligent import (
    retire_unavailable_kems_intelligent_entities,
    without_retired_intelligent_option,
)
from .retired_scenario_sensors import retire_inactive_scenario_sensors
from .settings import KEMSSettings
from .source_authority import async_reconcile_source_mappings
from .update_orchestrator import async_unload_update_orchestrator
from .update_orchestrator_convergent import async_setup_update_orchestrator
from .whatsapp_notifications import (
    async_setup_kems_whatsapp,
    async_unload_kems_whatsapp,
)

LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BUTTON,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.TIME,
    Platform.DATETIME,
]


def _alpha876_planning_options(options: dict[str, object]) -> dict[str, object]:
    """Migrate legacy sub-15% reserve values to the new planning target floor."""
    planning_minimum = float(DEFAULT_OPTIONS[CONF_BATTERY_RESERVE])
    try:
        configured = float(options.get(CONF_BATTERY_RESERVE, planning_minimum))
    except (TypeError, ValueError):
        configured = planning_minimum
    options[CONF_BATTERY_RESERVE] = max(configured, planning_minimum)
    return options


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up KEMS from a config entry."""
    # Alpha8.19 keeps the existing billing state but replaces the historical
    # dashboard compositor with one fresh packaged customer dashboard.
    install_energy_bill_dashboard_patch()
    install_dashboard_pipeline()
    # Alpha9.46 must be active before history is loaded and before the first
    # coordinator refresh so direct FoxESS daily-solar evidence is retained from
    # the first post-update sample onward.
    install_alpha946_solar_actual()
    # Alpha9.48 extends the same-device daily-energy authority to physical load,
    # grid and battery counters before history is loaded or the first refresh runs.
    install_alpha948_physical_daily_actual()
    install_alpha95_presentation()
    install_alpha937_dashboard_contract()
    # Alpha9.47 reconciles all customer-facing Full KEMS breakdowns onto the
    # authoritative current-day ledger and tidies reporting-only diagnostics.
    install_alpha947_reporting_consistency()
    # Alpha9.51 retains completed same-day Power Down results and makes their
    # recorded reward credit authoritative for post-event customer reporting.
    install_alpha951_power_down_post_event()
    # Alpha9.40 installs recommendation/booking before dashboard composition and
    # before the first coordinator refresh. The external join path remains
    # fail-closed unless Control + commissioning + explicit auto-join all pass.
    install_happy_hour_auto_join()
    # Alpha9.17 extends the Alpha9.16 compatibility installer before the first
    # coordinator refresh so even startup publications carry Recorder state-info
    # and updater verification never performs filesystem reads on HA's event loop.
    install_alpha916_recorder_hygiene()
    try:
        await async_sync_managed_dashboard(hass)
    except (OSError, ValueError):
        LOGGER.exception(
            "Unable to update the managed KEMS dashboard; continuing KEMS setup"
        )

    previous_options = dict(entry.options)
    options = _alpha876_planning_options(dict(previous_options))
    if options.get(CONF_OHME_EXTRA_SLOT_TARIFF) == OHME_EXTRA_SLOT_EV_ONLY:
        options[CONF_OHME_EXTRA_SLOT_TARIFF] = OHME_EXTRA_SLOT_WHOLE_HOME
    reserve_migrated = options.get(CONF_BATTERY_RESERVE) != previous_options.get(
        CONF_BATTERY_RESERVE
    )
    # The old megakid Intelligent dispatch source has been retired. Its saved
    # opt-in MUST NOT remain live tariff authority even on older HA entries.
    legacy_intelligent_retired = options.get(CONF_INTELLIGENT_SLOTS_ENABLED) is True
    if legacy_intelligent_retired:
        options[CONF_INTELLIGENT_SLOTS_ENABLED] = False
    # Remove the retired key altogether; keeping False still exposes a dead
    # control and later category saves can accidentally copy an old True.
    options = without_retired_intelligent_option(options)
    if options != previous_options:
        hass.config_entries.async_update_entry(entry, options=options)
        if reserve_migrated:
            LOGGER.info(
                "KEMS migrated the legacy battery reserve to a minimum 15%% "
                "optimiser target; the independent hard safety floor remains 10%%"
            )
        if legacy_intelligent_retired:
            LOGGER.info(
                "KEMS retired unsupported Intelligent daytime tariff authority; "
                "only independently verified normal off-peak remains eligible"
            )

    # Remove the unsupported megakid Intelligent mappings *before* HA source
    # validation or coordinator construction. Octopus/Ohme cannot prove extra
    # daytime cheap electricity, so these roles must remain unconfigured.
    original_entities = dict(entry.data)
    consolidated_entities = consolidate_octopus_sources(original_entities)
    if consolidated_entities != original_entities:
        LOGGER.info(
            "KEMS retired deprecated Intelligent source mappings: %s",
            sorted(set(original_entities) - set(consolidated_entities)),
        )
    validation = await async_validate_entity_mappings(hass, consolidated_entities)
    discovery = await async_discover_entities(hass)
    authority = await async_reconcile_source_mappings(
        hass,
        validation.accepted,
        discovery.mappings,
    )
    final_validation = await async_validate_entity_mappings(hass, authority.mappings)
    enriched = consolidate_octopus_sources(final_validation.accepted)

    if enriched != original_entities:
        hass.config_entries.async_update_entry(entry, data=enriched)
    if validation.rejected:
        LOGGER.warning("KEMS rejected unsafe source mappings: %s", validation.summary())
    if authority.upgrades:
        LOGGER.info(
            "KEMS promoted source mappings to higher-priority platforms: %s",
            authority.upgrades,
        )
    if final_validation.rejected:
        LOGGER.warning(
            "KEMS rejected reconciled source mappings: %s",
            final_validation.summary(),
        )

    unresolved_rejected = {
        key: details
        for key, details in validation.rejected.items()
        if key not in enriched
    }
    unresolved_rejected.update(final_validation.rejected)
    source_validation = SourceValidationResult(
        accepted=enriched,
        rejected=unresolved_rejected,
    )
    entities = KEMSEntities.from_entry_data(enriched)
    settings = KEMSSettings.from_options(options)
    foxess_provider = FoxESSProvider(
        hass, entities, stale_data_seconds=settings.control.stale_data_seconds
    )
    await foxess_provider.async_setup_poll_witness()
    entry.async_on_unload(foxess_provider.close_poll_witness)
    collector = Collector(
        octopus=OctopusProvider(
            hass, entities, stale_data_seconds=settings.control.stale_data_seconds
        ),
        gas=GasProvider(hass, entities, settings.gas_kwh_per_m3),
        ohme=OhmeProvider(hass, entities),
        foxess=foxess_provider,
        octoplus=OctoplusProvider(hass, entities),
        settings=settings,
    )
    await collector.async_setup_grid_transfer_store(hass, entry.entry_id)
    coordinator = KEMSCoordinator(
        hass,
        entry,
        collector,
        entities,
        settings,
        source_validation=source_validation,
    )
    configure_ev_charge_policy(coordinator._control, options)
    foxess_provider.set_grid_state_callback(
        lambda: hass.async_create_task(coordinator.async_request_refresh())
    )

    await coordinator.async_config_entry_first_refresh()
    recovered_fields = await async_recover_alpha98_startup_sources(hass, coordinator)
    if recovered_fields:
        LOGGER.info(
            "KEMS Alpha9.8 recovered late startup sources with one bounded refresh: %s",
            ", ".join(recovered_fields),
        )

    # The Alpha9.7 recursion-safe panel projection is deliberately independent of
    # physical FoxESS telemetry. Reproject once after startup analysis using the
    # coordinator's valid virtual SOC so the panel does not display SOC=-1 merely
    # because instantaneous routing evidence arrived late during Home Assistant boot.
    publish_alpha98_panel_projection(
        coordinator._agile_smart_export,
        coordinator.data.simulation.simulated_battery_soc,
    )

    entry.runtime_data = coordinator
    update_orchestrator = await async_setup_update_orchestrator(hass, entry)
    if (
        update_orchestrator.policy.automatic_updates
        and not update_orchestrator.policy.automatic_restart
    ):
        LOGGER.warning(
            "KEMS repaired a legacy update policy with automatic updates enabled "
            "but automatic maintenance restart disabled"
        )
        await update_orchestrator.async_set_policy(automatic_restart=True)
    install_agile_simulation_presentation()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    retired_entities = retire_unavailable_kems_intelligent_entities(
        er.async_get(hass), hass.states, entry_id=entry.entry_id
    )
    if retired_entities:
        LOGGER.info(
            "Removed obsolete KEMS-only Intelligent entities: %s", retired_entities
        )
    retired_scenarios = retire_inactive_scenario_sensors(
        er.async_get(hass), hass.states, entry_id=entry.entry_id
    )
    if retired_scenarios:
        LOGGER.info(
            "Retired %d inactive, KEMS-owned scenario presentation entities",
            len(retired_scenarios),
        )
    # No notifications are sent until users explicitly enable them in
    # integration options. Setup failures do not gate physical dispatch.
    await async_setup_kems_whatsapp(hass, entry, coordinator)
    LOGGER.info(
        "KEMS initialised; FoxESS writes remain bounded and EV SOC sync / "
        "Happy Hour Ohme control are explicit opt-ins"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload KEMS config entry."""
    coordinator: KEMSCoordinator = entry.runtime_data
    await async_unload_kems_whatsapp(coordinator)
    await async_unload_update_orchestrator(hass, entry)
    try:
        await coordinator.async_shutdown()
    finally:
        # The Happy Hour planner caches per-entry state. A reload must not
        # retain the old coordinator, stale booking authority or its HA refs.
        release_happy_hour_auto_join(coordinator)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate earlier KEMS config entries to the current schema."""
    if entry.version > 13:
        return False

    data = dict(entry.data)
    options = _alpha876_planning_options(dict(entry.options))
    old_ev_power = data.pop("ev_power", None)
    if old_ev_power and not data.get(CONF_EV_POWER):
        data[CONF_EV_POWER] = old_ev_power

    if entry.version < 8:
        options[CONF_INVERTER_LIMIT] = 7.0
        options[CONF_MAX_CHARGE] = 7.0
        options[CONF_MAX_DISCHARGE] = 7.0
        try:
            previous_export_limit = float(options.get(CONF_EXPORT_LIMIT, 7.0))
        except (TypeError, ValueError):
            previous_export_limit = 7.0
        options[CONF_EXPORT_LIMIT] = min(max(previous_export_limit, 0.0), 7.0)
        options[CONF_EXPORT_RATE] = 12.0
        options[CONF_SIMULATION_STRATEGY] = "paced_export"

    if entry.version < 11:
        options.setdefault(CONF_SITE_IMPORT_LIMIT, 0.0)

    if entry.version < 12:
        options.setdefault(CONF_TARIFF_MODE, "automatic")
        options.setdefault(CONF_MANUAL_DAY_RATE, 28.3036)
        options.setdefault(CONF_MANUAL_OFFPEAK_RATE, 3.4933)
        options.setdefault(CONF_MANUAL_STANDING_CHARGE, 53.70435)
        options.setdefault(CONF_MANUAL_OFFPEAK_START, "23:30:00")
        options.setdefault(CONF_MANUAL_OFFPEAK_END, "05:30:00")
        options.setdefault(CONF_INTELLIGENT_SLOTS_ENABLED, False)

    if entry.version < 13:
        options.setdefault(CONF_EXPORT_TARIFF_STATUS, "active")

    # Also retire explicit True stored by later legacy schemas.
    if options.get(CONF_INTELLIGENT_SLOTS_ENABLED) is True:
        options[CONF_INTELLIGENT_SLOTS_ENABLED] = False
    options = without_retired_intelligent_option(options)

    hass.config_entries.async_update_entry(
        entry,
        data=data,
        options=options,
        version=13,
        minor_version=0,
    )
    return True
