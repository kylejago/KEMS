# Alpha9.269 development and release qualification

This versioned release candidate is prepared for review only. Merge, publication and installation require the user's explicit approval. Physical acceptance is separate from software validation.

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
- [x] Reviewed active idle-policy handover and genuine release paths; preserve the original external baseline and require separate physical readback. Installed transition qualification remains open.
- [x] Share the independently verified 100% hardware floor readback path for overnight and authorised Happy Hour holds.
- [ ] Verify discharge hold persists until cheap authority expires independently of charge completion. At 11:56 request zero, desired discharge zero until 12:00:25, but diagnostic last write 11:56:31 Self Use/10%; physical mode during final minutes unproven.
- [x] Happy Hour EV boost requires current independent 100% MinSOC hold, including Self Use when battery charge is zero; conservative prospective CT/load/EV cap and persisted pre-write mode ownership. Validation pending.
- [x] Independent passive KH_133 native inverter-state read-only poll evidence, separate from BMS/charge proof; persistent Off Grid/EPS latch and native continuous on-grid recovery; prompt transition refresh and final physical dispatch veto after all event overlays. Validation pending.
- [x] Shared native-outage and idle-household Ohme pause ownership, independent zero-power proof, persisted delayed recovery and Happy Hour interlock implemented and unit-tested.
- [ ] Qualify real native register availability, Ohme stop/readback latency and physical outage/recovery. Preserve existing supplier authority, Power Down priority and site/export/floor limits.
- [x] Full software regressions passed before release packaging (3,130 tests).
- [ ] Installed physical acceptance, including native grid transfer and Ohme latency.

## Workstream 2: digital twin and Agile planner

- [x] 29 November 22.3-point completed/active display jump traced to mixed 72% settled twin and 96.849% same-scan physical lower-bound anchors. Prevent cross-authority backcast, retain original model history and expose unresolved boundary; clear stale backcast claims from completed physical reward rows. Validation pending.
- [x] Identified normal Agile routing being passed into the current reward-hour shadow comparison. Use separate model SOC and model load/PV for forward reward-hour outcome; keep historical model and physical settlement unchanged.
- [x] Correct canonical Agile day replay for exact independently joined elapsed reward windows; separate model charge/consumption budget, carry model SOC through the next paid slot and include date-specific booking identity in cache keys. Preserve exact model reward routing through slot publication.
- [x] Preserve exact independently joined booking identity in durable model-only archive, seed from existing ROI booking history, reopen retained historical days on changed identity, and expose separate completed-hour modeled refund preview.
- [ ] Verify actual 29 November retained replay inputs and subsequent live SOC continuity after installation; preserve original observations. Qualify full historical reanalysis performance. Supplier settlement/EV discount attribution deferred.
- [x] Current-day booked Happy Hour forecast overlay now receives explicit canonical model house/PV inputs while retaining null settlement fields; incomplete slots remain visible. Exact-head validation at 1b977d9 passed.
- [ ] Two of four completed reward half-hours have incomplete energy balances. Separate reporting from physical dispatch.

## Workstream 3: autonomous financial reconciliation

- [x] Preserve automatic supplier recovery, retained price coverage and no recurring manual CSV requirement; no changes to the existing recovery implementation.
- [x] User accepts labelled estimated credits; supplier settlement and unverified financial corrections deferred. 29 November receipts 8.245 + 5.985 kWh, estimated £5.11, complete coverage, included ROI.
- [x] Review gas quarantine and period-specific provider conversion evidence. Retain CSV-first supported provisional estimates; unverified historical corrections deferred.

## Workstream 4: cleanup and testing

- [x] Release-scope review: keep shared cheap-rate owner, separate physical and model proof and existing guard paths. Do not remove legacy code or integrations without dependency proof; broader refactor deferred.
- [x] Prepare versioned manifest, changelog, README, coordinated bundle and exact-version regressions.
- [ ] Confirm exact candidate CI before approval; do not merge or release without explicit approval.

Validation at 1b977d964102d20d457f22e9f32a0768a8bc836e: Validate, HACS and hassfest passed; 3,078 Python 3.14 tests passed. Further provider provenance and repeat-publication regressions added on the following commit require fresh validation.

Initial shared-policy extraction is an incremental implementation, NOT a completed rewrite. All authority checks and telemetry provenance remain separate until reviewed. The historical development entries below record the incremental work; the candidate manifest is now versioned 0.9.0-alpha9.269.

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

## 29 November continuation — reward boundary and evidence

- Recheck independently joined current reward-hour authority immediately before FoxESS and Ohme command stages. Expired authority revokes reward charging/boost and requests a fresh scan; preserve existing rollback. Added exact-hour boundary regression for full-battery grid hold and fresh next-hour ledger.
- Correct forward shadow reward outcome with separate model SOC and load/PV, not the physically constrained live charge target. Missing model inputs remain unknown. No historical replay or settlement rewrite.
- Completed physical reward rows now retain source-energy components and signed balance residual without changing the absolute tolerance. Preserve exact independently confirmed code-less windows; missing meter evidence clears previous diagnostics. Two historical incomplete balances remain unresolved; raw diagnostic materialization was unavailable, so no numerical repair was attempted.
- Financial review: PR #558 is already merged in Alpha9.268; bounded automatic interval recovery remains intact. Supplier account settlement ingestion and safe reward/EV overlap attribution are still outstanding. Do not infer settlement from estimates or require recurring manual CSVs.
- Gas review: retain quarantine of conflicting automatic gas conversion/volume evidence; historical calorific-value corroboration alone does not qualify current supplier conversion or settlement. No automatic financial rewrite.
- At code revision `1653a569ef8380daec068acc9874232fcb8b4930`, all three workflows (Validate, HACS, hassfest) completed successfully, including 3,110 Python 3.14 tests, Black/Ruff, HA import smoke, syntax and ESPHome validation. This documentation-only follow-up requires its own exact-head checks. Physical acceptance, general rollback provenance, unresolved reconciliation, cleanup and release metadata remain open. No merge, publication or installation.

## Additional installed Alpha9.268 start-of-reward evidence

- 29 November 10:01:38 coordinator snapshot: confirmed reward Force Charge, 7 kW requested, observed MinSOC 100%, EV unplugged. Captured previous Back-up/100% baseline corroborates the pending rollback investigation; it does not establish who originally set it.
- At 10:02:14 the same-poll grid import 8.092 kW, PV 2.151 kW, load 2.083 kW and battery charge 7.702 kW leave a positive 0.458 kW residual. This is consistent with possible conversion losses or measurement boundary differences; it is not proof of the cause or a calibrated loss model. Keep existing half-hour balance tolerance and physical uncertainty until time-aligned histories are available.
- Corrected gas observations for 26 November total 33.49 kWh versus CSV 33.5765 kWh; earlier raw observations include conversion factors near 277 kWh/m3. Preserve raw conflicts and separate provisional formula-consistent observations; do not globally replace the calorific value or promote estimates to billed settlement.
- The six reattached history CSVs and prior end-of-hour JSON were not accessible as raw files in this session. No half-hour replay or financial correction was performed from missing files.
- All three workflows passed on documentation revision `eec2492fc3c927689afcf434ca761307f0c16a3b`. This additional documentation-only commit requires fresh exact-head checks. No merge or release.

## 29 November 15:36 diagnostic and eight readable history exports

- Cumulative history values at 10:00, 10:30, 11:00, 11:30, 12:00 UTC: physical SOC 71/77/85/93/99%; observed import 46.7/50.7/54.9/58.6/60.9 kWh; FoxESS battery charge 36.7/40.4/44.2/47.5/49.7 kWh; discharge 13.5/13.6/13.6/13.6/13.6 kWh; observed PV 1.8/2.5/3.2/4.0/5.0 kWh; observed export 4.5/4.6/4.6/4.6/4.6 kWh; whole-home (includes gas) 26.192/27.292/28.292/29.292/30.292 kWh. Last known change at or before each boundary, not interpolated. Gas accumulator identical in start and afternoon diagnostics. Approximate residuals -0.1/+0.1/+0.2/+0.1 kWh, net +0.3 kWh. These are rounded, mixed-source cumulative counters (including derived KEMS values), not independent synchronized power or supplier settlement. Do not use these to overwrite rejected half-hour flows or relax tolerance. They corroborate the saved import receipts (14.230 kWh, estimated 510.612244 pence) and substantial charging.
- Desired mode changed Force Charge at 10:00:38 and Self Use at 11:56:31; physical SOC reached 99% at 11:56:31; charge counter last increment 11:56:29 before noon, import last increment 11:57:35; discharge counter last increment at 10:00:59 (0.1 kWh) before remaining unchanged through noon, next increment 12:03:08. Does not prove continuous physical 100% MinSOC or zero sub-resolution discharge. Only desired mode history supplied, not register history.
- At 15:36 physical SOC 93%, settled twin 66.5% (-26.5 pp), actual charge counter 50.3 kWh vs twin daily charge 36.98 kWh (13.32 kWh difference). At 49.28 kWh nominal capacity, 26.5 pp is approximately 13.06 kWh stored-energy equivalent; corroborates missing reward charging in replay, not an exact reconciliation (efficiency, discharge and starting SOC differ). All four reward shadow rows had zero model charging and model battery-to-home averages 1.089/1.057/0.805/0.550 kW despite charge targets 7/7/5.998/4.467 kW. The forward shadow comparison fix does not by itself repair historical settled replay.
- Normal paid export resumed by 15:30:45 desired Feed-in First, 15:36 backend observed MinSOC 15%, 5.331 kW authorised battery export vs 1.081 kW snapshot CT export. Rounded export counter rose only 0.1 kWh between 15:30 and 15:36; measured delivery below desired during this sample, actual cause unproven. Review command/readback and sustained matched intervals, not increased export authority.
- Automatic import recovery added 48 intervals for 28 November and still has zero missing priced days in retained complete coverage; export published only through 27 November, within publication allowance. Raw gas remains quarantined, provisional corrected observations remain separate. No historical or financial writes authorised by this analysis.

## Canonical digital-twin reward replay continuation

- The active `agile_day_with_deadline` numerical replay previously branched only on regular cheap tariff evidence. Export-only settlement could not credit the missing reward-hour charge. Added independent reward replay within the canonical per-interval energy calculation, not a post-hoc physical-SOC adjustment.
- Only exact independently joined elapsed one-hour windows, including code-less confirmed windows, enter the model. Reject overlap and duplicates; keep the source records immutable. Model reward import allowance is separate per hour, with model load/PV, charge efficiency, own SOC, battery/inverter power, 5 kW EV cap and 0.75 kW site headroom. Require continuous model coverage from the hour start; split short observed pairs at reward boundaries, do not fabricate coverage of a missing section. A stale or incomplete model section cannot grant further reward charge. Power Down keeps priority.
- Carry stored energy into subsequent paid dispatch and use the same day-local window identity for both historical cache lookup and evaluation. No physical battery SOC, measured charge target or physical reward-import ledger consumption is substituted. The model's gross import valuation remains separate from the as-yet-unimplemented estimated model refund/net financial attribution; no supplier credit or actual historical ledger is rewritten.
- Preserve exact replay-owned model house/PV/grid-to-battery routing through half-hour publication instead of the legacy display estimator inferring stored charge from paid grid import. Separate physical completed reward flow validation remains unchanged.
- Two-hour synthetic replay regression at 49.28 kWh capacity, 71% starting model SOC, 7 kW maximum input and 95% charge efficiency stores 13.3 kWh under complete coverage and carries SOC through subsequent paid self-use; this is not a claim to reproduce the actual 29 November physical trajectory or historical financial settlement.
- At revision `22b5c2ff6847d1923f1c299b6762b2d02d226f13`, 3,121 Python 3.14 unit tests, HA import smoke and syntax passed; Black reported formatting of two test assertions. At `003092bf3fed707e7d7a4c99a1333c992fafaaa4`, the full unit, validation (including Black/Ruff), import smoke, source syntax, HACS and hassfest jobs passed; ESPHome was still running when checked. The later slot-routing changes require their own exact-head checks. Remaining blockers include actual replay coverage, durable historical joined-window retention, model refund overlap/account settlement, gas, physical handover/outage qualification, cleanup and release packaging. No merge or publication.

## Durable reward replay and financial separation continuation

- The short physical import ledger still retains its original seven-day/1,500-sample limits. A distinct persisted model-only booking identity archive retains exact supplier-joined elapsed hours beyond physical evidence expiry and across a CT rebind. Migrate existing ROI joined-event provenance and prior physical-window identity, never actual/estimated credits or metered kWh. No archive identity enters live authority. Failed durable saves roll back the newly added archive entries. Reject advertised or aggregated windows.
- Historical replay reopens retained already-computed days when exact joined-hour keys differ from persisted daily summary. Exact booking identity remains in cache inputs. Missing history remains missing; do not invent charge or backfill source observations. Full retained-history reopen performance and actual installed replay coverage are not yet qualified.
- Add separate conservative model refund preview for complete modeled hours, capped to the modeled 16 kWh allowance and the observed interval rate. Withhold a whole hour when EV overlap or EV status, cheap-tariff overlap, rate freshness, or continuous model coverage is unresolved. Gross model accounting and actual supplier/ROI ledgers are not changed. The independent net preview follows reconciled gross export valuation; it is not a settled account credit or the headline financial total.
- Preserve the canonical reward-covered model slot from incompatible legacy shadow export reconciliation, including mixed-boundary slots. Ordinary paid-period export settlement still adjusts model SOC independently. Added regression for stale reward-hour export and paid-period SOC debit.
- At `41e90db82ae70f50a100f4f979a2c36041d3b3f7`, all three workflows passed, with 3,123 Python 3.14 tests, Black/Ruff, HA import smoke, syntax and ESPHome. Subsequent migration and settlement preservation require exact-head validation. The ROI booking archive migration adds no new supplier account permissions.
- Actual account-credit ingestion remains open: the installed local supplier interval recorder has no authenticated account-credit source. Do not match payment amounts/dates as proof of individual settlement, or globally apply a historical gas calorific value. Confirm period-specific gas evidence and retain raw quarantine. Live FoxESS/Ohme qualification, general rollback review, historical replay performance, actual financial overlap, cleanup and release metadata remain outstanding. No merge or release.

## 29 November — estimated credits accepted and cheap-period handover

- User accepts existing estimated Octopus credits where actual supplier settlement cannot be confirmed. Supplier account-credit ingestion is deferred, not an Alpha9.269 release blocker. Keep all estimates labelled, preserve existing receipt deduplication and don't invent supplier confirmation or apply a second credit. Model refund remains a separate conservative preview; unresolved tariff/EV overlap remains visible.
- Reviewed idle paid-policy handover now covers valid original Self Use or Back-up baselines (10–100% floor and bounded stored paid settings). A confirmed finished/connected EV may use the normal 15% reserve only; fresh zero power and all existing safety and event vetoes remain required. A genuine release retains original external settings, and an explicit restore request cannot take the handover shortcut. Require a distinct physical readback before clearing pending restoration.
- Check resolved regular overnight end using timezone-aware absolute instants at the hardware boundary. A stale regular-window plan cannot initiate Force Charge after its known end, including when the power-number or mode service crosses the boundary. A reviewed owned charging mode may transition to Self Use retaining the protective floor; request a fresh scan rather than invent paid-period control. Existing no-write EV hold on lost readiness remains unchanged. No new write authority is created by expiry. An outage-owned EV cannot resume on an expired regular cheap snapshot. Independent extra Intelligent slots and joined reward windows retain their own gates. Tests cover 05:30 boundary, summer-time comparison, extra-slot exclusion and command order; actual latency/readback remains to be qualified.
- All workflows passed at `f4b8c0a884e2dfe1be1cb0f04e830ad531c1821e` (idle handover). Subsequent expiry revision had 3,129 tests pass and one pre-existing source-contract assertion fail due to a changed rollback predicate spelling, plus Black whitespace; preserve the original protective-floor predicate and include expiry in its rollback exclusion. Corrected revision awaits exact-head CI.
- Gas estimates remain separate from raw quarantine and actual settlement. No global calorific value or historical ledger correction. Remaining software work: final expiry validation, review gas provenance/recovery, release-scope cleanup and metadata. Live outage/charger latency, hardware transition and historical replay performance/coverage are explicit installation qualification items, not evidence that has already been obtained. No merge or publication.

## Frozen Alpha9.269 release candidate

Software baseline `28e9c289faac71e4ca9a994ee975a4bbe08aeb3a`: all three workflows succeeded, including 3,130 Python 3.14 tests, Black/Ruff, HA 2026.11.3 import smoke, syntax and ESPHome compilation. Packaging changes bump the manifest to 0.9.0-alpha9.269, add the changelog and operating limitations, update bundle maintenance reason and release identity tests, and test actual manifest-driven bundle rendering. Panel, property web, Pi and public web versions remain unchanged. The main-only publisher still requires exact merged-commit Validate/HACS/hassfest before tagging and attaching the checksummed bundle.

Release scope is frozen. No new financial provider, retrospective ledger rewrite, gas conversion method, unsupported hardware authority or broad legacy deletion. Supplier-confirmed credits and exact historical balance reconstruction are deferred; estimates remain labelled. Native grid witness is optional and reviewed-version-specific; a cloud charger pause is not a hardwired EV isolation mechanism. Do not induce an outage for testing. Use the existing guarded maintenance window (06:00–06:30 local, backup and energy blockers); preserve current settings and original observations. After approved installation, inspect diagnostics for safe regular-window handover, verified 100% protective hold during authorised cheap supply, normal paid reserve, independent reward replay and scan latency. Qualify native register and real Ohme response only from safe actual evidence. These checks are not claimed to have happened on the candidate. Final exact-head software validation and user approval are separate from physical acceptance.
