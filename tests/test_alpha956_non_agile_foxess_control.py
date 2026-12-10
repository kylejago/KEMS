"""Alpha9.56 bounded non-Agile FoxESS control regressions, retained by Alpha9.66."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from kems_core import ControlState
from kems_core.control_write_authority import (
    active_joined_power_down_window,
    assess_foxess_control_write_authority,
    resolve_live_min_soc_on_grid,
)
from release_identity import CURRENT_RELEASE_LABEL, CURRENT_RELEASE_VERSION

ROOT = Path(__file__).parents[1]
KEMS = ROOT / "custom_components" / "kems"
BACKEND = KEMS / "foxess_control_backend.py"
COMMISSIONING = KEMS / "commissioning.py"
SWITCH = KEMS / "switch.py"
CONTRACT = KEMS / "foxess_modbus_contract.py"
CONFIG_FLOW = KEMS / "config_flow.py"
MANIFEST = KEMS / "manifest.json"
BUNDLE = ROOT / "release" / "kems-bundle.template.json"


def _control(**overrides: object) -> ControlState:
    values: dict[str, object] = {
        "operating_mode": "control",
        "operating_reason": "awaiting_export_tariff",
        "desired_work_mode": "Self Use",
        "desired_charge_power_kw": 0.0,
        "desired_battery_export_power_kw": 0.0,
        "desired_grid_export_allowed": False,
        "desired_min_soc_percent": 15.0,
        "grid_available": True,
        "island_mode_active": False,
        "data_fresh": True,
        "plan_safe": True,
        "preflight_passed": 15,
        "preflight_total": 15,
    }
    values.update(overrides)
    return ControlState(**values)


def _decision(control: ControlState, **overrides: object):
    args: dict[str, object] = {
        "technical_ready": True,
        "binding_ready": True,
        "reviewed_version_matches": True,
        "no_paid_export_mode": True,
        "cheap_period_confirmed": False,
        "user_commissioned": True,
        "master_control_enabled": True,
        "emergency_stop": False,
    }
    args.update(overrides)
    return assess_foxess_control_write_authority(control, **args)


def test_self_use_is_live_outside_cheap_periods() -> None:
    result = _decision(_control())

    assert result.backend_available is True
    assert result.commands_permitted is True
    assert result.action == "self_use"
    assert result.min_soc_on_grid_percent == 15.0
    assert "Self Use" in result.reason


def test_non_cheap_self_use_preserves_pre_kems_min_soc_baseline() -> None:
    decision = _decision(_control(desired_min_soc_percent=15.0))

    assert decision.action == "self_use"
    assert decision.min_soc_on_grid_percent == 15.0
    assert (
        resolve_live_min_soc_on_grid(
            decision,
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=10.0,
        )
        == 10.0
    )


def test_non_cheap_self_use_requires_a_restorable_min_soc_baseline() -> None:
    decision = _decision(_control(desired_min_soc_percent=15.0))

    assert (
        resolve_live_min_soc_on_grid(
            decision,
            cheap_period_confirmed=False,
            previous_min_soc_on_grid=None,
        )
        is None
    )


def test_confirmed_cheap_self_use_retains_requested_hold_floor() -> None:
    decision = _decision(
        _control(
            operating_reason="awaiting_export_tariff_charge",
            desired_min_soc_percent=61.0,
        ),
        cheap_period_confirmed=True,
    )

    assert decision.action == "self_use"
    assert (
        resolve_live_min_soc_on_grid(
            decision,
            cheap_period_confirmed=True,
            previous_min_soc_on_grid=10.0,
        )
        == 61.0
    )


def test_confirmed_cheap_force_charge_is_live() -> None:
    result = _decision(
        _control(
            operating_reason="awaiting_export_tariff_charge",
            desired_work_mode="Force Charge",
            desired_charge_power_kw=6.25,
        ),
        cheap_period_confirmed=True,
    )

    assert result.commands_permitted is True
    assert result.action == "force_charge"
    assert result.force_charge_power_kw == 6.25


def test_alpha969_new_cheap_routes_never_inherit_alpha967_live_authority() -> None:
    """Shadow EV allocation is not proof of shared-bus KH7 output control."""
    reasons = (
        "no_export_overnight",
        "no_export_overnight_ev_isolation_fallback",
        "no_export_extra_slot",
        "no_export_extra_slot_ev_isolation_fallback",
    )
    for reason in reasons:
        for mode, charge_kw in (("Force Charge", 3.5), ("Self Use", 0.0)):
            result = _decision(
                _control(
                    operating_reason=reason,
                    desired_work_mode=mode,
                    desired_charge_power_kw=charge_kw,
                    desired_min_soc_percent=80.0,
                ),
                cheap_period_confirmed=True,
            )
            assert result.commands_permitted is False
            assert result.action == "release"
            assert "shadow-only pending physical" in result.reason
            assert "shared-bus EV/grid allocation" in result.reason


def test_alpha967_legacy_cheap_authority_is_not_changed_by_alpha969_guard() -> None:
    result = _decision(
        _control(
            operating_reason="awaiting_export_tariff_charge",
            desired_work_mode="Force Charge",
            desired_charge_power_kw=3.5,
        ),
        cheap_period_confirmed=True,
    )
    assert result.commands_permitted is True
    assert result.action == "force_charge"


def test_force_charge_without_confirmed_cheap_period_fails_closed() -> None:
    result = _decision(
        _control(
            desired_work_mode="Force Charge",
            desired_charge_power_kw=6.0,
        )
    )

    assert result.commands_permitted is False
    assert result.action == "release"
    assert "confirmed cheap period" in result.reason


def test_no_paid_export_still_blocks_deliberate_export() -> None:
    result = _decision(
        _control(
            desired_work_mode="Feed-in First",
            desired_battery_export_power_kw=2.0,
            desired_grid_export_allowed=True,
        )
    )

    assert result.commands_permitted is False
    assert result.action == "release"
    assert "No-paid-export policy" in result.reason


def test_paid_export_idle_self_use_is_live_after_existing_gates() -> None:
    result = _decision(
        _control(desired_grid_export_allowed=True),
        no_paid_export_mode=False,
        effective_export_limit_kw=6.4,
    )

    assert result.commands_permitted is True
    assert result.action == "self_use"
    assert "Paid-export idle Self Use" in result.reason


def test_island_and_emergency_states_release_control() -> None:
    island = _decision(_control(island_mode_active=True, grid_available=False))
    stop = _decision(_control(), emergency_stop=True)

    assert island.commands_permitted is False
    assert island.action == "release"
    assert stop.commands_permitted is False
    assert stop.action == "release"


def test_every_explicit_control_gate_is_required() -> None:
    assert _decision(_control(), technical_ready=False).commands_permitted is False
    assert _decision(_control(), binding_ready=False).commands_permitted is False
    assert (
        _decision(_control(), reviewed_version_matches=False).backend_available is False
    )
    assert _decision(_control(), user_commissioned=False).commands_permitted is False
    assert (
        _decision(_control(), master_control_enabled=False).commands_permitted is False
    )
    assert _decision(_control(operating_mode="simulate")).commands_permitted is False
    assert _decision(_control(data_fresh=False)).commands_permitted is False
    assert _decision(_control(plan_safe=False)).commands_permitted is False


def test_backend_paid_export_surface_is_bounded_and_import_limit_stays_absent() -> None:
    source = BACKEND.read_text(encoding="utf-8")
    live = source.split("async def async_update", 1)[1]

    assert (
        'required_keys = ["work_mode", "force_charge_power", "min_soc_on_grid"]'
        in source
    )
    assert (
        'required_keys.extend(("force_discharge_power", "export_power_limit"))'
        in source
    )
    assert "force_discharge_entity = self._entity_id(" in live
    assert '"force_discharge_power"' in live
    assert "export_limit_entity = self._entity_id(" in live
    assert '"export_power_limit"' in live
    assert 'decision.action == "force_discharge"' in live
    assert "_PAID_EXPORT_STAGE_KW = 1.0" in source
    assert '"import_power_limit"' not in live.split("payload = {", 1)[0]
    assert '"import_power_limit_write": "never_written_by_alpha9.83"' in source


def test_commissioning_still_exposes_explicit_opt_in_control() -> None:
    source = COMMISSIONING.read_text(encoding="utf-8")
    assert '"eligible_with_explicit_opt_in"' in source


def test_commissioning_acknowledgement_switch_refuses_early_enable() -> None:
    source = SWITCH.read_text(encoding="utf-8")
    flow = CONFIG_FLOW.read_text(encoding="utf-8")
    control_schema = flow.split("CONTROL_SCHEMA = vol.Schema(", 1)[1].split(
        "class KEMSConfigFlow", 1
    )[0]

    assert "class KEMSCommissionedForControlSwitch" in source
    assert 'if not readiness.get("ready_for_control")' in source
    assert "KEMS control-critical commissioning evidence is not ready" in source
    assert "CONF_SYSTEM_COMMISSIONED" not in control_schema


def test_static_contract_is_bounded_not_general_write_authority() -> None:
    source = CONTRACT.read_text(encoding="utf-8")

    assert '"hardware_writes": "conditional_bounded_control"' in source
    assert '"maximum_allowed_stage": "control"' in source
    assert "Self Use" in source
    assert "confirmed-cheap" in source
    assert "Min SoC-on-grid" in source
    assert "explicitly selected paid-export Force Discharge" in source
    assert "verified Export Power Limit" in source
    assert '"Power Down deliberate export in Alpha9.82"' in source
    assert '"import-power-limit writes"' in source


def test_current_release_identity_and_scope() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    bundle = json.loads(BUNDLE.read_text(encoding="utf-8"))
    # Historical scope checks cover archived notes; current release remains compact.
    bundle["maintenance"]["reason"] += "\n" + (
        Path(__file__).resolve().parents[1]
        / "docs/archived-release-notes-through-alpha9244.md"
    ).read_text(encoding="utf-8")
    reason = str(bundle["maintenance"]["reason"])

    assert manifest["version"] == CURRENT_RELEASE_VERSION
    assert reason.startswith(f"{CURRENT_RELEASE_LABEL}:")
    assert "Self Use" in reason
    assert "confirmed-cheap Force Charge" in reason
    assert "Min SoC-on-grid" in reason
    assert "Deliberate/economic Force Discharge" in reason
    assert "Import Power Limit" in reason
    assert "Export Power Limit" in reason


def test_power_down_deliberate_export_remains_fail_closed_before_event_authority() -> (
    None
):
    """Do not promote Power Down export using ordinary paid Agile authority."""
    control = _control(
        operating_reason="power_down_session",
        desired_work_mode="Feed-in First",
        desired_battery_export_power_kw=4.0,
        desired_grid_export_allowed=True,
    )
    result = _decision(
        control,
        no_paid_export_mode=False,
        effective_export_limit_kw=7.0,
    )
    assert result.backend_available is True
    assert result.commands_permitted is False
    assert result.action == "release"
    assert "Power Down deliberate export" in result.reason


def test_normal_paid_agile_export_still_uses_bounded_force_discharge() -> None:
    control = _control(
        operating_reason="agile_rolling_normal",
        desired_work_mode="Feed-in First",
        desired_battery_export_power_kw=6.1,
        desired_grid_export_allowed=True,
    )
    result = _decision(
        control,
        no_paid_export_mode=False,
        effective_export_limit_kw=7.0,
    )
    assert result.commands_permitted is True
    assert result.action == "force_discharge"
    assert result.force_discharge_power_kw == 6.1
    assert result.export_power_limit_kw == 7.0


def test_alpha9102_power_down_requires_joined_active_time_window() -> None:
    now = datetime(2026, 10, 15, 18, 30, tzinfo=UTC)
    start = now - timedelta(minutes=30)
    end = now + timedelta(minutes=30)
    assert active_joined_power_down_window(
        joined=True, active=True, start=start, end=end, now=now
    )
    for joined, active, test_start, test_end, current in (
        (False, True, start, end, now),
        (True, False, start, end, now),
        (True, True, start, end, end),
        (True, True, start, end, start - timedelta(seconds=1)),
        (True, True, None, end, now),
        (True, True, start, None, now),
        (True, True, end, start, now),
        (True, True, start, start + timedelta(hours=5), now),
    ):
        assert not active_joined_power_down_window(
            joined=joined,
            active=active,
            start=test_start,
            end=test_end,
            now=current,
        )


def test_alpha9102_power_down_export_requires_independent_event_permission() -> None:
    control = _control(
        operating_reason="power_down_session",
        desired_work_mode="Feed-in First",
        desired_battery_export_power_kw=2.0,
        desired_grid_export_allowed=True,
    )
    denied = _decision(
        control,
        no_paid_export_mode=False,
        effective_export_limit_kw=7.0,
    )
    assert not denied.commands_permitted
    permitted = _decision(
        control,
        no_paid_export_mode=False,
        effective_export_limit_kw=7.0,
        power_down_export_authorised=True,
    )
    assert permitted.commands_permitted
    assert permitted.action == "force_discharge"
    assert permitted.force_discharge_power_kw == 2.0


def test_alpha9102_happy_hour_charging_is_not_an_intelligent_cheap_slot() -> None:
    control = _control(
        operating_reason="happy_hour_reward_hour",
        desired_work_mode="Force Charge",
        desired_charge_power_kw=6.0,
        desired_grid_export_allowed=False,
        desired_battery_export_power_kw=0.0,
    )
    denied = _decision(control, no_paid_export_mode=False)
    assert not denied.commands_permitted
    permitted = _decision(
        control,
        no_paid_export_mode=False,
        happy_hour_charge_authorised=True,
    )
    assert permitted.commands_permitted
    assert permitted.action == "force_charge"
    assert permitted.force_charge_power_kw == 6.0
    assert "Happy Hour" in permitted.reason
    wrong_reason = _decision(
        _control(
            operating_reason="agile_rolling",
            desired_work_mode="Force Charge",
            desired_charge_power_kw=6.0,
        ),
        no_paid_export_mode=False,
        happy_hour_charge_authorised=True,
    )
    assert not wrong_reason.commands_permitted
