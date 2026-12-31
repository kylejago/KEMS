"""Idempotent, separate supplier interval evidence; never financial dispatch."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from typing import Any
from zoneinfo import ZoneInfo

FORMAT = "kems-supplier-intervals-v1"
KINDS = ("electricity_import", "electricity_export", "gas")
SOURCES = ("octopus_csv", "octopus_integration", "octopus_estimated_gas")
_HALF_HOUR = timedelta(minutes=30)
_LONDON = ZoneInfo("Europe/London")
_MAX_GAS_CONVERSION_ROWS = 8192
# Provider v19.3.0 rounds converted half-hour kWh to three decimal places.
_GAS_ROUNDING_TOLERANCE_KWH = 0.000501


def _utc(value: Any) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return stamp.astimezone(UTC) if stamp.tzinfo is not None else None


def normalise_interval(
    row: Mapping[str, Any], *, source: str, now: datetime
) -> dict[str, Any] | None:
    """Accept only complete, finite, explicitly timestamped half-hour rows."""
    kind = row.get("kind")
    start, end = _utc(row.get("start")), _utc(row.get("end"))
    if (
        kind not in KINDS
        or source not in SOURCES
        or now.tzinfo is None
        or start is None
        or end is None
        or start.minute not in (0, 30)
        or start.second
        or start.microsecond
        or end - start != _HALF_HOUR
        or end > now
        or isinstance(row.get("kwh"), bool)
    ):
        return None
    try:
        energy = float(row.get("kwh"))
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(energy) or energy < 0:
        return None
    result = {
        "kind": kind,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "kwh": energy,
        "source": source,
    }
    if kind == "gas" and source != "octopus_csv":
        volume = row.get("consumption_m3")
        if not isinstance(volume, bool):
            try:
                volume = float(volume)
            except (TypeError, ValueError, OverflowError):
                volume = None
            if volume is not None and isfinite(volume) and volume >= 0:
                result["consumption_m3"] = volume
    return result


class SupplierIntervalLedger:
    """Preserve first-seen observations and quarantine conflicting intervals."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}
        self.conflicts: set[tuple[str, str]] = set()
        self.quarantined_gas: dict[tuple[str, str], dict[str, Any]] = {}
        self.quarantined_gas_conflicts: set[tuple[str, str]] = set()
        self.gas_conversion_rows: dict[tuple[str, float], dict[str, Any]] = {}
        self.gas_conversion_conflicts: set[tuple[str, float]] = set()
        self.gas_daily_reference: dict[str, float] = {}
        self.gas_daily_reference_conflicts: set[str] = set()

    def ingest(self, rows: Iterable[Any], *, source: str, now: datetime) -> bool:
        changed = False
        for raw in rows:
            if not isinstance(raw, Mapping):
                continue
            row = normalise_interval(raw, source=source, now=now)
            if row is None:
                continue
            key = (row["kind"], row["start"])
            # The installed Octopus previous-day gas feed has produced
            # grossly inflated sums. Preserve raw evidence separately; never
            # let it poison the original CSV or infer a conversion factor.
            unverified_gas = row["kind"] == "gas" and source != "octopus_csv"
            target = self.quarantined_gas if unverified_gas else self.rows
            conflicts = (
                self.quarantined_gas_conflicts if unverified_gas else self.conflicts
            )
            previous = target.get(key)
            if previous is None:
                target[key] = row
                changed = True
            else:
                old_volume = previous.get("consumption_m3")
                new_volume = row.get("consumption_m3")
                if abs(previous["kwh"] - row["kwh"]) > 0.000001 or (
                    old_volume is not None
                    and new_volume is not None
                    and abs(old_volume - new_volume) > 0.000001
                ):
                    if key not in conflicts:
                        conflicts.add(key)
                        changed = True
                elif old_volume is None and new_volume is not None:
                    previous["consumption_m3"] = new_volume
                    changed = True
        return changed

    def ingest_gas_conversion(
        self, rows: Iterable[Any], *, source: str, calorific_value: Any, now: datetime
    ) -> bool:
        """Keep observed formula-consistent rows without changing raw evidence."""
        if source not in {"octopus_integration", "octopus_estimated_gas"}:
            return False
        audit = gas_calorific_value_diagnostic({"calorific_value": calorific_value})
        if audit["setting_plausible_for_uk_metric_gas"] is not True:
            return False
        value = audit["provider_calorific_value"]
        changed = False
        for raw in rows:
            if not isinstance(raw, Mapping) or raw.get("kind") != "gas":
                continue
            row = normalise_interval(raw, source=source, now=now)
            if row is None or "consumption_m3" not in row:
                continue
            expected = row["consumption_m3"] * 1.02264 * value / 3.6
            if (
                not isfinite(expected)
                or abs(row["kwh"] - expected) > _GAS_ROUNDING_TOLERANCE_KWH
                or (row["consumption_m3"] == 0 and row["kwh"] != 0)
            ):
                continue
            key = (row["start"], value)
            prior = self.gas_conversion_rows.get(key)
            if prior is None:
                self.gas_conversion_rows[key] = {**row, "calorific_value": value}
                changed = True
            elif (
                abs(prior["kwh"] - row["kwh"]) > 0.000001
                or abs(prior["consumption_m3"] - row["consumption_m3"]) > 0.000001
            ):
                if key not in self.gas_conversion_conflicts:
                    self.gas_conversion_conflicts.add(key)
                    changed = True
        if len(self.gas_conversion_rows) > _MAX_GAS_CONVERSION_ROWS:
            keep = sorted(self.gas_conversion_rows)[-_MAX_GAS_CONVERSION_ROWS:]
            self.gas_conversion_rows = {
                key: self.gas_conversion_rows[key] for key in keep
            }
            self.gas_conversion_conflicts.intersection_update(self.gas_conversion_rows)
        return changed

    def gas_conversion_comparison(self) -> dict[str, Any]:
        """Report observed revisions separately, without settlement authority."""
        usable = [
            (key, row)
            for key, row in sorted(self.gas_conversion_rows.items())
            if key not in self.gas_conversion_conflicts
        ]
        by_day = defaultdict(list)
        nonzero = []
        matched = []
        same_volume_revisions = 0
        different_volume = 0
        for (start, value), row in usable:
            day = datetime.fromisoformat(start).astimezone(_LONDON).date()
            by_day[(day, value)].append(row)
            original = self.quarantined_gas.get(("gas", start))
            csv = self.rows.get(("gas", start))
            if ("gas", start) in self.conflicts:
                csv = None
            original_volume = original.get("consumption_m3") if original else None
            same_volume = (
                abs(original_volume - row["consumption_m3"]) <= 0.000001
                if original_volume is not None
                else None
            )
            if same_volume is True and abs(original["kwh"] - row["kwh"]) > 0.000001:
                same_volume_revisions += 1
            if same_volume is False:
                different_volume += 1
            if csv is not None and (row["kwh"] > 0 or csv["kwh"] > 0):
                matched.append(row["kwh"] - csv["kwh"])
            if row["consumption_m3"] > 0 or row["kwh"] > 0:
                nonzero.append(
                    {
                        **row,
                        "raw_first_seen_kwh": original["kwh"] if original else None,
                        "raw_volume_matches": same_volume,
                        "raw_conflict_retained": ("gas", start)
                        in self.quarantined_gas_conflicts,
                        "csv_kwh": csv["kwh"] if csv else None,
                        "csv_difference_kwh": (
                            round(row["kwh"] - csv["kwh"], 6) if csv else None
                        ),
                    }
                )
        daily = []
        for (day, value), rows in sorted(by_day.items())[-14:]:
            start = datetime.combine(day, datetime.min.time(), _LONDON)
            end = datetime.combine(
                day + timedelta(days=1), datetime.min.time(), _LONDON
            )
            expected = int((end.astimezone(UTC) - start.astimezone(UTC)) / _HALF_HOUR)
            daily.append(
                {
                    "date": day.isoformat(),
                    "calorific_value": value,
                    "observed_intervals": len(rows),
                    "expected_intervals": expected,
                    "complete_observed_day": len(rows) == expected,
                    "observed_kwh": round(sum(row["kwh"] for row in rows), 6),
                    "observed_m3": round(sum(row["consumption_m3"] for row in rows), 6),
                }
            )
        return {
            "scope": "separate_formula_consistent_provider_observations",
            "retained_rows": len(self.gas_conversion_rows),
            "conflicting_rows": len(self.gas_conversion_conflicts),
            "nonconflicting_rows": len(usable),
            "nonzero_rows": len(nonzero),
            "same_volume_changed_kwh_rows": same_volume_revisions,
            "different_raw_volume_rows": different_volume,
            "nonzero_csv_overlap_rows": len(matched),
            "max_absolute_nonzero_csv_difference_kwh": (
                round(max(abs(value) for value in matched), 6) if matched else None
            ),
            "recent_days_by_setting": daily,
            "recent_nonzero_rows": nonzero[-48:],
            "retained_row_limit": _MAX_GAS_CONVERSION_ROWS,
            "conversion_formula_consistency_is_not_supplier_validation": True,
            "supplier_conversion_validated": False,
            "automatic_gas_financially_usable": False,
            "historical_correction_authorised": False,
        }

    def provisional_gas_reconciliation(self, records, *, now):
        """Separate complete-day estimates from supplier settlement."""
        by_setting = defaultdict(list)
        by_day = defaultdict(list)

        def agrees(observed, csv):
            return abs(observed - csv) <= max(0.005, 0.01 * csv)

        for (stamp, setting), row in self.gas_conversion_rows.items():
            if (stamp, setting) in self.gas_conversion_conflicts:
                continue
            key = ("gas", stamp)
            csv = self.rows.get(key)
            if csv is not None and key not in self.conflicts:
                by_setting[setting].append((row["kwh"], csv["kwh"]))
            day = datetime.fromisoformat(stamp).astimezone(_LONDON).date()
            by_day[(day, setting)].append(row)
        # Require genuine nonzero evidence, not a day of matching zeros.
        verified = {
            setting
            for setting, pairs in by_setting.items()
            if sum(a > 0 and b > 0 for a, b in pairs) >= 4
            and all(agrees(a, b) and ((a == 0) == (b == 0)) for a, b in pairs)
        }
        today = now.astimezone(_LONDON).date()
        csv_days = self.complete_day_totals("gas")
        selected = {
            day: {
                "date": day,
                "kwh": kwh,
                "source": "octopus_csv",
                "provisional": False,
            }
            for day, kwh in csv_days.items()
            if day < today.isoformat()
        }
        candidates = defaultdict(list)
        candidate_rejections = defaultdict(set)
        for (day, setting), rows in by_day.items():
            if day >= today or day.isoformat() in selected:
                continue
            if setting not in verified:
                candidate_rejections[day.isoformat()].add(
                    "setting_not_csv_corroborated"
                )
                continue
            start = datetime.combine(day, datetime.min.time(), _LONDON)
            end = datetime.combine(
                day + timedelta(days=1), datetime.min.time(), _LONDON
            )
            expected = int((end.astimezone(UTC) - start.astimezone(UTC)) / _HALF_HOUR)
            if len(rows) != expected:
                candidate_rejections[day.isoformat()].add(
                    "incomplete_half_hour_coverage"
                )
                continue
            values = []
            csv_count = 0
            for row in rows:
                key = ("gas", row["start"])
                csv = self.rows.get(key)
                raw = self.quarantined_gas.get(key)
                if key in self.conflicts or (
                    raw is not None
                    and raw.get("consumption_m3") is not None
                    and abs(raw["consumption_m3"] - row["consumption_m3"]) > 0.000001
                ):
                    candidate_rejections[day.isoformat()].add(
                        "csv_conflict_or_raw_volume_mismatch"
                    )
                    break
                if csv is not None:
                    if not agrees(row["kwh"], csv["kwh"]) or (
                        (row["kwh"] == 0) != (csv["kwh"] == 0)
                    ):
                        candidate_rejections[day.isoformat()].add(
                            "csv_overlap_mismatch"
                        )
                        break
                    values.append(csv["kwh"])
                    csv_count += 1
                else:
                    values.append(row["kwh"])
            if len(values) == expected:
                candidates[day.isoformat()].append(
                    {
                        "date": day.isoformat(),
                        "kwh": round(sum(values), 6),
                        "source": "csv_preferred_formula_consistent_estimate",
                        "provisional": True,
                        "calorific_value": setting,
                        "csv_intervals": csv_count,
                        "estimated_intervals": expected - csv_count,
                    }
                )
        for day, options in candidates.items():
            if len(options) == 1:
                selected[day] = options[0]
            else:
                candidate_rejections[day].add("multiple_corroborated_settings")

        # Same-day observed rates only; no retroactive use of today's tariff.
        rates = defaultdict(set)
        standing = defaultdict(set)
        recent = dict(sorted(selected.items())[-14:])
        provisional_reference_counts: dict[str, int] = defaultdict(int)
        for day, row in selected.items():
            if not row["provisional"]:
                continue
            reference = self.gas_daily_reference.get(day)
            if day in self.gas_daily_reference_conflicts:
                status = "conflicting_reference"
            elif reference is None:
                status = "reference_unavailable"
            elif agrees(row["kwh"], reference) and (
                (row["kwh"] == 0) == (reference == 0)
            ):
                status = "daily_reference_agrees"
            else:
                status = "daily_reference_differs"
            provisional_reference_counts[status] += 1
        for record in records:
            stamp = getattr(record, "timestamp", None)
            if stamp is None or stamp.tzinfo is None:
                continue
            day = stamp.astimezone(_LONDON).date().isoformat()
            if day not in recent:
                continue
            for field, target in (
                ("gas_current_rate", rates),
                ("gas_standing_charge", standing),
            ):
                value = getattr(record, field, None)
                if (
                    isinstance(value, (float, int))
                    and not isinstance(value, bool)
                    and isfinite(value)
                    and value >= 0
                ):
                    target[day].add(round(value, 6))
        for day, row in recent.items():
            reference = self.gas_daily_reference.get(day)
            if day in self.gas_daily_reference_conflicts:
                reference_status = "conflicting_reference"
                reference = None
            elif reference is None:
                reference_status = "reference_unavailable"
            elif agrees(row["kwh"], reference) and (
                (row["kwh"] == 0) == (reference == 0)
            ):
                reference_status = "daily_reference_agrees"
            else:
                reference_status = "daily_reference_differs"
            row["daily_reference_kwh"] = reference
            row["daily_reference_status"] = reference_status
            row["daily_reference_difference_kwh"] = (
                round(row["kwh"] - reference, 6) if reference is not None else None
            )
            rate = next(iter(rates[day])) if len(rates[day]) == 1 else None
            charge = next(iter(standing[day])) if len(standing[day]) == 1 else None
            row["observed_day_rate_pence_per_kwh"] = rate
            row["estimated_usage_cost_pence"] = (
                round(row["kwh"] * rate, 4) if rate is not None else None
            )
            row["estimated_total_cost_pence"] = (
                round(row["kwh"] * rate + charge, 4)
                if rate is not None and charge is not None
                else None
            )
        return {
            "scope": "provisional_gas_complete_days_and_observed_rate_scenarios",
            "csv_corroborated_settings": sorted(verified),
            "minimum_nonzero_overlap": 4,
            "relative_overlap_tolerance": 0.01,
            "absolute_overlap_tolerance_kwh": 0.005,
            "complete_csv_days": len(csv_days),
            "provisional_days": sum(row["provisional"] for row in selected.values()),
            "all_provisional_day_reference_counts": dict(provisional_reference_counts),
            "complete_evidence_day_dates": sorted(selected),
            "recent_days": list(recent.values()),
            "recent_withheld_days": [
                {"date": day, "reasons": sorted(reasons)}
                for day, reasons in sorted(candidate_rejections.items())
                if day not in selected
            ][-14:],
            "daily_reference_is_corroboration_not_supplier_settlement": True,
            "cost_is_observed_rate_scenario_not_billed": True,
            "supplier_settlement_verified": False,
            "roi_or_ledger_write_authorised": False,
        }

    def ingest_gas_daily_reference(self, rows: Iterable[Any], *, now: datetime) -> bool:
        """Retain corroborated daily HA observations, never synthetic intervals."""
        changed = False
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            try:
                day = date.fromisoformat(str(row.get("date")))
                daily = row.get("daily_kwh")
                lifetime = row.get("lifetime_delta_kwh")
                if isinstance(daily, bool) or isinstance(lifetime, bool):
                    continue
                daily, lifetime = float(daily), float(lifetime)
            except (TypeError, ValueError, OverflowError):
                continue
            if (
                day >= now.astimezone(_LONDON).date()
                or not isfinite(daily)
                or not isfinite(lifetime)
                or min(daily, lifetime) < 0
                or abs(daily - lifetime) > 0.0001
            ):
                continue
            key = day.isoformat()
            prior = self.gas_daily_reference.get(key)
            if prior is None:
                self.gas_daily_reference[key] = daily
                changed = True
            elif (
                abs(prior - daily) > 0.0001
                and key not in self.gas_daily_reference_conflicts
            ):
                self.gas_daily_reference_conflicts.add(key)
                changed = True
        return changed

    def dump(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "rows": list(self.rows.values()),
            "conflicts": [list(key) for key in sorted(self.conflicts)],
            "quarantined_gas_rows": list(self.quarantined_gas.values()),
            "quarantined_gas_conflicts": [
                list(key) for key in sorted(self.quarantined_gas_conflicts)
            ],
            "gas_conversion_rows": list(self.gas_conversion_rows.values()),
            "gas_conversion_conflicts": [
                list(key) for key in sorted(self.gas_conversion_conflicts)
            ],
            "gas_daily_reference": [
                {"date": day, "daily_kwh": value, "lifetime_delta_kwh": value}
                for day, value in sorted(self.gas_daily_reference.items())
            ],
            "gas_daily_reference_conflicts": sorted(self.gas_daily_reference_conflicts),
        }

    def restore(self, data: Any, *, now: datetime) -> None:
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            return
        for row in data.get("rows") or []:
            if isinstance(row, dict):
                self.ingest([row], source=row.get("source"), now=now)
        for row in data.get("quarantined_gas_rows") or []:
            if (
                isinstance(row, dict)
                and row.get("kind") == "gas"
                and row.get("source") != "octopus_csv"
            ):
                self.ingest([row], source=row.get("source"), now=now)
        for row in data.get("gas_conversion_rows") or []:
            if isinstance(row, dict):
                self.ingest_gas_conversion(
                    [row],
                    source=row.get("source"),
                    calorific_value=row.get("calorific_value"),
                    now=now,
                )
        for item in data.get("gas_conversion_conflicts") or []:
            if (
                isinstance(item, list)
                and len(item) == 2
                and isinstance(item[0], str)
                and type(item[1]) in (int, float)
                and tuple(item) in self.gas_conversion_rows
            ):
                self.gas_conversion_conflicts.add(tuple(item))
        self.ingest_gas_daily_reference(data.get("gas_daily_reference") or [], now=now)
        for day in data.get("gas_daily_reference_conflicts") or []:
            if isinstance(day, str) and day in self.gas_daily_reference:
                self.gas_daily_reference_conflicts.add(day)
        for item in data.get("quarantined_gas_conflicts") or []:
            if (
                isinstance(item, list)
                and len(item) == 2
                and all(isinstance(x, str) for x in item)
            ):
                key = tuple(item)
                if key in self.quarantined_gas:
                    self.quarantined_gas_conflicts.add(key)
        for item in data.get("conflicts") or []:
            if (
                isinstance(item, list)
                and len(item) == 2
                and all(isinstance(x, str) for x in item)
            ):
                key = tuple(item)
                if key in self.rows:
                    self.conflicts.add(key)
                elif key in self.quarantined_gas:
                    self.quarantined_gas_conflicts.add(key)

    def complete_day_totals(self, kind: str) -> dict[str, float]:
        """All complete local days; quarantined observations never count."""
        by_day: dict[date, list[float]] = defaultdict(list)
        for key, row in self.rows.items():
            if key[0] == kind and key not in self.conflicts:
                day = datetime.fromisoformat(row["start"]).astimezone(_LONDON).date()
                by_day[day].append(row["kwh"])
        result = {}
        for day, values in sorted(by_day.items()):
            start = datetime.combine(day, datetime.min.time(), _LONDON).astimezone(UTC)
            end = datetime.combine(
                day + timedelta(days=1), datetime.min.time(), _LONDON
            ).astimezone(UTC)
            if len(values) == int((end - start) / _HALF_HOUR):
                result[day.isoformat()] = round(sum(values), 6)
        return result

    def electricity_reconciliation(
        self, daily_records: Mapping[str, Any], *, now: datetime
    ) -> dict[str, Any]:
        """Compare complete supplier days with recorded totals; never write them."""
        result = {}
        today = now.astimezone(_LONDON).date().isoformat()
        for kind, field in (
            ("electricity_import", "grid_import_kwh"),
            ("electricity_export", "grid_export_kwh"),
        ):
            comparisons = []
            for day, supplier in self.complete_day_totals(kind).items():
                if day >= today:
                    continue
                values = daily_records.get(day)
                recorded = values.get(field) if isinstance(values, Mapping) else None
                if (
                    isinstance(recorded, bool)
                    or not isinstance(recorded, (int, float))
                    or not isfinite(recorded)
                    or recorded < 0
                ):
                    recorded = None
                comparisons.append(
                    {
                        "date": day,
                        "supplier_kwh": supplier,
                        "recorded_kwh": recorded,
                        "supplier_minus_recorded_kwh": (
                            round(supplier - recorded, 6)
                            if recorded is not None
                            else None
                        ),
                    }
                )
            matched = [
                row
                for row in comparisons
                if row["supplier_minus_recorded_kwh"] is not None
            ]
            result[kind] = {
                "complete_supplier_days": len(comparisons),
                "comparable_recorded_days": len(matched),
                "missing_recorded_days": len(comparisons) - len(matched),
                "net_difference_kwh": (
                    round(sum(row["supplier_minus_recorded_kwh"] for row in matched), 6)
                    if matched
                    else None
                ),
                "recent_days": comparisons[-14:],
            }
        return {
            "scope": "read_only_supplier_vs_recorded_daily_energy",
            "kinds": result,
            "cost_or_roi_adjustment_authorised": False,
            "interval_gap_assignment_authorised": False,
        }

    def gas_quarantine_comparison(self) -> dict[str, Any]:
        """Compare only exact overlapping, non-conflicting gas intervals."""
        by_day = defaultdict(list)
        for key, raw in self.quarantined_gas.items():
            csv = self.rows.get(key)
            if (
                csv is None
                or key in self.conflicts
                or key in self.quarantined_gas_conflicts
            ):
                continue
            day = datetime.fromisoformat(key[1]).astimezone(_LONDON).date()
            by_day[day].append((raw["kwh"], csv["kwh"]))
        recent = []
        for day, pairs in sorted(by_day.items())[-14:]:
            automatic = sum(pair[0] for pair in pairs)
            reference = sum(pair[1] for pair in pairs)
            recent.append(
                {
                    "date": day.isoformat(),
                    "matched_intervals": len(pairs),
                    "nonzero_matched_intervals": sum(
                        left > 0 or right > 0 for left, right in pairs
                    ),
                    "automatic_kwh": round(automatic, 6),
                    "csv_kwh": round(reference, 6),
                    "difference_kwh": round(automatic - reference, 6),
                }
            )
        raw_by_day = defaultdict(list)
        for key, row in self.quarantined_gas.items():
            day = datetime.fromisoformat(key[1]).astimezone(_LONDON).date()
            raw_by_day[day.isoformat()].append((key, row["kwh"]))
        csv_days = self.complete_day_totals("gas")
        daily = []
        for day, pairs in sorted(raw_by_day.items())[-14:]:
            raw_total = round(sum(value for _, value in pairs), 6)
            conflicts = sum(key in self.quarantined_gas_conflicts for key, _ in pairs)
            reference = (
                self.gas_daily_reference.get(day)
                if day not in self.gas_daily_reference_conflicts
                else None
            )
            daily.append(
                {
                    "date": day,
                    "raw_intervals": len(pairs),
                    "raw_conflicts": conflicts,
                    "raw_first_seen_kwh": raw_total,
                    "complete_csv_day_kwh": csv_days.get(day),
                    "corroborated_daily_reference_kwh": reference,
                }
            )
        paired = []
        for key, row in sorted(self.quarantined_gas.items()):
            volume = row.get("consumption_m3")
            if volume is None or (volume == 0 and row["kwh"] == 0):
                continue
            csv = self.rows.get(key)
            paired.append(
                {
                    "start": row["start"],
                    "end": row["end"],
                    "automatic_kwh": row["kwh"],
                    "automatic_m3": volume,
                    "observed_kwh_per_m3": (
                        round(row["kwh"] / volume, 6) if volume > 0 else None
                    ),
                    "csv_kwh": (
                        csv["kwh"]
                        if csv is not None and key not in self.conflicts
                        else None
                    ),
                    "automatic_conflict": key in self.quarantined_gas_conflicts,
                }
            )
        return {
            "paired_nonzero_observations": len(paired),
            "recent_paired_nonzero_observations": paired[-48:],
            "conversion_validated": False,
            "recent_raw_days": daily,
            "matched_nonconflicting_intervals": sum(
                len(pairs) for pairs in by_day.values()
            ),
            "recent_overlap_days": recent,
            "automatic_gas_financially_usable": False,
        }

    def summary(self, *, complete_totals=None) -> dict[str, Any]:
        """Count missing half-hours without inventing zero usage or full days."""
        kinds = {}
        for kind in KINDS:
            rows = [row for key, row in self.rows.items() if key[0] == kind]
            usable = [row for row in rows if (kind, row["start"]) not in self.conflicts]
            starts = sorted(datetime.fromisoformat(row["start"]) for row in rows)
            by_day: dict[Any, list[dict[str, Any]]] = defaultdict(list)
            for row in usable:
                day = datetime.fromisoformat(row["start"]).astimezone(_LONDON).date()
                by_day[day].append(row)
            complete_days = 0
            daily_totals = {}
            for day, day_rows in sorted(by_day.items()):
                start = datetime.combine(day, datetime.min.time(), _LONDON)
                end = datetime.combine(
                    day + timedelta(days=1), datetime.min.time(), _LONDON
                )
                expected = int(
                    (end.astimezone(UTC) - start.astimezone(UTC)) / _HALF_HOUR
                )
                if len(day_rows) == expected:
                    complete_days += 1
                    daily_totals[day.isoformat()] = round(
                        sum(row["kwh"] for row in day_rows), 6
                    )
            if complete_totals is not None:
                complete_totals[kind] = daily_totals
            expected_internal = (
                int((starts[-1] - starts[0]) / _HALF_HOUR) + 1 if starts else 0
            )
            kinds[kind] = {
                "retained_intervals": len(rows),
                "usable_intervals": len(usable),
                "conflicting_intervals": len(rows) - len(usable),
                "missing_or_conflicting_within_retained_span": (
                    expected_internal - len(usable)
                ),
                "complete_local_days": complete_days,
                "recent_complete_day_totals_kwh": dict(list(daily_totals.items())[-7:]),
                "first_start": starts[0].isoformat() if starts else None,
                "last_end": ((starts[-1] + _HALF_HOUR).isoformat() if starts else None),
                "source_counts": dict(Counter(row["source"] for row in usable)),
            }
        return {
            "scope": "separate_supplier_reported_half_hour_observations",
            "kinds": kinds,
            "gas_quarantine": {
                "status": "automatic_gas_unverified",
                "overlap_comparison": self.gas_quarantine_comparison(),
                "corrected_observation_comparison": self.gas_conversion_comparison(),
                "retained_raw_intervals": len(self.quarantined_gas),
                "conflicting_raw_intervals": len(self.quarantined_gas_conflicts),
                "recent_daily_reference_kwh": {
                    day: value
                    for day, value in sorted(self.gas_daily_reference.items())[-14:]
                    if day not in self.gas_daily_reference_conflicts
                },
                "daily_reference_conflicts": len(self.gas_daily_reference_conflicts),
                "daily_reference_is_not_supplier_settlement": True,
                "automatic_gas_financially_usable": False,
                "reference_converted_to_half_hours": False,
            },
            "missing_intervals_zero_filled": False,
            "existing_financial_ledger_modified": False,
            "hardware_write_authorised": False,
        }


def gas_calorific_value_diagnostic(attributes):
    """Expose the upstream setting and implied conversion, never correct data."""
    value = attributes.get("calorific_value")
    try:
        value = float(value) if not isinstance(value, bool) else None
    except (TypeError, ValueError, OverflowError):
        value = None
    if value is not None and (not isfinite(value) or value <= 0):
        value = None
    ratio = value * 1.02264 / 3.6 if value is not None else None
    if ratio is not None and not isfinite(ratio):
        ratio = None
    return {
        "provider_calorific_value": value,
        "expected_kwh_per_m3_from_setting": (
            round(ratio, 6) if ratio is not None else None
        ),
        "setting_plausible_for_uk_metric_gas": (
            35.0 <= value <= 45.0 if value is not None else None
        ),
        "provider_default_calorific_value": 40.0,
        "conversion_validated": False,
        "automatic_correction_authorised": False,
    }
