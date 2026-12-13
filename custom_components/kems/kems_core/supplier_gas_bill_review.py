"""Dated gas conversion and bill evidence, separate from financial authority."""

from __future__ import annotations

from datetime import date, timedelta

from .supplier_charges import _finite
from .supplier_intervals import _LONDON

_FACTOR = 1.02264 / 3.6
GAS_BILL_FORMAT = "kems-gas-bill-periods-v1"


def review_gas_conversion_days(pairs_by_day):
    """Same-day candidate CV, not an independent meter or future setting."""
    days = []
    for day, pairs in sorted(pairs_by_day.items()):
        pairs = [(kwh, volume) for kwh, volume in pairs if kwh > 0 and volume > 0]
        if not pairs:
            continue
        total_kwh = sum(kwh for kwh, _ in pairs)
        total_m3 = sum(volume for _, volume in pairs)
        cv = round(total_kwh / (_FACTOR * total_m3), 1)
        residual = max(abs(kwh - volume * _FACTOR * cv) for kwh, volume in pairs)
        agrees = all(
            abs(kwh - volume * _FACTOR * cv) <= max(0.005, kwh * 0.002)
            for kwh, volume in pairs
        )
        qualified = len(pairs) >= 4 and 35 <= cv <= 45 and agrees
        days.append(
            {
                "date": day,
                "paired_nonzero_intervals": len(pairs),
                "csv_kwh": round(total_kwh, 6),
                "provider_m3": round(total_m3, 6),
                "candidate_calorific_value": cv,
                "max_interval_residual_kwh": round(residual, 6),
                "same_day_overlap_corroborated": qualified,
                "automatic_conversion_approved": False,
            }
        )
    return {
        "scope": "date_specific_matched_nonzero_csv_volume_only",
        "days": days,
        "corroborated_dates": [
            row["date"] for row in days if row["same_day_overlap_corroborated"]
        ],
        "minimum_nonzero_intervals_per_day": 4,
        "future_or_other_day_conversion_approved": False,
    }


def review_gas_bill_periods(payload, csv_days, *, now):
    """Compare explicitly supplied period totals; never allocate bill to gaps."""
    periods = payload.get("periods")
    if (
        payload.get("format") != GAS_BILL_FORMAT
        or not isinstance(periods, list)
        or not 0 < len(periods) <= 120
    ):
        raise ValueError("Invalid gas bill periods")
    indexed = {row["date"]: row for row in csv_days if row["kind"] == "gas"}
    parsed = []
    identities = set()
    for raw in periods:
        if not isinstance(raw, dict):
            raise ValueError("Invalid gas bill row")
        try:
            start = date.fromisoformat(raw["start_date"])
            end = date.fromisoformat(raw["end_date_exclusive"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Invalid gas bill dates") from exc
        kwh = _finite(raw.get("billed_kwh"))
        cost = _finite(raw.get("billed_total_pence"))
        cv = _finite(raw.get("billed_average_calorific_value"))
        identity = raw.get("reference")
        if (
            not isinstance(identity, str)
            or not identity
            or identity in identities
            or not 0 < (end - start).days <= 366
            or end > now.astimezone(_LONDON).date()
            or kwh is None
            or kwh < 0
            or cost is None
            or cost < 0
            or cv is None
            or not 35 <= cv <= 45
            or any(
                start < prior_end and end > prior_start
                for prior_start, prior_end, _ in parsed
            )
        ):
            raise ValueError("Invalid or overlapping gas bill periods")
        identities.add(identity)
        parsed.append((start, end, raw))

    result = []
    for start, end, raw in sorted(parsed):
        days = [
            (start + timedelta(days=i)).isoformat()
            for i in range((end - start).days)
        ]
        covered = [indexed[day] for day in days if day in indexed]
        complete = [row for row in covered if row["complete"]]
        missing = [day for day in days if day not in indexed]
        partial = [row["date"] for row in covered if not row["complete"]]
        missing_slots = sum(
            row["expected_intervals"] - row["intervals"] for row in covered
        )
        csv_kwh = round(sum(row["csv_kwh"] for row in covered), 6)
        matched_complete = [
            row for row in complete if row.get("retained_meter_kwh") is not None
        ]
        billed_kwh = float(raw["billed_kwh"])
        result.append(
            {
                "start_date": start.isoformat(),
                "end_date_exclusive": end.isoformat(),
                "billed_kwh": billed_kwh,
                "billed_total_pence": raw["billed_total_pence"],
                "billed_average_calorific_value": raw["billed_average_calorific_value"],
                "observed_csv_kwh": csv_kwh,
                "rounded_bill_total_matches_observed_csv": abs(csv_kwh - billed_kwh)
                <= 0.050001,
                "complete_csv_days": len(complete),
                "missing_days": missing,
                "partial_days": partial,
                "missing_intervals_in_observed_days": missing_slots,
                "complete_interval_coverage": not missing and not partial,
                "comparable_complete_day_count": len(matched_complete),
                "retained_comparable_kwh": round(
                    sum(row["retained_meter_kwh"] for row in matched_complete), 6
                ),
                "revised_comparable_kwh": round(
                    sum(row["csv_kwh"] for row in matched_complete), 6
                ),
                "period_total_allocated_to_days": False,
            }
        )
    return {
        "status": "reviewed",
        "periods": result,
        "scope": "user_supplied_billed_period_reference_only",
        "automatic_conversion_approved": False,
        "roi_or_ledger_write_authorised": False,
    }
