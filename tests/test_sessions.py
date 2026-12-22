"""Tests of the sessions and their vehicles."""

from datetime import UTC, datetime, timedelta
import json

import pytest

from custom_components.ctek_cs_one.api import ChargeRecord, ChargerState, parse_state
from custom_components.ctek_cs_one.sessions import (
    SESSION_LIMIT,
    STALE_AFTER,
    SessionBook,
    SessionEventType,
    Source,
    UnknownSessionError,
)

from .fake_cloud import idle_state, state

START = datetime(2026, 12, 4, 9, tzinfo=UTC)
CHARGER = "TEST-0001"
OTHER = "TEST-0002"
FAMILY, CAMPER, GUEST = "family", "camper", "guest"


def parsed(raw: dict[str, object]) -> ChargerState:
    result = parse_state(json.dumps(raw))
    assert result is not None
    return result


def at(minutes: float) -> datetime:
    return START + timedelta(minutes=minutes)


def active(minutes: float) -> ChargerState:
    return parsed(state(timestamp=at(minutes).isoformat()))


def idle(minutes: float) -> ChargerState:
    return parsed(idle_state(timestamp=at(minutes).isoformat()))


def charge(
    book: SessionBook,
    start: float,
    end: float,
    amp_hours: float | None = 5.0,
    charger: str = CHARGER,
) -> str:
    """Run a whole session and return its ID."""
    event = book.observe(charger, active(start), None, at(start))
    assert event is not None
    assert event.event_type is SessionEventType.STARTED
    follow(book, start, end, charger)
    ended = book.observe(charger, idle(end), amp_hours, at(end))
    assert ended is not None
    assert ended.event_type is SessionEventType.ENDED
    return event.session.session_id


def follow(book: SessionBook, start: float, end: float, charger: str = CHARGER) -> None:
    """Send the messages of a running session, without a gap."""
    minutes = start + 15
    while minutes < end:
        assert book.observe(charger, active(minutes), None, at(minutes)) is None
        minutes += 15


@pytest.fixture
def book() -> SessionBook:
    return SessionBook([FAMILY, CAMPER, GUEST])


def test_first_session_guesses_the_first_vehicle(book: SessionBook) -> None:
    assert book.current_vehicle(CHARGER) == FAMILY
    event = book.observe(CHARGER, active(0), None, at(0))
    assert event is not None
    assert event.session.vehicle == FAMILY
    assert event.session.confirmed is False
    assert book.changed


def test_session_guesses_the_previous_vehicle(book: SessionBook) -> None:
    session_id = charge(book, 0, 60)
    book.assign(CHARGER, CAMPER, session_id)
    event = book.observe(CHARGER, active(120), None, at(120))
    assert event is not None
    assert event.session.vehicle == CAMPER
    assert event.session.confirmed is False


def test_other_charger_is_the_fallback(book: SessionBook) -> None:
    session_id = charge(book, 0, 60, charger=OTHER)
    book.assign(OTHER, GUEST, session_id)
    assert book.current_vehicle(CHARGER) == GUEST
    charge(book, 70, 100)
    book.assign(CHARGER, CAMPER)
    # The charger's own previous session counts first.
    assert book.current_vehicle(CHARGER) == CAMPER
    assert book.current_vehicle(OTHER) == GUEST


def test_preselected_vehicle_is_confirmed_and_used_once(book: SessionBook) -> None:
    book.choose(CHARGER, CAMPER)
    assert book.current_vehicle(CHARGER) == CAMPER
    event = book.observe(CHARGER, active(0), None, at(0))
    assert event is not None
    assert (event.session.vehicle, event.session.confirmed) == (CAMPER, True)
    book.observe(CHARGER, idle(60), 4.0, at(60))
    event = book.observe(CHARGER, active(90), None, at(90))
    assert event is not None
    assert (event.session.vehicle, event.session.confirmed) == (CAMPER, False)


def test_choosing_confirms_the_running_session(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    book.choose(CHARGER, GUEST)
    running = book.running(CHARGER)
    assert running is not None
    assert (running.vehicle, running.confirmed) == (GUEST, True)
    assert book.preselected == {}


def test_single_vehicle_needs_no_confirmation() -> None:
    book = SessionBook([FAMILY])
    event = book.observe(CHARGER, active(0), None, at(0))
    assert event is not None
    assert event.session.confirmed is True
    # Nor after a long gap.
    book.observe(CHARGER, active(120), None, at(120))
    running = book.running(CHARGER)
    assert running is not None
    assert running.confirmed is True


def test_end_records_the_charge(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    follow(book, 0, 95)
    event = book.observe(CHARGER, idle(95.5), 6.12345, at(96))
    assert event is not None
    session = event.session
    assert session.ended == at(95.5)
    assert session.minutes == 95
    assert session.amp_hours == 6.123
    assert session.source is Source.MEASURED
    assert book.running(CHARGER) is None
    assert book.ended_sessions(FAMILY, START) == [book.sessions[0]]
    assert book.last_ended(FAMILY) == at(95.5)
    assert book.last_ended(CAMPER) is None


def test_unknown_charge_stays_unknown(book: SessionBook) -> None:
    charge(book, 0, 60, amp_hours=None)
    assert book.sessions[0].amp_hours is None
    assert book.sessions[0].source is None


def test_messages_without_an_answer_are_ignored(book: SessionBook) -> None:
    offline = parsed(idle_state(code=-1, timestamp=at(0).isoformat()))
    assert book.observe(CHARGER, offline, None, at(0)) is None
    unknown = parsed(state(session_started=None, timestamp=at(0).isoformat()))
    assert book.observe(CHARGER, unknown, None, at(0)) is None
    assert book.observe(CHARGER, idle(0), None, at(0)) is None
    assert not book.sessions
    assert not book.changed


def test_old_message_does_not_start_a_session(book: SessionBook) -> None:
    assert book.observe(CHARGER, active(0), None, at(6)) is None
    assert book.observe(CHARGER, active(5), None, at(6)) is not None


def test_message_without_time_uses_the_time_of_arrival(book: SessionBook) -> None:
    message = parsed(state(timestamp=None))
    event = book.observe(CHARGER, message, None, at(3))
    assert event is not None
    assert event.session.started == at(3)


def test_blip_is_not_a_session(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    event = book.observe(CHARGER, idle(0.5), 0.0, at(0.5))
    assert event is not None
    assert event.event_type is SessionEventType.ENDED
    # The event tells that its ID leads nowhere.
    assert event.discarded is True
    assert book.sessions == []
    charge(book, 10, 60)
    book.observe(CHARGER, active(70), None, at(70))
    follow(book, 70, 100)
    ended = book.observe(CHARGER, idle(100), 3.0, at(100))
    assert ended is not None
    assert ended.discarded is False


def test_choice_for_a_blip_applies_to_the_next_session(book: SessionBook) -> None:
    book.choose(CHARGER, CAMPER)
    book.observe(CHARGER, active(0), None, at(0))
    book.observe(CHARGER, idle(0.2), None, at(0.2))
    assert book.preselected == {CHARGER: CAMPER}
    # An unconfirmed guess is not kept.
    book.preselected.clear()
    book.observe(CHARGER, active(1), None, at(1))
    book.observe(CHARGER, idle(1.2), None, at(1.2))
    assert book.preselected == {}


def test_long_gap_asks_again(book: SessionBook) -> None:
    book.choose(CHARGER, CAMPER)
    book.observe(CHARGER, active(0), None, at(0))
    book.changed = False
    book.observe(CHARGER, active(20), None, at(20))
    running = book.running(CHARGER)
    assert running is not None
    assert running.confirmed is True
    book.observe(CHARGER, active(51), None, at(51))
    assert running.confirmed is False
    assert running.vehicle == CAMPER
    assert book.changed


def test_repeated_message_changes_nothing(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    book.observe(CHARGER, active(5), None, at(5))
    book.changed = False
    book.observe(CHARGER, active(5), None, at(6))
    book.observe(CHARGER, active(3), None, at(6))
    running = book.running(CHARGER)
    assert running is not None
    assert running.last_seen == at(5)
    assert not book.changed


def test_running_session_is_saved_now_and_then(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    book.changed = False
    book.observe(CHARGER, active(5), None, at(5))
    assert not book.changed
    book.observe(CHARGER, active(10), None, at(10))
    assert book.changed
    book.changed = False
    book.observe(CHARGER, active(15), None, at(15))
    assert not book.changed


def test_assign(book: SessionBook) -> None:
    first = charge(book, 0, 60)
    charge(book, 100, 160)
    assert book.assign(CHARGER, GUEST).session_id != first
    assert book.assign(CHARGER, CAMPER, first).vehicle == CAMPER
    assert book.sessions[0].confirmed is True
    with pytest.raises(UnknownSessionError):
        book.assign(CHARGER, CAMPER, "missing")
    with pytest.raises(UnknownSessionError):
        book.assign(OTHER, CAMPER)
    with pytest.raises(KeyError):
        book.assign(CHARGER, "removed")
    with pytest.raises(KeyError):
        book.choose(CHARGER, "removed")


def test_cloud_history_replaces_the_measurement(book: SessionBook) -> None:
    first = charge(book, 0, 60, amp_hours=4.0)
    second = charge(book, 62, 120, amp_hours=None)
    third = charge(book, 300, 400, amp_hours=1.0)
    book.changed = False
    records = [
        ChargeRecord(at(61), 61, 4.2),
        # A zero record next to the real one, as disconnecting the clamps creates.
        ChargeRecord(at(61.1), 0, 0.0),
        ChargeRecord(at(121), 58, 3.3),
        ChargeRecord(at(200), 50, 9.9),
    ]
    book.reconcile(CHARGER, records)
    sessions = {session.session_id: session for session in book.sessions}
    assert (sessions[first].amp_hours, sessions[first].source) == (4.2, Source.CLOUD)
    assert sessions[first].minutes == 61
    assert sessions[second].amp_hours == 3.3
    assert sessions[third].source is Source.MEASURED
    assert book.changed
    # A record is used once, and a matched session keeps its figure.
    book.changed = False
    book.reconcile(CHARGER, [*records, ChargeRecord(at(60), 60, 8.0)])
    assert sessions[first].amp_hours == 4.2
    assert not book.changed
    book.reconcile(OTHER, records)
    assert not book.changed


def test_saved_and_loaded(book: SessionBook) -> None:
    charge(book, 0, 60)
    book.reconcile(CHARGER, [ChargeRecord(at(60), 60, 5.5)])
    book.observe(CHARGER, active(100), None, at(100))
    book.choose(OTHER, GUEST)
    data = json.loads(json.dumps(book.as_dict()))
    loaded = SessionBook([FAMILY, CAMPER, GUEST], data)
    assert loaded.sessions == book.sessions
    assert loaded.preselected == {OTHER: GUEST}
    assert not loaded.changed


def test_removed_vehicle(book: SessionBook) -> None:
    first = charge(book, 0, 60)
    book.assign(CHARGER, CAMPER, first)
    book.observe(CHARGER, active(100), None, at(100))
    book.choose(CHARGER, CAMPER)
    book.choose(OTHER, CAMPER)
    loaded = SessionBook([FAMILY, GUEST], book.as_dict())
    assert loaded.preselected == {}
    running = loaded.running(CHARGER)
    assert running is not None
    assert (running.vehicle, running.confirmed) == (FAMILY, False)
    # The history keeps the ID, so the vehicle can be assigned again.
    assert loaded.sessions[0].vehicle == CAMPER
    alone = SessionBook([GUEST], book.as_dict())
    running = alone.running(CHARGER)
    assert running is not None
    assert (running.vehicle, running.confirmed) == (GUEST, True)


def test_no_vehicles() -> None:
    assert SessionBook([]).current_vehicle(CHARGER) is None


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {"sessions": "nonsense", "preselected": []},
        {"sessions": [1, {}, {"id": "x", "charger": CHARGER, "started": None}]},
        {"sessions": [{"id": "x", "charger": CHARGER, "started": "2026-12-04T09:00"}]},
        {"sessions": [{"id": "x", "charger": CHARGER, "started": "yesterday"}]},
        {
            "sessions": [
                {
                    "id": "x",
                    "charger": CHARGER,
                    "started": START.isoformat(),
                    "amp_hours": "much",
                }
            ]
        },
    ],
)
def test_damaged_data_is_skipped(data: object) -> None:
    book = SessionBook([FAMILY], data)  # type: ignore[arg-type]
    assert book.sessions == []


def test_saved_values_are_checked() -> None:
    data = {
        "sessions": [
            {
                "id": 7,
                "charger": CHARGER,
                "started": START.isoformat(),
                "vehicle": 3,
                "confirmed": "yes",
                "amp_hours": True,
                "minutes": False,
                "ended": at(5).isoformat(),
            }
        ],
        "preselected": {CHARGER: 1, OTHER: FAMILY},
    }
    book = SessionBook([FAMILY], data)
    (session,) = book.sessions
    assert session.session_id == "7"
    assert session.last_seen == START
    assert session.vehicle is None
    assert session.confirmed is False
    assert session.amp_hours is None
    assert session.minutes is None
    assert book.preselected == {OTHER: FAMILY}


def test_number_of_sessions_is_limited(book: SessionBook) -> None:
    for number in range(SESSION_LIMIT + 3):
        charge(book, number * 10, number * 10 + 5)
    assert len(book.sessions) == SESSION_LIMIT
    data = book.as_dict()
    data["sessions"] *= 2
    assert len(SessionBook([FAMILY], data).sessions) == SESSION_LIMIT


def test_end_after_a_gap_is_not_known(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    follow(book, 0, 30)
    # The charger was silent and then reports the charge over. The meter has
    # seen only a part of it.
    event = book.observe(CHARGER, idle(100), 2.0, at(100))
    assert event is not None
    session = event.session
    assert (session.ended, session.ended_before) == (at(15), at(100))
    assert (session.minutes, session.amp_hours, session.source) == (None, None, None)
    assert event.discarded is False
    assert book.running(CHARGER) is None
    assert book.last_ended(FAMILY) == at(15)

    # Only a record that ends within the gap belongs to it, and it tells the end.
    book.reconcile(
        CHARGER,
        [ChargeRecord(at(2), 2, 0.1), ChargeRecord(at(115), 115, 9.0)],
    )
    assert book.sessions[0].ended_before == at(100)
    book.reconcile(CHARGER, [ChargeRecord(at(70), 70, 6.0)])
    saved = book.sessions[0]
    assert (saved.ended, saved.ended_before) == (at(70), None)
    assert (saved.minutes, saved.amp_hours, saved.source) == (70, 6.0, Source.CLOUD)
    assert saved.cloud_ended == at(70)


def test_end_just_within_the_gap_is_measured(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    follow(book, 0, 30)
    event = book.observe(CHARGER, idle(45), 2.0, at(45))
    assert event is not None
    assert (event.session.ended, event.session.ended_before) == (at(45), None)
    assert event.session.source is Source.MEASURED


def test_record_of_the_next_charge_is_not_taken(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    follow(book, 0, 30)
    book.observe(CHARGER, idle(200), None, at(200))
    second = charge(book, 205, 260, amp_hours=None)
    # The record ends after the next charge started, so it is that charge's.
    book.reconcile(CHARGER, [ChargeRecord(at(259), 54, 4.0)])
    sessions = {session.session_id: session for session in book.sessions}
    assert sessions[second].amp_hours == 4.0
    assert book.sessions[0].source is None
    assert book.sessions[0].ended_before == at(200)


def test_records_go_to_the_closest_charge(book: SessionBook) -> None:
    first = charge(book, 0, 60, amp_hours=None)
    second = charge(book, 61, 68, amp_hours=None)
    book.reconcile(
        CHARGER,
        [
            # A clamp record right next to the real one of the first charge.
            ChargeRecord(at(60.4), 0, 0.0),
            ChargeRecord(at(60.3), 60, 1.0),
            ChargeRecord(at(68.2), 7, 9.0),
        ],
    )
    sessions = {session.session_id: session for session in book.sessions}
    # The largest record within ten minutes would be wrong for the first charge.
    assert sessions[first].amp_hours == 1.0
    assert sessions[second].amp_hours == 9.0


def test_time_from_the_future_is_now(book: SessionBook) -> None:
    event = book.observe(CHARGER, active(600), None, at(0))
    assert event is not None
    assert event.session.started == at(0)
    book.observe(CHARGER, active(900), None, at(10))
    running = book.running(CHARGER)
    assert running is not None
    assert running.last_seen == at(10)
    event = book.observe(CHARGER, idle(900), 1.0, at(20))
    assert event is not None
    assert (event.session.ended, event.session.minutes) == (at(20), 20)


def test_old_running_session_is_closed_on_load(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    follow(book, 0, 20)
    data = json.loads(json.dumps(book.as_dict()))

    recent = SessionBook([FAMILY, CAMPER], data, at(15) + STALE_AFTER)
    assert recent.running(CHARGER) is not None
    assert not recent.changed

    later = at(15) + STALE_AFTER + timedelta(minutes=1)
    loaded = SessionBook([FAMILY, CAMPER], data, later)
    assert loaded.running(CHARGER) is None
    assert loaded.changed
    (session,) = loaded.sessions
    assert (session.ended, session.ended_before) == (at(15), later)
    assert session.minutes is None
    # The cloud can still tell the end, and what is saved survives a restart.
    again = SessionBook([FAMILY], json.loads(json.dumps(loaded.as_dict())), later)
    assert again.sessions == loaded.sessions
    assert not again.changed
    again.reconcile(CHARGER, [ChargeRecord(at(80), 80, 7.0)])
    assert (again.sessions[0].ended, again.sessions[0].minutes) == (at(80), 80)


def test_running_session_is_closed_without_vehicles(book: SessionBook) -> None:
    book.observe(CHARGER, active(0), None, at(0))
    book.choose(OTHER, CAMPER)
    loaded = SessionBook([], book.as_dict(), at(5))
    assert loaded.running(CHARGER) is None
    assert loaded.changed
    assert loaded.preselected == {}
    assert (loaded.sessions[0].ended, loaded.sessions[0].ended_before) == (
        at(0),
        at(5),
    )
    # Without a time, the end is the last message.
    assert SessionBook([], book.as_dict()).sessions[0].ended_before == at(0)


def test_record_of_an_earlier_charge_is_not_taken(book: SessionBook) -> None:
    # The previous vehicle was unclamped at 12:00:06, which Home Assistant missed.
    # The next one was connected at 12:02, and then the charger went silent.
    event = book.observe(CHARGER, active(182), 0.0, at(182))
    assert event is not None
    assert event.session.start_seen is True
    book.observe(CHARGER, idle(400), None, at(400))
    earlier = ChargeRecord(at(180.1), 120, 8.0)
    # Ends after the start, but started two hours before it: another charge.
    overlapping = ChargeRecord(at(185), 120, 0.2)
    book.reconcile(CHARGER, [earlier, overlapping])
    (session,) = book.sessions
    assert session.source is None
    book.reconcile(CHARGER, [earlier, overlapping, ChargeRecord(at(300), 118, 9.5)])
    assert (session.ended, session.minutes, session.amp_hours) == (at(300), 118, 9.5)
    loaded = SessionBook([FAMILY], json.loads(json.dumps(book.as_dict())))
    assert loaded.sessions[0].start_seen is True


def test_start_not_seen_takes_the_whole_charge(book: SessionBook) -> None:
    # Home Assistant started in the middle of a charge, so the cloud record
    # started long before the session that Home Assistant knows.
    event = book.observe(CHARGER, active(182), None, at(182))
    assert event is not None
    assert event.session.start_seen is False
    follow(book, 182, 240)
    book.observe(CHARGER, idle(240), None, at(240))
    book.reconcile(CHARGER, [ChargeRecord(at(240.5), 200, 12.0)])
    assert book.sessions[0].amp_hours == 12.0
