# Alpha9.276 coordinated stability release — draft acceptance contract

Recovery baseline: alpha9.275, commit `f636c0ac8de0e3efa6d4363c2773168dda0b4c34`. This is a development contract, not a completed release. Keep the installed system and release metadata unchanged until qualification; do not merge or publish partial work.

## Scope and gates

- [ ] P0: establish baseline stability. The first post-install observation confirms a successful control update without exception and battery charging on the regular cheap rate; it does not establish normal paid discharge, export-watchdog recovery, or simultaneous EV charging. Observe the next normal cheap exit and paid-period behaviour. Do not repeat previously accepted 10% household, 15% export and 7 kW DNO proofs unless a changed path warrants a targeted regression.
- [ ] P1: resolve contaminated 100% MinSOC rollback. Separate external/user-owned baseline, KEMS-owned transient holds, and deliberate control release. Preserve genuine user override, commissioning rollback and emergency isolation. Recover an existing suspect baseline only with explicit reviewed provenance, safe mode and independent floor readback; never blindly overwrite a real backup reserve.
- [ ] P1: centralise authoritative mode selection and dispatch. One owner of each actuator; planner intent, physical safety veto, applied mode/setpoint and observed delivery are separate. Restart resumes only the current authorised mode, not a stale preceding mode. Keep the authority and readback gates.
- [ ] P1: eliminate avoidable paid import. Check physical delivery even after command acceptance. No delivery under otherwise safe paid export must allow a verified household-only fallback, not repeatedly restore a contaminated baseline. Do not invent a successful physical observation.
- [ ] P1: implement #560, 18.4 kW site limit, preserving existing 14.5 kW configurations. Explicit opt-in with verified supply/protection and actual current constraints. No migration silently increases the limit. Keep previous conservative fallback until new capacity is commissioned.
- [ ] P1: dynamic EV/battery allocation. Remove the fixed 5 kW cap only on the verified higher-capacity profile. Reserve household and incremental EV demand, site margin and actual inverter/BMS/current limits; do not count battery charging or EV twice. Fresh coherent CT/EV evidence, overload veto and conservative fallback are mandatory. A configured kW ceiling cannot replace electrical protection.
- [ ] P1: EV-only daytime slot routing (#498). Treat supplier-confirmed tariff policy separately from a particular slot's settlement. Grid supplies EV; battery/PV supplies household only where physical isolation or bounded routing is demonstrably safe. No unintended battery-to-EV flow, no whole-house Force Charge for EV-only slots, no reliance on retired integration.
- [ ] P2: remove redundant live paths and unused legacy code only after caller and data-migration audit; preserve diagnostics that establish unresolved evidence, archived history and active dashboards. Review solar-only routing (#365) as original scope.
- [ ] P2: replace brittle source-text-only regression coverage for critical live paths with actual coordinator/backend execution, real configuration models, mocked hardware services/readback, time-controlled snapshots, retained ownership and injected failures.
- [ ] P2: complete remaining financial recovery (#487, #449, #352). Electricity price coverage already complete in retained scope; do not redo CSV recovery. Gas estimated vs supplier-confirmed, Power Down/Happy Hour settlement, baseline capture, downtime completeness and dated reconciliations must remain distinct. No fabricated interval allocation or double credit. Keep finance outside physical dispatch authority.

## Mode contract

| Mode | Required behaviour |
| --- | --- |
| Ordinary paid | Solar/battery supply house to 10% floor; no deliberate expensive charging |
| Paid export | 15% deliberate-export floor; 7 kW DNO cap; physical delivery proof |
| Confirmed regular overnight | 23:30–05:30 current tariff authority; house and EV from grid; charge battery with bounded headroom; no deliberate discharge or export even after charge target reaches zero |
| Happy Hour | Same whole-house grid hold, separate 16 kWh reward-hour budget; preserve safe entry and exit |
| EV-only extra | No whole-house tariff inference; protect battery from supplying EV; house-only discharge only when safe |
| Grid lost / emergency | Highest-priority veto; stop EV, no grid-dependent commands; preserve local protection |
| Restart / stale source | No optimistic authority; retain genuine rollback contract and establish current mode from fresh sources |

## Initial source audit (alpha9.275)

- `custom_components/kems/kems_core/cheap_grid_policy.py`: `limited_cheap_charge_kw` still unconditionally caps EV-active charge at 5 kW and applies at least 0.75 kW reserve. It uses non-charge demand, not observed CT plus the existing charge. `prospective_ev_site_import_kw` separately checks incremental EV demand against CT and projected load sum; reconcile these calculations before changing capacity.
- `custom_components/kems/kems_core/control.py`: site limit is consumed by multiple plan/headroom calculations. Audit every consumer, including configuration, dispatch and simulation, before widening the allowed range.
- `custom_components/kems/foxess_control_backend.py`: existing baseline repair branches distinguish non-paid mode and a narrow historical Feed-in First paid-activation signature. They do not establish that the observed Back-up/100% baseline is safe to rewrite. Audit acquisition, release, ownership persistence, transition and readback together.
- `tests/test_alpha9269_shared_cheap_grid_policy.py`: existing 14.5 kW, fixed cap, hold and expiry tests provide a regression baseline; extend to explicit higher-capacity opt-in and real runtime scenarios. `tests/test_alpha9203_foxess_baseline_recovery.py` uses AST-extracted helpers and source assertions; keep these but add actual backend-path coverage.

## Publication blockers

No claim of completion until P0 live evidence, all agreed implementation and regression gates, source/metadata review, full exact-head CI (including HA Core, HACS, hassfest and panel), and a safe installation opportunity. The higher import setting is enabled only when verified and deliberately selected. If a supplier data source or EV-only isolation cannot be verified, leave it explicitly blocked rather than silently relaxing safety or presenting unconfirmed financial estimates as settled.

## Urgent recovery scope — 1 December 2026

The 06:25 live diagnostic disproved alpha9.275 stability. The user requested release ASAP with the specific stale Ohme ownership correction. Promote only after complete exact-head CI; this recovery release is not the completion of every original acceptance item. Retain unresolved backlog (including complete EV-only routing, full control consolidation, financial settlement and electrical/live higher-capacity commissioning). No change to installed 14.5 kW unless independently approved and explicitly configured. Require live verification of the morning recovery path and do not claim it on the basis of simulated hardware tests.
