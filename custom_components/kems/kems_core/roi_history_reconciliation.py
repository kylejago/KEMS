"""Evidence-gated, reversible historical ROI and bill reconciliation."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from .supplier_charges import (
    _finite,
    historical_charge_adjustment_preview,
    project_reviewed_historical_charges,
)
from .supplier_intervals import _HALF_HOUR, _LONDON, _utc


def _slot(at):
    return datetime.fromtimestamp(int(at.timestamp() // 1800) * 1800, UTC)


def review_historical_roi_charges(
    charges,
    energy,
    daily_records,
    history,
    *,
    now,
    commissioning_date,
    ev_cost_buckets=None,
):
    """Prove gross tariff basis using complete supplier days and native rates.

    Supplier estimated charges are not settlement. Require each nonzero
    interval to match independently retained tariff observations and native
    import to match the original gross sample replay. A complete price day
    alone does not establish a like-for-like charge basis.
    """
    reconciliation = charges.reconciliation(
        energy,
        daily_records,
        now=now,
        commissioning_date=commissioning_date,
        include_daily_audit=True,
    )
    preview = historical_charge_adjustment_preview(reconciliation)
    proposals = preview["days"]
    ev_days = {
        stamp.astimezone(_LONDON).date().isoformat()
        for key in (ev_cost_buckets or {})
        if (stamp := _utc(key)) is not None
    }
    rates = defaultdict(set)
    native_import = defaultdict(float)
    invalid_import = set()
    records = sorted(history, key=lambda row: row.timestamp)
    for row in records:
        at = _utc(row.timestamp)
        if at is None or at.astimezone(_LONDON).date().isoformat() not in proposals:
            continue
        for field in ("current_import_rate", "current_export_rate"):
            rate = _finite(getattr(row, field, None))
            if rate is not None and field not in getattr(
                row, "tariff_stale_fields", ()
            ):
                rates[(_slot(at), field)].add(rate)

    for left, right in zip(records, records[1:], strict=False):
        a, b = _utc(left.timestamp), _utc(right.timestamp)
        if a is None or b is None or b <= a:
            continue
        day = a.astimezone(_LONDON).date().isoformat()
        if day not in proposals:
            continue
        rate = _finite(getattr(left, "current_import_rate", None))
        grid = _finite(getattr(left, "grid_import_kw", None))
        if (
            rate is None
            or grid is None
            or grid < 0
            or "current_import_rate" in getattr(left, "tariff_stale_fields", ())
            or "grid_import_kw" in getattr(left, "stale_fields", ())
        ):
            invalid_import.add(day)
            continue
        native_import[day] += grid * rate * min((b - a).total_seconds() / 3600, 0.5)

    # The producer already matched complete supplier meter days to nonconflicting
    # charge rows. Independently verify their price basis, including signed
    # Agile export prices and the UTC slot boundaries on DST days.
    by_slot = defaultdict(list)
    for key, row in charges.rows.items():
        by_slot[key[:2]].append((key, row))

    reviewed = {"import_cost_pence": {}, "export_income_pence": {}}
    reasons = {}
    for label, fields in proposals.items():
        native = daily_records.get(label, {})
        day = date.fromisoformat(label)
        avoided = _finite(native.get("actual_avoided_import_value_pence"))
        value = _finite(native.get("actual_system_value_pence"))
        exported = _finite(native.get("export_income_pence"))
        complete = _finite(native.get("__data_complete"))
        for kind, field, rate_field in (
            ("electricity_import", "import_cost_pence", "current_import_rate"),
            ("electricity_export", "export_income_pence", "current_export_rate"),
        ):
            if field not in fields:
                continue
            proposal = fields[field]
            reason = None
            if (
                complete != 1.0
                or avoided is None
                or value is None
                or exported is None
                or abs(value - avoided - exported) > 0.025
            ):
                reason = "native_commissioned_value_or_coverage_unverified"
            elif field == "import_cost_pence" and (
                label in ev_days
                or (_finite(native.get("happy_hour_estimated_credit_pence")) or 0) > 0
            ):
                reason = "reward_or_ev_overlap_requires_interval_attribution"
            elif field == "import_cost_pence" and (
                label in invalid_import
                or label not in native_import
                or abs(native_import[label] - proposal["recorded_pence"]) > 0.05
            ):
                reason = "native_import_gross_replay_unverified"
            else:
                cursor = datetime.combine(day, datetime.min.time(), _LONDON).astimezone(
                    UTC
                )
                end = datetime.combine(
                    day + timedelta(days=1), datetime.min.time(), _LONDON
                ).astimezone(UTC)
                while cursor < end:
                    key = (kind, cursor.isoformat())
                    physical = energy.rows.get(key)
                    candidates = by_slot.get(key, [])
                    if physical is None or not candidates or key in energy.conflicts:
                        reason = "missing_or_conflicting_interval"
                        break
                    kwh = _finite(physical.get("kwh"))
                    if kwh is None or kwh < 0:
                        reason = "invalid_meter_interval"
                        break
                    observed = rates.get((cursor, rate_field), set())
                    if any(
                        candidate_key in charges.conflicts
                        or _finite(row.get("charge_pence")) is None
                        or abs(row["kwh"] - kwh) > 0.000001
                        or row["end"] != physical["end"]
                        or (
                            abs(row["charge_pence"]) > 0.011
                            if kwh == 0
                            else not observed
                            or any(
                                abs(row["charge_pence"] - kwh * rate) > 0.011
                                for rate in observed
                            )
                        )
                        for candidate_key, row in candidates
                    ):
                        reason = "supplier_charge_not_independently_gross_rate_matched"
                        break
                    cursor += _HALF_HOUR
            if reason is None:
                reviewed[field][label] = (
                    proposal["recorded_pence"],
                    proposal["supplier_estimate_pence"],
                )
            else:
                reasons.setdefault(label, {})[field] = reason

    _, audit = project_reviewed_historical_charges(
        daily_records,
        preview,
        reviewed_import_charges=reviewed["import_cost_pence"],
        reviewed_export_charges=reviewed["export_income_pence"],
    )
    for label, fields in reasons.items():
        audit["withheld"].setdefault(label, {}).update(fields)
    # Exact pairs are carried to the other consumer. Never apply a stale delta
    # to a different native daily amount, even during a rollover or backfill.
    pairs = {
        label: {
            field: list(reviewed[field][label])
            for field in fields
            if label in reviewed[field]
        }
        for label, fields in audit["applied"].items()
    }
    applied = audit["applied"]
    import_delta = sum(row.get("import_cost_pence", 0.0) for row in applied.values())
    export_delta = sum(row.get("export_income_pence", 0.0) for row in applied.values())
    return {
        "scope": "historical_gross_rate_matched_reporting_projection",
        "applied": applied,
        "reviewed_pairs": pairs,
        "withheld": audit["withheld"],
        "import_delta_pence": round(import_delta, 6),
        "export_delta_pence": round(export_delta, 6),
        "actual_value_delta_pence": round(export_delta - import_delta, 6),
        "supplier_settlement_verified": False,
        "native_ledger_unchanged": True,
        "ev_discount_roi_delta_pence": 0.0,
        "ev_discount_basis": "same EV tariff both sides; no extra ROI inferred",
    }


def project_bill_rows(actual, audit):
    """Return a fresh copy with only exact reviewed original/proposed pairs."""
    projected = {day: dict(row) for day, row in actual.items()}
    pairs = {
        label: dict(fields) for label, fields in audit.get("reviewed_pairs", {}).items()
    }
    for label, fields in audit.get("supplier_bill_pairs", {}).items():
        pairs.setdefault(label, {}).update(fields)
    for label, fields in pairs.items():
        day = date.fromisoformat(label)
        row = projected.get(day)
        if row is None:
            continue
        for field, pair in fields.items():
            if field not in ("import_cost_pence", "export_income_pence"):
                continue
            value = _finite(row.get(field))
            if value is not None and abs(value - pair[0]) <= 0.000001:
                row[field] = pair[1]
    return projected


def apply_historical_roi_projection(roi, audit):
    """Recompute reported actual ROI; do not claim permanent payback from estimates."""
    if not roi.system_installed:
        return roi
    delta = audit.get("actual_value_delta_pence", 0.0) / 100
    if not delta:
        return replace(roi, historical_financial_reconciliation=audit)
    value = float(roi.actual_value_created_total_gbp or 0.0) + delta
    recovered = value - roi.operating_costs_gbp
    invested = roi.net_investment_gbp
    return replace(
        roi,
        actual_value_created_total_gbp=round(value, 2),
        actual_roi_percent=(
            round(100 * recovered / invested, 2) if invested > 0 else 100.0
        ),
        actual_payback_remaining_gbp=round(max(invested - recovered, 0.0), 2),
        actual_net_profit_gbp=round(max(recovered - invested, 0.0), 2),
        historical_financial_reconciliation=audit,
    )
