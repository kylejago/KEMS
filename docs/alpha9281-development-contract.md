# Alpha9.281 development and acceptance

Baseline: Alpha9.280, 29532db35bd5fae796f53ec2bf85392c05fa4b01.

## Physical SOC recovery

A 4 December diagnostic sequence showed a reported 74% SOC unchanged since
13:52, while the complete native KH_133 witness was available. Replaying
five-minute history debits missing intervals at the full worst-case rate.
Use the reviewed matching live native SOC acquisition as an independent
anchor, subtract a full percentage point for integer SOC quantisation,
and debit its age at the existing worst-case rate. The plan and guard must
match the exact selected acquisition and provenance. No HA ages are
rewritten, no simulation SOC is promoted, and historical replay cannot
promote a saved native witness. Missing/mismatched evidence fails closed.

## Remaining release gates

- Retain existing 7 kW export, 15% export floor, 10% household floor,
  5 kW concurrent charging cap and qualified effective import profile.
- Verify live 18.4 kW heavy load, cheap exit and MinSOC rollback separately.
- Review safe daytime EV-only routing; do not infer isolation or tariff
  settlement from charge-plan evidence.
- Reconcile guarded chronological discharge and AC forecast, ROI prediction
  stability, historical electricity adjustments, provisional gas, and
  outstanding Happy Hour and Power Down rewards. No fabricated settlement.
- Run full exact-head validation before merge; no automatic release from
  this development branch. No installed configuration changed.

## Additional backlog work

- ROI projections in active Agile mode use a rolling 14-day, energy-weighted
  gross recorded export yield when at least three prior exporting days and
  one kWh are available. Exclude current day and pre-commissioning dates.
  Explicitly distinguish projection input from today's model rate and from
  supplier settlement. Never change recorded actual ROI or dispatch.
- Diagnostic-only decomposition of final total-discharge shortfall and
  physical AC budget cuts. A curtailed budget is not wasted or safely
  available energy. No new control authority or ledger edits.

## Validation correction

The Alpha9.141 isolated AST test harness needs the new pure helper alongside
its existing dependencies. Preserve all original assertions. The breakdown
reports the difference between the published required and final planned
energy, but does not attribute a residual to a specific cap when Power Down
credit or chronological solar changes the accounting basis. This is not a
new export entitlement or a proof of final SOC.

## Scoped release candidate

The runtime changes in this release are limited to the physical-energy anchor,
projection-only export-yield input, and diagnostic budget reporting described
above. No change to FoxESS write methods, EV-only tariff authority, supplier
settlement, configuration approval or reward ledger mutations is included.
The agreed 18.4 kW profile is user-qualified; installed heavy-load operation,
10% rollback/overnight exit and physically verified daytime EV-only routing
remain distinct live acceptance gates. The financial preview, incomplete gas
and event receipts, and legacy cleanup remain outstanding. Final chronological
SOC replay is not claimed. Release identity is 0.9.0-alpha9.281; all checks
must pass on the exact final head before merge and on main before publication.
