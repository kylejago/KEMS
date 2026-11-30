"""Commissioning-readiness assessment for KEMS shadow control."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .commissioning_export_limit import build_foxess_export_limit_readback_check
from .commissioning_restart_proof import restart_proof_matches
from .commissioning_session import (
    collect_battery_direction_records,
    collect_foxess_session_records,
)
from .const import (
    CONF_BATTERY_CURRENT,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BATTERY_VOLTAGE,
    CONF_GRID_EXPORT,
    CONF_GRID_IMPORT,
    CONF_HOUSE_LOAD,
    CONF_SOLAR_POWER,
)
from .entity import KEMSEntity
from .foxess_command_shadow import build_foxess_command_shadow_snapshot
from .kems_core.commissioning_evidence import (
    FOXESS_REQUIRED_TELEMETRY_FIELDS,
    BatteryDirectionObservation,
    assess_battery_power_direction,
    assess_foxess_power_balance,
    assess_foxess_telemetry_recovery,
    assess_foxess_telemetry_stability,
    assess_foxess_unit_contract,
)
from .kems_core.commissioning_presentation import (
    recorder_safe_commissioning_attributes,
)
from .kems_core.tariff_commissioning_gate import tariff_data_commissioning_ready
from .panel import PANEL_CONFIG_VERSION, panel_health_snapshot
from .product_types import EXPORT_TARIFF_TYPE_NONE, export_tariff_type_from_options
from .source_authority import PHYSICAL_SOURCE_KEYS, duplicate_physical_sources

PASS = "PASS"
WAIT = "WAIT"
FAIL = "FAIL"
FOXESS_PLATFORM = "foxess_modbus"


def _check(
    key: str,
    label: str,
    status: str,
    detail: str,
    *,
    required: bool = True,
) -> dict[str, Any]:
    """Return one stable commissioning checklist item."""
    return {
        "key": key,
        "label": label,
        "status": status,
        "detail": detail,
        "required": required,
    }


def _entity_platform(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """Return the integration platform that owns an entity."""
    if not entity_id:
        return None
    registry_entry = er.async_get(hass).async_get(entity_id)
    return registry_entry.platform if registry_entry is not None else None


def _entity_available(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Return whether one Home Assistant source currently has a usable state."""
    if not entity_id:
        return False
    state = hass.states.get(entity_id)
    return state is not None and state.state not in {"unknown", "unavailable"}


def _entity_unit(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """Return the raw Home Assistant unit exposed by one source entity."""
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None:
        return None
    value = state.attributes.get("unit_of_measurement")
    return str(value) if value is not None else None


def _entity_numeric_state(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """Return one finite numeric source state when available."""
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None or state.state in {"unknown", "unavailable"}:
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


def _battery_installation_pending(
    hass: HomeAssistant, mappings: Mapping[str, str]
) -> bool:
    """Identify the commissioned-inverter stage before the HV battery is fitted.

    A missing SOC by itself could be a fault, so KEMS only identifies the battery
    as not yet detected when FoxESS also reports essentially zero battery power and
    current plus a near-zero/sentinel battery voltage. This state is informational
    and can never relax control/write safety.
    """
    soc = mappings.get(CONF_BATTERY_SOC)
    power = mappings.get(CONF_BATTERY_POWER)
    voltage = mappings.get(CONF_BATTERY_VOLTAGE)
    current = mappings.get(CONF_BATTERY_CURRENT)
    entities = (soc, power, voltage, current)
    if any(
        not entity_id or _entity_platform(hass, entity_id) != FOXESS_PLATFORM
        for entity_id in entities
    ):
        return False
    if _entity_available(hass, soc):
        return False

    power_value = _entity_numeric_state(hass, power)
    voltage_value = _entity_numeric_state(hass, voltage)
    current_value = _entity_numeric_state(hass, current)
    return (
        power_value is not None
        and abs(power_value) <= 0.05
        and current_value is not None
        and abs(current_value) <= 0.1
        and voltage_value is not None
        and abs(voltage_value) <= 10.0
    )


def _source_check(
    hass: HomeAssistant,
    mappings: Mapping[str, str],
    key: str,
    label: str,
) -> dict[str, Any]:
    """Require a live FoxESS mapping for one commissioning source."""
    entity_id = mappings.get(key)
    if not entity_id:
        return _check(key, label, WAIT, "No source mapped yet")

    platform = _entity_platform(hass, entity_id)
    if platform != FOXESS_PLATFORM:
        return _check(
            key,
            label,
            WAIT,
            (
                f"Using {platform or 'unknown'} fallback: {entity_id}; "
                "waiting for FoxESS Modbus"
            ),
        )
    if not _entity_available(hass, entity_id):
        return _check(key, label, FAIL, f"FoxESS source is unavailable: {entity_id}")
    return _check(key, label, PASS, f"{entity_id} ({platform})")


def _battery_power_source_check(
    hass: HomeAssistant,
    mappings: Mapping[str, str],
) -> dict[str, Any]:
    """Accept direct battery power or a live FoxESS voltage/current derivation."""
    direct = mappings.get(CONF_BATTERY_POWER)
    if direct and _entity_platform(hass, direct) == FOXESS_PLATFORM:
        if _entity_available(hass, direct):
            return _check(
                "battery_power_mapping", "Battery power mapping", PASS, direct
            )
        return _check(
            "battery_power_mapping",
            "Battery power mapping",
            FAIL,
            f"FoxESS battery power source is unavailable: {direct}",
        )

    voltage = mappings.get(CONF_BATTERY_VOLTAGE)
    current = mappings.get(CONF_BATTERY_CURRENT)
    if (
        voltage
        and current
        and _entity_platform(hass, voltage) == FOXESS_PLATFORM
        and _entity_platform(hass, current) == FOXESS_PLATFORM
    ):
        if _entity_available(hass, voltage) and _entity_available(hass, current):
            return _check(
                "battery_power_mapping",
                "Battery power mapping",
                PASS,
                f"Derived from {voltage} × {current}",
            )
        return _check(
            "battery_power_mapping",
            "Battery power mapping",
            FAIL,
            "FoxESS voltage/current derivation is configured but unavailable",
        )

    return _check(
        "battery_power_mapping",
        "Battery power mapping",
        WAIT,
        "Waiting for FoxESS battery power or battery voltage/current sources",
    )


def _foxess_unit_evidence(
    hass: HomeAssistant,
    mappings: Mapping[str, str],
    *,
    battery_required: bool = True,
):
    """Return the raw-unit contract and deterministic source signature."""
    common_sources = (
        ("solar_power_kw", CONF_SOLAR_POWER),
        ("house_load_kw", CONF_HOUSE_LOAD),
        ("grid_import_kw", CONF_GRID_IMPORT),
        ("grid_export_kw", CONF_GRID_EXPORT),
    )
    if battery_required:
        common_sources = (("battery_soc", CONF_BATTERY_SOC), *common_sources)

    source_units: dict[str, str | None] = {}
    signature: list[tuple[str, str | None]] = []

    for role, key in common_sources:
        entity_id = mappings.get(key)
        unit = _entity_unit(hass, entity_id)
        source_units[role] = unit
        identity = f"{entity_id}|{unit}" if entity_id else None
        signature.append((role, identity))

    battery_power_derived = False
    if battery_required:
        direct = mappings.get(CONF_BATTERY_POWER)
        direct_is_foxess = bool(
            direct and _entity_platform(hass, direct) == FOXESS_PLATFORM
        )
        battery_power_derived = not direct_is_foxess
        if battery_power_derived:
            for role, key in (
                ("battery_voltage", CONF_BATTERY_VOLTAGE),
                ("battery_current", CONF_BATTERY_CURRENT),
            ):
                entity_id = mappings.get(key)
                unit = _entity_unit(hass, entity_id)
                source_units[role] = unit
                identity = f"{entity_id}|{unit}" if entity_id else None
                signature.append((role, identity))
        else:
            unit = _entity_unit(hass, direct)
            source_units["battery_power_kw"] = unit
            signature.append(
                ("battery_power_kw", f"{direct}|{unit}" if direct else None)
            )

    evidence = assess_foxess_unit_contract(
        source_units,
        battery_power_derived=battery_power_derived,
        battery_required=battery_required,
    )
    return evidence, tuple(sorted(signature)), battery_power_derived


def _related_foxess_entity(
    hass: HomeAssistant,
    reference_entity_id: str | None,
    suffix: str,
) -> str | None:
    """Return one available FoxESS entity on the same device with a known suffix."""
    if not reference_entity_id:
        return None
    registry = er.async_get(hass)
    reference = registry.async_get(reference_entity_id)
    if reference is None or reference.platform != FOXESS_PLATFORM:
        return None

    candidates = [
        item.entity_id
        for item in registry.entities.values()
        if item.platform == FOXESS_PLATFORM
        and getattr(item, "device_id", None) == getattr(reference, "device_id", None)
        and getattr(item, "disabled_by", None) is None
        and item.entity_id.endswith(suffix)
        and _entity_available(hass, item.entity_id)
    ]
    return candidates[0] if len(candidates) == 1 else None


def _battery_direction_observation(
    hass: HomeAssistant,
    mappings: Mapping[str, str],
    snapshot: Any,
) -> tuple[BatteryDirectionObservation, tuple[tuple[str, str | None], ...]]:
    """Build one read-only direction observation from authoritative FoxESS sources."""
    reference_entity_id = (
        mappings.get(CONF_BATTERY_POWER)
        or mappings.get(CONF_BATTERY_SOC)
        or mappings.get(CONF_BATTERY_CURRENT)
        or mappings.get(CONF_BATTERY_VOLTAGE)
    )
    definitions = (
        ("battery_energy_remaining_kwh", "_bms_kwh_remaining"),
        ("battery_charge_today_kwh", "_battery_charge_today"),
        ("battery_discharge_today_kwh", "_battery_discharge_today"),
    )
    values: dict[str, float | None] = {}
    signature: list[tuple[str, str | None]] = []

    for role, suffix in definitions:
        entity_id = _related_foxess_entity(hass, reference_entity_id, suffix)
        unit = _entity_unit(hass, entity_id)
        normalised_unit = (
            str(unit).strip().casefold().replace(" ", "") if unit else None
        )
        value = (
            _entity_numeric_state(hass, entity_id) if normalised_unit == "kwh" else None
        )
        values[role] = value
        signature.append(
            (
                role,
                (
                    f"{entity_id}|{unit}"
                    if entity_id and normalised_unit == "kwh"
                    else None
                ),
            )
        )

    return (
        BatteryDirectionObservation(
            timestamp=getattr(snapshot, "timestamp", None),
            battery_power_kw=getattr(snapshot, "battery_power_kw", None),
            battery_soc=getattr(snapshot, "battery_soc", None),
            battery_energy_remaining_kwh=values["battery_energy_remaining_kwh"],
            battery_charge_today_kwh=values["battery_charge_today_kwh"],
            battery_discharge_today_kwh=values["battery_discharge_today_kwh"],
        ),
        tuple(signature),
    )


def _foxess_registered_entities(hass: HomeAssistant) -> list[str]:
    """Return currently available entities owned by FoxESS Modbus."""
    registry = er.async_get(hass)
    result: list[str] = []
    for registry_entry in registry.entities.values():
        if registry_entry.platform != FOXESS_PLATFORM:
            continue
        if getattr(registry_entry, "disabled_by", None) is not None:
            continue
        if _entity_available(hass, registry_entry.entity_id):
            result.append(registry_entry.entity_id)
    return sorted(result)


def _physical_source_authority(
    hass: HomeAssistant,
    mappings: Mapping[str, str],
) -> dict[str, dict[str, Any]]:
    """Expose one commissioning-facing owner for every physical telemetry role."""
    return {
        key: {
            "entity_id": mappings.get(key),
            "platform": _entity_platform(hass, mappings.get(key)),
            "available": _entity_available(hass, mappings.get(key)),
        }
        for key in PHYSICAL_SOURCE_KEYS
    }


def _physical_source_uniqueness_check(
    hass: HomeAssistant,
    mappings: Mapping[str, str],
) -> dict[str, Any]:
    """Require distinct FoxESS telemetry entities for distinct physical roles."""
    duplicates = duplicate_physical_sources(mappings)
    if not duplicates:
        return _check(
            "physical_source_uniqueness",
            "Physical source uniqueness",
            PASS,
            "No physical telemetry entity is assigned to multiple KEMS roles",
        )

    detail = "; ".join(
        f"{entity_id} -> {', '.join(keys)}" for entity_id, keys in duplicates.items()
    )
    foxess_duplicate = any(
        _entity_platform(hass, entity_id) == FOXESS_PLATFORM for entity_id in duplicates
    )
    if foxess_duplicate:
        return _check(
            "physical_source_uniqueness",
            "Physical source uniqueness",
            FAIL,
            f"Duplicate commissioned physical source mapping: {detail}",
        )
    return _check(
        "physical_source_uniqueness",
        "Physical source uniqueness",
        WAIT,
        f"Pre-install fallback shares physical roles: {detail}; waiting for FoxESS",
    )


def build_commissioning_snapshot(
    hass: HomeAssistant,
    coordinator,
    *,
    data_override: Any | None = None,
) -> dict[str, Any]:
    """Build the complete commissioning readiness payload."""
    data = data_override if data_override is not None else coordinator.data
    mappings = coordinator.entities.as_dict()
    panel = panel_health_snapshot(hass)
    foxess_registered = _foxess_registered_entities(hass)
    foxess_mappings = {
        key: entity_id
        for key, entity_id in sorted(mappings.items())
        if _entity_platform(hass, entity_id) == FOXESS_PLATFORM
    }
    physical_source_authority = _physical_source_authority(hass, mappings)
    physical_source_duplicates = duplicate_physical_sources(mappings)
    battery_installation_pending = _battery_installation_pending(hass, mappings)
    solar_only_commissioning = bool(foxess_registered and battery_installation_pending)

    checks: list[dict[str, Any]] = []
    checks.append(
        _check(
            "data_quality",
            "Overall reporting data quality",
            (
                PASS
                if data.quality.score >= 95.0 and not data.quality.stale_fields
                else WAIT
            ),
            (
                f"{data.quality.score:.0f}% overall quality; "
                f"{len(data.quality.stale_fields)} stale field(s); "
                "informational only for control commissioning"
            ),
            required=False,
        )
    )
    checks.append(
        _check(
            "tariff_data",
            "Tariff data",
            (PASS if tariff_data_commissioning_ready(data.snapshot) else FAIL),
            (
                f"Current import {data.snapshot.current_import_rate} p/kWh; "
                f"cheap period confirmed={data.snapshot.cheap_period_confirmed}; "
                f"operational stale fields={list(data.snapshot.tariff_stale_fields)}; "
                "optional Intelligent staleness never grants extra-slot charging"
            ),
        )
    )
    checks.append(
        _check(
            "forecast_engine",
            "Forecast engine",
            PASS if data.forecast.ready and data.forecast_plan.ready else WAIT,
            (
                f"{data.forecast.source}; plan={data.forecast_plan.state}; "
                f"confidence={data.forecast_plan.confidence_percent:.1f}%"
            ),
        )
    )
    checks.append(
        _check(
            "foxess_connected",
            "FoxESS connected",
            PASS if foxess_registered else WAIT,
            (
                f"{len(foxess_registered)} available FoxESS Modbus entities"
                if foxess_registered
                else "Waiting for commissioned FoxESS Modbus entities"
            ),
        )
    )

    if battery_installation_pending:
        checks.append(
            _check(
                CONF_BATTERY_SOC,
                "Battery SOC mapping",
                WAIT,
                "Battery installation pending — SOC proof deferred",
            )
        )
        battery_power_check = _check(
            "battery_power_mapping",
            "Battery power mapping",
            WAIT,
            "Battery installation pending — power/direction proof deferred",
        )
    else:
        checks.append(
            _source_check(hass, mappings, CONF_BATTERY_SOC, "Battery SOC mapping")
        )
        battery_power_check = _battery_power_source_check(hass, mappings)
    checks.append(battery_power_check)
    checks.append(
        _source_check(hass, mappings, CONF_SOLAR_POWER, "Solar power mapping")
    )
    checks.append(
        _source_check(hass, mappings, CONF_GRID_IMPORT, "Grid import mapping")
    )
    checks.append(
        _source_check(hass, mappings, CONF_GRID_EXPORT, "Grid export mapping")
    )
    checks.append(_source_check(hass, mappings, CONF_HOUSE_LOAD, "House load mapping"))
    source_uniqueness_check = _physical_source_uniqueness_check(hass, mappings)
    checks.append(source_uniqueness_check)

    mapping_checks = {item["key"]: item for item in checks}
    site_physical_mappings_ready = all(
        mapping_checks[key]["status"] == PASS
        for key in (
            CONF_SOLAR_POWER,
            CONF_GRID_IMPORT,
            CONF_GRID_EXPORT,
            CONF_HOUSE_LOAD,
            "physical_source_uniqueness",
        )
    )
    foxess_physical_mappings_ready = site_physical_mappings_ready and all(
        mapping_checks[key]["status"] == PASS
        for key in (CONF_BATTERY_SOC, "battery_power_mapping")
    )
    commissioning_physical_mappings_ready = (
        site_physical_mappings_ready
        if solar_only_commissioning
        else foxess_physical_mappings_ready
    )

    unit_evidence, source_signature, battery_power_derived = _foxess_unit_evidence(
        hass,
        mappings,
        battery_required=not solar_only_commissioning,
    )
    unit_evidence_payload = unit_evidence.to_dict()
    if not commissioning_physical_mappings_ready:
        unit_check = _check(
            "foxess_unit_contract",
            "FoxESS raw unit contract",
            WAIT,
            "Waiting for all required live FoxESS physical telemetry mappings",
        )
    elif unit_evidence.ready:
        unit_check = _check(
            "foxess_unit_contract",
            "FoxESS raw unit contract",
            PASS,
            (
                f"{unit_evidence.checked_fields}/{unit_evidence.required_fields} "
                "raw source units match the KEMS normalisation contract"
            ),
        )
    else:
        unit_check = _check(
            "foxess_unit_contract",
            "FoxESS raw unit contract",
            FAIL,
            (
                f"{unit_evidence.state}: missing={list(unit_evidence.missing_fields)}; "
                f"mismatched={list(unit_evidence.mismatched_fields)}"
            ),
        )
    checks.append(unit_check)

    commissioning_evidence_sources_ready = (
        commissioning_physical_mappings_ready and unit_evidence.ready
    )
    foxess_evidence_sources_ready = (
        foxess_physical_mappings_ready
        and unit_evidence.ready
        and not solar_only_commissioning
    )
    records, session_metadata = collect_foxess_session_records(
        coordinator,
        source_signature=source_signature,
        snapshot=data.snapshot,
        ready=commissioning_evidence_sources_ready,
    )

    telemetry_evidence_payload: dict[str, Any] | None = None
    if not commissioning_evidence_sources_ready:
        telemetry_check = _check(
            "foxess_telemetry_stability",
            "FoxESS telemetry stability",
            WAIT,
            "Waiting for mapped FoxESS sources with a valid raw-unit contract",
        )
    else:
        telemetry_evidence = assess_foxess_telemetry_stability(
            records,
            expected_interval_seconds=coordinator.settings.scan_interval_seconds,
            battery_required=not solar_only_commissioning,
        )
        telemetry_evidence_payload = telemetry_evidence.to_dict()
        if telemetry_evidence.ready:
            telemetry_check = _check(
                "foxess_telemetry_stability",
                "FoxESS telemetry stability",
                PASS,
                (
                    f"{telemetry_evidence.complete_samples}/"
                    f"{telemetry_evidence.samples} fresh FoxESS samples complete; "
                    "max gap="
                    f"{telemetry_evidence.maximum_gap_seconds}s; allowed <= "
                    f"{telemetry_evidence.allowed_gap_seconds}s"
                ),
            )
        elif telemetry_evidence.state in {"collecting", "timestamp_incomplete"}:
            telemetry_check = _check(
                "foxess_telemetry_stability",
                "FoxESS telemetry stability",
                WAIT,
                (
                    f"{telemetry_evidence.state}: "
                    f"{telemetry_evidence.complete_samples}/"
                    f"{telemetry_evidence.samples} fresh samples complete; "
                    f"{telemetry_evidence.completeness_percent:.1f}%"
                ),
            )
        else:
            telemetry_check = _check(
                "foxess_telemetry_stability",
                "FoxESS telemetry stability",
                FAIL,
                (
                    f"{telemetry_evidence.state}: "
                    f"{telemetry_evidence.completeness_percent:.1f}% complete; "
                    f"missing={list(telemetry_evidence.missing_fields)}; "
                    f"stale={list(telemetry_evidence.stale_fields)}; max gap="
                    f"{telemetry_evidence.maximum_gap_seconds}s; allowed <= "
                    f"{telemetry_evidence.allowed_gap_seconds}s"
                ),
            )
    checks.append(telemetry_check)

    direction_observation, direction_source_signature = _battery_direction_observation(
        hass, mappings, data.snapshot
    )
    direction_records, direction_session_metadata = collect_battery_direction_records(
        coordinator,
        source_signature=source_signature + direction_source_signature,
        record=direction_observation,
        ready=foxess_evidence_sources_ready,
    )
    direction_evidence = assess_battery_power_direction(direction_records)
    direction_evidence_payload = direction_evidence.to_dict()
    detected_positive_is_discharge = direction_evidence.positive_is_discharge
    direction_samples = direction_evidence.evidence_samples
    direction_confidence = direction_evidence.confidence_percent
    configured_positive_is_discharge = bool(
        coordinator.settings.simulation.battery_power_positive_is_discharge
    )
    if solar_only_commissioning:
        battery_direction = _check(
            "battery_power_direction",
            "Battery power direction",
            WAIT,
            "Battery installation pending — battery sign proof deferred",
        )
    elif not foxess_evidence_sources_ready:
        battery_direction = _check(
            "battery_power_direction",
            "Battery power direction",
            WAIT,
            "Waiting for valid fresh-session FoxESS telemetry sources",
        )
    elif detected_positive_is_discharge is None:
        battery_direction = _check(
            "battery_power_direction",
            "Battery power direction",
            WAIT,
            (
                "Waiting for fresh-session battery energy movement while battery "
                "power is above 0.25 kW; evidence preference is BMS remaining "
                "energy, then daily charge/discharge counters, then SOC "
                f"({direction_samples} evidence sample(s))"
            ),
        )
    elif detected_positive_is_discharge == configured_positive_is_discharge:
        convention = (
            "positive = discharge"
            if detected_positive_is_discharge
            else "positive = charge"
        )
        battery_direction = _check(
            "battery_power_direction",
            "Battery power direction",
            PASS,
            (
                f"Observed {convention}; {direction_confidence:.1f}% confidence; "
                f"basis={dict(direction_evidence.basis_counts)}"
            ),
        )
    else:
        observed = (
            "positive = discharge"
            if detected_positive_is_discharge
            else "positive = charge"
        )
        configured = (
            "positive = discharge"
            if configured_positive_is_discharge
            else "positive = charge"
        )
        battery_direction = _check(
            "battery_power_direction",
            "Battery power direction",
            FAIL,
            f"Observed {observed}, but KEMS is configured as {configured}",
        )
    checks.append(battery_direction)

    grid_mapping_ready = all(
        next(item["status"] == PASS for item in checks if item["key"] == key)
        for key in (CONF_GRID_IMPORT, CONF_GRID_EXPORT)
    )
    grid_import = data.snapshot.grid_import_kw
    grid_export = data.snapshot.grid_export_kw
    if not grid_mapping_ready:
        grid_direction_check = _check(
            "grid_direction",
            "Grid direction / normalisation",
            WAIT,
            "Waiting for live FoxESS import and export mappings",
        )
    elif grid_import is None or grid_export is None:
        grid_direction_check = _check(
            "grid_direction",
            "Grid direction / normalisation",
            FAIL,
            "Mapped FoxESS grid values are unavailable after normalisation",
        )
    elif (
        grid_import < -0.01
        or grid_export < -0.01
        or (grid_import > 0.2 and grid_export > 0.2)
    ):
        grid_direction_check = _check(
            "grid_direction",
            "Grid direction / normalisation",
            FAIL,
            (
                f"Implausible normalised flow import={grid_import:.3f} kW, "
                f"export={grid_export:.3f} kW"
            ),
        )
    else:
        grid_direction_check = _check(
            "grid_direction",
            "Grid direction / normalisation",
            PASS,
            (
                f"mode={data.snapshot.grid_flow_mode}; import={grid_import:.3f} kW; "
                f"export={grid_export:.3f} kW"
            ),
        )
    checks.append(grid_direction_check)

    power_balance_evidence_payload: dict[str, Any] | None = None
    if not commissioning_evidence_sources_ready:
        power_balance_check = _check(
            "foxess_power_balance",
            "FoxESS whole-site power balance",
            WAIT,
            "Waiting for valid fresh-session FoxESS telemetry sources",
        )
    elif not solar_only_commissioning and battery_direction["status"] != PASS:
        power_balance_check = _check(
            "foxess_power_balance",
            "FoxESS whole-site power balance",
            WAIT,
            "Waiting for the battery power sign convention to be proven",
        )
    else:
        power_balance_evidence = assess_foxess_power_balance(
            records,
            positive_is_discharge=configured_positive_is_discharge,
            battery_required=not solar_only_commissioning,
            # Ignore ONLY identified post-command KH register-cohort
            # transients for long-window statistical readiness. Strict live
            # balance, DNO/export direction and stage proofs are unchanged.
            quarantine_self_use_settling=True,
        )
        power_balance_evidence_payload = power_balance_evidence.to_dict()
        if power_balance_evidence.ready:
            power_balance_check = _check(
                "foxess_power_balance",
                "FoxESS whole-site power balance",
                PASS,
                (
                    f"{power_balance_evidence.balanced_samples}/"
                    f"{power_balance_evidence.eligible_samples} eligible fresh samples "
                    f"balanced ({power_balance_evidence.balance_percent:.1f}%); max "
                    f"residual={power_balance_evidence.maximum_absolute_residual_kw} kW"
                ),
            )
        elif power_balance_evidence.state in {"collecting", "incomplete"}:
            power_balance_check = _check(
                "foxess_power_balance",
                "FoxESS whole-site power balance",
                WAIT,
                (
                    f"{power_balance_evidence.state}: "
                    f"{power_balance_evidence.eligible_samples}/"
                    f"{power_balance_evidence.samples} fresh samples eligible"
                ),
            )
        else:
            power_balance_check = _check(
                "foxess_power_balance",
                "FoxESS whole-site power balance",
                FAIL,
                (
                    f"{power_balance_evidence.state}: "
                    f"{power_balance_evidence.balance_percent:.1f}% balanced; mean "
                    f"residual={power_balance_evidence.mean_absolute_residual_kw} kW; "
                    f"max={power_balance_evidence.maximum_absolute_residual_kw} kW"
                ),
            )
    checks.append(power_balance_check)

    fresh_foxess_telemetry_proof_ready = bool(
        not solar_only_commissioning
        and all(
            check["status"] == PASS
            for check in (
                unit_check,
                telemetry_check,
                battery_direction,
                grid_direction_check,
                power_balance_check,
            )
        )
    )
    restart_required_fields = set(FOXESS_REQUIRED_TELEMETRY_FIELDS)
    telemetry_live_consistent = bool(
        all(
            getattr(data.snapshot, field, None) is not None
            for field in restart_required_fields
        )
        and not (
            restart_required_fields
            & set(getattr(data.snapshot, "stale_fields", ()) or ())
        )
    )
    direction_live_consistent = bool(
        direction_evidence_payload
        and (
            int(direction_evidence_payload.get("positive_is_charge_votes") or 0) == 0
            if configured_positive_is_discharge
            else int(direction_evidence_payload.get("positive_is_discharge_votes") or 0)
            == 0
        )
    )
    restart_power_balance_evidence = assess_foxess_power_balance(
        (data.snapshot,),
        positive_is_discharge=configured_positive_is_discharge,
        battery_required=True,
        minimum_samples=1,
    )
    restart_power_balance_payload = restart_power_balance_evidence.to_dict()
    power_balance_live_consistent = bool(restart_power_balance_evidence.ready)
    restart_live_evidence_consistent = bool(
        telemetry_live_consistent
        and direction_live_consistent
        and power_balance_live_consistent
    )

    restart_proof = getattr(coordinator, "commissioning_restart_proof", None)
    restart_proof_match = restart_proof_matches(
        restart_proof,
        source_signature=source_signature,
        direction_source_signature=source_signature + direction_source_signature,
        configured_positive_is_discharge=configured_positive_is_discharge,
    )
    restart_bridge_checks: list[str] = []
    telemetry_recovery_payload: dict[str, Any] | None = None
    if (
        restart_proof_match
        and restart_live_evidence_consistent
        and commissioning_evidence_sources_ready
        and foxess_evidence_sources_ready
    ):
        # The certificate alone still bridges WAIT only. An incomplete
        # historical stability window requires independent new proof before
        # restoring eligibility; retain the original diagnostic unchanged.
        if (
            telemetry_check["status"] == FAIL
            and not solar_only_commissioning
            and records
            and records[-1].timestamp == data.snapshot.timestamp
        ):
            recovery = assess_foxess_telemetry_recovery(
                records,
                expected_interval_seconds=coordinator.settings.scan_interval_seconds,
            )
            if recovery is not None:
                telemetry_recovery_payload = recovery.to_dict()
                previous_detail = str(telemetry_check.get("detail") or "")
                telemetry_check["status"] = PASS
                telemetry_check["detail"] = (
                    f"Independent recovery: {recovery.complete_samples} consecutive "
                    "complete samples, matching prior proof and live balance; "
                    f"original window: {previous_detail}"
                )
        for check in (telemetry_check, battery_direction, power_balance_check):
            if check["status"] != WAIT:
                continue
            previous_detail = str(check.get("detail") or "")
            check["status"] = PASS
            check["detail"] = (
                "Restart-safe prior proof retained while fresh session evidence "
                f"rebuilds; live check: {previous_detail}"
            )
            restart_bridge_checks.append(str(check["key"]))

    limits = {
        "inverter_limit_kw": data.simulation.inverter_limit_kw,
        "battery_charge_limit_kw": data.simulation.battery_charge_limit_kw,
        "battery_discharge_limit_kw": data.simulation.battery_discharge_limit_kw,
        "export_limit_kw": data.simulation.export_limit_kw,
        "eps_output_limit_kw": data.simulation.eps_output_limit_kw,
        "site_import_limit_kw": data.control.site_import_limit_kw,
    }
    kh7_positive_limits = (
        limits["inverter_limit_kw"],
        limits["battery_charge_limit_kw"],
        limits["battery_discharge_limit_kw"],
    )
    kh7_positive_limits_safe = all(
        value is not None and 0 < float(value) <= 7.0 for value in kh7_positive_limits
    )
    kems_export_limit = limits["export_limit_kw"]
    kems_export_limit_safe = kems_export_limit is not None and 0 <= float(
        kems_export_limit
    ) <= float(limits["inverter_limit_kw"])
    kh7_limits_safe = kh7_positive_limits_safe and kems_export_limit_safe
    checks.append(
        _check(
            "kh7_limits",
            "KH7 limits configured",
            PASS if kh7_limits_safe else FAIL,
            (
                f"inverter={limits['inverter_limit_kw']} kW; "
                f"charge={limits['battery_charge_limit_kw']} kW; "
                f"discharge={limits['battery_discharge_limit_kw']} kW; "
                f"KEMS export={limits['export_limit_kw']} kW"
            ),
        )
    )
    export_limit_readback_check = build_foxess_export_limit_readback_check(
        hass,
        coordinator,
        configured_export_limit_kw=limits["export_limit_kw"],
        control_override=data.control,
    )
    checks.append(export_limit_readback_check)

    command_shadow = build_foxess_command_shadow_snapshot(
        hass,
        coordinator,
        control_override=data.control,
    )
    binding = command_shadow.get("entity_binding") or {}
    binding_entities = binding.get("entities") or {}
    export_tariff_type = export_tariff_type_from_options(coordinator.entry.options)
    control_command_keys = ["work_mode", "force_charge_power", "min_soc_on_grid"]
    if export_tariff_type != EXPORT_TARIFF_TYPE_NONE:
        control_command_keys.extend(("force_discharge_power", "export_power_limit"))
    command_surface_ready = bool(
        binding.get("status") == PASS
        and all(
            (binding_entities.get(key) or {}).get("status") == PASS
            for key in control_command_keys
        )
    )
    checks.append(
        _check(
            "foxess_control_command_surface",
            "FoxESS bounded control command surface",
            PASS if command_surface_ready else WAIT,
            (
                (
                    "Unique work-mode, force-charge-power, Force Discharge, "
                    "Min SoC-on-grid and Export Power Limit entities are bound "
                    "to the authoritative FoxESS device"
                )
                if command_surface_ready
                and export_tariff_type != EXPORT_TARIFF_TYPE_NONE
                else (
                    "Unique work-mode, force-charge-power and Min SoC-on-grid "
                    "entities are bound to the authoritative FoxESS device"
                    if command_surface_ready
                    else str(
                        binding.get("reason")
                        or "Waiting for reviewed FoxESS control command entities"
                    )
                )
            ),
        )
    )
    eps_limit = limits["eps_output_limit_kw"]
    checks.append(
        _check(
            "eps_limit",
            "EPS limit configured",
            PASS if eps_limit is not None and 0 < float(eps_limit) <= 7.0 else FAIL,
            f"EPS output limit={eps_limit} kW",
        )
    )
    site_import_limit = limits["site_import_limit_kw"]
    checks.append(
        _check(
            "site_import_limit",
            "Site import limit confirmed",
            (
                PASS
                if site_import_limit is not None and float(site_import_limit) > 0
                else WAIT
            ),
            (
                f"Configured site limit={site_import_limit} kW"
                if site_import_limit is not None
                else "Waiting for installer/DNO-confirmed site import limit"
            ),
        )
    )

    shadow_safe = (
        data.control.plan_safe
        and data.control.data_fresh
        and data.control.preflight_total > 0
        and data.control.preflight_passed == data.control.preflight_total
    )
    checks.append(
        _check(
            "shadow_planner",
            "Shadow planner",
            PASS if shadow_safe else WAIT if solar_only_commissioning else FAIL,
            (
                f"preflight={data.control.preflight_passed}/"
                f"{data.control.preflight_total}; "
                f"next={data.control.next_action}"
            ),
        )
    )
    checks.append(
        _check(
            "emergency_stop",
            "Emergency stop",
            FAIL if coordinator.settings.control.emergency_stop else PASS,
            (
                "Emergency stop is engaged"
                if coordinator.settings.control.emergency_stop
                else "Available and not engaged"
            ),
        )
    )
    bounded_write_authority = bool(
        not data.control.commands_permitted
        or (
            data.control.real_backend_available
            and data.control.operating_mode == "control"
            and coordinator.settings.control.control_enabled
            and coordinator.settings.control.commissioned
            and data.control.data_fresh
            and data.control.plan_safe
        )
    )
    checks.append(
        _check(
            "real_write_lock",
            "Real hardware write authority",
            PASS if bounded_write_authority else FAIL,
            (
                "No real FoxESS command is currently permitted"
                if not data.control.commands_permitted
                else "Bounded Alpha9.56 non-Agile FoxESS control authority is active"
            ),
            required=False,
        )
    )

    checks.append(
        _check(
            "export_tariff",
            "Paid export tariff",
            PASS if data.simulation.export_tariff_active else WAIT,
            data.simulation.export_tariff_status,
            required=False,
        )
    )
    checks.append(
        _check(
            "panel_managed",
            "Panel managed",
            PASS if panel["managed"] else WAIT,
            f"Automatic OTA armed={panel['automatic_ota_armed']}",
            required=False,
        )
    )
    checks.append(
        _check(
            "panel_ota",
            "Panel OTA / firmware",
            PASS if panel["reported_version"] == PANEL_CONFIG_VERSION else WAIT,
            (
                f"reported={panel['reported_version']}; "
                f"expected={PANEL_CONFIG_VERSION}; "
                f"status={panel['status']}"
            ),
            required=False,
        )
    )

    required = [item for item in checks if item["required"]]
    fail_count = sum(item["status"] == FAIL for item in checks)
    wait_count = sum(item["status"] == WAIT for item in checks)
    pass_count = sum(item["status"] == PASS for item in checks)
    required_fail = any(item["status"] == FAIL for item in required)
    required_wait = any(item["status"] == WAIT for item in required)

    if required_fail:
        state = "Blocked"
    elif not foxess_registered:
        state = "Awaiting FoxESS"
    elif required_wait:
        state = "Commissioning"
    else:
        state = "Ready for Shadow"

    telemetry_proof_checks = {
        item["key"]: item["status"]
        for item in checks
        if item["key"]
        in {
            "foxess_unit_contract",
            "foxess_telemetry_stability",
            "battery_power_direction",
            "grid_direction",
            "foxess_power_balance",
        }
    }
    foxess_telemetry_proof_ready = (
        not solar_only_commissioning
        and bool(telemetry_proof_checks)
        and all(status == PASS for status in telemetry_proof_checks.values())
    )
    site_telemetry_proof_checks = {
        item["key"]: item["status"]
        for item in checks
        if item["key"]
        in {
            "foxess_unit_contract",
            "foxess_telemetry_stability",
            "grid_direction",
            "foxess_power_balance",
        }
    }
    foxess_site_telemetry_proof_ready = bool(site_telemetry_proof_checks) and all(
        status == PASS for status in site_telemetry_proof_checks.values()
    )

    ready_for_control = bool(
        state == "Ready for Shadow"
        and not solar_only_commissioning
        and command_surface_ready
    )

    return {
        "state": state,
        "ready_for_shadow": state == "Ready for Shadow",
        "ready_for_control": ready_for_control,
        "maximum_allowed_stage": "control" if ready_for_control else "shadow",
        "real_hardware_writes": (
            "eligible_with_explicit_opt_in" if ready_for_control else "blocked"
        ),
        "pass_count": pass_count,
        "wait_count": wait_count,
        "fail_count": fail_count,
        "required_checks": len(required),
        "checks": checks,
        "foxess_registered_entity_count": len(foxess_registered),
        "foxess_registered_entities": foxess_registered,
        "foxess_mappings": foxess_mappings,
        "physical_source_authority": physical_source_authority,
        "duplicate_physical_sources": {
            entity_id: list(keys)
            for entity_id, keys in physical_source_duplicates.items()
        },
        "battery_installation_pending": battery_installation_pending,
        "solar_only_commissioning": solar_only_commissioning,
        "foxess_site_mapping_gate_passed": site_physical_mappings_ready,
        "foxess_telemetry_mapping_gate_passed": foxess_physical_mappings_ready,
        "foxess_site_evidence_sources_ready": commissioning_evidence_sources_ready,
        "foxess_evidence_sources_ready": foxess_evidence_sources_ready,
        "foxess_unit_contract": unit_evidence_payload,
        "foxess_battery_power_derived": battery_power_derived,
        "foxess_commissioning_session": session_metadata,
        "foxess_battery_direction_session": direction_session_metadata,
        "foxess_telemetry_stability": telemetry_evidence_payload,
        "foxess_telemetry_recovery": telemetry_recovery_payload,
        "foxess_battery_direction_evidence": direction_evidence_payload,
        "foxess_power_balance": power_balance_evidence_payload,
        "fresh_foxess_telemetry_proof_ready": fresh_foxess_telemetry_proof_ready,
        "restart_commissioning_proof_available": isinstance(restart_proof, Mapping),
        "restart_commissioning_proof_matches": restart_proof_match,
        "restart_commissioning_live_evidence_consistent": (
            restart_live_evidence_consistent
        ),
        "restart_commissioning_live_power_balance": restart_power_balance_payload,
        "restart_commissioning_bridge_active": bool(restart_bridge_checks),
        "restart_commissioning_bridge_checks": restart_bridge_checks,
        "foxess_site_telemetry_proof_ready": foxess_site_telemetry_proof_ready,
        "foxess_telemetry_proof_ready": foxess_telemetry_proof_ready,
        "configured_battery_power_positive_is_discharge": (
            configured_positive_is_discharge
        ),
        "detected_battery_power_positive_is_discharge": detected_positive_is_discharge,
        "battery_direction_evidence_samples": direction_samples,
        "battery_direction_confidence_percent": direction_confidence,
        "limits": limits,
        "panel": panel,
        "shadow_command": {
            "operating_mode": data.control.operating_mode,
            "reason": data.control.operating_reason,
            "desired_work_mode": data.control.desired_work_mode,
            "desired_charge_power_kw": data.control.desired_charge_power_kw,
            "desired_battery_to_home_power_kw": (
                data.control.desired_battery_to_home_power_kw
            ),
            "desired_battery_export_power_kw": (
                data.control.desired_battery_export_power_kw
            ),
            "desired_total_discharge_power_kw": (
                data.control.desired_total_discharge_power_kw
            ),
            "desired_min_soc_percent": data.control.desired_min_soc_percent,
            "desired_ev_charging_allowed": data.control.desired_ev_charging_allowed,
            "desired_grid_export_allowed": data.control.desired_grid_export_allowed,
            "blocked_reason": data.control.blocked_reason,
            "next_action": data.control.next_action,
        },
    }


def commissioning_operator_state(snapshot: Mapping[str, Any], control: Any) -> str:
    """Present actual commissioned live readiness without granting authority.

    Snapshot evidence may be sampled before the coordinator's current live
    control result is published. An already commissioned, permitted, PASS
    control state resolves that reporting-only timing discrepancy; a failed
    or waiting commissioning state is never overridden. Physical write gates
    continue using the original unmodified commissioning snapshot.
    """
    if snapshot.get("ready_for_control") is True:
        return "Ready for Control"
    state = str(snapshot.get("state") or "Unknown")
    if (
        state == "Ready for Shadow"
        and getattr(control, "commissioned", False) is True
        and getattr(control, "commands_permitted", False) is True
        and getattr(control, "preflight_status", None) == "PASS"
    ):
        return "Ready for Control"
    return state


class KEMSCommissioningReadinessSensor(KEMSEntity, SensorEntity):
    """Expose compact Recorder-safe readiness; full evidence stays diagnostic."""

    _attr_name = "Commissioning readiness"
    _attr_icon = "mdi:clipboard-check-multiple-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        super().__init__(coordinator, "commissioning_readiness")
        self._hass = hass

    @property
    def native_value(self) -> str:
        snapshot = build_commissioning_snapshot(self._hass, self.coordinator)
        # Reporting only: the coordinator's last successful live preflight
        # resolves a transient snapshot/display sampling discrepancy.
        data = getattr(self.coordinator, "data", None)
        return commissioning_operator_state(snapshot, getattr(data, "control", None))

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        payload = build_commissioning_snapshot(self._hass, self.coordinator)
        data = getattr(self.coordinator, "data", None)
        attributes = recorder_safe_commissioning_attributes(payload)
        attributes["operator_display_state"] = commissioning_operator_state(
            payload, getattr(data, "control", None)
        )
        return attributes


class KEMSPanelManagementStatusSensor(KEMSEntity, SensorEntity):
    """Expose KEMS-managed ESPHome sync and OTA health."""

    _attr_name = "Panel management status"
    _attr_icon = "mdi:monitor-dashboard"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        super().__init__(coordinator, "panel_management_status")
        self._hass = hass

    @property
    def native_value(self) -> str:
        return str(panel_health_snapshot(self._hass)["status"])

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        return panel_health_snapshot(self._hass)


class KEMSPanelFirmwareVersionSensor(KEMSEntity, SensorEntity):
    """Expose the version that the ESP32 actually reported after flashing."""

    _attr_name = "Panel firmware version"
    _attr_icon = "mdi:chip"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        super().__init__(coordinator, "panel_firmware_version")
        self._hass = hass

    @property
    def native_value(self) -> str | None:
        value = panel_health_snapshot(self._hass)["reported_version"]
        return str(value) if value is not None else None

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        panel = panel_health_snapshot(self._hass)
        return {
            "expected_version": panel["expected_version"],
            "reported_entity_id": panel["reported_entity_id"],
            "managed": panel["managed"],
            "automatic_ota_armed": panel["automatic_ota_armed"],
        }


def build_commissioning_entities(
    hass: HomeAssistant, coordinator
) -> list[SensorEntity]:
    """Return KEMS commissioning and panel-health entities."""
    return [
        KEMSCommissioningReadinessSensor(hass, coordinator),
        KEMSPanelManagementStatusSensor(hass, coordinator),
        KEMSPanelFirmwareVersionSensor(hass, coordinator),
    ]
