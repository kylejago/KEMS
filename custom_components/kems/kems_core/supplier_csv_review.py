"""Local supplier CSV reference review, separate from settlement and dispatch."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from .supplier_charges import ELECTRICITY, _finite
from .supplier_gas_bill_review import review_gas_conversion_days
from .supplier_intervals import _HALF_HOUR, _LONDON, normalise_interval

REVIEW_FORMAT = "kems-supplier-csv-review-v1"


def review_supplier_csv(energy, charges, rows, *, now):
    """Review complete days; promote only evidence compatible with prior records.

    A downloadable estimated charge is not a settled bill or a proven gross
    rate. Preserve disagreement outside canonical evidence so a revised CSV
    cannot invalidate previously accepted history or double count rewards.
    """
    if not isinstance(rows, list) or not rows or len(rows) > 50000:
        raise ValueError("Invalid supplier CSV reference rows")
    unique = {}
    for raw in rows:
        if not isinstance(raw, dict):
            raise ValueError("Invalid supplier CSV row")
        row = normalise_interval(raw, source="octopus_csv", now=now)
        charge = _finite(raw.get("charge_pence"))
        standing = _finite(raw.get("standing_pence"))
        if (
            row is None
            or charge is None
            or (row["kwh"] == 0 and abs(charge) > 0.01)
            or (raw.get("standing_pence") is not None and standing is None)
            or (standing is not None and standing < 0)
        ):
            raise ValueError("Invalid supplier CSV interval or charge")
        key = (row["kind"], row["start"])
        row.update(charge_pence=charge, standing_pence=standing)
        if key in unique and unique[key] != row:
            raise ValueError("Conflicting duplicate supplier CSV interval")
        unique[key] = row

    groups = defaultdict(list)
    for (kind, stamp), row in unique.items():
        day = datetime.fromisoformat(stamp).astimezone(_LONDON).date()
        groups[(kind, day)].append(row)
    changes = False
    accepted_energy = 0
    accepted_charge = 0
    results = []
    differences = []
    revised_import_slots = []
    gas_volume_pairs = []
    gas_pairs_by_day = defaultdict(list)
    today = now.astimezone(_LONDON).date()
    for (kind, day), group in sorted(groups.items()):
        start = datetime.combine(day, datetime.min.time(), _LONDON).astimezone(UTC)
        end = datetime.combine(
            day + timedelta(days=1), datetime.min.time(), _LONDON
        ).astimezone(UTC)
        expected = int((end - start) / _HALF_HOUR)
        complete = len(group) == expected and day < today
        meter_conflicts = 0
        price_conflicts = 0
        automatic = []
        prior_energy = []
        for row in group:
            key = (kind, row["start"])
            prior = energy.rows.get(key)
            energy_conflict = key in energy.conflicts or (
                prior is not None
                and (
                    abs(prior["kwh"] - row["kwh"]) > 0.000001
                    or prior["end"] != row["end"]
                )
            )
            if prior is not None and key not in energy.conflicts:
                prior_energy.append(prior["kwh"])
            if energy_conflict:
                meter_conflicts += 1
            if kind == "gas" and complete and row["kwh"] > 0:
                raw = energy.quarantined_gas.get(key)
                if raw is not None and key not in energy.quarantined_gas_conflicts:
                    volume = _finite(raw.get("consumption_m3"))
                    if volume is not None and volume > 0:
                        gas_volume_pairs.append((row["kwh"], volume))
                        gas_pairs_by_day[day.isoformat()].append((row["kwh"], volume))
            price_conflict = False
            prior_prices = {}
            if kind in ELECTRICITY:
                for source in ("octopus_csv", "octopus_integration"):
                    charge_key = (*key, source)
                    old = charges.rows.get(charge_key)
                    if old is not None:
                        prior_prices[source] = old["charge_pence"]
                    if charge_key in charges.conflicts or (
                        old is not None
                        and (
                            abs(old["kwh"] - row["kwh"]) > 0.000001
                            or old["end"] != row["end"]
                            or abs(old["charge_pence"] - row["charge_pence"])
                            > (0.000001 if source == "octopus_csv" else 0.011)
                        )
                    ):
                        price_conflict = True
                    if (
                        source == "octopus_integration"
                        and old is not None
                        and charge_key not in charges.conflicts
                        and old["end"] == row["end"]
                        and abs(old["kwh"] - row["kwh"]) <= 0.000001
                    ):
                        automatic.append(old["charge_pence"])
            if price_conflict:
                price_conflicts += 1
            if energy_conflict or price_conflict:
                differences.append(
                    {
                        "kind": kind,
                        "start": row["start"],
                        "end": row["end"],
                        "csv_kwh": row["kwh"],
                        "retained_kwh": prior["kwh"] if prior is not None else None,
                        "csv_charge_pence": row["charge_pence"],
                        "retained_charge_pence_by_source": prior_prices,
                        "meter_conflict": energy_conflict,
                        "price_conflict": price_conflict,
                    }
                )
            if (
                complete
                and kind == "electricity_import"
                and price_conflict
                and not energy_conflict
                and prior is not None
            ):
                revised_import_slots.append(dict(row))
            if not complete or energy_conflict:
                continue
            # First-seen rows are immutable here. Avoid renormalising and
            # reinserting an already retained compatible interval.
            if prior is None and energy.ingest([row], source="octopus_csv", now=now):
                accepted_energy += 1
                changes = True
            if (
                kind in ELECTRICITY
                and not price_conflict
                and (*key, "octopus_csv") not in charges.rows
                and charges.ingest([row], source="octopus_csv", now=now)
            ):
                accepted_charge += 1
                changes = True

        csv_charge = round(sum(row["charge_pence"] for row in group), 6)
        auto_charge = (
            round(sum(automatic), 6)
            if complete and len(automatic) == expected and not meter_conflicts
            else None
        )
        results.append(
            {
                "kind": kind,
                "date": day.isoformat(),
                "complete": complete,
                "intervals": len(group),
                "expected_intervals": expected,
                "csv_kwh": round(sum(row["kwh"] for row in group), 6),
                "retained_meter_kwh": (
                    round(sum(prior_energy), 6)
                    if complete and len(prior_energy) == expected
                    else None
                ),
                "csv_estimated_charge_pence": csv_charge,
                "csv_standing_pence": (
                    round(sum(row["standing_pence"] for row in group), 6)
                    if all(row["standing_pence"] is not None for row in group)
                    else None
                ),
                "integration_estimated_charge_pence": auto_charge,
                "csv_minus_integration_pence": (
                    round(csv_charge - auto_charge, 6)
                    if auto_charge is not None
                    else None
                ),
                "meter_conflicting_intervals": meter_conflicts,
                "charge_conflicting_intervals": price_conflicts,
            }
        )
    return changes, {
        "status": "reviewed",
        "unique_intervals": len(unique),
        "complete_days": sum(row["complete"] for row in results),
        "new_energy_intervals": accepted_energy,
        "new_charge_intervals": accepted_charge,
        "meter_conflicting_intervals": sum(
            row["meter_conflicting_intervals"] for row in results
        ),
        "charge_conflicting_intervals": sum(
            row["charge_conflicting_intervals"] for row in results
        ),
        "days": results,
        "interval_differences": differences[:256],
        "interval_differences_omitted": max(0, len(differences) - 256),
        "revised_import_slots": revised_import_slots,
        "gas_date_specific_conversion": review_gas_conversion_days(gas_pairs_by_day),
        "gas_volume_comparison": {
            "paired_nonzero_intervals": len(gas_volume_pairs),
            "csv_kwh": round(sum(kwh for kwh, _ in gas_volume_pairs), 6),
            "provider_m3": round(sum(volume for _, volume in gas_volume_pairs), 6),
            "implied_average_calorific_value": (
                round(
                    sum(kwh for kwh, _ in gas_volume_pairs)
                    * 3.6
                    / (1.02264 * sum(volume for _, volume in gas_volume_pairs)),
                    6,
                )
                if len(gas_volume_pairs) >= 4
                else None
            ),
            "scope": "matched_csv_kwh_and_provider_volume_comparison_only",
            "automatic_conversion_approved": False,
        },
        "supplier_settlement_verified": False,
        "reward_or_roi_write_authorised_by_reference": False,
        "note": (
            "CSV charges are estimates. Differences may include tariff or reward "
            "adjustments. Existing canonical conflicts are not overwritten."
        ),
    }
