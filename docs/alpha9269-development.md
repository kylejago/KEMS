# Alpha9.269 development — draft only

This branch is not authorised for merge, publication or installation.

## Workstream 1: shared cheap-rate controller

- [x] Extract common authorised whole-bus grid-hold intent and charge setpoint site cap; wire regular overnight and Happy Hour hold paths to it.
- [x] Apply the same 5 kW EV-active battery charge ceiling and minimum 0.75 kW reserve to the Happy Hour physical charge calculation; retain separate verified reward-hour authority and headroom.
- [x] Reuse independently fresh, matching same-device voltage/current measurements when the direct battery-power report is unchanged; preserve original raw ages and reject contradictory, stale or cross-device pairs. Exact-head validation at 1b977d9 passed.
- [x] Draft passive KH_133/Modbus 1.16.0 full-poll witness with exact entity/registry identity, complete read-only register cohort, two consecutive successful callbacks, independent BMS check and bounded acquisition age. No new register reads or writes; raw report timestamps retained. Tests/real-device qualification pending; other versions retain original behavior.
- [ ] Validate native poll witness against actual integration lifecycle and field behavior, and complete common physical hold qualification.
- [x] Share one independently joined, exact current reward-hour authority across charging, household hold and automation, and do not overwrite normal dispatch with an unverified forecast. Validation pending.
- [x] Replace whole-hour average live charge taper with a conservative three-minute headroom and remaining reward-energy bound (reserve household/EV demand and retain meter margin); local BMS remains in charge. Validation pending.
- [ ] Investigate 29 November second-hour taper: requested 7 kW first hour, then 6.371 kW at 11:00 and zero at 99% at 11:56. Physical charging about 7.7 kW first hour. Distinguish AC setpoint, DC power, BMS limits and overly conservative headroom. Never bypass BMS.
- [x] Prevent the observed Back-up/100% pending rollback from overriding independently authorised, EV-unplugged paid-daytime Self Use. Retain genuine external release baseline, validate paid register limits and require distinct pre-write readback before clearing pending state. Exact-head validation at 1b977d9 passed.
- [x] Persist pending physical restore across restart, retaining original baseline and requiring reviewed readback. Regression validation pending.
- [ ] General rollback provenance and true-release paths need further review; do not assume the external baseline was KEMS-owned without evidence.
- [x] Share the independently verified 100% hardware floor readback path for overnight and authorised Happy Hour holds.
- [ ] Verify discharge hold persists until cheap authority expires independently of charge completion. At 11:56 request zero, desired discharge zero until 12:00:25, but diagnostic last write 11:56:31 Self Use/10%; physical mode during final minutes unproven.
- [x] Happy Hour EV boost requires current independent 100% MinSOC hold, including Self Use when battery charge is zero; conservative prospective CT/load/EV cap and persisted pre-write mode ownership. Validation pending.
- [x] Independent passive KH_133 native inverter-state read-only poll evidence, separate from BMS/charge proof; persistent Off Grid/EPS latch and native continuous on-grid recovery; prompt transition refresh and final physical dispatch veto after all event overlays. Validation pending.
- [ ] Common EV permission and immediate outage handling: actual Ohme pause/zero-power proof and shared writer ownership still needed; native register must already be polled by upstream, device qualification remains outstanding; confirm actual Ohme capabilities and preserve supplier authority, separately verified EV-only tariff, Power Down priority, 14.5 kW site and 7 kW DNO limits, 10% household and 15% export floors.
- [ ] End-to-end regression tests and physical acceptance.

## Workstream 2: digital twin and Agile planner

- [x] 29 November 22.3-point completed/active display jump traced to mixed 72% settled twin and 96.849% same-scan physical lower-bound anchors. Prevent cross-authority backcast, retain original model history and expose unresolved boundary; clear stale backcast claims from completed physical reward rows. Validation pending.
- [ ] Investigate actual twin replay divergence independently of display fix. No retroactive physical SOC or settlement correction without evidence.
- [x] Current-day booked Happy Hour forecast overlay now receives explicit canonical model house/PV inputs while retaining null settlement fields; incomplete slots remain visible. Exact-head validation at 1b977d9 passed.
- [ ] Two of four completed reward half-hours have incomplete energy balances. Separate reporting from physical dispatch.

## Workstream 3: autonomous financial reconciliation

- [ ] Preserve complete retained price coverage, automatic supplier recovery and no recurring manual CSV requirement.
- [ ] Supplier-settlement verification and safe dated financial correction including reward overlap; do not treat estimates as settlement. 29 November receipts 8.245 + 5.985 kWh, estimated £5.11, complete coverage, included ROI.
- [ ] Review gas quarantine and remaining autonomous reconciliation.

## Workstream 4: cleanup and testing

- [ ] Review active backlog and remove obsolete code only after verifying no live dependencies.
- [ ] Run full Python/HA validation and document exact results; do not release without explicit approval.

Validation at 1b977d964102d20d457f22e9f32a0768a8bc836e: Validate, HACS and hassfest passed; 3,078 Python 3.14 tests passed. Further provider provenance and repeat-publication regressions added on the following commit require fresh validation.

Initial shared-policy extraction is an incremental implementation, NOT a completed rewrite. All authority checks and telemetry provenance remain separate until reviewed. The branch retains the installed manifest version until release scope is agreed.

## 29 November continuation — grid transfer

- All three validation workflows passed on `0c6a9b3ab410eb4eaf74ac294bfc346c4b44cb04` (prior to the changes below).
- The recovery floor now remains monotonic when a delayed Off Grid/EPS sample follows a later telemetry loss or restart. Added regressions for delayed and repeatedly cached native evidence.
- The existing idle-household Ohme writer in `ohme_idle_household_bridge.py` is owned by `FoxESSControlBackend`; its normal scan respects grid/island vetoes, but shutdown previously supplied `keep_paused=False`. Both shutdown paths now retain an owned pause during a latched physical grid transfer, with regression coverage.
- This is not the physical outage pause implementation. Happy Hour Max charge and the idle-household pause still have separate ownership stores; coordinate these before adding a new outage command, and require independent zero-power proof and qualified recovery. Do not interpret service acceptance as physical isolation.
- New regression tests and exact-head CI remain to be verified; no publication or installation authorised.


## Native outage charger control continuation

- The existing idle-household bridge owns the native-grid outage pause. It is
  invoked before forecasting and reporting in live control mode on the reviewed
  charger binding. It persists the obligation before sending the command;
  service acceptance is not proof of zero charger load.
- Happy Hour boost/restore and shutdown paths cannot override that owner or
  the native grid veto. Existing external pauses are not claimed as KEMS-owned.
- Automatic resume requires a confirmed cheap period, fresh positive native
  on-grid evidence, a safe current plan, and verified 100% FoxESS floor.
  Distinct post-pause zero-power reports are required for the initial resume.
  A delayed resume command retains persisted ownership, and loss of safety
  cancels that request and reasserts pause. A previously paused baseline is
  preserved; a manually forced Max charge is not automatically reinstated.
- This is a software safety action, not a hardwired transfer interlock.
  Real Ohme command/readback latency, native register availability and outage
  operation remain to be qualified on the installed system.
- At revision ca9b9ab518e9c74da3aefca9498bd86fe20744fb, 3,106 Python 3.14
  unit tests, Home Assistant import smoke, source syntax, HACS and hassfest
  passed. Black reported two overlong lines; subsequent formatting fixes
  require exact-head validation. Other workstreams remain open.
