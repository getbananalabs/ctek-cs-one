"""Tests of the charging phase."""

import json

import pytest

from custom_components.ctek_cs_one.api import parse_state
from custom_components.ctek_cs_one.phase import Phase, PhaseTracker

from .fake_cloud import state


def feed(
    tracker: PhaseTracker,
    code: int | None,
    volts: float | None = None,
    amps: float | None = None,
    session: bool = True,
) -> Phase | None:
    parsed = parse_state(
        json.dumps(
            state(
                charger_state=code,
                session_started=session,
                sampled_voltage=None if volts is None else round(volts * 1000),
                sampled_current=None if amps is None else round(amps * 1000),
            )
        )
    )
    assert parsed is not None
    tracker.update(parsed)
    return tracker.phase


def test_whole_charge() -> None:
    tracker = PhaseTracker()
    assert feed(tracker, 1, session=False) is Phase.IDLE
    assert feed(tracker, 4, 12.6, 0) is Phase.STARTING
    assert feed(tracker, 5, 13.2, 7.5) is Phase.BULK
    assert feed(tracker, 5, 13.999, 7.1) is Phase.BULK
    assert feed(tracker, 5, 14.0, 7.1) is Phase.ABSORPTION
    # The charger pauses for about 45 seconds and the voltage drops.
    assert feed(tracker, 5, 13.4, 0) is Phase.ABSORPTION
    # High current below the limit does not bring the bulk phase back.
    assert feed(tracker, 5, 13.9, 5.5) is Phase.ABSORPTION
    assert feed(tracker, 5, 14.15, 1.2) is Phase.ABSORPTION
    assert feed(tracker, 6, 13.6, 0.1) is Phase.FLOAT


def test_next_charge_starts_over() -> None:
    tracker = PhaseTracker()
    feed(tracker, 5, 14.1, 5)
    feed(tracker, 1, session=False)
    assert feed(tracker, 5, 13, 7) is Phase.BULK


def test_low_current_below_the_limit() -> None:
    assert feed(PhaseTracker(), 5, 13.8, 3.99) is Phase.ABSORPTION
    assert feed(PhaseTracker(), 5, 13.8, 4) is Phase.BULK


def test_missing_values_keep_a_running_phase() -> None:
    tracker = PhaseTracker()
    assert feed(tracker, 5) is None
    feed(tracker, 5, 13, 7)
    assert feed(tracker, 5) is Phase.BULK
    feed(tracker, 4)
    assert feed(tracker, 5) is None


@pytest.mark.parametrize("code", [None, -1, 0, 2, 3, 7, 99])
def test_unknown_codes_have_no_phase(code: int | None) -> None:
    assert feed(PhaseTracker(), code, 13, 7) is None


def test_end_of_session_resets_absorption() -> None:
    tracker = PhaseTracker()
    assert feed(tracker, 5, 14.1, 5) is Phase.ABSORPTION
    feed(tracker, 5, session=False)
    assert feed(tracker, 5, 13.0, 7.5) is Phase.BULK
