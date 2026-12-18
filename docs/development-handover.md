# Development handover

Baseline: alpha9.325, reported published 18 December 2026. Installation not yet verified. Development scope: alpha9.326 (development efficiency).

## Backlog

- P0: Verify 325 installation and overnight physical control evidence.
- P2: Qualify EV-separated household forecasting and solar routing with independent evidence before granting control authority.
- P2: Reconcile supplier rewards only with verified settlement evidence.

## Release checklist

Record branch, PR, exact tested SHA, full validation results, merged SHA, release tag, bundle checksum and installation evidence. Distinguish pending, failed and verified stages. Update this file when work stops or changes scope.

## Current status

The 326 implementation is on alpha9326-development-efficiency. Use GitHub for
live evidence. The source version alone cannot confirm release or installation.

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
