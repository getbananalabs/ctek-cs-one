"""Tests of the charge delivered during a session."""

from datetime import UTC, datetime, timedelta
import json

import pytest

from custom_components.ctek_cs_one.api import ChargerState, parse_state
from custom_components.ctek_cs_one.meter import ChargeMeter, MeterReading
from custom_components.ctek_cs_one.sensor import MeterStoredData

from .fake_cloud import idle_state, state

START = datetime(2026, 12, 4, 9, tzinfo=UTC)
IDLE = idle_state(timestamp=START.isoformat())


def parsed(raw: dict[str, object]) -> ChargerState:
    result = parse_state(json.dumps(raw))
    assert result is not None
    return result


def message(minutes: float, amps: float | None, **changes: object) -> ChargerState:
    return parsed(
        state(
            timestamp=(START + timedelta(minutes=minutes)).isoformat(),
            sampled_current=None if amps is None else amps * 1000,
            **changes,
        )
    )


def idle(minutes: float) -> ChargerState:
    time = START + timedelta(minutes=minutes)
    return parsed(idle_state(timestamp=time.isoformat()))


@pytest.fixture
def meter() -> ChargeMeter:
    meter = ChargeMeter()
    meter.update(parsed(IDLE))
    return meter


def test_adds_up_the_current(meter: ChargeMeter) -> None:
    assert meter.amp_hours is None
    meter.update(message(0, 8))
    assert meter.amp_hours == 0
    meter.update(message(15, 8))
    assert meter.amp_hours == pytest.approx(2)
    meter.update(message(30, 4))
    assert meter.amp_hours == pytest.approx(3.5)
    # A repeated message, a missing current and a small negative one add nothing.
    meter.update(message(30, 4))
    meter.update(message(31, None))
    assert meter.amp_hours == pytest.approx(3.5)
    meter.update(message(45, -0.01))
    assert meter.amp_hours == pytest.approx(4)


def test_total_stays_until_the_next_session(meter: ChargeMeter) -> None:
    meter.update(message(0, 6))
    meter.update(message(10, 6))
    meter.update(parsed(IDLE))
    assert meter.amp_hours == pytest.approx(1)
    meter.update(message(60, 6))
    assert meter.amp_hours == 0


def test_unknown_when_a_part_is_missing(meter: ChargeMeter) -> None:
    unseen_start = ChargeMeter()
    unseen_start.update(message(0, 6))
    unseen_start.update(message(10, 6))
    assert unseen_start.amp_hours is None

    meter.update(message(0, 6))
    meter.update(message(31, 6))
    meter.update(message(32, 6))
    assert meter.amp_hours is None


def test_end_after_a_gap_is_unknown(meter: ChargeMeter) -> None:
    meter.update(parsed(IDLE))
    meter.update(message(0, 6))
    meter.update(message(10, 6))
    # The charge ended somewhere in the silence.
    meter.update(
        parsed(idle_state(timestamp=(START + timedelta(minutes=50)).isoformat()))
    )
    assert meter.amp_hours is None

    meter.update(message(60, 6))
    meter.update(message(70, 6))
    meter.update(
        parsed(idle_state(timestamp=(START + timedelta(minutes=80)).isoformat()))
    )
    assert meter.amp_hours == pytest.approx(1)


def test_short_outage_of_the_charger(meter: ChargeMeter) -> None:
    meter.update(message(0, 6))
    meter.update(parsed(idle_state(code=-1)))
    meter.update(message(20, 6))
    assert meter.amp_hours == pytest.approx(2)


def test_restart_during_a_session(meter: ChargeMeter) -> None:
    meter.update(message(0, 6))
    meter.update(message(10, 6))
    reading = meter.reading
    assert reading is not None

    before = ChargeMeter()
    before.restore(reading)
    before.update(message(20, 6))
    assert before.amp_hours == pytest.approx(2)

    late = ChargeMeter()
    late.update(message(20, 6))
    late.restore(reading)
    assert late.amp_hours == pytest.approx(2)

    long_after = ChargeMeter()
    long_after.restore(reading)
    long_after.update(message(120, 6))
    assert long_after.amp_hours is None


def test_restart_between_sessions(meter: ChargeMeter) -> None:
    meter.update(message(0, 6))
    meter.update(message(10, 6))
    meter.update(parsed(IDLE))
    reading = meter.reading
    assert reading is not None

    idle = ChargeMeter()
    idle.update(parsed(IDLE))
    idle.restore(reading)
    assert idle.amp_hours == pytest.approx(1)
    idle.restore(MeterReading(9, active=False))
    assert idle.amp_hours == pytest.approx(1)

    # A session that started in the meantime was not seen from the beginning.
    started = ChargeMeter()
    started.restore(reading)
    assert started.amp_hours == pytest.approx(1)
    started.update(message(60, 6))
    assert started.amp_hours is None


def test_stored_form() -> None:
    for reading in (MeterReading(1.5, True, START, 6.0), MeterReading(1.5, False)):
        stored = json.loads(json.dumps(MeterStoredData(reading).as_dict()))
        assert MeterStoredData.parse(stored) == reading
    assert MeterStoredData.parse(MeterStoredData(None).as_dict()) is None
    assert MeterStoredData.parse({"amp_hours": "x"}) is None
