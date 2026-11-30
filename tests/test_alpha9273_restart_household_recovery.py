"""Regression coverage for the isolated restart household recovery path."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from custom_components.kems.commissioning_restart_proof import (
    restart_local_household_recovery_ready,
)

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "custom_components/kems/foxess_control_backend.py"


def _evidence():
    return {
        "restart_commissioning_proof_matches": True,
        "restart_commissioning_live_power_balance": {"ready": True},
        "foxess_unit_contract": {"ready": True},
        "foxess_site_evidence_sources_ready": True,
        "foxess_evidence_sources_ready": True,
        "checks": [
            {"key": key, "status": status, "required": True}
            for key, status in (
                ("foxess_telemetry_stability", "WAIT"),
                ("battery_power_direction", "WAIT"),
                ("foxess_power_balance", "WAIT"),
                ("tariff_data", "PASS"),
                ("foxess_export_limit_readback", "PASS"),
                ("emergency_stop", "PASS"),
            )
        ],
    }


def test_matched_prior_proof_and_balanced_live_data_allow_local_recovery():
    assert restart_local_household_recovery_ready(_evidence())


@pytest.mark.parametrize(
    "key",
    [
        "restart_commissioning_proof_matches",
        "restart_commissioning_live_power_balance",
        "foxess_unit_contract",
        "foxess_site_evidence_sources_ready",
        "foxess_evidence_sources_ready",
        "checks",
    ],
)
def test_missing_evidence_fails_closed(key):
    evidence = _evidence()
    evidence.pop(key)
    assert not restart_local_household_recovery_ready(evidence)


@pytest.mark.parametrize("index", range(6))
def test_failed_required_check_never_allows_recovery(index):
    evidence = deepcopy(_evidence())
    evidence["checks"][index]["status"] = "FAIL"
    assert not restart_local_household_recovery_ready(evidence)


@pytest.mark.parametrize("index", [3, 4, 5])
def test_unrelated_wait_never_allows_recovery(index):
    evidence = _evidence()
    evidence["checks"][index]["status"] = "WAIT"
    assert not restart_local_household_recovery_ready(evidence)


def test_fallback_is_only_local_self_use_after_verified_charger_pause():
    source = BACKEND.read_text(encoding="utf-8")
    block = source.split("restart_household_control = None", 1)[1]
    block = block.split("# A resolved regular tariff snapshot", 1)[0]
    assert 'desired_work_mode="Self Use"' in block
    assert "desired_charge_power_kw=0.0" in block
    assert "desired_battery_export_power_kw=0.0" in block
    assert "desired_grid_export_allowed=False" in block
    assert 'restart_household_decision.action == "self_use"' in block
    assert "and bridge_paused_verified" in block
    assert "and bridge_candidate" in block
    assert "not cheap_period_confirmed" in block
    assert "not force_restore" in block
    assert "not physical_grid_dispatch_blocked(snapshot)" in block
