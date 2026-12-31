"""Local supplier interval intake; no account API, services or control writes."""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_NAMESPACE
from .kems_core.historical_house_demand import HouseDemandHistory
from .kems_core.historical_physical_calibration import review_physical_calibration
from .kems_core.roi_history_reconciliation import review_historical_roi_charges
from .kems_core.supplier_charges import (
    CHARGE_FORMAT,
    SupplierChargeEvidence,
    baseline_capture_diagnostic,
    capture_completed_baseline,
    capture_joined_baseline,
    completed_power_down_estimate,
    historical_charge_adjustment_preview,
    merge_completed_baseline,
    recover_historical_baselines,
    supplier_cost_rows,
)
from .kems_core.supplier_csv_review import REVIEW_FORMAT, review_supplier_csv
from .kems_core.supplier_gas_bill_review import (
    GAS_BILL_FORMAT,
    project_reviewed_gas_days,
    review_gas_bill_periods,
)
from .kems_core.supplier_intervals import (
    _LONDON,
    FORMAT,
    KINDS,
    SupplierIntervalLedger,
    _utc,
    gas_calorific_value_diagnostic,
)
from .kems_core.supplier_reward_bill_review import (
    BILL_FORMAT,
    index_import_csv_rows,
    review_happy_hour_bill_credits,
)
from .kems_core.whole_home_tariff_reconciliation import (
    WholeHomeRateEvidence,
    merge_whole_home_review,
    review_whole_home_tariffs,
)
from .providers.entity_map import KEMSEntities

_LOGGER = logging.getLogger(__name__)
_REFRESH = timedelta(minutes=30)
_BASELINE_REFRESH = timedelta(seconds=60)
_HISTORY_BATCH_DAYS = 7
_HISTORY_MAX_BATCHES = 12
_HISTORY_FAILURE_RETRY = timedelta(hours=1)
_HISTORY_EXHAUSTED_RETRY = timedelta(days=7)
_FILE_NAME = "kems_supplier_intervals.json"
_GAS_REFERENCE_FILE = "kems_gas_daily_reference.json"
_GAS_CSV_FILE = "kems_supplier_gas_intervals.json"
_CHARGE_FILE = "kems_supplier_charges.json"
_REVIEW_FILE = "kems_supplier_review_intervals.json"
_REWARD_BILL_FILE = "kems_supplier_happy_hour_bills.json"
_GAS_BILL_FILE = "kems_supplier_gas_bills.json"
_HOUSE_HISTORY_FILE = "kems_house_demand_history.json"
_PHYSICAL_CALIBRATION_FILE = "kems_physical_calibration.json"
_WHOLE_HOME_RATE_FILE = "kems_supplier_whole_home_rates.json"
_MAX_FILE_BYTES = 10_000_000


def _read_bootstrap(path: Path) -> Any:
    if not path.is_file():
        return None
    if path.stat().st_size > _MAX_FILE_BYTES:
        raise ValueError("Supplier interval bootstrap exceeds size limit")
    return json.loads(path.read_text(encoding="utf-8"))


class SupplierIntervalRecorder:
    """Retain published supplier readings without blocking physical decisions."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self.complete_meter_days = {}
        self._ledger = SupplierIntervalLedger()
        self._charges = SupplierChargeEvidence()
        self._whole_home_rates = WholeHomeRateEvidence()
        self._late_events: dict[str, Any] = {}
        self._completed_ids: set[str] = set()
        self._store = Store(
            hass, 1, f"{DOMAIN}.{entry_id}.{STORAGE_NAMESPACE}.supplier_intervals"
        )
        self._next_at: datetime | None = None
        self._dirty = False
        self._history_task = None
        self._history_task_obsolete = False
        self._history_discarded_batches = 0
        self._history_coverage: dict[str, Any] = {}
        self._history_anchor: datetime | None = None
        self._history_entities: dict[str, str] = {}
        self._history_batches = 0
        self._history_candidate_rows = 0
        self._history_consumption_rows = 0
        self._history_empty_batches = 0
        self._history_baseline_rows = 0
        self._history_changed = False
        self._next_baseline_at: datetime | None = None
        self._baseline_status: dict[str, Any] = {}
        self._history_status = {"status": "not_attempted"}
        self._history_retry_at: datetime | None = None
        self._status: dict[str, Any] = {"status": "not_loaded"}
        self._csv_review: dict[str, Any] = {"status": "not_supplied"}
        self._csv_import_index: dict[str, Any] = {}
        self._gas_bill_review: dict[str, Any] = {"status": "not_supplied"}
        self._house_history = None
        self._house_history_entity = None
        self._house_history_status: dict[str, Any] = {"status": "not_supplied"}
        self._physical_calibration: dict[str, Any] = {"status": "not_supplied"}
        self._reward_bill_reference: dict[str, Any] = {}

    def _refresh_meter_summary(self):
        totals = {}
        status = self._ledger.summary(complete_totals=totals)
        self.complete_meter_days = totals
        return status

    @property
    def status(self) -> dict[str, Any]:
        return {
            **self._status,
            "local_supplier_csv_review": dict(self._csv_review),
            "local_gas_bill_review": dict(self._gas_bill_review),
            "local_house_demand_history": dict(self._house_history_status),
            "local_physical_calibration": dict(self._physical_calibration),
            "historical_charge_recovery": {
                **self._history_status,
                "next_retry_at": (
                    self._history_retry_at.isoformat()
                    if self._history_retry_at is not None
                    else None
                ),
                "manual_csv_required": False,
                "discarded_mapping_batches": self._history_discarded_batches,
                **self._history_coverage,
            },
            "power_down_baseline_capture": dict(self._baseline_status),
        }

    def financial_recovery_summary(self, reward_audit):
        """Bounded cached reporting state; no extra supplier query or ledger write."""
        recovery = self._history_status
        coverage = self._history_coverage
        missing_meter = coverage.get("missing_meter_days", {})
        missing_price = coverage.get("missing_priced_days", {})
        conflicts = coverage.get("unmatched_or_conflicted_intervals")
        if self._status.get("status") == "load_failed":
            state = "unavailable"
        elif self._history_task_obsolete:
            state = "mapping_changed"
        elif conflicts:
            state = "conflicting_or_unmatched_evidence"
        elif recovery.get("stop_reason") == "all_retained_complete_days_priced":
            state = "retained_estimates_complete"
        else:
            state = "recovery_pending"
        return {
            "state": state,
            "recovery_status": recovery.get("status"),
            "stop_reason": recovery.get("stop_reason"),
            "missing_meter_day_counts": {
                kind: len(days) for kind, days in missing_meter.items()
            },
            "missing_priced_day_counts": dict(missing_price),
            "missing_gas_evidence_day_count": len(
                coverage.get("missing_gas_evidence_days", [])
            ),
            "unmatched_or_conflicted_intervals": conflicts,
            "complete_meter_day_counts": dict(coverage.get("complete_energy_days", {})),
            "automatic_charge_source_status": dict(
                self._status.get("automatic_charge_source_status", {})
            ),
            "next_retry_at": (
                self._history_retry_at.isoformat()
                if self._history_retry_at is not None
                else None
            ),
            "pending_reward_count": reward_audit.get("pending_count"),
            "unsettled_reward_pence": reward_audit.get("unsettled_total_pence"),
            "manual_csv_required": False,
            "supplier_settlement_verified": False,
            "live_financial_adjustment_authorised": False,
        }

    def reviewed_historical_roi(
        self, daily_records, history, *, now, commissioning_date, ev_cost_buckets=None
    ):
        """Cache the pure financial review; no extra API or hardware requests."""
        if self._status.get("status") == "load_failed" or self._history_task_obsolete:
            return {"scope": "historical_financial_source_unavailable"}
        key = (
            commissioning_date,
            now.date(),
            tuple(sorted(ev_cost_buckets or {})),
            len(self._ledger.rows),
            len(self._ledger.conflicts),
            len(self._charges.rows),
            len(self._charges.conflicts),
            len(self._whole_home_rates.rows),
            len(self._whole_home_rates.conflicts),
            tuple(
                (row["start"], row["kwh"], row["charge_pence"])
                for row in self._csv_review.get("revised_import_slots", [])
            ),
            tuple(
                (
                    day,
                    tuple(
                        row.get(field)
                        for field in (
                            "import_cost_pence",
                            "export_income_pence",
                            "actual_avoided_import_value_pence",
                            "actual_system_value_pence",
                            "__data_complete",
                            "happy_hour_estimated_credit_pence",
                        )
                    ),
                )
                for day, row in sorted(daily_records.items())
            ),
        )
        prior = getattr(self, "_reviewed_roi_cache", None)
        if prior is not None and prior[0] == key and now < prior[1]:
            return prior[2]
        audit = review_historical_roi_charges(
            self._charges,
            self._ledger,
            daily_records,
            history,
            now=now,
            commissioning_date=commissioning_date,
            ev_cost_buckets=ev_cost_buckets,
        )
        whole_home = review_whole_home_tariffs(
            self._whole_home_rates,
            self._charges,
            self._ledger,
            daily_records,
            history,
            now=now,
            commissioning_date=commissioning_date,
            revised_csv_rows=self._csv_review.get("revised_import_slots", ()),
            recovered_house=self._house_history,
        )
        audit = merge_whole_home_review(audit, whole_home)
        self._reviewed_roi_cache = (key, now + _REFRESH, audit)
        return audit

    def electricity_reconciliation(self, daily_records, *, now):
        return self._ledger.electricity_reconciliation(daily_records, now=now)

    def provisional_gas_reconciliation(self, records, *, now):
        result = self._ledger.provisional_gas_reconciliation(records, now=now)
        return project_reviewed_gas_days(
            result, self._csv_review, self._gas_bill_review
        )

    def financial_reconciliation(
        self, daily_records, *, now, commissioning_date, include_daily_audit=False
    ):
        result = self._charges.reconciliation(
            self._ledger,
            daily_records,
            now=now,
            commissioning_date=commissioning_date,
            include_daily_audit=include_daily_audit,
        )
        if include_daily_audit:
            result["historical_adjustment_preview"] = (
                historical_charge_adjustment_preview(result)
            )
            for item in result["kinds"].values():
                item.pop("daily_charge_audit", None)
        return result

    def happy_hour_charge_comparison(self, reward_audit, *, now):
        result = self._charges.happy_hour_charge_comparison(
            self._ledger, reward_audit, now=now
        )
        result["local_bill_credit_review"] = review_happy_hour_bill_credits(
            self._reward_bill_reference,
            self._csv_import_index,
            self._ledger,
            reward_audit,
            now=now,
        )
        return result

    @property
    def late_power_down_evidence(self):
        return {
            "scope": "supplier_meter_and_exact_baseline_estimates",
            "events": [
                completed_power_down_estimate(self._ledger, item)
                for item in list(self._late_events.values())[-64:]
                if item.get("session_id") in self._completed_ids
            ],
            "joined_baselines_retained": [
                item
                for item in self._late_events.values()
                if item.get("session_id") not in self._completed_ids
            ],
            "supplier_settled": False,
            "roi_or_ledger_write_authorised": False,
        }

    def _dump(self):
        return {
            **self._ledger.dump(),
            "charge_evidence": self._charges.dump(),
            "whole_home_rate_evidence": self._whole_home_rates.dump(),
            "late_power_down_evidence": self._late_events,
            "completed_power_down_ids": sorted(self._completed_ids),
        }

    async def _async_read_whole_home_rate_file(self, now):
        try:
            data = await self._hass.async_add_executor_job(
                _read_bootstrap, Path(self._hass.config.path(_WHOLE_HOME_RATE_FILE))
            )
            if data is not None:
                self._dirty |= await self._hass.async_add_executor_job(
                    lambda: self._whole_home_rates.ingest(data, now=now)
                )
        except (OSError, ValueError, TypeError):
            _LOGGER.warning("KEMS explicit whole-home tariff reference not accepted")

    async def _async_read_charge_file(self, now):
        try:
            data = await self._hass.async_add_executor_job(
                _read_bootstrap, Path(self._hass.config.path(_CHARGE_FILE))
            )
            if isinstance(data, dict) and data.get("format") == CHARGE_FORMAT:
                self._dirty |= await self._hass.async_add_executor_job(
                    lambda: self._charges.ingest(
                        data.get("rows") or [], source="octopus_csv", now=now
                    )
                )
        except (OSError, ValueError, TypeError):
            _LOGGER.warning("KEMS supplier charge reference file not accepted")

    async def _async_read_supplier_review_file(self, now):
        """Local opt-in reference, refreshed without an inverter or HA restart."""
        try:
            data = await self._hass.async_add_executor_job(
                _read_bootstrap, Path(self._hass.config.path(_REVIEW_FILE))
            )
            if data is None:
                self._csv_review = {"status": "not_supplied"}
                self._csv_import_index = {}
                return
            if not isinstance(data, dict) or data.get("format") != REVIEW_FORMAT:
                raise ValueError("Invalid supplier CSV review format")
            changed, audit = await self._hass.async_add_executor_job(
                lambda: review_supplier_csv(
                    self._ledger, self._charges, data.get("rows"), now=now
                )
            )
            self._dirty |= changed
            self._csv_review = audit
            self._csv_import_index = await self._hass.async_add_executor_job(
                index_import_csv_rows, data["rows"]
            )
            if changed:
                self._reviewed_roi_cache = None
        except (OSError, ValueError, TypeError):
            self._csv_review = {"status": "invalid_reference"}
            self._csv_import_index = {}
            _LOGGER.warning("KEMS supplier CSV review reference not accepted")

    async def _async_read_house_history_file(self, now):
        """Only a mapped local state export may supply bounded house readings."""
        self._house_history = None
        self._reviewed_roi_cache = None
        try:
            data = await self._hass.async_add_executor_job(
                _read_bootstrap, Path(self._hass.config.path(_HOUSE_HISTORY_FILE))
            )
            if data is None:
                self._house_history_status = {"status": "not_supplied"}
                return
            history = await self._hass.async_add_executor_job(
                lambda: HouseDemandHistory(
                    data, entity_id=self._house_history_entity, now=now
                )
            )
            self._house_history = history
            self._house_history_status = history.status
        except (OSError, TypeError, ValueError):
            self._house_history_status = {"status": "invalid_or_unbound_reference"}
            _LOGGER.warning("KEMS historical household reference not accepted")

    async def _async_read_physical_calibration(self, now, entities):
        """Compare local raw-state observations, never update electrical settings."""
        try:
            payload = await self._hass.async_add_executor_job(
                _read_bootstrap,
                Path(self._hass.config.path(_PHYSICAL_CALIBRATION_FILE)),
            )
            if payload is None:
                self._physical_calibration = {"status": "not_supplied"}
                return
            sources = {
                "battery_power": entities.battery_power_kw,
                "battery_soc": entities.battery_soc,
                "import_total": (
                    f"{entities.grid_import_kw}_energy_total"
                    if entities.grid_import_kw
                    else None
                ),
                "export_total": (
                    f"{entities.grid_export_kw}_energy_total"
                    if entities.grid_export_kw
                    else None
                ),
            }

            def review():
                return review_physical_calibration(
                    payload,
                    sources=sources,
                    supplier_days={
                        kind: self._ledger.complete_day_totals(kind)
                        for kind in ("electricity_import", "electricity_export")
                    },
                    now=now,
                )

            self._physical_calibration = await self._hass.async_add_executor_job(review)
        except (OSError, TypeError, ValueError, OverflowError):
            self._physical_calibration = {"status": "invalid_or_unbound_reference"}
            _LOGGER.warning("KEMS physical calibration reference not accepted")

    async def _async_read_gas_bill_file(self, now):
        """Read only explicitly dated local bill evidence; never alter ledger."""
        try:
            data = await self._hass.async_add_executor_job(
                _read_bootstrap, Path(self._hass.config.path(_GAS_BILL_FILE))
            )
            if data is None:
                self._gas_bill_review = {"status": "not_supplied"}
                return
            if not isinstance(data, dict) or data.get("format") != GAS_BILL_FORMAT:
                raise ValueError("Invalid gas bill format")
            self._gas_bill_review = review_gas_bill_periods(
                data, self._csv_review.get("days", ()), now=now
            )
        except (OSError, ValueError, TypeError):
            self._gas_bill_review = {"status": "invalid_reference"}
            _LOGGER.warning("KEMS local gas bill reference not accepted")

    async def _async_read_reward_bill_file(self):
        try:
            data = await self._hass.async_add_executor_job(
                _read_bootstrap, Path(self._hass.config.path(_REWARD_BILL_FILE))
            )
            self._reward_bill_reference = (
                data
                if isinstance(data, dict) and data.get("format") == BILL_FORMAT
                else {}
            )
        except (OSError, ValueError, TypeError):
            self._reward_bill_reference = {}
            _LOGGER.warning("KEMS local reward bill reference not accepted")

    async def _async_read_gas_csv_file(self, now):
        try:
            data = await self._hass.async_add_executor_job(
                _read_bootstrap, Path(self._hass.config.path(_GAS_CSV_FILE))
            )
            if isinstance(data, dict) and data.get("format") == FORMAT:
                rows = data.get("rows")
                if not isinstance(rows, list) or any(
                    not isinstance(row, dict) or row.get("kind") != "gas"
                    for row in rows
                ):
                    raise ValueError("Gas reference must contain only gas rows")
                self._dirty |= await self._hass.async_add_executor_job(
                    lambda: self._ledger.ingest(rows, source="octopus_csv", now=now)
                )
        except (OSError, ValueError, TypeError):
            _LOGGER.warning("KEMS gas CSV reference file not accepted")

    async def async_load(self) -> None:
        now = datetime.now(UTC)
        try:
            stored = await self._store.async_load()
            await self._hass.async_add_executor_job(
                lambda: self._ledger.restore(stored, now=now)
            )
            if isinstance(stored, dict):
                await self._hass.async_add_executor_job(
                    lambda: self._charges.restore(
                        stored.get("charge_evidence"), now=now
                    )
                )
                await self._hass.async_add_executor_job(
                    lambda: self._whole_home_rates.restore(
                        stored.get("whole_home_rate_evidence"), now=now
                    )
                )
                events = stored.get("late_power_down_evidence")
                if isinstance(events, dict):
                    self._late_events = {
                        key: value
                        for key, value in events.items()
                        if isinstance(key, str) and isinstance(value, dict)
                    }
                completed_ids = stored.get("completed_power_down_ids")
                self._completed_ids = (
                    {
                        key
                        for key in completed_ids
                        if isinstance(key, str) and key in self._late_events
                    }
                    if isinstance(completed_ids, list)
                    else set(self._late_events)
                )
            await self._async_read_charge_file(now)
            await self._async_read_whole_home_rate_file(now)
            await self._async_read_gas_csv_file(now)
            path = Path(self._hass.config.path(_FILE_NAME))
            data = await self._hass.async_add_executor_job(_read_bootstrap, path)
            if isinstance(data, dict) and data.get("format") == FORMAT:
                changed = await self._hass.async_add_executor_job(
                    lambda: self._ledger.ingest(
                        data.get("rows") or [], source="octopus_csv", now=now
                    )
                )
                self._dirty |= changed
                self._dirty |= await self._hass.async_add_executor_job(
                    lambda: self._charges.ingest(
                        data.get("rows") or [], source="octopus_csv", now=now
                    )
                )
            await self._async_read_supplier_review_file(now)
            await self._async_read_reward_bill_file()
            await self._async_read_gas_bill_file(now)
            # Persist the migration even if the original CSV is unchanged.
            self._dirty |= (
                bool(self._ledger.quarantined_gas)
                and isinstance(stored, dict)
                and "quarantined_gas_rows" not in stored
            )
            reference_path = Path(self._hass.config.path(_GAS_REFERENCE_FILE))
            try:
                reference = await self._hass.async_add_executor_job(
                    _read_bootstrap, reference_path
                )
                if (
                    isinstance(reference, dict)
                    and reference.get("format") == "kems-gas-daily-reference-v1"
                ):
                    self._dirty |= await self._hass.async_add_executor_job(
                        lambda: self._ledger.ingest_gas_daily_reference(
                            reference.get("rows") or [], now=now
                        )
                    )
            except (OSError, ValueError, TypeError):
                _LOGGER.warning("KEMS gas daily reference file not accepted")
            if self._dirty:
                await self._store.async_save(self._dump())
                self._dirty = False
            self._status = await self._hass.async_add_executor_job(
                self._refresh_meter_summary
            )
        except Exception:
            _LOGGER.exception("KEMS supplier interval recovery unavailable")
            self._status = {"status": "load_failed"}

    def _retain_baseline(self, evidence):
        key = evidence["session_id"]
        prior = self._late_events.get(key)
        merged = merge_completed_baseline(prior, evidence) if prior else evidence
        if merged == prior:
            return False
        self._late_events[key] = merged
        return True

    async def _recover_recorded_charges(self, entities, start, end):
        """One bounded, read-only query outside the live coordinator scan."""
        from homeassistant.components.recorder import get_instance, history

        completed = [
            dict(item)
            for key, item in self._late_events.items()
            if key in self._completed_ids
        ]

        def read():
            states = history.get_significant_states(
                self._hass,
                start,
                end,
                entity_ids=list(entities),
                include_start_time_state=False,
                significant_changes_only=False,
                minimal_response=False,
                no_attributes=False,
            )
            # Repeated HA states can contain identical charge attributes.
            # Collapse only byte-equivalent observations; retain revisions.
            result = {}
            for entity_id, kind in entities.items():
                for state in states.get(entity_id, []):
                    if state.state in {"unknown", "unavailable"}:
                        continue
                    if kind in ("baseline_import", "baseline_export"):
                        for evidence in recover_historical_baselines(
                            completed, state.attributes, kind.removeprefix("baseline_")
                        ):
                            key = json.dumps(evidence, sort_keys=True)
                            result[key] = {"baseline_evidence": evidence}
                        continue
                    if kind == "consumption:gas":
                        attrs = state.attributes
                        if attrs.get("unit_of_measurement") != "kWh" or not isinstance(
                            attrs.get("charges"), list
                        ):
                            continue
                        source = (
                            "octopus_integration"
                            if attrs.get("is_estimated") is False
                            else "octopus_estimated_gas"
                        )
                        # Retain the calorific setting that accompanied the
                        # original observation, never today's replacement.
                        for item in attrs["charges"]:
                            if not isinstance(item, dict):
                                continue
                            evidence = {
                                "kind": "gas",
                                "start": item.get("start"),
                                "end": item.get("end"),
                                "kwh": item.get("consumption_kwh"),
                                "consumption_m3": item.get("consumption_m3"),
                            }
                            envelope = {
                                "gas_history_evidence": evidence,
                                "source": source,
                                "calorific_value": attrs.get("calorific_value"),
                            }
                            key = json.dumps(envelope, sort_keys=True, default=str)
                            result[key] = envelope
                        continue
                    if kind.startswith("consumption:"):
                        direction = kind.removeprefix("consumption:")
                        attrs = state.attributes
                        if (
                            attrs.get("unit_of_measurement") != "kWh"
                            or attrs.get("is_export")
                            is not (direction == "electricity_export")
                            or not isinstance(attrs.get("charges"), list)
                        ):
                            continue
                        for item in attrs["charges"]:
                            if not isinstance(item, dict):
                                continue
                            energy = {
                                "kind": direction,
                                "start": item.get("start"),
                                "end": item.get("end"),
                                "kwh": item.get("consumption"),
                            }
                            key = ("consumption", *map(str, energy.values()))
                            result[key] = {"consumption_evidence": energy}
                        continue
                    for row in supplier_cost_rows(kind, state.attributes):
                        key = tuple(str(value) for value in row.values())
                        result[key] = row
            return list(result.values())

        return await get_instance(self._hass).async_add_executor_job(read)

    def _ingest_historical_gas(self, observations, now):
        """Keep recorded gas evidence quarantined and preserve original settings."""
        changed = False
        by_source = {}
        by_setting = {}
        for item in observations:
            if not isinstance(item, dict) or item.get("source") not in (
                "octopus_integration",
                "octopus_estimated_gas",
            ):
                continue
            row = item.get("gas_history_evidence")
            if not isinstance(row, dict) or row.get("kind") != "gas":
                continue
            source = item["source"]
            by_source.setdefault(source, []).append(row)
            value = item.get("calorific_value")
            audit = gas_calorific_value_diagnostic({"calorific_value": value})
            if audit["setting_plausible_for_uk_metric_gas"] is True:
                key = (source, audit["provider_calorific_value"])
                by_setting.setdefault(key, []).append(row)
        for source, rows in by_source.items():
            changed |= self._ledger.ingest(rows, source=source, now=now)
        for (source, value), rows in by_setting.items():
            changed |= self._ledger.ingest_gas_conversion(
                rows, source=source, calorific_value=value, now=now
            )
        return changed

    def _missing_gas_evidence_days(self, now, commissioning_date):
        """Bound recovery to dates with prior retained gas evidence."""
        audit = self._ledger.provisional_gas_reconciliation((), now=now)
        retained = set(audit["complete_evidence_day_dates"])
        if not retained:
            return []
        today = now.astimezone(_LONDON).date()
        first = max(
            today - timedelta(days=_HISTORY_BATCH_DAYS * _HISTORY_MAX_BATCHES),
            commissioning_date + timedelta(days=1),
            date.fromisoformat(min(retained)),
        )
        last = today - timedelta(days=3)
        return [
            (first + timedelta(days=offset)).isoformat()
            for offset in range(max(0, (last - first).days + 1))
            if (first + timedelta(days=offset)).isoformat() not in retained
        ]

    async def _consume_recorded_charges(
        self, now, entities, *, commissioning_date=None
    ):
        """Read at most one seven-day batch per normal supplier scan."""
        changed = False
        if self._history_task is not None:
            if dict(entities) != self._history_entities:
                self._history_task_obsolete = True
                self._history_coverage = {}
            if not self._history_task.done():
                return False
            if self._history_task_obsolete:
                # Drain the old task without accepting any result, even if
                # the mapping changed away and then returned while it ran.
                if not self._history_task.cancelled():
                    self._history_task.exception()
                self._history_task = None
                self._history_task_obsolete = False
                self._history_discarded_batches += 1
                self._history_entities = {}
                self._history_status = {"status": "mapping_changed"}
        if self._history_task is not None:
            task, self._history_task = self._history_task, None
            try:
                rows = task.result()
                charges = [
                    row
                    for row in rows
                    if "baseline_evidence" not in row
                    and "consumption_evidence" not in row
                    and "gas_history_evidence" not in row
                ]
                consumption = [
                    row["consumption_evidence"]
                    for row in rows
                    if "consumption_evidence" in row
                ]
                baselines = [
                    row["baseline_evidence"]
                    for row in rows
                    if "baseline_evidence" in row
                ]
                changed = await self._hass.async_add_executor_job(
                    lambda: self._charges.ingest(
                        charges, source="octopus_integration", now=now
                    )
                )
                changed |= await self._hass.async_add_executor_job(
                    lambda: self._ledger.ingest(
                        consumption, source="octopus_integration", now=now
                    )
                )
                gas_observations = [
                    row for row in rows if "gas_history_evidence" in row
                ]
                changed |= await self._hass.async_add_executor_job(
                    self._ingest_historical_gas, gas_observations, now
                )
                for evidence in baselines:
                    if evidence["session_id"] in self._completed_ids:
                        changed |= self._retain_baseline(evidence)
                self._history_candidate_rows += len(charges)
                self._history_consumption_rows += len(consumption)
                self._history_baseline_rows += len(baselines)
                self._history_empty_batches += int(not rows)
                self._history_changed |= changed
                self._history_batches += 1
                self._history_status = {
                    "status": (
                        "observed"
                        if (
                            self._history_candidate_rows
                            or self._history_baseline_rows
                            or self._history_consumption_rows
                            or gas_observations
                        )
                        else "no_retained_attributes"
                    ),
                    "candidate_rows": self._history_candidate_rows,
                    "last_batch_candidate_rows": len(charges),
                    "last_batch_consumption_rows": len(consumption),
                    "last_batch_gas_observations": len(gas_observations),
                    "consumption_candidate_rows": self._history_consumption_rows,
                    "baseline_candidate_observations": self._history_baseline_rows,
                    "empty_batches": self._history_empty_batches,
                    "evidence_changed": self._history_changed,
                    "lookback_days": self._history_batches * _HISTORY_BATCH_DAYS,
                    "completed_batches": self._history_batches,
                    "max_batches": _HISTORY_MAX_BATCHES,
                    "supplier_settlement_verified": False,
                }
                # Empty windows can be gaps rather than the end of retained
                # history. Scan the full bounded horizon, never beyond it.
                if self._history_batches >= _HISTORY_MAX_BATCHES:
                    self._history_status["stop_reason"] = "batch_limit"
                    self._history_retry_at = now + _HISTORY_EXHAUSTED_RETRY
            except Exception as err:
                self._history_status = {
                    **self._history_status,
                    "status": "unavailable",
                    "error_type": type(err).__name__,
                    "stop_reason": "query_failed",
                }
                self._history_retry_at = now + _HISTORY_FAILURE_RETRY
                return False
        if not entities:
            self._history_entities = {}
            self._history_coverage = {}
            self._history_retry_at = None
            self._history_status = {"status": "unmapped"}
            return changed
        # Resolve a new meter mapping with a fresh cursor. Existing evidence
        # is retained and duplicate charge rows are idempotent.
        if dict(entities) != self._history_entities:
            self._history_entities = dict(entities)
            self._history_coverage = {}
            self._history_anchor = now
            self._history_batches = 0
            self._history_candidate_rows = 0
            self._history_consumption_rows = 0
            self._history_empty_batches = 0
            self._history_baseline_rows = 0
            self._history_changed = False
            self._history_status = {"status": "not_attempted"}
            self._history_retry_at = None
        # Re-evaluate after current provider and CSV intake. A completed
        # search is not a permanent assertion about future charge coverage.
        if (
            commissioning_date is not None
            and {v for v in entities.values() if not v.startswith("consumption:")}
            == {"electricity_import", "electricity_export"}
            and sum(
                v in {"electricity_import", "electricity_export"}
                for v in entities.values()
            )
            == 2
        ):
            coverage = await self._hass.async_add_executor_job(
                lambda: self._charges.reconciliation(
                    self._ledger, {}, now=now, commissioning_date=commissioning_date
                )
            )
            covered = all(
                item["complete_energy_post_commissioning_days"] > 0
                and item["complete_energy_days_missing_valid_prices"] == 0
                for item in coverage["kinds"].values()
            )

            # Inspect the full bounded recovery horizon after each direction's
            # first complete retained day. Allow three days for publication;
            # do not infer that earlier export readings ought to exist.
            def missing_meter_days():
                last_expected = now.astimezone(_LONDON).date() - timedelta(days=3)
                first_expected = now.astimezone(_LONDON).date() - timedelta(
                    days=_HISTORY_BATCH_DAYS * _HISTORY_MAX_BATCHES
                )
                commissioned = date.fromisoformat(
                    coverage["financial_commissioning_date"]
                )
                gaps = {}
                for kind in ("electricity_import", "electricity_export"):
                    if f"consumption:{kind}" not in entities.values():
                        continue
                    retained = self._ledger.complete_day_totals(kind)
                    if not retained:
                        continue
                    first = max(
                        first_expected,
                        commissioned + timedelta(days=1),
                        date.fromisoformat(min(retained)),
                    )
                    gaps[kind] = [
                        (first + timedelta(days=offset)).isoformat()
                        for offset in range(max(0, (last_expected - first).days + 1))
                        if (first + timedelta(days=offset)).isoformat() not in retained
                    ]
                return gaps

            if coverage["financial_commissioning_date"] is None:
                gaps = {}
            else:
                gaps = await self._hass.async_add_executor_job(missing_meter_days)
            recent_start = (
                now.astimezone(_LONDON).date() - timedelta(days=9)
            ).isoformat()
            self._history_coverage = {
                "missing_meter_days": gaps,
                "recent_missing_meter_days": {
                    kind: [day for day in days if day >= recent_start]
                    for kind, days in gaps.items()
                },
                "coverage_window_days": _HISTORY_BATCH_DAYS * _HISTORY_MAX_BATCHES,
                "publication_allowance_days": 3,
                "unmatched_or_conflicted_intervals": coverage[
                    "unmatched_or_conflicted_intervals"
                ],
                "complete_energy_days": {
                    kind: item["complete_energy_post_commissioning_days"]
                    for kind, item in coverage["kinds"].items()
                },
                "missing_priced_days": {
                    kind: item["complete_energy_days_missing_valid_prices"]
                    for kind, item in coverage["kinds"].items()
                },
            }
            gas_gaps = (
                await self._hass.async_add_executor_job(
                    self._missing_gas_evidence_days, now, commissioning_date
                )
                if "consumption:gas" in entities.values()
                else []
            )
            self._history_coverage["missing_gas_evidence_days"] = gas_gaps
            if covered and not any(gaps.values()) and not gas_gaps:
                self._history_retry_at = None
                self._history_status = {
                    **self._history_status,
                    "status": "complete_retained_price_coverage",
                    "stop_reason": "all_retained_complete_days_priced",
                    "supplier_settlement_verified": False,
                }
                return changed
        if (
            self._history_status.get("stop_reason")
            == "all_retained_complete_days_priced"
        ):
            # A later incomplete price day, conflict or changed scope must
            # allow a new bounded search instead of retaining the old stop.
            self._history_anchor = now
            self._history_batches = 0
            self._history_candidate_rows = 0
            self._history_consumption_rows = 0
            self._history_empty_batches = 0
            self._history_baseline_rows = 0
            self._history_changed = False
            self._history_status = {"status": "not_attempted"}
            self._history_retry_at = None
        if self._history_retry_at is not None and now >= self._history_retry_at:
            if self._history_status.get("stop_reason") == "query_failed":
                # Retry the failed batch at the original cursor after backoff.
                self._history_status.pop("stop_reason", None)
                self._history_status.pop("error_type", None)
            elif self._history_status.get("stop_reason") == "batch_limit":
                # Periodic bounded retry for evidence published late upstream.
                self._history_anchor = now
                self._history_batches = 0
                self._history_candidate_rows = 0
                self._history_consumption_rows = 0
                self._history_empty_batches = 0
                self._history_baseline_rows = 0
                self._history_changed = False
                self._history_status = {"status": "not_attempted"}
            self._history_retry_at = None
        if self._history_batches >= _HISTORY_MAX_BATCHES or self._history_status.get(
            "stop_reason"
        ):
            return changed
        if self._history_anchor is None:
            self._history_anchor = now
        end = self._history_anchor - timedelta(
            days=self._history_batches * _HISTORY_BATCH_DAYS
        )
        start = end - timedelta(days=_HISTORY_BATCH_DAYS)
        self._history_status.update(
            {
                "status": "querying",
                "query_start": start.isoformat(),
                "query_end": end.isoformat(),
                "max_batches": _HISTORY_MAX_BATCHES,
                "supplier_settlement_verified": False,
            }
        )
        self._history_task = self._hass.async_create_background_task(
            self._recover_recorded_charges(dict(entities), start, end),
            "KEMS read-only supplier charge history recovery",
        )
        return changed

    def _observe_baselines(self, now, entities, completed_events):
        changed = False
        observations = []
        import_state = self._hass.states.get(
            entities.saving_session_import_baseline or ""
        )
        export_state = self._hass.states.get(
            entities.saving_session_export_baseline or ""
        )
        event_state = self._hass.states.get(entities.saving_session_events or "")
        if completed_events or event_state is not None:
            import_attrs = (
                import_state.attributes
                if import_state is not None
                and import_state.state not in {"unknown", "unavailable"}
                else {}
            )
            export_attrs = (
                export_state.attributes
                if export_state is not None
                and export_state.state not in {"unknown", "unavailable"}
                else {}
            )
            joined = (
                event_state.attributes.get("joined_events", [])
                if event_state is not None
                and event_state.state not in {"unknown", "unavailable"}
                else []
            )
            if not isinstance(joined, list):
                joined = []
            for item in joined:
                if not isinstance(item, dict):
                    continue
                evidence = capture_joined_baseline(
                    item,
                    import_attrs,
                    export_attrs,
                    now=now,
                    retain_event_identity=True,
                )
                if evidence is not None:
                    changed |= self._retain_baseline(evidence)
                    start = _utc(evidence["session_start"])
                    end = _utc(evidence["session_end"])
                    observations.append(
                        {
                            "session_id": evidence["session_id"],
                            "import": baseline_capture_diagnostic(
                                import_attrs, start, end
                            ),
                            "export": baseline_capture_diagnostic(
                                export_attrs, start, end
                            ),
                        }
                    )
            for result in completed_events:
                event = result.to_dict()
                # Only the exact retained joined event may provide a rate.
                points = None
                for item in joined:
                    if (
                        isinstance(item, dict)
                        and str(item.get("id")) == str(event.get("session_id"))
                        and _utc(item.get("start")) == _utc(event.get("session_start"))
                        and _utc(item.get("end")) == _utc(event.get("session_end"))
                    ):
                        points = item.get("octopoints_per_kwh")
                        break
                evidence = capture_completed_baseline(
                    event,
                    import_attrs,
                    export_attrs,
                    now=now,
                    points_per_kwh=points,
                    allow_partial=True,
                )
                if evidence is None:
                    continue
                key = evidence["session_id"]
                if key not in self._completed_ids:
                    self._completed_ids.add(key)
                    changed = True
                changed |= self._retain_baseline(evidence)
            if len(self._late_events) > 64:
                self._late_events = dict(
                    sorted(
                        self._late_events.items(),
                        key=lambda pair: str(pair[1].get("session_end") or ""),
                    )[-64:]
                )
                self._completed_ids.intersection_update(self._late_events)
                changed = True
        last_nonempty = self._baseline_status.get(
            "last_nonempty_source_observations", []
        )
        if any(
            item[direction]["rows_reported"]
            for item in observations
            for direction in ("import", "export")
        ):
            last_nonempty = observations[-8:]
        self._baseline_status = {
            "last_nonempty_source_observations": last_nonempty,
            "last_scan_at": now.isoformat(),
            "scan_interval_seconds": int(_BASELINE_REFRESH.total_seconds()),
            "joined_event_observations": observations[-8:],
            "supplier_settlement_verified": False,
        }
        return changed

    async def async_observe(
        self,
        now: datetime,
        entities: KEMSEntities,
        completed_events=(),
        *,
        commissioning_date=None,
    ) -> None:
        if self._status.get("status") == "load_failed":
            return
        house_entity = getattr(entities, "house_load_kw", None)
        if house_entity != self._house_history_entity:
            self._house_history_entity = house_entity
            self._house_history = None
            self._house_history_status = {"status": "source_changed"}
            self._reviewed_roi_cache = None
            self._next_at = None
        # Baseline attributes may disappear immediately after an event.
        # Observe them independently of the slower historical intake.
        if self._next_baseline_at is None or now >= self._next_baseline_at:
            self._next_baseline_at = now + _BASELINE_REFRESH
            try:
                self._dirty |= self._observe_baselines(now, entities, completed_events)
                if self._dirty:
                    await self._store.async_save(self._dump())
                    self._dirty = False
            except Exception:
                _LOGGER.exception("KEMS Power Down baseline observation failed")
                self._baseline_status["observation_failed"] = True
        if self._next_at is not None and now < self._next_at:
            return
        self._next_at = now + _REFRESH
        try:
            registry = er.async_get(self._hass)
            mapping = {
                "electricity_import": entities.current_import_rate,
                "electricity_export": entities.current_export_rate,
                "gas": entities.gas_current_rate,
            }
            found = {kind: [] for kind in KINDS}
            cost_index = {}
            for item in registry.entities.values():
                if item.platform != "octopus_energy" or item.disabled_by is not None:
                    continue
                uid = item.unique_id.casefold()
                if uid.endswith("_previous_accumulative_cost"):
                    cost_index.setdefault((item.config_entry_id, uid), []).append(item)
                if uid.startswith("octopus_energy_electricity_") and uid.endswith(
                    "_previous_accumulative_consumption"
                ):
                    kind = (
                        "electricity_export"
                        if uid.endswith("_export_previous_accumulative_consumption")
                        else "electricity_import"
                    )
                elif uid.startswith("octopus_energy_gas_") and uid.endswith(
                    "_previous_accumulative_consumption_kwh"
                ):
                    kind = "gas"
                else:
                    continue
                # Require the same account AND meter prefix as the configured
                # tariff sensor, not just a plausible name in another account.
                mapped = registry.async_get(mapping[kind] or "")
                if (
                    mapped is None
                    or mapped.platform != "octopus_energy"
                    or mapped.config_entry_id != item.config_entry_id
                    or not mapped.unique_id.casefold().endswith("_current_rate")
                ):
                    continue
                expected_uid = (
                    mapped.unique_id.casefold().removesuffix("_current_rate")
                    + "_previous_accumulative_consumption"
                )
                if kind == "gas":
                    expected_uid += "_kwh"
                if uid != expected_uid:
                    continue
                found[kind].append(item.entity_id)
            changed = False
            availability = {}
            charge_availability = {}
            gas_source_shape = None
            history_entities = {}
            await self._async_read_charge_file(now)
            await self._async_read_whole_home_rate_file(now)
            await self._async_read_gas_csv_file(now)
            await self._async_read_supplier_review_file(now)
            await self._async_read_reward_bill_file()
            await self._async_read_gas_bill_file(now)
            await self._async_read_house_history_file(now)
            await self._async_read_physical_calibration(now, entities)
            for kind, candidates in found.items():
                availability[kind] = "ambiguous_or_unmapped"
                if len(candidates) != 1:
                    continue
                history_entities[candidates[0]] = f"consumption:{kind}"
                if kind != "gas":
                    meter = registry.async_get(mapping[kind] or "")
                    expected = (
                        meter.unique_id.casefold().removesuffix("_current_rate")
                        + "_previous_accumulative_cost"
                    )
                    cost_matches = cost_index.get((meter.config_entry_id, expected), [])
                    charge_availability[kind] = "unavailable_or_ambiguous"
                    if len(cost_matches) == 1:
                        history_entities[cost_matches[0].entity_id] = kind
                state = self._hass.states.get(candidates[0])
                if (
                    state is None
                    or state.state in {"unknown", "unavailable"}
                    or state.attributes.get("unit_of_measurement") != "kWh"
                ):
                    availability[kind] = "unavailable"
                    continue
                attrs = state.attributes
                if kind != "gas" and attrs.get("is_export") is not (
                    kind == "electricity_export"
                ):
                    continue
                charges = attrs.get("charges")
                if not isinstance(charges, list):
                    continue
                key = "consumption_kwh" if kind == "gas" else "consumption"
                rows = [
                    {
                        "kind": kind,
                        "start": row.get("start"),
                        "end": row.get("end"),
                        "kwh": row.get(key),
                        "consumption_m3": row.get("consumption_m3"),
                    }
                    for row in charges
                    if isinstance(row, dict)
                ]
                source = (
                    "octopus_estimated_gas"
                    if kind == "gas" and attrs.get("is_estimated") is not False
                    else "octopus_integration"
                )
                changed |= self._ledger.ingest(rows, source=source, now=now)
                availability[kind] = (
                    "quarantined_unverified" if kind == "gas" else "observed"
                )
                if kind == "gas":
                    # Keep observed revisions, not synthetic recalculations.
                    changed |= self._ledger.ingest_gas_conversion(
                        rows,
                        source=source,
                        calorific_value=attrs.get("calorific_value"),
                        now=now,
                    )
                    gas_source_shape = {
                        "reported_unit": state.attributes.get("unit_of_measurement"),
                        "estimated": attrs.get("is_estimated"),
                        "charge_rows": len(charges),
                        "row_fields": sorted(
                            {
                                str(field)
                                for row in charges
                                if isinstance(row, dict)
                                for field in row
                            }
                        ),
                        "used_consumption_field": key,
                        "financially_usable": False,
                        "conversion_setting": gas_calorific_value_diagnostic(attrs),
                    }
                    continue
                if len(cost_matches) != 1:
                    continue
                cost_state = self._hass.states.get(cost_matches[0].entity_id)
                if (
                    cost_state is None
                    or cost_state.state in {"unknown", "unavailable"}
                    or cost_state.attributes.get("unit_of_measurement") != "GBP"
                    or cost_state.attributes.get("is_export")
                    is not (kind == "electricity_export")
                ):
                    continue
                priced = supplier_cost_rows(kind, cost_state.attributes)
                changed |= self._charges.ingest(
                    priced, source="octopus_integration", now=now
                )
                charge_availability[kind] = "estimated_charges_observed"

            # BottlecapDave excludes the timestamped baseline rows from
            # Recorder. Preserve live baseline capture and existing evidence,
            # but do not query those entities for historical reconstruction.
            changed |= await self._consume_recorded_charges(
                now, history_entities, commissioning_date=commissioning_date
            )

            self._dirty |= changed
            if self._dirty:
                await self._store.async_save(self._dump())
                self._dirty = False
                self._status = await self._hass.async_add_executor_job(
                    self._refresh_meter_summary
                )
            self._status["automatic_source_status"] = availability
            self._status["automatic_charge_source_status"] = charge_availability
            self._status["gas_source_shape"] = gas_source_shape
            self._status["last_scan_at"] = now.isoformat()
            self._status.pop("automatic_observation_failed", None)
        except Exception:
            _LOGGER.exception("KEMS supplier interval observation failed")
            self._status["automatic_observation_failed"] = True
