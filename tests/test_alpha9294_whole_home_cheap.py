"""Shared whole-home extra tariff authority, with no hardware I/O."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from kems_core.models import Snapshot
from kems_core.whole_home_cheap import (
    primary_dispatch_observation,
    registered_dispatch_refresh_entities,
    registered_primary_dispatch,
    resolve_whole_home_extra,
    sampled_allowance,
)

NOW = datetime(2026, 12, 8, 13, 5, tzinfo=UTC)


def _sample(**kw):
    values = dict(
        timestamp=NOW,
        off_peak=False,
        ev_connected=True,
        ev_charging=True,
        ev_power_kw=3.5,
        ev_power_age_seconds=3,
        current_import_rate=35.8828,
        intelligent_slot_evidence={
            "effective_fallback_offpeak_rate_pence": 6.6,
            "effective_fallback_day_rate_pence": 35.8828,
        },
    )
    values.update(kw)
    return Snapshot(**values)


def _history():
    return [
        _sample(
            timestamp=NOW - timedelta(minutes=i * 5),
            ev_connected=False,
            ev_charging=False,
            ev_power_kw=0,
        )
        for i in range(290, 0, -1)
    ]


def _policy(**kw):
    return {
        "prioritise_savings_declared": True,
        "declared_extra_slot_tariff": "whole_home",
        "input_fresh": True,
        "observed_charge_mode": "Smart Charge",
        "observed_charger_status": "charging",
        **kw,
    }


def _primary():
    return primary_dispatch_observation(
        SimpleNamespace(
            state="on",
            last_reported=NOW - timedelta(seconds=2),
            attributes={
                "plannedDispatches": [
                    {
                        "startDtUtc": (NOW - timedelta(minutes=5)).isoformat(),
                        "endDtUtc": (NOW + timedelta(minutes=55)).isoformat(),
                        "meta": {"source": "smart-charge", "location": "AT_HOME"},
                    }
                ]
            },
        ),
        NOW,
    )


def _plan():
    return {
        "recent_observation": True,
        "last_success_age_seconds": 10,
        "last_plan": {
            "status": "plan_observed",
            "invalid_count": 0,
            "overlap_count": 0,
            "naive_timestamps_assumed_local": 0,
            "truncated": False,
            "slots": [
                {
                    "start": (NOW - timedelta(minutes=5)).isoformat(),
                    "end": (NOW + timedelta(minutes=12)).isoformat(),
                    "power_kw": 3.5,
                }
            ],
        },
    }


def _resolve(**kw):
    args = dict(primary=_primary(), plan=_plan(), policy=_policy(), history=_history())
    args.update(kw)
    return resolve_whole_home_extra(_sample(), **args)


def test_primary_and_fallback_share_overnight_route_with_hard_expiry():
    primary = _resolve()
    assert primary.off_peak is True
    assert primary.cheap_period_confirmed
    assert primary.current_import_rate == 6.6
    assert primary.offpeak_end == NOW.replace(minute=30)
    assert primary.intelligent_slot_evidence["whole_home_extra_source"] == (
        "octopus_intelligent_tariff"
    )
    fallback = _resolve(primary={"state": None})
    assert fallback.off_peak is True
    assert fallback.offpeak_end == NOW + timedelta(minutes=12)
    assert fallback.intelligent_slot_evidence["whole_home_extra_source"] == (
        "kems_ohme_plan_fallback"
    )


def test_primary_off_and_unverified_signals_never_activate_extra_charge():
    for changes in (
        {"primary": {"state": False}},
        {"primary": {"state": True}},
        {"primary": {"state": None}, "plan": {}},
        {"policy": _policy(observed_charge_mode="Max Charge")},
        {"policy": _policy(input_fresh=False)},
        {"policy": _policy(prioritise_savings_declared=False)},
        {"primary": {"state": None}, "history": []},
    ):
        result = _resolve(**changes)
        assert result.off_peak is False
        assert result.current_import_rate == 35.8828
        assert not result.cheap_period_confirmed


def test_allowance_reserves_unknown_and_current_slots():
    result = sampled_allowance(_history(), _sample())
    assert result["within_sampled_allowance"]
    assert not result["supplier_allowance_verified"]
    assert not sampled_allowance([], _sample())["within_sampled_allowance"]
    active = [_sample(timestamp=row.timestamp) for row in _history()]
    assert not sampled_allowance(active, _sample())["within_sampled_allowance"]


def test_primary_stale_or_at_exact_end_is_not_positive_authority():
    state = SimpleNamespace(
        state="on",
        last_reported=NOW - timedelta(minutes=7),
        attributes={},
    )
    assert primary_dispatch_observation(state, NOW)["state"] is None
    state.last_reported = NOW
    state.attributes = {
        "plannedDispatches": [
            {
                "startDtUtc": (NOW - timedelta(minutes=30)).isoformat(),
                "endDtUtc": NOW.isoformat(),
                "meta": {"source": "smart-charge"},
            }
        ]
    }
    assert primary_dispatch_observation(state, NOW)["end"] is None


def test_registry_primary_is_observable_without_an_active_ev():
    entity = SimpleNamespace(
        entity_id="binary_sensor.intelligent_slot",
        platform="octopus_intelligent",
        domain="binary_sensor",
        unique_id="octopus_intelligent_slot",
    )
    registry = SimpleNamespace(entities={"primary": entity})
    states = {
        entity.entity_id: SimpleNamespace(
            state="off",
            last_reported=NOW,
            attributes={},
        )
    }
    result = registered_primary_dispatch(registry, states, NOW)
    assert result["state"] is False
    assert result["reason"] == "primary_off"
    assert registered_primary_dispatch(registry, {}, NOW)["state"] is None
    registry.entities["duplicate"] = entity
    assert registered_primary_dispatch(registry, states, NOW)["reason"] == (
        "ambiguous_primary_sources"
    )


def test_extra_whole_home_charge_requires_explicit_whole_home_declaration():
    for primary in (_primary(), {"state": None}):
        for treatment in (None, "unconfirmed", "ev_only"):
            result = _resolve(
                primary=primary, policy=_policy(declared_extra_slot_tariff=treatment)
            )
            assert result.off_peak is False
            assert not result.cheap_period_confirmed
            assert result.intelligent_slot_confirmation == (
                "whole_home_tariff_declaration_required"
            )
            assert result.current_import_rate == 35.8828


def test_pending_ev_requires_supplier_dispatch_not_ohme_plan():
    snapshot = _sample(ev_charging=False, ev_power_kw=0)
    args = dict(
        primary=_primary(),
        plan=_plan(),
        policy=_policy(observed_charger_status="plugged_in"),
        history=_history(),
    )
    result = resolve_whole_home_extra(snapshot, **args)
    assert result.cheap_period_confirmed
    assert result.offpeak_end == NOW.replace(minute=30)
    assert result.intelligent_slot_evidence["whole_home_extra_prestart"]
    for changes in (
        {"primary": {"state": None}},
        {"primary": {"state": False}},
        {"primary": {"state": True, "reason": "primary_non_smart_dispatch"}},
    ):
        assert not resolve_whole_home_extra(
            snapshot, **{**args, **changes}
        ).cheap_period_confirmed


def test_missing_dispatch_details_require_same_entry_smart_dispatch_sensor():
    common = dict(
        platform="octopus_intelligent",
        domain="binary_sensor",
        config_entry_id="same",
    )
    primary = SimpleNamespace(
        **common, unique_id="octopus_intelligent_slot", entity_id="binary_sensor.a"
    )
    dispatch = SimpleNamespace(
        **common,
        unique_id="octopus_intelligent_planned_dispatch_slot",
        entity_id="binary_sensor.b",
    )
    registry = SimpleNamespace(entities={"a": primary, "b": dispatch})
    states = {
        entity.entity_id: SimpleNamespace(state="on", last_reported=NOW, attributes={})
        for entity in (primary, dispatch)
    }
    evidence = registered_primary_dispatch(registry, states, NOW)
    assert evidence["planned_dispatch_on"]
    result = _resolve(primary=evidence, plan={}, history=[])
    assert result.cheap_period_confirmed
    assert result.current_import_rate == 6.6
    assert result.offpeak_end == NOW + timedelta(minutes=6)
    assert result.intelligent_slot_evidence["sampled_allowance_reporting_only"]
    assert result.intelligent_slot_evidence["whole_home_extra_source"] == (
        "octopus_intelligent_planned_dispatch_sensor"
    )
    assert not result.intelligent_slot_evidence["sampled_smart_charge_allowance"][
        "within_sampled_allowance"
    ]
    # A missing plan at startup cannot veto a fresh registered smart dispatch.
    assert resolve_whole_home_extra(
        _sample(ev_charging=False, ev_power_kw=0),
        primary=evidence,
        plan={},
        policy=_policy(observed_charger_status="plugged_in"),
        history=[],
    ).cheap_period_confirmed
    states[dispatch.entity_id].state = "off"
    assert not _resolve(
        primary=registered_primary_dispatch(registry, states, NOW)
    ).cheap_period_confirmed
    states[dispatch.entity_id].state = "on"
    states[primary.entity_id].state = "off"
    assert not _resolve(
        primary=registered_primary_dispatch(registry, states, NOW)
    ).cheap_period_confirmed
    states[primary.entity_id].state = "on"
    states[dispatch.entity_id].last_reported = NOW - timedelta(minutes=7)
    assert not _resolve(
        primary=registered_primary_dispatch(registry, states, NOW)
    ).cheap_period_confirmed
    dispatch.config_entry_id = "other"
    states[dispatch.entity_id].last_reported = NOW
    assert not _resolve(
        primary=registered_primary_dispatch(registry, states, NOW)
    ).cheap_period_confirmed

    dispatch.config_entry_id = "same"
    states[primary.entity_id].attributes = {"plannedDispatches": "invalid"}
    assert not _resolve(
        primary=registered_primary_dispatch(registry, states, NOW)
    ).cheap_period_confirmed


def test_prestart_reservation_counts_as_used_allowance():
    history = _history()
    for row in history:
        row.intelligent_slot_evidence["whole_home_extra_prestart"] = True
    assert not sampled_allowance(history, _sample())["within_sampled_allowance"]


def test_explicit_dispatch_uses_shared_cheap_route_when_sampled_cap_exhausted():
    history = _history()
    # One reserved sample in each of twelve preceding half-hours.
    for row in history:
        if any(row.timestamp == NOW - timedelta(minutes=30 * i) for i in range(1, 13)):
            row.intelligent_slot_evidence["whole_home_extra_prestart"] = True
    result = _resolve(history=history)
    evidence = result.intelligent_slot_evidence
    allowance = evidence["sampled_smart_charge_allowance"]
    assert allowance["used_or_uncertain_half_hours_including_current"] == 13
    assert not allowance["within_sampled_allowance"]
    assert not allowance["supplier_allowance_verified"]
    assert evidence["sampled_allowance_reporting_only"]
    assert result.cheap_period_confirmed
    assert result.current_import_rate == 6.6
    assert result.offpeak_end == NOW.replace(minute=30)
    assert result.intelligent_slot_confirmation == "qualified_primary_whole_home_cheap"
    for primary in (
        {"state": None},
        {"state": False},
        {"state": True, "reason": "primary_non_smart_dispatch"},
        {**_primary(), "end": NOW.isoformat()},
        {
            "state": True,
            "reason": "primary_dispatch_details_missing",
            "planned_dispatch_on": True,
        },
    ):
        assert not _resolve(primary=primary, history=history).cheap_period_confirmed
    assert _resolve(history=[]).cheap_period_confirmed


def test_primary_prestart_needs_neither_plan_nor_local_allowance():
    snapshot = _sample(ev_charging=False, ev_power_kw=0)
    args = dict(
        primary=_primary(),
        plan=_plan(),
        policy=_policy(observed_charger_status="plugged_in"),
        history=[],
    )
    result = resolve_whole_home_extra(snapshot, **args)
    assert result.cheap_period_confirmed
    assert result.intelligent_slot_evidence["sampled_allowance_reporting_only"]
    assert result.offpeak_end == NOW.replace(minute=30)
    assert resolve_whole_home_extra(
        snapshot, **{**args, "plan": {}}
    ).cheap_period_confirmed


def test_live_dedicated_dispatch_uses_freshness_bounded_lease():
    primary = {
        "state": True,
        "reason": "primary_dispatch_details_missing",
        "age_seconds": 77.127096,
        "registered_entity_id": "binary_sensor.intelligent_slot",
        "planned_dispatch_on": True,
        "planned_dispatch_age_seconds": 77.123863,
        "planned_dispatch_entity_id": "binary_sensor.planned_dispatch",
    }
    result = resolve_whole_home_extra(
        _sample(ev_power_kw=7.393),
        primary=primary,
        plan={},
        policy=_policy(),
        history=[],
    )
    assert result.cheap_period_confirmed
    assert result.offpeak_end == NOW + timedelta(seconds=360 - 77.127096)
    assert result.tariff_source_age_seconds["off_peak"] == 77.127096
    assert result.intelligent_slot_evidence["sampled_allowance_reporting_only"]
    for changes in (
        {"planned_dispatch_age_seconds": 360},
        {"age_seconds": 361},
        {"planned_dispatch_entity_id": None},
        {"reason": "primary_non_home_dispatch"},
        {"reason": "primary_no_active_dispatch"},
    ):
        assert not _resolve(
            primary={**primary, **changes}, plan={}, history=[]
        ).cheap_period_confirmed
    for policy in (
        _policy(input_fresh=False),
        _policy(declared_extra_slot_tariff="ev_only"),
        _policy(observed_charge_mode="Max Charge"),
    ):
        assert not _resolve(
            primary=primary, policy=policy, plan={}, history=[]
        ).cheap_period_confirmed


def test_refresh_watch_uses_same_unambiguous_registry_authority():
    common = dict(
        platform="octopus_intelligent",
        domain="binary_sensor",
        config_entry_id="same",
    )
    primary = SimpleNamespace(
        **common, unique_id="octopus_intelligent_slot", entity_id="binary_sensor.a"
    )
    dispatch = SimpleNamespace(
        **common,
        unique_id="octopus_intelligent_planned_dispatch_slot",
        entity_id="binary_sensor.b",
    )
    registry = SimpleNamespace(entities={"a": primary, "b": dispatch})
    assert registered_dispatch_refresh_entities(registry) == (
        "binary_sensor.a",
        "binary_sensor.b",
    )
    dispatch.config_entry_id = "other"
    assert registered_dispatch_refresh_entities(registry) == ("binary_sensor.a",)
    registry.entities["duplicate"] = primary
    assert registered_dispatch_refresh_entities(registry) == ()


def test_supplier_confirmed_start_status_precedes_power_without_extending_slot():
    snapshot = _sample(ev_charging=True, ev_power_kw=0.0, ev_power_age_seconds=30.4)
    args = dict(primary=_primary(), plan=_plan(), policy=_policy(), history=[])
    result = resolve_whole_home_extra(snapshot, **args)
    assert result.cheap_period_confirmed
    assert result.offpeak_end == NOW.replace(minute=30)
    assert result.intelligent_slot_evidence["whole_home_extra_start_transition"]
    assert result.intelligent_slot_evidence["whole_home_extra_prestart"]
    assert not result.intelligent_slot_evidence["whole_home_extra_ev_measured"]
    assert result.ev_power_kw == 0.0
    for primary in (
        {"state": False},
        {"state": None},
        {"state": True, "reason": "primary_dispatch_details_missing"},
        {**_primary(), "end": NOW},
    ):
        assert not resolve_whole_home_extra(
            snapshot, **{**args, "primary": primary}
        ).cheap_period_confirmed
    for changes in (
        {"ev_power_age_seconds": 91},
        {"stale_fields": ("ev_status",)},
        {"ev_connected": False},
        {"saving_session_active": True},
    ):
        assert not resolve_whole_home_extra(
            _sample(ev_power_kw=0, **changes), **args
        ).cheap_period_confirmed
