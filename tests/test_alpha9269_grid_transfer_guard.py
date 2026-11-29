"""Physical grid loss is a veto, not inferred from zero CT import."""

from datetime import UTC, datetime, timedelta

from kems_core.grid_transfer_guard import GridTransferGuard
from kems_core.models import ControlConfig, SimulationState, Snapshot
from kems_core.control import ControlEngine

NOW = datetime(2026, 11, 29, 23, 30, tzinfo=UTC)


def _proof(at, code):
    return {
        "source": "foxess_modbus_1.16.0_KH_133_inverter_state",
        "completed_at": at.isoformat(),
        "oldest_observation_age_seconds": 10.0,
        "state_code": code,
    }


def test_off_grid_latches_through_loss_and_requires_continuous_recovery():
    guard = GridTransferGuard()
    assert not guard.observe({}, NOW, 300)["blocks_grid_dispatch"]
    assert guard.observe(_proof(NOW, 4), NOW, 300)["blocks_grid_dispatch"]
    at = NOW + timedelta(seconds=30)
    assert guard.observe({}, at, 300)["status"] == "unverified_after_off_grid"
    assert guard.observe(_proof(at, 3), at, 300)["blocks_grid_dispatch"]
    # A gap of five minutes is not five minutes of continuous grid evidence.
    at += timedelta(seconds=300)
    assert guard.observe(_proof(at, 3), at, 300)["blocks_grid_dispatch"]
    for index in range(1, 11):
        current = at + timedelta(seconds=index * 30)
        result = guard.observe(_proof(current, 3), current, 300)
        assert result["blocks_grid_dispatch"] is (index < 10)
    assert result["status"] == "on_grid"


def test_physical_transfer_veto_overrides_confirmed_overnight_only_in_control():
    guard = GridTransferGuard()
    observation = guard.observe(_proof(NOW, 4), NOW, 300)
    snapshot = Snapshot(
        timestamp=NOW,
        off_peak=True,
        house_load_kw=2.0,
        battery_soc=70.0,
        grid_import_kw=0.0,
        physical_grid_transfer=observation,
    )
    config = ControlConfig(operating_mode="control")
    result = ControlEngine().plan(snapshot, SimulationState(), NOW, config)
    assert not result.grid_available
    assert result.island_mode_active
    assert not result.desired_ev_charging_allowed
    assert not result.desired_grid_export_allowed
    assert result.desired_charge_power_kw == 0.0
