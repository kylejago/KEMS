# KEMS roadmap — Alpha9.325 evidence development (18 December 2026)

Last verified installed release: Alpha9.324. Do not infer installation or
physical acceptance from publication of a subsequent release.

## Active development

1. Finish original price-aware solar-only routing (#365). Normal Self Use
   PV capture and existing paid battery export are proven; the separate
   automatic economic Feed-in First path is not. Reuse native poll evidence
   and the existing reviewed command/rollback architecture. The pilot reports
   remaining independent work-mode and restoration blockers; no new writes
   until verified. Do not repeat unrelated commissioning.
2. Consolidate remaining overlapping runtime paths (#590), audit dynamic
   imports/patches, external entity references, diagnostics and storage.
   Exact duplicate removal is complete (16 pairs); retain required migration,
   replay, financial and independent safety semantics.
3. Improve forecast and battery recharge models using chronologically held-out
   evidence; no automatic promotion of a candidate solely on a training fit.
4. Reconcile new supplier financial and reward evidence, and qualify automatic
   gas conversion where possible (#487, #352). Historical data already supplied
   is accepted as the available record; never reconstruct unavailable history
   or infer settlement. Completed price recovery is not an open task.
5. Simplify Live/No-KEMS dashboard, entities and reporting, measure
   output-equivalent performance, prepare stable release.

## Alpha9.325 scope and evidence boundaries

- Correct the Agile planner's qualified whole-home Intelligent handover,
  including primary connected pre-start and bounded sampled fallback.
- Retain only bounded existing charging for a small included-meter mismatch
  with coherent fresh inverter evidence and a full additional EV reserve.
  Contradictory status, stale evidence, start transitions, large mismatch,
  expiry and actual overload still fail closed.
- Separate desired command safety, simulated routing and physical meter
  evidence. The 18 December simulated overnight export was not a measured
  export in the morning snapshot. Retain guard operands on transitions.
- Add a prior-only weekday/weekend non-EV forecast candidate, reward evidence
  recovery labels and a physical grid-transfer solar pilot veto. No live
  forecast promotion, inferred supplier settlement or solar mode writes.

## Alpha9.324 scope and evidence boundaries

- The 17 December 06:38 diagnostic reported 40.154 kWh required, with
  15.033 kWh export and 11.722 kWh modelled household discharge. The
  25.121 kWh independent AC household allowance minus the slot-profile
  household allocation explains 13.399 kWh arithmetically. It is not
  recoverable export authority; leave the existing protection in place.
- The EV-separated holdout had only two qualified days. Report gaps and
  compare an independent prior-data-only mean once qualified; never
  lower the coverage gate to enable a new live demand model.
- Power Down 9514 had physical export evidence but no supplier baseline
  or monetary award. Do not manufacture credit. The solar shadow had no
  surplus and no independently verified mode readback or rollback.

## Acceptance and monitoring, not new development

- Alpha9.319 complete overnight and simultaneous EV/house/battery acceptance.
  Explicit Intelligent dispatch worked on 14 December; dedicated sensor-only
  path and fallback remain targeted acceptance cases.
- Routine household residual import is normal inverter regulation; reopen only
  on evidence of incorrect KEMS intent or sustained unexplained operation.
- Previously accepted 15% deliberate export and 10% household floor, 7 kW DNO
  cap, normal Happy Hour/Power Down, shared cheap policy, and EV protection
  are not new features. Preserve safety regression tests. Configured 18.4 kW
  import is user-declared, not independent electrical certification.
- Financial gaps without independent evidence are retained and labelled.
  No fabricated energy, prices, supplier awards, or completeness.

Deferred: zero-downtime/hot reload and separate engine architecture.
The installation gate remains 06:00–06:30 Europe/London with safe-first
deferral during protected energy activity. No forced restart.

---

## Archived v0.6–v0.7 roadmap


## 0.6.0-beta1 — stable read-only baseline

- Observe, Learn, Advise, and Simulate
- KH7 7kW paced export and home reserve
- fixed 12p export and Power Down planning
- ROI/lifetime accounting and corrected dashboards
- main-branch rollback point

## 0.7.0-alpha2 — validated scenario fixes

- Power Down EV blocking
- Island conservation threshold separated from emergency floor
- Low-SOC outage runtime correction
- Explicit virtual scenario input diagnostics
- Safer Control Lab dashboard controls

## 0.7.0-alpha1 — pre-installation Control Lab

- hardware-independent command planning
- Observe / Simulate / Shadow / blocked Control modes
- virtual normal, solar, cloud, high-load, Power Down, outage, EPS-overload, and unstable-grid scenarios
- whole-house island solar-first routing
- stale-data, emergency-stop, EPS, reserve, and grid-restoration safeguards
- interactive Home Assistant lab controls
- no real hardware writes

## Next control alphas

- discover commissioned KH7 read/control capabilities
- map supported FoxESS work-mode, SOC, charge-period, and export-limit controls
- add a verified command audit log and per-command read-back
- add grid/EPS source discovery from the installed inverter
- replay longer recorded load/solar days in accelerated tests

## Installation day — 17 August 2026

- verify Modbus readings, units, signs, DNO/EPS limits, and grid/island state
- run real readings in Shadow mode
- enable one command family at a time after read-back verification
- perform a controlled whole-house outage test with the installer

## Stable 0.7 release

Only after one successful overnight charge, daytime self-use/export cycle, grid restoration, safety-stop test, and preferably a real Power Down session.
