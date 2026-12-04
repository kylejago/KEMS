"""Alpha9.281: exact native SOC acquisition, not stale HA timestamps."""

from datetime import timedelta

from kems_core.agile_live_reserve import physical_energy_evidence_matches_snapshot
from kems_core.agile_physical_energy import PaidAgilePhysicalEnergyTracker

from test_alpha995_physical_energy_ledger import CONFIG, SIM, START, _snapshot


def _native(when, *, soc=74.0, age=20.0, source="foxess_modbus_1.16.0_KH_133"):
    return {
        "source": source,
        "oldest_observation_age_seconds": age,
        "completed_at": (when - timedelta(seconds=5)).isoformat(),
        "values": {"battery_soc": soc},
    }


def test_native_poll_recovers_old_unchanged_soc_after_reload():
    tracker = PaidAgilePhysicalEnergyTracker()
    when = START + timedelta(hours=3)
    snap = _snapshot(when, soc=74, native_poll_evidence=_native(when))
    first = tracker.observe(snap, SIM, CONFIG, now=when)
    assert first.lower_bound_kwh is None
    when += timedelta(minutes=1)
    snap = _snapshot(when, soc=74, native_poll_evidence=_native(when))
    proof = tracker.observe(snap, SIM, CONFIG, now=when)
    assert proof.source_soc_basis == "native_complete_poll"
    assert proof.lower_bound_kwh is not None
    assert 40 < proof.lower_bound_kwh < SIM.battery_capacity_kwh * 0.73
    assert proof.worst_case_gap_kwh < 0.1
    assert physical_energy_evidence_matches_snapshot(proof, snap, CONFIG, now=when)
    snap.native_poll_evidence = {}
    assert not physical_energy_evidence_matches_snapshot(
        proof, snap, CONFIG, now=when
    )


def test_invalid_native_poll_does_not_resurrect_old_soc():
    when = START + timedelta(hours=3)
    cases = [
        _native(when, soc=75),
        _native(when, age=61),
        _native(when, source="unreviewed"),
        dict(_native(when), completed_at=(when + timedelta(seconds=1)).isoformat()),
        dict(_native(when), completed_at=(when - timedelta(seconds=30)).isoformat()),
    ]
    for native in cases:
        tracker = PaidAgilePhysicalEnergyTracker()
        proof = tracker.observe(
            _snapshot(when, soc=74, native_poll_evidence=native),
            SIM,
            CONFIG,
            now=when,
        )
        assert proof.lower_bound_kwh is None
        assert proof.status == "awaiting_recent_physical_soc_anchor"


def test_history_cannot_replay_native_anchor():
    when = START + timedelta(hours=3)
    tracker = PaidAgilePhysicalEnergyTracker()
    tracker.replay(
        [_snapshot(when, soc=74, native_poll_evidence=_native(when))],
        SIM,
        CONFIG,
        now=when,
    )
    when += timedelta(minutes=1)
    proof = tracker.observe(_snapshot(when, soc=74), SIM, CONFIG, now=when)
    assert proof.lower_bound_kwh is None
    assert proof.status == "awaiting_recent_physical_soc_anchor"
