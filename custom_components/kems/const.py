"""Constants for KEMS."""

from __future__ import annotations

DOMAIN = "kems"
NAME = "KEMS"

DEFAULT_SCAN_INTERVAL_SECONDS = 60
DEFAULT_HISTORY_DAYS = 90
DEFAULT_RECORD_INTERVAL_SECONDS = 300
STORAGE_NAMESPACE = "clean_v6_alpha2"
SIMULATION_LEDGER_VERSION = 5

CONF_CURRENT_IMPORT_RATE = "current_import_rate"
CONF_NEXT_IMPORT_RATE = "next_import_rate"
CONF_CURRENT_EXPORT_RATE = "current_export_rate"
CONF_ELECTRICITY_STANDING_CHARGE = "electricity_standing_charge"
CONF_OFF_PEAK = "off_peak"
CONF_INTELLIGENT_SLOT = "intelligent_slot"
CONF_NEXT_OFFPEAK_START = "next_offpeak_start"
CONF_OFFPEAK_END = "offpeak_end"
CONF_SAVING_SESSION_EVENTS = "saving_session_events"
CONF_SAVING_SESSION_IMPORT_BASELINE = "saving_session_import_baseline"
CONF_SAVING_SESSION_EXPORT_BASELINE = "saving_session_export_baseline"

CONF_GAS_CURRENT_RATE = "gas_current_rate"
CONF_GAS_STANDING_CHARGE = "gas_standing_charge"
CONF_GAS_METER_TOTAL = "gas_meter_total"
CONF_GAS_USAGE_TODAY = "gas_usage_today"
CONF_GAS_COST_TODAY = "gas_cost_today"

CONF_EV_STATUS = "ev_status"
CONF_EV_CONNECTED = "ev_connected"
CONF_EV_CHARGING = "ev_charging"
CONF_EV_POWER = "ev_power_kw"
CONF_EV_SOC = "ev_soc"
CONF_VEHICLE_SOC_SOURCE = "vehicle_soc_source"
CONF_OHME_SOC_INPUT = "ohme_soc_input"
CONF_OHME_CHARGE_MODE = "ohme_charge_mode"
# Operator-declared Ohme preference, not an observed app setting.
CONF_OHME_PRIORITISE_SAVINGS = "ohme_prioritise_savings_confirmed"
# Supplier reply, not an active cheap-rate dispatch confirmation.
CONF_OHME_EXTRA_SLOT_TARIFF = "ohme_extra_slot_tariff_treatment"
OHME_EXTRA_SLOT_UNCONFIRMED = "unconfirmed"
OHME_EXTRA_SLOT_EV_ONLY = "ev_only"
OHME_EXTRA_SLOT_WHOLE_HOME = "whole_home"
OHME_EXTRA_SLOT_TARIFF_LABELS = {
    OHME_EXTRA_SLOT_UNCONFIRMED: "Unconfirmed",
    OHME_EXTRA_SLOT_EV_ONLY: "EV only discounted",
    OHME_EXTRA_SLOT_WHOLE_HOME: "Whole home discounted",
}
CONF_EV_SOC_SYNC_ENABLED = "ev_soc_sync_enabled"
CONF_HAPPY_HOUR_OHME_CONTROL_ENABLED = "happy_hour_ohme_control_enabled"
CONF_OHME_IDLE_HOUSE_BRIDGE_ENABLED = "ohme_idle_house_bridge_enabled"

# Optional external notifications; no KEMS inverter, tariff or EV authority.
CONF_WHATSAPP_ENABLED = "whatsapp_enabled"
CONF_WHATSAPP_FAMILY_ENTITY = "whatsapp_family_notify_entity"
CONF_WHATSAPP_PRIVATE_ENTITY = "whatsapp_private_notify_entity"
CONF_WHATSAPP_SESSIONS = "whatsapp_confirmed_sessions"
CONF_WHATSAPP_DAILY = "whatsapp_daily_yesterday"
CONF_WHATSAPP_WEEKLY = "whatsapp_weekly_previous_week"
CONF_WHATSAPP_PRIVATE = "whatsapp_private_warnings"

CONF_HOUSE_LOAD = "house_load_kw"
CONF_BATTERY_SOC = "battery_soc"
CONF_BATTERY_POWER = "battery_power_kw"
CONF_BATTERY_VOLTAGE = "battery_voltage"
CONF_BATTERY_CURRENT = "battery_current"
CONF_SOLAR_POWER = "solar_power_kw"
CONF_GRID_IMPORT = "grid_import_kw"
CONF_GRID_EXPORT = "grid_export_kw"

ENTITY_MAPPING_KEYS = (
    CONF_CURRENT_IMPORT_RATE,
    CONF_NEXT_IMPORT_RATE,
    CONF_CURRENT_EXPORT_RATE,
    CONF_ELECTRICITY_STANDING_CHARGE,
    CONF_OFF_PEAK,
    CONF_INTELLIGENT_SLOT,
    CONF_NEXT_OFFPEAK_START,
    CONF_OFFPEAK_END,
    CONF_SAVING_SESSION_EVENTS,
    CONF_SAVING_SESSION_IMPORT_BASELINE,
    CONF_SAVING_SESSION_EXPORT_BASELINE,
    CONF_GAS_CURRENT_RATE,
    CONF_GAS_STANDING_CHARGE,
    CONF_GAS_METER_TOTAL,
    CONF_GAS_USAGE_TODAY,
    CONF_GAS_COST_TODAY,
    CONF_EV_STATUS,
    CONF_OHME_CHARGE_MODE,
    CONF_EV_CONNECTED,
    CONF_EV_CHARGING,
    CONF_EV_POWER,
    CONF_EV_SOC,
    CONF_VEHICLE_SOC_SOURCE,
    CONF_OHME_SOC_INPUT,
    CONF_HOUSE_LOAD,
    CONF_BATTERY_SOC,
    CONF_BATTERY_POWER,
    CONF_BATTERY_VOLTAGE,
    CONF_BATTERY_CURRENT,
    CONF_SOLAR_POWER,
    CONF_GRID_IMPORT,
    CONF_GRID_EXPORT,
)

REQUIRED_ENTITY_KEYS = (CONF_CURRENT_IMPORT_RATE,)


CONF_TARIFF_MODE = "tariff_mode"
CONF_MANUAL_DAY_RATE = "manual_day_rate_pence"
CONF_MANUAL_OFFPEAK_RATE = "manual_offpeak_rate_pence"
CONF_MANUAL_STANDING_CHARGE = "manual_standing_charge_pence"
CONF_MANUAL_OFFPEAK_START = "manual_offpeak_start"
CONF_MANUAL_OFFPEAK_END = "manual_offpeak_end"
CONF_TARIFF_CHANGE_1_DATE = "tariff_change_1_effective_date"
CONF_TARIFF_CHANGE_1_DAY_RATE = "tariff_change_1_day_rate_pence"
CONF_TARIFF_CHANGE_1_OFFPEAK_RATE = "tariff_change_1_offpeak_rate_pence"
CONF_TARIFF_CHANGE_1_STANDING_CHARGE = "tariff_change_1_standing_charge_pence"
CONF_TARIFF_CHANGE_2_DATE = "tariff_change_2_effective_date"
CONF_TARIFF_CHANGE_2_DAY_RATE = "tariff_change_2_day_rate_pence"
CONF_TARIFF_CHANGE_2_OFFPEAK_RATE = "tariff_change_2_offpeak_rate_pence"
CONF_TARIFF_CHANGE_2_STANDING_CHARGE = "tariff_change_2_standing_charge_pence"
CONF_TARIFF_CHANGE_3_DATE = "tariff_change_3_effective_date"
CONF_TARIFF_CHANGE_3_DAY_RATE = "tariff_change_3_day_rate_pence"
CONF_TARIFF_CHANGE_3_OFFPEAK_RATE = "tariff_change_3_offpeak_rate_pence"
CONF_TARIFF_CHANGE_3_STANDING_CHARGE = "tariff_change_3_standing_charge_pence"
# Opt-in Intelligent extra-slot authority; omitted legacy entries remain disabled.
CONF_INTELLIGENT_SLOTS_ENABLED = "intelligent_slots_enabled"

CONF_SCAN_INTERVAL = "scan_interval_seconds"
CONF_HISTORY_DAYS = "history_days"
# Optional reporting-only what-if replay. Existing installations keep it on
# until explicitly switched off; never a KEMS live control authority.
CONF_DETAILED_COMPARISONS_ENABLED = "detailed_comparisons_enabled"
CONF_BATTERY_INSTALLED = "battery_installed"
CONF_BATTERY_CAPACITY = "battery_capacity_kwh"
CONF_BATTERY_RESERVE = "battery_reserve_percent"
CONF_BATTERY_INITIAL = "battery_initial_percent"
CONF_MAX_CHARGE = "max_charge_kw"
CONF_MAX_DISCHARGE = "max_discharge_kw"
CONF_CHARGE_EFFICIENCY = "charge_efficiency"
CONF_DISCHARGE_EFFICIENCY = "discharge_efficiency"
CONF_EXPORT_RATE = "export_rate_pence"
CONF_EXPORT_TARIFF_STATUS = "export_tariff_status"
CONF_INVERTER_LIMIT = "inverter_ac_limit_kw"
# User-selected KEMS export ceiling. The live FoxESS limit is independent
# hardware evidence.
CONF_EXPORT_LIMIT = "export_limit_kw"
CONF_SITE_IMPORT_LIMIT = "site_import_limit_kw"
CONF_APPROVED_DYNAMIC_SITE_IMPORT_LIMIT = "approved_dynamic_site_import_limit_kw"
CONF_APPROVED_EV_MAX_CHARGE = "approved_ev_max_charge_kw"
CONF_BATTERY_EXPORT_ENABLED = "battery_export_enabled"
CONF_PROPOSAL_SOLAR_ENABLED = "proposal_solar_enabled"
CONF_PROPOSAL_SOLAR_FACTOR = "proposal_solar_factor"
CONF_GAS_KWH_PER_M3 = "gas_kwh_per_m3"
CONF_BATTERY_POWER_POSITIVE_IS_DISCHARGE = "battery_power_positive_is_discharge"
CONF_SIMULATION_STRATEGY = "simulation_strategy"
CONF_SAVING_SESSION_ENABLED = "saving_session_enabled"

CONF_SYSTEM_COST = "system_cost_gbp"
CONF_ADDITIONAL_COSTS = "additional_costs_gbp"
CONF_GRANTS_REBATES = "grants_rebates_gbp"
CONF_COMMISSIONING_DATE = "commissioning_date"
CONF_ANNUAL_MAINTENANCE = "annual_maintenance_gbp"
CONF_MANUAL_SYSTEM_COSTS = "manual_system_costs_gbp"
CONF_ELECTRICITY_INFLATION = "electricity_inflation_percent"
CONF_BATTERY_DEGRADATION = "battery_degradation_percent"
CONF_DISCOUNT_RATE = "discount_rate_percent"
CONF_ROI_FORECAST_YEARS = "roi_forecast_years"

CONF_SYSTEM_TYPE = "system_type"
CONF_OPERATING_MODE = "operating_mode"
CONF_VIRTUAL_SCENARIO = "virtual_scenario"
CONF_PANEL_LAYOUT = "panel_layout"

PANEL_LAYOUT_V1 = "v1"
PANEL_LAYOUT_V2 = "v2"
PANEL_LAYOUTS = (PANEL_LAYOUT_V1, PANEL_LAYOUT_V2)
PANEL_LAYOUT_LABELS = {
    PANEL_LAYOUT_V1: "V1 — Current",
    PANEL_LAYOUT_V2: "V2 — Inverter centred",
}
CONF_CONTROL_ENABLED = "control_enabled"
CONF_SYSTEM_COMMISSIONED = "system_commissioned"
CONF_EMERGENCY_STOP = "emergency_stop"
CONF_STALE_DATA_SECONDS = "stale_data_seconds"
CONF_GRID_STABILITY_SECONDS = "grid_stability_seconds"
CONF_EPS_LIMIT = "eps_limit_kw"
CONF_EPS_WARNING_PERCENT = "eps_warning_percent"
CONF_EPS_CRITICAL_PERCENT = "eps_critical_percent"
CONF_ISLAND_RESERVE_PERCENT = "island_reserve_percent"

CONF_FORECAST_ENABLED = "forecast_enabled"
CONF_FORECAST_OPEN_METEO_ENABLED = "forecast_open_meteo_enabled"
CONF_FORECAST_OPEN_METEO_REFRESH_MINUTES = "forecast_open_meteo_refresh_minutes"
CONF_FORECAST_PERFORMANCE_RATIO = "forecast_performance_ratio"
CONF_FORECAST_RESERVE_SAFETY_MARGIN_PERCENT = "forecast_reserve_safety_margin_percent"
CONF_FORECAST_WATCH_MARGIN_KWH = "forecast_watch_margin_kwh"
CONF_FORECAST_RECOVERY_MARGIN_KWH = "forecast_recovery_margin_kwh"

DEFAULT_OPTIONS = {
    CONF_TARIFF_MODE: "automatic",
    CONF_MANUAL_DAY_RATE: 28.3036,
    CONF_MANUAL_OFFPEAK_RATE: 3.4933,
    CONF_MANUAL_STANDING_CHARGE: 53.70435,
    CONF_MANUAL_OFFPEAK_START: "23:30:00",
    CONF_MANUAL_OFFPEAK_END: "05:30:00",
    # 1 Oct 2026: UK domestic electricity VAT moves from 5% to 0%. These
    # fallback values are the current tariff with only the VAT removed.
    CONF_TARIFF_CHANGE_1_DATE: "2026-10-01",
    CONF_TARIFF_CHANGE_1_DAY_RATE: 26.9558095238,
    CONF_TARIFF_CHANGE_1_OFFPEAK_RATE: 3.326952381,
    CONF_TARIFF_CHANGE_1_STANDING_CHARGE: 51.147,
    # 4 Oct 2026: renewed Intelligent tariff quoted by Octopus. Automatic
    # live Octopus entities remain authoritative; these are scheduled fallbacks.
    CONF_TARIFF_CHANGE_2_DATE: "2026-10-04",
    CONF_TARIFF_CHANGE_2_DAY_RATE: 37.17,
    CONF_TARIFF_CHANGE_2_OFFPEAK_RATE: 8.0,
    CONF_TARIFF_CHANGE_2_STANDING_CHARGE: 55.52,
    # 6 Oct 2026: confirmed retrospectively by Octopus on 12 Oct.
    # Intelligent Octopus Go 12M Loyal Fixed October 2026 v1.
    # Live Octopus rate entities remain authoritative in automatic mode.
    CONF_TARIFF_CHANGE_3_DATE: "2026-10-06",
    CONF_TARIFF_CHANGE_3_DAY_RATE: 35.88,
    CONF_TARIFF_CHANGE_3_OFFPEAK_RATE: 6.60,
    CONF_TARIFF_CHANGE_3_STANDING_CHARGE: 55.52,
    CONF_INTELLIGENT_SLOTS_ENABLED: False,
    # Owner confirms Ohme is currently configured as Prioritise savings.
    # This is a manual declaration; KEMS cannot read the actual app preference.
    CONF_OHME_PRIORITISE_SAVINGS: True,
    CONF_OHME_EXTRA_SLOT_TARIFF: OHME_EXTRA_SLOT_UNCONFIRMED,
    CONF_HAPPY_HOUR_OHME_CONTROL_ENABLED: False,
    CONF_OHME_IDLE_HOUSE_BRIDGE_ENABLED: False,
    CONF_EV_SOC_SYNC_ENABLED: False,
    CONF_WHATSAPP_ENABLED: False,
    CONF_WHATSAPP_FAMILY_ENTITY: "notify.whatsapp_message",
    CONF_WHATSAPP_PRIVATE_ENTITY: "notify.kems_private_alerts_message",
    CONF_WHATSAPP_SESSIONS: True,
    CONF_WHATSAPP_DAILY: True,
    CONF_WHATSAPP_WEEKLY: True,
    CONF_WHATSAPP_PRIVATE: True,
    CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL_SECONDS,
    CONF_HISTORY_DAYS: DEFAULT_HISTORY_DAYS,
    CONF_DETAILED_COMPARISONS_ENABLED: True,
    # Physical battery installation is explicit and fail-closed. Telemetry can
    # validate or contradict this setting, but can never switch it on itself.
    CONF_BATTERY_INSTALLED: False,
    CONF_BATTERY_CAPACITY: 56.42,
    # Alpha8.76: this is the optimiser/planning target. The independent hard
    # battery safety floor remains fixed at 10% with release at 12%.
    CONF_BATTERY_RESERVE: 15.0,
    CONF_BATTERY_INITIAL: 10.0,
    CONF_MAX_CHARGE: 7.0,
    CONF_MAX_DISCHARGE: 7.0,
    CONF_CHARGE_EFFICIENCY: 0.95,
    CONF_DISCHARGE_EFFICIENCY: 0.95,
    CONF_EXPORT_RATE: 12.0,
    CONF_EXPORT_TARIFF_STATUS: "active",
    CONF_INVERTER_LIMIT: 7.0,
    CONF_EXPORT_LIMIT: 7.0,
    CONF_SITE_IMPORT_LIMIT: 0.0,
    CONF_APPROVED_DYNAMIC_SITE_IMPORT_LIMIT: 0.0,
    CONF_APPROVED_EV_MAX_CHARGE: 0.0,
    CONF_BATTERY_EXPORT_ENABLED: True,
    CONF_PROPOSAL_SOLAR_ENABLED: True,
    CONF_PROPOSAL_SOLAR_FACTOR: 1.0,
    CONF_GAS_KWH_PER_M3: 11.1868,
    CONF_BATTERY_POWER_POSITIVE_IS_DISCHARGE: True,
    CONF_SIMULATION_STRATEGY: "paced_export",
    CONF_SAVING_SESSION_ENABLED: True,
    CONF_SYSTEM_COST: 20995.0,
    CONF_ADDITIONAL_COSTS: 0.0,
    CONF_GRANTS_REBATES: 0.0,
    CONF_COMMISSIONING_DATE: "",
    CONF_ANNUAL_MAINTENANCE: 0.0,
    CONF_MANUAL_SYSTEM_COSTS: 0.0,
    CONF_ELECTRICITY_INFLATION: 3.0,
    CONF_BATTERY_DEGRADATION: 2.0,
    CONF_DISCOUNT_RATE: 6.75,
    CONF_ROI_FORECAST_YEARS: 20,
    CONF_SYSTEM_TYPE: "full_kems_agile",
    CONF_OPERATING_MODE: "simulate",
    CONF_VIRTUAL_SCENARIO: "normal",
    CONF_PANEL_LAYOUT: PANEL_LAYOUT_V1,
    CONF_CONTROL_ENABLED: False,
    CONF_SYSTEM_COMMISSIONED: False,
    CONF_EMERGENCY_STOP: False,
    CONF_STALE_DATA_SECONDS: 180,
    CONF_GRID_STABILITY_SECONDS: 300,
    CONF_EPS_LIMIT: 7.0,
    CONF_EPS_WARNING_PERCENT: 70.0,
    CONF_EPS_CRITICAL_PERCENT: 90.0,
    CONF_ISLAND_RESERVE_PERCENT: 20.0,
    CONF_FORECAST_ENABLED: True,
    CONF_FORECAST_OPEN_METEO_ENABLED: True,
    CONF_FORECAST_OPEN_METEO_REFRESH_MINUTES: 30,
    CONF_FORECAST_PERFORMANCE_RATIO: 0.85,
    CONF_FORECAST_RESERVE_SAFETY_MARGIN_PERCENT: 5.0,
    CONF_FORECAST_WATCH_MARGIN_KWH: 3.0,
    CONF_FORECAST_RECOVERY_MARGIN_KWH: 1.0,
}
