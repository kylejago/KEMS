# Alpha9.316

The primary sensor's general Boolean covers both the fixed schedule and
smart-charge dispatch. The dedicated planned-dispatch sensor in upstream
Octopus Intelligent Tariff 1.9.1 reports smart-charge dispatch only. If
primary attributes are missing, require a unique fresh dedicated sensor from
the same registered config entry and an active fresh Ohme plan. Explicit
invalid, non-home, non-smart, ambiguous or off evidence cannot be bypassed.

A fresh connected idle Smart Charge EV can qualify before power flows only
with active supplier dispatch and matching active Ohme plan, operator whole
home and savings declarations, and the unchanged conservative sampled
allowance. Expiry remains bounded by the dispatch/plan and half-hour end.
No direct EV command or hardware safety gate is added or bypassed. The
supplier settlement and allowance remain unverified. Do not infer that
Ohme will start from a permission indication.

Recent import evidence now uses a bounded in-memory scan trace; restarts
clear it. No persistent history cadence, financial authority or cache key
changes. Dated gas bill corroboration and tariff-state correlation are
read-only. Historical household probes skip intervals outside the exact
reference bounds; no new native coverage is claimed.
