"""Tests of the running integration against the fake cloud."""

import asyncio
from collections.abc import Awaitable, Callable, Generator
import contextlib
from datetime import UTC, datetime, timedelta
import json
import logging
from unittest.mock import PropertyMock, patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.ctek_cs_one import (
    async_remove_config_entry_device,
    coordinator as coordinator_module,
    stream as stream_module,
)
from custom_components.ctek_cs_one.const import DOMAIN
from custom_components.ctek_cs_one.coordinator import _months
from custom_components.ctek_cs_one.diagnostics import async_get_config_entry_diagnostics

from .conftest import Clock, until
from .fake_cloud import (
    CLIENT_ID,
    CLIENT_SECRET,
    DEVICE_ID,
    MAC,
    PASSKEY,
    USERNAME,
    FakeCloud,
    device,
    idle_state,
    offline_device,
    state,
)

type Setup = Callable[[], Awaitable[None]]

LIST = "/api/v3/device/list"


@pytest.fixture(autouse=True)
def _all_entities() -> Generator[None]:
    """Enable the entities that are off by default."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default",
        PropertyMock(return_value=True),
    ):
        yield


def value(hass: HomeAssistant, name: str, platform: str = "sensor") -> str:
    entity = hass.states.get(f"{platform}.test_charger_{name}")
    assert entity is not None, name
    return entity.state


async def poll(hass: HomeAssistant, clock: Clock) -> None:
    """Move past the next poll of the device list."""
    clock.tick(timedelta(minutes=5, seconds=1))
    await fire_poll(hass)


async def fire_poll(hass: HomeAssistant) -> None:
    """Run the timer of the next poll and wait until the poll is over."""
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    coordinator = entry.runtime_data
    before = coordinator._unsub_refresh
    async_fire_time_changed(hass, datetime.now(UTC) + timedelta(minutes=5, seconds=1))
    await until(lambda: coordinator._unsub_refresh not in (None, before))
    await hass.async_block_till_done()


async def test_entities(hass: HomeAssistant, cloud: FakeCloud, setup: Setup) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    month = now.date().replace(day=1).isoformat()
    record = {"time": now.isoformat(), "duration": 95, "energy_used": 6.25}
    old = (now - timedelta(days=31)).isoformat()
    cloud.history[month] = [record, {**record, "time": old, "energy_used": 50}]
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    assert value(hass, "current") == "7.25"
    assert value(hass, "battery") == "60"
    assert value(hass, "phase") == "bulk"
    assert value(hass, "program") == "apto"
    assert value(hass, "time_remaining_raw_value") == "26"
    assert value(hass, "state_code") == "5"
    assert value(hass, "connector_status") == "Available"
    assert value(hass, "charge_delivered_in_30_days") == "6.25"
    assert value(hass, "last_reading") not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    assert value(hass, "charging_session", "binary_sensor") == "on"
    assert value(hass, "cloud_connection", "binary_sensor") == "on"
    assert value(hass, "live_data", "binary_sensor") == "on"
    assert value(hass, "critical_error", "binary_sensor") == "off"
    assert value(hass, "recoverable_error", "binary_sensor") == "off"
    assert value(hass, "firmware", "update") == "off"
    history = hass.states.get("sensor.test_charger_charge_delivered_in_30_days")
    assert history is not None
    # Without vehicles, the list is the cloud history as in release 0.1.0.
    assert history.attributes["charges"] == [
        {
            "ended": now.replace(tzinfo=UTC).isoformat(),
            "minutes": 95,
            "amp_hours": 6.25,
        }
    ]


async def test_transition_at_14_volts(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup
) -> None:
    await setup()
    await until(lambda: value(hass, "phase") == "bulk")
    await cloud.send(state(sampled_voltage=14005, sampled_current=6900))
    await until(lambda: value(hass, "phase") == "absorption")
    await cloud.send(state(sampled_voltage=13500, sampled_current=9))
    await until(lambda: value(hass, "voltage") == "13.5")
    assert value(hass, "phase") == "absorption"
    await cloud.send(state(charger_state=6, sampled_voltage=13600))
    await until(lambda: value(hass, "phase") == "float")
    # The session goes on while the charger maintains the battery.
    assert value(hass, "charging_session", "binary_sensor") == "on"


async def test_unknown_values(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup
) -> None:
    await setup()
    await cloud.send("nonsense")
    await cloud.send(state(charger_state=9, program="NEW"))
    await until(lambda: value(hass, "state_code") == "9")
    assert value(hass, "phase") == STATE_UNKNOWN
    assert value(hass, "program") == STATE_UNKNOWN


async def test_silent_stream_is_reopened(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(coordinator_module, "STREAM_SILENCE_ACTIVE", 0.2)
    await setup()
    await until(lambda: cloud.socket_count >= 3)
    # Reading REST in the meantime must not be what woke it up.
    assert cloud.requests.count(LIST) == 1


async def test_idle_stream_is_left_alone(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(coordinator_module, "STREAM_SILENCE_ACTIVE", 0.05)
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    await asyncio.sleep(0.4)
    assert cloud.socket_count == 1
    assert value(hass, "voltage") == STATE_UNKNOWN


async def test_closed_stream_backs_off(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(stream_module, "STREAM_BACKOFF_MIN", 0.1)
    cloud.close_sockets_at_once = True
    await setup()
    await asyncio.sleep(1)
    # Delays of 0.1, 0.2, 0.4 and 0.8 seconds, not a tight loop.
    assert 2 <= cloud.socket_count <= 5
    assert value(hass, "live_data", "binary_sensor") == "off"


async def test_error_in_processing_does_not_stop_the_stream(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(stream_module, "STREAM_BACKOFF_MIN", 0.05)
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    with monkeypatch.context() as broken:
        broken.setattr(coordinator_module.PhaseTracker, "update", lambda *_: 1 / 0)
        await cloud.send(state())
        await until(lambda: "Unexpected error in the live data stream" in caplog.text)
    count = cloud.socket_count
    await until(lambda: cloud.socket_count > count)
    caplog.clear()


async def test_live_messages_do_not_postpone_the_poll(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    clock: Clock,
) -> None:
    await setup()
    scheduled = entry.runtime_data._unsub_refresh
    assert scheduled is not None
    for volts in range(13401, 13406):
        await cloud.send(state(sampled_voltage=volts))
        await until(lambda volts=volts: value(hass, "voltage") == str(volts / 1000))
    assert entry.runtime_data._unsub_refresh is scheduled
    await poll(hass, clock)
    assert cloud.requests.count(LIST) == 2


async def test_live_messages_outweigh_the_offline_flag(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    clock: Clock,
) -> None:
    cloud.devices = [offline_device()]
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    assert value(hass, "cloud_connection", "binary_sensor") == "on"
    clock.tick(timedelta(minutes=5, seconds=1))
    await cloud.send(state(sampled_voltage=13500, timestamp=clock.iso()))
    await until(lambda: value(hass, "voltage") == "13.5")
    # Without the timers, which would also reopen the stream.
    count = cloud.socket_count
    await entry.runtime_data.async_refresh()
    assert cloud.socket_count == count
    assert value(hass, "voltage") == "13.5"
    # The proof does not last.
    clock.tick(timedelta(minutes=1, seconds=1))
    await entry.runtime_data.async_refresh()
    assert value(hass, "cloud_connection", "binary_sensor") == "off"


async def test_offline_and_back(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    clock: Clock,
) -> None:
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    await cloud.send(idle_state(code=-1))
    await until(lambda: value(hass, "voltage") == STATE_UNAVAILABLE)
    assert value(hass, "phase") == STATE_UNAVAILABLE
    assert value(hass, "charging_session", "binary_sensor") == STATE_UNAVAILABLE
    assert value(hass, "cloud_connection", "binary_sensor") == "off"
    assert value(hass, "state_code") == "-1"
    cloud.devices = [offline_device()]
    await poll(hass, clock)
    assert value(hass, "cloud_connection", "binary_sensor") == "off"

    # The device list notices the return first. That opens a new connection.
    count = cloud.socket_count
    cloud.devices = [device()]
    old_socket = cloud.sockets[-1]
    clock.tick(timedelta(minutes=5))
    cloud.last_state = state(sampled_voltage=12900, timestamp=clock.iso())
    await fire_poll(hass)
    await until(lambda: value(hass, "voltage") == "12.9")
    assert cloud.socket_count == count + 1
    await until(lambda: old_socket.closed)
    assert value(hass, "cloud_connection", "binary_sensor") == "on"


async def test_outage_that_no_poll_noticed(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup, entry: MockConfigEntry
) -> None:
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    await cloud.send(idle_state(code=-1))
    await until(lambda: value(hass, "cloud_connection", "binary_sensor") == "off")
    cloud.last_state = state(sampled_voltage=12900)
    await entry.runtime_data.async_refresh()
    await until(lambda: value(hass, "voltage") == "12.9")
    assert value(hass, "cloud_connection", "binary_sensor") == "on"


async def test_repeated_old_message_is_not_current(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup
) -> None:
    old = datetime.now(UTC) - timedelta(minutes=30)
    cloud.last_state = state(timestamp=old.isoformat())
    await setup()
    await until(lambda: value(hass, "live_data", "binary_sensor") == "on")
    await until(lambda: value(hass, "last_reading") != STATE_UNKNOWN)
    assert value(hass, "voltage") == STATE_UNAVAILABLE


async def test_readings_survive_a_failed_poll(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    clock: Clock,
) -> None:
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    cloud.status[LIST] = 503
    clock.tick(timedelta(minutes=5, seconds=1))
    await cloud.send(state(sampled_voltage=13700, timestamp=clock.iso()))
    await until(lambda: value(hass, "voltage") == "13.7")
    await fire_poll(hass)
    assert value(hass, "voltage") == "13.7"
    assert value(hass, "cloud_connection", "binary_sensor") == "on"
    assert value(hass, "firmware", "update") == STATE_UNAVAILABLE


async def test_history_failure_does_not_matter(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    clock: Clock,
) -> None:
    cloud.status["/api/v3/device/history/month"] = 500
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    assert value(hass, "charge_delivered_in_30_days") == STATE_UNKNOWN
    count = cloud.requests.count("/api/v3/device/history/month")
    del cloud.status["/api/v3/device/history/month"]
    # A failing history must not be asked more often than a working one.
    await poll(hass, clock)
    assert cloud.requests.count("/api/v3/device/history/month") == count
    clock.tick(timedelta(hours=1))
    await poll(hass, clock)
    assert float(value(hass, "charge_delivered_in_30_days")) == 0


async def test_history_is_read_after_a_session(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    clock: Clock,
) -> None:
    path = "/api/v3/device/history/month"
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    count = cloud.requests.count(path)
    await poll(hass, clock)
    assert cloud.requests.count(path) == count
    await cloud.send(idle_state(timestamp=clock.iso()))
    await until(lambda: value(hass, "phase") == "idle")
    await poll(hass, clock)
    assert cloud.requests.count(path) > count


def test_months() -> None:
    def months(start: datetime, end: datetime) -> list[str]:
        return [month.isoformat() for month in _months(start, end)]

    assert months(datetime(2026, 12, 21), datetime(2027, 1, 20)) == [
        "2026-12-01",
        "2027-01-01",
    ]
    assert months(datetime(2027, 1, 30), datetime(2027, 3, 1)) == [
        "2027-01-01",
        "2027-02-01",
        "2027-03-01",
    ]


async def test_charger_added_and_removed(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    clock: Clock,
) -> None:
    await setup()
    second = device("TEST-0002", device_alias="Second")
    cloud.devices = [device(), second]
    await poll(hass, clock)
    await until(lambda: hass.states.get("sensor.second_voltage") is not None)

    registry = dr.async_get(hass)
    found = registry.async_get_device_by_identifier(
        (DOMAIN, "TEST-0002"), entry.entry_id
    )
    assert found is not None
    assert not await async_remove_config_entry_device(hass, entry, found)
    cloud.devices = [device()]
    await poll(hass, clock)
    gone = hass.states.get("sensor.second_voltage")
    assert gone is not None
    assert gone.state == STATE_UNAVAILABLE
    task_count = len(entry.runtime_data._streams)
    assert task_count == 1

    # A charger that is back soon keeps its device.
    cloud.devices = [device(), second]
    await poll(hass, clock)
    back = hass.states.get("binary_sensor.second_cloud_connection")
    assert back is not None
    assert back.state == "on"

    # Removed by the user, then added to the account again.
    cloud.devices = [device()]
    await poll(hass, clock)
    assert await async_remove_config_entry_device(hass, entry, found)
    registry.async_remove_device(found.id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.second_voltage") is None
    cloud.devices = [device(), second]
    await poll(hass, clock)
    assert hass.states.get("sensor.second_voltage") is not None

    # Missing for good.
    cloud.devices = [device()]
    for _ in range(3):
        assert hass.states.get("sensor.second_voltage") is not None
        await poll(hass, clock)
    assert hass.states.get("sensor.second_voltage") is None
    cloud.devices = [device(), second]
    await poll(hass, clock)
    assert hass.states.get("sensor.second_voltage") is not None


async def test_firmware_update_reaches_the_device(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    clock: Clock,
) -> None:
    offer = {"update_available": True, "firmware_version": "5.7.0"}
    cloud.devices = [device(firmware_update=offer)]
    await setup()
    assert value(hass, "firmware", "update") == "on"
    cloud.devices = [device(firmware_version="5.7.0", device_alias="New name")]
    await poll(hass, clock)
    assert value(hass, "firmware", "update") == "off"
    found = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, DEVICE_ID), entry.entry_id
    )
    assert found is not None
    assert (found.sw_version, found.name) == ("5.7.0", "New name")


async def test_retry_after_never_hurries_the_poll(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup, entry: MockConfigEntry
) -> None:
    await setup()
    cloud.status[LIST] = 503
    for header, expected in (("1", 300), ("900", 900)):
        cloud.retry_after = header
        await entry.runtime_data.async_refresh()
        error = entry.runtime_data.last_exception
        assert isinstance(error, UpdateFailed)
        assert error.retry_after == expected


async def test_repeated_messages_do_not_keep_the_stream(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(coordinator_module, "STREAM_SILENCE_ACTIVE", 0.3)
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    repeated = cloud.last_state
    assert repeated is not None

    async def repeat() -> None:
        while cloud.socket_count < 2:
            # The integration may close the socket while a message is on its way.
            with contextlib.suppress(ConnectionResetError):
                await cloud.sockets[0].send_json(repeated)
            await asyncio.sleep(0.05)

    async with asyncio.timeout(3):
        await repeat()


async def test_wrong_clock_is_reported_once(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    for minutes in (30, 29):
        old = datetime.now(UTC) - timedelta(minutes=minutes)
        await cloud.send(state(timestamp=old.isoformat()))
    await until(lambda: value(hass, "voltage") == STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert caplog.text.count("Check that the clock") == 1


@pytest.mark.parametrize("status", [500, 404])
async def test_setup_is_retried(
    hass: HomeAssistant, cloud: FakeCloud, entry: MockConfigEntry, status: int
) -> None:
    cloud.status[LIST] = status
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize("what", ["password", "client_secret"])
async def test_rejected_credentials_start_reauth(
    hass: HomeAssistant, cloud: FakeCloud, entry: MockConfigEntry, what: str
) -> None:
    setattr(cloud, what, "changed")
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    await hass.async_block_till_done()
    assert [
        flow["context"]["source"] for flow in hass.config_entries.flow.async_progress()
    ] == [SOURCE_REAUTH]


async def test_stream_starts_reauth(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(coordinator_module, "STREAM_SILENCE_ACTIVE", 0.2)
    await setup()
    await until(lambda: cloud.socket_count == 1)
    cloud.password = "changed"
    cloud.valid_tokens.clear()
    cloud.refresh_tokens.clear()
    await until(hass.config_entries.flow.async_progress)
    assert value(hass, "live_data", "binary_sensor") == "off"


async def test_readings_expire_after_rejected_credentials(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    clock: Clock,
) -> None:
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    cloud.password = "changed"
    cloud.valid_tokens.clear()
    cloud.refresh_tokens.clear()
    await cloud.sockets[-1].close()
    await entry.runtime_data.async_refresh()
    # Nothing else happens from now on.
    clock.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass, datetime.now(UTC) + timedelta(minutes=5, seconds=2))
    await hass.async_block_till_done()
    assert value(hass, "voltage") == STATE_UNAVAILABLE
    assert value(hass, "charging_session", "binary_sensor") == STATE_UNAVAILABLE


@pytest.mark.parametrize("timestamp", [None, "2099-01-01T00:00:00Z"])
async def test_repeated_message_without_usable_time(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    clock: Clock,
    timestamp: str | None,
) -> None:
    cloud.last_state = state(timestamp=timestamp)
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    clock.tick(timedelta(minutes=5, seconds=1))
    await cloud.send(state(timestamp=timestamp))
    await until(lambda: value(hass, "voltage") == STATE_UNAVAILABLE)
    # A change proves that the charger is still sending.
    await cloud.send(state(timestamp=timestamp, sampled_voltage=13500))
    await until(lambda: value(hass, "voltage") == "13.5")
    assert value(hass, "last_reading") == STATE_UNKNOWN


async def test_charger_in_two_accounts(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup()
    second = MockConfigEntry(domain=DOMAIN, unique_id="second", data=entry.data)
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    assert second.runtime_data.data == {}
    assert cloud.socket_count == 1
    assert "already exists" not in caplog.text
    # The owner stays the same while it is only being reloaded.
    await hass.config_entries.async_unload(entry.entry_id)
    await second.runtime_data.async_refresh()
    assert second.runtime_data.data == {}
    # The other account takes over once the first one is gone.
    await hass.config_entries.async_remove(entry.entry_id)
    await second.runtime_data.async_refresh()
    assert list(second.runtime_data.data) == [DEVICE_ID]
    await hass.config_entries.async_unload(second.entry_id)


async def test_session_charge(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup, entry: MockConfigEntry
) -> None:
    name = "charge_delivered_this_session"
    start = datetime.now(UTC) - timedelta(minutes=12)

    def at(minutes: int, **changes: object) -> dict[str, object]:
        time = (start + timedelta(minutes=minutes)).isoformat()
        return state(timestamp=time, sampled_current=6000, **changes)

    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    assert value(hass, name) == STATE_UNKNOWN
    for minutes in (0, 5, 10):
        await cloud.send(at(minutes))
    await until(lambda: value(hass, name) == "1.0")

    # The total continues after a restart, including the time in between.
    cloud.last_state = at(12, sampled_voltage=13600)
    await hass.config_entries.async_reload(entry.entry_id)
    await until(lambda: value(hass, "voltage") == "13.6")
    assert value(hass, name) == "1.2"


async def test_unload_closes_the_stream(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup, entry: MockConfigEntry
) -> None:
    await setup()
    await until(lambda: cloud.socket_count == 1)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await until(lambda: cloud.sockets[0].closed)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_nothing_private_in_diagnostics_and_logs(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.ctek_cs_one")
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["chargers"][0]["state"]["voltage"] == 13.4
    cloud.status[LIST] = 500
    await poll(hass, clock)
    ours = [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("custom_components.ctek_cs_one")
    ]
    assert ours
    text = json.dumps(diagnostics) + "\n".join(ours)
    for private in (
        USERNAME,
        CLIENT_ID,
        CLIENT_SECRET,
        DEVICE_ID,
        MAC,
        PASSKEY,
        "Test charger",
        "Secret Owner",
        "access-1",
        "refresh-1",
    ):
        assert private not in text


async def test_idle_readings_expire(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup, clock: Clock
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    clock.tick(timedelta(minutes=24))
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    entry.runtime_data.async_update_listeners()
    assert value(hass, "phase") == "idle"
    clock.tick(timedelta(minutes=2))
    entry.runtime_data.async_update_listeners()
    assert value(hass, "phase") == STATE_UNAVAILABLE


async def test_units_and_errors(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup
) -> None:
    cloud.last_state = state(error_recoverable=True)
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    assert value(hass, "critical_error", "binary_sensor") == "off"
    assert value(hass, "recoverable_error", "binary_sensor") == "on"
    units = {
        name: hass.states.get(f"sensor.test_charger_{name}").attributes[  # type: ignore[union-attr]
            "unit_of_measurement"
        ]
        for name in (
            "voltage",
            "current",
            "battery",
            "charge_delivered_in_30_days",
            "charge_delivered_this_session",
        )
    }
    assert list(units.values()) == ["V", "A", "%", "Ah", "Ah"]


async def test_history_covers_the_previous_month(
    hass: HomeAssistant, cloud: FakeCloud, setup: Setup
) -> None:
    ended = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=29)
    cloud.history[ended.date().replace(day=1).isoformat()] = [
        {"time": ended.isoformat(), "duration": 60, "energy_used": 5}
    ]
    await setup()
    assert float(value(hass, "charge_delivered_in_30_days")) == 5
