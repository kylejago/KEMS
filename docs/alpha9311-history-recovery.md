# Alpha9.311 — bounded local historical recovery

Optional `/config/kems_house_demand_history.json`: format
`kems-house-demand-history-v1`, entity_id matching the configured house load,
unit kW, source ha_history_state_export, rows [UTC timestamp, numeric power
or null]. Only exact high-resolution exported states, not hourly averages.
The reader rejects duplicate/out-of-order/future observations, wrong binding
and malformed inputs. Only fully bracketed non-null pairs up to 90 seconds
apart can recover missing house energy. Retained native EV and tariff evidence
is still required; a native interval longer than six minutes is not repaired.
No historical snapshot is modified or fed to live control.

Revised gas CSV complete days can be projected as a separate report if the
local dated bill period matches within rounding, all revised interval values
agree with the total, and the original/revised readings are positive and within
a bounded revision tolerance. The original ledger, missing days and bill
settlement flags are preserved. Removing the reference reverses the projection.
No automatic gas setting or ROI credit change.

Historical cache restoration defers full encoding until required, preserving
exact hash validation. This targets startup work, not the recurring full
fingerprint cost. Battery model, physical meter provenance, broad runtime
consolidation and live solar routing remain unqualified.
