"""Safe Octopus Weekend Happy Hour recommendation and automatic joining.

Alpha9.40 extends the existing joined-event Happy Hour planner with a separate
booking authority.  Available Octopus slots are scored the night before using
published Agile rates and a conservative battery counterfactual.  Recommendation
runs in every KEMS simulation/control mode, while the external Octopus join
service is hard-gated behind Control mode, commissioning, master control and an
explicit opt-in switch that defaults off.

The existing Happy Hour runtime remains the dispatch authority after a booking:
it creates economically useful battery headroom, blocks deliberate export during
the reward hour and enforces the independent 16 kWh-per-reward-hour ledgers.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from itertools import combinations
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_NAMESPACE
from .happy_hour import CHRISTMAS_2026, christmas_reward_hour
from .product_types import (
    EXPORT_TARIFF_TYPE_AGILE,
    EXPORT_TARIFF_TYPE_FIXED,
    EXPORT_TARIFF_TYPE_NONE,
    export_tariff_type_from_options,
)

LOGGER = logging.getLogger(__name__)

CONF_HAPPY_HOUR_AUTO_JOIN_ENABLED = "happy_hour_auto_join_enabled"
HAPPY_HOUR_AUTO_JOIN_STORAGE_VERSION = 1
HAPPY_HOUR_PRICE_COVERAGE_REQUIRED = 0.90
HAPPY_HOUR_JOIN_RETRY_COOLDOWN = timedelta(minutes=30)
HAPPY_HOUR_REWARD_CAP_KWH_PER_HOUR = 16.0
HAPPY_HOUR_MAX_REWARDS_PER_EVENT_DAY = 2
HAPPY_HOUR_COORDINATOR_SESSIONS_PER_REWARD = 2
_LONDON = ZoneInfo("Europe/London")


def _reward_limit(day: date) -> int:
    if day == CHRISTMAS_2026:
        return 4
    return HAPPY_HOUR_MAX_REWARDS_PER_EVENT_DAY if day.weekday() >= 5 else 0


def _eligible_event(raw: Any, start: datetime, end: datetime) -> bool:
    day = start.astimezone(_LONDON).date()
    if day != CHRISTMAS_2026:
        return bool(_reward_limit(day))
    kind = _field(raw, "event_type") or _field(raw, "eventType") or _field(raw, "type")
    return christmas_reward_hour(start, end, kind)


_POWER_UP_SUFFIX = "_octoplus_power_up_events"
_WEEKEND_HAPPY_HOURS_SUFFIX = "_octoplus_weekend_happy_hours"
_WEEKEND_TOKEN_SUFFIX = "_octoplus_weekend_happy_hour_tokens"
_RATE_SUFFIXES = ("_current_day_rates", "_next_day_rates")
_MODEL = "alpha9.40_conservative_counterfactual_v1"
_CONTROLLERS: dict[tuple[int, str], HappyHourAutoJoinController] = {}


@dataclass(frozen=True, slots=True)
class HappyHourCandidate:
    """One joinable Octopus Weekend Happy Hour window."""

    code: str
    start: datetime
    end: datetime
    availability: str
    source: str
    source_entity: str | None = None
    token_cost: int | None = None

    @property
    def duration_hours(self) -> float:
        return max((self.end - self.start).total_seconds() / 3600.0, 0.0)


@dataclass(frozen=True, slots=True)
class RateSlot:
    """One published half-hour electricity rate."""

    start: datetime
    end: datetime
    value_pence: float


@dataclass(frozen=True, slots=True)
class CandidateScore:
    """Transparent economic estimate for one Happy Hour candidate."""

    candidate: HappyHourCandidate
    net_benefit_pence: float
    event_import_rate_pence: float
    event_export_rate_pence: float
    future_import_value_pence: float
    pre_event_export_rate_pence: float
    expected_house_free_import_kwh: float
    expected_battery_free_import_kwh: float
    expected_battery_delivered_kwh: float
    planned_pre_event_export_kwh: float
    expected_solar_opportunity_kwh: float
    free_house_value_pence: float
    free_battery_value_pence: float
    pre_event_export_value_pence: float
    solar_opportunity_cost_pence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_code": self.candidate.code,
            "start": self.candidate.start.isoformat(),
            "end": self.candidate.end.isoformat(),
            "availability": self.candidate.availability,
            "source": self.candidate.source,
            "net_benefit_pence": round(self.net_benefit_pence, 2),
            "token_cost": self.candidate.token_cost,
            "benefit_pence_per_token": (
                round(self.net_benefit_pence / self.candidate.token_cost, 2)
                if self.candidate.token_cost
                else None
            ),
            "event_import_rate_pence": round(self.event_import_rate_pence, 4),
            "event_export_rate_pence": round(self.event_export_rate_pence, 4),
            "future_import_value_pence": round(self.future_import_value_pence, 4),
            "pre_event_export_rate_pence": round(self.pre_event_export_rate_pence, 4),
            "expected_house_free_import_kwh": round(
                self.expected_house_free_import_kwh, 3
            ),
            "expected_battery_free_import_kwh": round(
                self.expected_battery_free_import_kwh, 3
            ),
            "expected_battery_delivered_kwh": round(
                self.expected_battery_delivered_kwh, 3
            ),
            "planned_pre_event_export_kwh": round(self.planned_pre_event_export_kwh, 3),
            "expected_solar_opportunity_kwh": round(
                self.expected_solar_opportunity_kwh, 3
            ),
            "free_house_value_pence": round(self.free_house_value_pence, 2),
            "free_battery_value_pence": round(self.free_battery_value_pence, 2),
            "pre_event_export_value_pence": round(self.pre_event_export_value_pence, 2),
            "solar_opportunity_cost_pence": round(self.solar_opportunity_cost_pence, 2),
            "model": _MODEL,
        }


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        output = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return output if math.isfinite(output) else None


def _dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _token_count(value: Any, *, positive: bool = False) -> int | None:
    """Do not coerce fractional, boolean, negative or missing token values."""
    number = _number(value)
    if number is None or not number.is_integer() or number < int(positive):
        return None
    return int(number)


def _normalise_candidate(
    raw: Any, *, source: str, source_entity: str | None = None
) -> HappyHourCandidate | None:
    code = str(_field(raw, "code", "") or "").strip()
    start = _dt(_field(raw, "start"))
    end = _dt(_field(raw, "end"))
    availability = str(_field(raw, "availability", "available") or "available")
    if not code or start is None or end is None or end <= start:
        return None
    duration = (end - start).total_seconds() / 60.0
    if not 55.0 <= duration <= 125.0:
        return None
    if not _eligible_event(raw, start, end):
        return None
    if availability.strip().lower() == "full":
        return None
    return HappyHourCandidate(
        code=code,
        start=start,
        end=end,
        availability=availability,
        source=source,
        source_entity=source_entity,
        token_cost=_token_count(_field(raw, "token_cost"), positive=True),
    )


def _state_attributes(state: Any) -> Mapping[str, Any]:
    attributes = getattr(state, "attributes", None)
    return attributes if isinstance(attributes, Mapping) else {}


def _public_power_up_sources(hass: Any) -> list[Any]:
    states = getattr(getattr(hass, "states", None), "async_all", None)
    if not callable(states):
        return []
    try:
        all_states = list(states())
    except (TypeError, RuntimeError):
        return []
    return [
        state
        for state in all_states
        if str(getattr(state, "entity_id", ""))
        .lower()
        .startswith("event.octopus_energy_")
        and str(getattr(state, "entity_id", "")).lower().endswith(_POWER_UP_SUFFIX)
    ]


def _normalise_coordinator_happy_hour_count(value: Any) -> int | None:
    """Convert Octopus coordinator progress units into earned one-hour rewards.

    Octopus Energy 19.1 exposes ``weekend_happy_hours`` on the coordinator in
    Power Down-success units, while its public Weekend Happy Hours sensor divides
    that value by two. Mirror the integration's public entity semantics so KEMS
    never displays or plans against double the customer's banked reward balance.
    """
    raw = _number(value)
    if raw is None:
        return None
    return max(int(raw / HAPPY_HOUR_COORDINATOR_SESSIONS_PER_REWARD), 0)


def _event_day_redeemable_reward_hours(balance: int | None) -> int | None:
    """Return the reward hours KEMS may consume on one Weekend Happy Hour day."""
    if balance is None:
        return None
    return min(max(int(balance), 0), HAPPY_HOUR_MAX_REWARDS_PER_EVENT_DAY)


def _reward_hours_for_candidate(candidate: HappyHourCandidate) -> int:
    """Canonicalise one Octopus reward choice to one or two one-hour rewards."""
    reward_hours = 2 if candidate.duration_hours >= 1.5 else 1
    return min(reward_hours, HAPPY_HOUR_MAX_REWARDS_PER_EVENT_DAY)


def _octopus_token_evidence(
    hass: Any, source_entity: str | None
) -> tuple[int | None, str, int | None]:
    """Resolve one account's explicit tokens, never its estimated hours.

    Prefer public 19.4 entities; compare a matching coordinator when present.
    An unavailable or conflicting modern source must not silently fall back
    to the deprecated hours count or an unrelated account's balance.
    """
    if not source_entity:
        # Preserve read-only legacy coordinator discovery without inventing a
        # join-service target; ambiguous public event entities still veto.
        if _public_power_up_sources(hass):
            return None, "ambiguous_power_up_account", None
        domain = getattr(hass, "data", {}).get("octopus_energy", {})
        accounts = (
            [
                str(key)
                for key, value in domain.items()
                if isinstance(value, Mapping) and "POWER_UP_DOWN_COORDINATOR" in value
            ]
            if isinstance(domain, Mapping)
            else []
        )
        if len(accounts) != 1:
            return None, "ambiguous_power_up_account", None
        source_entity = (
            "event.octopus_energy_"
            + accounts[0].lower().replace("-", "_")
            + _POWER_UP_SUFFIX
        )
    if not source_entity.endswith(_POWER_UP_SUFFIX):
        return None, "ambiguous_power_up_account", None
    prefix = source_entity.removeprefix("event.").removesuffix(_POWER_UP_SUFFIX)
    account = prefix.removeprefix("octopus_energy_").lower().replace("_", "")
    states = getattr(getattr(hass, "states", None), "async_all", None)
    try:
        matches = list(states()) if callable(states) else []
    except (TypeError, RuntimeError):
        matches = []
    public = [
        item
        for item in matches
        if getattr(item, "entity_id", "") == f"sensor.{prefix}{_WEEKEND_TOKEN_SUFFIX}"
    ]
    legacy = [
        item
        for item in matches
        if getattr(item, "entity_id", "")
        == f"sensor.{prefix}{_WEEKEND_HAPPY_HOURS_SUFFIX}"
    ]
    domain = getattr(hass, "data", {}).get("octopus_energy", {})
    data = None
    if isinstance(domain, Mapping):
        # Preserve the existing single-provider-account booking boundary.
        provider_accounts = [
            value
            for value in domain.values()
            if isinstance(value, Mapping) and "POWER_UP_DOWN_COORDINATOR" in value
        ]
        if len(provider_accounts) > 1:
            return None, "ambiguous_coordinator_account", None
        accounts = [
            value
            for key, value in domain.items()
            if str(key).lower().replace("-", "").replace("_", "") == account
            and isinstance(value, Mapping)
        ]
        if len(accounts) > 1:
            return None, "ambiguous_coordinator_account", None
        if provider_accounts and not accounts:
            return None, "coordinator_account_mismatch", None
        if accounts:
            coordinator = accounts[0].get("POWER_UP_DOWN_COORDINATOR")
            data = getattr(coordinator, "data", None)
    modern = _token_count(getattr(data, "token_balance", None))
    old = _token_count(getattr(data, "weekend_happy_hours", None))
    raw = modern if hasattr(data, "token_balance") else old
    if getattr(data, "last_error", None) is not None:
        return None, "provider_coordinator_error", raw
    if len(public) > 1 or len(legacy) > 1:
        return None, "ambiguous_token_entities", raw
    if public:
        balance = _token_count(getattr(public[0], "state", None))
        basis = "public_token_sensor"
    elif legacy and "token_balance" in _state_attributes(legacy[0]):
        balance = _token_count(_state_attributes(legacy[0])["token_balance"])
        basis = "deprecated_sensor_token_attribute"
    elif hasattr(data, "token_balance"):
        balance, basis = modern, "coordinator_token_balance"
    else:
        balance, basis = old, "legacy_coordinator_raw_tokens"
    if balance is None:
        return None, "token_balance_unavailable", raw
    if hasattr(data, "token_balance") and modern is None:
        return None, "token_balance_unavailable", raw
    if raw is not None and balance != raw:
        return None, "token_balance_conflict", raw
    if public and legacy and "token_balance" in _state_attributes(legacy[0]):
        legacy_balance = _token_count(_state_attributes(legacy[0])["token_balance"])
        if legacy_balance is not None and balance != legacy_balance:
            return None, "token_balance_conflict", raw
    return balance, basis, raw


def _octopus_weekend_token_balance(hass: Any) -> int | None:
    sources = _public_power_up_sources(hass)
    entity = getattr(sources[0], "entity_id", None) if len(sources) == 1 else None
    return _octopus_token_evidence(hass, entity)[0]


def _weekend_start(day: date) -> date:
    """Identify the Saturday of an Octopus weekend in local time."""
    if day == CHRISTMAS_2026:
        return day
    return day - timedelta(days=(day.weekday() - 5) % 7)


def _weekend_happy_hour_count(hass: Any) -> int | None:
    states = getattr(getattr(hass, "states", None), "async_all", None)
    if callable(states):
        try:
            matches = [
                state
                for state in states()
                if str(getattr(state, "entity_id", ""))
                .lower()
                .startswith("sensor.octopus_energy_")
                and str(getattr(state, "entity_id", ""))
                .lower()
                .endswith(_WEEKEND_HAPPY_HOURS_SUFFIX)
            ]
        except (TypeError, RuntimeError):
            matches = []
        if len(matches) == 1:
            value = _number(getattr(matches[0], "state", None))
            if value is not None:
                return max(int(value), 0)

    domain_data = getattr(hass, "data", {}).get("octopus_energy", {})
    if not isinstance(domain_data, Mapping):
        return None
    counts: list[int] = []
    for account_data in domain_data.values():
        if not isinstance(account_data, Mapping):
            continue
        coordinator = account_data.get("POWER_UP_DOWN_COORDINATOR")
        data = getattr(coordinator, "data", None)
        value = _normalise_coordinator_happy_hour_count(
            getattr(data, "weekend_happy_hours", None)
        )
        if value is not None:
            counts.append(value)
    return counts[0] if len(counts) == 1 else None


def discover_available_happy_hours(
    hass: Any, *, now: datetime
) -> tuple[list[HappyHourCandidate], dict[str, Any]]:
    """Discover available HH choices without mutating Octopus state."""
    now_utc = now.astimezone(UTC)
    public_sources = _public_power_up_sources(hass)
    source_entity = (
        str(getattr(public_sources[0], "entity_id", ""))
        if len(public_sources) == 1
        else None
    )
    raw: list[Any] = []
    source = "unavailable"
    if len(public_sources) == 1:
        attrs = _state_attributes(public_sources[0])
        values = attrs.get("available_events")
        if isinstance(values, list):
            raw = list(values)
            source = "public_event_entity"

    token_balance, token_basis, coordinator_raw_count = _octopus_token_evidence(
        hass, source_entity
    )
    if source != "public_event_entity":
        domain_data = getattr(hass, "data", {}).get("octopus_energy", {})
        coordinator_matches = []
        if isinstance(domain_data, Mapping):
            for account_id, account_data in domain_data.items():
                if not isinstance(account_data, Mapping):
                    continue
                coordinator = account_data.get("POWER_UP_DOWN_COORDINATOR")
                data = getattr(coordinator, "data", None)
                values = getattr(data, "available_power_up_events", None)
                if isinstance(values, list):
                    coordinator_matches.append((str(account_id), data, values))
        if len(coordinator_matches) == 1:
            _, data, values = coordinator_matches[0]
            raw = list(values)
            source = "octopus_coordinator"

    legacy_hour_estimate = _weekend_happy_hour_count(hass)

    candidates: list[HappyHourCandidate] = []
    for item in raw:
        candidate = _normalise_candidate(
            item,
            source=source,
            source_entity=source_entity,
        )
        if candidate is not None and candidate.start > now_utc:
            candidates.append(candidate)
    candidates.sort(key=lambda item: item.start)

    # The Power Up feed can contain TURN_UP as well as WEEKEND_HAPPY_HOUR
    # events. The booking service must ultimately verify each event and its
    # variable token price; a weekend date alone is not entitlement evidence.
    return candidates, {
        "source": source,
        "source_entity": source_entity,
        "public_source_count": len(public_sources),
        "weekend_happy_hours_tokens": token_balance,
        "token_cost_required": True,
        "token_balance_source": token_basis,
        "weekend_happy_hours_raw_coordinator": coordinator_raw_count,
        "weekend_happy_hours_available": None,
        "weekend_happy_hours_legacy_estimate": legacy_hour_estimate,
        "weekend_happy_hours_event_day_limit": (
            4
            if now_utc.astimezone(_LONDON).date() + timedelta(days=1) == CHRISTMAS_2026
            else HAPPY_HOUR_MAX_REWARDS_PER_EVENT_DAY
        ),
        "weekend_happy_hours_redeemable_event_day": None,
        "weekend_happy_hours_token_cost_per_hour": None,
        "weekend_happy_hours_balance_basis": (
            "octopus_token_balance_variable_token_cost"
            if token_balance is not None
            else "no_authoritative_octopus_token_balance"
        ),
        "weekend_happy_hours_booking_eligibility": (
            "explicit_token_budget_and_supplier_join"
        ),
        "service_target_available": bool(source_entity),
    }


def verified_octopus_joined_bookings(
    hass: Any, *, now: datetime, historical_since: date | None = None
) -> list[dict[str, Any]]:
    """Confirm code-less reward hours from the Octopus *joined* event feed.

    Available events are never booking evidence.  Require one unambiguous
    public Octopus account, independently joined, one-hour weekend events.
    Normal calls keep the seven-day live authority window and never persist
    external observations. The optional commissioned-period query is strictly
    for the separate read-only ROI evidence store, never live dispatch.
    """
    sources = _public_power_up_sources(hass)
    if len(sources) != 1:
        return []
    joined = _state_attributes(sources[0]).get("events")
    if not isinstance(joined, list):
        return []
    confirmed: dict[tuple[datetime, datetime], dict[str, Any]] = {}
    for raw in joined:
        if not isinstance(raw, Mapping) or _field(raw, "code"):
            continue
        start, end = _dt(_field(raw, "start")), _dt(_field(raw, "end"))
        if start is None or end is None:
            continue
        if not 55 <= (end - start).total_seconds() / 60 <= 65:
            continue
        if not _eligible_event(raw, start, end):
            continue
        if historical_since is None:
            if end < now - timedelta(days=7) or start > now + timedelta(days=7):
                continue
        elif start.astimezone(_LONDON).date() < historical_since or end > now:
            continue
        identity = str(_field(raw, "id") or "").strip()
        confirmed[(start, end)] = {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "event_id": identity or None,
            "booking_source": "octopus_joined_events",
            "source_entity": str(sources[0].entity_id),
        }
    return [confirmed[key] for key in sorted(confirmed)]


def _booking_identity(item: Mapping[str, Any]) -> str:
    """Distinguish a confirmed joined window without inventing a service code."""
    code = str(item.get("event_code") or "").strip()
    if code:
        return code
    if item.get("booking_source") != "octopus_joined_events":
        return ""
    start, end = _dt(item.get("start")), _dt(item.get("end"))
    if start is None or end is None:
        return ""
    event_id = str(item.get("event_id") or "").strip()
    return "octopus-joined:" + (event_id or f"{start.isoformat()}:{end.isoformat()}")


def published_agile_export_rates(
    coordinator: Any, *, target_day: date
) -> list[RateSlot]:
    """Reuse real Octopus-fetched Agile prices when export event entities lack rates.

    This read-only fallback never guesses unavailable slots or prices.
    """
    state = getattr(coordinator, "agile_smart_export_state", None)
    if not isinstance(state, Mapping) or not state.get("tariff_code"):
        return []
    generated = _dt(state.get("generated_at"))
    now = datetime.now(UTC)
    if generated is None or not timedelta(0) <= now - generated <= timedelta(
        minutes=30
    ):
        return []
    slots = state.get("tomorrow_slots")
    if not isinstance(slots, list):
        return []
    result: list[RateSlot] = []
    for raw in slots:
        if not isinstance(raw, Mapping):
            continue
        start, end = _dt(raw.get("valid_from")), _dt(raw.get("valid_to"))
        price = _number(raw.get("rate_pence"))
        if start is None or end is None or end <= start or price is None:
            continue
        if start.astimezone(_LONDON).date() != target_day:
            continue
        if (end - start) != timedelta(minutes=30):
            continue
        result.append(RateSlot(start=start, end=end, value_pence=price))
    return _dedupe_rates(result)


def _normalise_rate(raw: Any) -> RateSlot | None:
    start = _dt(_field(raw, "start"))
    end = _dt(_field(raw, "end"))
    value = _number(_field(raw, "value_inc_vat"))
    if start is None or end is None or end <= start or value is None:
        return None
    return RateSlot(start=start, end=end, value_pence=value)


def discover_octopus_rates(hass: Any) -> tuple[list[RateSlot], list[RateSlot]]:
    """Read current/next-day import and export rates from public Octopus events."""
    states = getattr(getattr(hass, "states", None), "async_all", None)
    if not callable(states):
        return [], []
    try:
        all_states = list(states())
    except (TypeError, RuntimeError):
        return [], []
    imports: list[RateSlot] = []
    exports: list[RateSlot] = []
    for state in all_states:
        entity_id = str(getattr(state, "entity_id", "")).lower()
        if not entity_id.startswith("event.octopus_energy_electricity_"):
            continue
        if not entity_id.endswith(_RATE_SUFFIXES):
            continue
        attrs = _state_attributes(state)
        raw_rates = attrs.get("rates")
        if not isinstance(raw_rates, list):
            continue
        target = exports if "_export_" in entity_id else imports
        for raw in raw_rates:
            rate = _normalise_rate(raw)
            if rate is not None:
                target.append(rate)
    return _dedupe_rates(imports), _dedupe_rates(exports)


def _dedupe_rates(rates: Iterable[RateSlot]) -> list[RateSlot]:
    values: dict[tuple[datetime, datetime], RateSlot] = {}
    for rate in rates:
        values[(rate.start, rate.end)] = rate
    return sorted(values.values(), key=lambda item: item.start)


def _overlap_hours(
    a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime
) -> float:
    return max(
        (min(a_end, b_end) - max(a_start, b_start)).total_seconds() / 3600.0,
        0.0,
    )


def weighted_rate(
    rates: Iterable[RateSlot], start: datetime, end: datetime
) -> float | None:
    numerator = 0.0
    hours = 0.0
    for rate in rates:
        overlap = _overlap_hours(rate.start, rate.end, start, end)
        if overlap <= 0:
            continue
        numerator += rate.value_pence * overlap
        hours += overlap
    return numerator / hours if hours > 1e-9 else None


def _top_quartile_rate(
    rates: Iterable[RateSlot], start: datetime, end: datetime
) -> float | None:
    weighted: list[tuple[float, float]] = []
    for rate in rates:
        overlap = _overlap_hours(rate.start, rate.end, start, end)
        if overlap > 0:
            weighted.append((rate.value_pence, overlap))
    if not weighted:
        return None
    weighted.sort(key=lambda item: item[0], reverse=True)
    total_hours = sum(hours for _, hours in weighted)
    target_hours = max(total_hours * 0.25, min(0.5, total_hours))
    used = 0.0
    value = 0.0
    for rate, hours in weighted:
        take = min(hours, max(target_hours - used, 0.0))
        value += rate * take
        used += take
        if used >= target_hours - 1e-9:
            break
    return value / used if used > 1e-9 else None


def day_rate_coverage(rates: Iterable[RateSlot], target_day: date) -> float:
    """Return fractional local-day coverage, correctly handling BST/DST days."""
    local_start = datetime.combine(target_day, datetime.min.time(), tzinfo=_LONDON)
    local_end = datetime.combine(
        target_day + timedelta(days=1), datetime.min.time(), tzinfo=_LONDON
    )
    start = local_start.astimezone(UTC)
    end = local_end.astimezone(UTC)
    expected = max((end - start).total_seconds() / 3600.0, 0.1)
    intervals: list[tuple[datetime, datetime]] = []
    for rate in rates:
        clipped_start = max(start, rate.start)
        clipped_end = min(end, rate.end)
        if clipped_end > clipped_start:
            intervals.append((clipped_start, clipped_end))
    if not intervals:
        return 0.0
    intervals.sort()
    merged: list[tuple[datetime, datetime]] = []
    for interval in intervals:
        if not merged or interval[0] > merged[-1][1]:
            merged.append(interval)
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], interval[1]))
    covered = sum((end_ - start_).total_seconds() for start_, end_ in merged) / 3600.0
    return min(max(covered / expected, 0.0), 1.0)


def _local_day_end(moment: datetime) -> datetime:
    local = moment.astimezone(_LONDON)
    return datetime.combine(
        local.date() + timedelta(days=1), datetime.min.time(), tzinfo=_LONDON
    ).astimezone(UTC)


def score_candidate(
    candidate: HappyHourCandidate,
    *,
    now: datetime,
    import_rates: list[RateSlot],
    export_rates: list[RateSlot],
    export_tariff_type: str,
    fixed_export_rate_pence: float,
    current_soc_percent: float,
    battery_capacity_kwh: float,
    battery_reserve_percent: float,
    max_charge_kw: float,
    max_discharge_kw: float,
    export_limit_kw: float,
    charge_efficiency: float,
    discharge_efficiency: float,
    expected_house_tomorrow_kwh: float | None,
    expected_solar_tomorrow_kwh: float | None,
) -> CandidateScore | None:
    """Estimate incremental whole-plan value of booking one reward window."""
    event_import = weighted_rate(import_rates, candidate.start, candidate.end)
    if event_import is None:
        return None
    day_end = _local_day_end(candidate.start)
    future_import = _top_quartile_rate(import_rates, candidate.end, day_end)
    if future_import is None:
        future_import = event_import

    paid_export = export_tariff_type != EXPORT_TARIFF_TYPE_NONE
    if export_tariff_type == EXPORT_TARIFF_TYPE_AGILE:
        event_export = weighted_rate(export_rates, candidate.start, candidate.end)
        pre_export_rate = _top_quartile_rate(export_rates, now, candidate.start)
        if event_export is None or pre_export_rate is None:
            return None
    elif export_tariff_type == EXPORT_TARIFF_TYPE_FIXED:
        event_export = max(fixed_export_rate_pence, 0.0)
        pre_export_rate = max(fixed_export_rate_pence, 0.0)
    else:
        event_export = 0.0
        pre_export_rate = 0.0

    duration = float(_reward_hours_for_candidate(candidate))
    cap = HAPPY_HOUR_REWARD_CAP_KWH_PER_HOUR * duration
    house_daily = max(expected_house_tomorrow_kwh or 0.0, 0.0)
    house_free = min(house_daily / 24.0 * duration, cap)
    solar_daily = max(expected_solar_tomorrow_kwh or 0.0, 0.0)
    solar_opportunity = min(
        solar_daily / 24.0 * duration, max(export_limit_kw, 0.0) * duration
    )

    capacity = max(battery_capacity_kwh, 0.1)
    soc = min(max(current_soc_percent, 0.0), 100.0)
    reserve = min(max(battery_reserve_percent, 0.0), 100.0)
    charge_eff = min(max(charge_efficiency, 0.01), 1.0)
    discharge_eff = min(max(discharge_efficiency, 0.01), 1.0)
    headroom_stored = capacity * (100.0 - soc) / 100.0
    exportable_stored = capacity * max(soc - reserve, 0.0) / 100.0
    battery_input_power_cap = max(max_charge_kw, 0.0) * duration
    reward_battery_cap = max(cap - house_free, 0.0)

    base_input_headroom = headroom_stored / charge_eff
    desired_extra_input = max(
        min(battery_input_power_cap, reward_battery_cap) - base_input_headroom, 0.0
    )
    desired_extra_stored = desired_extra_input * charge_eff
    desired_export_ac = desired_extra_stored * discharge_eff
    hours_to_event = max((candidate.start - now).total_seconds() / 3600.0, 0.0)
    pre_export = 0.0
    if paid_export:
        pre_export = min(
            desired_export_ac,
            exportable_stored * discharge_eff,
            max(max_discharge_kw, 0.0) * hours_to_event,
            max(export_limit_kw, 0.0) * hours_to_event,
        )

    total_headroom_stored = headroom_stored + pre_export / discharge_eff
    battery_free_input = min(
        battery_input_power_cap,
        reward_battery_cap,
        total_headroom_stored / charge_eff,
    )
    delivered_later = battery_free_input * charge_eff * discharge_eff

    free_house_value = house_free * max(event_import, 0.0)
    free_battery_value = delivered_later * max(future_import, 0.0)
    pre_export_value = pre_export * max(pre_export_rate, 0.0)
    solar_opportunity_cost = solar_opportunity * max(event_export, 0.0)
    net = (
        free_house_value
        + free_battery_value
        + pre_export_value
        - solar_opportunity_cost
    )
    return CandidateScore(
        candidate=candidate,
        net_benefit_pence=net,
        event_import_rate_pence=event_import,
        event_export_rate_pence=event_export,
        future_import_value_pence=future_import,
        pre_event_export_rate_pence=pre_export_rate,
        expected_house_free_import_kwh=house_free,
        expected_battery_free_import_kwh=battery_free_input,
        expected_battery_delivered_kwh=delivered_later,
        planned_pre_event_export_kwh=pre_export,
        expected_solar_opportunity_kwh=solar_opportunity,
        free_house_value_pence=free_house_value,
        free_battery_value_pence=free_battery_value,
        pre_event_export_value_pence=pre_export_value,
        solar_opportunity_cost_pence=solar_opportunity_cost,
    )


def choose_best_candidate(scores: Iterable[CandidateScore]) -> CandidateScore | None:
    """Choose maximum net value, then lower event export cost, then earlier slot."""
    values = list(scores)
    if not values:
        return None
    return sorted(
        values,
        key=lambda item: (
            -item.net_benefit_pence,
            item.event_export_rate_pence,
            item.candidate.start,
        ),
    )[0]


def auto_join_control_gate(
    *,
    operating_mode: str,
    auto_join_enabled: bool,
    control_enabled: bool,
    commissioned: bool,
    emergency_stop: bool,
    battery_installed: bool,
) -> tuple[bool, tuple[str, ...]]:
    """Return explicit external-booking authority and all blocking reasons."""
    reasons: list[str] = []
    if str(operating_mode) != "control":
        reasons.append("operating_mode_not_control")
    if not auto_join_enabled:
        reasons.append("auto_join_switch_off")
    if not control_enabled:
        reasons.append("master_control_disabled")
    if not commissioned:
        reasons.append("system_not_commissioned")
    if emergency_stop:
        reasons.append("emergency_stop")
    if not battery_installed:
        reasons.append("battery_not_installed")
    return not reasons, tuple(reasons)


def _forecast_value(data: Any, name: str) -> float | None:
    plan = getattr(data, "forecast_plan", None)
    return _number(getattr(plan, name, None))


def _simulation_soc(data: Any) -> float | None:
    """Return observed simulation SOC without inventing 50% battery headroom."""
    simulation = getattr(data, "simulation", None)
    value = _number(getattr(simulation, "simulated_battery_soc", None))
    if value is None or not math.isfinite(value) or not 0.0 <= value <= 100.0:
        return None
    return value


def _booking_soc(data: Any, *, operating_mode: str) -> float | None:
    """Only measured battery SOC can authorise a live Control-mode booking."""
    if operating_mode != "control":
        return _simulation_soc(data)
    snapshot = getattr(data, "snapshot", None)
    value = _number(getattr(snapshot, "battery_soc", None))
    if value is None or not math.isfinite(value) or not 0.0 <= value <= 100.0:
        return None
    return value


def independently_confirmed_reward_hours(
    booking: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Retain actual joined one-hour receipts *before* grouping adjacent hours.

    This is a read-only recorder input. It cannot grant future charging/import
    authority; the existing controller still owns every live command.
    """
    entries = booking.get("bookings")
    if not isinstance(entries, list):
        return []
    confirmed: dict[tuple[datetime, datetime], dict[str, Any]] = {}
    for item in entries:
        if not isinstance(item, Mapping) or not _booking_identity(item):
            continue
        if item.get("booking_source") == "octopus_service_pending":
            continue  # service ACK is not independent reward evidence
        start, end = _dt(item.get("start")), _dt(item.get("end"))
        if (
            start is None
            or end is None
            or not 55 <= (end - start).total_seconds() / 60 <= 65
        ):
            continue
        confirmed[(start, end)] = {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "event_id": str(item.get("event_id") or "").strip() or None,
            "event_code": str(item.get("event_code") or "").strip() or None,
            "booking_source": str(item.get("booking_source") or "").strip(),
        }
    return [confirmed[key] for key in sorted(confirmed)]


def confirmed_booking_windows(booking: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Group independently confirmed one-hour bookings into active reward windows.

    Only adjacent slots are combined, at most two hours per group. Distinct
    non-adjacent bookings remain distinct Happy Hour sessions.
    """
    entries = booking.get("bookings")
    if not isinstance(entries, list):
        code = booking.get("booked_event_code")
        start = booking.get("booked_start")
        end = booking.get("booked_end")
        entries = [{"event_code": code, "start": start, "end": end}] if code else []

    valid: list[tuple[datetime, datetime, str]] = []
    codes_seen: set[str] = set()
    for item in entries:
        if not isinstance(item, Mapping):
            continue
        if item.get("booking_source") == "octopus_service_pending":
            continue  # withhold free import authority pending joined feed
        code = _booking_identity(item)
        start = _dt(item.get("start"))
        end = _dt(item.get("end"))
        if (
            not code
            or code in codes_seen
            or start is None
            or end is None
            or not start < end <= start + timedelta(hours=2)
        ):
            continue
        codes_seen.add(code)
        valid.append((start, end, code))
    valid.sort()
    groups: list[dict[str, Any]] = []
    for start, end, code in valid:
        previous = groups[-1] if groups else None
        if (
            previous
            and start == previous["end"]
            and previous["start"].date() == start.date()
            and end - previous["start"] <= timedelta(hours=2)
            and len(previous["event_codes"]) < 2
        ):
            previous["end"] = end
            previous["event_codes"].append(code)
        else:
            groups.append({"start": start, "end": end, "event_codes": [code]})
    return groups


def _christmas_choices(
    candidates, windows, tokens, config, rates, tariff, scores, data, state
):
    """Compare affordable schedules including fixed manual receipts. No dispatch."""
    fixed = sorted((w["start"], w["end"]) for w in windows)
    remaining = min(4 - sum(len(w["event_codes"]) for w in windows), tokens // 2)
    if remaining <= 0:
        return []
    hour = timedelta(hours=1)
    available = {}
    for item in sorted(candidates, key=lambda c: c.start):
        if (
            item.token_cost == 2
            and item.end - item.start == hour
            and item.start.astimezone(_LONDON).date() == CHRISTMAS_2026
            and not any(item.start < b and item.end > a for a, b in fixed)
        ):
            available.setdefault(item.start, item)
    if not available:
        return []
    capacity = max(0.0, float(config.battery_capacity_kwh))
    reserve = min(100.0, max(15.0, float(config.battery_reserve_percent)))
    usable = capacity * (1 - reserve / 100)
    charge = min(1.0, max(0.01, float(config.charge_efficiency)))
    discharge = min(1.0, max(0.01, float(config.discharge_efficiency)))
    house = max(0.0, _forecast_value(data, "expected_house_tomorrow_kwh") or 0.0) / 24
    solar = max(0.0, _forecast_value(data, "expected_solar_tomorrow_kwh") or 0.0) / 24
    input_kw = max(
        0.0,
        min(float(config.max_charge_kw), HAPPY_HOUR_REWARD_CAP_KWH_PER_HOUR - house),
    )
    output_kw = max(
        0.0,
        min(
            7.0,
            float(config.export_limit_kw),
            float(config.max_discharge_kw) - max(0.0, house - solar),
        ),
    )
    morning = datetime(2026, 12, 25, 5, 30, tzinfo=UTC)

    @lru_cache(maxsize=625)
    def opportunities(left, right):
        # Count each published half-hour once. Do not assume overnight export.
        result = []
        while left + hour / 2 <= right:
            if tariff == EXPORT_TARIFF_TYPE_AGILE:
                price = weighted_rate(rates, left, left + hour / 2)
            elif tariff == EXPORT_TARIFF_TYPE_FIXED:
                price = float(config.export_rate_pence)
            else:
                price = None
            if price and price > 0:
                result.append(price)
            left += hour / 2
        return sorted(result, reverse=True)

    def evaluate(group):
        intervals = sorted(fixed + [(c.start, c.end) for c in group])
        blocks = []
        for start, end in intervals:
            if blocks and blocks[-1][1] == start:
                blocks[-1] = (blocks[-1][0], end)
            else:
                blocks.append((start, end))
        # Conservative full overnight recharge forecast, never physical evidence.
        stored = usable
        previous = morning
        revenue = refill = 0.0
        plan = []
        for start, end in blocks:
            gap = max(0.0, (start - previous) / hour)
            stored = min(
                usable,
                max(
                    0.0,
                    stored
                    - gap * max(house - solar, 0.0) / discharge
                    + gap * max(solar - house, 0.0) * charge,
                ),
            )
            target = min(usable, input_kw * charge * ((end - start) / hour))
            need = max(0.0, target - (usable - stored)) * discharge
            exported = 0.0
            for price in opportunities(previous, start):
                amount = min(need, output_kw / 2)
                exported += amount
                revenue += amount * price
                need -= amount
                if need <= 0:
                    break
            stored = max(0.0, stored - exported / discharge)
            added = min(target, usable - stored)
            stored += added
            refill += added
            plan.append((start, end, exported, added / charge))
            previous = max(previous, end)
        benefit = sum(
            scores[c.code].free_house_value_pence
            - scores[c.code].solar_opportunity_cost_pence
            for c in group
            if c.code in scores
        )
        pairs = sum(b - a == 2 * hour for a, b in blocks)
        return (
            round(revenue + benefit, 6),
            round(refill, 6),
            pairs,
            -len(blocks),
        ), plan

    for count in range(min(remaining, len(available)), 0, -1):
        groups = (
            g
            for g in combinations(available.values(), count)
            if len({c.code for c in g}) == count
            and all(a.end <= b.start for a, b in zip(g, g[1:], strict=False))
        )
        winner = max(groups, key=lambda g: evaluate(g)[0], default=None)
        if winner:
            state["christmas_forecast_blocks"] = [
                {
                    "start": a.isoformat(),
                    "end": b.isoformat(),
                    "pre_export_kwh": round(out, 3),
                    "battery_input_kwh": round(inp, 3),
                }
                for a, b, out, inp in evaluate(winner)[1]
            ]
            return [c.code for c in winner]
    return []


def select_reward_booking_codes(
    *,
    candidates: list[HappyHourCandidate],
    booked_codes: set[str],
    booked_windows: list[dict[str, Any]],
    scored: Mapping[str, CandidateScore],
    target_count: int,
    preferred_codes: list[str] | None = None,
    token_budget: int | None = None,
) -> list[str]:
    """Select up to two distinct rewards; prefer consecutive windows.

    Booking earned rewards takes priority over an incomplete price forecast.
    When prices are published, rank complete pairs by combined modelled value.
    """
    # Octopus joined events have an ID but often no event code. Treat their
    # confirmed *time windows* as bookings for both duplicate detection and
    # the two-reward/day limit, never as eligible join-service candidates.
    confirmed_intervals = [
        (start, end)
        for window in booked_windows
        if (start := _dt(window.get("start"))) is not None
        and (end := _dt(window.get("end"))) is not None
    ]
    confirmed_hours = sum(
        len(window.get("event_codes") or ()) for window in booked_windows
    )
    eligible = [
        item
        for item in candidates
        if item.code not in booked_codes
        and not any(
            item.start < end and item.end > start for start, end in confirmed_intervals
        )
    ]
    remaining = max(
        min(target_count, HAPPY_HOUR_MAX_REWARDS_PER_EVENT_DAY)
        - max(len(booked_codes), confirmed_hours),
        0,
    )
    if remaining <= 0 or not eligible:
        return []
    if token_budget is not None:
        # Only individual one-hour rewards have independent accounting
        # authority. Never turn an unknown cost into a free booking.
        eligible = [
            item
            for item in eligible
            if item.token_cost is not None
            and 0 < item.token_cost <= token_budget
            and item.end - item.start == timedelta(hours=1)
        ]
        if not eligible:
            return []
        groups = [(item,) for item in eligible]
        if remaining >= 2:
            groups.extend(
                (left, right)
                for i, left in enumerate(eligible)
                for right in eligible[i + 1 :]
                if left.code != right.code
                and (left.end <= right.start or right.end <= left.start)
                and (left.token_cost or 0) + (right.token_cost or 0) <= token_budget
            )

        def token_key(group: tuple[HappyHourCandidate, ...]):
            ordered = sorted(group, key=lambda item: item.start)
            cost = sum(item.token_cost or 0 for item in ordered)
            value = sum(
                scored[item.code].net_benefit_pence if item.code in scored else 0.0
                for item in ordered
            )
            return (
                len(group),
                value / cost,
                value,
                -cost,
                int(len(group) == 2 and ordered[0].end == ordered[1].start),
                -ordered[0].start.timestamp(),
            )

        winner = max(groups, key=token_key)
        return [item.code for item in sorted(winner, key=lambda item: item.start)]
    by_code = {item.code: item for item in eligible}
    if preferred_codes:
        preferred = [code for code in preferred_codes if code in by_code]
        if preferred:
            return preferred[:remaining]
    if booked_windows:
        anchor = booked_windows[0]
        neighbors = [
            item
            for item in eligible
            if item.end == anchor["start"] or item.start == anchor["end"]
        ]
        if neighbors:
            eligible = neighbors
    if remaining == 1:
        return [
            max(
                eligible,
                key=lambda item: (
                    scored[item.code].net_benefit_pence if item.code in scored else 0.0,
                    -item.start.timestamp(),
                ),
            ).code
        ]
    pairs: list[tuple[HappyHourCandidate, HappyHourCandidate]] = [
        (left, right) for i, left in enumerate(eligible) for right in eligible[i + 1 :]
    ]
    if pairs:

        def pair_key(
            pair: tuple[HappyHourCandidate, HappyHourCandidate],
        ) -> tuple[float, float, float]:
            left, right = sorted(pair, key=lambda item: item.start)
            consecutive = left.end == right.start
            value = sum(
                scored[item.code].net_benefit_pence if item.code in scored else 0.0
                for item in pair
            )
            return (float(consecutive), value, -left.start.timestamp())

        winner = max(pairs, key=pair_key)
        return [item.code for item in sorted(winner, key=lambda item: item.start)]
    return [eligible[0].code]


def booked_happy_hour_matches_plan(
    booking: Mapping[str, Any], plan: Mapping[str, Any], now: datetime
) -> bool:
    """Authorise physical reward charging only for a matching confirmed window."""
    if booking.get("status") != "booked" and not booking.get("bookings"):
        return False
    plan_start = _dt(plan.get("start"))
    plan_end = _dt(plan.get("end"))
    current = _dt(now)
    if plan_start is None or plan_end is None or current is None:
        return False
    return any(
        window["start"] == plan_start
        and window["end"] == plan_end
        and plan_start <= current < plan_end
        for window in confirmed_booking_windows(booking)
    )


def _iso_or_none(value: Any) -> datetime | None:
    return _dt(value)


class HappyHourAutoJoinController:
    """Per-entry recommendation, persistence and fail-closed booking authority."""

    def __init__(self, coordinator: Any) -> None:
        self.coordinator = coordinator
        self.hass = coordinator.hass
        self.entry = coordinator.entry
        self._store = Store(
            self.hass,
            HAPPY_HOUR_AUTO_JOIN_STORAGE_VERSION,
            f"{DOMAIN}.{self.entry.entry_id}.{STORAGE_NAMESPACE}.happy_hour_auto_join",
        )
        self._loaded = False
        self._persisted: dict[str, Any] = {}
        self.state: dict[str, Any] = {
            "status": "starting",
            "auto_join_enabled": False,
            "external_join_authority": False,
            "model": _MODEL,
        }

    async def async_load(self) -> None:
        if self._loaded:
            return
        stored = await self._store.async_load()
        self._persisted = dict(stored) if isinstance(stored, Mapping) else {}
        self._loaded = True

    async def _async_save(self) -> None:
        await self._store.async_save(dict(self._persisted))

    def _stored_booking_active(self, now: datetime) -> bool:
        end = _iso_or_none(self._persisted.get("booked_end"))
        return bool(
            self._persisted.get("booked_event_code")
            and end is not None
            and now <= end + timedelta(hours=1)
        )

    def _base_state(self, now: datetime) -> dict[str, Any]:
        options = self.entry.options
        control = self.coordinator.settings.control
        enabled = bool(options.get(CONF_HAPPY_HOUR_AUTO_JOIN_ENABLED, False))
        return {
            "status": "evaluating",
            "auto_join_enabled": enabled,
            "operating_mode": str(control.operating_mode),
            "commissioned": bool(control.commissioned),
            "master_control_enabled": bool(control.control_enabled),
            "emergency_stop": bool(control.emergency_stop),
            "battery_installed": bool(options.get("battery_installed", False)),
            "external_join_authority": False,
            "decision_policy": "supplier_token_weekend_night_before",
            "price_coverage_required_percent": int(
                HAPPY_HOUR_PRICE_COVERAGE_REQUIRED * 100
            ),
            "evaluated_at": now.isoformat(),
            "model": _MODEL,
            "billing_note": (
                "Happy Hour value is modelled as an expected Octopus credit; "
                "meter/import billing remains unchanged until Octopus settles it."
            ),
        }

    async def async_update(self, data: Any) -> None:
        await self.async_load()
        now = datetime.now(UTC)
        state = self._base_state(now)
        candidates, discovery = discover_available_happy_hours(self.hass, now=now)
        state.update(discovery)
        state["candidate_count"] = len(candidates)
        state["candidates"] = [
            {
                "event_code": item.code,
                "start": item.start.isoformat(),
                "end": item.end.isoformat(),
                "availability": item.availability,
                "token_cost": item.token_cost,
            }
            for item in candidates
        ]

        # Retain every independently confirmed event. Migrate the original
        # single-event storage format without rebooking an existing reward.
        booked = self._persisted.get("bookings")
        if not isinstance(booked, list):
            code = str(self._persisted.get("booked_event_code") or "").strip()
            booked = (
                [
                    {
                        "event_code": code,
                        "start": self._persisted.get("booked_start"),
                        "end": self._persisted.get("booked_end"),
                        "booked_at": self._persisted.get("booked_at"),
                    }
                ]
                if code
                else []
            )
        booked = [
            dict(item)
            for item in booked
            if isinstance(item, Mapping)
            and item.get("event_code")
            and _dt(item.get("start")) is not None
            and _dt(item.get("end")) is not None
        ]
        # Merge live Octopus confirmations without writing them to our store.
        # A matching external confirmation supersedes a stale local record.
        externally_joined = verified_octopus_joined_bookings(self.hass, now=now)
        external_windows = {
            (_dt(item["start"]), _dt(item["end"])) for item in externally_joined
        }
        booked = [
            item
            for item in booked
            if (_dt(item["start"]), _dt(item["end"])) not in external_windows
        ] + externally_joined
        windows = confirmed_booking_windows({"bookings": booked})
        state["bookings"] = booked
        state["booked_event_codes"] = [
            str(item["event_code"]) for item in booked if item.get("event_code")
        ]
        state["booked_event_ids"] = [
            str(item["event_id"]) for item in booked if item.get("event_id")
        ]
        state["booked_reward_hours"] = len(booked)
        state["externally_confirmed_reward_hours"] = len(externally_joined)
        state["confirmed_booked_windows"] = [
            {
                "start": window["start"].isoformat(),
                "end": window["end"].isoformat(),
                "reward_hours": len(window["event_codes"]),
            }
            for window in windows
        ]
        current_or_next = next(
            (window for window in windows if window["end"] > now), None
        )
        if current_or_next is not None:
            state.update(
                {
                    "status": "booked",
                    "booked_event_code": current_or_next["event_codes"][0],
                    "booked_start": current_or_next["start"].isoformat(),
                    "booked_end": current_or_next["end"].isoformat(),
                    "booked_at": booked[-1].get("booked_at"),
                }
            )

        # Restore Alpha9.107's night-before selection: do not rank or join
        # events until their local calendar day is tomorrow. The two distinct
        # reward bookings and independent confirmation remain Alpha9.108.
        candidates = sorted(candidates, key=lambda item: item.start)
        local_today = now.astimezone(_LONDON).date()
        decision_day = local_today + timedelta(days=1)
        day_candidates = [
            item
            for item in candidates
            if item.start.astimezone(_LONDON).date() == decision_day
        ]
        if decision_day == CHRISTMAS_2026:
            state["target_reward_hours"] = 4
            state["christmas_confirmed_hours"] = sum(
                _dt(row["start"]).date() == decision_day
                for row in independently_confirmed_reward_hours(state)
            )
        if not day_candidates:
            upcoming_days = sorted(
                {item.start.astimezone(_LONDON).date() for item in candidates}
            )
            if upcoming_days:
                state["next_candidate_day"] = upcoming_days[0].isoformat()
            if current_or_next is None:
                state["status"] = (
                    "waiting_for_night_before"
                    if upcoming_days
                    else "no_available_happy_hour_slots"
                )
            self.state = state
            return

        pending_day = decision_day
        day_booked = [
            item
            for item in booked
            if (_dt(item.get("start")) or now).astimezone(_LONDON).date() == pending_day
        ]
        limit = _reward_limit(pending_day)
        weekend_start = _weekend_start(pending_day)
        weekend_booked = [
            item
            for item in booked
            if (start := _dt(item.get("start"))) is not None
            and _weekend_start(start.astimezone(_LONDON).date()) == weekend_start
        ]
        state["target_day"] = pending_day.isoformat()
        state["booked_target_day_hours"] = len(day_booked)
        state["booked_weekend_hours"] = len(weekend_booked)
        state["weekend_booking_limit"] = limit
        state["booking_limit_reached"] = len(weekend_booked) >= limit
        if state["booking_limit_reached"] and not (
            pending_day == CHRISTMAS_2026
            and any(
                item.get("booking_source") == "octopus_service_pending"
                for item in weekend_booked
            )
        ):
            # A joined pair remains "booked"; the cap is an independent flag.
            if current_or_next is None:
                state["status"] = "weekend_booking_limit_reached"
            self.state = state
            return

        # The provider's success response is not yet joined-event proof.
        # Wait before booking another hour; never use a pending service
        # acknowledgement to authorise free import or reward credit.
        if any(
            item.get("booking_source") == "octopus_service_pending"
            and (_dt(item.get("end")) or now) > now
            for item in weekend_booked
        ):
            state["status"] = "awaiting_octopus_joined_event_confirmation"
            state["join_block_reason"] = (
                "Octopus service ACK; waiting for joined-event feed"
            )
            self.state = state
            return

        tokens = discovery.get("weekend_happy_hours_tokens")
        if tokens is None:
            state["status"] = "waiting_for_authoritative_token_balance"
            self.state = state
            return
        if int(tokens) <= 0:
            state["status"] = "no_banked_happy_hour_tokens"
            self.state = state
            return
        # No assumed token-per-hour price. This is the per-weekend cap,
        # not the number of hours the account can definitely afford.
        target_count = limit
        state["target_reward_hours"] = target_count
        state["booking_attempts_subject_to_supplier_validation"] = True

        import_rates, export_rates = discover_octopus_rates(self.hass)
        import_coverage = day_rate_coverage(import_rates, pending_day)
        export_type = export_tariff_type_from_options(self.entry.options)
        export_rate_source = "octopus_export_rate_events"
        if (
            export_type == EXPORT_TARIFF_TYPE_AGILE
            and day_rate_coverage(export_rates, pending_day)
            < HAPPY_HOUR_PRICE_COVERAGE_REQUIRED
        ):
            published = published_agile_export_rates(
                self.coordinator, target_day=pending_day
            )
            if day_rate_coverage(published, pending_day) > day_rate_coverage(
                export_rates, pending_day
            ):
                export_rates = published
                export_rate_source = "verified_octopus_agile_publication"
        export_coverage = (
            day_rate_coverage(export_rates, pending_day)
            if export_type == EXPORT_TARIFF_TYPE_AGILE
            else 1.0
        )
        state.update(
            {
                "import_price_coverage_percent": round(import_coverage * 100.0, 1),
                "export_price_coverage_percent": round(export_coverage * 100.0, 1),
                "export_tariff_type": export_type,
                "export_price_source": export_rate_source,
                "decision_policy": "supplier_token_weekend_night_before",
            }
        )
        # Preserve the original requirement for sufficiently published Agile
        # prices before deciding which two earned reward hours to book.
        if (
            import_coverage < HAPPY_HOUR_PRICE_COVERAGE_REQUIRED
            or export_coverage < HAPPY_HOUR_PRICE_COVERAGE_REQUIRED
        ):
            state["status"] = "waiting_for_agile_prices"
            self.state = state
            return

        booking_soc = _booking_soc(
            data, operating_mode=str(self.coordinator.settings.control.operating_mode)
        )
        if booking_soc is None:
            state["status"] = "waiting_for_battery_soc"
            state["join_block_reason"] = "missing_or_invalid_battery_soc"
            self.state = state
            return

        config = self.coordinator.settings.simulation
        scores: list[CandidateScore] = []
        for candidate in day_candidates:
            score = score_candidate(
                candidate,
                now=now,
                import_rates=import_rates,
                export_rates=export_rates,
                export_tariff_type=export_type,
                fixed_export_rate_pence=float(config.export_rate_pence),
                current_soc_percent=booking_soc,
                battery_capacity_kwh=float(config.battery_capacity_kwh),
                battery_reserve_percent=float(config.battery_reserve_percent),
                max_charge_kw=float(config.max_charge_kw),
                max_discharge_kw=float(config.max_discharge_kw),
                export_limit_kw=float(config.export_limit_kw),
                charge_efficiency=float(config.charge_efficiency),
                discharge_efficiency=float(config.discharge_efficiency),
                expected_house_tomorrow_kwh=_forecast_value(
                    data, "expected_house_tomorrow_kwh"
                ),
                expected_solar_tomorrow_kwh=_forecast_value(
                    data, "expected_solar_tomorrow_kwh"
                ),
            )
            if score is not None:
                scores.append(score)
        state["evaluated_candidates"] = [item.to_dict() for item in scores]
        scored = {item.candidate.code: item for item in scores}
        booked_codes = {
            str(code) for item in weekend_booked if (code := item.get("event_code"))
        }
        day_windows = confirmed_booking_windows({"bookings": weekend_booked})
        # The Octopus API can momentarily list an already-joined hour as
        # available too. The candidate selector excludes overlapping windows
        # regardless of whether Octopus supplied a booking event code.
        preferred = self._persisted.get("preferred_event_codes")
        if pending_day == CHRISTMAS_2026:
            state["decision_policy"] = "christmas_2026_split_forecast"
            choices = await asyncio.to_thread(
                _christmas_choices,
                [item for item in day_candidates if item.code not in booked_codes],
                day_windows,
                int(tokens),
                config,
                export_rates,
                export_type,
                scored,
                data,
                state,
            )
        else:
            choices = select_reward_booking_codes(
                candidates=day_candidates,
                booked_codes=booked_codes,
                booked_windows=day_windows,
                scored=scored,
                target_count=target_count,
                preferred_codes=preferred if isinstance(preferred, list) else None,
                token_budget=(
                    int(tokens) if discovery.get("token_cost_required") else None
                ),
            )
        if not choices:
            if not day_booked:
                state["status"] = (
                    "no_affordable_priced_happy_hour_slots"
                    if discovery.get("token_cost_required")
                    else "no_available_happy_hour_slots"
                )
            self.state = state
            return
        chosen = next(
            (item for item in day_candidates if item.code == choices[0]), None
        )
        if chosen is None:
            self.state = state
            return
        selected_score = scored.get(chosen.code)
        recommendation = (
            selected_score.to_dict()
            if selected_score is not None
            else {
                "event_code": chosen.code,
                "start": chosen.start.isoformat(),
                "end": chosen.end.isoformat(),
                "model": "banked_reward_priority_missing_tariff_prices",
            }
        )
        state.update(
            {
                "recommendation": recommendation,
                "recommended_event_code": chosen.code,
                "recommended_event_codes": choices,
                "recommended_token_cost": chosen.token_cost,
                "recommended_total_token_cost": (
                    sum(
                        item.token_cost or 0
                        for item in day_candidates
                        if item.code in choices
                    )
                    if discovery.get("token_cost_required")
                    else None
                ),
                "recommended_start": chosen.start.isoformat(),
                "recommended_end": chosen.end.isoformat(),
                "estimated_net_benefit_pence": (
                    round(selected_score.net_benefit_pence, 2)
                    if selected_score is not None
                    else None
                ),
                "recommendation_status": "use_earned_rewards",
                "price_model_complete": selected_score is not None,
            }
        )

        control = self.coordinator.settings.control
        auto_enabled = bool(
            self.entry.options.get(CONF_HAPPY_HOUR_AUTO_JOIN_ENABLED, False)
        )
        control_gate, gate_reasons = auto_join_control_gate(
            operating_mode=str(control.operating_mode),
            auto_join_enabled=auto_enabled,
            control_enabled=bool(control.control_enabled),
            commissioned=bool(control.commissioned),
            emergency_stop=bool(control.emergency_stop),
            battery_installed=bool(self.entry.options.get("battery_installed", False)),
        )
        if not control_gate:
            state["status"] = (
                "would_join_simulation"
                if "operating_mode_not_control" in gate_reasons
                else (
                    "recommended_auto_join_off"
                    if "auto_join_switch_off" in gate_reasons
                    else "join_safety_gate_blocked"
                )
            )
            state["would_auto_join"] = True
            state["join_block_reason"] = ",".join(gate_reasons)
            self.state = state
            return
        if not chosen.source_entity:
            state["status"] = "join_service_target_unavailable"
            state["join_block_reason"] = "Octopus Power Up Events entity unavailable"
            self.state = state
            return

        services = getattr(self.hass, "services", None)
        has_service = getattr(services, "has_service", None)
        if callable(has_service) and not has_service(
            "octopus_energy", "join_octoplus_weekend_happy_hour_event"
        ):
            state["status"] = "join_service_unavailable"
            state["join_block_reason"] = (
                "Octopus Weekend Happy Hour join service unavailable"
            )
            self.state = state
            return

        last_attempt = _iso_or_none(self._persisted.get("last_attempt_at"))
        if (
            self._persisted.get("last_attempt_event_code") == chosen.code
            and last_attempt is not None
            and now - last_attempt < HAPPY_HOUR_JOIN_RETRY_COOLDOWN
        ):
            state["status"] = "join_retry_cooldown"
            state["last_attempt_at"] = last_attempt.isoformat()
            self.state = state
            return

        self._persisted.update(
            {
                "last_attempt_event_code": chosen.code,
                "last_attempt_at": now.isoformat(),
                "preferred_event_codes": choices,
            }
        )
        await self._async_save()
        if discovery.get("token_cost_required"):
            # Re-read immediately before the external write. A previous pair
            # recommendation is never authority to spend the second token cost.
            current_candidates, current_evidence = discover_available_happy_hours(
                self.hass, now=now
            )
            current_balance = current_evidence.get("weekend_happy_hours_tokens")
            if (
                pending_day == CHRISTMAS_2026
                and verified_octopus_joined_bookings(self.hass, now=now)
                != externally_joined
            ):
                state["status"] = "joined_events_changed"
                self.state = state
                return
            matching = [
                item
                for item in current_candidates
                if item.code == chosen.code
                and item.start == chosen.start
                and item.end == chosen.end
                and item.source_entity == chosen.source_entity
                and item.token_cost == chosen.token_cost
            ]
            if (
                len(matching) != 1
                or current_balance is None
                or chosen.token_cost is None
                or chosen.token_cost > current_balance
            ):
                state["status"] = "token_budget_or_event_changed"
                self.state = state
                return

        state["status"] = "joining"
        state["external_join_authority"] = True
        self.state = state
        try:
            response = await services.async_call(
                "octopus_energy",
                "join_octoplus_weekend_happy_hour_event",
                {
                    "entity_id": chosen.source_entity,
                    "event_code": chosen.code,
                },
                blocking=True,
                return_response=True,
            )
        except Exception as err:
            LOGGER.warning("KEMS Happy Hour auto-join failed safely: %s", err)
            state.update(
                {
                    "status": "join_failed",
                    "external_join_authority": False,
                    "last_join_error": str(err),
                }
            )
            self.state = state
            return
        if not isinstance(response, Mapping) or response.get("success") is not True:
            state.update(
                {
                    "status": "join_unconfirmed",
                    "external_join_authority": False,
                    "last_join_response": (
                        dict(response) if isinstance(response, Mapping) else None
                    ),
                }
            )
            self.state = state
            return

        booked_at = datetime.now(UTC)
        booked.append(
            {
                "event_code": chosen.code,
                "start": chosen.start.isoformat(),
                "end": chosen.end.isoformat(),
                "booked_at": booked_at.isoformat(),
                "booking_source": "octopus_service_pending",
            }
        )
        # Service acknowledgements prevent duplicates but do not prove
        # independently joined event status or financial reward eligibility.
        # External Octopus joined-event evidence must be refreshed live.
        self._persisted["bookings"] = [
            item
            for item in booked
            if item.get("booking_source") != "octopus_joined_events"
        ]
        # A confirmed first hour does not complete a two-hour booking.
        remaining_choices = [code for code in choices[1:] if code != chosen.code]
        self._persisted["preferred_event_codes"] = remaining_choices
        await self._async_save()
        # The new hour is only service-acknowledged, not present in
        # confirmed_booking_windows until the Octopus feed independently
        # confirms it. Report the selected window without granting authority.
        next_window = {
            "start": chosen.start,
            "end": chosen.end,
            "event_codes": [chosen.code],
        }
        state.update(
            {
                "status": "awaiting_octopus_joined_event_confirmation",
                "external_join_authority": False,
                "join_service_acknowledged": True,
                "bookings": booked,
                "booked_event_codes": [
                    str(item["event_code"]) for item in booked if item.get("event_code")
                ],
                "booked_event_ids": [
                    str(item["event_id"]) for item in booked if item.get("event_id")
                ],
                "booked_reward_hours": len(booked),
                "booked_event_code": next_window["event_codes"][0],
                "booked_start": next_window["start"].isoformat(),
                "booked_end": next_window["end"].isoformat(),
                "booked_at": booked_at.isoformat(),
            }
        )
        self.state = state


def _controller_key(coordinator: Any) -> tuple[int, str]:
    return id(coordinator.hass), str(coordinator.entry.entry_id)


def _controller_for(coordinator: Any) -> HappyHourAutoJoinController:
    key = _controller_key(coordinator)
    controller = _CONTROLLERS.get(key)
    # A config-entry reload creates a new coordinator on the same HA instance.
    # Never re-use a controller still bound to the previous coordinator: that
    # would evaluate bookings and commissioning against stale live objects.
    if controller is None or controller.coordinator is not coordinator:
        controller = HappyHourAutoJoinController(coordinator)
        _CONTROLLERS[key] = controller
    return controller


def release_happy_hour_auto_join(coordinator: Any) -> None:
    """Discard a controller only when its owning entry/coordinator unloads."""
    key = _controller_key(coordinator)
    controller = _CONTROLLERS.get(key)
    if controller is not None and controller.coordinator is coordinator:
        _CONTROLLERS.pop(key, None)


def happy_hour_auto_join_state(coordinator: Any) -> dict[str, Any]:
    controller = _CONTROLLERS.get(_controller_key(coordinator))
    if controller is None:
        return {
            "status": "waiting_for_first_planner_update",
            "auto_join_enabled": bool(
                coordinator.entry.options.get(CONF_HAPPY_HOUR_AUTO_JOIN_ENABLED, False)
            ),
            "external_join_authority": False,
            "model": _MODEL,
        }
    return dict(controller.state)


def _install_dashboard_card() -> None:
    try:
        from . import happy_hour_auto
    except ImportError:
        return
    marker = "          - switch.kems_weekend_happy_hour_planning\n"
    addition = marker + "          - switch.kems_weekend_happy_hour_auto_join\n"
    if (
        "switch.kems_weekend_happy_hour_auto_join"
        not in happy_hour_auto._AUTO_DASHBOARD_INSERT
    ):
        happy_hour_auto._AUTO_DASHBOARD_INSERT = (
            happy_hour_auto._AUTO_DASHBOARD_INSERT.replace(marker, addition)
        )

    auto_line = (
        "**Automatic source:** {{ auto or 'waiting for Octopus Power Up data' }}"
    )
    planner_lines = """**Automatic source:** {{ auto or 'waiting for Octopus Power Up data' }}  
          **Auto join:** {{ states('switch.kems_weekend_happy_hour_auto_join') }}  
          **Octopus tokens:** {{ state_attr('switch.kems_weekend_happy_hour_auto_join', 'weekend_happy_hours_tokens') if state_attr('switch.kems_weekend_happy_hour_auto_join', 'weekend_happy_hours_tokens') is not none else 'unknown' }}  
          **Recommended token cost:** {{ state_attr('switch.kems_weekend_happy_hour_auto_join', 'recommended_token_cost') if state_attr('switch.kems_weekend_happy_hour_auto_join', 'recommended_token_cost') is not none else 'unknown' }}  
          **Booking status:** {{ state_attr('switch.kems_weekend_happy_hour_auto_join', 'status') or 'waiting' }}  
          **Recommended start:** {{ state_attr('switch.kems_weekend_happy_hour_auto_join', 'recommended_start') or '—' }}  
          **Expected benefit:** {{ state_attr('switch.kems_weekend_happy_hour_auto_join', 'estimated_net_benefit_pence') or 0 }} p  
          **Agile coverage:** {{ state_attr('switch.kems_weekend_happy_hour_auto_join', 'import_price_coverage_percent') or 0 }}%"""
    if "**Booking status:**" not in happy_hour_auto._AUTO_DASHBOARD_INSERT:
        happy_hour_auto._AUTO_DASHBOARD_INSERT = (
            happy_hour_auto._AUTO_DASHBOARD_INSERT.replace(auto_line, planner_lines)
        )


def install_happy_hour_auto_join() -> None:
    """Install the planner around coordinator updates without owning dispatch."""
    from .coordinator import KEMSCoordinator

    original = KEMSCoordinator._async_update_data
    if getattr(original, "_kems_happy_hour_auto_join", False):
        _install_dashboard_card()
        return

    async def wrapped(self):
        data = await original(self)
        controller = _controller_for(self)
        try:
            await controller.async_update(data)
        except Exception as err:  # planner must never take KEMS offline
            LOGGER.exception("Happy Hour auto-join planner failed safely")
            controller.state = {
                "status": "planner_error",
                "auto_join_enabled": bool(
                    self.entry.options.get(CONF_HAPPY_HOUR_AUTO_JOIN_ENABLED, False)
                ),
                "external_join_authority": False,
                "error": str(err),
                "model": _MODEL,
            }
        return data

    wrapped._kems_happy_hour_auto_join = True
    KEMSCoordinator._async_update_data = wrapped
    _install_dashboard_card()
