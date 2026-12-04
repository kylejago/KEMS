# Alpha9.284 WhatsApp notification contract

Approved compact family notifications; technical warnings and recovery text
unchanged. No tariff, battery, EV, inverter, update policy, or financial
authority changes. Manual Test All uses the actual renderers and marks every
example TEST ONLY; it does not affect event or scheduled deduplication.

- Power Down: exact joined ID/window, modelled planned export and reward rate,
  concise consumption reminder. Physical export/import only from matching
  completed verified event. Export income remains explicitly estimated.
  Bonus uses matching reward receipt, confirmed only if supplier settled.
- Happy Hour: confirmed joined window, 16 kWh allowance, exact future forecast
  slots only; matching receipt for import/estimated savings; charge estimate
  from retained physical samples where covered.
- Overnight: actual source transition, reported off-peak end/rate and fresh
  SOC; sampled import estimate with coverage gate. No inferred discounts.
- Ohme: fresh observed charging transitions, SOC/power where available;
  energy supplied estimate (not stored EV battery energy) and estimated
  tariff cost only when complete enough and regular off-peak evidence exists.
  Charge target is unavailable unless an explicit source exists.
- Daily and weekly compact recap: same canonical refund-adjusted total as
  dashboard when exact period available; ledger fallback; short weekly partial
  coverage warning. Unknown values stay unavailable.
- Private update outcome: recent durable orchestrator result, exact running
  and on-disk version, no pending activation. Never infer verified rollback,
  full-system operational readiness or commissioning success from version.
  Previous version is only shown when previously observed.

Sampled totals require >=95% temporal coverage, gaps <=390 s, fresh
nonnegative energy observations (battery sign from configured polarity),
no extrapolation beyond observed samples. Sampled costs are estimates,
not supplier invoices. First activation/restart may lack session start
or completion receipt; no fabricated values or retroactive event messages.

Installation remains under existing maintenance policy; no live settings
or notification sends triggered during development.
