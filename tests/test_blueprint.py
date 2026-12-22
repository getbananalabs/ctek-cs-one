"""Tests of the blueprint that asks for the vehicle."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
import shutil
import sys
from types import ModuleType

import probatio as vol
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    template,
)
from homeassistant.helpers.typing import ConfigType, TemplateVarsType
from homeassistant.setup import async_setup_component

from .conftest import Clock, add_vehicle, until
from .fake_cloud import FakeCloud, idle_state
from .test_vehicles import (
    CAMPER_TOTAL,
    CONFIRM,
    FAMILY_TOTAL,
    SELECT,
    get,
    select,
    started,
)

type Setup = Callable[[], Awaitable[None]]

BLUEPRINT = Path(__file__).parent.parent / "blueprints/automation/ctek_cs_one"
ANSWER = "mobile_app_notification_action"


@pytest.fixture
def notifications(hass: HomeAssistant) -> list[ServiceCall]:
    return async_mock_service(hass, "notify", "mobile_app_test_phone")


@pytest.fixture
def phone(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    notifications: list[ServiceCall],
) -> str:
    """A phone with the app.

    The real notify action of the app needs libraries that the tests do not have,
    so a stand-in renders and sends the same data.
    """

    async def notify(
        hass: HomeAssistant,
        config: ConfigType,
        variables: TemplateVarsType,
        context: Context | None,
    ) -> None:
        data = {
            key: template.render_complex(config[key], variables)
            for key in ("message", "title", "data")
            if key in config
        }
        await hass.services.async_call(
            "notify", "mobile_app_test_phone", data, blocking=True, context=context
        )

    package = ModuleType("homeassistant.components.mobile_app")
    package.__path__ = []
    platform = ModuleType("homeassistant.components.mobile_app.device_action")
    platform.ACTION_SCHEMA = cv.DEVICE_ACTION_BASE_SCHEMA.extend(  # type: ignore[attr-defined]
        {
            vol.Required("type"): "notify",
            vol.Required("message"): cv.template,
            vol.Optional("title"): cv.template,
            vol.Optional("data"): cv.template_complex,
        }
    )
    platform.async_call_action_from_config = notify  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, platform.__name__, platform)
    entry = MockConfigEntry(domain="mobile_app")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("mobile_app", "phone")},
        name="Test phone",
    )
    return device.id


@pytest.fixture
async def automation(hass: HomeAssistant, tmp_path: Path, phone: str) -> None:
    hass.config.config_dir = str(tmp_path)
    shutil.copytree(BLUEPRINT, tmp_path / "blueprints/automation/ctek_cs_one")
    blueprint = {
        "path": "ctek_cs_one/ask_for_vehicle.yaml",
        "input": {
            "vehicle_entity": SELECT,
            "phone": phone,
            "delay": {"seconds": 0},
        },
    }
    assert await async_setup_component(
        hass, "automation", {"automation": {"use_blueprint": blueprint}}
    )


def buttons(notification: ServiceCall) -> list[dict[str, str]]:
    return notification.data["data"]["actions"]  # type: ignore[no-any-return]


async def answer(hass: HomeAssistant, action: str) -> None:
    hass.bus.async_fire(ANSWER, {"action": action})
    # The automation keeps nothing waiting, so all of its work can be awaited.
    await hass.async_block_till_done()


async def test_the_answer_is_saved(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
    automation: None,
    notifications: list[ServiceCall],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await cloud.send(started(1))
    await until(lambda: len(notifications) == 1)
    sent = notifications[0].data
    assert sent["title"] == "Which vehicle is charging?"
    assert sent["message"] == (
        "Test charger has started a charge. Without an answer it stays with Family car."
    )
    session_id = get(hass, SELECT).attributes["session_id"]
    assert sent["data"]["tag"] == f"ctek_cs_one_{session_id}"
    assert buttons(notifications[0]) == [
        {
            "action": f"CTEK_CS_ONE|{SELECT}|{session_id}|{vehicles[name]}",
            "title": name,
        }
        for name in ("Family car", "Camper")
    ]

    # Answers to other notifications, or for another charger, are not for us.
    await answer(hass, "SOMETHING_ELSE")
    await answer(hass, f"CTEK_CS_ONE|select.other_vehicle|{session_id}|x")
    assert get(hass, SELECT).attributes["confirmed"] is False
    await answer(hass, buttons(notifications[0])[1]["action"])
    assert get(hass, SELECT).attributes["confirmed"] is True
    assert get(hass, SELECT).state == "Camper"
    # Confirming the running charge removes the question, once.
    assert [call.data["message"] for call in notifications[1:]] == [
        "clear_notification"
    ]
    assert notifications[1].data["data"] == {"tag": sent["data"]["tag"]}


async def test_the_guess_is_the_first_button(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
    automation: None,
    notifications: list[ServiceCall],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await cloud.send(started(3))
    await until(lambda: len(notifications) == 1)
    await answer(hass, buttons(notifications[0])[1]["action"])
    await cloud.send(idle_state())
    await until(lambda: get(hass, SELECT).attributes["session_id"] is None)
    await cloud.send(started(1))
    await until(lambda: len(notifications) == 3)
    assert [button["title"] for button in buttons(notifications[2])] == [
        "Camper",
        "Family car",
    ]


async def test_late_answer_after_the_charge_ended(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
    automation: None,
    notifications: list[ServiceCall],
    clock: Clock,
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await cloud.send(started(3))
    await until(lambda: len(notifications) == 1)
    tag = notifications[0].data["data"]["tag"]
    await cloud.send(idle_state())
    await until(lambda: get(hass, SELECT).attributes["session_id"] is None)
    # Long after the twelve hours that the old blueprint waited for an answer.
    clock.tick(timedelta(days=1))
    async_fire_time_changed(hass, datetime.now(UTC) + timedelta(days=1))
    await hass.async_block_till_done()
    assert len(notifications) == 1
    await answer(hass, buttons(notifications[0])[1]["action"])
    (charge,) = get(hass, CAMPER_TOTAL).attributes["charges"]
    assert charge["confirmed"] is True
    assert not get(hass, FAMILY_TOTAL).attributes["charges"]
    # The charge is over, so the answer removes the question itself.
    assert notifications[1].data == {
        "message": "clear_notification",
        "data": {"tag": tag},
    }


async def test_a_reload_does_not_ask_again(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    vehicles: dict[str, str],
    automation: None,
    notifications: list[ServiceCall],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await cloud.send(started(1))
    await until(lambda: len(notifications) == 1)
    cloud.last_state = started(0)
    await hass.config_entries.async_reload(entry.entry_id)
    await until(lambda: get(hass, SELECT).attributes.get("confirmed") is False)
    await hass.async_block_till_done()
    assert len(notifications) == 1
    # The question from before the reload still works.
    await answer(hass, buttons(notifications[0])[0]["action"])
    assert get(hass, SELECT).attributes["confirmed"] is True


async def test_confirming_elsewhere_removes_the_question(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    vehicles: dict[str, str],
    automation: None,
    notifications: list[ServiceCall],
) -> None:
    cloud.last_state = idle_state()
    await setup()
    await cloud.send(started(1))
    await until(lambda: len(notifications) == 1)
    await hass.services.async_call(
        "button", "press", {"entity_id": CONFIRM}, blocking=True
    )
    await hass.async_block_till_done()
    assert len(notifications) == 2
    assert notifications[1].data["message"] == "clear_notification"
    assert notifications[1].data["data"] == {
        "tag": notifications[0].data["data"]["tag"]
    }
    # A charge confirmed in advance asks nothing and removes nothing.
    await cloud.send(idle_state())
    await until(lambda: get(hass, SELECT).attributes["session_id"] is None)
    await select(hass, "Family car")
    await cloud.send(started(0))
    await until(lambda: get(hass, SELECT).attributes["session_id"] is not None)
    await hass.async_block_till_done()
    assert len(notifications) == 2


async def test_one_vehicle_asks_nothing(
    hass: HomeAssistant,
    cloud: FakeCloud,
    setup: Setup,
    entry: MockConfigEntry,
    automation: None,
    notifications: list[ServiceCall],
) -> None:
    add_vehicle(hass, entry, "Family car")
    cloud.last_state = idle_state()
    await setup()
    await cloud.send(started(1))
    await until(lambda: get(hass, SELECT).attributes["session_id"] is not None)
    await hass.async_block_till_done()
    assert notifications == []
