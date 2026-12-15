"""Alpha9.322 replay classification against real installed HA modules."""

from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace

from custom_components.kems.agile_event_settlement_reconciliation import (
    _manual_event_slot_starts,
)
from custom_components.kems.kems_core.models import Snapshot


def check_event_classification():
    start = datetime(2026, 12, 15, 12, tzinfo=UTC)
    end = start + timedelta(hours=1)
    rate = SimpleNamespace(
        valid_from=start, valid_to=start + timedelta(minutes=30), value_inc_vat=15.0
    )
    tariff = SimpleNamespace(offpeak_start=time(23, 30), offpeak_end=time(5, 30))
    windows = ((start, end),)
    snapshot = Snapshot(timestamp=start, off_peak=True, current_import_rate=6.6)
    assert not _manual_event_slot_starts([snapshot], [rate], tariff, windows)
    snapshot.current_import_rate = 0.0
    snapshot.intelligent_slot = True
    assert not _manual_event_slot_starts([snapshot], [rate], tariff, windows)
    snapshot.intelligent_slot = False
    snapshot.intelligent_slot_evidence = {"whole_home_extra_slot": True}
    assert not _manual_event_slot_starts([snapshot], [rate], tariff, windows)
    snapshot.intelligent_slot_evidence = {}
    assert not _manual_event_slot_starts([snapshot], [rate], tariff)
    assert _manual_event_slot_starts([snapshot], [rate], tariff, windows) == {start}
    snapshot.tariff_stale_fields = ("current_import_rate",)
    assert not _manual_event_slot_starts([snapshot], [rate], tariff, windows)
