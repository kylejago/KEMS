"""KEMS runtime settings derived from config-entry options."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, time
from typing import Any

from .const import (
    CONF_ADDITIONAL_COSTS,
    CONF_ANNUAL_MAINTENANCE,
    CONF_APPROVED_DYNAMIC_SITE_IMPORT_LIMIT,
    CONF_APPROVED_EV_MAX_CHARGE,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_DEGRADATION,
    CONF_BATTERY_EXPORT_ENABLED,
    CONF_BATTERY_INITIAL,
    CONF_BATTERY_POWER_POSITIVE_IS_DISCHARGE,
    CONF_BATTERY_RESERVE,
    CONF_CHARGE_EFFICIENCY,
    CONF_COMMISSIONING_DATE,
    CONF_CONTROL_ENABLED,
    CONF_DISCHARGE_EFFICIENCY,
    CONF_DISCOUNT_RATE,
    CONF_ELECTRICITY_INFLATION,
    CONF_EMERGENCY_STOP,
    CONF_EPS_CRITICAL_PERCENT,
    CONF_EPS_LIMIT,
    CONF_EPS_WARNING_PERCENT,
    CONF_EXPORT_LIMIT,
    CONF_EXPORT_RATE,
    CONF_EXPORT_TARIFF_STATUS,
    CONF_FORECAST_ENABLED,
    CONF_FORECAST_OPEN_METEO_ENABLED,
    CONF_FORECAST_OPEN_METEO_REFRESH_MINUTES,
    CONF_FORECAST_PERFORMANCE_RATIO,
    CONF_FORECAST_RECOVERY_MARGIN_KWH,
    CONF_FORECAST_RESERVE_SAFETY_MARGIN_PERCENT,
    CONF_FORECAST_WATCH_MARGIN_KWH,
    CONF_GAS_KWH_PER_M3,
    CONF_GRANTS_REBATES,
    CONF_GRID_STABILITY_SECONDS,
    CONF_HISTORY_DAYS,
    CONF_INVERTER_LIMIT,
    CONF_ISLAND_RESERVE_PERCENT,
    CONF_MANUAL_DAY_RATE,
    CONF_MANUAL_OFFPEAK_END,
    CONF_MANUAL_OFFPEAK_RATE,
    CONF_MANUAL_OFFPEAK_START,
    CONF_MANUAL_STANDING_CHARGE,
    CONF_MANUAL_SYSTEM_COSTS,
    CONF_MAX_CHARGE,
    CONF_MAX_DISCHARGE,
    CONF_OPERATING_MODE,
    CONF_PROPOSAL_SOLAR_ENABLED,
    CONF_PROPOSAL_SOLAR_FACTOR,
    CONF_ROI_FORECAST_YEARS,
    CONF_SAVING_SESSION_ENABLED,
    CONF_SCAN_INTERVAL,
    CONF_SIMULATION_STRATEGY,
    CONF_SITE_IMPORT_LIMIT,
    CONF_STALE_DATA_SECONDS,
    CONF_SYSTEM_COMMISSIONED,
    CONF_SYSTEM_COST,
    CONF_SYSTEM_TYPE,
    CONF_TARIFF_CHANGE_1_DATE,
    CONF_TARIFF_CHANGE_1_DAY_RATE,
    CONF_TARIFF_CHANGE_1_OFFPEAK_RATE,
    CONF_TARIFF_CHANGE_1_STANDING_CHARGE,
    CONF_TARIFF_CHANGE_2_DATE,
    CONF_TARIFF_CHANGE_2_DAY_RATE,
    CONF_TARIFF_CHANGE_2_OFFPEAK_RATE,
    CONF_TARIFF_CHANGE_2_STANDING_CHARGE,
    CONF_TARIFF_CHANGE_3_DATE,
    CONF_TARIFF_CHANGE_3_DAY_RATE,
    CONF_TARIFF_CHANGE_3_OFFPEAK_RATE,
    CONF_TARIFF_CHANGE_3_STANDING_CHARGE,
    CONF_TARIFF_MODE,
    CONF_VIRTUAL_SCENARIO,
    DEFAULT_OPTIONS,
)
from .kems_core import ControlConfig, ForecastConfig, ROIConfig, SimulationConfig
from .kems_core.cheap_grid_policy import effective_site_import_limit_kw
from .product_types import effective_operating_mode, normalise_system_type
from .tariff import (
    ScheduledTariffChange,
    TariffSettings,
    normalise_october_2026_loyal_options,
    parse_time,
)


@dataclass(frozen=True, slots=True)
class KEMSSettings:
    """Validated operational settings."""

    scan_interval_seconds: int
    history_days: int
    gas_kwh_per_m3: float
    system_type: str
    tariff: TariffSettings
    simulation: SimulationConfig
    forecast: ForecastConfig
    roi: ROIConfig
    control: ControlConfig

    @classmethod
    def from_options(cls, options: Mapping[str, Any]) -> KEMSSettings:
        """Build settings using defaults for omitted options."""
        values = normalise_october_2026_loyal_options(
            {**DEFAULT_OPTIONS, **dict(options)}
        )
        commissioning_date = _parse_date(values.get(CONF_COMMISSIONING_DATE))
        system_type = normalise_system_type(values.get(CONF_SYSTEM_TYPE))
        site_import_limit = effective_site_import_limit_kw(
            float(values[CONF_SITE_IMPORT_LIMIT]),
            float(values[CONF_APPROVED_DYNAMIC_SITE_IMPORT_LIMIT]),
            float(values[CONF_APPROVED_EV_MAX_CHARGE]),
        )
        return cls(
            scan_interval_seconds=max(int(values[CONF_SCAN_INTERVAL]), 30),
            history_days=max(int(values[CONF_HISTORY_DAYS]), 1),
            gas_kwh_per_m3=max(float(values[CONF_GAS_KWH_PER_M3]), 0.1),
            system_type=system_type,
            tariff=TariffSettings(
                mode=(
                    "manual"
                    if str(values[CONF_TARIFF_MODE]) == "manual"
                    else "automatic"
                ),
                day_rate_pence=max(float(values[CONF_MANUAL_DAY_RATE]), 0.0),
                offpeak_rate_pence=max(
                    float(values[CONF_MANUAL_OFFPEAK_RATE]),
                    0.0,
                ),
                standing_charge_pence=max(
                    float(values[CONF_MANUAL_STANDING_CHARGE]),
                    0.0,
                ),
                offpeak_start=parse_time(
                    values.get(CONF_MANUAL_OFFPEAK_START),
                    time(23, 30),
                ),
                offpeak_end=parse_time(
                    values.get(CONF_MANUAL_OFFPEAK_END),
                    time(5, 30),
                ),
                # The retired megakid Intelligent dispatcher cannot prove a
                # discounted Ohme daytime slot. Do not allow stale options
                # to grant tariff or large-import authority.
                intelligent_slots_enabled=False,
                scheduled_changes=tuple(
                    change
                    for change in (
                        _scheduled_tariff_change(
                            values,
                            CONF_TARIFF_CHANGE_1_DATE,
                            CONF_TARIFF_CHANGE_1_DAY_RATE,
                            CONF_TARIFF_CHANGE_1_OFFPEAK_RATE,
                            CONF_TARIFF_CHANGE_1_STANDING_CHARGE,
                        ),
                        _scheduled_tariff_change(
                            values,
                            CONF_TARIFF_CHANGE_2_DATE,
                            CONF_TARIFF_CHANGE_2_DAY_RATE,
                            CONF_TARIFF_CHANGE_2_OFFPEAK_RATE,
                            CONF_TARIFF_CHANGE_2_STANDING_CHARGE,
                        ),
                        _scheduled_tariff_change(
                            values,
                            CONF_TARIFF_CHANGE_3_DATE,
                            CONF_TARIFF_CHANGE_3_DAY_RATE,
                            CONF_TARIFF_CHANGE_3_OFFPEAK_RATE,
                            CONF_TARIFF_CHANGE_3_STANDING_CHARGE,
                        ),
                    )
                    if change is not None
                ),
            ),
            simulation=SimulationConfig(
                battery_capacity_kwh=float(values[CONF_BATTERY_CAPACITY]),
                # Alpha8.76 separates the optimiser target from the absolute
                # physical safety floor. Existing entries may still store the
                # historical 10% reserve option; Agile planning now protects at
                # least 15%, while the final safety owner stops discharge at 10%.
                battery_reserve_percent=max(
                    float(values[CONF_BATTERY_RESERVE]),
                    15.0,
                ),
                battery_initial_percent=float(values[CONF_BATTERY_INITIAL]),
                max_charge_kw=min(
                    float(values[CONF_MAX_CHARGE]),
                    max(float(values[CONF_INVERTER_LIMIT]), 0.1),
                ),
                max_discharge_kw=min(
                    float(values[CONF_MAX_DISCHARGE]),
                    max(float(values[CONF_INVERTER_LIMIT]), 0.1),
                ),
                charge_efficiency=float(values[CONF_CHARGE_EFFICIENCY]),
                discharge_efficiency=float(values[CONF_DISCHARGE_EFFICIENCY]),
                export_rate_pence=float(values[CONF_EXPORT_RATE]),
                export_tariff_status=(
                    "awaiting"
                    if str(values[CONF_EXPORT_TARIFF_STATUS]) == "awaiting"
                    else "active"
                ),
                inverter_limit_kw=max(
                    float(values[CONF_INVERTER_LIMIT]),
                    0.1,
                ),
                export_limit_kw=min(
                    float(values[CONF_EXPORT_LIMIT]),
                    max(float(values[CONF_INVERTER_LIMIT]), 0.1),
                ),
                eps_output_limit_kw=max(float(values[CONF_EPS_LIMIT]), 0.1),
                site_import_limit_kw=site_import_limit,
                battery_export_enabled=bool(values[CONF_BATTERY_EXPORT_ENABLED]),
                proposal_solar_enabled=bool(values[CONF_PROPOSAL_SOLAR_ENABLED]),
                proposal_solar_factor=float(values[CONF_PROPOSAL_SOLAR_FACTOR]),
                battery_power_positive_is_discharge=bool(
                    values[CONF_BATTERY_POWER_POSITIVE_IS_DISCHARGE]
                ),
                saving_session_enabled=bool(values[CONF_SAVING_SESSION_ENABLED]),
                island_reserve_percent=float(values[CONF_ISLAND_RESERVE_PERCENT]),
                strategy=(
                    "self_use"
                    if str(values[CONF_SIMULATION_STRATEGY]) == "self_use"
                    else "paced_export"
                ),
            ),
            forecast=ForecastConfig(
                enabled=bool(values[CONF_FORECAST_ENABLED]),
                open_meteo_enabled=bool(values[CONF_FORECAST_OPEN_METEO_ENABLED]),
                open_meteo_refresh_minutes=max(
                    int(values[CONF_FORECAST_OPEN_METEO_REFRESH_MINUTES]), 15
                ),
                performance_ratio=min(
                    max(float(values[CONF_FORECAST_PERFORMANCE_RATIO]), 0.1), 1.2
                ),
                reserve_safety_margin_percent=max(
                    float(values[CONF_FORECAST_RESERVE_SAFETY_MARGIN_PERCENT]), 0.0
                ),
                watch_margin_kwh=max(
                    float(values[CONF_FORECAST_WATCH_MARGIN_KWH]), 0.0
                ),
                recovery_margin_kwh=max(
                    float(values[CONF_FORECAST_RECOVERY_MARGIN_KWH]), 0.0
                ),
            ),
            roi=ROIConfig(
                system_cost_gbp=max(float(values[CONF_SYSTEM_COST]), 0.0),
                additional_costs_gbp=max(float(values[CONF_ADDITIONAL_COSTS]), 0.0),
                grants_rebates_gbp=max(float(values[CONF_GRANTS_REBATES]), 0.0),
                commissioning_date=commissioning_date,
                annual_maintenance_gbp=max(
                    float(values[CONF_ANNUAL_MAINTENANCE]),
                    0.0,
                ),
                manual_system_costs_gbp=max(
                    float(values[CONF_MANUAL_SYSTEM_COSTS]),
                    0.0,
                ),
                electricity_inflation_percent=float(values[CONF_ELECTRICITY_INFLATION]),
                battery_degradation_percent=max(
                    float(values[CONF_BATTERY_DEGRADATION]),
                    0.0,
                ),
                discount_rate_percent=max(float(values[CONF_DISCOUNT_RATE]), 0.0),
                forecast_years=max(int(values[CONF_ROI_FORECAST_YEARS]), 1),
            ),
            control=ControlConfig(
                operating_mode=effective_operating_mode(
                    system_type,
                    values[CONF_OPERATING_MODE],
                ),
                virtual_scenario=str(values[CONF_VIRTUAL_SCENARIO]),
                control_enabled=bool(values[CONF_CONTROL_ENABLED]),
                commissioned=bool(values[CONF_SYSTEM_COMMISSIONED]),
                emergency_stop=bool(values[CONF_EMERGENCY_STOP]),
                stale_data_seconds=max(int(values[CONF_STALE_DATA_SECONDS]), 30),
                grid_stability_seconds=max(
                    int(values[CONF_GRID_STABILITY_SECONDS]), 30
                ),
                eps_limit_kw=max(float(values[CONF_EPS_LIMIT]), 0.1),
                eps_warning_percent=float(values[CONF_EPS_WARNING_PERCENT]),
                eps_critical_percent=float(values[CONF_EPS_CRITICAL_PERCENT]),
                island_reserve_percent=float(values[CONF_ISLAND_RESERVE_PERCENT]),
                normal_reserve_percent=float(values[CONF_BATTERY_RESERVE]),
                battery_capacity_kwh=float(values[CONF_BATTERY_CAPACITY]),
                discharge_efficiency=float(values[CONF_DISCHARGE_EFFICIENCY]),
                max_charge_kw=min(
                    float(values[CONF_MAX_CHARGE]),
                    max(float(values[CONF_INVERTER_LIMIT]), 0.1),
                ),
                max_discharge_kw=min(
                    float(values[CONF_MAX_DISCHARGE]),
                    max(float(values[CONF_INVERTER_LIMIT]), 0.1),
                ),
                export_limit_kw=min(
                    float(values[CONF_EXPORT_LIMIT]),
                    max(float(values[CONF_INVERTER_LIMIT]), 0.1),
                ),
                inverter_limit_kw=max(float(values[CONF_INVERTER_LIMIT]), 0.1),
                site_import_limit_kw=site_import_limit,
                approved_dynamic_site_import_limit_kw=max(
                    float(values[CONF_APPROVED_DYNAMIC_SITE_IMPORT_LIMIT]), 0.0
                ),
                approved_ev_max_charge_kw=max(
                    float(values[CONF_APPROVED_EV_MAX_CHARGE]), 0.0
                ),
                battery_power_positive_is_discharge=bool(
                    values[CONF_BATTERY_POWER_POSITIVE_IS_DISCHARGE]
                ),
            ),
        )


def _scheduled_tariff_change(
    values: Mapping[str, Any],
    date_key: str,
    day_rate_key: str,
    offpeak_rate_key: str,
    standing_charge_key: str,
) -> ScheduledTariffChange | None:
    """Build one optional scheduled tariff fallback from config-entry options."""
    effective_from = _parse_date(values.get(date_key))
    if effective_from is None:
        return None
    return ScheduledTariffChange(
        effective_from=effective_from,
        day_rate_pence=max(float(values[day_rate_key]), 0.0),
        offpeak_rate_pence=max(float(values[offpeak_rate_key]), 0.0),
        standing_charge_pence=max(float(values[standing_charge_key]), 0.0),
    )


def _parse_date(value: Any) -> date | None:
    """Parse an optional ISO date from Home Assistant options."""
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None
