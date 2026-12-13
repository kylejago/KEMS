# Alpha9.310 — bounded gas and baseline reconciliation

Optional local `/config/kems_supplier_gas_bills.json` uses
`kems-gas-bill-periods-v1` and periods containing a unique reference,
start_date, end_date_exclusive, billed_kwh, billed_total_pence and
billed_average_calorific_value. Only enter actual dated bill periods; do
not treat a bill average as an interval conversion factor.

The comparison keeps both retained and revised complete-day totals, partial
days and missing half-hours. A rounded aggregate match is not interval
completion. No automatic gas conversion or historical cost write is made.
Same-day nonzero raw-volume/CSV comparisons require at least four matched
intervals and consistent residuals. Dates without evidence remain unqualified.

Baseline coverage records exact incomplete/rejected half-hours and skips
unnecessary replay when there are no eligible days. CSV import indexing avoids
a full raw reference scan for each reward audit. No change to energy policy,
settlement authority, physical metering, battery calibration or live solar
routing. Host performance must still be measured after installation.
