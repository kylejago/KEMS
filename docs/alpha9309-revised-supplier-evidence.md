# Alpha9.309 — revised supplier evidence and billed credit review

The existing local supplier reference now shows exact conflicting intervals and
both original and revised day quantities. It does not replace first-seen gas
evidence. The matched CSV energy/provider volume comparison is an observed
implied average calorific value only, never a new conversion setting.

An independently matched revised whole-meter import charge can qualify for the
existing reversible cheap-rate reporting review when fresh retained EV evidence,
a single historical cheap/peak pair, matching physical meter energy and compatible
original charges support it. Complete-day bill and independent counterfactual
ROI gates remain separate; a cheap tariff is not incremental system savings.
Existing reward-bearing day exclusions remain. There is no hardware authority.

Optional local `/config/kems_supplier_happy_hour_bills.json` format
`kems-happy-hour-bill-credits-v1`, credits list of unique local reference strings,
posting_date (ISO local date) and integer credit_pence. Do not publish customer
files. Unique date-group and amount matches (within one penny per hour and ten
days of posting) require exact booked CSV meter windows and are candidates only.
No event identity or supplier credit allocation is inferred, and no ROI credit
is added. Ambiguous or missing evidence stays visible. Only exact supplier event
identifiers or equivalent explicit allocation could settle the individual receipts.

Existing configuration, safety limits, physical control and native financial
history are unchanged. Skip redundant ingest of compatible retained rows; no
claim of host speedup without post-install measurement. Broader runtime module
cleanup, unsupported gas revisions and independent meter settlement remain open.
