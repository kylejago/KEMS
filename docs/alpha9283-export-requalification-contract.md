# Alpha9.283 acceptance contract

Baseline: 0.9.0-alpha9.282 (dd8b7a3dd8a475d1389bf5e4434494b85aafa350).

## Scope

- For the initial 1 kW paid-export stage, accept the reviewed complete
  native KH_133 register acquisition as an alternative to changing HA
  reports, only when all necessary values agree, the entire acquisition
  follows the acknowledged stage, and it is separate from the preceding
  proof. Maintain two independent positive battery and grid readings,
  existing readback/authority checks, failure lockout and stage ceiling.
- Persist historical command-binding qualification (device/unique IDs,
  readback IDs, limit, polarity, time and protocol) as audit only. Never
  promote a saved certificate to live proof; every restart still requires
  fresh physical confirmation. No promise of faster polling than upstream.
- Use the same complete date-bound learned quarter-hour profile in planner
  and ordinary physical reserve guard for same-UTC-day cheap deadlines
  4–12 hours away, with >=85% confidence, >=80% coverage, >=14 days and
  fresh physical household load. Preserve the calendar forecast's scaled
  precheap share, absolute profile estimate and measured load floor; no
  guessed post-cheap subtraction. Retain the 2 kWh / 20% buffer and both SOC
  floors. Fall back to previous full-calendar reserve on missing evidence.
  Power Down's active event guard is unchanged; no assumed delivered reserve.
- No change to 18.4 kW approved site limit, 7 kW DNO, 15% export floor,
  10% household floor, 5 kW concurrent EV battery charge, overnight grid
  protection or unverified daytime EV-only routing.

## Acceptance

Exact-head and merge-commit CI must pass. Post-installation live observations
must establish whether the native proof actually shortens the stage, whether
the conservative forecast is sufficient, and whether final peak slots improve.
Firmware identity is not exposed by this evidence; no retained historical
record can waive live verification. No live installation changes or manual
installation during export or events. No promised energy or revenue.
