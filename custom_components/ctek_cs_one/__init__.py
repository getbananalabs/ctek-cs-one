"""The CTEK CS ONE integration."""

from homeassistant.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.typing import ConfigType

from .api import Credentials
from .client import create_client
from .const import CONF_PASSWORD_HASH, DOMAIN, VEHICLE_KEYS
from .coordinator import (
    CtekConfigEntry,
    CtekCoordinator,
    sessions_store,
    vehicle_identifier,
)
from .services import async_setup_services

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.UPDATE,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the actions of the integration."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: CtekConfigEntry) -> bool:
    """Set up CTEK CS ONE from a config entry."""
    client = create_client(
        hass,
        Credentials(
            username=entry.data[CONF_USERNAME],
            password_hash=entry.data[CONF_PASSWORD_HASH],
            client_id=entry.data[CONF_CLIENT_ID],
            client_secret=entry.data[CONF_CLIENT_SECRET],
        ),
    )
    coordinator = CtekCoordinator(hass, entry, client)
    await coordinator.async_load_sessions()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    if not coordinator.vehicles:
        _remove_vehicle_entities(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Adding, renaming or removing a vehicle changes the entities.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CtekConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: CtekConfigEntry) -> None:
    """Delete the saved sessions of a removed account."""
    await sessions_store(hass, entry.entry_id).async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: CtekConfigEntry, device: DeviceEntry
) -> bool:
    """Allow removing a charger that is no longer in the account."""
    coordinator = entry.runtime_data
    device_ids = {value for domain, value in device.identifiers if domain == DOMAIN}
    vehicles = {vehicle_identifier(vehicle_id) for vehicle_id in coordinator.vehicles}
    # A vehicle is removed from the list of vehicles, not as a device.
    if device_ids & (coordinator.data.keys() | vehicles):
        return False
    for device_id in device_ids:
        coordinator.forget(device_id)
    return True


async def _async_reload(hass: HomeAssistant, entry: CtekConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _remove_vehicle_entities(hass: HomeAssistant, entry: CtekConfigEntry) -> None:
    """Remove the vehicle entities of the chargers after the last vehicle is gone."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id.endswith(tuple(f"_{key}" for key in VEHICLE_KEYS)):
            registry.async_remove(entity.entity_id)
