# Alpha9.298 consolidation audit

Scope: issue #590, based on Alpha9.297. The 10 December morning evidence showed stable 7 kW requests after 01:30 (226/226 samples), 15 zero-charge requests before that time (13 report-skew, one EV exceeds reported household load and one contradictory EV state), and qualified extra slots overwritten by paid Agile control. Preserve independent physical safety vetoes, not the erroneous paid-period override.

## Runtime inventory

The complete Git integration tree at Alpha9.297 contained 319 Python files / 4,680,755 bytes. After this consolidation: 302 files / 4,402,125 bytes, net reduction 17 files / 278,630 bytes (5.95%). All 16 exact duplicate blob groups in the integration are removed. Frozen historical source is retained in tests/fixtures/legacy_runtime rather than installed runtime. This measures source only, not memory or coordinator latency.

| Retired runtime file | Canonical owner (same original blob) |
| --- | --- |
| agile_alpha714_dashboard.py | agile_deadline_history_dashboard_runtime.py |
| agile_alpha717_dispatch.py | agile_settlement_dispatch_runtime.py |
| agile_alpha719_dashboard.py | agile_validation_dashboard_runtime.py |
| agile_alpha719_validation.py | agile_validation_evidence_runtime.py |
| agile_alpha722_horizon.py | agile_price_horizon_safety_runtime.py |
| agile_alpha723_shadow.py | agile_shadow_command_runtime.py |
| agile_alpha724_outcome.py | agile_outcome_parity_runtime.py |
| agile_alpha725_nonzero.py | agile_nonzero_export_proof_runtime.py |
| agile_alpha726_provisional.py | agile_provisional_planning_runtime.py |
| agile_alpha728_bounded_partial.py | agile_bounded_partial_runtime.py |
| agile_alpha730_current_routing.py | agile_current_routing_runtime.py |
| agile_alpha731_solar_headroom.py | agile_solar_headroom_runtime.py |
| agile_alpha734_deadline_guard.py | agile_deadline_guard_runtime.py |
| agile_alpha741_partial_publication.py | agile_price_publication_runtime.py |
| agile_history_backfill_v2.py | agile_history_backfill_enhancement_runtime.py |
| agile_smart_export_live.py | agile_live_scenario_runtime.py |

Compatibility aliases bind the existing canonical module object; historical byte equality and ordering regressions remain. Real HA import smoke exposed an early deadline-integrity import before alias registration. The import was moved after registration and its ordering is tested. Do not remove the remaining alias/patch registry based on filenames alone.

Retired Intelligent parity monitoring and its old comparison core have also moved to frozen test fixtures. A small read-only archive status helper keeps validated historical counts; it does not poll or rewrite storage. Current qualified primary and fallback detection are independent. The coordinator reuses one Ohme slot-policy observation per scan. Current release expectations in 57 historical test modules now use a common independent version pin.

## Deliberately retained

- Independent tariff/reward authority, each Happy Hour ledger and EV ownership, expiry checks at physical writers, overload, grid-loss, emergency-stop and commissioning gates. Normal overnight and extra slots share the resolved cheap route; Happy Hour shares physical limits and hold application but does not acquire a fabricated tariff flag. The 5 kW cap remains only for the supported legacy site profile.
- Historical/manual split-tariff semantics and measurement membership, which are not equivalent to current qualified whole-home operational pricing. Keep settlement and ROI replay independently testable.
- Retired scenario and Intelligent registry migration helpers. Their tests prove only exact KEMS-owned inactive entities are pruned. Live/No-KEMS values, external entity ownership, historic data, forecasts and migrations remain protected.
- Remaining compatibility layers and diagnostics where deletion has not been proven safe. No claim of exhaustive dynamic reachability across all external consumers. Existing source inventory and writer inventory run in CI, alongside full tests, real HA import smoke, dashboard and ESPHome checks.
- HACS-managed installation uses the Home Assistant update.install service and backup gate. Do not add unreviewed filesystem deletion or change updater rollback. The published tree omits the obsolete source files, but removal of any older physical files on the installed HA host must be checked after a safe upgrade; no automatic deletion of user data.

Post-install acceptance: confirm current installed version, physical mode/MinSOC, overnight and extra-slot behavior, Happy Hour reward/Ohme ownership when available, and compare coordinator timing with Alpha9.297 baseline (mean 4.39 s, p95 5.59 s). No measured speed-up or physical validation is claimed from source reduction.
