"""Reversible supplier-evidenced whole-home tariff corrections.

Keep the original daily ledger and ordinary tariff entitlement separate
from the incremental system value. Do not treat estimated charges as settlement.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from .supplier_charges import _finite
from .supplier_intervals import _HALF_HOUR, _LONDON, _utc, normalise_interval

FORMAT = "kems-whole-home-rates-v1"


def _slot(at):
    return datetime.fromtimestamp(int(at.timestamp() // 1800) * 1800, UTC)


class WholeHomeRateEvidence:
    def __init__(self):
        self.rows = {}
        self.conflicts = set()

    def ingest(self, payload, *, now):
        if not isinstance(payload, dict) or payload.get("format") != FORMAT:
            return False
        rows = payload.get("rows")
        if not isinstance(rows, list) or len(rows) > 20000:
            return False
        changed = False
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            h, e, hr, er, hc, ec = (
                _finite(raw.get(key))
                for key in (
                    "home_kwh",
                    "ev_kwh",
                    "home_rate_pence",
                    "ev_rate_pence",
                    "home_charge_pence",
                    "ev_charge_pence",
                )
            )
            if (
                None in (h, e, hr, er, hc, ec)
                or min(h, e, hr, er, hc, ec) < 0
                or e <= 0
                or abs(hr - er) > 0.000001
                or abs(h * hr - hc) > 0.011
                or abs(e * er - ec) > 0.011
            ):
                continue
            interval = normalise_interval(
                {
                    "kind": "electricity_import",
                    "start": raw.get("start"),
                    "end": raw.get("end"),
                    "kwh": h + e,
                },
                source="octopus_csv",
                now=now,
            )
            if interval is None:
                continue
            key = interval["start"]
            row = {
                "start": key,
                "end": interval["end"],
                "home_kwh": h,
                "ev_kwh": e,
                "home_rate_pence": hr,
                "ev_rate_pence": er,
                "home_charge_pence": hc,
                "ev_charge_pence": ec,
            }
            if key not in self.rows:
                self.rows[key] = row
                changed = True
            elif self.rows[key] != row and key not in self.conflicts:
                self.conflicts.add(key)
                changed = True
        return changed

    def dump(self):
        return {
            "format": FORMAT,
            "rows": list(self.rows.values()),
            "conflicts": sorted(self.conflicts),
        }

    def restore(self, payload, *, now):
        self.ingest(payload, now=now)
        if isinstance(payload, dict):
            self.conflicts.update(
                key
                for key in payload.get("conflicts", [])
                if isinstance(key, str) and key in self.rows
            )


def review_whole_home_tariffs(
    reference,
    charges,
    energy,
    daily,
    history,
    *,
    now,
    commissioning_date,
    revised_csv_rows=(),
    recovered_house=None,
):
    """Apply the same proven rate to native metered import and no-system load.

    A local four-rate CSV reference has explicit household and EV rates. For
    automatic recovery accept an independently matched whole-meter supplier
    charge at the exact retained cheap rate only. Neither a planned dispatch
    nor EV activity alone reprices history.
    """
    candidates = {}
    conflicts = set(reference.conflicts)
    for key, row in reference.rows.items():
        physical = energy.rows.get(("electricity_import", key))
        if (
            key not in conflicts
            and physical is not None
            and ("electricity_import", key) not in energy.conflicts
            and physical["end"] == row["end"]
            and abs(physical["kwh"] - row["home_kwh"] - row["ev_kwh"]) <= 0.001001
        ):
            candidates[key] = (row["home_rate_pence"], "explicit_supplier_split_rates")

    # Existing supplier observations are often nominal gross prices. Only
    # accept a genuinely cheap whole-meter charge, matched to physical kWh
    # and to the historic configured cheap rate for that exact half-hour.
    automatic = defaultdict(list)
    for key, row in charges.rows.items():
        if key[0] == "electricity_import":
            automatic[key[1]].append((key, row))
    possible = defaultdict(set)
    revised_rates = defaultdict(set)
    for row in history:
        at = _utc(row.timestamp)
        evidence = getattr(row, "intelligent_slot_evidence", {}) or {}
        if (
            at is None
            or getattr(row, "ev_charging", None) is not True
            or getattr(row, "saving_session_active", False)
            or (
                getattr(row, "off_peak", None) is not False
                and evidence.get("whole_home_extra_slot") is not True
            )
        ):
            continue
        rate = _finite(evidence.get("effective_fallback_offpeak_rate_pence"))
        day_rate = _finite(evidence.get("effective_fallback_day_rate_pence"))
        if rate is not None and day_rate is not None and 0 <= rate < day_rate:
            key = _slot(at).isoformat()
            possible[key].add(rate)
            ev_kw = _finite(getattr(row, "ev_power_kw", None))
            if (
                ev_kw is not None
                and ev_kw > 0.15
                and not {"ev_power_kw", "ev_status"}
                & set(getattr(row, "stale_fields", ()))
                and "current_import_rate" not in getattr(row, "tariff_stale_fields", ())
            ):
                revised_rates[key].add((rate, day_rate))

    # Revised supplier downloads can explicitly price the entire meter at
    # the retained cheap rate while earlier integration estimates still use
    # the nominal rate. Require exact meter agreement, a single historical
    # rate pair, active EV evidence, and compatible prior gross/cheap rows.
    # This is reporting only; no physical or tariff authority is created.
    for raw in revised_csv_rows:
        if not isinstance(raw, dict):
            continue
        interval = normalise_interval(raw, source="octopus_csv", now=now)
        cost = _finite(raw.get("charge_pence"))
        if interval is None or interval["kind"] != "electricity_import":
            continue
        key = interval["start"]
        if key in candidates or key in conflicts or len(revised_rates[key]) != 1:
            continue
        cheap, peak = next(iter(revised_rates[key]))
        physical = energy.rows.get(("electricity_import", key))
        kwh = interval["kwh"]
        rows = automatic.get(key, [])
        if (
            cost is not None
            and kwh > 0
            and abs(cost - kwh * cheap) <= 0.011
            and physical is not None
            and ("electricity_import", key) not in energy.conflicts
            and physical["end"] == interval["end"]
            and abs(physical["kwh"] - kwh) <= 0.000001
            and rows
            and all(
                k not in charges.conflicts
                and row["end"] == physical["end"]
                and abs(row["kwh"] - kwh) <= 0.000001
                and min(
                    abs(row["charge_pence"] - kwh * cheap),
                    abs(row["charge_pence"] - kwh * peak),
                )
                <= 0.011
                for k, row in rows
            )
            and any(abs(row["charge_pence"] - kwh * peak) <= 0.011 for _, row in rows)
        ):
            candidates[key] = (cheap, "reviewed_csv_whole_meter_cheap_rate")
    for key, rates in possible.items():
        if key in candidates or key in conflicts or len(rates) != 1:
            continue
        rate = next(iter(rates))
        physical = energy.rows.get(("electricity_import", key))
        rows = automatic.get(key, [])
        if (
            physical is not None
            and ("electricity_import", key) not in energy.conflicts
            and physical["kwh"] > 0
            and rows
            and all(
                k not in charges.conflicts
                and row["end"] == physical["end"]
                and abs(row["kwh"] - physical["kwh"]) <= 0.000001
                and abs(row["charge_pence"] - physical["kwh"] * rate) <= 0.011
                for k, row in rows
            )
        ):
            candidates[key] = (rate, "supplier_meter_charge_matched_cheap_rate")

    wanted = defaultdict(set)
    for key in candidates:
        at = _utc(key)
        day = at.astimezone(_LONDON).date()
        if (
            commissioning_date is not None
            and commissioning_date < day < now.astimezone(_LONDON).date()
        ):
            wanted[day.isoformat()].add(key)

    gross = defaultdict(float)
    baseline = defaultdict(float)
    import_delta = defaultdict(float)
    baseline_delta = defaultdict(float)
    slot_seconds = defaultdict(float)
    invalid = set()
    corrected = defaultdict(set)
    unbounded_slots = set()
    ordered = sorted(history, key=lambda row: row.timestamp)
    for left, right in zip(ordered, ordered[1:], strict=False):
        a, b = _utc(left.timestamp), _utc(right.timestamp)
        if a is None or b is None or b <= a:
            continue
        day = a.astimezone(_LONDON).date().isoformat()
        if day not in wanted:
            continue
        rate = _finite(getattr(left, "current_import_rate", None))
        grid = _finite(getattr(left, "grid_import_kw", None))
        house = _finite(getattr(left, "house_load_kw", None))
        stale = getattr(left, "stale_fields", ())
        if (
            None in (rate, grid, house)
            or min(rate, grid, house) < 0
            or "current_import_rate" in getattr(left, "tariff_stale_fields", ())
            or {"grid_import_kw", "house_load_kw"} & set(stale)
        ):
            invalid.add(day)
            continue
        end = min(b, a + _HALF_HOUR)
        hours = (end - a).total_seconds() / 3600
        gross[day] += grid * rate * hours
        baseline[day] += house * rate * hours
        cursor = a
        while cursor < end:
            slot = _slot(cursor)
            stop = min(end, slot + _HALF_HOUR)
            key = slot.isoformat()
            if key in wanted[day]:
                seconds = (stop - cursor).total_seconds()
                slot_seconds[key] += seconds
                # Never use a long outage interpolation as evidence for a
                # tariff change, even if the original ledger used it.
                if (b - a).total_seconds() > 360:
                    unbounded_slots.add(key)
                new_rate = candidates[key][0]
                if new_rate > rate + 0.01:
                    invalid.add(day)
                elif new_rate < rate - 0.000001:
                    import_delta[day] += (new_rate - rate) * grid * seconds / 3600
                    baseline_delta[day] += (new_rate - rate) * house * seconds / 3600
                corrected[day].add(key)
            cursor = stop

    applied = {}
    withheld = {}
    day_evidence = {}
    for day, slots in wanted.items():
        native = daily.get(day, {})
        imported = _finite(native.get("import_cost_pence"))
        avoided = _finite(native.get("actual_avoided_import_value_pence"))
        exported = _finite(native.get("export_income_pence"))
        value = _finite(native.get("actual_system_value_pence"))
        reasons = []
        incomplete_slots = sorted(
            key for key in slots if abs(slot_seconds[key] - 1800) > 0.001
        )
        long_gap_slots = sorted(slots & unbounded_slots)
        # __data_complete is the simulation coverage flag, not a physical
        # meter completion flag. Correct the retained native financial
        # observations only if both sides replay exactly and each affected
        # half-hour is bounded. Never fill missing energy or mark a day complete.
        if None in (imported, avoided, exported, value):
            reasons.append("native_financial_fields_missing")
        else:
            if abs(value - avoided - exported) > 0.025:
                reasons.append("native_system_value_identity_mismatch")
            if abs(gross[day] - imported) > 0.05:
                reasons.append("native_import_replay_mismatch")
            if abs(baseline[day] - imported - avoided) > 0.05:
                reasons.append("native_no_system_replay_mismatch")
            if imported + import_delta[day] < -0.001:
                reasons.append("negative_corrected_import")
        if day in invalid:
            reasons.append("invalid_or_stale_native_observation")
        if (_finite(native.get("happy_hour_estimated_credit_pence")) or 0) > 0:
            reasons.append("happy_hour_overlap_unresolved")
        if incomplete_slots:
            reasons.append("affected_half_hour_coverage_incomplete")
        if long_gap_slots:
            reasons.append("affected_half_hour_observation_gap")
        day_evidence[day] = {
            "simulation_coverage_complete": (
                _finite(native.get("__data_complete")) == 1.0
            ),
            "native_import_pence": imported,
            "replayed_import_pence": round(gross[day], 6),
            "native_baseline_pence": (
                round(imported + avoided, 6)
                if imported is not None and avoided is not None
                else None
            ),
            "replayed_baseline_pence": round(baseline[day], 6),
            "candidate_slots": len(slots),
            "incomplete_slots": incomplete_slots,
            "long_gap_slots": long_gap_slots,
            "reasons": reasons,
        }
        if reasons:
            withheld[day] = reasons[0]
            continue
        applied[day] = {
            "original_import_pence": imported,
            "corrected_import_pence": round(imported + import_delta[day], 6),
            "baseline_delta_pence": round(baseline_delta[day], 6),
            "slots": sorted(corrected[day]),
        }
    supplier_bill = review_supplier_bill_days(
        reference,
        automatic,
        energy,
        daily,
        ordered,
        wanted,
        candidates,
        charge_conflicts=charges.conflicts,
        recovered_house=recovered_house,
    )
    for day, row in supplier_bill["baseline_rebuilt"].items():
        applied[day] = row
        withheld.pop(day, None)
    return {
        "applied": applied,
        "withheld": withheld,
        "supplier_bill": supplier_bill,
        "day_evidence": day_evidence,
        "native_day_completeness_modified": False,
        "explicit_reference_slots": len(reference.rows),
        "conflicting_reference_slots": len(reference.conflicts),
        "supplier_evidenced_slots": len(candidates),
        "revised_csv_qualified_slots": sorted(
            key
            for key, (_, basis) in candidates.items()
            if basis == "reviewed_csv_whole_meter_cheap_rate"
        ),
        "supplier_settlement_verified": False,
    }


def review_supplier_bill_days(
    reference,
    automatic,
    energy,
    daily,
    ordered,
    wanted,
    candidates,
    *,
    charge_conflicts,
    recovered_house=None,
):
    """Use the complete supplier meter day, independently of native replay.

    An explicit four-rate reference supersedes nominal integration cost for
    its exact half-hour, not an incompatible meter reading or another explicit
    reference. Other half-hours need matching nonconflicting supplier charges.
    No reward-bearing day is repriced by this path until attribution is known.
    The baseline is a separate complete, bounded demand replay.
    """
    bill = {}
    withheld = {}
    baseline_rebuilt = {}
    baseline_withheld = {}
    rates_by_day = {}
    charges_by_day = {}
    for day, slots in wanted.items():
        native = daily.get(day, {})
        original = _finite(native.get("import_cost_pence"))
        if original is None or original < 0:
            withheld[day] = "native_import_missing"
            continue
        if (_finite(native.get("happy_hour_estimated_credit_pence")) or 0) > 0:
            withheld[day] = "happy_hour_attribution_required"
            continue
        local_day = date.fromisoformat(day)
        cursor = datetime.combine(local_day, datetime.min.time(), _LONDON).astimezone(
            UTC
        )
        end = datetime.combine(
            local_day + timedelta(days=1), datetime.min.time(), _LONDON
        ).astimezone(UTC)
        total = 0.0
        slot_rates = {}
        slot_charges = {}
        reason = None
        while cursor < end:
            key = cursor.isoformat()
            physical_key = ("electricity_import", key)
            physical = energy.rows.get(physical_key)
            if (
                physical is None
                or physical_key in energy.conflicts
                or key in reference.conflicts
                or (key in reference.rows and key not in candidates)
            ):
                reason = "missing_or_conflicting_meter_or_reference"
                break
            kwh = physical["kwh"]
            if key in slots:
                rate = candidates[key][0]
                cost = kwh * rate
                if candidates[key][1] != "reviewed_csv_whole_meter_cheap_rate" and any(
                    charge_key[2] == "octopus_csv"
                    and (
                        charge_key in charge_conflicts
                        or row["end"] != physical["end"]
                        or abs(row["kwh"] - kwh) > 0.000001
                        or abs(row["charge_pence"] - cost) > 0.011
                    )
                    for charge_key, row in automatic.get(key, [])
                ):
                    reason = "explicit_supplier_charge_disagrees"
                    break
            else:
                rows = automatic.get(key, [])
                if not rows or any(
                    charge_key in charge_conflicts
                    or row["end"] != physical["end"]
                    or abs(row["kwh"] - kwh) > 0.000001
                    or row["charge_pence"] < 0
                    for charge_key, row in rows
                ):
                    reason = "missing_or_mismatched_supplier_charge"
                    break
                values = [row["charge_pence"] for _, row in rows]
                if max(values) - min(values) > 0.011:
                    reason = "supplier_charge_sources_disagree"
                    break
                selected = next(
                    (row for _, row in rows if row["source"] == "octopus_csv"),
                    rows[0][1],
                )
                cost = selected["charge_pence"]
                rate = cost / kwh if kwh > 0 else None
            total += cost
            slot_rates[key] = rate
            slot_charges[key] = (kwh, cost)
            cursor += _HALF_HOUR
        if reason is not None:
            withheld[day] = reason
            continue
        bill[day] = {
            "original_import_pence": original,
            "corrected_import_pence": round(total, 6),
            "slots": sorted(slots),
            "priced_half_hours": len(slot_rates),
            "basis": "complete_supplier_meter_day_with_explicit_tariff_overrides",
        }
        rates_by_day[day] = slot_rates
        charges_by_day[day] = slot_charges

    # A counterfactual must not borrow the actual grid import when home demand
    # is unavailable. Require every second of the local day to have bounded
    # fresh demand evidence, including known EV membership when charging.
    seconds = defaultdict(float)
    costs = defaultdict(float)
    slot_seconds = defaultdict(float)
    rejected = defaultdict(set)
    recovered_seconds = defaultdict(float)
    external_bracketed_seconds = defaultdict(float)
    external_blocked_seconds = defaultdict(lambda: defaultdict(float))
    rounding_slots = defaultdict(set)
    rejected_reasons = defaultdict(lambda: defaultdict(float))
    rejected_union_seconds = defaultdict(float)
    reason_combinations = defaultdict(lambda: defaultdict(float))
    tariff_disagreement_slots = defaultdict(dict)
    external_long_gap_seconds = defaultdict(float)
    bad = set()
    # No eligible supplier day means no independent baseline replay is needed.
    replay = ordered if rates_by_day else []
    # Only bridge missing native tariff readings inside a single UTC
    # half-hour. Require fresh agreement on both sides and independent cost.
    proofs = {}
    recovered_tariff = defaultdict(set)
    for sample in replay:
        at = _utc(sample.timestamp)
        if at is None or at.astimezone(_LONDON).date().isoformat() not in rates_by_day:
            continue
        key = _slot(at).isoformat()
        price = _finite(sample.current_import_rate)
        if price is None or "current_import_rate" in sample.tariff_stale_fields:
            continue
        first, last, prices = proofs.setdefault(key, (at, at, set()))
        prices.add(price)
        proofs[key] = (first, at, prices)
    for left, right in zip(replay, replay[1:], strict=False):
        a, b = _utc(left.timestamp), _utc(right.timestamp)
        if a is None or b is None or b <= a:
            continue
        cursor = a
        # Never traverse an arbitrarily long historical gap.
        end = min(b, a + _HALF_HOUR)
        while cursor < end:
            slot = _slot(cursor)
            stop = min(end, slot + _HALF_HOUR)
            key = slot.isoformat()
            day = slot.astimezone(_LONDON).date().isoformat()
            if day in rates_by_day:
                stale = set(left.stale_fields)
                house = _finite(left.house_load_kw)
                ev = _finite(left.ev_power_kw)
                rate = rates_by_day[day][key]
                native_rate = _finite(left.current_import_rate)
                duration = (stop - cursor).total_seconds()
                house_missing = house is None or house < 0 or "house_load_kw" in stale
                recovered_kwh = None
                external_kwh = None
                if (
                    recovered_house is not None
                    and (house_missing or (b - a).total_seconds() > 360)
                    and duration <= 360
                ):
                    external_kwh = recovered_house.energy(cursor, stop)
                    if external_kwh is not None:
                        external_bracketed_seconds[day] += duration
                if (
                    recovered_house is not None
                    and (b - a).total_seconds() > 360
                    and recovered_house.overlaps(cursor, stop)
                ):
                    # Measure independently bracketed subintervals for the
                    # investigation only; native EV and tariff proof is absent.
                    probe = cursor
                    while probe < stop:
                        probe_end = min(stop, probe + timedelta(seconds=60))
                        if recovered_house.energy(probe, probe_end) is not None:
                            external_long_gap_seconds[day] += (
                                probe_end - probe
                            ).total_seconds()
                        probe = probe_end
                if (
                    house_missing
                    and external_kwh is not None
                    and not {"ev_status", "ev_power_kw"} & stale
                    and ev is not None
                    and ev >= 0
                    and (left.ev_charging is True or ev <= 0.15)
                    and (b - a).total_seconds() <= 360
                ):
                    recovered_kwh = external_kwh
                reasons = []
                if (b - a).total_seconds() > 360:
                    reasons.append("native_observation_gap")
                if house_missing and recovered_kwh is None:
                    reasons.append("house_demand_unavailable")
                if left.ev_charging is None or (
                    left.ev_charging is True
                    and (
                        ev is None
                        or ev < 0
                        or "ev_power_kw" in stale
                        or left.ev_load_in_house_load is None
                    )
                ):
                    reasons.append("ev_demand_or_membership_unverified")
                tariff_valid = (
                    native_rate is not None
                    and native_rate >= 0
                    and "current_import_rate" not in left.tariff_stale_fields
                )
                if (
                    not tariff_valid
                    and key in proofs
                    and key not in wanted[day]
                    and rate is not None
                    and a >= slot
                ):
                    first, last, prices = proofs[key]
                    kwh, charge = charges_by_day[day][key]
                    if (
                        first < a < last
                        and stop <= last
                        and len(prices) == 1
                        and kwh > 0
                    ):
                        price = next(iter(prices))
                        if (
                            price >= 0
                            and abs(charge - price * kwh) <= 0.011
                            and (native_rate is None or native_rate == price)
                        ):
                            native_rate = price
                            tariff_valid = True
                            recovered_tariff[day].add(key)
                applied_rate = native_rate if rate is None else rate
                if not tariff_valid:
                    reasons.append("native_tariff_unverified")
                elif key not in wanted[day] and rate is not None:
                    # A rounded supplier charge divided by very small kWh can
                    # imply a very different rate. Compare money, not a noisy
                    # quotient; retain the independently recorded native rate
                    # when the exact interval's charge corroborates it.
                    kwh, charge = charges_by_day[day][key]
                    if abs(charge - kwh * native_rate) <= 0.011:
                        applied_rate = native_rate
                        if abs(rate - native_rate) > 0.1 and not reasons:
                            rounding_slots[day].add(key)
                    elif abs(rate - native_rate) > 0.1:
                        reasons.append("supplier_native_tariff_disagrees")
                        detail = tariff_disagreement_slots[day].setdefault(
                            key,
                            {
                                "supplier_meter_kwh": kwh,
                                "supplier_charge_pence": charge,
                                "native_rates_pence": set(),
                                "observed_regular_offpeak_states": set(),
                                "observed_extra_slot_states": set(),
                                "rejected_seconds": 0.0,
                            },
                        )
                        detail["native_rates_pence"].add(native_rate)
                        detail["observed_regular_offpeak_states"].add(
                            str(left.off_peak)
                        )
                        detail["observed_extra_slot_states"].add(
                            str(
                                (left.intelligent_slot_evidence or {}).get(
                                    "whole_home_extra_slot"
                                )
                            )
                        )
                        detail["rejected_seconds"] += duration
                if reasons:
                    bad.add(day)
                    rejected_union_seconds[day] += duration
                    reason_combinations[day][" + ".join(sorted(reasons))] += duration
                    rejected[day].add(key)
                    for reason in reasons:
                        rejected_reasons[day][reason] += duration
                        if external_kwh is not None:
                            external_blocked_seconds[day][reason] += duration
                else:
                    if recovered_kwh is None:
                        demand = house
                        if (
                            left.ev_charging is True
                            and left.ev_load_in_house_load is False
                        ):
                            demand += ev
                        costs[day] += demand * applied_rate * duration / 3600
                    else:
                        if (
                            left.ev_charging is True
                            and left.ev_load_in_house_load is False
                        ):
                            recovered_kwh += ev * duration / 3600
                        costs[day] += recovered_kwh * applied_rate
                        recovered_seconds[day] += duration
                    seconds[day] += duration
                    slot_seconds[key] += duration
            cursor = stop

    baseline_coverage = {}
    for day, row in bill.items():
        missing_slots = sorted(
            key for key in rates_by_day[day] if abs(slot_seconds[key] - 1800) > 0.001
        )
        baseline_coverage[day] = {
            "expected_half_hours": len(rates_by_day[day]),
            "complete_demand_half_hours": len(rates_by_day[day]) - len(missing_slots),
            "missing_or_incomplete_slots": missing_slots,
            "rejected_observation_slots": sorted(rejected[day]),
            "observed_seconds": round(seconds[day], 3),
            "rejected_observation_seconds": round(rejected_union_seconds[day], 3),
            "unobserved_seconds": round(
                max(
                    len(rates_by_day[day]) * 1800
                    - seconds[day]
                    - rejected_union_seconds[day],
                    0.0,
                ),
                3,
            ),
            "supplier_corroborated_tariff_slots": sorted(recovered_tariff[day]),
            "recovered_house_seconds": round(recovered_seconds[day], 3),
            "external_house_bracketed_long_gap_seconds_reporting_only": round(
                external_long_gap_seconds[day], 3
            ),
            "rejected_seconds_by_exact_reason_combination": {
                reason: round(duration, 3)
                for reason, duration in sorted(reason_combinations[day].items())
            },
            "tariff_disagreement_slots": {
                key: {
                    **detail,
                    "native_rates_pence": sorted(detail["native_rates_pence"]),
                    "observed_regular_offpeak_states": sorted(
                        detail["observed_regular_offpeak_states"]
                    ),
                    "observed_extra_slot_states": sorted(
                        detail["observed_extra_slot_states"]
                    ),
                    "rejected_seconds": round(detail["rejected_seconds"], 3),
                }
                for key, detail in sorted(tariff_disagreement_slots[day].items())
            },
            "external_house_bracketed_seconds": round(
                external_bracketed_seconds[day], 3
            ),
            "external_house_blocked_seconds_by_reason_nonexclusive": {
                reason: round(duration, 3)
                for reason, duration in sorted(external_blocked_seconds[day].items())
            },
            "supplier_charge_rounding_reconciled_slots": sorted(rounding_slots[day]),
            "rejected_seconds_by_reason_nonexclusive": {
                reason: round(duration, 3)
                for reason, duration in sorted(rejected_reasons[day].items())
            },
        }
        native = daily[day]
        original = row["original_import_pence"]
        avoided = _finite(native.get("actual_avoided_import_value_pence"))
        exported = _finite(native.get("export_income_pence"))
        value = _finite(native.get("actual_system_value_pence"))
        if (
            day in bad
            or missing_slots
            or abs(seconds[day] - row["priced_half_hours"] * 1800) > 0.001
            or None in (avoided, exported, value)
            or abs(value - avoided - exported) > 0.025
        ):
            baseline_withheld[day] = "complete_independent_no_system_demand_unverified"
            continue
        baseline_rebuilt[day] = {
            **row,
            "baseline_delta_pence": round(costs[day] - original - avoided, 6),
            "rebuilt_baseline_pence": round(costs[day], 6),
            "baseline_basis": "complete_bounded_sampled_site_demand_at_supplier_rates",
            "recovered_house_seconds": round(recovered_seconds[day], 3),
        }
    return {
        "applied": bill,
        "withheld": withheld,
        "baseline_rebuilt": baseline_rebuilt,
        "baseline_withheld": baseline_withheld,
        "baseline_coverage": baseline_coverage,
        "supplier_settlement_verified": False,
        "native_ledger_unchanged": True,
    }


def merge_whole_home_review(audit, review):
    """Replace—not add to—old gross import corrections on repriced dates."""
    baseline = {}
    slots = []
    for day, row in review["applied"].items():
        original = row["original_import_pence"]
        corrected = row["corrected_import_pence"]
        audit["reviewed_pairs"].setdefault(day, {})["import_cost_pence"] = [
            original,
            corrected,
        ]
        audit["applied"].setdefault(day, {})["import_cost_pence"] = round(
            corrected - original, 6
        )
        audit["withheld"].get(day, {}).pop("import_cost_pence", None)
        if not audit["withheld"].get(day):
            audit["withheld"].pop(day, None)
        baseline[day] = row["baseline_delta_pence"]
        slots.extend(row["slots"])
    audit["whole_home_tariff_review"] = review
    supplier_bill = review.get("supplier_bill", {})
    audit["supplier_bill_pairs"] = {
        day: {
            "import_cost_pence": [
                row["original_import_pence"],
                row["corrected_import_pence"],
            ]
        }
        for day, row in supplier_bill.get("applied", {}).items()
    }
    audit["whole_home_corrected_slots"] = sorted(set(slots))
    audit["whole_home_baseline_delta_by_day"] = baseline
    imported = sum(row.get("import_cost_pence", 0) for row in audit["applied"].values())
    exported = sum(
        row.get("export_income_pence", 0) for row in audit["applied"].values()
    )
    baseline_delta = sum(baseline.values())
    audit["import_delta_pence"] = round(imported, 6)
    audit["export_delta_pence"] = round(exported, 6)
    audit["whole_home_baseline_delta_pence"] = round(baseline_delta, 6)
    audit["actual_value_delta_pence"] = round(exported - imported + baseline_delta, 6)
    return audit
