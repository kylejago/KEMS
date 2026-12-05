# Alpha9.287 — solar routing evidence

The 5 December morning observation (2.926 kW PV, 2.057 kW household, 0.840 kW battery charge, 0.038 kW export, 0 kW import) supports normal Self Use solar capture while the EV was connected at zero power. A matching native poll confirmed 80% SOC despite the unchanged raw report age of 1048.9 seconds. The afternoon observation (0 kW PV, 7.199 kW battery discharge, 5.798 kW export, 1.170 kW household) supports scheduled export priority.

Reuse the reviewed native poll validator, not sibling heartbeats; preserve raw and effective ages separately. Fresh connected-idle power is an advisory attribution input, not charger or export authority. The financial comparison excludes the current slot from spare future export capacity and uses a bounded PV contribution. Unknown/active EV states fail closed for new solar candidates. Forecast and reserve vetoes remain.

No inverter mode, EV charging, tariff, MinSOC, export or electrical limit writes are introduced. The separate pilot remains advisory: independent KH7 work-mode readback, baseline restoration and dwell/hysteresis are still required before any automatic switch. Active-EV PV-only charging is not proven by shared-bus observations. No personal entity identifiers or complete diagnostics are committed.
