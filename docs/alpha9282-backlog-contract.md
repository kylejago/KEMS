# Alpha9.282 backlog integration contract

Base: released 0.9.0-alpha9.281, 0955d1839ae40eab8eace1f1160a93d28111d9d6.

## Candidate scope

- Replay the actual final paid-export allocation against the same-scan five-minute
  forecast segments, household load, solar arrival, capacity, efficiency and
  independent floors. Refuse incomplete/overlapping segments, invalid allocations,
  unmodelled reserved event windows, and violated model floors. Publish conditional
  diagnostic SOC only; no change to the export allocation or hardware commands.
- Distinguish completed commissioned reward events from future bookings. Classify
  missing receipts, partial estimates, estimated bonuses and confirmed awards
  before the display truncation; zero-point confirmed awards are still evidence.
- Show the reference agreement status across every provisional gas day, not just
  the recent display window. No supplier-settlement promotion.
- Classify historical charge proposals by CSV/mixed/integration price provenance,
  preserving explicit review requirements for the gross-charge and reward basis.
  No changes to recorded savings, historical meter values, or supplier payments.

## Required checks and deferred acceptance

Retain 18.4 kW approved effective import profile, 7 kW export, 15% export floor,
10% household floor, 5 kW concurrent charging cap and regular overnight all-grid
protection. No new hardware command, supplier settlement or EV-only routing
authority. Live heavy-load, cheap exit and rollback proof remain separate.
Event-aware chronological discharge (including Power Down) requires a verified
event path; do not treat reserved energy as delivered. Full financial adjustment,
automatic settlement, historical gas/Happy Hour recovery and legacy integration
cleanup remain outstanding if sufficient source evidence is absent.

Run exact-head software validation before release. Do not manually install during
the user's export or Power Down event. No live settings changed.

## Automatic gas-history intake

The existing uniquely bound account/meter gas consumption entity joins the
bounded read-only Recorder search. Historical attributes retain their original
calorific setting and estimated status. Formula-consistency checks and CSV
corroboration remain mandatory for provisional daily evidence; raw integration
gas stays quarantined. A bounded gap search starts at the first complete
retained evidence day, not an assumed install date. If Recorder never retained
the required attributes, the missing days remain unresolved. No original gas
ledger or bill adjustment is authorised.
