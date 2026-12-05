# Alpha9.285 control simplification and cleanup acceptance

Status: scoped Alpha9.285 cleanup and read-only policy release; the live control rewrite remains in development PR #576 and is not included in the release candidate. Baseline: Alpha9.284, `c38ea1f96cb2b90c07bd4e64008b055de94ebd6d`.
Owner approved the simpler EV-only charging policy and normal 10% household floor on 4 December 2026. The old third-party Intelligent integration has been disabled by the owner; do not uninstall it or declare the removal verified until the next live diagnostic and independent Home Assistant reference check. Related trackers: #449 and #498.

## Policy contract

| Mode | Normal house floor | Battery discharge | Grid battery charging | Solar battery charging |
| --- | --- | --- | --- | --- |
| Normal on-grid, EV unplugged or positively verified idle | 10% | House only below 15%; planned paid battery export only above 15% | No | Surplus, subject to native limits |
| Confirmed active extra EV session | Temporary discharge protection, not a change to normal reserve | Block; grid/PV supply house and EV | No | Surplus PV only |
| Regular confirmed overnight cheap window | Existing qualified whole-bus hold | No | Yes, within limits | Existing behavior |
| Confirmed Happy Hour | Existing qualified whole-bus hold | No | Yes, within reward and site limits | Existing behavior |
| Power Down | Existing event policy | House and qualified paid export; export floor 15% | No | Existing behavior |
| Grid loss, stale/contradictory safety evidence, emergency | Existing independent safety policy | Fail safely; preserve island reserve | No discretionary import | Existing safety behavior |

Keep the approved 18.4 kW site import, 7 kW DNO export, inverter/BMS bounds, and 5 kW concurrent battery charging cap during authorized cheap charging. Never use a nominal charger rating as the sole site headroom proof; use coherent measured CT/EV power and conservative bounds. A scheduled future Ohme slot is not active charging, and measured Smart Charge is not supplier settlement. Do not label household electricity cheap during an EV-only extra session. A charger boost or unexpected real draw must still receive physical battery protection, independently of tariff. Do not promise instant physical EV shutdown from a cloud integration; retain grid-loss veto and verified hardware/charger protections.

## Reviewed current paths and required changes

- `kems_core/agile_live_reserve.py:allow_paid_agile_house_discharge_to_ten_percent` currently requires explicitly unplugged EV. Separate confirmed idle household authority from export eligibility; never weaken paid export continuity or SOC lower-bound guards.
- `foxess_control_backend.py:async_update` currently limits the ordinary 10% path to explicitly unplugged or independently verified paused Ohme; a separate normal-daytime floor path may return 15%. Consolidate qualified noncharging Self Use floor decisions and independent readback. Restore 10% only after Self Use (not Force Discharge) has been verified, with no active hold/cheap/reward/export or safety veto. Require fresh coherent zero-power/idle evidence; do not convert stale evidence into a new physical write. Restart, rollback and ownership qualification must agree with the new policy.
- `ohme_idle_household_bridge.py:async_restore_if_safe` blocks releasing a KEMS-owned pause below 15% or below actual SOC. Do not remove that interlock while persisted pause/outage ownership exists. Stop initiating ordinary idle pauses only when replacement protection and safe handover are demonstrated; preserve independent outage ownership and manual charger modes. Migrate old ownership safely, never unpause into an unprotected bus.
- `kems_core/ev_grid_guard.py:protect_measured_ohme_ev_hold` and `ev_grid_hold_session.py` already implement a measured charging / brief pause / stale grace Self Use hold, with zero forced-charge target and no tariff authority. Reuse this path instead of building another controller. The existing SOC-relative latched floor and zero forced-charge target are not proof of PV-only physical charging or continuous isolation. Verify readback, PV surplus, CT balance, measured battery direction and transition latency; ensure charging from PV does not reopen discharge as SOC rises. Active export must be vetoed before hold authorization. Preserve the qualified regular overnight and Happy Hour charge paths.
- `ohme_extra_slot_policy.py` remains read-only; update the declared desired allocation and keep hardware, household tariff and supplier settlement authority false until implementation and qualification.
- `ohme_charge_slot_observer.py` polls Ohme on its own cadence and loads legacy parity archive once; it does not poll the retired Intelligent comparison. Retain historical evidence and the Ohme source; verify no new legacy provider calls/authority and no Home Assistant dependency before uninstalling the external integration.
- `coordinator.py` applies EV hold, commissioning and household-floor overlays then an independent grid veto. Audit all downstream changes for parity; do not allow a late overlay to reintroduce daytime grid charging, export or battery discharge during active EV charging.

## Source inventory (read-only audit)

The complete baseline Git tree contains 334 Python files within `custom_components/kems/`. The following 34 groups share identical Git blob SHA at this exact revision. They are **candidates**, not proof of dead code. Historical imports, monkeypatch targets, source-level tests, compatibility exports, migration paths, HA discovery and release packaging must be checked before removing or aliasing. The historical test suite may deliberately depend on the frozen files. Never remove user history or compatibility names by filename alone.

- `agile_alpha714_dashboard.py` / `agile_deadline_history_dashboard_runtime.py`
- `agile_alpha715_backfill.py` / `agile_history_compatibility_runtime.py`
- `agile_alpha715_dashboard.py` / `agile_history_diagnostics_dashboard_runtime.py`
- `agile_alpha716_dashboard.py` / `agile_rolling_dashboard_runtime.py`
- `agile_alpha717_dashboard.py` / `agile_settlement_dispatch_dashboard_runtime.py`
- `agile_alpha717_dispatch.py` / `agile_settlement_dispatch_runtime.py`
- `agile_alpha719_dashboard.py` / `agile_validation_dashboard_runtime.py`
- `agile_alpha719_validation.py` / `agile_validation_evidence_runtime.py`
- `agile_alpha720_dashboard.py` / `agile_preinstall_dashboard_runtime.py`
- `agile_alpha720_preinstall.py` / `agile_preinstall_evidence_runtime.py`
- `agile_alpha722_horizon.py` / `agile_price_horizon_safety_runtime.py`
- `agile_alpha723_shadow.py` / `agile_shadow_command_runtime.py`
- `agile_alpha724_outcome.py` / `agile_outcome_parity_runtime.py`
- `agile_alpha725_nonzero.py` / `agile_nonzero_export_proof_runtime.py`
- `agile_alpha726_provisional.py` / `agile_provisional_planning_runtime.py`
- `agile_alpha727_price_recovery.py` / `agile_price_recovery_runtime.py`
- `agile_alpha728_bounded_partial.py` / `agile_bounded_partial_runtime.py`
- `agile_alpha729_live_routing.py` / `agile_live_routing_runtime.py`
- `agile_alpha730_current_routing.py` / `agile_current_routing_runtime.py`
- `agile_alpha731_solar_headroom.py` / `agile_solar_headroom_runtime.py`
- `agile_alpha734_deadline_guard.py` / `agile_deadline_guard_runtime.py`
- `agile_alpha735_cheap_handover.py` / `agile_cheap_window_handover_runtime.py`
- `agile_alpha736_panel_flow.py` / `agile_panel_presentation_runtime.py`
- `agile_alpha740_opportunity_guard.py` / `agile_economic_opportunity_runtime.py`
- `agile_alpha741_partial_publication.py` / `agile_price_publication_runtime.py`
- `agile_alpha742_dashboard_focus.py` / `agile_operator_dashboard_runtime.py`
- `agile_alpha742_live_graph_telemetry.py` / `agile_live_graph_runtime.py`
- `agile_alpha743_event_priority.py` / `agile_event_priority_runtime.py`
- `agile_dashboard_yaml_guard.py` / `agile_live_scenario_yaml_guard_runtime.py`
- `agile_history_backfill_enhancement_runtime.py` / `agile_history_backfill_v2.py`
- `agile_live_scenario_runtime.py` / `agile_smart_export_live.py`
- `dashboard_alpha736_finance.py` / `dashboard_product_finance_runtime.py`
- `dashboard_alpha740_agile_primary.py` / `dashboard_economic_opportunity_runtime.py`
- `dashboard_alpha741_partial_publication.py` / `dashboard_price_publication_runtime.py`

Further audit: import graph including dynamic imports, duplicate calculations, physical-control vs reporting owners, dormant settings/sensors, diagnostic publication/recorder attribute limits, polling/refresh coalescing, persistent stores and bounded retention. Preserve native financial ledgers, historical ROI and No-KEMS comparisons; require evidence and separately reversible migration before removing stored data. No unrelated financial change or electrical write in the initial declaration commit.

## Acceptance gates (not yet passed)

- [ ] Live diagnostic with legacy Intelligent disabled: valid source map, tariff/Ohme state freshness, no legacy dependency, normal offpeak, EV SOC, dashboard and WhatsApp status; independent automation/script/dashboard references checked by owner.
- [ ] Normal unplugged/connected-idle 10% on-grid physical readback; battery supports house between 15% and 10%; no deliberate export below 15%; no unintended expensive import before 10% solely due to a plugged-in idle vehicle.
- [ ] Transition idle -> extra charging -> brief pause -> finished/unplugged; grid supplies net demand, no grid-to-battery charging, no deliberate export, no sustained battery-to-EV draw; surplus PV can charge battery with independent physical evidence. No future schedule pre-authorizes daytime cheap tariff.
- [ ] Extra slot start while paid export planned/active, regular cheap exit with active EV, Happy Hour overlap and Power Down precedence; safe handoff without duplicate writer or stale floor.
- [ ] Restart at each transition; retained temporary hold cannot contaminate normal rollback; preserve verified emergency and outage ownership; fresh/unknown/contradictory EV telemetry and high site load fail safely.
- [ ] No increase in physical write authority on stale telemetry, no new Force Charge outside verified whole-home cheap/event windows, no bypass of export ceiling, site limit, battery protections or safe updater.
- [ ] Dependency-reviewed cleanup only; full exact-head Python/Black/Ruff/HACS/hassfest/ESPHome validation, post-merge validation, canonical tag and checksummed bundle before publication. No manual installation during charging, export or events.

Release scope: eighteen exact historical copies relocated to tests/fixtures/legacy_runtime; canonical runtime owners preserved. The control backend and Ohme pause bridge are identical to Alpha9.284. Development implementations for connected-idle 10%, independent extra-slot readback and stale ownership migration are retained on PR #576, not enabled in this release. Physical solar-only qualification, legacy integration verification and remaining runtime/persistence cleanup are outstanding.

## Owner clarification — 5 December 2026

For the approved 18.4 kW site profile, the 5 kW fixed concurrent battery charge threshold is superseded by dynamic allocation up to the configured inverter/battery maximum (7 kW), subject to measured EV and site headroom and the existing conservative fallback. The legacy 14.5 kW profile retains its fixed ceiling. This corrects the historical wording above; do not reinstate a fixed 5 kW cap on the approved higher-capacity profile. No change to the active cheap-period control law is requested. The above-5-kW sample count is informational, not an applicable-cap violation. Physical acceptance of the new control paths remains required.
