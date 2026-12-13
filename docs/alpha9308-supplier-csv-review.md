# Alpha9.308 — local supplier CSV reference review

The optional local file `/config/kems_supplier_review_intervals.json` uses
format `kems-supplier-csv-review-v1` and a rows array. Each row includes kind
(electricity_import, electricity_export or gas), start/end with UTC offset,
kwh, charge_pence, and optional standing_pence. Keep the file local to HA.
No customer data is part of the software release.

Intake at startup and each existing supplier observation scan. Complete local
days use 46/48/50 half hours as appropriate; malformed or conflicting duplicate
input is rejected before ingestion. Compatible new evidence uses the existing
persistent stores. Conflicting values are displayed in a separate local CSV
review diagnostic rather than overwriting or poisoning previously accepted
evidence. Estimated gas CSV energy replaces provisional reporting only via
existing complete-day evidence logic. The canonical historical ROI projection
retains its independent gross-rate, baseline, EV and reward overlap gates.

The review compares complete-day estimates without treating CSV charges as
settled bills, inferring rebate allocation, or changing physical controls.
No automatic bill-credit import, meter provenance qualification or battery model
change is implied. Keep the input reference file for continued review.
