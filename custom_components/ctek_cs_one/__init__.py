"""The CTEK CS ONE integration."""

from homeassistant.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .api import Credentials
from .client import create_client
from .const import CONF_PASSWORD_HASH, DOMAIN
from .coordinator import CtekConfigEntry, CtekCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.UPDATE]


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
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CtekConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: CtekConfigEntry, device: DeviceEntry
) -> bool:
    """Allow removing a charger that is no longer in the account."""
    coordinator = entry.runtime_data
    device_ids = {value for domain, value in device.identifiers if domain == DOMAIN}
    if device_ids & coordinator.data.keys():
        return False
    for device_id in device_ids:
        coordinator.forget(device_id)
    return True
