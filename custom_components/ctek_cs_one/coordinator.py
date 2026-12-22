"""Coordinator for the CTEK CS ONE integration."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .api import (
    CODE_OFFLINE,
    ChargeRecord,
    ChargerState,
    CtekAuthError,
    CtekClient,
    CtekClientKeyError,
    CtekConnectionError,
    CtekError,
    Device,
)
from .const import (
    CLOCK_TOLERANCE,
    DEVICE_POLL_INTERVAL,
    DOMAIN,
    HISTORY_LIMIT,
    HISTORY_POLL_INTERVAL,
    HISTORY_WINDOW,
    LIVE_PROOF,
    POLLS_BEFORE_REMOVAL,
    SESSIONS_SAVE_DELAY,
    SESSIONS_STORAGE_MINOR_VERSION,
    SESSIONS_STORAGE_VERSION,
    STALE_ACTIVE,
    STALE_IDLE,
    STREAM_SILENCE_ACTIVE,
    STREAM_SILENCE_IDLE,
    SUBENTRY_VEHICLE,
)
from .meter import ChargeMeter
from .phase import Phase, PhaseTracker
from .sessions import SessionBook, SessionEvent, migrate
from .stream import ChargerStream

_LOGGER = logging.getLogger(__name__)

# Which account reads which charger. Two accounts can share one.
OWNERS: HassKey[dict[str, str]] = HassKey(f"{DOMAIN}_owners")

type CtekConfigEntry = ConfigEntry[CtekCoordinator]
type SessionListener = Callable[[SessionEvent], None]


def vehicle_identifier(vehicle_id: str) -> str:
    """Return the device identifier of a vehicle."""
    return f"vehicle_{vehicle_id}"


class SessionStore(Store[dict[str, Any]]):
    """Storage of the sessions of an account.

    A new minor version only adds fields, so an older release can still read it.
    """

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


@dataclass(slots=True)
class Charger:
    """Everything known about one charger."""

    device: Device
    connected: bool
    state: ChargerState | None = None
    received_at: datetime | None = None
    measured_at: datetime | None = None
    last_reading: datetime | None = None
    stream_connected: bool = False
    history: list[ChargeRecord] | None = None
    history_due: datetime | None = None
    meter: ChargeMeter = field(default_factory=ChargeMeter)
    _tracker: PhaseTracker = field(default_factory=PhaseTracker)

    @property
    def phase(self) -> Phase | None:
        """Return the charging phase, or None if it is not known."""
        return self._tracker.phase

    @property
    def online(self) -> bool:
        """Return whether the charger is connected to the cloud."""
        if self.state is not None and self.state.code == CODE_OFFLINE:
            return False
        return self.connected

    @property
    def session_active(self) -> bool:
        """Return whether the last message belongs to a running session."""
        return self.state is not None and self.state.session_active is True

    @property
    def readings_current(self) -> bool:
        """Return whether the last message still describes the charger."""
        return (
            self.online
            and (expires_at := self.expires_at) is not None
            and dt_util.utcnow() < expires_at
        )

    @property
    def expires_at(self) -> datetime | None:
        """Return when the last message stops describing the charger."""
        if self.received_at is None or self.measured_at is None:
            return None
        if self.session_active:
            # After a reconnect the service repeats the last message, so the time
            # of the reading decides, not the time it arrived.
            return self.measured_at + STALE_ACTIVE
        return self.received_at + STALE_IDLE

    @property
    def silence_limit(self) -> float:
        """Return how long the stream may be quiet before it is reopened."""
        if self.session_active and self.readings_current:
            return STREAM_SILENCE_ACTIVE
        return STREAM_SILENCE_IDLE

    def update_device(self, device: Device) -> bool:
        """Apply the device list. Return True if the charger came back online."""
        was_connected = self.connected
        self.device = device
        self.connected = device.connected or self._live_proof
        return self.connected and not was_connected

    @property
    def _live_proof(self) -> bool:
        """Return whether a fresh live message proves that the charger is online."""
        if self.state is None or self.state.code in (None, CODE_OFFLINE):
            return False
        return (
            self.state.timestamp is not None
            and dt_util.utcnow() - self.state.timestamp < LIVE_PROOF
        )

    def update_state(self, state: ChargerState) -> bool:
        """Apply a live message. Return whether it says anything new."""
        session_ended = self.session_active and state.session_active is False
        now = dt_util.utcnow()
        if state.timestamp is not None and state.timestamp > now + CLOCK_TOLERANCE:
            state = replace(state, timestamp=None)
        fresh = state != self.state
        if state.timestamp is not None:
            self.measured_at = state.timestamp
        elif fresh:
            # Without a time, only a change shows that the message is not a repeat.
            self.measured_at = now
        self.state = state
        self.received_at = now
        self._tracker.update(state)
        self.meter.update(state)
        if state.code != CODE_OFFLINE and state.timestamp is not None:
            self.last_reading = state.timestamp
        if state.code == CODE_OFFLINE:
            # The next poll that finds the charger online then counts as a return.
            self.connected = False
        elif self._live_proof:
            self.connected = True
        if session_ended:
            self.history_due = None
        return fresh


class CtekCoordinator(DataUpdateCoordinator[dict[str, Charger]]):
    """Poll the device list and own the live data streams."""

    config_entry: CtekConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: CtekConfigEntry, client: CtekClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=DEVICE_POLL_INTERVAL,
        )
        self.data = {}
        self._client = client
        self._streams: dict[str, asyncio.Task[None]] = {}
        self._expirations: dict[str, CALLBACK_TYPE] = {}
        self._missing: dict[str, int] = {}
        self._late_reading_logged = False
        # The chargers that each platform has created entities for.
        self.known: list[set[str]] = []
        # Vehicle ID to name, in the order they were added.
        self.vehicles: dict[str, str] = {
            subentry.subentry_id: subentry.title
            for subentry in entry.get_subentries_of_type(SUBENTRY_VEHICLE)
        }
        # Sessions are followed only when there is a vehicle to assign them to.
        self.book: SessionBook | None = None
        self._store = sessions_store(hass, entry.entry_id)
        self._session_listeners: dict[str, list[SessionListener]] = {}
        entry.async_on_unload(self._release)

    async def async_load_sessions(self) -> None:
        """Read the saved sessions. Has to happen before the first live message.

        Without vehicles, sessions are not followed. A session that was running
        when the last vehicle was removed is closed, so it cannot go on for months
        once a vehicle is added again.
        """
        data = await self._store.async_load()
        book = SessionBook(list(self.vehicles), data, dt_util.utcnow())
        if self.vehicles:
            self.book = book
            self._save_sessions()
        elif data is not None and book.changed:
            await self._store.async_save(book.as_dict())

    async def async_shutdown(self) -> None:
        """Save the sessions before the account is unloaded."""
        await super().async_shutdown()
        if self.book is not None:
            self.book.changed = False
            await self._store.async_save(self.book.as_dict())

    @callback
    def async_add_session_listener(
        self, device_id: str, listener: SessionListener
    ) -> CALLBACK_TYPE:
        """Call a function when a session of a charger starts or ends."""
        listeners = self._session_listeners.setdefault(device_id, [])
        listeners.append(listener)
        return lambda: listeners.remove(listener)

    @property
    def sessions(self) -> SessionBook:
        """Return the sessions. Vehicle entities exist only when they are followed."""
        if self.book is None:
            raise RuntimeError("Sessions are followed only with a vehicle")
        return self.book

    @callback
    def async_choose_vehicle(self, device_id: str, vehicle_id: str) -> None:
        """Set the vehicle on a charger now, or for its next session."""
        self.sessions.choose(device_id, vehicle_id)
        self._save_sessions()
        self.async_update_listeners()

    @callback
    def async_assign_vehicle(
        self, device_id: str, vehicle_id: str, session_id: str | None
    ) -> None:
        """Set the vehicle of a session, by default the latest one."""
        self.sessions.assign(device_id, vehicle_id, session_id)
        self._save_sessions()
        self.async_update_listeners()

    @callback
    def _save_sessions(self) -> None:
        if self.book is not None and self.book.changed:
            self.book.changed = False
            self._store.async_delay_save(self.book.as_dict, SESSIONS_SAVE_DELAY)

    async def _async_update_data(self) -> dict[str, Charger]:
        try:
            devices = await self._client.async_get_devices()
            chargers: dict[str, Charger] = {}
            for device in devices:
                device_id = device.device_id
                if not self._claim(device_id):
                    continue
                if (charger := self.data.get(device_id)) is None:
                    charger = Charger(device, connected=device.connected)
                elif charger.update_device(device):
                    self._stop_stream(device_id)
                chargers[device_id] = charger
                await self._async_update_history(charger)
        except CtekClientKeyError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_client_key"
            ) from err
        except CtekAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except CtekConnectionError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                # Only ever postpone the next poll, never hurry it.
                retry_after=err.retry_after
                and max(err.retry_after, DEVICE_POLL_INTERVAL.total_seconds()),
            ) from err
        except CtekError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="unexpected_response"
            ) from err

        for device_id in self._streams.keys() - chargers.keys():
            self._stop_stream(device_id)
        for device_id, charger in chargers.items():
            if (task := self._streams.get(device_id)) is None or task.done():
                self._start_stream(device_id, charger)
        self._update_registry(chargers)
        return chargers

    def _update_registry(self, chargers: dict[str, Charger]) -> None:
        """Keep the devices in step with the account."""
        registry = dr.async_get(self.hass)
        entry_id = self.config_entry.entry_id
        vehicles = {vehicle_identifier(vehicle_id) for vehicle_id in self.vehicles}
        for entry in dr.async_entries_for_config_entry(registry, entry_id):
            for domain, device_id in entry.identifiers:
                if domain != DOMAIN or device_id in vehicles:
                    continue
                if (charger := chargers.get(device_id)) is not None:
                    self._missing.pop(device_id, None)
                    device = charger.device
                    if entry.sw_version != device.firmware_version:
                        registry.async_update_device(
                            entry.id, sw_version=device.firmware_version
                        )
                    if device.name and entry.name != device.name:
                        registry.async_update_device(entry.id, name=device.name)
                    continue
                self._missing[device_id] = self._missing.get(device_id, 0) + 1
                if self._missing[device_id] >= POLLS_BEFORE_REMOVAL:
                    self.forget(device_id)
                    registry.async_remove_device(entry.id)

    def forget(self, device_id: str) -> None:
        """Forget a charger whose device is being removed."""
        self._missing.pop(device_id, None)
        owners = self.hass.data.get(OWNERS, {})
        if owners.get(device_id) == self.config_entry.entry_id:
            del owners[device_id]
        for known in self.known:
            known.discard(device_id)

    async def _async_update_history(self, charger: Charger) -> None:
        """Read finished charges. A failure must not affect the other data."""
        now = dt_util.utcnow()
        if charger.history_due is not None and now < charger.history_due:
            return
        # Set first, so that a failure does not lead to more frequent attempts.
        charger.history_due = now + HISTORY_POLL_INTERVAL
        records: set[ChargeRecord] = set()
        try:
            for month in _months(now - HISTORY_WINDOW, now):
                records.update(
                    await self._client.async_get_history(
                        charger.device.device_id, month
                    )
                )
        except CtekAuthError:
            raise
        except CtekError as err:
            _LOGGER.debug("Charge history is not available: %s", err)
            return
        charger.history = sorted(records)[-HISTORY_LIMIT:]
        if self.book is not None:
            self.book.reconcile(charger.device.device_id, charger.history)
            self._save_sessions()

    def _start_stream(self, device_id: str, charger: Charger) -> None:
        stream = ChargerStream(
            self._client,
            device_id,
            on_state=lambda state: self._handle_state(device_id, charger, state),
            on_connection=lambda connected: self._handle_connection(charger, connected),
            on_auth_error=self._handle_auth_error,
            silence_limit=lambda: charger.silence_limit,
        )
        self._streams[device_id] = self.config_entry.async_create_background_task(
            self.hass, stream.async_run(), name=f"{DOMAIN} live data"
        )

    def _stop_stream(self, device_id: str) -> None:
        self._streams.pop(device_id).cancel()
        self._cancel_expiration(device_id)

    def _cancel_expiration(self, device_id: str) -> None:
        if (cancel := self._expirations.pop(device_id, None)) is not None:
            cancel()

    def _claim(self, device_id: str) -> bool:
        """Return whether this account reads the charger, and no other one does."""
        entry_id = self.config_entry.entry_id
        registry = dr.async_get(self.hass)
        identifier = (DOMAIN, device_id)
        is_mine = registry.async_get_device_by_identifier(identifier, entry_id)
        if is_mine is None and any(
            entry.entry_id != entry_id
            and entry.disabled_by is None
            and registry.async_get_device_by_identifier(identifier, entry.entry_id)
            for entry in self.hass.config_entries.async_entries(DOMAIN)
        ):
            # Another account already has this charger, even if it is not loaded.
            return False
        owners = self.hass.data.setdefault(OWNERS, {})
        return owners.setdefault(device_id, entry_id) == entry_id

    @callback
    def _release(self) -> None:
        """Clean up when the account is unloaded."""
        for device_id in list(self._expirations):
            self._cancel_expiration(device_id)
        owners = self.hass.data.get(OWNERS, {})
        for device_id, entry_id in list(owners.items()):
            if entry_id == self.config_entry.entry_id:
                del owners[device_id]

    @callback
    def _handle_state(
        self, device_id: str, charger: Charger, state: ChargerState
    ) -> bool:
        """Process a live message. Return whether it says anything new.

        The listeners are called directly. async_set_updated_data would postpone
        the next poll with every message, and the online flag would never refresh
        during a charge.
        """
        first = charger.state is None
        fresh = charger.update_state(state)
        event = None
        if self.book is not None and charger.state is not None:
            # The state as the charger keeps it, without a time from the future.
            event = self.book.observe(
                device_id,
                charger.state,
                charger.meter.amp_hours,
                dt_util.utcnow(),
                kilowatt_hours=charger.meter.kilowatt_hours,
                phase=charger.phase,
                # A start without a total was followed by a gap.
                start_seen=(
                    charger.meter.start_seen and charger.meter.amp_hours is not None
                ),
            )
            self._save_sessions()
        self._cancel_expiration(device_id)
        if (expires_at := charger.expires_at) is not None:
            # Entities have to notice that a reading is old even when nothing else
            # happens, for example after the credentials have been rejected.
            delay = (expires_at - dt_util.utcnow()).total_seconds() + 1
            if delay > 0:
                self._expirations[device_id] = async_call_later(
                    self.hass, delay, self._handle_expiration
                )
            elif fresh and not first and not self._late_reading_logged:
                self._late_reading_logged = True
                _LOGGER.warning(
                    "New readings arrive with an old time. Check that the clock of "
                    "this computer is right"
                )
        self.async_update_listeners()
        if event is not None:
            for listener in list(self._session_listeners.get(device_id, ())):
                listener(event)
        return fresh

    @callback
    def _handle_expiration(self, _: datetime) -> None:
        self.async_update_listeners()

    @callback
    def _handle_connection(self, charger: Charger, connected: bool) -> None:
        charger.stream_connected = connected
        self.async_update_listeners()

    @callback
    def _handle_auth_error(self) -> None:
        self.config_entry.async_start_reauth(self.hass)


def _months(start: datetime, end: datetime) -> list[date]:
    """Return the first days of all months from start to end."""
    month = start.date().replace(day=1)
    months = []
    while month <= end.date():
        months.append(month)
        month = (
            month.replace(year=month.year + 1, month=1)
            if month.month == 12
            else month.replace(month=month.month + 1)
        )
    return months
