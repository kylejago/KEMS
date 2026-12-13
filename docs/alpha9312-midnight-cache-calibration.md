# Alpha9.312 — midnight cache and bounded calibration

The canonical midnight replay wrapper prepares the exact records and carried
SOC before one existing full SHA-256 cache lookup/evaluation. Standalone
lookups share preparation. Do not bypass successor comparison or lookup
overrides. No live/tomorrow cache, identity-only comparison or new time gate.

The independent baseline uses the recorded native tariff for a matching
supplier charge within 0.011 pence, avoiding unstable small-kWh division.
The original metered bill, native history, complete coverage, EV membership,
reward exclusions and physical control remain unchanged. Rejected durations
are nonexclusive diagnostic causes, not fabricated data or filled gaps.

Optional local `/config/kems_physical_calibration.json`: format
`kems-physical-calibration-v1`, source `ha_history_state_export`, four mapped
series (battery_power kW, battery_soc %, import_total kWh, export_total kWh).
Each contains entity_id, unit and ascending [timestamp, value or null] rows.
Only genuine high-resolution state exports, not hourly statistics. The review
finds contiguous observed 20–80% SOC charging blocks using short power
intervals. It compares lifetime-counter bounds with complete supplier days
only when both midnight anchors are bracketed within 30 minutes. Candidate
counter agreement and sampled kWh/SOC ratios are not physical provenance,
continuous meter proof, battery capacity or efficiency settings. No backfill
or reward/ROI write authority.

Happy Hour takes priority over discretionary solar routing during its window.
Solar remains shadow-only until independent work-mode and rollback proof.
