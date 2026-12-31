# Development handover

Alpha9.332 on alpha9332-planner follows Alpha9.331 (9930364). The 31 December
15:21 diagnostic had five qualifying non-EV days. Keep median validation
advisory. Check reserve against observed house demand and the physical cap,
exit_timing at the next EV window, live_vs_no_kems dates and recovered_fields,
and pending_reward_review for 20 Happy Hours and four Power Downs. Check
installation independently after the exact-tag release workflow succeeds.

Alpha9.331 on alpha9331-evidence follows PR #623 (21e855b). The 26 December
diagnostic confirmed Alpha9.330 installed. Check matched subset days and
full Live net, mixed settlement, Christmas 10:00 coverage, Power Down
9547/9448/9415/9118, replay coverage against 104/365, and selected_model.
Forecast selection remains reporting only. Check exact release assets on
main and verify installation separately. Use the linked PR for check SHAs.

Alpha9.330 on alpha9330-live-history updates managed History and Compare.
The 24 December 09:11 diagnostic confirmed Alpha9.329 running. After update,
check the new sections and the energy cost comparison periods.no_kems
fields. Partial periods keep Live totals and withhold savings. The existing
strategy fields remain available for other consumers. No dispatch changes.

Alpha9.329 on alpha9329-christmas covers 25 December 2026 only. Check
christmas_confirmed_hours, confirmed_booked_windows and the next physical
headroom calculation after each block. Forecast blocks assume overnight
recharge and average demand and PV. They grant no control authority.
Allow two tokens per hour and require independent Octopus confirmation.
Check version and bookings separately after a safe Home Assistant update.
Use the PR and main workflow history for publication evidence.

Alpha9.327 published 20 December and confirmed running 23 December 2026.
Alpha9.328 branch alpha9328-charge-evidence changes overnight retention
and diagnostic coverage. Verify the published assets and running version
independently. Check the next concurrent EV night for measured delivery
at zero targets. An unplugged night cannot qualify EV behaviour.

## Backlog

- Check import review coverage before interpreting zero sustained import.
- Compare Agile budget and stage time, primary slot state and qualification,
  independent non-EV and solar holdouts and solar shadow continuity.
- Keep provisional rewards separate until supplier evidence arrives.
- Preserve existing authority for dispatch, tariffs and settlement.

## Release checklist

Record PR, tested SHA, checks, merged SHA, release verification and HA
installation evidence separately. Use GitHub for current workflow results.

## Quick review from the repository root

- Run `python scripts/kems_dev.py status` for branch context, local revision and backlog.
- Run `python scripts/kems_dev.py diag new.json --previous old.json` locally.
  The previous file is optional. Full HA downloads now also contain
  `data.compact_summary`. Null indicates unavailable evidence. Check raw
  timestamps, stale fields and exceptions before drawing conclusions. Power
  changes are instantaneous samples. Keep household files out of Git.
- With requirements-dev installed, run `python scripts/kems_dev.py test diagnostics`,
  `test energy` or `test release` as appropriate. Full CI still runs on PR and main.
- Check the publisher job summary for the merged SHA, version and verified
  download digest. Verify installation independently with updates.running_kems_version.
  The retry workflow runs once for same-repository checkout network failures
  only. Inspect any remaining failures. Re-run a timed-out publisher only
  after its exact main SHA passes all required workflows.
