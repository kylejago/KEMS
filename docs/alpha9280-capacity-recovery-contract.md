# Alpha9.280 — capacity and recovery acceptance checklist

Baseline: 0.9.0-alpha9.279 (a05ab0b31468eb4e80b8f51414322799558fbc94).
Development only; no installed settings changed.

## Capacity profile (#560)

The user reported 18.4 kW capacity on 29 November. The 4 December 00:19
diagnostic still records site_import_limit_kw = 14.5. The approval fields
are absent from the saved options. A sampled 14.856 kW import was above
the active setting; it does not establish the installation's safe maximum.

The existing Battery / power configuration form exposes:
- Site import limit (site_import_limit_kw).
- Approved dynamic site import limit (approved_dynamic_site_import_limit_kw).
- Approved EV maximum charge (approved_ev_max_charge_kw).

Before selecting the higher profile, independently verify the installed
supply, protective devices, conductors, current/voltage constraints,
EVSE maximum and inverter/BMS limits with the appropriate competent
electrical professional / network operator. Do not infer approval from
80 A x nominal voltage, observed consumption, or software test success.
Keep 14.5 kW until qualification. Preserve the ability to revert to it.
The approved EV maximum must cover the actual EVSE maximum, not just
a typical observed reading. The 7 kW DNO export limit remains separate.

## Acceptance gates

- P1: expose requested, declared-approved and effective site ceiling, and
  why a higher profile is not active. No automatic increase.
- P1: investigate actual overload at 23:52 on 3 December. A 14.856 kW
  sample with 4.814 kW battery charging and 6.812 kW EV charging.
  Retain overload veto; investigate safe zero-charge grid hold with
  independent physical readback, or safe fallback, rather than relaxing
  the site limit or skipping write authority. Cover grid loss, EV ramp,
  invalid input, real overload versus replacement-demand uncertainty.
- P1: stale independent MinSOC report prevents household rollback
  requalification. Acquire genuine fresh read-only register evidence;
  never use a stale command echo or unrelated polling heartbeat. Preserve
  external rollback and genuine user overrides. Verify cheap exit.
- P1: all 15 recent extra-slot routing candidates withheld because PV
  evidence is stale. Reviewed native witness currently publishes house,
  battery, SOC and CT, not PV. Review exact upstream register aggregation,
  same-device identity and complete poll proof before adding PV freshness.
  Matching native evidence must be accepted consistently in both read-only
  candidate and balance audit; old zero PV alone remains insufficient.
- P2: verify Ohme resume and daytime routing with physical evidence.
  No tariff or physical isolation claims from a Smart Charge plan.
- P2: Power Down bonus: 3 December event rows incomplete, later absent.
  Do not assign baseline rows to a different event or invent settlement.
- P2: historical electricity gross-charge and gas estimates: complete
  retained price coverage, no ledger writes without reviewed evidence;
  preserve reward separation, provenance and provisional status.
- P2: inverter AC command comparison with matched fresh samples.
- P3: measure historical replay fingerprint costs; optimize only with
  complete input identity, invalidation and equivalence tests.

Software changes must pass exact-head CI and post-merge publication.
Live commissioning evidence is separate. Do not mark any outstanding
physical or supplier gate complete based on a software change.

## Development progress — 4 December

- Explicit capacity profile diagnostics and regression coverage committed.
- Native PV witness now requires all four KH_133 PV string register pairs in a complete telemetry poll, and matching bound aggregate. The ordinary CT/battery witness remains independent of optional PV availability.
- Household rollback accepts optional independent MinSOC register proof only if the complete acquisition interval follows the last KEMS write and the bound sensor still agrees. Isolated register updates invalidate the proof.
- Legacy EV-active charging can only be reduced using fresh aligned CT and battery power. Actual overload still vetoes charging. A controlled overload exit without relinquishing ownership is not yet qualified.
- Earlier head passed Python 3.14 full tests and HA import smoke; Black failure corrected. The later exact head has no recorded validation runs as of review. All new code requires CI before merge.
- Live capacity commissioning, PV/MinSOC qualification, physical EV-only routing, supplier settlement and planner optimisation remain outstanding. No configuration or hardware changes.
