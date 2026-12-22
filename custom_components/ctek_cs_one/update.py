"""Firmware information for the CTEK CS ONE integration."""

from typing import Final

from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import CtekConfigEntry
from .entity import CtekEntity, add_charger_entities

PARALLEL_UPDATES = 0

FIRMWARE: Final = UpdateEntityDescription(
    key="firmware",
    device_class=UpdateDeviceClass.FIRMWARE,
    entity_category=EntityCategory.DIAGNOSTIC,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CtekConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the firmware entity."""
    add_charger_entities(
        entry,
        async_add_entities,
        lambda coordinator, device_id: [CtekFirmware(coordinator, device_id, FIRMWARE)],
    )


class CtekFirmware(CtekEntity, UpdateEntity):
    """Installed and available firmware. Updating is left to the CTEK app."""

    @property
    def installed_version(self) -> str | None:
        """Return the installed version."""
        return None if self.charger is None else self.charger.device.firmware_version

    @property
    def latest_version(self) -> str | None:
        """Return the available version."""
        return None if self.charger is None else self.charger.device.available_firmware
