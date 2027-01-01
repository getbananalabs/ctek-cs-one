"""Storage of the sessions of an account, and the upgrade of data of older releases.

A new minor version keeps the data readable for the previous release. Minor
version 2 added fields. Minor version 3 corrects the start, end, duration and
cloud fields of sessions that release 0.3.0 matched with the CTEK history.
"""

from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util.ulid import ulid_to_bytes_or_none

from .const import DOMAIN, SESSIONS_STORAGE_MINOR_VERSION, SESSIONS_STORAGE_VERSION
from .sessions import (
    BLIP_CHARGE,
    CLOUD_MATCH,
    FACTS,
    START_MAX_AGE,
    read_float,
    read_int,
    read_time,
)


class SessionStore(Store[dict[str, Any]]):
    """Storage of the sessions of an account."""

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Bring the data of an older version up to date."""
        return migrate(old_data, old_minor_version)


def sessions_store(hass: HomeAssistant, entry_id: str) -> SessionStore:
    """Return the storage of the sessions of an account."""
    return SessionStore(
        hass,
        SESSIONS_STORAGE_VERSION,
        f"{DOMAIN}.{entry_id}",
        minor_version=SESSIONS_STORAGE_MINOR_VERSION,
    )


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
        cloud = read_time(raw.get("cloud_started"))
        started = read_time(raw.get("started"))
        ended = read_time(raw.get("ended"))
        minutes = read_int(raw.get("minutes"))
        amp_hours = read_float(raw.get("amp_hours"))
        last_seen = read_time(raw.get("last_seen")) or started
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
