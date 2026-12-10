"""Read-only KH7 AC correlation regression; never a hardware authority test."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from kems_core.commissioning_evidence import assess_foxess_power_balance
from kems_core.foxess_ac_balance import (
    assess_foxess_ac_ct_transition,
    assess_foxess_ac_side_sample,
    paid_export_stage_ct_conflict,
)

NOW = datetime(2026, 10, 21, 5, 34, 24, tzinfo=UTC)


def _observation(
    *,
    battery_kw: float = 1.516,
    inverter_kw: float = 0.34,
    ct_kw: float = -0.006,
    house_kw: float = 0.346,
    import_kw: float = 0.006,
    export_kw: float = 0.0,
    age_seconds: float = 9.0,
    report_lag_seconds: float = 1.0,
    unit: str = "kW",
) -> SimpleNamespace:
    reported_at = (NOW - timedelta(seconds=report_lag_seconds)).isoformat()
    return SimpleNamespace(
        timestamp=NOW,
        battery_soc=85.0,
        battery_power_kw=battery_kw,
        solar_power_kw=0.0,
        house_load_kw=house_kw,
        grid_import_kw=import_kw,
        grid_export_kw=export_kw,
        stale_fields=(),
        source_age_seconds={"house_load_kw": age_seconds},
        foxess_balance_probe={
            "observed_after_snapshot_at": (NOW + timedelta(seconds=1)).isoformat(),
            "force_discharge_stage_kw": 1.0,
            "last_applied_action": "force_discharge",
            "inverter_ac_output": {
                "value": inverter_kw,
                "unit": unit,
                "last_reported": reported_at,
            },
            "grid_ct": {
                "value": ct_kw,
                "unit": unit,
                "last_reported": reported_at,
            },
        },
    )


def test_original_mismatch_can_be_ac_consistent_without_granting_control() -> None:
    sample = _observation()
    result = assess_foxess_ac_side_sample(sample)
    assert result["status"] == "ac_cross_check_pass"
    assert result["inverter_ac_kw"] == pytest.approx(0.34)
    assert result["ac_implied_load_kw"] == pytest.approx(0.346)
    assert result["battery_dc_minus_inverter_ac_kw"] == pytest.approx(1.176)
    assert result["informational_only"]
    assert not result["independent_load_proven"]
    assert not result["hardware_write_authorised"]


def test_real_21_oct_0958_live_export_matches_ac_ct_within_four_watts() -> None:
    """Actual user-observed KH7 export: AC and CT align, DC is different."""
    sample = _observation(
        battery_kw=4.890,
        inverter_kw=6.940,
        ct_kw=6.778,
        house_kw=0.158,
        import_kw=0.0,
        export_kw=6.778,
        report_lag_seconds=0.001,
    )
    sample.timestamp = datetime(2026, 10, 21, 8, 58, 58, 590635, tzinfo=UTC)
    # Capture a coordinated group of readings (all within about 3 ms).
    sample.foxess_balance_probe["observed_after_snapshot_at"] = (
        sample.timestamp + timedelta(milliseconds=20)
    ).isoformat()
    for role in ("inverter_ac_output", "grid_ct"):
        sample.foxess_balance_probe[role]["last_reported"] = (
            sample.timestamp - timedelta(milliseconds=2)
        ).isoformat()
    sample.source_age_seconds["house_load_kw"] = 0.003

    result = assess_foxess_ac_side_sample(sample)
    assert result["status"] == "ac_cross_check_pass"
    assert result["ac_implied_load_kw"] == pytest.approx(0.162)
    assert result["foxess_reported_load_kw"] == pytest.approx(0.158)
    assert result["ac_load_residual_kw"] == pytest.approx(0.004)
    assert result["ct_split_residual_kw"] == pytest.approx(0.0)
    assert result["battery_dc_minus_inverter_ac_kw"] == pytest.approx(-2.05)
    assert result["informational_only"]
    assert not result["independent_load_proven"]
    assert not result["hardware_write_authorised"]


@pytest.mark.parametrize(
    "values",
    [
        dict(
            battery_kw=2.0,
            inverter_kw=1.8,
            ct_kw=1.4,
            house_kw=0.4,
            import_kw=0,
            export_kw=1.4,
        ),
        dict(
            battery_kw=-6.83,
            inverter_kw=-6.83,
            ct_kw=-7.38,
            house_kw=0.55,
            import_kw=7.38,
            export_kw=0,
        ),
    ],
)
def test_signed_ac_relationship_handles_export_and_grid_charging(
    values: dict[str, float],
) -> None:
    result = assess_foxess_ac_side_sample(_observation(**values))
    assert result["status"] == "ac_cross_check_pass"
    assert not result["hardware_write_authorised"]


def test_kilowatt_and_watt_unit_inputs_are_normalised() -> None:
    sample = _observation(inverter_kw=340.0, ct_kw=-6.0, unit="W")
    result = assess_foxess_ac_side_sample(sample)
    assert result["status"] == "ac_cross_check_pass"
    assert result["inverter_ac_kw"] == pytest.approx(0.34)


@pytest.mark.parametrize(
    "changes,expected",
    [
        (dict(report_lag_seconds=60), "not_time_aligned"),
        (dict(age_seconds=80), "house_report_stale"),
        (dict(unit="VA"), "invalid_or_missing_power"),
        (dict(ct_kw=1.0), "grid_ct_split_mismatch"),
        (dict(house_kw=1.6), "ac_load_mismatch"),
    ],
)
def test_freshness_units_and_genuine_inconsistency_are_not_hidden(
    changes: dict[str, object], expected: str
) -> None:
    result = assess_foxess_ac_side_sample(_observation(**changes))
    assert result["status"] == expected
    assert not result["hardware_write_authorised"]


def test_missing_probe_and_timestamps_fail_closed_in_diagnostics() -> None:
    sample = _observation()
    sample.foxess_balance_probe = {}
    assert assess_foxess_ac_side_sample(sample)["status"] == "missing_probe"
    sample = _observation()
    del sample.foxess_balance_probe["grid_ct"]["last_reported"]
    assert assess_foxess_ac_side_sample(sample)["status"] == "missing_timestamps"


def test_original_rolling_gate_still_rejects_seven_bad_dc_samples() -> None:
    records = []
    for i in range(60):
        sample = _observation()
        sample.timestamp = NOW + timedelta(seconds=i * 25)
        sample.foxess_balance_probe = {
            **sample.foxess_balance_probe,
            "observed_after_snapshot_at": (
                sample.timestamp + timedelta(seconds=1)
            ).isoformat(),
        }
        for role in ("inverter_ac_output", "grid_ct"):
            sample.foxess_balance_probe[role] = {
                **sample.foxess_balance_probe[role],
                "last_reported": (sample.timestamp - timedelta(seconds=1)).isoformat(),
            }
        if i >= 7:
            sample.battery_power_kw = 1.846
            sample.grid_export_kw = 1.5
            sample.house_load_kw = 0.346
            sample.foxess_balance_probe["inverter_ac_output"]["value"] = 1.846
            sample.foxess_balance_probe["grid_ct"]["value"] = 1.5
        records.append(sample)
    assessed = assess_foxess_power_balance(records, positive_is_discharge=True)
    assert not assessed.ready
    assert assessed.balanced_samples == 53
    assert assessed.balance_percent == 88.3
    assert assessed.ac_side_audit is not None
    assert assessed.ac_side_audit["informational_only"]
    assert not assessed.ac_side_audit["hardware_write_authorised"]
    assert assessed.failed_samples[0]["foxess_ac_cross_check"]["status"] == (
        "ac_cross_check_pass"
    )


@pytest.mark.parametrize(
    "clock,dc_kw,ac_kw,ct_kw,house_kw",
    [
        # Seven real Alpha9.117 failures, joined to KH7 History within 9.4 s.
        ("06:34:24", 1.516, 1.397, -0.006, 0.346),
        ("06:36:37", 1.519, 1.398, 0.017, 0.362),
        ("06:41:03", 1.513, 1.398, -0.012, 0.349),
        ("06:43:16", 1.520, 1.400, -0.009, 0.356),
        ("06:52:10", 1.397, 1.279, -0.009, 0.299),
        ("07:05:19", 1.543, 1.426, -0.014, 0.364),
        ("07:13:57", 1.469, 1.342, -0.019, 0.348),
    ],
)
def test_21_oct_seven_live_commissioning_failures_are_ac_ct_load_disagreements(
    clock: str,
    dc_kw: float,
    ac_kw: float,
    ct_kw: float,
    house_kw: float,
) -> None:
    """The missing 1kW is on the CT/load boundary, not DC-to-AC loss.

    These are REAL recorded values from a single KH7. The reported grid split
    is derived from signed CT and thus is NOT an independent validation.
    Do not waive either the failed-commissioning threshold or DNO/EV guards.
    """
    hours, minutes, seconds = (int(piece) for piece in clock.split(":"))
    timestamp = datetime(2026, 10, 21, hours - 1, minutes, seconds, tzinfo=UTC)
    sample = _observation(
        battery_kw=dc_kw,
        inverter_kw=ac_kw,
        ct_kw=ct_kw,
        house_kw=house_kw,
        import_kw=max(-ct_kw, 0.0),
        export_kw=max(ct_kw, 0.0),
    )
    sample.timestamp = timestamp
    sample.foxess_balance_probe["observed_after_snapshot_at"] = (
        timestamp + timedelta(milliseconds=100)
    ).isoformat()
    for role in ("inverter_ac_output", "grid_ct"):
        sample.foxess_balance_probe[role]["last_reported"] = (
            timestamp - timedelta(seconds=9)
        ).isoformat()
    sample.source_age_seconds["house_load_kw"] = 9.0

    result = assess_foxess_ac_side_sample(sample)
    assert result["status"] == "ac_load_mismatch"
    assert result["ac_load_residual_kw"] > 0.9
    assert 0.10 <= result["battery_dc_minus_inverter_ac_kw"] <= 0.14
    assert result["ct_split_residual_kw"] == pytest.approx(0.0)
    assert not result["independent_load_proven"]
    assert not result["hardware_write_authorised"]


def test_21_oct_adjacent_one_kw_export_is_ac_consistent() -> None:
    """Same stage and battery power, but a 1.052kW positive CT reading."""
    sample = _observation(
        battery_kw=1.513,
        inverter_kw=1.397,
        ct_kw=1.052,
        house_kw=0.345,
        import_kw=0.0,
        export_kw=1.052,
    )
    result = assess_foxess_ac_side_sample(sample)
    assert result["status"] == "ac_cross_check_pass"
    assert result["ac_load_residual_kw"] == pytest.approx(0.0)
    assert not result["hardware_write_authorised"]


def test_same_path_load_probe_never_grants_commissioning() -> None:
    """Only compare live shared-path registers; mode context stays diagnostic."""
    sample = _observation()
    sample.foxess_balance_probe["inverter_reported_load"] = {
        "value": 0.346,
        "unit": "kW",
    }
    bad = assess_foxess_power_balance([sample] * 12, positive_is_discharge=True)
    assert not bad.ready
    assert bad.balance_percent == 0.0
    probe = bad.failed_samples[0]["foxess_mode_probe"]
    assert probe["inverter_reported_load"]["value"] == 0.346
    assert probe["force_discharge_stage_kw"] == 1.0
    assert probe["last_applied_action"] == "force_discharge"
    assert "ct2_meter" not in probe
    assert "eps_ac_output" not in probe
    assert bad.failed_samples[0]["foxess_ac_cross_check"]["informational_only"]
    assert not bad.failed_samples[0]["foxess_ac_cross_check"][
        "hardware_write_authorised"
    ]


def test_21_oct_ct_changes_one_kw_while_inverter_and_house_remain_stable() -> None:
    """History confirms CT-only transition, not a DC/AC efficiency mismatch."""
    before = _observation(
        battery_kw=1.513,
        inverter_kw=1.397,
        ct_kw=1.052,
        house_kw=0.346,
        import_kw=0.0,
        export_kw=1.052,
    )
    after = _observation(
        battery_kw=1.519,
        inverter_kw=1.398,
        ct_kw=0.017,
        house_kw=0.362,
        import_kw=0.0,
        export_kw=0.017,
    )
    previous = assess_foxess_ac_side_sample(before)
    current = assess_foxess_ac_side_sample(after)
    assert previous["status"] == "ac_cross_check_pass"
    assert previous["ac_load_residual_kw"] == pytest.approx(-0.001)
    assert current["status"] == "ac_load_mismatch"
    assert current["ac_load_residual_kw"] == pytest.approx(1.019)
    assert abs(after.battery_power_kw - before.battery_power_kw) < 0.01
    assert (
        abs(
            after.foxess_balance_probe["inverter_ac_output"]["value"]
            - before.foxess_balance_probe["inverter_ac_output"]["value"]
        )
        < 0.01
    )
    assert abs(after.house_load_kw - before.house_load_kw) < 0.02
    assert (
        abs(
            after.foxess_balance_probe["grid_ct"]["value"]
            - before.foxess_balance_probe["grid_ct"]["value"]
        )
        > 1.0
    )
    assert not current["hardware_write_authorised"]


def test_constant_zero_ct2_is_not_a_secondary_source_proof() -> None:
    """The flat -0.0kW CT2 history cannot resolve the KH7 grid mismatch."""
    sample = _observation(
        battery_kw=1.519,
        inverter_kw=1.398,
        ct_kw=0.017,
        house_kw=0.362,
        import_kw=0.0,
        export_kw=0.017,
    )
    sample.foxess_balance_probe["ct2_meter"] = {
        "value": -0.0,
        "unit": "kW",
        "last_reported": "2026-10-21T05:30:00+00:00",
    }
    result = assess_foxess_ac_side_sample(sample)
    assert result["status"] == "ac_load_mismatch"
    assert not result["independent_load_proven"]
    assert not result["hardware_write_authorised"]


@pytest.mark.parametrize(
    "dc_kw,ac_kw,ct_kw,house_kw",
    [
        (1.516, 1.397, -0.006, 0.346),
        (1.519, 1.398, 0.017, 0.362),
        (1.513, 1.398, -0.012, 0.349),
        (1.520, 1.400, -0.009, 0.356),
        (1.397, 1.279, -0.009, 0.299),
        (1.543, 1.426, -0.014, 0.364),
        (1.469, 1.342, -0.019, 0.348),
    ],
)
def test_real_ct_conflicts_are_inconclusive_at_staged_export(
    dc_kw: float, ac_kw: float, ct_kw: float, house_kw: float
) -> None:
    """Seven recorded anomalies must not be mistaken for failed inverter writes."""
    sample = _observation(
        battery_kw=dc_kw,
        inverter_kw=ac_kw,
        ct_kw=ct_kw,
        house_kw=house_kw,
        import_kw=max(-ct_kw, 0.0),
        export_kw=max(ct_kw, 0.0),
    )
    assert paid_export_stage_ct_conflict(sample)
    assert not assess_foxess_ac_side_sample(sample)["hardware_write_authorised"]


def test_healthy_one_kw_export_remains_eligible_for_physical_proof() -> None:
    sample = _observation(
        battery_kw=1.513,
        inverter_kw=1.397,
        ct_kw=1.052,
        house_kw=0.345,
        import_kw=0.0,
        export_kw=1.052,
    )
    assert not paid_export_stage_ct_conflict(sample)
    assert assess_foxess_ac_side_sample(sample)["status"] == "ac_cross_check_pass"


@pytest.mark.parametrize(
    "changes",
    [
        {"inverter_kw": 0.34, "ct_kw": -0.006, "house_kw": 0.346},
        {"battery_kw": 0.0},
        {"battery_kw": -1.516},
        {"inverter_kw": 3.0},
        {"ct_kw": 0.4, "export_kw": 0.4},
        {"report_lag_seconds": 90.0},
        {"age_seconds": 90.0},
    ],
)
def test_ct_conflict_does_not_hide_other_failure_types(
    changes: dict[str, object],
) -> None:
    defaults: dict[str, object] = dict(
        battery_kw=1.519,
        inverter_kw=1.398,
        ct_kw=0.017,
        house_kw=0.362,
        import_kw=0.0,
        export_kw=0.017,
    )
    defaults.update(changes)
    assert not paid_export_stage_ct_conflict(_observation(**defaults))


def test_ct_conflict_does_not_hide_solar_missing_or_stale_proof() -> None:
    sample = _observation(
        battery_kw=1.519,
        inverter_kw=1.398,
        ct_kw=0.017,
        house_kw=0.362,
        import_kw=0.0,
        export_kw=0.017,
    )
    sample.solar_power_kw = 1.0
    assert not paid_export_stage_ct_conflict(sample)
    sample.solar_power_kw = 0.0
    sample.foxess_balance_probe = {}
    assert not paid_export_stage_ct_conflict(sample)
    sample = _observation(
        battery_kw=1.519,
        inverter_kw=1.398,
        ct_kw=0.017,
        house_kw=0.362,
        import_kw=0.0,
        export_kw=0.017,
    )
    sample.stale_fields = ("grid_import_kw",)
    assert not paid_export_stage_ct_conflict(sample)


def test_backend_checks_ct_conflict_before_three_strike_block() -> None:
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1]
        / "custom_components/kems/foxess_control_backend.py"
    ).read_text(encoding="utf-8")
    stage = source.split("async def _async_observe_paid_export_stage(", 1)[1]
    stage = stage.split("async def _async_restore(", 1)[0]
    check_at = stage.index("and paid_export_stage_ct_conflict(")
    fail_at = stage.index("self._paid_export_stage_failures += 1")
    assert check_at < fail_at
    assert "self._paid_export_stage_samples = 0" in stage[check_at:fail_at]
    assert "self._paid_export_stage_failures += 1" not in stage[check_at:fail_at]
    assert "self._paid_export_stage_blocked = True" in stage[fail_at:]


def _history_pair(
    *,
    early_grid_kw: float = 1.074,
    late_grid_kw: float = -0.006,
    early_ac_kw: float = 1.396,
    late_ac_kw: float = 1.397,
    early_house_kw: float = 0.318,
    late_house_kw: float = 0.346,
    early_battery_kw: float = 1.516,
    late_battery_kw: float = 1.516,
    late_seconds: int = 66,
    start_utc: tuple[int, int, int] = (5, 33, 9),
) -> tuple[SimpleNamespace, SimpleNamespace]:
    """Replay two FoxESS register cohorts from 06:33:09 and 06:34:15 BST."""
    snapshots = []
    for index, (ct, ac, house, battery) in enumerate(
        (
            (early_grid_kw, early_ac_kw, early_house_kw, early_battery_kw),
            (late_grid_kw, late_ac_kw, late_house_kw, late_battery_kw),
        )
    ):
        at = datetime(2026, 10, 21, *start_utc, tzinfo=UTC)
        if index:
            at += timedelta(seconds=late_seconds)
        sample = _observation(
            battery_kw=battery,
            inverter_kw=ac,
            ct_kw=ct,
            house_kw=house,
            import_kw=max(-ct, 0.0),
            export_kw=max(ct, 0.0),
        )
        sample.timestamp = at
        sample.source_age_seconds["house_load_kw"] = 0.5
        sample.foxess_balance_probe["observed_after_snapshot_at"] = (
            at + timedelta(seconds=1)
        ).isoformat()
        for field in ("inverter_ac_output", "grid_ct"):
            sample.foxess_balance_probe[field]["last_reported"] = (
                at - timedelta(milliseconds=500)
            ).isoformat()
        snapshots.append(sample)
    return snapshots[0], snapshots[1]


def test_historical_ct_step_is_flagged_without_blame_or_write_authority() -> None:
    early, late = _history_pair()
    result = assess_foxess_ac_ct_transition(early, late)
    assert result["status"] == ("ct_export_step_without_matching_source_or_load_step")
    assert result["grid_ct_change_kw"] == pytest.approx(-1.08)
    assert result["inverter_ac_change_kw"] == pytest.approx(0.001)
    assert result["reported_house_change_kw"] == pytest.approx(0.028)
    assert result["battery_dc_change_kw"] == pytest.approx(0.0)
    assert result["seconds_between_samples"] == 66.0
    assert result["informational_only"]
    assert not result["independent_meter_proven"]
    assert not result["ct_hardware_fault_proven"]
    assert not result["hardware_write_authorised"]


def test_real_ct_transition_is_in_commissioning_diagnostics_but_cannot_pass() -> None:
    early, late = _history_pair()
    evidence = assess_foxess_power_balance(
        [early, late], minimum_samples=1, positive_is_discharge=True
    )
    assert not evidence.ready
    assert evidence.balance_percent == 50.0
    assert evidence.ac_side_audit is not None
    assert evidence.ac_side_audit["transition_status_counts"] == {
        "ct_export_step_without_matching_source_or_load_step": 1
    }
    assert len(evidence.ac_side_audit["ct_export_step_examples"]) == 1
    assert not evidence.ac_side_audit["hardware_write_authorised"]
    assert evidence.failed_samples[0]["foxess_ac_transition"]["status"] == (
        "ct_export_step_without_matching_source_or_load_step"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"late_seconds": 120},
        {"late_ac_kw": 0.30},
        {"late_house_kw": 1.4},
        {"late_battery_kw": 0.20},
        {"late_grid_kw": 0.91},
        {"early_grid_kw": 0.017},
    ],
)
def test_ct_step_audit_does_not_accuse_meter_on_normal_or_unpaired_changes(
    change: dict[str, float],
) -> None:
    early, late = _history_pair(**change)
    result = assess_foxess_ac_ct_transition(early, late)
    assert result["status"] != ("ct_export_step_without_matching_source_or_load_step")
    assert not result["hardware_write_authorised"]


def test_ct_step_audit_fails_closed_on_stale_modbus_cohort() -> None:
    early, late = _history_pair()
    late.foxess_balance_probe["grid_ct"]["last_reported"] = (
        late.timestamp - timedelta(seconds=90)
    ).isoformat()
    assert assess_foxess_ac_ct_transition(early, late)["status"] == (
        "no_comparable_transition"
    )


def test_ct_disagreement_persists_across_two_actual_physical_cohorts() -> None:
    """06:36:28 to 06:37:26: grid CT stayed near zero for 58 seconds."""
    first, second = _history_pair(
        early_grid_kw=0.017,
        late_grid_kw=0.029,
        early_ac_kw=1.398,
        late_ac_kw=1.395,
        early_house_kw=0.362,
        late_house_kw=0.345,
        early_battery_kw=1.519,
        late_battery_kw=1.512,
        late_seconds=58,
        start_utc=(5, 36, 28),
    )
    result = assess_foxess_ac_ct_transition(first, second)
    assert result["status"] == "ct_load_disagreement_persists_across_cohorts"
    assert result["seconds_between_samples"] == 58.0
    assert result["grid_ct_change_kw"] == pytest.approx(0.012)
    assert result["inverter_ac_change_kw"] == pytest.approx(-0.003)
    assert result["reported_house_change_kw"] == pytest.approx(-0.017)
    assert not result["ct_hardware_fault_proven"]
    assert not result["hardware_write_authorised"]


def _alpha9119_mode_change_sample(
    at: datetime,
    *,
    ac_kw: float,
    ct_kw: float,
    house_kw: float,
    battery_kw: float,
    transition: bool,
) -> SimpleNamespace:
    """Reproduce the exact timing/provenance of 19:02 KH7 historical failures."""
    write_at = at - timedelta(seconds=10.2)
    observed_at = (
        write_at + timedelta(seconds=1.0) if transition else (at - timedelta(seconds=1))
    )
    sample = _observation(
        battery_kw=battery_kw,
        inverter_kw=ac_kw,
        ct_kw=ct_kw,
        house_kw=house_kw,
        import_kw=max(-ct_kw, 0.0),
        export_kw=max(ct_kw, 0.0),
    )
    sample.timestamp = at
    sample.foxess_balance_probe.update(
        {
            "observed_after_snapshot_at": (at + timedelta(milliseconds=25)).isoformat(),
            "last_applied_action": "self_use" if transition else "force_discharge",
            "last_write_at": write_at.isoformat(),
            "last_write_result": "Alpha9.67 bounded FoxESS command applied",
            "work_mode": {"value": "Self Use" if transition else "Force Discharge"},
            "inverter_reported_load": {
                "value": house_kw,
                "last_reported": observed_at.isoformat(),
                "unit": "kW",
            },
        }
    )
    for role in ("inverter_ac_output", "grid_ct"):
        sample.foxess_balance_probe[role]["last_reported"] = observed_at.isoformat()
    sample.source_age_seconds["house_load_kw"] = (at - observed_at).total_seconds()
    return sample


_ALPHA9119_SEVEN_BAD = [
    (6.003, 1.812, 0.426, 6.218),
    (6.057, -0.029, 0.417, 6.292),
    (7.046, 5.591, 0.461, 7.301),
    (7.154, 1.607, 0.454, 7.453),
    (6.981, -0.042, 0.421, 7.280),
    (7.271, 0.279, 0.434, 7.563),
    (7.263, 2.192, 0.424, 7.561),
]


def _alpha9119_history(
    *, transition: bool = True, final_bad: bool = False, bad_count: int = 7
) -> list[SimpleNamespace]:
    records = []
    bad_indices = [3, 7, 13, 21, 32, 40, 52]
    for index in range(60):
        at = NOW + timedelta(seconds=25 * index)
        if index in bad_indices[:bad_count] or (final_bad and index == 59):
            ac, ct, house, battery = _ALPHA9119_SEVEN_BAD[
                (bad_indices.index(index) if index in bad_indices else 0) % 7
            ]
            records.append(
                _alpha9119_mode_change_sample(
                    at,
                    ac_kw=ac,
                    ct_kw=ct,
                    house_kw=house,
                    battery_kw=battery,
                    transition=transition,
                )
            )
        else:
            records.append(
                _alpha9119_mode_change_sample(
                    at,
                    ac_kw=6.0,
                    ct_kw=5.6,
                    house_kw=0.4,
                    battery_kw=6.0,
                    transition=False,
                )
            )
    return records


def test_alpha9119_seven_real_transitions_are_quarantined() -> None:
    records = _alpha9119_history()
    strict = assess_foxess_power_balance(records, positive_is_discharge=True)
    assert strict.balanced_samples == 53
    assert strict.eligible_samples == 60
    assert strict.balance_percent == 88.3
    assert not strict.ready

    settled = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert settled.ready
    assert settled.balance_percent == 100.0
    assert settled.balanced_samples == 53
    assert settled.eligible_samples == 53
    assert settled.ac_side_audit["post_command_settling_quarantined_count"] == 7
    assert settled.ac_side_audit["post_command_settling_verified"]
    assert not settled.ac_side_audit["hardware_write_authorised"]


def test_alpha9119_no_mode_write_no_settling_quarantine() -> None:
    records = _alpha9119_history(transition=False)
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert not evidence.ready
    assert evidence.balanced_samples == 53
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 0


def test_alpha9119_recent_unverified_transition_is_not_control_authority() -> None:
    records = _alpha9119_history(final_bad=True)
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert not evidence.ready
    assert evidence.state == "settling_unverified"
    assert not evidence.ac_side_audit["post_command_settling_verified"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda x: x.foxess_balance_probe.update({"last_write_at": None}),
        lambda x: x.foxess_balance_probe.update({"last_write_result": None}),
        lambda x: x.foxess_balance_probe.update({"work_mode": {"value": "Back-up"}}),
        lambda x: x.foxess_balance_probe["grid_ct"].update(
            {"last_reported": (x.timestamp - timedelta(seconds=7)).isoformat()}
        ),
        lambda x: x.foxess_balance_probe["grid_ct"].update(
            {"last_reported": (x.timestamp - timedelta(seconds=1)).isoformat()}
        ),
        lambda x: setattr(x, "grid_export_kw", 7.2),
    ],
)
def test_alpha9119_untrusted_timing_readback_and_export_limit_fail_closed(
    mutate,
) -> None:
    records = _alpha9119_history()
    for index in [3, 7, 13, 21, 32, 40, 52]:
        mutate(records[index])
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert not evidence.ready
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 0


def test_alpha9119_more_than_eight_transitions_fail_closed() -> None:
    records = _alpha9119_history()
    for index in (42, 44):
        records[index] = _alpha9119_mode_change_sample(
            records[index].timestamp,
            ac_kw=6.981,
            ct_kw=-0.042,
            house_kw=0.421,
            battery_kw=7.280,
            transition=True,
        )
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 9
    assert not evidence.ready
    assert evidence.state == "settling_unverified"


@pytest.mark.parametrize("count", [12, 14, 29])
def test_alpha9120_clean_restarted_session_needs_no_transition_quarantine(
    count: int,
) -> None:
    """Real 19:54 Alpha9.119 regression: all 14 records balanced, zero exclusions.

    A previous unconditional 30-sample/two-latest requirement wrongly blocked
    control after restart, despite a perfect physical balance history.
    """
    records = [
        _alpha9119_mode_change_sample(
            NOW + timedelta(seconds=i * 25),
            ac_kw=6.0,
            ct_kw=5.6,
            house_kw=0.4,
            battery_kw=6.0,
            transition=False,
        )
        for i in range(count)
    ]
    # AC timing quality is a separate diagnostic when no cohort was waived.
    # This is physically balanced, though the AC audit is not time aligned.
    records[-1].foxess_balance_probe["grid_ct"]["last_reported"] = (
        records[-1].timestamp + timedelta(seconds=1)
    ).isoformat()
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert evidence.ready
    assert evidence.state == "balanced"
    assert evidence.eligible_samples == count
    assert evidence.balanced_samples == count
    assert evidence.balance_percent == 100.0
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 0
    assert evidence.ac_side_audit["post_command_settling_verified"]


def test_alpha9120_clean_11_samples_still_collects() -> None:
    records = [
        _alpha9119_mode_change_sample(
            NOW + timedelta(seconds=i * 25),
            ac_kw=6.0,
            ct_kw=5.6,
            house_kw=0.4,
            battery_kw=6.0,
            transition=False,
        )
        for i in range(11)
    ]
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert not evidence.ready
    assert evidence.state == "collecting"


@pytest.mark.parametrize("count,expected_ready", [(30, False), (31, True)])
def test_alpha9120_real_excluded_transition_needs_30_settled_proofs(
    count: int, expected_ready: bool
) -> None:
    records = [
        _alpha9119_mode_change_sample(
            NOW + timedelta(seconds=i * 25),
            ac_kw=6.0,
            ct_kw=5.6,
            house_kw=0.4,
            battery_kw=6.0,
            transition=False,
        )
        for i in range(count)
    ]
    records[4] = _alpha9119_mode_change_sample(
        records[4].timestamp,
        ac_kw=6.981,
        ct_kw=-0.042,
        house_kw=0.421,
        battery_kw=7.280,
        transition=True,
    )
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert evidence.ready is expected_ready
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 1
    assert evidence.eligible_samples == count - 1
    assert evidence.balanced_samples == count - 1
    assert evidence.state == ("balanced" if expected_ready else "settling_unverified")


def test_alpha9120_no_exclusion_never_waives_genuine_mismatch() -> None:
    records = [
        _alpha9119_mode_change_sample(
            NOW + timedelta(seconds=i * 25),
            ac_kw=6.0,
            ct_kw=5.6,
            house_kw=0.4,
            battery_kw=6.0,
            transition=False,
        )
        for i in range(14)
    ]
    for index in (4, 8):
        records[index].battery_power_kw = 9.0
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert not evidence.ready
    assert evidence.balance_percent < 90.0
    assert evidence.state == "power_balance_mismatch"
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 0


def _alpha9121_released_backup_history() -> list[SimpleNamespace]:
    """Replay the 22:55 BST KH7 backup / stopped-reporting RPower deadlock."""
    records = _alpha9119_history(bad_count=1)
    release_at = records[-1].timestamp - timedelta(seconds=600)
    ac_reported = (release_at + timedelta(seconds=25)).isoformat()
    for record in records[-2:]:
        observed = record.timestamp
        record.battery_power_kw = 0.199
        record.house_load_kw = 0.272
        record.grid_import_kw = 0.278
        record.grid_export_kw = 0.0
        record.grid_flow_mode = "separate_positive_sources"
        record.raw_grid_import_kw = 0.278
        record.raw_grid_export_kw = 0.0
        record.source_age_seconds = {
            "battery_power_kw": 9.1,
            "house_load_kw": 9.1,
        }
        record.foxess_balance_probe.update(
            {
                "last_applied_action": None,
                "last_write_result": "KEMS FoxESS ownership released safely",
                "last_write_at": release_at.isoformat(),
                "commands_permitted_previous_cycle": False,
                "work_mode": {"value": "Back-up", "status": "PASS"},
                "inverter_ac_output": {
                    "value": 0.0,
                    "unit": "kW",
                    "last_reported": ac_reported,
                },
                "grid_ct": {
                    "value": -0.278,
                    "unit": "kW",
                    "last_reported": (observed - timedelta(seconds=44.8)).isoformat(),
                },
                "inverter_reported_load": {
                    "value": 0.272,
                    "unit": "kW",
                    "last_reported": (observed - timedelta(seconds=9.1)).isoformat(),
                },
            }
        )
    return records


def test_alpha9121_live_2255_deadlock_recovers_with_two_safe_backup_samples() -> None:
    records = _alpha9121_released_backup_history()
    # Reproduce release-only mode where RPower ceased updating but physical
    # grid, house, battery and split-grid readings remained coherent and fresh.
    previous = assess_foxess_power_balance(records, positive_is_discharge=True)
    assert previous.ready
    assert previous.balanced_samples == 59

    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert evidence.ready
    assert evidence.state == "balanced"
    assert evidence.balanced_samples == 59
    assert evidence.eligible_samples == 59
    assert evidence.balance_percent == 100.0
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 1
    assert evidence.ac_side_audit["post_safe_release_idle_proofs"] == 2
    assert evidence.ac_side_audit["post_command_settling_verified"]
    assert not evidence.ac_side_audit["hardware_write_authorised"]


@pytest.mark.parametrize(
    "break_recovery",
    [
        lambda r: r.foxess_balance_probe.update(
            {"last_write_result": "command applied"}
        ),
        lambda r: r.foxess_balance_probe.update(
            {"last_write_at": r.timestamp.isoformat()}
        ),
        lambda r: r.foxess_balance_probe.update(
            {"work_mode": {"value": "Force Discharge", "status": "PASS"}}
        ),
        lambda r: r.foxess_balance_probe.update(
            {"work_mode": {"value": "Back-up", "status": "UNKNOWN"}}
        ),
        lambda r: r.foxess_balance_probe.update(
            {"commands_permitted_previous_cycle": True}
        ),
        lambda r: r.foxess_balance_probe["grid_ct"].update(
            {"last_reported": (r.timestamp - timedelta(seconds=95)).isoformat()}
        ),
        lambda r: r.foxess_balance_probe["grid_ct"].update({"value": 2.9}),
        lambda r: r.foxess_balance_probe["inverter_reported_load"].update(
            {"last_reported": (r.timestamp - timedelta(seconds=50)).isoformat()}
        ),
        lambda r: r.foxess_balance_probe["inverter_ac_output"].update(
            {"last_reported": (r.timestamp - timedelta(seconds=2)).isoformat()}
        ),
        lambda r: r.foxess_balance_probe["inverter_ac_output"].update({"value": 2.0}),
        lambda r: setattr(r, "grid_flow_mode", "signed_grid_source"),
        lambda r: setattr(r, "raw_grid_import_kw", None),
        lambda r: setattr(r, "raw_grid_import_kw", 0.8),
        lambda r: setattr(r, "grid_export_kw", 7.2),
        lambda r: setattr(r, "battery_power_kw", 1.2),
        lambda r: setattr(r, "house_load_kw", 3.0),
    ],
)
def test_alpha9121_idle_recovery_fail_closed_on_missing_or_unsafe_proof(
    break_recovery,
) -> None:
    records = _alpha9121_released_backup_history()
    # One of the two newest is enough to veto the entire recovered authority.
    break_recovery(records[-1])
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert not evidence.ready
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 1


def test_alpha9121_missing_first_post_release_backup_proof_blocks() -> None:
    records = _alpha9121_released_backup_history()
    records[-2].foxess_balance_probe["last_write_result"] = "not verified"
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert not evidence.ready
    assert evidence.state == "settling_unverified"


def test_alpha9121_no_quarantine_does_not_require_idle_recovery() -> None:
    records = _alpha9121_released_backup_history()
    records[3] = _alpha9119_mode_change_sample(
        records[3].timestamp,
        ac_kw=6.0,
        ct_kw=5.6,
        house_kw=0.4,
        battery_kw=6.0,
        transition=False,
    )
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, quarantine_self_use_settling=True
    )
    assert evidence.ready
    assert evidence.ac_side_audit["post_command_settling_quarantined_count"] == 0


def test_ac_command_comparison_requires_coherent_post_command_observation():
    sample = _observation(
        battery_kw=7.624,
        inverter_kw=7.296,
        ct_kw=4.722,
        house_kw=2.568,
        import_kw=0.0,
        export_kw=4.729,
    )
    sample.foxess_balance_probe.update(
        {
            "last_write_at": (NOW - timedelta(minutes=2)).isoformat(),
            "commands_permitted_previous_cycle": True,
            "work_mode": {"value": "Force Discharge", "status": "PASS"},
            "force_discharge_power": {"value": 6.999, "status": "PASS"},
        }
    )
    result = assess_foxess_ac_side_sample(sample)
    comparison = result["force_discharge_command_comparison"]
    assert comparison["status"] == "coherent_ac_to_command_observation"
    assert comparison["ac_minus_command_kw"] == pytest.approx(0.297)
    assert comparison["command_is_verified_ac_limit"] is False
    assert comparison["hardware_write_authorised"] is False

    sample.foxess_balance_probe["last_write_at"] = NOW.isoformat()
    result = assess_foxess_ac_side_sample(sample)
    assert (
        result["force_discharge_command_comparison"]["status"]
        == "post_command_readback_unverified"
    )
    sample.foxess_balance_probe["inverter_ac_output"]["last_reported"] = (
        NOW - timedelta(seconds=44)
    ).isoformat()
    result = assess_foxess_ac_side_sample(sample)
    assert result["status"] == "not_time_aligned"
    assert "force_discharge_command_comparison" not in result


def test_precomputed_transition_checks_match_original_diagnostic():
    before, after = _history_pair()
    assert assess_foxess_ac_ct_transition(
        before,
        after,
        previous_check=assess_foxess_ac_side_sample(before),
        current_check=assess_foxess_ac_side_sample(after),
    ) == assess_foxess_ac_ct_transition(before, after)


def test_coherent_force_discharge_observations_are_deduplicated_and_read_only():
    records = []
    for index in range(4):
        sample = _observation(
            battery_kw=7.634,
            inverter_kw=7.302,
            ct_kw=6.099,
            house_kw=1.203,
            import_kw=0.0,
            export_kw=6.099,
        )
        sample.timestamp = NOW + timedelta(seconds=10 * index)
        report_at = (sample.timestamp - timedelta(seconds=1)).isoformat()
        sample.foxess_balance_probe.update(
            {
                "observed_after_snapshot_at": (
                    sample.timestamp + timedelta(seconds=1)
                ).isoformat(),
                "last_write_at": (NOW - timedelta(minutes=5)).isoformat(),
                "commands_permitted_previous_cycle": True,
                "work_mode": {"value": "Force Discharge", "status": "PASS"},
                "force_discharge_power": {"value": 6.999, "status": "PASS"},
            }
        )
        for role in ("inverter_ac_output", "grid_ct"):
            sample.foxess_balance_probe[role]["last_reported"] = report_at
        records.append(sample)
    # One coherent pair and its repeat, one AC mismatch, and one
    # PV-contaminated command comparison.
    records[1].foxess_balance_probe["inverter_ac_output"]["last_reported"] = records[
        0
    ].foxess_balance_probe["inverter_ac_output"]["last_reported"]
    records[1].foxess_balance_probe["grid_ct"]["last_reported"] = records[
        0
    ].foxess_balance_probe["grid_ct"]["last_reported"]
    records[2].house_load_kw = 3.0
    records[3].solar_power_kw = 0.5
    evidence = assess_foxess_power_balance(
        records, positive_is_discharge=True, minimum_samples=1
    )
    audit = evidence.ac_side_audit["force_discharge_ac_observation"]
    assert audit["distinct_coherent_register_pairs"] == 1
    assert audit["ac_minus_command_above_250w_pairs"] == 1
    assert audit["maximum_ac_minus_command_kw"] == pytest.approx(0.303)
    assert audit["status_counts"]["repeated_register_pair"] == 1
    assert audit["status_counts"]["ac_cohort_not_consistent"] == 1
    assert audit["status_counts"]["solar_or_non_discharge_excluded"] == 1
    assert audit["command_is_verified_ac_limit"] is False
    assert audit["hardware_write_authorised"] is False
    assert evidence.ac_side_audit["observed_grid_export_limit_violations"] == 0
