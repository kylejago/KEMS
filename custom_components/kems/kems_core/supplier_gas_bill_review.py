"""Dated gas conversion and bill evidence, separate from financial authority."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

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
                "candidate_reconstructed_overlap_kwh": round(
                    total_m3 * _FACTOR * cv, 6
                ),
                "candidate_minus_csv_overlap_kwh": round(
                    total_m3 * _FACTOR * cv - total_kwh, 6
                ),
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
        "corroborated_candidate_cv_by_date": {
            row["date"]: row["candidate_calorific_value"]
            for row in days
            if row["same_day_overlap_corroborated"]
        },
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
            (start + timedelta(days=i)).isoformat() for i in range((end - start).days)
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


def project_reviewed_gas_days(native, csv_review, bill_review):
    """Prefer explicit revised CSV days in a reversible gas reporting view.

    A rounded bill-period match supports the supplied revision, but is not
    interval settlement. Require complete, comparable days, bounded positive
    revisions of each differing reading, and no omitted conflict evidence.
    Never allocate the billed total to individual intervals.
    """
    projected = dict(native)
    differences = defaultdict(list)
    for row in csv_review.get("interval_differences", ()):
        if row["kind"] == "gas" and row["meter_conflict"]:
            day = datetime.fromisoformat(row["start"]).astimezone(_LONDON).date()
            differences[day.isoformat()].append(row)
    reviewed = {}
    if (
        csv_review.get("status") == "reviewed"
        and bill_review.get("status") == "reviewed"
        and csv_review.get("interval_differences_omitted") == 0
    ):
        for row in csv_review.get("days", ()):
            day = row["date"]
            conflicts = differences[day]
            original = row.get("retained_meter_kwh")
            if (
                row["kind"] != "gas"
                or not row["complete"]
                or original is None
                or not conflicts
                or len(conflicts) != row["meter_conflicting_intervals"]
                or not any(
                    period["start_date"] <= day < period["end_date_exclusive"]
                    and period["rounded_bill_total_matches_observed_csv"]
                    and day not in period["missing_days"]
                    and day not in period["partial_days"]
                    for period in bill_review["periods"]
                )
            ):
                continue
            if any(
                item["retained_kwh"] is None
                or item["retained_kwh"] <= 0
                or item["csv_kwh"] <= 0
                or abs(item["csv_kwh"] - item["retained_kwh"])
                > max(0.0002, 0.03 * item["retained_kwh"])
                for item in conflicts
            ):
                continue
            if (
                abs(
                    original
                    + sum(item["csv_kwh"] - item["retained_kwh"] for item in conflicts)
                    - row["csv_kwh"]
                )
                > 0.00001
            ):
                continue
            reviewed[day] = {
                "date": day,
                "original_kwh": original,
                "kwh": row["csv_kwh"],
                "delta_kwh": round(row["csv_kwh"] - original, 6),
                "source": "revised_csv_bill_period_corroborated",
                "estimated_usage_cost_pence": row["csv_estimated_charge_pence"],
                "estimated_total_cost_pence": (
                    round(
                        row["csv_estimated_charge_pence"] + row["csv_standing_pence"],
                        6,
                    )
                    if row["csv_standing_pence"] is not None
                    else None
                ),
                "provisional": False,
                "supplier_settlement_verified": False,
            }
    projected["reviewed_revised_days"] = list(reviewed.values())
    projected["reviewed_revised_days_count"] = len(reviewed)
    projected["reviewed_revision_delta_kwh"] = round(
        sum(row["delta_kwh"] for row in reviewed.values()), 6
    )
    # These are alternate local CSV reporting values, not canonical ledger edits.
    projected["recent_days"] = [
        {**row, **reviewed[row["date"]]} if row["date"] in reviewed else dict(row)
        for row in native.get("recent_days", ())
    ]
    # Compare date-specific volume evidence against a matching complete bill
    # period. Never use a period average to fill unobserved days.
    conversion = csv_review.get("gas_date_specific_conversion", {})
    projected["dated_conversion_bill_overlap"] = [
        {
            "date": row["date"],
            "candidate_calorific_value": row["candidate_calorific_value"],
            "paired_nonzero_intervals": row["paired_nonzero_intervals"],
            "candidate_minus_csv_overlap_kwh": row.get(
                "candidate_minus_csv_overlap_kwh"
            ),
            "reporting_only": True,
        }
        for row in conversion.get("days", ())
        if row.get("same_day_overlap_corroborated")
        and any(
            period["start_date"] <= row["date"] < period["end_date_exclusive"]
            and period["complete_interval_coverage"]
            and period["rounded_bill_total_matches_observed_csv"]
            and abs(
                row["candidate_calorific_value"]
                - period["billed_average_calorific_value"]
            )
            <= 0.000001
            for period in bill_review.get("periods", ())
        )
    ]
    projected["native_ledger_unchanged"] = True
    return projected
