"""Tests of vehicles, sessions and the vehicle entities."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from itertools import pairwise
import json
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.const import (
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    device_registry as dr,
    entity_platform,
    entity_registry as er,
)

from custom_components.ctek_cs_one import async_remove_config_entry_device
from custom_components.ctek_cs_one.const import DOMAIN
from custom_components.ctek_cs_one.coordinator import vehicle_identifier
from custom_components.ctek_cs_one.diagnostics import async_get_config_entry_diagnostics

from .conftest import Clock, add_vehicle, until
from .fake_cloud import (
    PASSWORD,
    FakeCloud,
    device,
    history_record,
    idle_state,
    state,
)
from .test_init import poll, value

type Setup = Callable[[], Awaitable[None]]

SELECT = "select.test_charger_vehicle"
CONFIRM = "button.test_charger_confirm_vehicle"
UNCONFIRMED = "binary_sensor.test_charger_vehicle_needs_confirmation"
EVENTS = "event.test_charger_charge_events"
FAMILY_TOTAL = "sensor.family_car_charge_delivered_in_30_days"
CAMPER_TOTAL = "sensor.camper_charge_delivered_in_30_days"
CAMPER_LAST = "sensor.camper_last_charge"


def get(hass: HomeAssistant, entity_id: str) -> State:
    found = hass.states.get(entity_id)
    assert found is not None, entity_id
    return found


def store(hass_storage: dict[str, Any], entry: MockConfigEntry) -> dict[str, Any]:
    return hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]  # type: ignore[no-any-return]


def started(minutes_ago: float, **changes: Any) -> dict[str, Any]:
    time = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return state(timestamp=time.isoformat(), sampled_current=6000, **changes)


async def select(hass: HomeAssistant, option: str) -> None:
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": SELECT, "option": option},
        blocking=True,
    )


def saved(
    session_id: str, last_seen: datetime, vehicle: str, **changes: Any
) -> dict[str, Any]:
    """A session as the storage keeps it."""
    return {
        "id": session_id,
        "charger": "TEST-0001",
        "started": (last_seen - timedelta(hours=1)).isoformat(),
        "last_seen": last_seen.isoformat(),
        "vehicle": vehicle,
        "confirmed": True,
        **changes,
    }


def stored(
    hass_storage: dict[str, Any], entry: MockConfigEntry, *sessions: dict[str, Any]
) -> None:
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}",
        "data": {"sessions": list(sessions), "preselected": {}},
    }


async def assign(hass: HomeAssistant, **data: Any) -> None:
    await hass.services.async_call(
        DOMAIN, "assign_vehicle", {"entity_id": SELECT, **data}, blocking=True
    )


async def test_without_vehicles_nothing_changes(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    await setup()
    await until(lambda: value(hass, "voltage") == "13.4")
    await cloud.send(idle_state())
    await until(lambda: value(hass, "phase") == "idle")
    assert entry.runtime_data.book is None
    registry = er.async_get(hass)
    domains = {
        entity.domain
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert domains == {"binary_sensor", "sensor", "update"}
    assert hass.states.get(UNCONFIRMED) is None
    coordinator = entry.runtime_data
    with pytest.raises(RuntimeError):
        coordinator.sessions  # noqa: B018
    await hass.config_entries.async_unload(entry.entry_id)
    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage


async def test_a_charge_asks_for_the_vehicle(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    assert get(hass, SELECT).state == "Family car"
    assert get(hass, SELECT).attributes["options"] == ["Family car", "Camper"]
    assert get(hass, SELECT).attributes["session_id"] is None
    assert get(hass, UNCONFIRMED).state == "off"
    assert get(hass, EVENTS).state == STATE_UNKNOWN
    assert get(hass, FAMILY_TOTAL).state == "0.0"
    assert get(hass, CAMPER_LAST).state == STATE_UNKNOWN

    await cloud.send(started(4))
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    attributes = get(hass, SELECT).attributes
    session_id = attributes["session_id"]
    assert attributes["confirmed"] is False
    event = get(hass, EVENTS).attributes
    assert event["event_type"] == "session_started"
    assert (event["session_id"], event["vehicle"]) == (session_id, "Family car")
    assert event["confirmed"] is False

    await select(hass, "Camper")
    assert get(hass, SELECT).state == "Camper"
    assert get(hass, SELECT).attributes["confirmed"] is True
    assert get(hass, UNCONFIRMED).state == "off"

    await cloud.send(started(0))
    await cloud.send(idle_state())
    await until(lambda: get(hass, EVENTS).attributes["event_type"] == "session_ended")
    event = get(hass, EVENTS).attributes
    assert (event["vehicle"], event["confirmed"]) == ("Camper", True)
    assert event["amp_hours"] == pytest.approx(0.4, abs=0.01)
    assert event["minutes"] == 4
    assert float(get(hass, CAMPER_TOTAL).state) == pytest.approx(0.4, abs=0.01)
    assert get(hass, FAMILY_TOTAL).state == "0.0"
    assert get(hass, CAMPER_LAST).state != STATE_UNKNOWN
    (charge,) = get(hass, CAMPER_TOTAL).attributes["charges"]
    assert charge["session_id"] == session_id
    assert charge["confirmed"] is True
    # The next charge guesses the vehicle of this one.
    assert get(hass, SELECT).state == "Camper"
    assert get(hass, SELECT).attributes["session_id"] is None


async def test_vehicle_chosen_in_advance(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    await select(hass, "Camper")
    assert get(hass, SELECT).state == "Camper"
    await cloud.send(started(0))
    await until(lambda: get(hass, EVENTS).state != STATE_UNKNOWN)
    assert get(hass, EVENTS).attributes["confirmed"] is True
    assert get(hass, UNCONFIRMED).state == "off"
    with pytest.raises(ServiceValidationError):
        await select(hass, "Removed car")


async def test_assign_vehicle(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    with pytest.raises(ServiceValidationError) as raised:
        await assign(hass, vehicle="Camper")
    assert raised.value.translation_key == "no_session"

    await cloud.send(started(3))
    await cloud.send(started(0))
    await cloud.send(idle_state())
    await until(lambda: get(hass, EVENTS).attributes["event_type"] == "session_ended")
    session_id = get(hass, EVENTS).attributes["session_id"]
    assert get(hass, FAMILY_TOTAL).attributes["charges"]

    # The latest charge, by a name in other letter case.
    await assign(hass, vehicle=" camper ")
    assert not get(hass, FAMILY_TOTAL).attributes["charges"]
    assert get(hass, CAMPER_TOTAL).attributes["charges"][0]["confirmed"] is True
    await assign(hass, vehicle="Family car", session_id=session_id)
    assert get(hass, FAMILY_TOTAL).attributes["charges"]

    with pytest.raises(ServiceValidationError) as raised:
        await assign(hass, vehicle="Camper", session_id="missing")
    assert raised.value.translation_key == "unknown_session"
    with pytest.raises(ServiceValidationError) as raised:
        await assign(hass, vehicle="Boat")
    assert raised.value.translation_key == "unknown_vehicle"
    # The message may end up in the log, so it names no vehicle.
    assert not raised.value.translation_placeholders
    assert "Family car" not in str(raised.value)
    # Automations can use the ID of a vehicle, which survives renaming.
    ids = get(hass, SELECT).attributes["vehicle_ids"]
    assert ids == vehicles
    await assign(hass, vehicle=ids["Camper"], session_id=session_id)
    assert get(hass, CAMPER_TOTAL).attributes["charges"][0]["session_id"] == session_id


async def test_session_survives_a_restart(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    hass_storage: dict[str, Any],
) -> None:
    cloud.last_state = started(2)
    await setup()
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    session_id = get(hass, SELECT).attributes["session_id"]
    await select(hass, "Camper")

    cloud.last_state = started(0)
    await hass.config_entries.async_reload(entry.entry_id)
    (saved,) = store(hass_storage, entry)["sessions"]
    assert saved["vehicle"] == vehicles["Camper"]
    assert saved["confirmed"] is True
    await until(lambda: value(hass, "voltage") == "13.4")
    assert get(hass, SELECT).attributes["session_id"] == session_id
    assert get(hass, SELECT).state == "Camper"
    assert get(hass, UNCONFIRMED).state == "off"


async def test_charge_from_the_cloud_history(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
    clock: Clock,
) -> None:
    # Home Assistant started in the middle of this charge.
    cloud.last_state = started(3)
    await setup()
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    await cloud.send(idle_state(timestamp=clock.iso()))
    await until(lambda: get(hass, EVENTS).attributes["event_type"] == "session_ended")
    assert get(hass, EVENTS).attributes["amp_hours"] is None
    assert get(hass, FAMILY_TOTAL).state == "0.0"
    ended = clock.utcnow().replace(tzinfo=None)
    month = ended.date().replace(day=1).isoformat()
    cloud.history[month] = [history_record(ended, 240, 12.5)]
    await poll(hass, clock)
    assert get(hass, FAMILY_TOTAL).state == "12.5"
    assert get(hass, FAMILY_TOTAL).attributes["charges"][0]["minutes"] == 240


async def test_vehicles_in_the_user_interface(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
) -> None:
    await setup()
    assert hass.states.get(SELECT) is None
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (entry.entry_id, "vehicle"), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    for name, error in (
        ("   ", "name_empty"),
        ("x" * 41, "name_too_long"),
    ):
        result = await flows.async_configure(result["flow_id"], {"name": name})
        assert result["errors"] == {"name": error}
    result = await flows.async_configure(result["flow_id"], {"name": " Family  car "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await until(lambda: hass.states.get(SELECT) is not None)
    assert get(hass, SELECT).attributes["options"] == ["Family car"]
    assert hass.states.get(FAMILY_TOTAL) is not None

    result = await flows.async_init(
        (entry.entry_id, "vehicle"), context={"source": SOURCE_USER}
    )
    result = await flows.async_configure(result["flow_id"], {"name": "FAMILY CAR"})
    assert result["errors"] == {"name": "name_exists"}
    result = await flows.async_configure(result["flow_id"], {"name": "Camper"})
    await hass.async_block_till_done()
    await until(lambda: hass.states.get(CAMPER_TOTAL) is not None)

    # Renaming keeps the vehicle, its device and its entities.
    (family,) = (
        subentry
        for subentry in entry.subentries.values()
        if subentry.title == "Family car"
    )
    result = await flows.async_init(
        (entry.entry_id, "vehicle"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": family.subentry_id},
    )
    assert result["description_placeholders"] == {"name": "Family car"}
    result = await flows.async_configure(result["flow_id"], {"name": "camper"})
    assert result["errors"] == {"name": "name_exists"}
    result = await flows.async_configure(result["flow_id"], {"name": "Family car"})
    assert result["type"] is FlowResultType.ABORT
    result = await flows.async_init(
        (entry.entry_id, "vehicle"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": family.subentry_id},
    )
    result = await flows.async_configure(result["flow_id"], {"name": "Estate"})
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    await until(lambda: get(hass, SELECT).attributes["options"] == ["Estate", "Camper"])
    devices = dr.async_get(hass)
    vehicle_device = devices.async_get_device_by_identifier(
        (DOMAIN, vehicle_identifier(family.subentry_id)), entry.entry_id
    )
    assert vehicle_device is not None
    assert vehicle_device.name == "Estate"
    assert hass.states.get(FAMILY_TOTAL) is not None
    # A vehicle is removed from the list of vehicles, not as a device.
    assert not await async_remove_config_entry_device(hass, entry, vehicle_device)

    # Removing vehicles removes their devices, and the last one the rest.
    for subentry_id in list(entry.subentries):
        assert hass.config_entries.async_remove_subentry(entry, subentry_id)
        await hass.async_block_till_done()
    await until(lambda: hass.states.get(SELECT) is None)
    assert devices.async_get(vehicle_device.id) is None
    assert hass.states.get(CAMPER_TOTAL) is None
    registry = er.async_get(hass)
    assert registry.async_get(UNCONFIRMED) is None
    assert registry.async_get(EVENTS) is None
    assert hass.states.get("sensor.test_charger_voltage") is not None


async def test_vehicle_devices_are_not_chargers(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    clock: Clock,
) -> None:
    await setup()
    for _ in range(4):
        await poll(hass, clock)
    assert hass.states.get(FAMILY_TOTAL) is not None
    assert dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, vehicle_identifier(vehicles["Camper"])), entry.entry_id
    )


async def test_no_names_in_diagnostics(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
) -> None:
    await setup()
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["vehicles"] == 2
    sessions = diagnostics["chargers"][0]["sessions"]
    assert sessions["stored"] == 1
    assert sessions["end_unknown"] == 0
    assert sessions["running"]["confirmed"] is False
    assert sessions["running"]["vehicle_known"] is True
    text = json.dumps(diagnostics)
    session_id = get(hass, SELECT).attributes["session_id"]
    for private in ("Family car", "Camper", session_id, *vehicles.values()):
        assert private not in text


async def test_removed_account_leaves_no_sessions(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    hass_storage: dict[str, Any],
) -> None:
    await setup()
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    await hass.config_entries.async_unload(entry.entry_id)
    assert store(hass_storage, entry)["sessions"]
    await hass.config_entries.async_remove(entry.entry_id)
    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage


@pytest.mark.parametrize("password", [PASSWORD, "new password"])
async def test_new_credentials_reload_a_loaded_account_once(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    password: str,
) -> None:
    await setup()
    cloud.password = password
    result = await entry.start_reconfigure_flow(hass)
    with patch.object(
        hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload
    ) as reload:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"password": password}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert reload.call_count == 1


async def test_confirm_the_guessed_vehicle(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    assert get(hass, CONFIRM).state == STATE_UNAVAILABLE

    await cloud.send(started(4))
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    assert get(hass, CONFIRM).state == STATE_UNKNOWN
    await hass.services.async_call(
        "button", "press", {"entity_id": CONFIRM}, blocking=True
    )
    assert get(hass, SELECT).state == "Family car"
    assert get(hass, SELECT).attributes["confirmed"] is True
    assert get(hass, UNCONFIRMED).state == "off"
    assert get(hass, CONFIRM).state == STATE_UNAVAILABLE

    # Pressed from an older screen, it changes nothing.
    (platform,) = (
        platform
        for platform in entity_platform.async_get_platforms(hass, DOMAIN)
        if platform.domain == "button"
    )
    with pytest.raises(ServiceValidationError) as raised:
        await platform.entities[CONFIRM].async_press()  # type: ignore[attr-defined]
    assert raised.value.translation_key == "nothing_to_confirm"


async def test_end_after_a_gap_takes_the_cloud_history(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
    clock: Clock,
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    await cloud.send(started(0))
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    # The charger went silent for 45 minutes and then reports the charge over.
    clock.tick(timedelta(minutes=45))
    await cloud.send(idle_state(timestamp=clock.iso()))
    await until(lambda: get(hass, EVENTS).attributes["event_type"] == "session_ended")
    event = get(hass, EVENTS).attributes
    assert (event["minutes"], event["amp_hours"], event["discarded"]) == (
        None,
        None,
        False,
    )
    assert value(hass, "charge_delivered_this_session") == STATE_UNKNOWN
    assert get(hass, FAMILY_TOTAL).state == "0.0"
    assert get(hass, FAMILY_TOTAL).attributes["unmeasured_charges"] == 1

    ended = (clock.utcnow() - timedelta(minutes=20)).replace(tzinfo=None)
    month = ended.date().replace(day=1).isoformat()
    cloud.history[month] = [history_record(ended, 25, 3.5)]
    await poll(hass, clock)
    assert get(hass, FAMILY_TOTAL).state == "3.5"
    assert get(hass, FAMILY_TOTAL).attributes["unmeasured_charges"] == 0
    (charge,) = get(hass, FAMILY_TOTAL).attributes["charges"]
    assert charge["minutes"] == 25
    assert datetime.fromisoformat(charge["ended"]) == ended.replace(tzinfo=UTC)


async def test_old_running_charge_is_closed_on_start(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    hass_storage: dict[str, Any],
) -> None:
    last_seen = datetime.now(UTC) - timedelta(days=3)
    stored(hass_storage, entry, saved("01OLD", last_seen, vehicles["Camper"]))
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    assert get(hass, SELECT).attributes["session_id"] is None
    assert get(hass, UNCONFIRMED).state == "off"
    (charge,) = get(hass, CAMPER_TOTAL).attributes["charges"]
    assert charge["minutes"] is None
    assert datetime.fromisoformat(charge["ended"]) == last_seen
    assert get(hass, CAMPER_TOTAL).attributes["unmeasured_charges"] == 1
    # Nothing new happened, so there is no event.
    assert get(hass, EVENTS).state == STATE_UNKNOWN


async def test_removing_the_last_vehicle_closes_the_charge(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    hass_storage: dict[str, Any],
) -> None:
    cloud.last_state = started(2)
    await setup()
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    for subentry_id in list(entry.subentries):
        assert hass.config_entries.async_remove_subentry(entry, subentry_id)
        await hass.async_block_till_done()
    await until(lambda: hass.states.get(SELECT) is None)
    (session,) = store(hass_storage, entry)["sessions"]
    assert session["ended"] is not None
    assert session["ended_before"] is not None
    assert session["minutes"] is None

    # A vehicle added much later does not continue the old charge.
    cloud.last_state = idle_state()
    add_vehicle(hass, entry, "Camper")
    await hass.async_block_till_done()
    await until(lambda: hass.states.get(SELECT) is not None)
    assert get(hass, SELECT).attributes["session_id"] is None


async def test_time_from_the_future_is_not_used(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    await cloud.send(started(4))
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    future = datetime.now(UTC) + timedelta(hours=2)
    await cloud.send(state(timestamp=future.isoformat()))
    await cloud.send(idle_state(timestamp=future.isoformat()))
    await until(lambda: get(hass, EVENTS).attributes["event_type"] == "session_ended")
    assert get(hass, EVENTS).attributes["minutes"] == 4
    (session,) = entry.runtime_data.sessions.sessions
    # The charger was idle before, so this is the real start.
    assert session.start_seen is True
    assert session.ended is not None
    assert session.ended <= datetime.now(UTC)


async def test_two_chargers_keep_their_own_charges(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
) -> None:
    cloud.devices = [device(), device("TEST-0002", device_alias="Second")]
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: "TEST-0002" in cloud.socket_devices)
    await until(lambda: hass.states.get("select.second_vehicle") is not None)
    await select(hass, "Camper")
    await cloud.send_to("TEST-0002", started(4))
    await until(
        lambda: (
            get(hass, "binary_sensor.second_vehicle_needs_confirmation").state == "on"
        )
    )
    second = get(hass, "select.second_vehicle")
    # The guess is the vehicle of the other charger's last charge, or the first.
    assert second.state == "Family car"
    assert get(hass, "button.second_confirm_vehicle").state == STATE_UNKNOWN
    # The choice in advance stays with its own charger.
    assert get(hass, SELECT).state == "Camper"
    assert get(hass, SELECT).attributes["session_id"] is None
    assert get(hass, CONFIRM).state == STATE_UNAVAILABLE
    with pytest.raises(ServiceValidationError) as raised:
        await assign(hass, vehicle="Camper", session_id=second.attributes["session_id"])
    assert raised.value.translation_key == "unknown_session"


async def test_stopping_home_assistant_saves_the_charges(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    hass_storage: dict[str, Any],
) -> None:
    cloud.last_state = started(2)
    await setup()
    await until(lambda: get(hass, UNCONFIRMED).state == "on")
    await select(hass, "Camper")
    # The choice waits a few seconds before it is written.
    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    (session,) = store(hass_storage, entry)["sessions"]
    assert (session["vehicle"], session["confirmed"]) == (vehicles["Camper"], True)


CHARGER_TOTAL = "sensor.test_charger_charge_delivered_in_30_days"


async def test_facts_of_a_charge_survive_a_restart(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    hass_storage: dict[str, Any],
    clock: Clock,
) -> None:
    start = datetime.now(UTC) - timedelta(minutes=4.5)
    # Minutes after the start, the charger state and the voltage. The current
    # is 6 A all the time.
    readings = (
        (0, 4, 12.6),
        (0.5, 4, 12.45),
        # Under charge, so not the resting voltage.
        (1, 5, 12.3),
        (1.5, 5, 13.0),
        (3.5, 5, 14.1),
        (4.5, 6, 13.6),
    )

    def at(minutes: float, code: int, voltage: float) -> dict[str, Any]:
        time = (start + timedelta(minutes=minutes)).isoformat()
        return state(
            timestamp=time,
            charger_state=code,
            sampled_voltage=voltage * 1000,
            sampled_current=6000,
        )

    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    for reading in readings[:4]:
        await cloud.send(at(*reading))
    await until(lambda: value(hass, "voltage") == "13.0")
    # Home Assistant restarts in the middle of the charge.
    cloud.last_state = at(*readings[3])
    await hass.config_entries.async_reload(entry.entry_id)
    await until(lambda: value(hass, "voltage") == "13.0")
    (saved,) = store(hass_storage, entry)["sessions"]
    assert (saved["connect_voltage"], saved["top_phase"]) == (12.45, "bulk")
    for reading in readings[4:]:
        await cloud.send(at(*reading))
    await until(lambda: value(hass, "phase") == "float")
    await cloud.send(idle_state(timestamp=clock.iso()))
    await until(lambda: get(hass, EVENTS).attributes["event_type"] == "session_ended")

    energy = sum(
        (before[2] + after[2]) / 2 * 6 * (after[0] - before[0]) / 60 / 1000
        for before, after in pairwise(readings)
    )
    event = get(hass, EVENTS).attributes
    assert event["started"] == start.isoformat()
    assert event["ended"] is not None
    assert event["kilowatt_hours"] == pytest.approx(energy, abs=1e-4)
    assert event["energy_estimated"] is False
    assert (event["connect_voltage"], event["disconnect_voltage"]) == (12.45, 13.6)
    assert event["top_phase"] == "float"
    (charge,) = get(hass, FAMILY_TOTAL).attributes["charges"]
    assert charge == {
        "session_id": event["session_id"],
        "started": event["started"],
        "ended": event["ended"],
        "minutes": event["minutes"],
        "amp_hours": event["amp_hours"],
        "kilowatt_hours": event["kilowatt_hours"],
        "energy_estimated": False,
        "connect_voltage": 12.45,
        "disconnect_voltage": 13.6,
        "top_phase": "float",
        "confirmed": False,
    }

    # The cloud history replaces the charge, and the energy follows it.
    ended = clock.utcnow().replace(tzinfo=None)
    month = ended.date().replace(day=1).isoformat()
    cloud.history[month] = [
        history_record(ended, 5, 0.5),
        # A charge that Home Assistant did not follow.
        history_record(ended - timedelta(hours=3), 60, 4.0),
    ]
    await poll(hass, clock)
    (charge,) = get(hass, FAMILY_TOTAL).attributes["charges"]
    assert charge["amp_hours"] == 0.5
    assert charge["kilowatt_hours"] == pytest.approx(
        event["kilowatt_hours"] * 0.5 / event["amp_hours"], abs=1e-4
    )
    assert charge["energy_estimated"] is False
    unfollowed, followed = get(hass, CHARGER_TOTAL).attributes["charges"]
    # One charge, the same in the list of the charger and of the vehicle.
    assert followed == {**charge, "vehicle": "Family car"}
    started = ended.replace(tzinfo=UTC) - timedelta(hours=4)
    assert unfollowed == {
        "session_id": None,
        "started": started.isoformat(),
        "ended": (started + timedelta(hours=1)).isoformat(),
        "minutes": 60,
        "amp_hours": 4.0,
        "kilowatt_hours": None,
        "energy_estimated": None,
        "connect_voltage": None,
        "disconnect_voltage": None,
        "top_phase": None,
        "confirmed": None,
        "vehicle": None,
    }

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    sessions = diagnostics["chargers"][0]["sessions"]
    assert (sessions["energy_measured"], sessions["energy_estimated"]) == (1, 0)
    assert sessions["connect_voltage_known"] == 1
    assert sessions["top_phase"] == {"float": 1}


async def test_charges_of_release_0_2_0(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    hass_storage: dict[str, Any],
) -> None:
    last_seen = datetime.now(UTC) - timedelta(hours=2)
    old = saved(
        "01OLD",
        last_seen,
        vehicles["Camper"],
        ended=last_seen.isoformat(),
        minutes=60,
        amp_hours=3.0,
        source="cloud",
        cloud_ended=last_seen.isoformat(),
    )
    stored(hass_storage, entry, old)
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    (charge,) = get(hass, CAMPER_TOTAL).attributes["charges"]
    assert charge["amp_hours"] == 3.0
    for key in (
        "kilowatt_hours",
        "energy_estimated",
        "connect_voltage",
        "disconnect_voltage",
        "top_phase",
    ):
        assert charge[key] is None, key
    data = hass_storage[f"{DOMAIN}.{entry.entry_id}"]
    assert (data["version"], data["minor_version"]) == (1, 3)
    assert data["data"]["sessions"][0]["cloud_started"] == last_seen.isoformat()
    assert data["data"]["sessions"][0]["top_phase"] is None


async def test_store_of_release_0_3_3_is_kept_as_it_is(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    hass_storage: dict[str, Any],
) -> None:
    """Data saved by release 0.3.3 is read and saved again without a change."""
    now = datetime.now(UTC)

    def iso(hours_ago: float) -> str:
        return (now - timedelta(hours=hours_ago)).isoformat()

    measured = saved(
        "01MEASURED",
        now - timedelta(hours=30),
        vehicles["Family car"],
        started=iso(32),
        ended=iso(30),
        amp_hours=4.25,
        minutes=120,
        source="measured",
        cloud_started=None,
        cloud_ended=None,
        ended_before=None,
        start_seen=True,
        kilowatt_hours=0.0561,
        energy_estimated=False,
        connect_voltage=12.41,
        disconnect_voltage=13.2,
        top_phase="float",
    )
    from_cloud = saved(
        "01CLOUD",
        now - timedelta(hours=10),
        vehicles["Camper"],
        started=iso(12),
        ended=iso(10),
        confirmed=False,
        amp_hours=3.0,
        minutes=118,
        source="cloud",
        cloud_started=iso(12),
        cloud_ended=iso(12),
        ended_before=None,
        start_seen=False,
        kilowatt_hours=0.0408,
        energy_estimated=True,
        connect_voltage=None,
        disconnect_voltage=13.1,
        top_phase="absorption",
    )
    end_unknown = saved(
        "01UNKNOWN",
        now - timedelta(hours=5),
        vehicles["Family car"],
        started=iso(6),
        ended=iso(5),
        amp_hours=None,
        minutes=None,
        source=None,
        cloud_started=None,
        cloud_ended=None,
        ended_before=iso(4),
        start_seen=True,
        kilowatt_hours=None,
        energy_estimated=None,
        connect_voltage=12.6,
        disconnect_voltage=None,
        top_phase="bulk",
    )
    data = {
        "sessions": [measured, from_cloud, end_unknown],
        "preselected": {"TEST-0001": vehicles["Camper"]},
    }
    key = f"{DOMAIN}.{entry.entry_id}"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 3,
        "key": key,
        "data": json.loads(json.dumps(data)),
    }
    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    assert get(hass, SELECT).state == "Camper"
    original = hass_storage[key]
    assert await hass.config_entries.async_unload(entry.entry_id)
    written = hass_storage[key]
    # Unloading saved the sessions again.
    assert written is not original
    assert (written["version"], written["minor_version"]) == (1, 3)
    assert json.loads(json.dumps(written["data"])) == data


async def test_first_vehicle_added_during_a_charge(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    clock: Clock,
) -> None:
    start = datetime.now(UTC) - timedelta(minutes=40)

    def at(minutes: float, voltage: float) -> dict[str, Any]:
        time = (start + timedelta(minutes=minutes)).isoformat()
        return state(
            timestamp=time, sampled_voltage=voltage * 1000, sampled_current=3000
        )

    cloud.last_state = idle_state()
    await setup()
    await until(lambda: value(hass, "phase") == "idle")
    # A charge runs for a while without vehicles.
    for minutes, voltage in ((0, 12.3), (10, 13.6), (20, 14.2), (36, 14.3)):
        await cloud.send(at(minutes, voltage))
    await until(lambda: value(hass, "voltage") == "14.3")
    # Adding the first vehicle reloads the account in the middle of the charge.
    cloud.last_state = at(38, 14.4)
    add_vehicle(hass, entry, "Family car")
    await hass.async_block_till_done()
    await until(lambda: hass.states.get(SELECT) is not None)
    await until(lambda: value(hass, "voltage") == "14.4")
    await cloud.send(at(39.5, 14.35))
    await cloud.send(idle_state(timestamp=clock.iso()))
    await until(
        lambda: get(hass, EVENTS).attributes.get("event_type") == "session_ended"
    )
    event = get(hass, EVENTS).attributes
    # Home Assistant joined the charge, so the voltage under charge is not taken
    # for the resting one.
    assert event["connect_voltage"] is None
    (session,) = entry.runtime_data.sessions.sessions
    assert session.start_seen is False

    # The cloud record of the charge is not mistaken for an earlier charge, and
    # it tells the start.
    ended = clock.utcnow().replace(tzinfo=None)
    month = ended.date().replace(day=1).isoformat()
    cloud.history[month] = [history_record(ended, 40, 2.0)]
    await poll(hass, clock)
    (charge,) = get(hass, FAMILY_TOTAL).attributes["charges"]
    assert (charge["minutes"], charge["amp_hours"]) == (40, 2.0)
    started = datetime.fromisoformat(charge["started"])
    assert started == ended.replace(tzinfo=UTC) - timedelta(minutes=40)
    assert charge["connect_voltage"] is None
