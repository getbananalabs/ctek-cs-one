"""Charging sessions and the vehicles they belong to.

A session runs from connecting a battery until it is disconnected. When it starts,
its vehicle is guessed: the vehicle chosen in advance, otherwise the vehicle of the
previous session. A guess stays unconfirmed until a person confirms it. Vehicles are
referred to by stable IDs, so renaming a vehicle keeps its history.

Each session also keeps facts that a dashboard needs long after the recorder has
dropped the readings: the battery voltage when it was connected and when it was
disconnected, the energy delivered and the furthest charging phase.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Final, NamedTuple

from homeassistant.util.ulid import ulid_now, ulid_to_bytes_or_none

from .api import CODE_OFFLINE, ChargeRecord, ChargerState
from .meter import MAX_GAP, valid_voltage
from .phase import Phase

# Only a recent message starts a session.
START_MAX_AGE: Final = timedelta(minutes=5)
# Connecting and disconnecting the clamps can produce sessions of a few seconds.
BLIP_DURATION: Final = timedelta(minutes=1)
BLIP_CHARGE: Final = 0.01
# A record of the cloud history belongs to the session that started this close to
# it, or, when the start was not seen, that ended this close to it.
CLOUD_MATCH: Final = timedelta(minutes=10)
# Records this close together come from one charge, and the largest wins.
CLOUD_CLUSTER: Final = timedelta(minutes=2)
# A session without any message for this long is over, even though its end was
# not seen.
STALE_AFTER: Final = timedelta(days=1)
# How often the time of the latest message of a running session is saved.
CHECKPOINT: Final = timedelta(minutes=10)
SESSION_LIMIT: Final = 500
# The resting voltage of the battery is the lowest one this soon after connecting,
# before the charger lifts it.
CONNECT_WINDOW: Final = timedelta(minutes=2)
# A reading under charge is not the resting voltage. The battery check right
# after connecting draws almost no current. An unknown phase says nothing.
CONNECT_MAX_CURRENT: Final = 0.5
CONNECT_PHASES: Final = (Phase.IDLE, Phase.STARTING)
# Average voltage of a charge, for the energy of a charge that was not measured.
NOMINAL_VOLTAGE: Final = 13.6
# A measured energy is scaled to the cloud figure only when the measurement is
# large enough and agrees with it, and its average voltage is plausible.
SCALE_MIN_CHARGE: Final = 0.1
SCALE_MIN_RATIO: Final = 0.5
SCALE_MAX_RATIO: Final = 2.0
AVERAGE_MIN_VOLTAGE: Final = 10.0
AVERAGE_MAX_VOLTAGE: Final = 16.0
# The phases in the order a charge goes through them.
PHASE_ORDER: Final = (
    Phase.IDLE,
    Phase.STARTING,
    Phase.BULK,
    Phase.ABSORPTION,
    Phase.FLOAT,
)
# Fields that saved data of minor version 1 (release 0.2.0) does not have.
FACTS: Final = (
    "kilowatt_hours",
    "energy_estimated",
    "connect_voltage",
    "disconnect_voltage",
    "top_phase",
)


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
    # Start of the cloud record that gave the charge. It identifies the record.
    cloud_started: datetime | None = None
    # Set when the end was not seen: it happened between last_seen and this time.
    # Until the cloud history tells the end, ended is last_seen and the duration
    # and the charge are unknown.
    ended_before: datetime | None = None
    # Whether the charger was seen idle right before, so that started is the real
    # start. After Home Assistant starts in the middle of a charge, it is later.
    start_seen: bool = False
    # Energy in kWh. Estimated when it does not rest on measured voltages.
    kilowatt_hours: float | None = None
    energy_estimated: bool | None = None
    # Lowest voltage within CONNECT_WINDOW of a start that was seen, and the last
    # voltage before an end that was seen. While the session runs, the latest one.
    connect_voltage: float | None = None
    disconnect_voltage: float | None = None
    # Furthest phase seen. A charge that reached float is complete.
    top_phase: Phase | None = None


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
        *,
        kilowatt_hours: float | None = None,
        phase: Phase | None = None,
        start_seen: bool | None = None,
    ) -> SessionEvent | None:
        """Process a live message. Return the event it causes, if any.

        The totals and the phase are those of the meter and the phase tracker
        after this message. start_seen tells whether the meter saw the charger go
        from idle to charging; without it, a known total stands for that.
        """
        if state.code == CODE_OFFLINE or state.session_active is None:
            # The charger may go on charging. Only a clear answer counts.
            return None
        # A time from the future would stretch the session.
        at = min(state.timestamp or now, now)
        running = self.running(charger)
        if not state.session_active:
            if running is None:
                return None
            return self._end(
                running, max(at, running.last_seen), amp_hours, kilowatt_hours
            )
        if running is None:
            # After a reconnect the service repeats the last message.
            if now - at > START_MAX_AGE:
                return None
            # The meter counts from zero only when it has seen the start.
            if start_seen is None:
                start_seen = amp_hours is not None
            session = self._start(charger, at, start_seen=start_seen)
            self._record(session, state, at, phase)
            return SessionEvent(SessionEventType.STARTED, replace(session))
        if self._continue(running, at):
            self._record(running, state, at, phase)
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
        start or end Home Assistant missed. A record tells the start of a charge
        and its duration. It goes to the session that started closest to it, or,
        when Home Assistant did not see the start, to the session that ended
        closest to its end. Touching the clamps can add records of almost no
        charge right next to the real one, so within such a cluster the largest
        record wins.
        """
        used = {
            session.cloud_started
            for session in self.sessions
            if session.charger == charger and session.cloud_started is not None
        }
        # A record of nothing, shorter than a minute, comes from touching the
        # clamps. A session that is kept is longer or charged more, so such a
        # record is never its own, even when it lies closer than the real one.
        available = [
            record
            for record in records
            if record.started not in used and not _blip(record)
        ]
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
            key = window.key(record)
            best = max(
                (
                    other
                    for other in available
                    if abs(window.key(other) - key) <= CLOUD_CLUSTER
                    and window.distance(other) is not None
                ),
                key=lambda other: (other.amp_hours, -abs(window.key(other) - key)),
            )
            available.remove(best)
            taken.add(index)
            session = sessions[index]
            if session.ended_before is not None:
                # Only the cloud knows when a session ended that was not followed
                # to its end.
                session.ended = max(best.ended, session.last_seen)
                session.ended_before = None
            if not session.start_seen and best.started < session.started:
                # Home Assistant joined a charge that had started before.
                session.started = best.started
            session.kilowatt_hours, session.energy_estimated = _cloud_energy(
                session, best.amp_hours
            )
            session.amp_hours = best.amp_hours
            session.minutes = best.minutes
            session.source = Source.CLOUD
            session.cloud_started = best.started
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

    def _start(self, charger: str, at: datetime, start_seen: bool) -> Session:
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
        return session

    def _continue(self, session: Session, at: datetime) -> bool:
        """Follow a running session. Return False for a repeated message."""
        if at <= session.last_seen:
            return False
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
        return True

    def _record(
        self, session: Session, state: ChargerState, at: datetime, phase: Phase | None
    ) -> None:
        """Keep the voltages and the phase of a message of a running session.

        The voltage at the end changes with every message and is saved with the
        checkpoints. The rest changes a few times per session and is saved at once.
        """
        if (voltage := valid_voltage(state.voltage)) is not None:
            session.disconnect_voltage = voltage
            resting = phase in CONNECT_PHASES or (
                state.current is not None and state.current < CONNECT_MAX_CURRENT
            )
            if (
                session.start_seen
                and resting
                and at - session.started <= CONNECT_WINDOW
                and (
                    session.connect_voltage is None or voltage < session.connect_voltage
                )
            ):
                session.connect_voltage = voltage
                self.changed = True
        if phase is not None and (
            session.top_phase is None
            or PHASE_ORDER.index(phase) > PHASE_ORDER.index(session.top_phase)
        ):
            session.top_phase = phase
            self.changed = True

    def _end(
        self,
        session: Session,
        at: datetime,
        amp_hours: float | None,
        kilowatt_hours: float | None,
    ) -> SessionEvent:
        if at - session.last_seen > MAX_GAP:
            # The session ended somewhere in the gap, and the meter has only seen
            # a part of it.
            self._close(session, at)
            return SessionEvent(SessionEventType.ENDED, replace(session))
        session.ended = at
        session.minutes = int((at - session.started).total_seconds() // 60)
        # Kept unrounded, so that the cloud figure can scale the energy exactly.
        if amp_hours is not None:
            session.amp_hours = amp_hours
            session.source = Source.MEASURED
        if kilowatt_hours is not None:
            session.kilowatt_hours = kilowatt_hours
            session.energy_estimated = False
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
        session.kilowatt_hours = None
        session.energy_estimated = None
        # The last voltage seen came before the gap, not before the end.
        session.disconnect_voltage = None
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
        "cloud_started": _iso(session.cloud_started),
        # The same value under the name of release 0.3.0, so that it keeps the
        # link to the record after a downgrade.
        "cloud_ended": _iso(session.cloud_started),
        "ended_before": _iso(session.ended_before),
        "start_seen": session.start_seen,
        "kilowatt_hours": session.kilowatt_hours,
        "energy_estimated": session.energy_estimated,
        "connect_voltage": session.connect_voltage,
        "disconnect_voltage": session.disconnect_voltage,
        "top_phase": session.top_phase,
    }


def describe(session: Session) -> dict[str, Any]:
    """Return a charge as dashboards and automations see it."""
    return {
        "session_id": session.session_id,
        "started": session.started.isoformat(),
        "ended": _iso(session.ended),
        "minutes": session.minutes,
        "amp_hours": _round(session.amp_hours, 3),
        "kilowatt_hours": _round(session.kilowatt_hours, 4),
        "energy_estimated": session.energy_estimated,
        "connect_voltage": _round(session.connect_voltage, 3),
        "disconnect_voltage": _round(session.disconnect_voltage, 3),
        "top_phase": None if session.top_phase is None else session.top_phase.value,
        "confirmed": session.confirmed,
    }


def migrate(data: object, old_minor_version: int) -> dict[str, Any]:
    """Bring saved data of an older minor version up to date.

    Release 0.2.0 saved minor version 1, without the facts of a charge. They stay
    unknown for those charges. Up to minor version 2 (release 0.3.0), the time of
    a cloud record was taken for the end of the charge, but it is the start. Data
    that is not an object holds no sessions.
    """
    if not isinstance(data, dict):
        return {}
    sessions = data.get("sessions")
    for raw in sessions if isinstance(sessions, list) else ():
        if not isinstance(raw, dict):
            continue
        if old_minor_version < 2:
            for key in FACTS:
                raw.setdefault(key, None)
        if old_minor_version < 3:
            _migrate_cloud_time(raw)
    return data


class _Saved(NamedTuple):
    """Times of a session saved by release 0.3.0 that has a cloud record."""

    cloud: datetime
    started: datetime
    last_seen: datetime
    ended: datetime | None
    minutes: int | None
    amp_hours: float | None
    start_seen: bool
    # When the session was created, from its ID. None if the ID does not tell.
    created: datetime | None

    @property
    def shifted(self) -> bool:
        """Return whether release 0.3.0 moved the start to the record."""
        return (
            not self.start_seen
            and self.minutes is not None
            and self.started == self.cloud - timedelta(minutes=self.minutes)
        )

    @property
    def first_seen(self) -> datetime:
        """Return the latest time by which Home Assistant first saw the charge.

        Only needed where release 0.3.0 moved the start, which lost it. It was
        by the start of the record, which 0.3.0 only took if it came later, by
        the last message, and by the creation of the session, which came at
        most START_MAX_AGE after it.
        """
        bound = min(self.cloud, self.last_seen)
        created = self.created
        if created is not None and self.started < created <= (
            self.last_seen + START_MAX_AGE
        ):
            bound = min(bound, created)
        return bound

    @property
    def wrong_record(self) -> bool:
        """Return whether the record is another charge."""
        if self.minutes == 0 and (self.amp_hours or 0) < BLIP_CHARGE:
            # A record of nothing, from touching the clamps.
            return True
        if self.start_seen:
            if abs(self.cloud - self.started) > CLOUD_MATCH:
                return True
        # Home Assistant joined the charge, so its record started before Home
        # Assistant first saw it, or within CLOUD_MATCH after.
        elif (
            self.cloud
            > (self.first_seen if self.shifted else self.started) + CLOUD_MATCH
        ):
            return True
        if self.ended is None or self.ended == self.cloud or self.minutes is None:
            return False
        # An end Home Assistant saw has to match the end of the record.
        record_end = self.cloud + timedelta(minutes=self.minutes)
        return abs(record_end - self.ended) > CLOUD_MATCH


def _migrate_cloud_time(raw: dict[str, Any]) -> None:
    """Read the time of the cloud record of a session as its start.

    Release 0.3.0 saved that time as cloud_ended and took it for the end of the
    charge. A record that cannot belong to the session is released, together
    with what it set, so that the next look at the history matches the right
    one. Where the record is right, an end taken from it moves by the duration,
    and a start moved to it comes back.
    """
    if raw.get("cloud_started") is None:
        raw["cloud_started"] = raw.get("cloud_ended")
    try:
        cloud = _time(raw.get("cloud_started"))
        started = _time(raw.get("started"))
        ended = _time(raw.get("ended"))
        minutes = _int(raw.get("minutes"))
        amp_hours = _float(raw.get("amp_hours"))
        last_seen = _time(raw.get("last_seen")) or started
    except TypeError, ValueError:
        return
    if cloud is None or started is None or last_seen is None:
        return
    saved = _Saved(
        cloud,
        started,
        last_seen,
        ended,
        minutes,
        amp_hours,
        raw.get("start_seen") is True,
        _ulid_time(raw.get("id")),
    )
    if saved.wrong_record:
        _release(raw, saved)
        return
    if saved.shifted:
        # The record is the charge, so it started when the record did, unless
        # Home Assistant saw it first.
        raw["started"] = min(cloud, saved.first_seen).isoformat()
    if saved.ended == cloud and saved.minutes is not None:
        end = max(cloud + timedelta(minutes=saved.minutes), last_seen)
        raw["ended"] = end.isoformat()


def _release(raw: dict[str, Any], saved: _Saved) -> None:
    """Undo what a record of another charge set in a saved session."""
    raw.update(
        cloud_started=None,
        cloud_ended=None,
        source=None,
        amp_hours=None,
        kilowatt_hours=None,
        energy_estimated=None,
    )
    started = saved.started
    if saved.shifted:
        # The start Home Assistant saw is lost. The session keeps the latest
        # time by which it saw the charge.
        started = saved.first_seen
        raw["started"] = started.isoformat()
    if saved.ended is None or saved.ended == saved.cloud:
        # The end was not seen. It came before the other charge started.
        raw["ended"] = saved.last_seen.isoformat()
        raw["ended_before"] = max(saved.cloud, saved.last_seen).isoformat()
        raw["minutes"] = None
        return
    raw["minutes"] = int((saved.ended - started).total_seconds() // 60)


def _ulid_time(value: Any) -> datetime | None:
    """Return when a session ID was made, or None if it is not a ULID."""
    if not isinstance(value, str) or (raw := ulid_to_bytes_or_none(value)) is None:
        return None
    milliseconds = int.from_bytes(raw[:6], "big")
    return datetime.fromtimestamp(milliseconds / 1000, UTC)


def _blip(record: ChargeRecord) -> bool:
    """Return whether a record holds nothing, as touching the clamps leaves."""
    return record.minutes == 0 and record.amp_hours < BLIP_CHARGE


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
            cloud_started=_time(raw.get("cloud_started") or raw.get("cloud_ended")),
            ended_before=_time(raw.get("ended_before")),
            start_seen=raw.get("start_seen") is True,
            kilowatt_hours=_float(raw.get("kilowatt_hours")),
            energy_estimated=_bool(raw.get("energy_estimated")),
            connect_voltage=valid_voltage(_float(raw.get("connect_voltage"))),
            disconnect_voltage=valid_voltage(_float(raw.get("disconnect_voltage"))),
            top_phase=_phase(raw.get("top_phase")),
        )
    except KeyError, TypeError, ValueError:
        return None
    return session


@dataclass(frozen=True, slots=True)
class _Window:
    """Which cloud records can belong to a finished session.

    A session whose start Home Assistant saw is matched by the start of a record.
    Otherwise its start is not known and the end of a record has to match.
    """

    by_start: bool
    # The earliest and latest start or end of the session.
    earliest: datetime
    latest: datetime
    # The bounds for the start or end of its record.
    lowest: datetime
    highest: datetime
    # A record that started after this is a later charge.
    last_start: datetime

    @classmethod
    def of(
        cls, session: Session, ended: datetime, next_start: datetime | None
    ) -> _Window:
        """Return the window of a finished session."""
        if session.start_seen:
            highest = session.started + CLOUD_MATCH
            if next_start is not None:
                # A record that starts with the next session belongs to that one.
                highest = min(highest, next_start)
            return cls(
                by_start=True,
                earliest=session.started,
                latest=session.started,
                lowest=session.started - CLOUD_MATCH,
                highest=highest,
                last_start=highest,
            )
        latest = session.ended_before or ended
        highest = latest + CLOUD_MATCH
        if session.ended_before is not None and next_start is not None:
            # A record that ends after the next session started belongs to that one.
            highest = min(highest, next_start)
        return cls(
            by_start=False,
            earliest=ended,
            latest=latest,
            # A record that ended before the session started is an earlier charge.
            lowest=max(ended - CLOUD_MATCH, session.started),
            highest=highest,
            # Home Assistant joined the charge late, so its record started before.
            last_start=session.started + CLOUD_MATCH,
        )

    def key(self, record: ChargeRecord) -> datetime:
        """Return the time of a record that is matched."""
        return record.started if self.by_start else record.ended

    def distance(self, record: ChargeRecord) -> timedelta | None:
        """Return how far a record lies from the session, or None if it cannot match."""
        key = self.key(record)
        if not self.lowest <= key <= self.highest or record.started > self.last_start:
            return None
        if key < self.earliest:
            return self.earliest - key
        return max(key - self.latest, timedelta(0))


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


def _cloud_energy(session: Session, amp_hours: float) -> tuple[float, bool]:
    """Return the energy of a charge whose charge the cloud history replaces.

    A measured energy is scaled to the cloud figure, which keeps the measured
    average voltage. Otherwise the nominal voltage gives an estimate.
    """
    measured = session.amp_hours if session.source is Source.MEASURED else None
    if (
        session.kilowatt_hours is not None
        and session.energy_estimated is False
        and measured is not None
        and measured >= SCALE_MIN_CHARGE
        and SCALE_MIN_RATIO <= amp_hours / measured <= SCALE_MAX_RATIO
    ):
        average = session.kilowatt_hours * 1000 / measured
        if AVERAGE_MIN_VOLTAGE <= average <= AVERAGE_MAX_VOLTAGE:
            return amp_hours * average / 1000, False
    return amp_hours * NOMINAL_VOLTAGE / 1000, True


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _phase(value: Any) -> Phase | None:
    """Return a saved phase. An unknown one is not a reason to drop the session."""
    return Phase(value) if value in PHASE_ORDER else None


def _int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    return int(value)
