# Frozen legacy KEMS regression fixtures

These modules are preserved byte-for-byte from the reviewed Alpha9.284 baseline
(`c38ea1f96cb2b90c07bd4e64008b055de94ebd6d`). Their canonical runtime
counterparts are shipped in `custom_components/kems`. The Alpha9.285 CI audit
found no literal runtime Python references to these historical paths; historical
tests still inspect the source and compare its bytes with the canonical owner.

The move is packaging cleanup only. Do not import these as live modules,
rewrite frozen historical bytes to make a test pass, or remove the canonical
owners. Keep historical behavioural and source-parity assertions.

- `agile_alpha715_backfill.py` → canonical `agile_history_compatibility_runtime.py`
- `agile_alpha715_dashboard.py` → canonical `agile_history_diagnostics_dashboard_runtime.py`
- `agile_alpha716_dashboard.py` → canonical `agile_rolling_dashboard_runtime.py`
- `agile_alpha717_dashboard.py` → canonical `agile_settlement_dispatch_dashboard_runtime.py`
- `agile_alpha720_dashboard.py` → canonical `agile_preinstall_dashboard_runtime.py`
- `agile_alpha720_preinstall.py` → canonical `agile_preinstall_evidence_runtime.py`
- `agile_alpha727_price_recovery.py` → canonical `agile_price_recovery_runtime.py`
- `agile_alpha729_live_routing.py` → canonical `agile_live_routing_runtime.py`
- `agile_alpha735_cheap_handover.py` → canonical `agile_cheap_window_handover_runtime.py`
- `agile_alpha736_panel_flow.py` → canonical `agile_panel_presentation_runtime.py`
- `agile_alpha740_opportunity_guard.py` → canonical `agile_economic_opportunity_runtime.py`
- `agile_alpha742_dashboard_focus.py` → canonical `agile_operator_dashboard_runtime.py`
- `agile_alpha742_live_graph_telemetry.py` → canonical `agile_live_graph_runtime.py`
- `agile_alpha743_event_priority.py` → canonical `agile_event_priority_runtime.py`
- `agile_dashboard_yaml_guard.py` → canonical `agile_live_scenario_yaml_guard_runtime.py`
- `dashboard_alpha736_finance.py` → canonical `dashboard_product_finance_runtime.py`
- `dashboard_alpha740_agile_primary.py` → canonical `dashboard_economic_opportunity_runtime.py`
- `dashboard_alpha741_partial_publication.py` → canonical `dashboard_price_publication_runtime.py`
