"""Compare local billed credits to exact booked CSV hours, without settlement."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from .supplier_charges import _finite
from .supplier_intervals import _HALF_HOUR, _LONDON, _utc, normalise_interval

BILL_FORMAT = "kems-happy-hour-bill-credits-v1"
_MAX_POSTING_DELAY_DAYS = 10


def index_import_csv_rows(rows):
    """Build a local immutable-by-convention lookup once per reference scan."""
    indexed = defaultdict(list)
    for row in rows:
        if not isinstance(row, dict) or row.get("kind") != "electricity_import":
            continue
        at = _utc(row.get("start"))
        if at is not None:
            indexed[at.isoformat()].append(row)
    return dict(indexed)


def review_happy_hour_bill_credits(payload, csv_rows, energy, reward_audit, *, now):
    """Unique candidate groups only; posting dates never establish event identity."""
    result = {
        "status": "not_supplied",
        "billed_total_pence": None,
        "candidate_groups": [],
        "unmatched_groups": [],
        "supplier_settlement_allocated": False,
        "roi_write_authorised": False,
    }
    if not payload:
        return result
    credits = payload.get("credits")
    if (
        payload.get("format") != BILL_FORMAT
        or not isinstance(credits, list)
        or not 0 < len(credits) <= 1000
    ):
        return {**result, "status": "invalid_reference"}
    groups = defaultdict(list)
    identities = set()
    for raw in credits:
        if not isinstance(raw, dict):
            return {**result, "status": "invalid_reference"}
        try:
            day = date.fromisoformat(raw.get("posting_date", ""))
        except (TypeError, ValueError):
            return {**result, "status": "invalid_reference"}
        identity = raw.get("reference")
        amount = _finite(raw.get("credit_pence"))
        if (
            not isinstance(identity, str)
            or not identity
            or identity in identities
            or amount is None
            or amount < 0
            or amount != round(amount)
            or day > now.astimezone(_LONDON).date()
        ):
            return {**result, "status": "invalid_reference"}
        identities.add(identity)
        groups[day].append(int(amount))

    wanted = defaultdict(list)
    for entry in reward_audit.get("entries", []):
        if (
            entry.get("type") != "happy_hour"
            or entry.get("booking_source") != "octopus_joined_events"
            or not entry.get("event_id")
        ):
            continue
        start, end = _utc(entry.get("start")), _utc(entry.get("end"))
        if start is None or end is None or end - start != 2 * _HALF_HOUR or end > now:
            continue
        wanted[start.astimezone(_LONDON).date()].append((start, end, entry))
    stamps = {
        (start + offset * _HALF_HOUR).isoformat()
        for windows in wanted.values()
        for start, _, _ in windows
        for offset in range(2)
    }
    selected = {}
    conflicts = set()
    indexed = (
        csv_rows if isinstance(csv_rows, dict) else index_import_csv_rows(csv_rows)
    )
    for raw in (row for stamp in stamps for row in indexed.get(stamp, ())):
        if (
            not isinstance(raw, dict)
            or raw.get("kind") != "electricity_import"
            or (at := _utc(raw.get("start"))) is None
            or at.isoformat() not in stamps
        ):
            continue
        row = normalise_interval(raw, source="octopus_csv", now=now)
        cost = _finite(raw.get("charge_pence"))
        if row is None or cost is None or cost < 0:
            continue
        key = ("electricity_import", row["start"])
        physical = energy.rows.get(key)
        if (
            physical is None
            or key in energy.conflicts
            or physical["end"] != row["end"]
            or abs(physical["kwh"] - row["kwh"]) > 0.000001
        ):
            continue
        if row["start"] in selected and selected[row["start"]] != cost:
            conflicts.add(row["start"])
        selected[row["start"]] = cost

    exact = {}
    for day, windows in wanted.items():
        if len({start for start, _, _ in windows}) != len(windows):
            continue
        hours = []
        for start, end, entry in windows:
            keys = [start.isoformat(), (start + _HALF_HOUR).isoformat()]
            if any(key not in selected or key in conflicts for key in keys):
                break
            amount = round(sum(selected[key] for key in keys), 6)
            hours.append(
                {
                    "event_id": entry["event_id"],
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "csv_import_charge_pence": amount,
                    "recorded_roi_estimate_pence": entry.get("estimated_reward_pence"),
                }
            )
        if len(hours) == len(windows):
            exact[day] = hours

    possibilities = defaultdict(list)
    reverse = defaultdict(list)
    for posted, amounts in groups.items():
        for event_day, hours in exact.items():
            delay = (posted - event_day).days
            prices = sorted(round(row["csv_import_charge_pence"]) for row in hours)
            if (
                0 <= delay <= _MAX_POSTING_DELAY_DAYS
                and len(prices) == len(amounts)
                and all(
                    abs(a - b) <= 1
                    for a, b in zip(sorted(amounts), prices, strict=True)
                )
            ):
                possibilities[posted].append(event_day)
                reverse[event_day].append(posted)
    for posted, amounts in sorted(groups.items()):
        days = possibilities[posted]
        row = {
            "posting_date": posted.isoformat(),
            "billed_credits_pence": sorted(amounts),
            "billed_total_pence": sum(amounts),
            "candidate_event_dates": [day.isoformat() for day in sorted(days)],
        }
        if len(days) == 1 and len(reverse[days[0]]) == 1:
            day = days[0]
            result["candidate_groups"].append(
                {
                    **row,
                    "candidate_event_date": day.isoformat(),
                    "hours": exact[day],
                    "status": "unique_amount_and_date_candidate_not_settlement",
                }
            )
        else:
            result["unmatched_groups"].append(
                {**row, "status": "missing_or_ambiguous_event_attribution"}
            )
    result["status"] = "reviewed"
    result["billed_total_pence"] = sum(sum(values) for values in groups.values())
    result["candidate_billed_total_pence"] = sum(
        row["billed_total_pence"] for row in result["candidate_groups"]
    )
    result["unmatched_billed_total_pence"] = sum(
        row["billed_total_pence"] for row in result["unmatched_groups"]
    )
    result["exact_csv_candidate_event_days"] = len(exact)
    result["booked_event_days_without_exact_csv"] = len(wanted) - len(exact)
    result["reward_audit_rows_omitted"] = reward_audit.get("entries_omitted", 0)
    return result
