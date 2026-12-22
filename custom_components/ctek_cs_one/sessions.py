"""Charging sessions and the vehicles they belong to.

A session runs from connecting a battery until it is disconnected. When it starts,
its vehicle is guessed: the vehicle chosen in advance, otherwise the vehicle of the
previous session. A guess stays unconfirmed until a person confirms it. Vehicles are
referred to by stable IDs, so renaming a vehicle keeps its history.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Final

from homeassistant.util.ulid import ulid_now

from .api import CODE_OFFLINE, ChargeRecord, ChargerState
from .meter import MAX_GAP

# Only a recent message starts a session.
START_MAX_AGE: Final = timedelta(minutes=5)
# Connecting and disconnecting the clamps can produce sessions of a few seconds.
BLIP_DURATION: Final = timedelta(minutes=1)
BLIP_CHARGE: Final = 0.01
# A record of the cloud history belongs to the session that ended this close to it.
CLOUD_MATCH: Final = timedelta(minutes=10)
# Records that end this close together come from one charge, and the largest wins.
CLOUD_CLUSTER: Final = timedelta(minutes=2)
# A session without any message for this long is over, even though its end was
# not seen.
STALE_AFTER: Final = timedelta(days=1)
# How often the time of the latest message of a running session is saved.
CHECKPOINT: Final = timedelta(minutes=10)
SESSION_LIMIT: Final = 500


class SessionEventType(StrEnum):
    """What happened to a session."""

    STARTED = "session_started"
    ENDED = "session_ended"


class Source(StrEnum):
    """Where the charge of a session comes from."""

    MEASURED = "measured"
    CLOUD = "cloud"


class UnknownSessionError(LookupError):
    """There is no such session."""


@dataclass(slots=True)
class Session:
    """One charging session."""

    session_id: str
    charger: str
    started: datetime
    last_seen: datetime
    vehicle: str | None
    confirmed: bool
    ended: datetime | None = None
    amp_hours: float | None = None
    minutes: int | None = None
    source: Source | None = None
    cloud_ended: datetime | None = None
    # Set when the end was not seen: it happened between last_seen and this time.
    # Until the cloud history tells the end, ended is last_seen and the duration
    # and the charge are unknown.
    ended_before: datetime | None = None
    # Whether the charger was seen idle right before, so that started is the real
    # start. After Home Assistant starts in the middle of a charge, it is later.
    start_seen: bool = False


@dataclass(frozen=True, slots=True)
class SessionEvent:
    """A session started or ended.

    A discarded session was too short to be a charge and is not kept.
    """

    event_type: SessionEventType
    session: Session
    discarded: bool = False


class SessionBook:
    """Sessions of all chargers of one account.

    Mutating methods set `changed` when there is something new to save.
    """

    def __init__(
        self,
        vehicles: Sequence[str],
        data: Mapping[str, Any] | None = None,
        now: datetime | None = None,
    ) -> None:
        """Initialize from the configured vehicles and the saved data.

        Without vehicles, no session is followed, so a running one is closed.
        """
        self.vehicles = list(vehicles)
        self.sessions: list[Session] = []
        self.preselected: dict[str, str] = {}
        self.changed = False
        self._checkpoints: dict[str, datetime] = {}
        if isinstance(data, Mapping):
            self._load(data)
        self._normalize(now)

    def running(self, charger: str) -> Session | None:
        """Return the running session of a charger."""
        for session in reversed(self.sessions):
            if session.charger == charger and session.ended is None:
                return session
        return None

    def current_vehicle(self, charger: str) -> str | None:
        """Return the vehicle on the charger, or the one for the next session."""
        if (running := self.running(charger)) is not None:
            return running.vehicle
        return self.preselected.get(charger) or self._guess(charger)

    def observe(
        self,
        charger: str,
        state: ChargerState,
        amp_hours: float | None,
        now: datetime,
    ) -> SessionEvent | None:
        """Process a live message. Return the event it causes, if any."""
        if state.code == CODE_OFFLINE or state.session_active is None:
            # The charger may go on charging. Only a clear answer counts.
            return None
        # A time from the future would stretch the session.
        at = min(state.timestamp or now, now)
        running = self.running(charger)
        if not state.session_active:
            if running is None:
                return None
            return self._end(running, max(at, running.last_seen), amp_hours)
        if running is None:
            # After a reconnect the service repeats the last message.
            if now - at > START_MAX_AGE:
                return None
            # The meter counts from zero only when it has seen the start.
            return self._start(charger, at, start_seen=amp_hours is not None)
        self._continue(running, at)
        return None

    def choose(self, charger: str, vehicle: str) -> None:
        """Set the vehicle of the running session, or of the next one."""
        self._check_vehicle(vehicle)
        if (running := self.running(charger)) is not None:
            running.vehicle = vehicle
            running.confirmed = True
        else:
            self.preselected[charger] = vehicle
        self.changed = True

    def assign(
        self, charger: str, vehicle: str, session_id: str | None = None
    ) -> Session:
        """Set the vehicle of a session, by default the latest one."""
        self._check_vehicle(vehicle)
        for session in reversed(self.sessions):
            if session.charger == charger and session_id in (
                None,
                session.session_id,
            ):
                break
        else:
            raise UnknownSessionError(session_id)
        session.vehicle = vehicle
        session.confirmed = True
        self.changed = True
        return session

    def reconcile(self, charger: str, records: Iterable[ChargeRecord]) -> None:
        """Take the charge of finished sessions from the cloud history.

        The history is the charger's own figure and also covers sessions whose
        start Home Assistant missed. Each record goes to the session that ended
        closest to it. Disconnecting the clamps can add records of almost no
        charge right next to the real one, so within such a cluster the largest
        record wins.
        """
        used = {
            session.cloud_ended
            for session in self.sessions
            if session.charger == charger and session.cloud_ended is not None
        }
        available = [record for record in records if record.ended not in used]
        sessions = [session for session in self.sessions if session.charger == charger]
        windows: dict[int, _Window] = {}
        pairs: list[tuple[timedelta, int, ChargeRecord]] = []
        for index, session in enumerate(sessions):
            if (ended := session.ended) is None or session.source is Source.CLOUD:
                continue
            windows[index] = window = _Window.of(
                session,
                ended,
                next((later.started for later in sessions[index + 1 :]), None),
            )
            pairs.extend(
                (distance, index, record)
                for record in available
                if (distance := window.distance(record)) is not None
            )
        pairs.sort(key=lambda pair: (pair[0], pair[1]))
        taken: set[int] = set()
        for _, index, record in pairs:
            if index in taken or record not in available:
                continue
            window = windows[index]
            best = max(
                (
                    other
                    for other in available
                    if abs(other.ended - record.ended) <= CLOUD_CLUSTER
                    and window.distance(other) is not None
                ),
                key=lambda other: (other.amp_hours, -abs(other.ended - record.ended)),
            )
            available.remove(best)
            taken.add(index)
            session = sessions[index]
            if session.ended_before is not None:
                # Only the cloud knows when a session ended that was not followed
                # to its end.
                session.ended = best.ended
                session.ended_before = None
            session.amp_hours = best.amp_hours
            session.minutes = best.minutes
            session.source = Source.CLOUD
            session.cloud_ended = best.ended
            self.changed = True

    def ended_sessions(self, vehicle: str, since: datetime) -> list[Session]:
        """Return the finished sessions of a vehicle that ended after a time."""
        return [
            session
            for session in self.sessions
            if session.vehicle == vehicle
            and session.ended is not None
            and session.ended >= since
        ]

    def last_ended(self, vehicle: str) -> datetime | None:
        """Return when the latest finished session of a vehicle ended."""
        return max(
            (
                session.ended
                for session in self.sessions
                if session.vehicle == vehicle and session.ended is not None
            ),
            default=None,
        )

    def as_dict(self) -> dict[str, Any]:
        """Return a form that can be saved as JSON."""
        return {
            "sessions": [_dump(session) for session in self.sessions],
            "preselected": dict(self.preselected),
        }

    def _start(self, charger: str, at: datetime, start_seen: bool) -> SessionEvent:
        vehicle = self.preselected.pop(charger, None)
        preselected = vehicle is not None
        if vehicle is None:
            vehicle = self._guess(charger)
        session = Session(
            session_id=ulid_now(),
            charger=charger,
            started=at,
            last_seen=at,
            vehicle=vehicle,
            # With a single vehicle there is nothing to ask.
            confirmed=preselected or len(self.vehicles) == 1,
            start_seen=start_seen,
        )
        self.sessions.append(session)
        del self.sessions[:-SESSION_LIMIT]
        self.changed = True
        return SessionEvent(SessionEventType.STARTED, replace(session))

    def _continue(self, session: Session, at: datetime) -> None:
        if at <= session.last_seen:
            return
        if (
            session.confirmed
            and len(self.vehicles) > 1
            and at - session.last_seen > MAX_GAP
        ):
            # Without data for so long, the vehicle may have been swapped.
            session.confirmed = False
            self.changed = True
        session.last_seen = at
        checkpoint = self._checkpoints.get(session.session_id, session.started)
        if at - checkpoint >= CHECKPOINT:
            self._checkpoints[session.session_id] = at
            self.changed = True

    def _end(
        self, session: Session, at: datetime, amp_hours: float | None
    ) -> SessionEvent:
        if at - session.last_seen > MAX_GAP:
            # The session ended somewhere in the gap, and the meter has only seen
            # a part of it.
            self._close(session, at)
            return SessionEvent(SessionEventType.ENDED, replace(session))
        session.ended = at
        session.minutes = int((at - session.started).total_seconds() // 60)
        if amp_hours is not None:
            session.amp_hours = round(amp_hours, 3)
            session.source = Source.MEASURED
        self._checkpoints.pop(session.session_id, None)
        self.changed = True
        if at - session.started >= BLIP_DURATION or (amp_hours or 0) >= BLIP_CHARGE:
            return SessionEvent(SessionEventType.ENDED, replace(session))
        # Not a charge. A choice made for it applies to the next session.
        self.sessions.remove(session)
        if session.confirmed and session.vehicle and len(self.vehicles) > 1:
            self.preselected.setdefault(session.charger, session.vehicle)
        return SessionEvent(SessionEventType.ENDED, replace(session), discarded=True)

    def _close(self, session: Session, noticed: datetime) -> None:
        """End a session whose end was not seen. The cloud history may tell it."""
        session.ended = session.last_seen
        session.ended_before = max(noticed, session.last_seen)
        session.minutes = None
        session.amp_hours = None
        session.source = None
        self._checkpoints.pop(session.session_id, None)
        self.changed = True

    def _guess(self, charger: str, skip: Session | None = None) -> str | None:
        """Return the vehicle of the last session, preferably on this charger."""
        fallback: str | None = None
        for session in reversed(self.sessions):
            if session is skip or session.vehicle not in self.vehicles:
                continue
            if session.charger == charger:
                return session.vehicle
            fallback = fallback or session.vehicle
        return fallback or next(iter(self.vehicles), None)

    def _check_vehicle(self, vehicle: str) -> None:
        if vehicle not in self.vehicles:
            raise KeyError(vehicle)

    def _load(self, data: Mapping[str, Any]) -> None:
        raw_sessions = data.get("sessions")
        for raw in raw_sessions if isinstance(raw_sessions, list) else ():
            if (session := _parse(raw)) is not None:
                self.sessions.append(session)
        del self.sessions[:-SESSION_LIMIT]
        preselected = data.get("preselected")
        if isinstance(preselected, Mapping):
            self.preselected = {
                str(charger): vehicle
                for charger, vehicle in preselected.items()
                if isinstance(vehicle, str)
            }

    def _normalize(self, now: datetime | None) -> None:
        """Adapt the saved data to the vehicles that exist now."""
        self.preselected = {
            charger: vehicle
            for charger, vehicle in self.preselected.items()
            if vehicle in self.vehicles
        }
        for session in self.sessions:
            if session.ended is not None:
                continue
            if not self.vehicles or (
                now is not None and now - session.last_seen > STALE_AFTER
            ):
                # Nobody followed the session, so its end is not known.
                self._close(session, now or session.last_seen)
                continue
            if session.vehicle not in self.vehicles:
                session.vehicle = self._guess(session.charger, skip=session)
                session.confirmed = False
            if len(self.vehicles) == 1:
                session.confirmed = True


def _dump(session: Session) -> dict[str, Any]:
    return {
        "id": session.session_id,
        "charger": session.charger,
        "started": session.started.isoformat(),
        "last_seen": session.last_seen.isoformat(),
        "ended": _iso(session.ended),
        "vehicle": session.vehicle,
        "confirmed": session.confirmed,
        "amp_hours": session.amp_hours,
        "minutes": session.minutes,
        "source": session.source,
        "cloud_ended": _iso(session.cloud_ended),
        "ended_before": _iso(session.ended_before),
        "start_seen": session.start_seen,
    }


def _parse(raw: Any) -> Session | None:
    """Read a saved session. Return None if it cannot be used."""
    if not isinstance(raw, Mapping):
        return None
    try:
        if (started := _time(raw["started"])) is None:
            return None
        session = Session(
            session_id=str(raw["id"]),
            charger=str(raw["charger"]),
            started=started,
            last_seen=_time(raw.get("last_seen")) or started,
            vehicle=raw.get("vehicle") if isinstance(raw.get("vehicle"), str) else None,
            confirmed=raw.get("confirmed") is True,
            ended=_time(raw.get("ended")),
            amp_hours=_float(raw.get("amp_hours")),
            minutes=_int(raw.get("minutes")),
            source=Source(raw["source"]) if raw.get("source") else None,
            cloud_ended=_time(raw.get("cloud_ended")),
            ended_before=_time(raw.get("ended_before")),
            start_seen=raw.get("start_seen") is True,
        )
    except KeyError, TypeError, ValueError:
        return None
    return session


@dataclass(frozen=True, slots=True)
class _Window:
    """Where the end of a session lies and which cloud records can be its own."""

    # The earliest and latest end of the session.
    earliest: datetime
    latest: datetime
    # The bounds for the end of its record.
    lowest: datetime
    highest: datetime
    # A record that started clearly before this is another charge.
    first_start: datetime | None

    @classmethod
    def of(
        cls, session: Session, ended: datetime, next_start: datetime | None
    ) -> _Window:
        """Return the window of a finished session."""
        latest = session.ended_before or ended
        highest = latest + CLOUD_MATCH
        if session.ended_before is not None and next_start is not None:
            # A record that ends after the next session started belongs to that one.
            highest = min(highest, next_start)
        return cls(
            earliest=ended,
            latest=latest,
            # A record that ended before the session started is an earlier charge.
            lowest=max(ended - CLOUD_MATCH, session.started),
            highest=highest,
            first_start=session.started - CLOUD_MATCH if session.start_seen else None,
        )

    def distance(self, record: ChargeRecord) -> timedelta | None:
        """Return how far a record ends from the session, or None if it cannot match."""
        if not self.lowest <= record.ended <= self.highest:
            return None
        if (
            self.first_start is not None
            and record.ended - timedelta(minutes=record.minutes) < self.first_start
        ):
            return None
        if record.ended < self.earliest:
            return self.earliest - record.ended
        return max(record.ended - self.latest, timedelta(0))


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _time(value: Any) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError(value)
    return parsed.astimezone(UTC)


def _float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    return float(value)


def _int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    return int(value)
