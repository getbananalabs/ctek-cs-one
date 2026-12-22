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


def volts(minutes: float, amps: float, voltage: float | None) -> ChargerState:
    return message(
        minutes, amps, sampled_voltage=None if voltage is None else voltage * 1000
    )


def test_adds_up_the_energy(meter: ChargeMeter) -> None:
    assert meter.kilowatt_hours is None
    meter.update(volts(0, 8, 12.5))
    assert meter.kilowatt_hours == 0
    meter.update(volts(15, 8, 13.5))
    # (12.5 V * 8 A + 13.5 V * 8 A) / 2 for a quarter of an hour.
    assert meter.kilowatt_hours == pytest.approx(0.026)
    # A missing voltage is the last one, and a zero is no voltage.
    meter.update(volts(30, 8, None))
    assert meter.kilowatt_hours == pytest.approx(0.026 + 0.027)
    meter.update(volts(45, 8, 0.0))
    assert meter.kilowatt_hours == pytest.approx(0.026 + 0.054)
    assert meter.amp_hours == pytest.approx(6)


def test_energy_without_any_voltage(meter: ChargeMeter) -> None:
    meter.update(volts(0, 0, None))
    meter.update(volts(10, 0, None))
    assert meter.kilowatt_hours == 0
    # The first voltage stands for the time before it.
    meter.update(volts(20, 6, 12.0))
    assert meter.kilowatt_hours == pytest.approx(12 * 3 / 6 / 1000)

    unknown = ChargeMeter()
    unknown.update(parsed(IDLE))
    unknown.update(volts(0, 6, None))
    unknown.update(volts(10, 6, None))
    assert unknown.kilowatt_hours is None
    # Like the charge, the energy stays unknown for the rest of the session.
    unknown.update(volts(20, 6, 13.0))
    assert unknown.kilowatt_hours is None
    assert unknown.amp_hours == pytest.approx(2)


def test_energy_follows_the_gaps(meter: ChargeMeter) -> None:
    meter.update(volts(0, 6, 13.0))
    meter.update(volts(31, 6, 13.0))
    assert meter.kilowatt_hours is None
    meter.update(idle(32))
    meter.update(volts(40, 6, 13.0))
    meter.update(volts(50, 6, 13.0))
    assert meter.kilowatt_hours == pytest.approx(0.013)
    # The charge ended somewhere in the silence.
    meter.update(idle(90))
    assert meter.kilowatt_hours is None


def test_restart_keeps_the_energy(meter: ChargeMeter) -> None:
    meter.update(volts(0, 6, 13.0))
    meter.update(volts(10, 6, 13.0))
    reading = meter.reading
    assert reading is not None
    assert reading.voltage == 13.0
    stored = json.loads(json.dumps(MeterStoredData(reading).as_dict()))
    restored = MeterStoredData.parse(stored)
    assert restored == reading

    before = ChargeMeter()
    before.restore(reading)
    before.update(volts(20, 6, None))
    assert before.kilowatt_hours == pytest.approx(0.026)

    late = ChargeMeter()
    late.update(volts(20, 6, 13.0))
    late.restore(reading)
    assert late.kilowatt_hours == pytest.approx(0.026)

    # The state saved by release 0.2.0 has no energy, so it stays unknown for
    # this session while the charge goes on.
    old = {key: stored[key] for key in ("amp_hours", "active", "timestamp", "current")}
    old_reading = MeterStoredData.parse(old)
    assert old_reading is not None
    upgraded = ChargeMeter()
    upgraded.restore(old_reading)
    upgraded.update(volts(20, 6, 13.0))
    assert upgraded.kilowatt_hours is None
    assert upgraded.amp_hours == pytest.approx(2)
    # The next session is measured again.
    upgraded.update(idle(30))
    upgraded.update(volts(40, 6, 13.0))
    assert upgraded.kilowatt_hours == 0


def test_idle_reading_without_samples(meter: ChargeMeter) -> None:
    meter.update(volts(0, 6, 13.0))
    meter.update(volts(10, 6, 13.0))
    meter.update(idle(11))
    reading = meter.reading
    assert reading == MeterReading(1.0, False, kilowatt_hours=0.013)
    assert (
        MeterStoredData.parse({**MeterStoredData(reading).as_dict(), "voltage": "x"})
        is None
    )


def test_restore_after_messages_without_a_sample(meter: ChargeMeter) -> None:
    meter.update(volts(0, 6, 13.0))
    meter.update(volts(10, 6, 13.0))
    running, ended = meter.reading, MeterReading(4.0, False, kilowatt_hours=0.05)
    assert running is not None

    # A message without a current came before the restored state.
    without_current = ChargeMeter()
    without_current.update(message(20, None, sampled_voltage=13000))
    without_current.restore(running)
    assert without_current.kilowatt_hours == pytest.approx(0.013)
    without_current.update(volts(20, 6, 13.0))
    assert without_current.kilowatt_hours == pytest.approx(0.026)

    # A session that had ended cannot continue the one that runs now.
    started = ChargeMeter()
    started.update(volts(20, 6, 13.0))
    started.restore(ended)
    assert (started.amp_hours, started.kilowatt_hours) == (None, None)


def test_start_seen_only_from_idle(meter: ChargeMeter) -> None:
    assert meter.start_seen is False
    meter.update(volts(0, 6, 13.0))
    assert meter.start_seen is True
    meter.update(volts(10, 6, 13.0))
    running = meter.reading
    assert running is not None

    joined = ChargeMeter()
    joined.update(volts(20, 6, 13.0))
    assert joined.start_seen is False

    # A total restored after a restart does not show the start.
    restored = ChargeMeter()
    restored.restore(running)
    restored.update(volts(20, 6, 13.0))
    assert restored.start_seen is False
    assert restored.amp_hours == pytest.approx(2)


def test_voltage_out_of_range_is_not_a_reading(meter: ChargeMeter) -> None:
    meter.update(volts(0, 6, 13.0))
    meter.update(volts(10, 6, 65.535))
    # The impossible reading counts as the last real one.
    assert meter.kilowatt_hours == pytest.approx(0.013)


def test_gap_forgets_the_start(meter: ChargeMeter) -> None:
    meter.update(volts(0, 6, 13.0))
    assert meter.start_seen is True
    meter.update(volts(40, 6, 13.0))
    assert (meter.start_seen, meter.amp_hours) == (False, None)
    meter.update(volts(41, 6, 13.0))
    meter.update(idle(100))
    assert meter.start_seen is False
    # The next charge starts from idle again.
    meter.update(volts(110, 6, 13.0))
    assert meter.start_seen is True


def test_end_after_a_gap_forgets_the_start(meter: ChargeMeter) -> None:
    meter.update(volts(0, 6, 13.0))
    meter.update(idle(60))
    assert (meter.start_seen, meter.amp_hours) == (False, None)
