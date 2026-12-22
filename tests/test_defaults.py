"""Tests of the entities as a new user gets them."""

from collections.abc import Awaitable, Callable

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


async def test_rarely_needed_entities_are_off(
    hass: HomeAssistant,
    setup: Callable[[], Awaitable[None]],
    entry: MockConfigEntry,
) -> None:
    await setup()
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert len(entities) == 17
    disabled = {
        entity.unique_id.partition("_")[2] for entity in entities if entity.disabled
    }
    assert disabled == {
        "connector_status",
        "last_reading",
        "live_data",
        "state_code",
        "time_remaining",
    }
