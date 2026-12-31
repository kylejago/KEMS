## 0.9.0-alpha9.332

- Compare recent non-EV median demand on unseen days. Use qualified short-horizon profiles with live demand and uncertainty protection. Speed up price-ranked Agile allocation.
- Refresh at the confirmed EV tariff deadline and distinguish fresh post-window power from older readings.
- Show matched Live and No KEMS dates, exclusions and recovery sources in diagnostics. Reuse complete supplier days and recover missing native financial components on a copy. Group pending rewards by missing evidence without changing settlement.

## 0.9.0-alpha9.331

- Show matched Live and No KEMS days alongside the full recorded Live net. Keep incomplete savings separate.
- Recover missing tariff evidence from retained Happy Hour meter samples. Separate mixed settlement and identify pending Power Down events.
- Rank household forecasts on independent validation days for reporting. Index Agile historical statistics by local day and support numeric timestamps. Dispatch and hardware limits unchanged.

## 0.9.0-alpha9.330

- History and Compare use responsive sections with Live first. History now uses the matched household no-system baseline and separates gross and adjusted savings. Missing coverage withholds savings. Preserve strategy data for existing consumers and keep control, bookings and settlement unchanged.

## 0.9.0-alpha9.329

- Allow up to four independently confirmed one-hour Christmas Day rewards on 25 December 2026. Compare split schedules using forecast battery headroom and export rates. Require two explicit tokens per new hour and keep normal weekend limits, physical preparation and per-hour accounting unchanged.

## 0.9.0-alpha9.328

- Keep existing overnight battery charging through a narrow EV reading excursion only with fresh, aligned house and grid corroboration. Preserve the site ceiling, reserve and discharge guards.
- Split non-full zero targets by measured delivery. Add compact import coverage, Agile budget, Intelligent source, forecast, solar, reward and scan timing evidence. No tariff, settlement or export authority changes.

## 0.9.0-alpha9.327

- Retain a bounded portion of measured battery charging where fresh CT demand supports the EV draw. Reserve a full additional EV ramp plus the discrepancy and preserve the import ceiling, hold and discharge protections.
- Separate battery-full holds from other overnight zero targets. Keep recent meter readings, source ages and sampled delivery in each retained half-hour.

## 0.9.0-alpha9.326

- Add a compact diagnostic projection, offline comparisons, focused test groups and a persistent development handover. Preserve full diagnostics and all existing control protections.
- Retry eligible network checkout failures once and verify published bundle bytes, checksum, version and tag against the validated commit.

## 0.9.0-alpha9.325

- Use the resolved, fresh whole-home Intelligent dispatch lease in Agile rolling allocation and routing, including confirmed supplier pre-start and qualified measured fallback. Never extend expiry or infer a dispatch from raw Ohme state.
- Bound small included EV/house-load inconsistencies using only existing measured battery charging, coherent fresh inverter evidence, full EV ramp reserve and independent CT/load ceilings. Preserve overload, stale/contradictory input, start-transition, tariff expiry and fixed capacity gates.
- Separate shadow desired-command safety, simulated cheap-period discharge and measured grid/battery evidence; retain guard inputs and independent sample status counts. No inferred physical battery export or changes to settled accounting.
- Compare a weekday/weekend non-EV household forecast candidate on the same chronological holdout and show remaining evidence requirements; no live forecast promotion. Identify missing reward settlement evidence and apply the existing physical grid-transfer veto to advisory solar readiness. Keep solar mode writes disabled.

## 0.9.0-alpha9.324

- Reconcile the final total-discharge shortfall against the reserved AC household allowance and selected-slot household profile when both ledger identities match. Do not release any reserve or change the physical export guard.
- Report why EV-separated household sample intervals were excluded, and compare a prior-data-only independent household demand candidate against the existing forecast on the same qualified holdout. No live forecast promotion.
- Tighten advisory solar pilot readiness against active Intelligent dispatch and stale or nonzero EV power. Independent KH7 mode and restoration evidence remain mandatory.
- Expose existing physical Power Down evidence and its unresolved supplier baseline reason in the recovery queue without valuing unconfirmed rewards.

## 0.9.0-alpha9.323

- Recognise a fresh Charging/zero-power Ohme start as a pending EV only during an independently confirmed supplier dispatch. Never qualify Ohme-only fallback, extend the dispatch deadline, or allow battery Force Charge during uncertain EV draw. Keep physical replacement, grid and overload gates.
- Add separate, reporting-only household demand validation with explicitly proved EV inclusion/exclusion or fresh idle observations and bounded paired sample intervals. Preserve the original forecast and all live reserve calculations; expose independent coverage and chronological holdout separately.
- Keep Alpha9.322 replay, source registration and runtime startup checks. No new solar mode authority or changes to physical capacity, settlement or updater.

## 0.9.0-alpha9.322

- Replace the Alpha9.46 forecast method monkey patch with an explicitly injected retained daily solar counter on the production recorder. Preserve direct-counter and integrated fallback behaviour and run the real recorder in HA regression checks.
- Stop legacy free-event net routing from treating paid Intelligent daytime cheap slots as Happy Hour. Require zero-price projection inside a joined hour and preserve canonical reward-model routes. Invalidate old calculated replay cache, not raw energy or supplier ledgers.
- Share registered Intelligent sensor discovery with low-frequency event refresh, including changed dispatch details. Keep existing qualification, freshness, explicit-off veto and import/export safeguards.
- No new solar work-mode writes, forecast reserve authority, or restart architecture changes.

## 0.9.0-alpha9.321

- Repair Alpha9.320 startup regression by forwarding the local timezone through the installed Alpha9.46 daily-solar forecast wrapper, preserving authoritative daily solar totals.
- Make failed-first-refresh shutdown safe when coordinator data is absent: retain ownership, issue no FoxESS restore or Ohme resume, and continue other cleanup. No normal shutdown or live dispatch policy change.
- Exercise the actual installed forecast wrapper with retained history and both absent-data shutdown paths against real supported Home Assistant APIs in release validation.

## 0.9.0-alpha9.320

- Reuse the existing matching native physical witness and finite-number helper in solar pilot readiness. Expose non-mode prerequisites and raw/native evidence basis; retain explicit independent mode and restoration blockers, with no new inverter writes.
- Reject same-day lookahead, stale power and unobserved gaps in forecast validation, use actual local day length, and compare solar providers and bounded correction candidates on identical chronological holdout days. Reporting only; no live forecast or reserve change.
- Consolidate roadmap into actual development versus accepted behaviour and evidence-limited monitoring. Keep restart architecture deferred and preserve all Alpha9.319 control changes.

## 0.9.0-alpha9.319

- Stabilise confirmed regular/Intelligent cheap charging: accept up to 75 W measured EV nominal deviation with full measured demand accounted for, not a charger rating or site limit increase. Separate the CT full-ramp bound from explicitly added EV load operands; allow native-poll incremental reserve only when the entire acquisition is within the existing 15-second EV alignment bound. Preserve unknown membership caution, stale/contradictory input and measured overload vetoes, whole-bus MinSOC hold, expiry and physical command gates. No forced-charge dwell through safety vetoes or tariff settlement changes.

## 0.9.0-alpha9.318

- Hotfix: accept fresh same-config-entry Intelligent planned-dispatch sensor with general slot on when explicit dispatch attributes are absent. Confirmed primary routes no longer depend on Ohme plan retrieval or sampled allowance, including connected smart-charge pre-start. Preserve explicit conflicting evidence vetoes, fresh EV and whole-home declaration gates, physical protections, and conservative measured Ohme-only fallback. Sensor-only leases expire at the earlier of the half-hour boundary or evidence freshness deadline; no exact dispatch end or supplier settlement is inferred.

## 0.9.0-alpha9.317

- Hotfix: a fresh explicit active Octopus smart-charge dispatch uses the existing shared cheap-period route even when the conservative sampled allowance is exhausted or uncertain. The allowance remains visible, not supplier-verified; incomplete primary dispatch details and Ohme fallback retain the existing cap. No change to physical protection, pre-start evidence requirements, expiry or settlement authority.

## 0.9.0-alpha9.316

- Evaluate connected idle EVs before charging, require a fresh supplier smart dispatch and corroborating Ohme plan for pre-start qualification, and preserve the sampled allowance and physical interlocks.
- Corroborate missing primary dispatch details only with the same-entry dedicated planned dispatch sensor and exact active Ohme plan; explicit conflicts remain vetoes.
- Capture bounded restart-local coordinator scan observations for household import review rather than relying on five-minute ledger samples.
- Correlate date-specific gas conversion and complete bill periods; add observed tariff states to historical discrepancies and skip external household probes outside reference bounds. No historical settlement or ledger changes.

## 0.9.0-alpha9.315

- Correlate rejected historical demand by exact reason combinations, review bounded external observations within native gaps, and expose exact supplier charge/native tariff disagreements without weakening accounting gates.
- Add recent household import paired-observation review; distinguish repeated observations from insufficient evidence, with no new control authority.
- Join only contiguous same-night observed 20–80% and 80–100% charging blocks for a chronological combined shadow holdout. No extrapolation or capacity changes.
- Expose dated corroborated gas conversion candidates and unmatched reward totals. No new settlement authority.

## 0.9.0-alpha9.314

- Study observed 80% to first reported 100% overnight completion with bounded power/SOC observations, chronological holdout and no live authority. No extrapolation across gaps or inference of capacity or efficiency.
- Separate rejected observation duration from uncovered historical demand duration without changing baseline qualification. Count numeric counter decreases spanning unavailable observations separately; no backfill authority.
- Reuse unchanged rolling-plan SOC reporting and timestamp inputs within each calculation; retain every state-mutating publication and physical budget check.

## 0.9.0-alpha9.313

- Use one exact historical replay lookup in the production settled-midnight rollover owner; apply the latest settled seed to isolated results on hits and misses. Preserve full fingerprint checks, successor fallback, live/projection behaviour and sequential SOC carry.
- Evaluate a mid-SOC empirical sampled-charge response using chronological training and the last two distinct nights as holdout. No capacity, efficiency, full-charge timing or live control authority.
- Distinguish unavailable counter states from observed numeric decreases without authorising backfill. Expose independently bracketed house observations blocked by native history or tariff/EV proof; no unsupported demand restoration.
- Share the synchronous exact-write guard between the three live publication wrappers; all state mutation and publication order remain intact.

## 0.9.0-alpha9.312

- Consolidate the canonical midnight SOC/boundary preparation with historical cache lookup and evaluation. A historical batch now verifies the exact prepared inputs once; standalone lookups use the same boundary and previous-day SOC seed. Unknown comparison owners, live/future replay and exact full SHA-256 validation are preserved.
- Reconcile rounding of supplier half-hour charges at low consumption against the independently retained native tariff, rather than treating an unstable charge/kWh quotient as a rate discrepancy. Preserve actual supplier costs and all EV, tariff freshness, demand coverage and reward gates. Expose nonexclusive rejected durations by cause.
- Add local bounded battery power/SOC and lifetime-counter comparison against independent supplier-day totals, without extrapolating missing samples or approving a new model, backfill, reward credit or physical command.
- Explicitly preempt discretionary solar-routing shadow candidates during an active Happy Hour window even when charge authority is withheld. No live solar mode switch or safety limit change.

## 0.9.0-alpha9.311

- Accept an optional local high-resolution household power state reference, tied to the configured source. Only bounded adjacent observations can restore missing house power in independent supplier-day baseline replay; retained EV membership, tariff and native interval bounds still apply. No historical live-control or native ledger edits.
- Expose reversible revised complete-day gas reporting values when all conflicting readings are bounded, their totals reconcile, and the supplied dated bill period corroborates the CSV. Keep original readings and settlement exclusions.
- Defer full binary encoding of restored historical Agile cache entries until needed. Exact SHA-256 validation, sequential SOC carry and live planning unchanged. No claim of steady-state performance improvement without live measurements.

## 0.9.0-alpha9.310

- Compare dated gas bill periods with local CSV and retained meter-day totals. Preserve missing half-hours and distinguish a rounded bill-total match from complete interval coverage. Keep billed cost as a separate reference, never distribute it across missing days or change ROI.
- Qualify same-day calorific-value candidates against all matched nonzero provider volume and CSV energy pairs with minimum evidence and per-interval residual checks. No extrapolation into another date or automatic conversion setting change.
- Require exact independent baseline half-hour coverage as well as complete day coverage; expose missing and rejected slots. Skip replay when no supplier day qualifies.
- Index the local import CSV once per reference refresh for exact Happy Hour window matching instead of scanning all rows every audit. Retain duplicate/conflict handling. No change to hardware, safety, native ledger or reward authority.

## 0.9.0-alpha9.309

- Preserve exact original/revised conflicting supplier intervals, dated gas totals and a matched provider-volume/calorific-value comparison. Do not silently replace earlier CSV readings or approve automatic gas conversion.
- Qualify revised whole-meter cheap import charges using matching meter energy, single retained tariff pair, active fresh EV evidence and prior gross/cheap charge consistency. Reuse the existing reversible bill and independent counterfactual ROI review; reward-bearing days and unsupported baselines remain withheld.
- Add optional local billed Happy Hour credit reference and unique candidate matching to exact booked CSV meter-hour amounts, allowing a bounded posting delay. A posting date/amount match is not an event ID or settlement allocation. Never add billed credits on top of existing estimates.
- Skip redundant canonical ingest of already retained compatible CSV rows, reuse the existing historical tariff correction path and include revised slot evidence in its cache identity. No hardware, tariff entitlement or safety changes.

## 0.9.0-alpha9.308

- Add an opt-in local supplier CSV reference intake, refreshed with the existing 30-minute supplier scan and at setup. Validate exact UTC half hours, reject malformed or duplicate conflicting rows atomically, and preserve prior evidence. Never upload customer data in a release.
- Add complete local-day CSV energy/charge/standing totals, separate integration comparison and conflict reasons; report revised costs even when the gross ROI review rightly withholds them. No assumption that estimated charges are settlement or that reward credits are independent of revised charges.
- Accept complete-day nonconflicting gas CSV intervals and compatible missing electricity evidence into the existing persistent stores. Conflicting prices or energy remain read-only review evidence. Existing independent gross-rate and reward-overlap gates govern any financial projection; no change to physical control.

## 0.9.0-alpha9.307

- Request a coordinator scan at the authorised reward-hour boundary and a separate follow-up scan after the acknowledged cheap-period stop. Keep independent Self Use and MinSOC verification; never lower the floor in the stop-only phase.
- Reserve the declared site ceiling for unobserved reward-hour intervals; use dense retained physical samples with a conservative endpoint margin for short observed spans, never financial receipt authority. Retain a conservative elapsed-time debit for hardware-boundary rechecks.
- Preserve SOC upper-bound continuity across identical repeated queries within one scan without counting a second sample. Conflicting same-scan evidence still fails closed.
- Test the two-hour sequence, missing intervals, stale recovery evidence and repeated SOC observations. Existing site, EV, grid, expiry and per-hour limits remain.

## 0.9.0-alpha9.306

- Recover a joined reward hour after incomplete import coverage using a control-only worst-case reserve for the entire elapsed hour at the declared approved site import limit. Require matching configured limit, fresh physical import, no observed over-limit readings, and all existing physical, booking and safety checks. Stop when the conservative budget is exhausted; never pool independent hours.
- Do not claim missing metered import, financial coverage, ROI or shadow receipts. EV reward permission remains disabled while using the fallback. The configured limit is an operational assumption, not independent meter proof.

## 0.9.0-alpha9.305

- Fix the verified Happy Hour Self Use grid hold being overwritten by the paid Agile household 10% floor. Preserve the reward-hour 100% MinSOC hold while active discharge subsides, charging is capped or the battery is full. Existing physical charge, reward ledger, grid, site-limit, commissioning and expiry checks remain unchanged. Ordinary paid household supply still returns to 10%.
- Replay the 13 December 09:07 diagnostic control conflict through the reward overlay, paid household floor and hardware write decision.

## 0.9.0-alpha9.304

- Support Octopus Energy 19.4 public Weekend Happy Hour Tokens, the transitional token_balance attribute and the renamed provider coordinator balance. Fail closed on ambiguous accounts, inconsistent balances and absent explicit event token costs.
- Rank affordable individual one-hour rewards and pairs by modelled value per token, after maximising the number of affordable rewards. Recheck cost and balance at dispatch; retain existing night-before price coverage, booking confirmation and weekend cap. Display candidate and selected token costs. Older providers remain readable; unknown event cost does not authorise automatic booking.
- Keep Power Down interval identity, tariff, reward accounting and all physical controls unchanged.

## 0.9.0-alpha9.303

- Report independent sample-weighted requested and observed overnight charge power, per-half-hour evidence and explicit missing sample counts. Never infer metered energy, paired power differences or capacity/efficiency changes. Retain existing physical control and tariff authority.

## 0.9.0-alpha9.302

- Separate feasibility-only chronological forecast path trials from full ledger reporting; reuse fixed segment energy conversions with unchanged binary search, arithmetic order, both SOC floors and final replay. Exact field parity against frozen Alpha9.301.
- Report the current configured overnight recharge model against retained, attributed regular-slot SOC boundary samples. Keep historical forecast/configuration uncertainty explicit; no automatic capacity, efficiency, reserve, tariff or control changes.

## 0.9.0-alpha9.301

- Keep regular overnight exit observations distinct from qualified Intelligent extra periods and reward-event overlaps. Preserve EV connection, charging, power, meter membership and source age in the bounded compact trace; classify legacy missing provenance as unknown rather than unplugged.
- Reuse only bounded exact ISO slot timestamp parsing across Agile replay, rolling allocation and flow presentation. Retain naive/aware conversion behavior, all planner passes, current physical checks and financial replay inputs. No changes to charge/discharge policy, hardware settings, reward ownership or historical settlement.

## 0.9.0-alpha9.300

- Require declared whole-home tariff treatment for independently qualified Intelligent additional cheap periods; explicit EV-only or unconfirmed treatment cannot authorise whole-home charging. Preserve primary veto, fallback and sampled allowance.
- Attribute new cheap-slot evidence to the manifest at setup, selected source, final control intent and backend MinSOC observation. Separate known additional slots from overnight summaries and label legacy unclassified records. No physical qualification, settlement or hardware authority inferred from reporting.

## 0.9.0-alpha9.299

- Optimise historical comparison fingerprint serialization with a complete Snapshot field vector. Every settled-day lookup still hashes all nested values, configuration, tariffs, carried SOC and reward inputs; prior digests migrate only after exact verification.
- Avoid redundant canonical summary-miss lookup before replay. Reuse exact AC correlation results for adjacent diagnostic transitions and report distinct coherent Force Discharge register pairs without treating the command as an independent AC limit. Live and tomorrow planning, tariff authority, reward budgets, physical writer ordering and all electrical limits remain unchanged.

## 0.9.0-alpha9.298

- Preserve resolved whole-home cheap control in the paid Agile planner, including qualified Intelligent extra slots and full-battery grid hold. Share conservative physical charge authority with independently verified Happy Hour rewards; retain separate reward budget and all safety gates.
- Bound active-EV timestamp skew with coherent inverter readings and full additional EV reserve; reject noncoherent delayed-idle evidence.
- Relocate 16 identical historical implementations to frozen regression fixtures, retain canonical runtime aliases in the required import order, and retire the unused live Intelligent parity monitor while preserving historical counts. Reuse the per-scan Ohme observation.
- No electrical limits, normal tariff reserves, commissioning gates, updater installation window, or external component versions changed. Live commissioning evidence remains required.

## 0.9.0-alpha9.297

- Avoid false overnight Force Charge interruptions caused by independent HA report timestamps: reuse a matching bounded native KH7 acquisition across grid, house and battery readings, with a full additional EV ramp reserve.
- Allow delayed unplugged zero-power Ohme evidence only within the existing 90-second policy, with the full declared EV reserve. Keep actual overload, unavailable or contradictory telemetry, grid loss, tariff expiry and all write-authority vetoes. No hardware or electrical limit changes.
- Add regression coverage for alternating fresh and delayed readings, native poll mismatches and expired observations. No physical installation or delivery qualification is implied.

## 0.9.0-alpha9.296

- Reconstruct complete historical supplier-priced import days using matching meter intervals and explicit whole-home tariff evidence. Keep unsettled supplier bill estimates independent from ROI authority and retain the original ledger.
- Independently reconstruct a No-KEMS demand baseline only with complete bounded observations, valid tariffs and known active EV load membership. Apply matched actual/baseline corrections once, withholding unsupported ROI changes.
- Avoid duplicate EV-only discounts on supplier-repriced days. Preserve reward-bearing days pending attribution and reject incompatible supplier evidence. No changes to physical charging or export policies.

## 0.9.0-alpha9.295

- Report individual historical whole-home repricing rejection causes, native versus replay totals, affected slot coverage and observation gaps. A simulation-incomplete flag alone no longer blocks an exactly matched financial replay; do not fill missing consumption or mark incomplete days complete.
- Migrate the obsolete EV-only declaration at startup and report actual primary Intelligent Tariff source availability even with the EV disconnected, using the same registry lookup as control.
- Permit conservative unknown EV load membership in independently fresh skewed overnight observations, retaining the double-counted load and full additional EV reserve. Keep all declared capacity and freshness vetoes.

## 0.9.0-alpha9.294

- Normalise qualified managed whole-home cheap slots into the existing fixed-cheap route. Prefer the uniquely registered Intelligent Tariff binary and active smart dispatch; use fresh native Ohme plans only when the primary signal is unavailable. Retain Smart Charge, savings declaration, sampled conservative six-hour allowance and bounded expiry checks. Neither source guarantees supplier settlement.
- Reprice independently matched historical whole-home rates symmetrically on actual and no-system sampled financial ledgers. Preserve reward windows, unresolved evidence and original ledger data. Prevent duplicate EV-only estimates for corrected slots. Support a private optional four-rate reference file and automatic exact supplier charge matching.
- Existing electrical caps, grid-loss protection and cheap-exit safeguards remain unchanged.

## 0.9.0-alpha9.293

- Stop an owned Force Charge on confirmed cheap-period exit before lowering the independently verified 100% protective floor, without new export or EV-resume authority. Record mode acknowledgement separately from physical delivery evidence.
- Accept independently fresh skewed active-EV reports only with explicitly excluded EV load, coherent inverter readings and a conservative full additional EV ramp reserve. Report separate invalid, stale, contradictory and above-declared-maximum vetoes.
- Retain bounded physical observations after the overnight boundary, regardless of EV connection, without changing financial ledgers.

## 0.9.0-alpha9.292

- Remove the false cross-integration timing veto for confirmed disconnected zero-draw EVs during regular overnight charging; retain independent freshness, coherent inverter readings, site reserve and all existing physical protection gates.
- Persist a separate bounded overnight target and fresh physical delivery audit regardless of EV connection, with control reason summaries; retain the existing EV financial trace and historical accounting.

## 0.9.0-alpha9.291

- Recover confirmed overnight battery charging headroom for separately fresh, explicitly idle connected EV telemetry using a tightly aligned inverter cohort and the full approved EV ramp reserve.
- Permit conservatively summed unknown EV load membership only on the approved higher-capacity regular overnight profile; preserve stale input, overload, charge ceiling, grid-loss, export and MinSOC safeguards.
- Add sampled overnight targets versus fresh observed battery charge and SOC diagnostics; retain prior financial corrections and release checks.

## 0.9.0-alpha9.290

- EV-only financial estimates accept unchanged zero PV/export readings only with fresh provider cohort evidence, direct grid/battery/load reports, known EV load membership and balanced measured power. Hardware control freshness remains unchanged.
- Replay retained stale-power EV observations with matching native slot tariffs and bounded adjacent intervals; never fill an already booked slot. Gross bill replay and reward overlap checks still govern deductions.
- Match explicit EV load membership in the counterfactual as well as shared-bus evidence. Ordinary EV discounts are not system-created ROI.

## 0.9.0-alpha9.289

- Automatically review closed, post-commissioning historical electricity charges against complete non-conflicting supplier meter days and independently retained native tariff rates. Require complete, internally consistent native ROI rows and a matching gross import replay; withhold mixed reward/EV import days without interval attribution.
- Reversible dated corrections feed actual recovered value, ROI percentage, remaining investment and canonical bill/WhatsApp periods. Native ledger, prior settlement, reward estimates and simulation-based predicted payback remain unchanged. No estimate establishes permanent payback.
- Compare applies the same supported EV-only estimate to both actual and no-system bills when native load membership and gross counterfactual agree; no incremental investment value is inferred. Missing or unmatched evidence stays provisional.
- The ROI view discloses historical corrections and pending days. Cached autonomous review uses existing retained evidence, not additional API calls or recurring CSV uploads. No physical control changes; safe-first updater remains unchanged.

## 0.9.0-alpha9.288

- Canonical Live net energy cost deducts separate retained Power Down awarded points value and meter-supported estimated bonuses, with supplier award replacing the estimate, not normal export revenue. Gross meter ledger remains unchanged.
- Include bounded EV-only estimated rate adjustments only when matched native gross day-rate replay and half-hour import evidence support them; report pending amounts separately, reject overlapping Happy Hour credits and preserve overnight rates. Native-poll freshness improves EV evidence.
- Home, Live and canonical historical periods show the adjusted total; daily and weekly WhatsApp continue using the same canonical total. Gross strategy comparisons and existing ROI baseline remain distinct: an EV tariff discount is not automatically KEMS-created return.
- Estimates are not supplier settlement; retained EV evidence is bounded to 90 days. Missing or incompatible data remains unverified. No new tariff, inverter or EV authority; all existing electrical limits and safe-first updater policies unchanged.

## 0.9.0-alpha9.287

- Solar-routing financial shadow accepts the reviewed matching native-poll observation for unchanged physical SOC and power, preserving raw timestamps and stale-field vetoes.
- Recognise connected, noncharging EVs with fresh zero-power evidence for bounded solar-to-battery attribution; block active and uncertain EV states from new solar proposals. Deduct possible grid contribution from redirectable solar and avoid counting current-slot export as spare future capacity.
- Regression cases reproduce the 5 December morning PV surplus and afternoon scheduled Force Discharge. Separate observation from independent EV isolation and tariff settlement.
- No change to live inverter commands or EV, tariff, grid-limit and reserve authority. Automatic Feed-in First switching remains disabled pending independent work-mode readback and restoration proof; existing pilot evidence gate retained.

## 0.9.0-alpha9.286

- Allow qualified connected-idle and finished EV states to restore the 10% household floor under the existing Self Use, physical freshness and independent readback gates; preserve deliberate export reserve and all safety vetoes. Recheck actual EV power immediately before lowering the floor.
- Require independent physical MinSOC readback during the existing measured extra-EV-session hold. Retire stale non-outage Ohme pause ownership only with fresh distinct Smart Charge evidence; never write a charger resume for this migration.
- Preserve the approved 18.4 kW dynamic import profile and up-to-7 kW battery charging; the fixed 5 kW ceiling belongs to the legacy capacity profile. Separate permissible above-5-kW samples from applicable-cap violations. No change to overnight or Happy Hour charging control.
- Include bounded outside-confirmed-cheap EV observations and adjacent transitions in diagnostics even after the ordinary recent-sample tail rolls forward. Do not infer settlement, continuous battery isolation or PV-only charging from these observations.
- Software validation precedes publication; the new physical handover and solar-only routing still require live acceptance after installation. No automatic external integration uninstall or unverified historical financial adjustments. Preserve the 7 kW DNO export ceiling, 15% deliberate export reserve, 10% household floor, grid-loss protection and safe-first update window.

## 0.9.0-alpha9.285

- Relocate 18 exact duplicate, test-only historical Python modules (190,149 bytes) from the integration into frozen regression fixtures. Keep canonical runtime owners, compatibility imports and byte-parity assertions; audit remaining duplicates in CI.
- Publish the intended simplified extra EV session allocation as read-only diagnostic policy; no new tariff, settlement or hardware authority.
- Keep Alpha9.284 live inverter/Ohme command implementations unchanged. Connected-idle 10% transition, measured extra-slot hold changes, and stale pause migration remain in the development candidate for further qualification. No change to overnight, Happy Hour, Power Down, grid-loss, export or updater safeguards.
- Retain 15% export floor, 10% household floor, existing approved 18.4 kW profile, 7 kW DNO cap, and 5 kW concurrent battery charge cap. Live acceptance and disabled legacy integration verification are outstanding.

## 0.9.0-alpha9.284

- Concise family WhatsApp notifications for confirmed Power Down and Happy Hour events, regular overnight off-peak and observed Ohme charging; remove repetitive explanatory text. Add the energy-saving and free-energy reminders, and source-bound planning, consumption, reward and estimated cost fields. Missing information stays unavailable.
- Weekly summary uses the same compact energy totals and exact-period refund-adjusted bill basis as daily; retain a short partial-coverage warning for weekly data.
- Send private recent verified update outcomes using running and installed versions; preserve existing technical warnings and recoveries. Never infer rollback or hardware readiness from a version number.
- Test All exercises all active automatic message templates using clearly labelled examples and recorded recaps, without recording scheduled deliveries or changing control.
- Notification-only release: no changes to tariff policy, inverter or EV commands, physical protection, financial accounting, or installation scheduling. See docs/alpha9284-whatsapp-contract.md for evidence limitations and live acceptance.

## 0.9.0-alpha9.283

- Accept complete reviewed native KH_133 post-command poll evidence for the staged paid-export verification, retaining two distinct physical battery/grid direction samples, the 1 kW incremental stage, export-limit readback and existing failure gates. Do not count a stale or overlapping native acquisition twice.
- Retain the last proven command-binding qualification as historical audit evidence across restart; it never restores live export authority or waives physical checks.
- Use a complete, date-bound learned quarter-hour household profile to conservatively apportion the remaining calendar-day demand to the confirmed cheap deadline for longer ordinary Agile planning horizons. Keep the measured-load floor, calibrated forecast, independent house buffer and physical SOC reserve. Incomplete or weak profile evidence falls back to the original reserve. Active Power Down protection remains unchanged.
- Preserve the user-qualified 18.4 kW import profile, 7 kW DNO cap, 15% paid-export and 10% household floors, 5 kW concurrent EV battery charge cap and overnight all-grid protection. No new EV-only routing authority or supplier settlement. Live performance and hardware acceptance remain outstanding.

## 0.9.0-alpha9.282

- Replay final guarded paid-export allocations against the same-scan chronological solar and household forecast; withhold conditional SOC when model inputs, floors, coverage or unmodelled event windows do not support it. Reporting only; no change to dispatch authority.
- Recover missing native gas conversion observations through the bounded Recorder history search, preserving the original calorific setting and existing quarantine. Report all provisional gas reference coverage and historical electricity charge provenance without authorising supplier settlement or ledger adjustments.
- Classify completed reward events separately from future bookings and distinguish incomplete receipts, provisional estimates and confirmed awards, including zero-point awards.
- Retain the approved 18.4 kW import profile, 7 kW DNO cap, 15% export/10% household floors, 5 kW concurrent battery charge cap and existing overnight protections. Live heavy-load, rollback, EV-only routing, Power Down path/settlement and incomplete historical evidence remain separate acceptance items.

## 0.9.0-alpha9.281

- Use the exact reviewed live KH_133 native SOC acquisition as a conservative physical-energy anchor for paid Agile planning and its independent guard. Retain raw HA ages, a full percentage-point quantisation reserve, worst-case unobserved discharge, and exact same-scan provenance. Never promote a saved native witness during historical replay.
- Stabilise long-term Agile ROI projections using a recent 14-day energy-weighted recorded gross export yield when enough prior financial-period evidence exists. Retain actual savings, daily rates and the separate reward ledgers; estimates are not verified settlement.
- Explain final discharge shortfalls, pre-final ledger differences and physical AC budget cuts. Withhold residual attribution when reserved Power Down discharge or the chronological solar path changes the accounting basis. No new dispatch authority.
- Retain the qualified higher-capacity configuration, 7 kW DNO export ceiling, 15% deliberate export floor, 10% household floor, 5 kW concurrent EV battery-charge cap, regular overnight grid protection and all existing physical command gates. No hardware settings changed by the release preparation.
- Live higher-capacity stress, cheap exit/operational rollback, daytime EV-only physical isolation, full chronological guarded arrival reconciliation, historical charge/gas adjustments and unsettled reward evidence remain separate acceptance/backlog items. This release does not certify electrical capacity, supplier payments or live installation.

## 0.9.0-alpha9.280

- Expose requested, declared-approved and effective site capacity separately. Preserve existing settings, independent electrical qualification, 14.5 kW legacy ceiling and 7 kW DNO export limit.
- Tighten legacy EV-active charging against coherent measured CT and battery power without increasing the 5 kW cap. Add a narrowly qualified stop-only recovery for an already-owned regular overnight Force Charge during a measured site overload: preserve the independently proven 100% floor, keep the overload veto, do not resume charging or claim physical delivery from mode acknowledgement. Existing fallback remains when recovery proof is absent.
- Extend the reviewed KH_133 native poll witness with optional complete four-string PV and independent MinSOC evidence. Require matching bound sensor readback and fresh post-write poll for retaining the 10% household state, invalidating floor evidence on isolated register updates. Align both read-only EV routing audit layers with matching native proof; no new EV-only hardware dispatch.
- Software release scope only: live import-capacity commissioning, recovery delivery and MinSOC/PV qualification, physical EV-only routing, supplier settlement and historical performance remain outstanding.

## 0.9.0-alpha9.279

- Preserve historical household rollback evidence separately from current authority; explain requalification failures, accept matching reviewed native CT evidence and bounded incidental Self Use export. Retain protective external fallback and hardware safety gates.
- Add Ohme resume-blocked reasons and Power Down sampled import context; tighten exact supplier baseline validation. Improve provisional gas, historical financial discrepancy and coherent inverter AC command diagnostics without settlement or new write authority.
- Harden read-only EV-only routing candidates and reduce reward-window timestamp traversal. Live EV-only routing, settlement and installed-system qualification remain outstanding.

## 0.9.0-alpha9.278

- Persist the qualified normal household Self Use/10% operational rollback separately from the external restore snapshot. Retain proven local operation without new commands during bounded transient readiness loss and qualified Core shutdown. Explicit unload, emergency and uncertain evidence keep the existing protective fallback.
- Keep the 10% household floor, 15% export reserve, configured import/export limits and tariff/EV guards unchanged. Live qualification remains necessary; no claim of universal recurrence prevention.

## 0.9.0-alpha9.277

- Keep the captured rollback baseline separate from qualified paid-day live EV protection; use an independently observed bounded floor instead of replaying Back-up/100%. Retain an already protective Self Use floor during temporary charger or authority loss without new writes or charger resume.
- Retain local ownership on delayed daytime MinSOC readback; retry against the independent register instead of automatically restoring the external baseline. Require independent floor evidence before Ohme resume, including shutdown.
- Add repository-wide direct control writer inventory and CI review gate, plus actual backend and policy regression tests.
- Existing 10% household, 15% export, 7 kW DNO and 14.5 kW configured site limits remain unchanged. Genuine emergency, outage and explicit restoration remain outside the new exception.
- Scoped recovery release, not complete control consolidation. Missing inverter proof, unqualified charger states and actual live transitions still require further work and physical verification. Bounded EV hold may require limited reserve replenishment.

## 0.9.0-alpha9.276

- Recover stale Ohme idle-pause ownership after an already-observed Smart Charge resume, with independent protective floor readback and fresh pause proof before lowering MinSOC.
- Bound paid export no-delivery recovery using distinct post-command observations; retain lockout and permit separately verified local household recovery. Extend restart recovery to explicitly unplugged EVs.
- Add an opt-in higher-capacity charging profile, with one effective site ceiling, physical telemetry and prospective EV demand. Existing 14.5 kW remains unchanged; higher capacity requires electrical verification. No EV-only household dispatch is authorised by reporting candidates.
- Improve provisional EV cost evidence and charging diagnostics; supplier settlement and full control consolidation remain outstanding.
- Add real backend-path and charging regression tests. Live installation qualification remains required.

## 0.9.0-alpha9.275

- Fix the live zero-output watchdog crash caused by accessing a nonexistent ControlConfig sign attribute. Absolute near-zero power does not depend on sign. Exercise the actual backend call in regression tests. All prior hardware safety gates remain unchanged.

## 0.9.0-alpha9.274

- Detect sustained coherent zero battery delivery during ordinary paid Force Discharge, including previously proven export. Latch failed delivery until a confirmed cheap or no-paid period; recover through the existing reviewed household Self Use and EV pause/readback path when eligible, otherwise release. Preserve physical limits and cheap/reward safety gates. Hardware validation remains required.

## 0.9.0-alpha9.273

- Recover local household Self Use during restart-only commissioning WAIT with an exact prior proof, current balanced telemetry, verified opted-in Ohme pause and existing mode/floor readback. No new forced export or charge authority. Retain cheap-period, reward, emergency and physical-limit gates. Hardware validation remains required.

## 0.9.0-alpha9.272

- Recover the ordinary paid-period idle Ohme/Back-up 100% rollback conflict using the existing opted-in bridge, two distinct fresh paused/zero-power observations and verified Self Use before the 10% household floor. Preserve rollback on genuine release; do not lower the floor on idle power alone. Reject infeasible paid export before writing MinSOC. Preserve existing cheap/reward controls and physical limits.

## 0.9.0-alpha9.271

- Recover commissioning after an incomplete historical telemetry window only with an exact matching prior certificate, current physical consistency and at least 12 consecutive complete, finite, correctly timed observations. Keep original failure evidence, independent runtime gates and existing physical limits; no new hardware-write authority.

## 0.9.0-alpha9.270

- Retain reviewed household Self Use when a valid ordinary paid-export target falls below the 200 W physical export proof threshold. Require fresh confirmed disconnected EV, normal paid period and all existing authority gates. Confirm Self Use before lowering MinSOC to the 10% household floor; preserve the 15% deliberate export reserve and original rollback baseline. No changes to tariff, import limits or optional components.

## 0.9.0-alpha9.269

- Share bounded whole-home grid supply and charge limits for confirmed regular cheap import and independently joined Happy Hours, including full-battery Self Use protection, EV-active charging cap and exact-window checks. Preserve the existing 15% export reserve, 10% household floor, 7 kW DNO ceiling, 14.5 kW site ceiling and commissioning vetoes.
- Retain original FoxESS rollback settings for genuine release; verify active idle-policy handover independently and prevent stale regular overnight charge or outage-resume requests after the known tariff boundary.
- Add passive read-only native FoxESS KH_133 poll/transfer evidence on the reviewed Modbus version, restart-safe grid-loss latch and shared Ohme pause ownership. Require independent recovery and protective floor evidence before automatic resume. Software protection is not a hardwired EV isolation interlock; live latency and hardware qualification remain outstanding.
- Replay independently joined reward hours with the digital twin's own SOC and energy budget, preserve model routing through settlement/publication, retain historical booking identity across restarts and invalidate relevant replay cache inputs. Keep original physical observations; no fabricated historical balance.
- Retain labelled estimated Octopus credits and a separate conservative model refund preview, withholding uncertain overlap. Supplier-confirmed credit retrieval is deferred. Existing gas estimates remain period-specific and quarantined when evidence conflicts. No unverified historical ledger adjustment.
- Preserve automatic meter/price recovery, safe-first update window and existing optional component versions. See [release qualification and limitations](docs/alpha9269-development.md).

## 0.9.0-alpha9.268

- Carry the booked Happy Hour exit SOC into contiguous subsequent display forecasts using the original model SOC changes; stop at missing or incompatible forecast evidence. No raw settlement, optimiser or physical control changes.

- Automatically retain and recover independently mapped supplier electricity meter and estimated cost observations, retry failed or exhausted Recorder recovery, and detect missing meter days across the bounded recovery horizon without manual CSV uploads. Discard obsolete mapping results and expose cached financial recovery status.
- Add dated historical charge reconciliation, source provenance, a reversible exact-value review gate, shared lifetime/period what-if and automatic Happy Hour charge comparisons; preserve native accounting, separate rewards and unverified settlement status. Optional CSVs remain historical corroboration only.
- Retire read-only legacy Intelligent parity polling while preserving archived evidence, native Ohme polling and configured control mappings. No new physical control authority or automatic unverified financial corrections. Supplier-confirmed settlement retrieval remains outstanding.

## 0.9.0-alpha9.267

- Separate confirmed regular overnight grid supply from the EV session latch. Keep 100% on-grid MinSOC when the safe plan suspends charging; use bounded physical replacement import for uncertain EV membership, with true import-limit veto.
- Restore normal active daytime Self Use reserve after a confirmed finished/unplugged zero-power EV without using a captured 100% rollback baseline as the active reserve. Preserve original rollback settings and the separate export reserve.
- Retain verified overnight floor evidence independently of EV activity. Physical outage/EV isolation remains dependent on the installation.

## 0.9.0-alpha9.266

- Prevent the confirmed overnight EV hold from releasing on the November 28 asynchronous battery-charging report when EV load membership is uncertain. A fresh aligned CT/load and a bounded recent charging reading support only suspending charging, using full measured CT import as the conservative bound.
- Retain the 100% regular cheap-window MinSOC hold, actual import-limit veto, unrelated safety gates, and strict discharge evidence. No daytime EV-only routing or financial changes.

## 0.9.0-alpha9.265

- Reconcile explicit historical Power Down awards from a private local account-history reference by exact session window; replace estimates, retain confirmed points and discover missing financial-only events without assuming physical success.
- Calculate late provisional bonuses separately for complete matched half-hours and reconcile them into the existing reward-only ROI ledger; supplier awards supersede estimates.
- Stop querying timestamped baseline attributes excluded from upstream Recorder. Retain existing live baseline capture and independent historical electricity charge recovery.
- No inverter, EV, tariff, Happy Hour or physical dispatch changes.

## 0.9.0-alpha9.264

- Add a separate CSV-first complete-day gas reconciliation projection and labelled same-day observed-rate cost scenarios after nonzero overlap corroboration.
- Recover historical electricity charge evidence across empty Recorder windows and exact completed Power Down baseline rows from the configured supplier entities.
- Distinguish EV routing SOC, raw freshness and site-limit blockers. Keep the existing protective hold and all physical authority unchanged.

## 0.9.0-alpha9.263

- Preserve observed formula-consistent gas revisions separately from quarantined first-seen readings, keyed by UTC interval and reported calorific value. Report nonzero CSV overlap, same-volume revisions, conflicts and complete observed days by setting.
- Keep original raw conflicts, trusted CSV, finances, ROI and physical control unchanged; never synthesize corrected readings or grant automatic settlement authority.

## 0.9.0-alpha9.262

- Retain separate, provisional EV-only charging cost evidence in bounded UTC half-hour buckets, using fresh Ohme smart-charge observations, the declared EV-only tariff and corroborated pricing. Exclude ordinary cheap periods, reward events, ambiguous grid allocation, gaps and half-hour boundary crossings. Do not change supplier settlement, household tariff, actual cost/ROI ledger or inverter control.
- Preserve sampled estimates independently of the short EV trace and do not bridge restarts or duplicate covered seconds.
- Document confirmed upstream gas calorific setting fault, Power Down Recorder attribute exclusion and accepted reactive EV hold.

## 0.9.0-alpha9.261

- Capture Power Down baseline observations independently of the 30-minute supplier scan; retain exact event identity even when baselines are incomplete, and report rejection evidence.
- Extend exact supplier charge recovery in bounded seven-day Recorder windows (up to 84 days per setup, stopping at an empty window or failure).
- Report the upstream gas calorific value and implied conversion, without promoting or modifying quarantined observations.
- Attribute retained EV discharge exceptions to the observed command/readback timing; preserve the existing overnight and daytime safety controls.
- Avoid rebuilding already encoded historical summaries and separate compact serialization from SHA-256 timing. Preserve full exact-input verification.

## 0.9.0-alpha9.260

- Preserve individually valid Power Down half-hour baselines and merge only exact non-conflicting coverage. No estimated award without complete evidence.
- Retain paired automatic gas kWh/m3 observations, separate from the CSV ledger.
- Attempt bounded read-only recovery of historical supplier charge attributes from Home Assistant Recorder once per setup; absent or conflicted evidence remains unresolved.
- Add read-only EV routing readiness counts and granular rolling Agile budget/allocation timing; no live routing or tariff changes.

## 0.9.0-alpha9.259 — evidence continuity and recovery readiness

- Retain exact independently complete Power Down baselines for joined events before or during the event; separate pending evidence from completed results. Merge without overwriting conflicts; no inferred rewards or settlement.
- Expose all post-commissioning dates with missing matched supplier prices. No inferred historical prices or ledger writes.
- Report nonzero gas overlap, first-seen raw daily sums, CSV and corroborated daily references, conflict counts and automatic provider row shape; keep automatic gas quarantined.
- Index eligible supplier cost entities in one registry pass, retaining exact account/meter matching.
- Retain comparable active daytime Ohme/legacy observations across restarts without tariff or control authority.
- Keep EV-only house routing shadow-only pending measured circuit/load evidence and safe physical command validation. Preserve live physical control, tariff resolution, reward accounting and safety gates.

## 0.9.0-alpha9.258 — booking status and supplier evidence coverage

- Report only current or future confirmed Happy Hour bookings as booked; preserve completed bookings for historical evidence and weekend limits.
- Show complete supplier electricity days still missing valid matched prices. Accept explicit charge_pence rows in the local supplier interval reference as well as the existing dedicated charge file; never infer historical prices.
- Compare exact overlapping, non-conflicting gas observations against CSV intervals, retaining quarantine and excluding automatic gas from financial use.
- Retain individually complete import/export Power Down baselines and exact event rates across separate scans. Report missing evidence and conflicting observations; no ledger, ROI or settlement authority.
- Preserve existing physical-control, tariff, safety and update policies.

## 0.9.0-alpha9.257 — supplier financial evidence and rolling replay performance

- Retain independently matched half-hour electricity charge estimates from a local supplier CSV reference and the Octopus previous accumulative cost sensors. Compare complete priced post-commissioning days to recorded gross energy charges; exclude standing charges and event rewards. No inferred tariffs, financial ledger or ROI writes.
- Retain complete import and export baseline windows for completed Power Down events even before corresponding supplier meter intervals arrive; evaluate only matched non-conflicting evidence. Bonus rates require the exact joined event. No supplier-settled status inferred.
- Pre-index forecast path replay segment/slot overlaps and invariant house and solar arithmetic before allocation trials. Preserve chronological SOC checks, candidate order, operation order, iteration count and all physical-control policies.

## 0.9.0-alpha9.256 — supplier evidence integrity

- Quarantine automatic previous-day gas intervals, including stored legacy observations, separately from the original CSV. Retain raw evidence and conflicts; do not guess a conversion or allocate daily gas totals across half-hours.
- Optional local kems_gas_daily_reference.json retains completed-day gas observations corroborated by current daily consumption and lifetime-register deltas, separately from supplier settlement.
- Add read-only complete supplier electricity day comparison against recorded KEMS import/export totals, including missing recorded days and differences. No cost, reward or ROI changes; no physical-control changes.

## 0.9.0-alpha9.255 — regular cheap-period discharge protection hotfix

- Maintain the reviewed 100% on-grid MinSOC discharge hold throughout a safe confirmed regular cheap period, independent of EV presence or battery charge target. Require physical floor readback before applying the work mode, using the existing protective handover path.
- Avoid the observed false EV double count only with a closely matched fresh overnight CT/battery/load balance; suspend additional charging until load membership is proven. Do not waive real overload, inconsistent readings, other safety failures, or commissioning gates.
- Preserve the 5 kW EV battery charging cap, 14.5 kW site import and 7 kW DNO limits, ordinary 10% household and 15% export floors, and all Happy Hour, Power Down, and daytime EV-only tariff logic.

## 0.9.0-alpha9.254 — EV evidence and historical reconciliation groundwork

- Preserve a separate bounded, persisted EV exception trace across normal trace rollover; include outside-cheap charging grid shortfalls as possible battery contribution, not circuit-isolation proof. Record explicit unplugged observation in legacy parity without promoting missing tariff data.
- Distinguish user-declared EV-only extra-slot policy from individual supplier settlement. Expose measured household-only discharge and EV grid-import candidates only when power-balance, load scope, SOC freshness and site limit agree. Live household-only discharge, EV-specific billing changes, automatic tariff credits and prearming remain unapproved by physical evidence; the existing physical battery-hold fallback stays in force.
- Reuse compact exact historical cache hits when the canonical lookup is available even if the full comparison owner is wrapped; retain existing fallback on misses, exact SHA-256 invalidation, full stored results and live/tomorrow replay. Report the selected summary path.
- Report retained full-day observation presence since the configured financial commissioning date separately from the optional 365-day replay window. Do not infer meter completeness, rewrite history, or treat the financial date as independently verified installation. Supplier interval recovery and Power Down accounting reconciliation remain outstanding.
- Power Down baseline matching now rejects different import/export period windows and validates full-event totals against complete contiguous supplier baseline rows, without changing physical dispatch or treating estimates as settled rewards.
- Retain validated, UTC-keyed supplier half-hour readings in a separate persistent ledger. Optional local CSV-derived bootstrap JSON and unambiguous Octopus previous-consumption entity observations fill absent intervals idempotently; conflicting values remain excluded from usable coverage. No existing daily financial ledger or control authority is changed.
- Existing 15% export floor, 10% house floor, 7 kW DNO, 14.5 kW site limit, 5 kW overnight EV charge cap, Happy Hour, Power Down, safe-first update and all physical-control authority unchanged.

## 0.9.0-alpha9.253 — physical SOC provenance and settled history efficiency

- **SOC provenance:** The guard now identifies the exact physical snapshot used for its lower bound and whether its independent energy ledger was accepted. Diagnostic reporting accepts fresh SOC re-anchors as well as continuous tracking, distinguishes the guard's conservative age-based fallback, and rejects stale/mismatched snapshot evidence. The 24 November alpha9.252 observation had a valid 17.935% guard bound at 18% physical SOC but the diagnostic omitted it because the tracker status was new_verified_soc_anchor. No change to export permissions or SOC floors.
- **Settled replay:** For the canonical inherited comparison owner only, combine exact cache validation and replay on a miss into one operation. Reuse isolated compact historical summaries without copying discarded slot plans. Full SHA-256 fingerprints still validate every settled day on every pass; complete cached results, persistence, chronological SOC carry, current/tomorrow results and compatibility overrides are retained. No performance claim until measured.
- **Legacy review:** Extend the read-only duplicate module audit with conservative source-reference inventory; no deletion or automated migration from static evidence. External dependencies and existing published entity contracts unchanged.
- **Safety and validation:** Retain alpha9.252 HA Core 2026.11.3 import smoke and full Python 3.13/3.14 regressions, independent 15% export/10% house floors, 7 kW DNO, 14.5 kW import, EV protection, Happy Hour/Power Down, ROI and safe-first updates. Historical SOC truth and missing meter intervals are not reconstructed.

## 0.9.0-alpha9.252 — KEMS maintenance and diagnostic coherence

- **Commissioning and diagnostic consistency:** Reuse a single commissioning evidence snapshot and Agile state reference per diagnostic. Present the existing operator readiness label consistently with the HA sensor while retaining the raw evidence state and readiness booleans. No physical gate changes.
- **Routing and SOC provenance:** Explicitly distinguish pre-guard digital-twin proposal, permitted guard target, final desired/authorised export and physical grid CT measurement. Keep independent model SOC and physical SOC separate; only show conservative physical lower bound when the routing and energy proof timestamps match. Do not rewrite historical outcomes or imply supplier settlement.
- **Performance:** Use the existing private local serialized result for isolated historical JSON checkpoint copies and keep replay-hit counters unchanged. Restore the settled replay cache off the HA event loop where an executor is available; retain synchronous compatibility fallback. Exact full-input SHA-256 invalidation, cache format, chronological SOC carry, current/future numerical replay, live publication and physical guards remain unchanged. Further fingerprint hot-path optimisation requires evidence; no measured speedup claimed.
- **Compatibility and housekeeping:** Document the installed HA 2026.11.3/Python 3.14.10 runtime and retain the Python 3.14 full-unit CI gate; add a separate exact-version HA Core 2026.11.3 import smoke test against real HA APIs. Document upstream FoxESS/Intelligent compatibility concerns and retained frozen regression-protected wrappers. No external dependency update or removal, live HA hardware test, historical backfill, live solar pilot or new tariff authority.
- **Safety:** Preserve all alpha9.251 changes, 15% deliberate export, 10% household hard floor, 7 kW DNO/inverter, 14.5 kW site import, EV protection, Power Down/Happy Hour, ROI and safe-first maintenance. See docs/alpha9252-system-health-followup.md.

## 0.9.0-alpha9.251 — event routing, Ohme units and learned future household capacity

- **Power Down model parity:** Supply the final validated event route to the shadow outcome recorder while preserving the original control view and the event-specific dispatch priority. Missing or invalid event routing retains the old fallback. This corrects new modelled outcomes; no historical physical meter, supplier settlement or already-completed shadow rows are rewritten.
- **Native Ohme plan units:** Home Assistant 2026.11.2 uses ohmepy 1.9.1, whose charge-slot energy is already kWh and whose power is kW. Remove the duplicate thousand-fold conversion, and reject out-of-range inputs. Planned charging remains read-only charger intent, never confirmed cheap-tariff authority.
- **Future household demand:** Learn the median of daily mean quarter-hour direct-house readings from at least three earlier matching day-type dates. Exclude current-day spikes, missing and stale observations. For verified physical house-budget plans with sufficient learning confidence, apply the profile to future capacity segments across all three allocators. The active half-hour and physical safety guard are unchanged; missing profile evidence retains existing behaviour.
- **Power Down accounting clarity:** Distinguish numeric provisional modelled rewards from observed matched net-baseline evidence. No unmatched residual sensor values, inferred supplier awards or historical energy are credited. Existing modelled ROI estimates and actual Agile export accounting remain separate.
- **Safety and validation:** Preserve 15% deliberate export, 10% household hard floor, 7 kW DNO and shared inverter, 14.5 kW site import, EV protection, tariff gates and maintenance safeguards. Historical meter recovery, late baseline revaluation, independent solar mode pilot and broader compatibility cleanup remain pending evidence or review.

## 0.9.0-alpha9.250 — physical-budget SOC parity and resilient safe-first update lookup

- **Live physical forecast parity:** The 23 November 18:23 GMT alpha9.249 diagnostic recorded 30% physical SOC, 1.621 kW measured grid export and a 1.344 kW independent guard-permitted battery export target. The uncapped forecast-path model projected 10% from 4.263 kWh of future export, but the verified same-scan house reserve allowed only 0.638 kWh. The new read-only calculation reports a separate conditional end-of-day SOC estimate after the final 15% physical paid-export budget and predicted house usage; it does not overwrite the original theoretical path or change dispatch authority. No expected physical outcome is guaranteed.
- **Visible routing distinctions:** The Agile current-power card now separates pre-guard *proposal*, post-guard *desired battery export target*, and actual *FoxESS grid CT measured export*. A conditional physically budgeted SOC forecast is displayed only when verified no-solar physical evidence supports it. Single instantaneous readings cannot verify cumulative exported energy or supplier payment.
- **GitHub update recovery:** Keep GitHub REST release index and binary asset SHA checks as primary. On an alpha-channel 403/429 metadata response only, use the public KEMS release Atom feed to select a canonical published alpha tag and bounded official assets in a dedicated CSP-compatible client, requiring the exact release/bundle version and SHA-256 matching checksum. Reject untrusted domains, version aliases, HTML, corrupt assets and unsupported channels; no branch-template fallback. Also clear an already-installed *local* pending target only when running core, on-disk manifest and managed dashboard all match, recording that external components remain unverified and retaining a metadata error if one persists.
- **Unchanged safety:** Do not change FoxESS commands, 15% deliberate export SOC floor, 10% household hard floor, 7 kW DNO export cap, 14.5 kW site import cap, EV battery hold, unconfirmed extra daytime cheap-rate authority, Power Down/Happy Hour, ROI supplier settlement, backups or the 06:00–06:30 safe-first maintenance window. Real 15% floor interception and current updater recovery still require post-install physical evidence.

## 0.9.0-alpha9.249 — Agile live physical forecast and dashboard parity

- **Physical SOC display:** The upcoming paid-Agile flow forecast and slot SOC continuity now use a same-scan, at-least-two-sample conservative FoxESS battery-energy proof when available. The independent digital-twin SOC remains unchanged for historical and No-KEMS comparison; no stale/restart proof is promoted into live physical authority.
- **Separate 15% and 10% reserves:** Forecast battery export stays above the 15% deliberate-export stop, while forecast home-only discharge may continue toward the independent 10% household minimum before the 23:30 cheap-rate start. A 10% physical floor remains binding; it is not a compulsory earlier target.
- **Agile dashboard:** Correct the now-and-next card so positive final battery export is shown alongside battery-to-home instead of being overwritten by a misleading "no deliberate export" label. Show the slot physical SOC estimate when its basis is verified; otherwise retain "—" for unsupported physical estimates.
- **No control-policy changes:** This is reporting/display reconciliation only; no change to actual FoxESS write authorisation, 7 kW DNO export cap, 14.5 kW site import cap, EV battery isolation, Power Down/Happy Hour precedence, ROI settlement or guarded 06:00–06:30 automatic updates. The evening's hardware execution must still be observed separately.

## 0.9.0-alpha9.248 — verified post-Happy-Hour safety, charging stability and release integrity

- **Happy Hour lifecycle:** A Home Assistant reload no longer reuses the previous coordinator's auto-join controller. Booking recommendations, control/commissioning gates and persisted slot evidence are reloaded from the new coordinator; an old shutdown cannot clear the new instance. Booking and join permissions remain unchanged.
- **Happy Hour physical charging:** Fix oscillating 7 kW→4 kW→7 kW charge commands by subtracting already-measured battery charge from observed site import only when same-cycle grid, battery and house measurements corroborate it. Otherwise retain the conservative prior headroom cap. Correct an unchanged zero PV register and legitimate SOC-update delays causing transient loss of the household grid hold or Force Charge; keep session-local worst-case charge headroom, 14.5 kW import bound, 7 kW battery/inverter bound, supplier reward-hour allowance and the independent safety guards.
- **Unattended maintenance:** The live KEMS off-peak sensor must report an explicit on/off state; unknown/unavailable now defers automatic update/restart instead of assuming idle. The removed legacy Intelligent sensor is not required. Existing booked-event, Power Down, export, charging, FoxESS restoration and stale-telemetry blockers remain.
- **Running Home Assistant runtime compatibility:** In addition to Python 3.13 main validation and 3.14 source compilation, run the complete KEMS unit suite on Python 3.14 (the installed HA 2026.11.2 runtime family) before release.
- **Happy Hour preparation transparency:** Preserve the existing physical household export budget and FoxESS guards while separately exposing unplanned physical charge-headroom energy when the full target exceeds the protected export budget; no new export writer or dispatch override.
- **Provenance and backup visibility:** Correct read-only timestamp provenance so source recency is not mislabelled as independent physical remeasurement; surface the effective saved automatic-update backup status and HA backup service availability without changing opt-out policy or hardware control.
- **Repository audit:** Add read-only repeatable exact-duplicate module inventory (no risky compatibility removals), verify pre-update backup hard gate, and run separate Python 3.14 syntax CI. Refresh operator documentation and roadmap closure notes.
- **Publication integrity:** The main-branch publisher waits for Validate (full pytest plus ESPHome), HACS and hassfest success on the *same SHA*, refuses stale main and refuses reusing a prior version tag at a different commit. This is distinct from the safe-first HA installer.
- **Post-event safety evidence:** Both joined 22 November 2026 Happy Hours finished with complete KEMS import/tariff receipts (7.535 kWh + 8.792 kWh), the estimated £5.86 supplier credit counted in ROI, and independently observed 13:00 return to Self Use with a 10% grid SOC floor. These observations are from installed alpha9.247; alpha9.248 fixes are CI-tested and require later live validation. No new FoxESS solar mode writes, EV tariff authority, 15%/10% reserve, 7 kW DNO, or supplier-verified ROI credits.

## 0.9.0-alpha9.243 — solar-only live-pilot evidence and operator clarity (read-only)

- **Original solar-routing scope (#365) advanced, not switched on:** The live paid-Agile **battery** export controller is unchanged. A separate pure `solar_routing_pilot.py` evaluator now annotates the existing `sensor.kems_solar_routing_shadow` financial advice with missing **physical** prerequisites for surplus-solar Self Use↔Feed-in First: measured redirectable PV charging, material profit, fresh raw solar/battery/house/grid/SOC, EV disconnected/idle, no cheap period or Power Down, independent KH7 mode readback and separately verified rollback. It always reports `hardware_writes=forbidden` and `live_mode_switching_enabled=false`.
- **Physical evidence blocker documented:** At the verified November night sample the KH7 work mode has `observation_source=command_entity`, no independent mode readback sensor, and 0 kW PV. The new [supervised pilot checklist](docs/solar-feed-in-first-supervised-pilot.md) requires independent mode confirmation and daylight physical before/after/rollback evidence, minimum dwell, hysteresis and control prioritisation **before any later proposed writer PR**. No risky experimental inverter writes in this release.
- **Operator cleanup (#449):** Current managed Home dashboard (source and packaged YAML) and optional historic consolidated view distinguish control-commissioned readiness from the legacy `Ready for Shadow` source label. Agile comparison manager retains `mode=simulation_only` for compatibility while advertising read-only planning scope and separate commissioned physical controller; the underlying readiness equations, No-KEMS counterfactual and physical dispatch remain unchanged.
- **Safety and QA:** Existing 15% deliberate battery export floor, 10% house-only floor, DNO 7 kW cap, EV battery isolation, independently confirmed overnight import, Happy Hour/Power Down, fees/ROI, tariff proof and safe-first 06:00–06:30 updater are unchanged. New regression tests fail closed on missing sensor timestamps, EV/event overlap, command-only mode observations, unproven rollback and trivial economic margins. Full release CI must pass before publisher runs.

## 0.9.0-alpha9.242 — complete retirement of obsolete KEMS Intelligent option and sensors (#498)

- **Persisted configuration cleanup:** The obsolete `intelligent_slots_enabled` setting remained `true` in real Home Assistant options after alpha9.241 even though live tariff control correctly ignored it. Alpha9.242 removes the retired key entirely on integration setup, historic migration, configuration/Options form save, and all runtime option-write paths. The normal verified overnight Octopus tariff and Ohme preference declarations remain separate and unchanged.
- **Orphaned sensors and Home dashboard:** Retires the two dead KEMS-owned binary sensors for legacy Intelligent slot status and source freshness; removes the obsolete status line from the managed home dashboard. On startup, registry cleanup removes only unavailable/unknown entries whose exact unique ID, platform and config entry match this KEMS integration. Live sensors and all external Octopus/Ohme entities remain untouched. Historic source schemas and read-only legacy diagnostic comparison are not new tariff authority.
- **Validation and control separation:** Targeted tests cover stale-option reintroduction, idempotence, foreign/live registry protection, options form migration, and dashboard inventory. No changes to physical FoxESS work modes, EV pause/release readback gates, cheap-window dispatch, 15% paid export/10% home floors, 7 kW DNO, Power Down, Happy Hour, ROI or supplier-meter history. At 22:00 GMT 20 Nov the Ohme handover had not yet occurred; no claim of live 23:30 restoration is made.
- **Includes alpha9.241:** The previous fail-closed Intelligent runtime, observed Ohme WhatsApp notifications, regular off-peak alerts and safe-first automatic update policy remain intact.

## 0.9.0-alpha9.241 — retire unsupported legacy Intelligent cheap-slot opt-in (#498)

- **Fail-closed old configuration:** The retired `megakid/ha_octopus_intelligent` source mappings were already removed before source validation. Older KEMS entries could nevertheless retain a now-meaningless `intelligent_slots_enabled=True` flag. During initial setup or historical schema migration this is reset to **False**, and the current runtime tariff settings refuse to grant old Intelligent daytime force-charge authority even from stale saved options. Pure archived resolver/snapshot tests retain their historic schema for diagnostics only.
- **Original tariff and EV rules retained:** Independently confirmed Octopus regular overnight off-peak continues normally (23:30–05:30); real Ohme measured charging remains the trigger for EV battery protection and must never be mistaken for a supplier-confirmed daytime whole-home discount. Supplier guidance for extra smart-charge slots remains unconfirmed; any later supported source requires a separate reviewed dispatch-authority design.
- **Non-control code and regression:** New migration/source-isolation tests plus revised Alpha8.59 runtime setting tests cover saved True, False, omitted keys, source consolidation and preservation of normal Octopus/Ohme mappings. No grid/battery/EV hardware command changes, paid Agile reserve 15%/home 10% floors, 7 kW DNO, Happy Hour, Power Down, accounting, ROI, history backfill, self-use/Feed-in First control, or safe-first 06:00–06:30 maintenance changes.
- **Includes alpha9.240:** Observed, source-labelled Ohme charging WhatsApp alerts replace retired Intelligent ON/OFF alerts; regular off-peak and joined reward notifications, daily/weekly recaps and updated current operating documentation are retained.

## 0.9.0-alpha9.240 — safe WhatsApp Intelligent-source retirement and live documentation

- **Notification source correction:** Stop using the retired/unavailable legacy Intelligent-slot sensor for the family WhatsApp live start/end alert. Instead report verified **Ohme charging activity**, from the existing physical snapshot's connected/charging/power/age evidence. Initial startup reading is baseline only; stale/unknown observations do not assert a transition, and a confirmed two-minute stop avoids short-pause false ends. Messages say these observations **do not verify discounted supplier or whole-home tariffs**.
- **Independent alerts preserved:** The actual confirmed normal off-peak (23:30–05:30) ON/OFF notifications, joined Power Down and Happy Hour, compact daily and detailed weekly family messages, private technical alerts, notify targets, durable idempotent sending, and Test All (six examples) remain independent. The two Test All legacy Intelligent examples are now explicitly labelled sample Ohme charge events, not real discounts.
- **Documentation corrected:** README, START_HERE and roadmap lead with the commissioned alpha9.239 physical-control baseline and identify the earlier Alpha7/8 pre-install control lab as historical. Distinguish current live paid Agile battery export from the still read-only price-only surplus solar Feed-in First evaluator (#365).
- **No controls changed:** No EV charging command, FoxESS inverter write, day-rate Force Charge authority, Octopus tariff interpretation, Agile prices or scheduling, 15% deliberate-export reserve, 10% household floor, 7kW DNO limit, Power Down or Happy Hour reward and ROI settlement, legacy-source HA registry deletion or automatic safe-first 06:00–06:30 update policy change. Remaining old internal Intelligent code is scheduled for separate dependency-reviewed cleanup under #498.
- **Safety gate:** Full exact-head Black, Ruff, Python pytest/compile, HACS, hassfest and ESPHome panel compile must pass on this coordinated version identity; only then merge and publish the signed/checksummed update bundle. Installed Home Assistant remains on its prior version until separately verified after an allowed update window.

## 0.9.0-alpha9.239 — #405 exact-output Agile publication hot-path and timing breakdown

- **Read-only publisher attribution:** Bounded per-scan counts and wall durations break down the *unchanged* Agile rolling-plan enrichment, inherited publication chain, routing, supplier-booked Happy Hour display, completed Happy Hour physical-flow overlay and HA sensor publication. Available in `coordinator_performance.stage_detail_seconds.agile_publish_*` alongside the existing four publication timings; no extra HA entities, commands or persisted caches.
- **Exact-output small optimisation:** Completed Happy Hour flow integrator ignores sample timestamps **after** the requested half-hour before value parsing/sorting; those future records can neither seed nor contribute to the original bounded integral. Existing 10-minute missing-data rejection, sign treatment, timestamps, duplicate handling, reconciled balance, flow_* display, and financial/ROI ledgers remain unchanged. Regression tests compare outputs directly with the previous algorithm across unordered/duplicate/invalid readings, long future tails and missing coverage.
- **Explicitly unchanged:** The original three live Agile and pre-control settlement publications all execute with their normal state mutation and exactly identical changed-value HA writes; the previous unsafe deferred-publisher idea remains rejected. No new same-scan caching, skipped state-enrichment, planner/EV/cheap-tariff/whole-house charging authority, 15% paid-export reserve/10% physical floor, 7kW DNO, Power Down, Happy Hour accounting, commissioning or safe-first updater schedule changes.
- **Field acceptance still needed:** Compare alpha9.238 20 Nov 09:34 diagnostic (7.065s latest scan; 7.453s recent mean; p95 8.844s, approximately 0.74s per publication) with post-install alpha9.239 per-layer timings and unchanged physical control. No claimed measured coordinator speedup before actual observations. #405 remains open for a subsequent verified high-impact optimisation.

## 0.9.0-alpha9.238 — #405 full-SHA historical fingerprint CPU optimisation

- Historical *settled-day reporting only*: A per-call private pickle reducer serialises **every field of each KEMS Snapshot** more compactly, then computes the full SHA-256 on **every lookup**. No immutable-object assumption, no timestamps-only short cut, no stale cache waiver, no change to global Snapshot pickling.
- Restart-safe cache migration: Old persisted binary SHA-256 digests are verified using the **original full-input legacy hash** once before accepting and converting each entry. Mixed legacy/new digests are explicitly labelled per entry; unverified, changed or malformed values are recomputed as before. Avoid gratuitously invalidating all 90 historical days on upgrade.
- Regression coverage: source nested-field mutations, changed tariff/rates/carried SOC, signed zero, London fold/BST transition, isolated result copies, restart migration and today/tomorrow no-cache policy.
- **Evidence:** Synthetic representative benchmark indicated a possible reduction in settled historical fingerprint time; this is **not proof of live improvement**. Compare alpha9.237 measured 1.198 seconds / 90 hits against multiple post-install alpha9.238 diagnostics. Repeated Agile publication costs remain separate and unoptimised.
- **Safety:** Original physical FoxESS/Ohme commands, EV hold, 15% export reserve/10% household floor, 7 kW DNO, Power Down, Happy Hour, regular cheap import authority, Octopus daytime extra-slot Unconfirmed, financial ledger and ROI unchanged. No new hardware or service writes. Existing safe-first 06:00–06:30 update policy remains in force.

## 0.9.0-alpha9.237 — Ohme savings and supplier tariff declarations

- **#498:** Add a configurable **Ohme Prioritise savings (declared)** switch, default ON to reflect the owner's confirmed app choice. This is a manual assumption, not an Ohme API read or charger command.
- **#498:** Add **Ohme extra-slot tariff (declared)** select: Unconfirmed (default), EV only discounted, Whole home discounted. Store the awaited supplier answer without treating the selection as live proof of a cheap half-hour.
- Add a read-only managed Smart Charge candidate in diagnostics: fresh Ohme Smart charge mode, Charging status, measured power >=0.25 kW, normal off-peak OFF, and manual savings confirmation ON. Stale, Max Charge and unknown observations fail closed.
- **No new daytime Force Charge authority:** The settings and observer never alter tariff rates, dispatch, grid charging, EV whole-site battery hold, FoxESS safety, 7 kW DNO, 15%/10% reserves, ROI or reward accounting. The two entity changes persist without a KEMS reload. Wait for Octopus's tariff answer before enabling the existing whole-home cheap-period path in a separate tested release.
- Preserve safe-first automatic updates 06:00–06:30 when exporting, EV or protected sessions are inactive. Verify defaults and diagnostics after installation.

## 0.9.0-alpha9.236 — Backlog evidence: cold startup, historical gap and ordinary Agile export triage

- **#405:** Add per-scan historical replay-cache SHA-256 fingerprint elapsed time and hit/miss counts, plus base-manager and wrapper current-thread CPU versus non-CPU wall-time breakdown. Initial 55.7s post-update scan included 14.2s historical-worker time and 30.9s manager-wrapper wall time; no algorithm, await order or physical dispatch path was changed, **and no speed-up is claimed** without subsequent field evidence.
- **#487:** List the five longest >10-minute observation gaps with no *recorded* successful update or KEMS/Core lifecycle event, so uncorrelated gaps can be investigated first. A missing event record does not prove no restart. Gap seconds are not metered kWh and do not repair historical completeness or ROI.
- **#446:** Rank the five largest completed, explicitly shadow-settled **ordinary non-Power-down** Agile export discrepancies separately from the event-overlapping list. Include physical sample coverage/gaps/boundary crossings and explicitly flag no independent supplier-meter validation. The physical CT sample income calculation, shadow estimates and recorded financial totals are unmodified.
- **Safety:** Preserve 7 kW DNO, 15% deliberate-export floor, 10% household floor with 12% recovery, cheap-tariff EV isolation, Happy Hour / Power Down priority, source freshness, hardware writes, publisher integrity and safe-first automatic 06:00–06:30 maintenance gate.
- **Acceptance:** New read-only regressions plus full Black/Ruff/Pytest/compile/HACS/hassfest/ESPHome CI. Physical EV session, supplier-meter and multi-morning startup performance acceptance remain open.

## 0.9.0-alpha9.235 — Read-only Agile export audit and coordinator restart attribution

- **#446:** Rank the five largest settled-shadow versus physical snapshot-integrated Agile half-hour differences, with separate positive/negative/absolute totals, source coverage and boundary flags, and explicit overlaps with **completed, physically verified Power Down** sessions. An overlap is context, not proof of cause. No physical/supplier meter or financial settlement is inferred.
- **#405:** Add restart-local coordinator scan indices and first-three-after-setup context to performance diagnostics and slow-scan records. Preserve scan scheduling, the raw timings and synchronous critical control behavior. Full overnight speed acceptance remains open.
- **Safety:** No EV/Ohme, Happy Hour, Power Down, inverter command, battery minimum SOC, DNO, pricing, actual income, ROI, historical backfill or supplier-confirmation changes. 15% deliberate-export and 10% household-only floors and the 7 kW hardware export cap remain authoritative.
- **Validation:** Includes regression coverage for cancelling shadow variances, incomplete physical sampling and verified/unverified Power Down overlap. No change to the safe-first 06:00–06:30 automatic update window.

## 0.9.0-alpha9.234 — Guarded Agile house-demand allocation and paid export recovery

- **Export planner:** The 19 November 18:40 physical diagnostic showed 39% physical SOC, 38.317% conservative physical planning SOC and 5.023 kWh of physically permitted AC export, but the total-discharge ledger reserved all 13.257 kWh for the house by extrapolating an instantaneous 2.914 kW load until 23:30. The separate measured-source-bound house forecast was 6.333 kWh with a 2 kWh independent stored-energy buffer.
- **Correction:** When—and only when—the same-scan physical house budget and SOC evidence are independently verified, reserve future household energy using that already-conservative forecast-plus-buffer AC budget instead of extending the momentary house load across all future half-hours. Always serve the current physically observed house load first, including spikes. The verified physical paid-export AC budget remains the maximum sale entitlement; without evidence, the old conservative path remains intact.
- **Economics and readback:** Discretionary energy, if any, can now be selected by existing Agile highest-price-first scheduling. The planner reports its instantaneous-constant-load projection, independently protected house-energy allocation cap and whether the cap was applied. Actual FoxESS mode, physical SOC and grid CT remain the acceptance authorities; no financial income/ROI is invented.
- **Safety:** Preserve 15% deliberate-export floor, 10% house-only cutoff/12% recovery, 7 kW DNO export cap, 14.5 kW site import cap, Ohme EV battery isolation and tariff proof, Power Down and Happy Hour priority, existing force-discharge physical proof and rollback. No new inverter write API or new supplier-discount claim. Unverified physical SOC, source, forecast or budget keeps paid export fail closed. Automatic installation remains safe-first in the 06:00–06:30 maintenance window and must never interrupt active export/EV/reward sessions.
- **Regression:** Reproduce the 19 November 2.914 kW spike against physically protected 8.233 kWh AC house reserve, assert paid export remains within 5.023 kWh, preserve current household spikes, and prove missing physical budget yields exactly the previous allocation. Full release validation and post-install physical SOC/EV charge monitoring required.

## 0.9.0-alpha9.226 — Read-only Ohme charge-slot observability

- **#498:** KEMS now **observes** the built-in Ohme `ohme.list_charge_slots` action while the ePod is plugged in, with its real, dated `start`, `end`, average `power` (W) and `energy` (Wh). The read runs in a separate HA task at most once per 90 seconds, never inside KEMS's FoxESS/commissioning decision scan. A stopped/unplugged or missing Ohme feed simply suspends optional observations; network errors are isolated and recorded in diagnostics, not escalated into control failures.
- Diagnostic `ohme_charge_plan_observer`: source service availability, read status, observation age, source-native charge-slot sensor state, up to 32 normalized and sorted dated slots, expired/active/overlap/duplicate counts, local-time assumptions for Ohme naive timestamps, and explicit **read-only** flags. Observations older than 180 seconds are not surfaced as current plans. A raw `HH:MM–HH:MM` slot-list string is *never* converted into dated cheap or active slots.
- **#496:** The 18 Nov native Ohme sensor-history CSV contained out-of-order old/overlapping slot text and 03:49 unknown/unavailable transitions. These are diagnostic ambiguities, not proof of a charger fault or of missing supplier cheap tariff. The structured service action is a better observer and retains its own timestamp.
- **No control, tariff, financial or notification authority added:** Ohme's planned slots are not independent evidence of an Octopus **whole-house discounted daytime** tariff. Do not enable extra Force Charge, weaken EV isolation or grid/DNO/SOC limits, or claim reward income from the plan. Bottlecapdave remains the only Octopus provider; the three deprecated megakid Intelligent mappings remain retired. Existing WhatsApp regular 23:30/05:30 start/end remains unchanged.
- This is a read-only field-data improvement. Actual Ohme service responses and the 18 Nov overnight undercharge/WhatsApp phone receipt must still be verified after a safe install and full HA Core restart.

## 0.9.0-alpha9.225 — Single Octopus source, safe Ohme migration and WhatsApp clarity

- **#498:** Retire the separate megakid Intelligent dependency. On startup the old stored `intelligent_slot`, `next_offpeak_start` and `offpeak_end` mappings are removed. The source resolver, discovery and config-entry review no longer reintroduce these unsupported roles. Keep the existing bottlecapdave offpeak state, real import/export prices and Power Down/Happy Hour entities; keep native Ohme for EV status/power.
- **Daytime tariff safety:** For Ohme, bottlecapdave's Intelligent dispatch signal does *not* provide real extra daytime charging events. Ohme planned charge slots are **not supplier cheap-price proof**. KEMS therefore does not invent discounted daytime authority, force high-rate whole-house grid charge or claim a refund on the basis of the charger plan.
- **WhatsApp:** Actual regular 23:30–05:30 start/end alerts continue from the bottlecapdave offpeak binary sensor independently of the removed integration. Technical warnings no longer misleadingly claim energy control operates independently when it is blocked.
- **Diagnostics:** Source provenance includes normal offpeak provider state and read-only `current_start/current_end/next_start/next_end` provider attributes, plus explicit status that Ohme daytime cheap tariff confirmation is unavailable.
- No change to inverter command semantics, 7kW DNO, 15% export target / 10% physical cutoff / 12% recovery, cheap-period EV policy, Happy Hour grid-first rules or financial reward authority. KEMS does not uninstall the user's external integration, mobile automations or notifications.
- **Physical acceptance still required:** The 18 Nov morning undercharge is known, not its exact minute-by-minute cause. Confirm real overnight battery charge to planned target and actual WhatsApp phone receipt at the next normal offpeak boundary; a restarted Home Assistant with 9.224 was already commissioning-ready.

## 0.9.0-alpha9.224 — Restore scheduled cheap charge when optional Intelligent sensor is unavailable; dependable WhatsApp boundaries

- **P0 #496:** A stale/unavailable **optional Intelligent extra-slot sensor** alone no longer fails tariff commissioning **inside the independently authoritative configured 23:30–05:30 regular cheap schedule**, provided real price/other tariff inputs remain current. It also no longer blocks normal daytime Self Use/export with no active EV charging and explicitly unconfirmed Intelligent authority. Missing import rates/other tariff fields and unresolved EV-active extra slots still fail closed; no missing Intelligent signal is accepted as an extra cheap period.
- **Family WhatsApp #496:** Observe the separate Octopus ordinary off-peak binary entity to send actual start/end boundaries, even if the Intelligent extra-slot feed is unavailable. Persist normal offpeak baseline/dedupe keys independently, avoid double announcements when both raw binaries change together, never invent an event on integration restart or on an unavailable source.
- **Private WhatsApp:** Alert after five minutes if commissioning is actually blocked by stale tariff evidence. This reporting-only alert does not drive energy control.
- No new FoxESS command API, battery SOC floor, DNO, Ohme EV authority, grid import cap or money/ROI adjustments. Post-install genuine overnight charge and handset receipt remain to be physically checked.

## 0.9.0-alpha9.223 — Independent metering evidence and historical coverage clarity

- **FoxESS counter evidence (#352):** Inspect candidate cumulative import-counter reports on **every KEMS coordinator scan**, instead of only when the separate sampled-history recorder accepts a row. Continue to store only fresh, source-bound, at-least-15-minute-apart real HA reports; no fabricated kWh or backfill.
- **Counter provenance:** Diagnostics now disclose number of read-only checks, accepted evidence batches, last check timestamp and whether candidate reports are fresh enough to sample. These values do **not** prove physical meter independence, supplier settlement or authorise use in Happy Hour credit/ROI.
- **Historical coverage (#487):** Report how many days have persisted recorded totals separately from days that fail the strict 99.9% **simulation replay** threshold. Explicitly disclose zero independently meter-verified complete days. No legacy flag promotion, financial reinterpretation or missing-interval estimation.
- **Solar/EV safety scope:** Keep existing price-ranked store-versus-export optimisation and confirmed-cheap grid-powered house/EV battery hold unchanged. #365 solar physical decision, #349 Happy Hour no-discharge, #451 15%/10% parity, #405 performance and #446 supplier export reconciliation still require live evidence.
- **Release guards:** No new FoxESS/Ohme writes, tariff/ledger changes, physical safety-floor changes or update-window changes; regression tests for independent meter observation and coverage disclosure.

## 0.9.0-alpha9.222 — Refund-adjusted daily WhatsApp energy total

- **Daily family recap:** The one-line Energy total now reports the canonical **TOTAL ENERGY COST (after estimated Happy Hour refund)** for the matching completed day, including electricity and gas, standing charges, Agile export income and supported unsettled Happy Hour credits, instead of showing the gross figure.
- **Fallback and clarity:** If the canonical comparison is missing, incomplete or stale for that day, use the recorded period's after-refund estimate only when supporting ledger data exists. Negative net costs show as `−£x.xx` instead of ambiguous negative-pound formatting.
- **Scope:** Keeps the daily message to date, grid import/export, solar and one net total; weekly detail is unchanged. No impact on control, FoxESS, Ohme, battery SOC reserve, export dispatch, or updater safety guards.
- **Regression:** Daily refund scenarios, stale date rejection and legacy coverage expectations tested; GitHub validation required before publishing.

## 0.9.0-alpha9.206 — Repair final runtime Compare refund parity

- **Cause confirmed with installed 9.205:** The packaged dashboard displayed the correct effective Live value, but the legacy Alpha9.5 presentation layer replaced Compare → Live with the gross `sensor.kems_whole_home_observed_cost_today`. Alpha9.37's later dashboard contract replaced the KEMS and side-by-side cards, but did not repair Live; it also retained gross Live in the comparison table.
- **Runtime fix:** Repair Compare → Live and the side-by-side financial table *after* that legacy rewrite, using the same `sensor.kems_energy_cost_comparison` **effective after estimated, unsettled Happy Hour refund** fields as Home. Include a clearly labelled pending refund and adjust live system value vs no system. Keep gross meter figures and counterfactual KEMS/no-system totals separate.
- **Regression:** Reproduce the genuine Alpha9.5 overwrite using its checked-in historical card and render the final managed dashboard against 15 November 22:24 observations: gross £3.74, estimated refund £4.74, effective -£1.00, electricity -£2.20, no-system £12.12, Live system value £13.12.
- **Safety:** Financial presentation only. Do not touch battery reserve SOC, export optimisation, hard 10% cutoff, EV charging, Power Down control, Happy Hour dispatch, inverter write paths, or DNO export limit.

## 0.9.0-alpha9.205 — Consistent Live totals and Octopus gas rollover

- **Live bill parity:** The Compare → Live headline, electricity value, side-by-side comparison and system saving now deduct the same independently recorded **estimated Happy Hour refund** as Home → Today's actual costs. Keep gross bill figures and later Octopus account settlement distinct; do not infer credits for hypothetical KEMS/no-system scenarios.
- **Gas rollover:** Prefer the chronologically latest Octopus accumulative daily gas usage and cost for each calendar day, not the daily maximum. An older previous-day reading can persist after midnight, then reset lower; the old maximum masked the genuine current values (15 November diagnostic: 19.546 kWh/193p in KEMS versus latest 10.839 kWh/120p from Octopus). This also corrects the gas contribution in Without KEMS and related reporting.
- **Evidence and safety:** New test reproduces exact 15 November ledger mismatch, tests dashboard source/package parity, and covers gas midnight carryover and out-of-order snapshots. No changes to FoxESS, Ohme, dispatch, 15% deliberate export target, physically verified 10% house cutoff, 12% recovery, export DNO cap or safe-first maintenance window. Happy Hour refund remains **pending estimate**, never a supplier-settled claim.

## 0.9.0-alpha9.204 — Happy Hour physical-flow truth and 15% label clarity

- **Completed Happy Hour display:** When a booked half-hour has independently observed grid import but source readings fail the conservative energy-balance check, publish only the proven import and mark battery/solar routing **UNVERIFIED** instead of displaying stale simulated battery discharge. Missing physical meter coverage also fails closed; never interpolate absent readings or alter credit receipts/ROI.
- **Agile status clarity:** Explicit verified physical `planning_target_reached = false` now prevents a low digital-twin SOC from incorrectly claiming the 15% deliberate-export target was reached. This corrects human-facing labels only, not dispatch modes or decision authority.
- **Proven overnight protection:** User confirmed the household switched to grid import and battery held at 10% during the 14–15 November physical cutoff test. The 15% deliberate-export / 10% house hard floor / 12% recovery policy is unchanged.
- **Scope:** No changes to FoxESS/Ohme/Octopus writes, power controls, supplier settlements, EV isolation, DNO 7 kW cap, Power Down ROI, full underlying history or 06:00–06:30 safe-first update window. Validation and post-install Happy Hour display verification required.

## 0.9.0-alpha9.188 — Verified 15% paid-export / 10% household handover

- **Two separate limits:** Paid battery export remains planned and physically protected at **15% SOC**, including the forecast household reserve until the next cheap period. Only normal household Self Use may use the battery down to **10%**, and only with a confirmed unplugged vehicle or independently verified Ohme pause.
- **Safe inverter order:** Once deliberate Force Discharge has stopped, switch and verify FoxESS **Self Use before lowering Min SoC (On Grid)** to 10%. Do not lower the register while Force Discharge could still export battery energy.
- **Physical confirmation:** Check the independent FoxESS Min SoC (On Grid) sensor, not just the command entity or successful Home Assistant service call. If the command says 10% but the sensor has reverted to 15%, reissue the command only when authorised, with a 120-second cooldown between unsuccessful attempts; report the mismatch rather than claiming it is applied.
- **Failure path:** Retain verified Self Use when the 10% floor is unconfirmed, to avoid re-imposing the pre-KEMS 15% baseline. Failure to verify the Self Use transition retains the original safety restoration path. A 15% floor is conservative and may lead to temporary extra grid import; no hardware violation is inferred from the report alone.
- **Scope:** No changes to EV connected/charging holds, confirmed cheap Force Charge, Happy Hour, Power Down, the DNO 7 kW grid export ceiling, the 15% deliberate-export cutoff, or the 06:00–06:30 safe-first no-active-export update window. Regression checks and physical post-install testing required.

## 0.9.0-alpha9.187 — Verified EV restart floor and lower-overhead Agile publication

- **Connected EV restart protection:** During a positively confirmed cheap/Intelligent period, pre-arm a FoxESS Min SoC (On Grid) at or above the observed battery SOC (with a 1pp bounded margin) before switching a connected idle EV from Force Charge to Self Use. Require the physical MinSOC readback before mode handover; if it cannot be verified, retain the existing work mode and retry on a later scan, without restoring a low baseline.
- **Scope:** Do not alter the separately opted-in paused-Ohme household-only bridge outside cheap periods, 15% deliberate paid-export cutoff, 10% household floor, 7kW DNO limit, Power Down or Happy Hour precedence. Software coordination and periodic scans are not an electrical EV interlock; the transition safeguard still needs KH7 live validation.
- **Agile performance:** In the coordinator only, defer one redundant initial read-only Agile presentation cascade until the guaranteed authoritative same-scan settlement publication. All historical exact-input SHA-256 checks, current-day numerical comparisons, forecast inputs, physical control, settlement and state data continue to run; standalone manager calls still publish immediately. Instrument the deferral and verify scan speed after installation.
- **Display and price evidence:** Rename Live Data battery labels as measured FoxESS SOC, preserve the explicit advisory simulation comparison, and state that missing Agile half-hours remain unknown without inferred values.
- **Testing and rollout:** Add regression tests for the cheap handover guard, failure boundary, scoped publication and UI semantics. Retain safe-first 06:00–06:30 update installation only when not actively exporting.

## 0.9.0-alpha9.186 — Verified paused Ohme enables optional 10% household-only reserve

- Add a **separate, default-off** `ohme_idle_house_bridge_enabled` control option because this introduces a new explicit Ohme mode write outside the Happy Hour reward session. With the option enabled, KEMS may pause the uniquely reviewed Ohme ePod near the 15% export reserve while paid Agile export is idle and the EV is physically connected but not drawing power.
- Require the actual Ohme mode to read back **Paused**, with two distinct fresh zero-power reports, before lowering FoxESS Min SoC (On Grid) to **10% for household Self Use only**. Ordinary 'plugged in, 0 kW' never authorises the lower floor. Existing 15% deliberate export cut-off, staged export proof, Happy Hour and Power Down authority are unchanged.
- Before resuming KEMS-owned Ohme Smart charge, require physical readback of a protective FoxESS Min SoC value at or above current battery SOC and at least 15%. Store pause ownership before writing so a restart never forgets it. A safety fault leaves the charger paused rather than exposing the battery; restoration waits for proof.
- This is a **software-coordinated pause**, not electrical isolation: an external Ohme user or app can override it between scans. It must not be claimed as absolute anti-discharge protection without an independently verified hardware interlock. Confirm the physical behaviour on the live KH7 before relying on it.

## 0.9.0-alpha9.185 — Reviewed FoxESS Modbus 1.16.0 KH7 control compatibility

- Restore the commissioned KH7 control backend after FoxESS Modbus updated from 1.15.0 to 1.16.0: explicitly allow **only** the two reviewed upstream versions; missing and unreviewed versions continue to fail closed. Keep the original latest-reviewed-version diagnostic key and add the full version allowlist so compatibility decisions are auditable.
- Upstream 1.16.0 review: KH remote-control register and power-setpoint mapping remains unchanged; the remote-control manager adds an overlapping-update guard. The changed H3 inverter-battery-power register in 1.16.0 is **H3-only**, not the KH7 mapping. Keep KEMS command binding, physical readback, 1 kW first-export staging, independent battery/grid proof and three-strike safety logic unchanged.
- Preserve all other authority gates, including explicit Agile paid-export selection, reviewed 7 kW export-power-limit readback, 15% paid-export reserve, 10% absolute home battery floor, EV battery-drain protection, Happy Hour no-discharge, Power Down rewards and the automatic 06:00–06:30 safe update window with no installation during export.
- Add exact-version regression coverage (including absent/future versions) and version-to-backend gating checks. Source review and CI do **not** substitute for an on-device staged live-control confirmation after installation.

## 0.9.0-alpha9.184 — Agile reporting efficiency and auditable financial/telemetry evidence

- Suppress exact duplicate state-and-attribute Home Assistant writes **only in the initial read-only Agile comparison publication**. Continue immediately publishing changed price, SOC, tariff, plan and reporting attributes; retain synchronous settlement, final deadline, direct-call and control update behaviour. Record initial writes and suppressed duplicates for subsequent field timing checks.
- Explicitly flag reported physical export income alongside zero displayed current-day export kWh without modifying either actual measured value or replay ledger; further source/interval reconciliation remains evidence-gated.
- Explain old FoxESS sensor report timestamps corroborated by fresh numeric siblings on the *same registered Modbus device*, versus genuinely rejected stale fields. Do not weaken original freshness, commissioning or proof checks.
- Clearly separate ROI-included provisional partial Happy Hour credit, completed meter-supported estimates and supplier-confirmed settlement; none is represented as paid without source confirmation. Normal Agile Power Down export is never counted twice.
- Add regression coverage for unchanged/changed initial publication, settlement and direct publisher preservation, lookup fail-open, source corroboration and reward provenance.
- No changes to physical FoxESS writes, Ohme EV charging, 7 kW DNO export limit, 15% deliberate export reserve, 10% absolute household floor, Happy Hour/Power Down authority, or 06:00–06:30 safe-first update window with installation blocked during active export.

## 0.9.0-alpha9.183 — Overnight coordinator and ROI reporting stability

- Coalesce a redundant final-deadline Agile flow publication while preserving settled-SOC first publication, same-scan continuity and mandatory final publication; instrument coordinator wall-clock vs thread CPU time for slow scan attribution.
- Fix nullable reward audit fields in ROI dashboards and clarify cheap charging display after the slot becomes active; retain historic-adjustment-aware lifetime house/whole-home total state classes.
- Keep all FoxESS, EV, event, export-limit and battery safety rules unchanged.

## 0.9.0-alpha9.182 — Maintain physical paid-export proof through temporary house-demand absorption

- After the first valid 1 kW incremental Force Discharge sample, retain that **verified** battery-discharge-plus-grid-export observation for at most 180 seconds if subsequent solar-safe samples merely show that the household consumed the export headroom. This is inconclusive, not a physical hardware failure.
- Promote full bounded export **only after two distinct physical sensor publications** (fresh battery and grid-export reports) with independently verified active Force Discharge, correctly bound 7 kW hardware export ceiling and positive net grid export. Repeated coordinator scans of the same physical reading do not count.
- Reset a partial sample after mode exit, unsuccessful command, expired window, CT/inverter disagreement, solar-only export or real hardware failure. Preserve three real failure strikes, the 1 kW staging ceiling, session-scoped proof (never persisted/reused across restart), commissioned limits and all EV/reward control.
- Add regression tests reproducing the 4 Nov 18:31 2.009 kW Force Discharge vs 2.492 kW household load, duplicate reports, expiry, mode exit and wrong export-limit readback. No extra scans, background tasks or reporting load.

## 0.9.0-alpha9.181 — Reduce redundant synchronous Agile settlement reporting

- Coalesce the intermediate Canonical Flow publication **only** while the enclosing Deadline Settlement owner guarantees a complete, synchronous final publish after the same-scan canonical, solar and deadline overlays. Direct Canonical and Solar callers still publish normally.
- Keep the mandatory first settled-SOC/price/rolling-control publication, the Flow owner publication, every reconciliation calculation, and the final Deadline publication intact. No asynchronous queue, new cache, stale-state shortcut or disabled SOC continuity.
- Expose `deferred_canonical_flow_publications` in the existing per-scan publication coalescing diagnostics. The pre-upgrade reference was 4 underlying Agile publication passes consuming 1.254 seconds (6.713-second scan); assess measured improvement only after the new release runs in HA.
- Test direct callers, same-scan corrected SOC/price/solar/deadline states, exception flag cleanup, and unmodified coordinator/control boundary. Preserve FoxESS/Ohme write authority, 7 kW export cap, 15% paid-export floor, 10% household minimum, Power Down/Happy Hour reward accounting and 06:00–06:30 no-active-export auto-install gate.
- Require exact-commit Black, Ruff, full pytest, Python compilation, HACS/Hassfest and ESPHome panel compile.

## 0.9.0-alpha9.180 — Commissioned reward-history recovery and true EV SOC display

- Scan the independently joined Octopus Weekend Happy Hour feed back to the configured financial commissioning date **for financial evidence only**; the existing seven-day live booking/charging authority is unchanged. Persist each historical joined one-hour booking identity in the dedicated ROI journal so it remains auditable after the upstream feed expires.
- Value old Happy Hour hours provisionally **only where retained five-minute KEMS grid-import snapshots and their captured historical import prices cover witnessed intervals**, with a maximum 390-second adjacent sample gap. Missing minutes, tariff gaps, unconfirmed bookings and periods without samples remain pending. Label these estimates as lower-confidence than the dedicated physical-meter hour receipts; do not invent meter readings or mark supplier settlement complete.
- Show known-hour and known-Power-Down-event coverage, included versus pending evidence, and explicitly that supplier history discovery may be incomplete. Older Power Down events without independent bonus/baseline proof remain pending; regular Agile export is never double-counted.
- Prefer the **fresh vehicle-integration SOC** for the displayed KEMS EV battery percentage (for example 83% over a stale unplugged Ohme 99%). Fall back to Ohme for unavailable or stale vehicle observations; physical EV charging authority, snapshot, Ohme write cadence and plugged/charging guards are unchanged.
- Keep historical backfill memoised per completed joined-hour identity to avoid repeated whole-history scans in the fast coordinator; existing Agile publication timing remains instrumented. Do not claim a measured fix to the separate synchronous settlement publication bottleneck without a safe behavioural proof.
- No changes to live FoxESS writes, Power Down/Happy Hour dispatch, 7 kW DNO limit, 15% paid export reserve, 10% household hard floor, EV battery protection or the 06:00–06:30 safe-first installation gate. Gate release on full validation.

## 0.9.0-alpha9.179 — Reconciled reward evidence and restart/performance observability

- Reconcile the completed-hour Happy Hour financial receipts with separately recorded, partially witnessed ROI estimates by exact independent one-hour booking boundaries. Show the complete-hour and provisional tiers, their differences, coverage, and rate evidence together in diagnostics; a partial estimate never becomes a verified receipt and neither proves supplier settlement. No extra credit or missing meter samples are invented.
- Add bounded per-layer settlement publication timing counters for the restart SOC anchor and underlying Agile reporting chain. Retain each original synchronously sequenced SOC, tariff, shadow and publish calculation; this **measures** the remaining bottleneck and does not promise a speed-up until field timings support a safe optimization.
- Observe future Home Assistant `homeassistant.restart` service calls via a read-only bus listener, exposing only the timestamp and whether user/parent context exists. Never log identifiers, service arguments, or infer who initiated a restart. Existing November 4 09:44 request remains unattributed.
- No changes to FoxESS write authority, EV hold/SOC sync, Agile price recovery, Power Down control, Happy Hour booking or charging, 7 kW export ceiling, 15% paid-export cut-off, 10% home-use floor, or safe-first 06:00–06:30 no-active-export installation window.
- Gate merge/publication on exact-commit Black, Ruff, full pytest, Python compile, HACS/Hassfest and ESPHome panel compile.

## 0.9.0-alpha9.178 — Provisional reward earnings until confirmed

- Add *provisional* Happy Hour bill-credit estimates for individually Octopus-confirmed reward hours with physically witnessed but incomplete grid-import coverage. Integrate only observed meter intervals no more than three minutes apart; never invent missing meter samples, extrapolate to the entire hour, or exceed 16 kWh per hour.
- Persist the observed import tariff along with newly captured Happy Hour physical meter samples. For legacy samples without saved tariff, permit an explicitly low-confidence, **adjacent completed verified-hour indicative rate proxy**. Without metered energy or a defensible rate, the amount remains pending.
- Credit the provisional partial-hour value to actual ROI under the same unique hour key. Once a completed hour receipt becomes available, replace its provisional value rather than counting two amounts. Both stages remain Octopus-unsettled pending supplier proof.
- Show provisional and meter-supported reward totals separately in ROI sensors and dashboard, with event-level meter coverage, tariff basis, confidence and evidence in the audit.
- Show modelled normal Agile export income alongside each Power Down event as context. It was already counted in the base physical ROI and is **never added a second time**. Any extra Power Down bonus requires event-specific reward-rate and reduction evidence; unknown extra awards remain unknown, not imagined.
- No changes to Happy Hour join authority, Power Down dispatch, FoxESS live control, 7 kW grid export ceiling, 15% intentional export cut-off, 10% house floor, EV protection or 06:00–06:30 no-export update policy.

## 0.9.0-alpha9.177 — Itemised ROI reward provenance and supplier-settlement audit

- Explain every Happy Hour and Power Down reward included in actual ROI using the existing persisted event-level reward journal, with event ID where independently known, original date/window, estimated value and evidence source.
- Correlate Happy Hour receipts against independently confirmed Octopus joined bookings by exact one-hour boundaries. The verified 1 November 12:00–13:00 hour can show joined event 8067; the second hour (8068) remains pending rather than fabricating a credit.
- Show completed Power Down events with missing bonus or baseline as pending. The 3 November session 8135 has physically verified export but no separately established reward amount, so its Agile export remains counted normally and no bonus is invented.
- Expose a bounded, read-only reward audit via `sensor.kems_roi_reward_audit`, the ROI dashboard and diagnostics, including the source of existing historical bonus estimates such as the previously opaque £0.56.
- Preserve 9.176 financial totals and reward idempotency; no changes to the physical energy ledger, Octopus booking, FoxESS commands, 7 kW DNO limit, 15% deliberate export cut-off, 10% household floor, EV battery protection or 06:00–06:30 no-export update policy.

## 0.9.0-alpha9.176 — Reward-inclusive actual ROI, with supplier-settlement provenance

- Count completed, individually verified Happy Hour import bill-credit estimates toward displayed actual ROI from the financial commissioning date. Preserve the original gross metered bill and historical tariff rate. A supplier credit is **not** marked settled until Octopus confirms it.
- Count the **additional** Power Down reward only when a positive modelled bonus amount, rewardable reduction and successfully completed physically verified event are all available. Normal Agile export earnings are already included and must never be added twice. Missing bonus/baseline remains unknown, not £0 earned.
- Persist the once-per-event reward journal across restart and history retention independently of inverter control. Show separate Happy Hour and Power Down ROI estimates and an unsettled-rewards total on the ROI dashboard.
- Apply a read-only ROI overlay rather than rewriting metered energy, physical daily import/export figures or historical value fields. Estimated rewards cannot mark permanent supplier payback complete.
- No change to Octopus booking authorisation, FoxESS write authority, 7 kW grid-export limit, 15% deliberate-export target, guarded 10% household minimum, EV charging protections or 06:00–06:30 no-export maintenance gate.

## 0.9.0-alpha9.175 — Weekend Happy Hours variable-token and booking evidence (candidate)

- Read the genuine Octopus GraphQL Weekend Happy Hours token balance from the unique account coordinator, irrespective of the presence of the public Power Up event entity. The upstream public sensor's balance / 2 is labelled a legacy estimate, **not** guaranteed hours. The token price per event is unknown; Octopus remains booking/eligibility authority.
- Preserve night-before (Saturday or Sunday) selection with verified import/export Agile price coverage. Enforce a **single two-hour allowance per weekend**, not two separate daily allowances. Retain Saturday joined-event evidence when considering Sunday booking eligibility.
- A successful booking-service response becomes a pending acknowledgment. Do not make a second booking, authorise live Happy Hour free import, or add a financial receipt until the independently joined Power Up event feed confirms the booked hour. Preserve idempotency and expose the pending state; rejected bookings remain failures with a cooldown.
- Correct the **read-only** FoxESS Force Discharge shadow parity to compare the total setpoint (house support plus grid export) against the total live command, rather than comparing grid-only export with total discharge. Add explicit no-hardware-write parity regression coverage; actual FoxESS dispatch is not changed.
- Include behavioural regression tests for raw tokens, misleading /2 legacy figures, ambiguous source rejection, weekend cap and acknowledgment-versus-joined-event authority. Preserve the 9.173 verified actual-import estimated-credit ledger; do not fabricate missing November 1 meter evidence or Octopus supplier settlement.
- **Release gate:** full pytest, Ruff, Black, HACS/Hassfest and ESPHome CI must pass before merging; deployment only in the configured 06:00–06:30 no-active-export maintenance window. Power Down, 7 kW export ceiling, 15% deliberate export target, guarded 10% house minimum and EV discharge protections unchanged.

## 0.9.0-alpha9.174 — weather resilience and independent shadow reserve parity (candidate)

- Defer one read-only Solar continuity settlement publication *only* when the outer Deadline owner guarantees the same-scan final publish after both solar and deadline enrichment; direct Solar callers publish immediately, and the defer flag always resets on error. Add AST-backed behavioural tests for direct publication, combined fields and exception cleanup. This targets one redundant heavy pass, not the entire P1 #405 bottleneck; verify actual timing on the next overnight diagnostic.

- Correct the read-only shadow command validation mismatch: no deliberate export can use the guarded 10% household SOC floor, while paid battery export still requires the configured 15% reserve, and island protection retains the separate island reserve. No changes to physical FoxESS commands or the live control gate.
- Exponentially back off Open-Meteo outages (5, 10, 20, 40, then 60 minutes), reduce repeated log floods and retain only same-day, at-most-six-hour-old cached weather evidence; beyond that KEMS falls back to other available forecast sources rather than treating stale Open-Meteo as fresh.
- Retry a transient DNS/connection failure once during read-only GitHub release metadata discovery. HTTP errors, release verification, checksum and all safe-first installation protections remain unchanged.
- Add isolated behavioural tests for weather backoff/cache age and independent shadow reserve constraints. **Pending full CI and release review.**
- The 1 November missing Happy Hour second-hour credit cannot be certified from the saved 13:48-last-meter-sample and grouped booking: do not invent import, independent booking or supplier refund. Performance issue #405 and hardware proof issues #349/#352 remain independently open pending measured fixes/physical evidence.
- Preserve 7 kW export cap, 15% paid-export cutoff, guarded 10% verified-unplugged household self-use, no battery discharge into EV, Power Down and active Happy Hour authority, and 06:00–06:30 no-export updates.

## 0.9.0-alpha9.173 — consistent Happy Hour bill estimates and missing-proof diagnostics

- Fix Live Data and History displaying gross Happy Hour import costs as if no refund existed: calculate estimated credited kWh/credit and effective electricity import, electricity and full energy cost separately for every retained period. Main Home costs, daily card, 7 history periods and generated Energy Cost cards use the same canonical financial fields.
- Keep gross day-rate grid-import charges, original tariff history, standing charge and export earnings untouched. Octopus's later Happy Hour account credit is **estimated and unsettled**, not an already-paid refund or a literal 0p supplier import rate. Historical credit is never repriced using today's import rate; period aggregation uses persisted dated verified reward receipts.
- Preserve gross-basis Live Data vs KEMS savings comparisons to avoid presenting unlike bases as measured optimisation; show effective Live totals separately and label the estimated credit explicitly.
- Add bounded read-only per-window diagnostics with statuses for saved verified receipts, genuinely independently booked hour without complete meter/tariff proof, and legacy grouped sessions that do not prove separate rewards. The 1 Nov second-hour 13:00–14:00 gap is **not** fabricated, interpolated or marked settled; issue #419 remains open.
- No change to EV or FoxESS control, physical 7 kW export limit, paid 15% battery cutoff, guarded 10% household self-use, Power Down, Happy Hour physical import permissions or 06:00–06:30 no-active-export safe updates. Full CI required before auto publication.

## 0.9.0-alpha9.172 — durable independent Happy Hour accounting confirmations

- Persist each genuinely confirmed one-hour Octopus joined reward (including its event ID/code and source) immediately, even if the physical grid import meter is temporarily stale or unavailable. Adjacent two-hour dispatch/display groups are no longer submitted to the financial evidence recorder as independent booking proof.
- Keep one 16 kWh allowance per individually authorised hour; no pooled allowance, duplicate credits, or fabricated missing meter samples. Save confirmation provenance and physical import observations independently; retain both across normal Home Assistant restarts and disappearing joined-event feeds.
- Historical Sunday 1 November 2026 figures are reconstructed **only where independently evidenced** by saved booking and complete physical tariff/meter history. The observed two-hour total (10.949 kWh; 392.881p indicative credit) is not automatically written back if the stored second-hour meter trail ends at 13:48. Credit reporting remains read-only and does not change gross import, supplier settlement or physical control.
- Add automated tests for adjacent bookings, rejection of merged two-hour evidence, stale meter confirmation, restart retention, and storage failures. Preserve 7 kW DNO export limit, 15% paid-export cutoff, guarded 10% confirmed-unplugged household Self Use, EV discharge prevention, and the 06:00–06:30 safe-first update window.

## 0.9.0-alpha9.171 — synchronous Tomorrow publication consolidation and guarded household SOC floor

- Remove an intermediate heavy Tomorrow handoff publication only when its calling FlowPresentation manager guarantees the final canonical flow is published before the same synchronous settlement reconciliation returns. The first pre-control SOC/price publication remains mandatory, changed Tomorrow data still reaches Home Assistant in the same scan, and direct handoff callers still publish independently. The latest diagnostics showed ~0.6 seconds per intermediate publication; verify actual reduction after installation.
- Permit physically configured FoxESS MinSOC 10% solely for ordinary paid-export idle Self Use with externally verified Ohme unplugged status, confirmed noncharging and zero EV power, no Power Down/Happy Hour/Intelligent hold, no stale EV grace and hardware number minimum allowing 10%. Paid battery-export cutoff remains 15%, and EV-connected, charging, unknown/unavailable and force-discharge paths retain existing minimums. This does not change commissioning/baseline restoration or bypass inverter safety.
- Preserve 7 kW DNO, evidence-only Happy Hour accounting, EV battery protection and safe-first 06:00–06:30 no-export auto-update. Sunday 1 November second-hour credit remains unverified.
- Compare the actual overnight 03:00–07:45 performance after installation rather than claiming this ends all slow scans.

## 0.9.0-alpha9.170 — lower Agile state-write load and correct all-time Happy Hour credit

- Coalesce *any* byte-for-byte unchanged Agile Home Assistant entity state and attributes inside the existing synchronous pre-control settlement scope, including the first publication of an entity. New or changed same-scan tariff, SOC, Tomorrow handoff and flow data publish immediately. HA lookup/comparison errors fail open to the original write. No cache, no altered async boundary, and no physical inverter control changes. New counters separately show first-pass unchanged suppressions so performance improvement is measurable against alpha9.169.
- Correct lifetime/all-time Happy Hour estimated credit and eligible import to sum previously persisted daily financial rows and the live tracking day, exactly once. The all-time report previously showed 0p while November/year/financial showed 261.729p from 7.294 kWh. Preserve original gross import and supplier-settlement status.
- Do not invent the missing 1 November 13:00–14:00 second-hour credit: independent booking and physical meter coverage remain incomplete in available on-device records. Issue #419 remains open.
- Preserve 7 kW DNO grid export limit, 15% paid-export cutoff, 10% household hard protection, EV connected-idle export, Power Down and Happy Hour controls. Automatic safe-first updates remain 06:00–06:30 and avoid active export. Validate the next 03:00–07:45 slowdown separately; no unmeasured improvement claim.

## 0.9.0-alpha9.169 — Happy Hour booking proof and safe updater checks

- Preserve independently confirmed one-hour Happy Hour reward windows before adjacent booked sessions are grouped for display. Capture physical meter samples up to ten minutes beyond the confirmed end, **for financial evidence only**, never live charging authorisation.
- Add exactly one retry for transient GitHub asset timeouts and HTTP 500, 502, 503 and 504; reject invalid checksums, version mismatches, wrong media types or 4xx without retry. Continue to install only in the existing 06:00–06:30 safe-first window and never during active export.
- Add bounded publication pass count, measured Agile publisher wall/CPU time to settlement diagnostics. No phase, async boundary, inverter control, same-scan publication or safety logic changed. **Early-morning slow scans are still under investigation (#405); this is instrumentation, not a claimed performance fix.**
- The Nov 1 second-hour refund is still not independently recoverable from the existing merged booking evidence and partial physical coverage. Preserve the verified first hour; investigate #419 without inventing import or booked sessions.
- Preserve 7 kW DNO export limit, 15% paid-export cutoff, 10% household floor, EV connected-idle export, Happy Hour and Power Down controls.

## 0.9.0-alpha9.168 — historical Happy Hour refund recovery after restart

- Fix the second observed 1 November regression: the independently verified physical meter recorder pruned completed reward-hour windows and samples only six hours after the event. The earlier proof was removed from memory before Alpha9.167 could persist the first-hour financial receipt.
- Retain the confirmed physical reward-hour timeline for seven days (bounded to 1,500 samples) across normal Home Assistant restarts. Existing storage path and schema remain unchanged so the previously saved meter data can potentially be rehydrated during the next safe update.
- Reconstruct **completed one-hour reward receipts only** from independently confirmed persisted windows, *complete measured* physical import coverage, and consistent historical KEMS import tariff readings from the original hour. Do not reprice yesterday's Happy Hour using today's 6.6p/kWh cheap rate, extrapolate missing meter intervals, or treat publicly advertised events as booking proof.
- Preserve recovered receipts across subsequent days and attribute historic reward credit to the original day's existing bill-equivalent ledger (not tomorrow's usage). Leave gross import, export, gas and supplier-settled status untouched. If old storage or historical tariff evidence is missing, mark recovery incomplete rather than invent a payment.
- Record physical ledger load status and configured retention days for diagnostic verification. New tests cover morning restoration, independent hour caps, mixed or missing tariff evidence, missed meter samples, source rebinding and seven-day expiry.
- **Physical safety unchanged:** no modification to FoxESS writes, charging, EV policy, export planning, DNO 7 kW limit, 15% paid-export cutoff, 10% household floor, Power Down or Happy Hour live authorisation. Simulated SOC differs from physical SOC by design; read-only reporting needs separate review.
- Publish only after pytest, Black, Ruff, HACS, hassfest and ESPHome validation. Auto installation must be deferred to the configured **06:00–06:30** safe-first window and vetoed while export or other guarded activity is active.

## 0.9.0-alpha9.167 — completed Happy Hour receipt durability

- Fix the observed 1 November 2026 regression where **two confirmed Weekend Happy Hours (7.294 + 3.655 kWh)** were initially worth approximately **£3.93** but fell to **£1.31** when the 12:00 booking aged out of Octopus's live joined-event feed.
- Financial reporting can now use independently confirmed **one-hour** reward windows already persisted by the physical grid-import recorder. These windows are strictly financial evidence for **completed** hours; they cannot authorise future Octopus booking, live charging, control commands, or any inverter write.
- Persist per-hour verified import, indicative rate and estimated credit in the lifetime store; retain completed receipts through disappearance of the live booking/plan and Home Assistant restart. Keep a same-day high-water safeguard on previously verified cumulative credit and energy. Never rewrite gross smart-meter import or claim supplier settlement.
- Test the 1 November two-hour regression, joined-feed expiry, restart/rate-change receipt restoration, and rejection of unconfirmed, future or incomplete reward windows.
- **No physical export/control policy changes.** A separate 17:27 observation (2.015 kW metered grid export with zero planned deliberate export while FoxESS reports Self Use and a retained 7 kW Force Discharge setpoint) needs time-aligned physical verification before changing command semantics. DNO export ceiling, 15% paid export cutoff, 10% house floor, EV hold, Power Down and maintenance safety remain unchanged.
- Release/install only after CI validation, and defer the actual Home Assistant restart to the configured **06:00–06:30 safe window** with no active export.

## 0.9.0-alpha9.117 — safer unplugged Ohme continuity and commissioning diagnostics

- Stop unnecessary paid-Agile pauses while Ohme **freshly confirms unplugged** but its zero-power field is missing or old and FoxESS grid-import reads remain unchanged. A non-stale grid-import value may be up to 180 seconds old for this explicit-unplugged proof only, matching the existing control data freshness contract; household load still needs a recent reading, grid import must remain low, and the final export guard independently rechecks the session-only physical proof.
- Connected or uncertain EVs retain the stricter 35-second site corroboration and connected-idle source checks. Positive charging power, connected/charging status, missing physical measurements and genuinely stale evidence still veto export. This does not electrically isolate a shared bus and cannot guarantee instantaneous detection of a newly started charge.
- Add a bounded, non-persistent list of the latest eight **failed** FoxESS whole-site power-balance samples to the commissioning diagnostic, with timestamps, five physical power values, per-source ages, residual and tolerance. The original 90% / last-60 commissioning requirement, physical reserve, DNO export ceiling, Force Discharge proof, safety releases, and overnight Force Charge conditions are **not changed**.
- No changes to scheduling, simulation, ROI, No KEMS baseline, dashboard or the automatic maintenance-window guard. Intended for deployment only through the existing 06:00–06:30 safe automatic maintenance window, and only once CI passes; unattended installation/restart should defer if physical energy activity blocks it.
- Regression tests cover unplugged proof, connected/uncertain and charging vetoes, out-of-date meters, spoofed evidence, bounded failed-sample reporting, and unchanged commissioning threshold. Inspect the following day's physical logs before declaring live proven.

## 0.9.0-alpha9.107 — solar-aware FoxESS AC output and physical export proof

- Correct live paid-Agile FoxESS Force Discharge Power translation: the Modbus parameter caps AC-interface output (including PV), not battery-only output. Alpha9.106's 1.0 kW command during ~3.3 kW PV resulted in ~2.3 kW battery charging and zero export; it could not establish the required discharge-direction proof.
- Set AC output from fresh physical solar plus the independently bounded battery contribution. For unproven control, stage at up to 1 kW *incremental battery export* after the home's unmet solar demand. Physical solar export can add to metered net export, bounded by the independent 7 kW DNO/hardware ceiling.
- Continue to cap every output by the physical battery-discharge plan, battery and inverter ratings, live house/PV evidence and the site grid-export ceiling; fail closed on invalid or insufficient physical headroom.
- Permit the original two physical battery-discharge **and** grid-export direction samples during sunshine. PV-only export does not satisfy battery proof or spuriously trigger a permanent failure lockout. Genuine low-solar direction failures retain their three-sample latch.
- Upgrade the proof protocol from 2 to 3, requalifying any obsolete persisted proof lockout exactly once without discarding the pre-KEMS rollback baseline. Restart still requires new physical proof; this release is **not** asserted live-proven until Home Assistant diagnostics confirm battery power >0 and grid export >0.
- No changes to EV charging/MinSOC hold, cheap Intelligent charging, physical reserve budget, forecast plan, Power Down precedence, Happy Hour, export limit settings or upstream tariff economics. Never treat unknown Ohme as unplugged.

## 0.9.0-alpha9.101 — Recorder-safe KEMS maintenance status

- Fix the Home Assistant Recorder warning that `sensor.kems_maintenance_status` contains more than 16 KiB of state attributes. The maintenance notice is sometimes an intentionally large update payload; it must remain fully readable **live**, but Recorder should store only its compact state and standard metadata.
- Reuse the established Alpha9.17 `MATCH_ALL` Recorder-safe entity wrapper for the previously omitted `KEMSMaintenanceStatusSensor`. Preserve the same entity ID, value, coordinator/orchestrator, live maintenance attributes, update verification, dashboard and restart behaviour.
- Add regression tests to ensure the maintenance wrapper is installed at setup, only the Recorder attribute boundary changes, large live payloads remain available and no optimisation/forecasting/EV/FoxESS/update-installing code is modified.
- Extend the **manually activated export commissioning switch** to permit the existing **Agile Outgoing** tariff as well as **No paid export**, without changing the selected tariff or the normal Agile export optimiser. Other tariffs remain ineligible.
- Preserve the existing 1.0 kW net-export proof, **solar at or below 0.01 kW**, 20% minimum start SOC, fresh EV-unplugged evidence, 15% export reserve, 7 kW configured grid export ceiling, two physical proof readings, 60-second maximum stress phase and verified FoxESS restoration. A change of selected tariff during the test immediately requests restoration; an interrupted test never resumes Force Discharge on restart.
- **Financial split:** the No paid export commissioning path remains ROI-neutral. With Agile selected, real metered export income and subsequent charging costs stay in normal actual ROI; no artificial zero-income entry, doubled income, or invented test revenue is booked.
- No changes to normal live Agile strategy, solar forecasts, grid-only No KEMS baseline/ROI, comparison-switch setting, 25-second FoxESS Modbus polling, or 100%-when-feasible charging goal.
- Release does **not** claim Home Assistant watchdog, go2rtc, Zigbee or cloud timeouts are fixed. After installing, check for *new* Recorder oversize warnings; historic log entries remain in old files.

## 0.9.0-alpha9.100 — optional what-if replay and compact diagnostics

- **No change to live FoxESS or Ohme control, scheduling, forecasting, battery reserve, tariff handling or overnight charging target.** Full KEMS Live and the original no-solar/no-battery grid-only No KEMS ROI baseline are retained.
- Add a **Detailed what-if comparisons** switch under Monitoring and history. Default **On** for existing and new installations, so installing this release alone cannot remove existing comparison data. Explicitly switching **Off** stops the seven-scenario replay and island/timeline reconstruction each scan while preserving lightweight, mathematically equivalent No KEMS comparisons for Today, Yesterday, 7 and 30 days. Other hypothetical comparison sensors remain installed but report unavailable while Off; On restores them without rewriting history.
- Keep the separately calculated grid-only cost basis, actual measured import/export, live Control, payment and ROI ledgers, learning history, forecast and Agile optimiser untouched. Never modify historical records or the user's 100%-when-feasible overnight charge target.
- Limit KEMS diagnostics to the latest 64 EV trace samples with inclusion/omission counts. The original recorder retains all 960 bounded samples for physical EV/charging investigations.
- Add parity regressions for all four No KEMS comparison periods, data-gap semantics, legacy defaults and live-control isolation. This is a performance-oriented switch, not a claim that Home Assistant watchdog restarts are solved.
- **Rollout:** install while the inverter is in a stable mode, verify unchanged KEMS/FoxESS/EV operation and ROI, then turn Detailed what-if comparisons Off; measure the coordinator's update latency and CPU before/after. Flip back On if an engineering comparison is needed. Physical export validation for Alpha9.99 remains independent.

## 0.9.0-alpha9.99 — house-aware physical net-export proof

- Correct FoxESS Force Discharge interpretation: the inverter needs to cover measured non-solar household load **plus** the planned grid export; the previous 1.0 kW *total discharge* stage could produce no measured export when the home consumed more than 1 kW.
- The initial proof now caps the **net export target** to 1.0 kW and bounds total inverter discharge by the independent KEMS total-discharge plan, verified FoxESS export ceiling, battery discharge limit and inverter/solar headroom. Unavailable, invalid or insufficient house/solar telemetry fails closed before any paid-export write.
- Keep the existing two fresh physical battery/grid direction samples, 3-failure lockout, reviewed readbacks, 7 kW DNO export ceiling, EV safety, battery SOC reserve, cheap-period restrictions and restoration safeguards.
- When a 1 kW stage's battery output is insufficient to cover measured home demand, treat absent grid export as inconclusive instead of permanently counting it as an inverter proof failure.
- Migrate the obsolete persisted pre-Alpha9.99 stage lockout only once, after reloading the entire original FoxESS rollback baseline. Fresh physical proof remains mandatory before full Agile output; subsequent genuine failures still persist.
- Add isolated production-function regression tests for home load, solar, ceiling/headroom, invalid telemetry, persisted rollback state and decisive/inconclusive direction evidence.
- This release does not fix the separate Home Assistant watchdog, Modbus polling or cloud Ohme outages. Do not attempt supervised physical export testing until their readiness gates are healthy.

## 0.9.0-alpha9.98 — bounded plugged-in Ohme outage export continuity

- Paid Agile Control only: after a freshly confirmed connected-but-idle Ohme reading, allow a single, non-renewable 60-second outage window instead of immediately cancelling deliberate grid export on cloud API `unavailable`.
- Require recent verified zero EV power and fresh FoxESS whole-site load baseline before entry. The final hardware export guard rechecks the same in-memory continuity evidence; an evidence string or stale flag cannot bypass it.
- Immediately veto continuity on Ohme charging/positive EV power, a house-load rise above the last confirmed idle sample by more than 1.0 kW, newly observed grid import above 0.3 kW, missing/stale FoxESS load data, or elapsed 60 seconds.
- Re-arm only after Ohme explicitly reports connected, not charging, and fresh zero EV power. The window is never persisted across KEMS/Home Assistant restart.
- No change to EV MinSOC hold, no-paid-export control, cheap-slot authorisation, export limits, house-energy reserve, Agile forecasts or financial calculations.
- This software safeguard does not physically isolate the EV from the shared bus. Independent EV-circuit metering is still recommended for hard battery-to-EV protection.

## 0.9.0-alpha9.68 — scheduled tariff renewal

- Added two effective-dated electricity tariff fallback changes while keeping live Octopus/Home Assistant values authoritative in Automatic mode.
- Kept the current fallback unchanged through 30 September 2026.
- From 1 October 2026, removes the former 5% VAT from the existing tariff fallback: 26.9558095238p day, 3.326952381p off-peak and 51.147p/day standing charge.
- From 4 October 2026, switches the fallback to the renewed tariff: 37.17p day, 8.00p off-peak and 55.52p/day standing charge.
- Intelligent extra-slot price corroboration now uses the effective cheap rate for the current date, so the 4 October renewal cannot be rejected for still expecting the old 3.4933p rate.
- Added editable dates/rates on the Tariff and prices options page. Clearing an effective date disables that scheduled change.
- Scheduled values do not override available live Octopus rates.

## 0.9.0-alpha9.67 — physical cheap-charge authority

- Made fresh physical battery SOC authoritative for no-paid-export cheap-period charging.
- Kept the solar-aware no-export target forecast-derived, but removed simulated SOC / simulated charge power from the real charge/no-charge decision.
- When physical SOC is below target, KEMS requests Force Charge up to the configured maximum while respecting available site-import headroom.
- When physical SOC reaches the target, KEMS returns to Self Use and holds with Min SoC-on-grid.
- If physical SOC or the no-export target is unavailable, KEMS does not authorise battery charging.
- Kept Intelligent-slot confirmation, commissioning, ownership/restoration, stale-data, island/EPS and emergency-stop gates unchanged.
- Deliberate/economic Force Discharge, Agile/paid-export control, Import Power Limit writes and Export Power Limit writes remain blocked.

## 0.9.0-alpha9.66 — remove daytime anti-import Force Discharge

- Removed the fixed 50 W daytime anti-import bias and all earlier grid-trim/feedback variants from the current control architecture.
- Removed the anti-import configuration/model state, diagnostics and live Force Discharge exception.
- Restored normal non-cheap live operation to plain FoxESS Self Use; small natural inverter grid import is accepted rather than actively trimmed.
- Kept confirmed-cheap Force Charge and Min SoC-on-grid control unchanged for independent cheap-slot testing.
- Deliberate/economic Force Discharge, Agile/paid-export control, Import Power Limit writes and Export Power Limit writes remain blocked.
- Retained existing commissioning, fail-safe ownership/restoration, stale-data, island/EPS and emergency-stop gates.

## 0.7.0-alpha7 - cross-midnight SOC continuity

- Fixed live simulation day-start SOC so the previous day’s full simulated battery state is carried across midnight instead of resetting to the configured initial SOC before replaying only the cheap-period tail.
- Replays retained previous-day battery behaviour recursively across available history, while still allowing a real observed battery SOC to anchor the simulation when one exists.
- Closes the final pre-midnight interval when the next-day boundary sample is within the normal 30-minute integration cap; larger data gaps carry the last simulated state without inventing extra charge or discharge.
- Preserves carried SOC immediately after midnight even when only one new-day history sample exists.
- Caches completed day-start replays by configuration/history boundary so normal coordinator updates do not reprocess the full retained history every minute.
- Added regression coverage for the former 57.9% overstatement case and the first-sample-after-midnight reset.
- Real FoxESS writes remain hard-blocked.
- Added **Full KEMS Forecast** as a seventh parallel profile and sixth financial scenario while leaving Full KEMS unchanged as the profit-first benchmark.
- Added Forecast.Solar auto-discovery plus a direct, cached Open-Meteo UKMO multi-array tilted-irradiance provider for the proposed East/West/South PV geometry.
- Added conservative forecast fusion, provider agreement/confidence reporting, and hourly solar-shape scaling to the fused production total.
- Added learned remaining-today, tomorrow-total and 24-hour house-demand forecasts.
- Added physical recharge feasibility: overnight charge capacity, maximum achievable morning SOC, full-charge feasibility, additional cheap time to full, forecast-required morning SOC, recharge shortfall and minimum pre-cheap SOC.
- Added hourly forward energy simulation so late-arriving winter solar cannot hide a morning battery shortfall behind a reassuring daily total.
- Added Normal, Watch, Protect and Recovery forecast states. Protect retains only the calculated battery energy needed to avoid predicted day-rate import; Recovery uses solar for home/battery only until the reserve target is restored, then resumes Full KEMS export behaviour.
- Forecast decisions are stamped onto retained snapshots so historical Full KEMS Forecast replay uses the decision actually known at the time rather than applying today's forecast retrospectively.
- Added forecast settings, diagnostics, scenario cost/flow carriers and explainable Home Assistant sensors. Open-Meteo failures use cached data and never disable normal KEMS analysis.

## 0.7.0-alpha6 — parallel scenario comparison

- Added source-specific tariff freshness gating so stale Intelligent-slot signals cannot authorise cheap charging; tariff inputs now fail back independently without making fresh power telemetry stale.
- Tuned the slower Octopus Intelligent slot/schedule sources to a 360-second freshness window while retaining the normal 180-second timeout for live power and fast tariff inputs.

- Added a dedicated what-if replay engine that evaluates six independent system designs from the same retained observations: No system, Solar only, Solar + battery, KEMS no-export, Full KEMS smart control, and Full island mode — grid down.
- Comparison replay is independent of the currently selected export-tariff/live-readiness mode, so no-export can remain active while paid-export Full KEMS is still modelled in parallel.
- Added exact today cost, import/export, solar routing, battery routing, end-SOC, standing-charge and saving-vs-baseline summaries for every scenario.
- Added an explainable saving decomposition: reduced day-rate import, change in cheap-rate import, export income, and Power Down income.
- Added a resilience-only full-island replay with grid import/export forced to zero, EPS output limits, emergency-floor protection, outage survival, unserved energy and first-shortfall reporting; it is excluded from cheapest-scenario financial ranking.
- Full Island Mode now deliberately blocks EV charging before EPS replay, reports that EV energy as intentionally shed rather than unserved house load, and measures resilience against the remaining island/EPS demand.
- Added prepared-outage resilience on top of Full Island Mode: KEMS now finds the minimum starting SOC needed to eliminate energy-limited shortfall, adds a 5% preparation margin, and replays the outage from that prepared target without pretending a larger EPS or any non-EV load-shedding capability exists.
- Prepared resilience explicitly distinguishes an unavoidable EPS-limit shortfall from an energy-capacity shortfall, and reports when even 100% SOC cannot cover the requested outage period.
- Fixed Power Down completion auditing so joined/pre-session samples no longer permanently fail the EV-block check; safety evidence is now accumulated only while the session is actually active, with explicit plan, EV, island-override, and no-active-sample completion reasons.
- Added cumulative midnight-to-now cost timeline data for the five financial scenarios, plus island SOC/load-served/unserved-energy/status timeline data.
- Added Yesterday, 7-day and 30-day retained-history scenario rollups.
- Added smart-simulation cheap/day import-cost splits and solar/grid-to-battery flow accounting used by the comparison engine and diagnostics.
- Added built-in and ApexCharts/Mushroom Compare dashboards.
- Full KEMS and no-export comparison batteries are carried independently across retained days, keeping scenario histories isolated from one another.
- Real FoxESS writes remain hard-blocked.

## 0.7.0-alpha5 — awaiting export tariff / no-export live readiness

- Added an explicit Export tariff status: Active or Not active / awaiting export tariff.
- Awaiting mode values export at 0p/kWh and overrides normal export settings without deleting the configured future export rate.
- Forces self-consumption-first simulation: solar → home → battery, then battery → home, with deliberate grid export disabled.
- Adds solar-aware cheap-period charging targets so the battery retains forecast home cover while leaving conservative PV headroom.
- Power Down remains visible but no battery/export reserve is created while paid export is unavailable; reduction can still come from avoiding import.
- Added export-tariff/no-export status, solar-to-battery flow and overnight charge-target diagnostics.
- Control Lab mirrors the policy in shadow planning but real hardware writes remain hard-blocked.
- Existing alpha4 users migrate with Export tariff status = Active so behaviour does not silently change.

## 0.7.0-alpha4 hotfix — actual lifetime reconciliation

- Makes the persisted daily ledger authoritative for observed/pre-install lifetime energy and billing totals, matching the simulated-ledger approach.
- Corrects stale-source high-water contamination such as frozen live-demand intervals that were later excluded from a day.
- Reconciles house consumption, grid import/export, solar/battery energy, gas, import/export cost and simulated totals on load and every update.
- Deliberately leaves commissioned-only actual system-value counters on their existing commissioning-gated accumulation path.
- Keeps incomplete-day flags intact rather than silently treating repaired history as complete.
- Real hardware writes remain unavailable.

## 0.7.0-alpha4 hotfix — stale live-source protection

- Detects stale live power/SOC sources using Home Assistant `State.last_reported`.
- Uses the existing configurable stale-data timeout (default 180 seconds).
- Stops integrating frozen power values into consumption, cost, learning and simulation totals.
- Marks reporting periods incomplete when stale/missing intervals reduce day coverage.
- Lowers Data Quality and exposes the exact stale logical fields and source ages.
- Makes Control Data Fresh fail safe from underlying source age, not merely the new KEMS snapshot timestamp.
- Adds source report timestamps/ages to diagnostics for troubleshooting connectivity outages.
- Real hardware writes remain unavailable.

## 0.7.0-alpha4

- Fixed blank settings-menu labels when Home Assistant or the browser retained an older custom-integration translation bundle.

# Changelog

## 0.7.0-alpha4 — guided setup and editable tariff UI

- Replaced the single oversized options form with a six-page Home Assistant Configure menu.
- Added automatic tariff mode with user-editable day-rate, off-peak-rate, standing-charge, export-rate, and cheap-period fallback values.
- Added manual tariff mode for users without a supported live tariff integration.
- Added local-time cheap-period start/end controls with correct overnight handling across midnight.
- Preserved confirmed Intelligent extra-slot safety: the cheap rate is used only when the Intelligent slot and active EV charging agree.
- Added guided first-time setup for automatic versus manual tariff selection.
- Allowed manual-tariff installations to run without a current-import-rate entity.
- Split battery, solar/export, financial, monitoring, and Control Lab settings into focused pages with descriptive selectors and units.
- Added alpha3-to-alpha4 migration defaults without changing existing automatic Octopus behaviour.
- Fixed Home Assistant 2026.8 config-flow import failure by using supported high-precision number-selector steps.
- Added tariff-resolution and UI-schema regression coverage; 107 tests pass.
- Real FoxESS and charger writes remain disabled.

## 0.7.0-alpha3 hotfix — simulated period reconciliation

- Made the persisted daily ledger authoritative for all simulated lifetime totals.
- Corrected Month, Year, and All-time export, battery-export, and export-income differences caused when intraday simulation forecasts revised downward.
- Reconciles stored alpha3 totals immediately on load and after every accumulation update without changing actual observed totals.
- Added regression coverage for daily-ledger summation and downward simulated-export revisions.
- Real FoxESS writes remain disabled.

## 0.7.0-alpha3 — KH7 topology, retained Power Down results, and accumulator repair

- Separated the 7kW battery charge/discharge limits, 7kW combined KH7 AC output limit, 7kW island/EPS limit, and an independently configurable whole-site import limit.
- Modelled grid bypass correctly so a 2kW home plus 7kW battery charge is a valid 9kW site import when the installer-confirmed site limit permits it.
- Enforced `solar AC + battery AC <= 7kW` during paced export, Power Down, high-solar operation, island operation, and restoration planning.
- Restricted EPS utilisation and warning thresholds to islanded operation; grid-connected demand now uses bypass/site-import diagnostics instead.
- Added battery-charge, total KH7 output, grid-bypass, total-site-import, limit, and headroom entities for clearer dashboards.
- Persisted a separate last-completed Power Down result after Octopus removes the live event, including SOC, planned energy, maximum output, reward estimates, EV blocking, and completion status.
- Repaired the lifetime accumulator so observed electricity, gas, import/export, and bill evidence accumulate before commissioning while actual system-created value remains commissioning-gated.
- Added native Today, Week, Month, Year, and All-time summaries with separate actual/simulated totals and explicit incomplete-day reporting.
- Prevented a mid-day commissioning change from claiming modelled value created before the physical system was commissioned.
- Added an alpha2 ledger migration that rebuilds recoverable observed totals from retained history without double-counting the temporary single-import-source mapping.
- Added accumulator health, rollover, historical-repair, site-limit, KH7-headroom, EPS-status, and retained Power Down diagnostics.
- Expanded the deterministic safety suite from 12 to 15 checks and added topology, site-import, high-solar, and island-cap regression tests.
- Real FoxESS writes remain hard-blocked: backend available, commands permitted, system commissioned, and control enable all remain off by default.

## 0.7.0-alpha2 — validated scenario fixes

- Blocked EV charging during active Power Down sessions so EV demand cannot reduce the rewardable net reduction.
- Split island battery protection into a 20% conservation threshold and a 10% emergency hardware floor.
- Continued whole-house battery support below the conservation threshold while estimating runtime down to the emergency floor.
- Stopped simulated battery discharge once the emergency floor is reached.
- Added explicit virtual-scenario solar and house-load entities so the Control Lab displays injected scenario inputs rather than the normal time-based simulation.
- Added island battery status, conservation-threshold, emergency-floor, and conservation-active diagnostics.
- Removed the aggregate header toggle from the interactive controls card to prevent accidental simultaneous switch changes.
- Added regression coverage for Power Down EV blocking, low-SOC island runtime, emergency-floor protection, and Control Lab entity selection.
- Real FoxESS writes remain hard-blocked; alpha2 is safe to run before hardware installation.

## 0.7.0-alpha1 — pre-installation control lab

- Added hardware-independent Observe, Simulate, Shadow, and Control planning modes.
- Added a virtual KH7 scenario lab for normal operation, high/low solar, high load, active Power Down, daylight/night grid outage, and unstable grid restoration.
- Added whole-house island planning: solar to house first, surplus solar to battery, battery only for the shortfall, no export, and EV charging blocked.
- Added EPS load, headroom, utilisation, warning/critical thresholds, outage-runtime estimate, and five-minute grid-restoration hold planning.
- Added desired work mode, charge, battery-to-home, battery-export, total-discharge, minimum-SOC, operating-reason, blocked-reason, and next-action entities.
- Added stale-data and emergency-stop fail-safe plans plus a 12-check built-in control preflight.
- Added a dedicated Control Lab dashboard and 11 control regression tests.
- Real FoxESS writes remain hard-blocked; alpha1 is safe to run before hardware installation.


## 0.6.0-beta1

- Consolidated all alpha1–alpha5 monitoring and simulation work into the first main-branch beta.
- Included the corrected Power Down dashboard entity IDs and regression tests.
- Retained strict observed-source isolation, KH7 7kW paced export, home-energy reserve protection, fixed 12p/kWh export, Power Down planning, smooth learning confidence, and seven-complete-day ROI gating.
- Removed generated test caches from the release package and aligned manifest, core, and Python package versions.
- Live inverter control remains disabled; this beta is the stable read-only fallback for the separate 0.7 control-development branch.

### Dashboard hotfix

- Corrected Power Down dashboard entity IDs to match the IDs Home Assistant creates from the visible entity names.
- Added duration and baseline net energy to the Actual vs Simulated Power Down card.
- Added regression checks preventing legacy `saving_session` dashboard IDs from returning.


## 0.6.0-alpha5

- Added read-only Octoplus Power Down / Saving Session awareness using BottlecapDave's joined event data.
- Discover both `power_down` and `saving_session` event/baseline entity names for compatibility across BottlecapDave releases.
- Preserve enough battery for forecast home demand and maximum useful KH7 export during a joined session before the next cheap recharge.
- Maximise session output within the 7kW inverter, 7kW battery-discharge, and configurable grid-export limits.
- Convert the joined event reward at **8 Octopoints = 1p** and keep the Power Down bonus separate from normal fixed 12p/kWh export income.
- Use optional import and export baseline sensors to estimate net baseline, rewardable reduction, bonus, and total session income.
- Added Power Down status, reserve, export-target, baseline, reward, and income entities plus dashboard diagnostics.
- KEMS remains read-only: BottlecapDave's automation handles enrolment and KEMS only reacts to events already present in `joined_events`.
- Reset only the simulated financial ledger; all observed history and learning data remain preserved.

## 0.6.0-alpha4

- Prevented paced battery export whenever learned demand forecasts are unavailable and the remaining battery is needed by the home.
- Added recent-load/current-load reserve fallbacks with a 10% safety margin.
- Added reserve-source, projected pre-cheap grid import, and export-paused diagnostics.
- Reset only the simulated financial ledger; observed learning history remains preserved.

## 0.6.0-alpha3

- Updated the proposal profile to the Fox ESS KH7 7kW inverter.
- Added paced battery export that spreads surplus energy until the next cheap period instead of discharging early in the day.
- Added a dynamic reserve for forecast house demand and a projected 10% SOC target at the next cheap-period start.
- Enforced a combined 7kW solar/battery AC output limit and a separate configurable grid-export limit.
- Corrected overnight charging so the KH7 no longer assumes a 56.42kWh battery can rise from 10% to 100% during a standard six-hour 7kW cheap window.
- Locked proposal export income to the configured fixed 12p/kWh tariff; Flux/time-of-use export rates are ignored.
- Added separate live battery-to-home and actual battery-export power entities, plus target export power, exportable energy, home reserve, hours-to-cheap, and projected-SOC entities.
- Updated live simulated flow to use the current snapshot rather than the most recent retained five-minute sample.
- Changed learning confidence to increase smoothly with elapsed observation time and data coverage.
- Withheld annualised ROI and payback until seven complete 24-hour observation periods are available.
- Preserved alpha2 observed history while resetting only the superseded simulated financial ledger.
- Added the full-width `kems_actual_vs_simulated.yaml` dashboard.

## 0.6.0-alpha2

- Prevented every `sensor.kems_*` and `binary_sensor.kems_*` entity from being used as an observed input source.
- Added strict source ownership validation for Octopus Energy, Octopus Intelligent, Ohme, and FoxESS Modbus.
- Removed circular mappings to simulated grid export, simulated battery power, and KEMS battery outputs.
- Rejected unrelated Stellantis EV connected, charging, and service-battery entities.
- Made official Ohme status authoritative for connected/charging state, with charging power as a safety fallback.
- Corrected the lifetime gas meter to use Octopus `current_total_consumption_kwh`.
- Added source-validation diagnostics and a dashboard warning card.
- Added regression tests proving proposal solar export cannot become observed export income.
- Started a fresh `clean_v6_alpha2` history and lifetime namespace.

## 0.6.0-alpha1

- Added clean v6 history and lifetime storage namespaces.
- Added exact automatic matching for BottlecapDave Octopus Energy, MegaKid Octopus Intelligent, and official Ohme entities.
- Added pre-install mapping of Octopus current demand to house load and grid import.
- Added safe grid import/export normalisation and raw grid diagnostics.
- Added one-click reconfiguration with optional manual review.
- Added a complete all-entities diagnostic dashboard and expanded downloadable diagnostics.

## 0.5.0-alpha3

- Fixed the KEMS options/settings flow failing with a 500 error.
- Replaced the non-serializable regular-expression validator with Home Assistant's DateSelector.
- Kept the commissioning date optional before the physical system is installed.
- Added regression tests for the options-flow schema and Hub classification.


## 0.5.0-alpha2 — ROI and lifetime ledger

- Corrected `integration_type` from `helper` to `hub`, returning KEMS to Home Assistant Integrations.
- Added a permanent all-time energy, cost, earnings, and system-value ledger independent of Recorder retention.
- Added pre-install ROI prediction using accumulated proposal-system simulation value.
- Added configurable system cost, extra costs, grants, commissioning date, maintenance, recorded repairs, inflation, degradation, discount rate, and forecast horizon.
- Added live post-install payback tracking and permanent payback-date recording.
- Added automatic **SYSTEM PAID BACK — PROFIT MODE** with net profit after investment and operating costs.
- Added lifetime electricity, gas, solar, grid, EV, battery, import-cost, export-income, and whole-home totals.
- Added baseline-without-system, avoided-import-value, and actual/simulated system-value calculations.
- Added built-in and advanced ROI/lifetime dashboards, including a filling financial battery.
- Added ROI and lifetime diagnostics and regression tests.
- Control remains excluded.

## 0.4.0-alpha1 — Proposal system simulation

- Added the 9.66 kWp, 21-panel proposal solar model with East, West, and South roof groups.
- Added the Fox ESS KH10 / 56.42 kWh battery profile and 10% reserve.
- Added Intelligent Octopus Go import handling and 12 p/kWh fixed export fallback.
- Added live and simulated grid export, export income, battery flow, solar generation, curtailment, and avoided day-rate import entities.
- Added gas discovery, conversion, daily/monthly tracking, and typical-use learning.
- Added whole-home electricity-plus-gas energy and cost comparisons.
- Fixed predicted energy until off-peak so unknown future slots use learned/current load rather than a single interval.
- Added Live-versus-Simulated desktop, built-in, portrait, and analytics dashboards.
- Added KEMS integration branding and a full brand concept asset.
- Control remains excluded.

## 0.3.0-alpha1 — Observe, Learn, Advise, Simulate

- Added automatic source discovery, retained observation history, learning profiles, explainable advice, and read-only battery simulation.
