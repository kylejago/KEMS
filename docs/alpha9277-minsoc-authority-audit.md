# Alpha9.277 MinSOC authority audit (draft)

Reviewed released source at 54d1c160f75603bda7e3456f028ce42a1b2c1653, 1 December 2026. Current release remains alpha9.276. This is a targeted control audit, not a claim that every repository file has been reviewed.

## Confirmed field evidence

07:13 diagnostic shows actual 6 W import, 944 W battery discharge, Self Use, 15% active floor, and a preserved Back-up/100% rollback baseline. Ohme finished at zero power but charge-mode entity unavailable. The earlier 05:57 regression occurred when Smart Charge returned with stale idle-bridge ownership; normal Self Use reselected the rollback floor. The new stale ownership reconciliation has not been physically exercised by this diagnostic.

## Source findings

- `kems_core/control_write_authority.py:resolve_live_min_soc_on_grid`: ordinary paid Self Use without explicit local/paused/finished authority still returns the captured external MinSOC. This is the core unresolved authority conflation. A 100% stored baseline is not a normal daytime target.
- `foxess_control_backend.py:_async_restore`, `async_shutdown`, and the active update release/failure branches: genuine release and temporary loss of authority share restoration machinery. Distinguish explicit relinquishment/emergency from an ordinary safe policy transition without inventing a hardware grant. Preserve genuine external baseline.
- `foxess_control_backend.py:async_update`: normal daytime 15% readback failures previously replayed rollback, and an optimistic number state could skip a needed retry. Draft keeps verified Self Use ownership on pending reserve readback and retries against independent register.
- `foxess_control_backend.py:async_update/async_shutdown` passed writable MinSOC echo to Ohme resume. Draft supplies only uniquely bound independent sensor; no sensor means no resume proof. Bridge freshness and SOC checks remain mandatory.
- `ohme_idle_household_bridge.py`: stale ownership reconciliation requires mode, zero-power and safe floor evidence. Unavailable mode remains a blocker. `happy_hour_ohme_control.py` is a separate charger command owner; audit arbitration and restore handoffs.
- `ev_grid_guard.py`, `ev_grid_hold_session.py`, `cheap_grid_policy.py`, `happy_hour_budget.py`: retain explicit cheap/EV hold policies and site limits. A whole-house bus cannot guarantee independent EV/house allocation from zero power alone.

## Required acceptance before release

1. One explicit active floor intent per scan: normal household, paid export, whole-house cheap, event hold, EV-only protection, uncertainty or genuine relinquishment. Only explicit genuine release may restore external rollback; do not globally substitute 10% for 100%.
2. Uncertain plugged-in EV needs verified pause or proven bounded hold, not automatic replay of external Back-up/100%. Need fresh independent hardware evidence, actual load protection, bounded retries and explicit private fault reporting; avoid upward SOC ratcheting and paid battery replenishment. Unavailable mode must not be interpreted as verified pause. Preserve user's EV-only tariff and overnight behavior.
3. Audit all hardware write paths, startup/unload, transient readback delay, manual override, source loss and recovery, 05:30 exit, Happy Hour, Power Down, grid outage. Include real backend sequences and independent command/register divergence. No claims of full physical prevention from unit tests.
4. Preserve 15% export floor, 10% household floor, 7 kW export, installed 14.5 kW import and separately approved higher-capacity profile. No release until exact-head checks and reviewed changes. 

## Repository-wide static inventory — first completed scan

CI run 46599327905 parsed 775 Python files (338 non-test), found 39 direct/possible service and control-helper call sites and 43 non-test files containing floor terminology. No direct number/select YAML service references were found by the static pattern. Direct physical FoxESS writes are centralised in `foxess_control_backend.py`; other literal number/select service calls were traced to EV SOC sync (Ohme SOC input), Happy Hour Ohme mode (registry-bound charger), and the idle/outage Ohme bridge (reviewed mode select). Recorder/statistics, supplier event join, notifications, and update/restart calls are distinct from inverter register writes. Added a CI allowlist for direct number/select writer modules and dynamic service calls that require review. Static scanning cannot exclude indirect calls, aliases, external automations or hardware faults. It does not replace sequence tests or physical commissioning.

The remaining design defect is the normal paid Self Use fallback to the external rollback floor when neither normal daytime authority nor charger pause is proven. Do not blindly lower it, because an unisolated connected EV may begin drawing. The fix requires an independently verified charger-protection state, explicit uncertainty handling, a non-ratcheting bounded live hold and separation from rollback. This remains a release blocker. Additional review: persisted hold proof still reads writable MinSOC echo in some paths; distinguish fresh sensor reports from service-call acceptance before claiming physical protection.

## Scoped active daytime EV protection experiment

Draft policy now distinguishes a qualified live paid-idle protective target from the stored rollback value. With a connected, non-charging EV, prior high rollback, explicit idle bridge opt-in, ordinary paid Self Use, independent fresh MinSOC sensor and fresh SOC/CT/battery/EV evidence, a 92% SOC observation can request 93% rather than 100%. When SOC reaches the already-established 93% floor, the same observed floor is retained, rather than adding a percentage point every scan. No Force Charge or export is authorised. Delayed register readback retains verified Self Use ownership and retries. This is a conservative whole-bus protection experiment, not physical EV-only routing. The bounded margin can still cause paid reserve replenishment, and a loss of proof or SOC movement above the held floor requires further design. Missing/stale/contradictory evidence retains existing conservative fallback; consequently the full no-recurrence requirement is NOT satisfied. No release until the complete uncertainty/rollback arbitration and actual hardware sequence are qualified.

## Temporary authority loss

The retained-floor experiment is now extended to loss of commissioning readiness, plan freshness/safety or preflight readiness only when an owned local Self Use state and a protective floor are independently observed, with fresh SOC, CT, export and battery evidence. No new hardware write or charger resume is authorised by this exception. Genuine explicit release and safety vetoes remain outside the exception, including grid loss, emergency stop, forced restoration, events, overload, and unreviewed bindings/version. The experiment still does not cover missing inverter evidence, a floor that is below physical SOC, or a failed physical handover. The full no-recurrence release gate remains open.

## Scoped release decision

User explicitly requested publication. Promote this validated recovery scope only; this does not close the broader no-recurrence acceptance gate. Independent inverter evidence remains necessary for the new fallback; missing evidence still retains conservative legacy behavior, and the bounded whole-bus EV hold can require limited reserve replenishment. Full ownership arbitration, complete EV-only routing and live fault-injection qualification remain outstanding. No changes to the installation's import limit or tariff policy. Verify actual behavior after installation.
