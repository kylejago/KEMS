"""No delivery proof must be post-command and independently observed."""

from datetime import UTC, datetime, timedelta

import pytest
from kems_core.paid_export_delivery import advance_no_delivery_watchdog

START = datetime(2026, 11, 30, 22, 39, 31, tzinfo=UTC)


def _step(first, seconds, start=START):
    return advance_no_delivery_watchdog(
        session_started_at=start,
        first_at=first,
        observed_at=START + timedelta(seconds=seconds),
    )


def test_field_sample_before_command_cannot_be_first_failure():
    assert _step(None, -15) == (None, False)
    assert _step(None, 0) == (None, False)
    first, failed = _step(None, 45)
    assert first == START + timedelta(seconds=45)
    assert not failed
    assert _step(first, 45) == (first, False)
    assert _step(first, 74) == (first, False)
    assert _step(first, 75) == (None, True)


@pytest.mark.parametrize("seconds", [181, 240])
def test_old_first_sample_starts_new_window(seconds):
    first = START + timedelta(seconds=10)
    assert _step(first, seconds + 10) == (
        START + timedelta(seconds=seconds + 10),
        False,
    )


def test_invalid_or_reordered_sample_breaks_witness_chain():
    first = START + timedelta(seconds=45)
    assert _step(first, 44) == (None, False)
    assert advance_no_delivery_watchdog(
        session_started_at=START,
        first_at=first,
        observed_at=None,
    ) == (None, False)


def test_new_export_session_cannot_inherit_prior_failure_sample():
    first = START + timedelta(seconds=45)
    later_session = START + timedelta(seconds=90)
    assert _step(first, 89, later_session) == (None, False)
    assert _step(first, 100, later_session) == (
        START + timedelta(seconds=100),
        False,
    )
