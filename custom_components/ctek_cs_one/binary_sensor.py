"""Binary sensors for the CTEK CS ONE integration."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import Charger, CtekConfigEntry
from .entity import CtekChargerVehicleEntity, CtekEntity, add_charger_entities

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class CtekBinarySensorDescription(BinarySensorEntityDescription):
    """Binary sensor of a charger."""

    value_fn: Callable[[Charger], bool | None]
    live: bool = True


BINARY_SENSORS: Final = (
    CtekBinarySensorDescription(
        key="session",
        translation_key="session",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda charger: (
            charger.state.session_active if charger.state else None
        ),
    ),
    CtekBinarySensorDescription(
        key="error_critical",
        translation_key="error_critical",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda charger: (
            charger.state.error_critical if charger.state else None
        ),
    ),
    CtekBinarySensorDescription(
        key="error_recoverable",
        translation_key="error_recoverable",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda charger: (
            charger.state.error_recoverable if charger.state else None
        ),
    ),
    CtekBinarySensorDescription(
        key="cloud",
        translation_key="cloud",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda charger: charger.online,
        live=False,
    ),
    CtekBinarySensorDescription(
        key="live_data",
        translation_key="live_data",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda charger: charger.stream_connected,
        live=False,
    ),
)

VEHICLE_UNCONFIRMED: Final = BinarySensorEntityDescription(
    key="vehicle_unconfirmed", translation_key="vehicle_unconfirmed"
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CtekConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    vehicles = entry.runtime_data.book is not None
    add_charger_entities(
        entry,
        async_add_entities,
        lambda coordinator, device_id: [
            *(
                CtekBinarySensor(coordinator, device_id, description)
                for description in BINARY_SENSORS
            ),
            *(
                [CtekVehicleUnconfirmed(coordinator, device_id, VEHICLE_UNCONFIRMED)]
                if vehicles
                else []
            ),
        ],
    )


class CtekBinarySensor(CtekEntity, BinarySensorEntity):
    """Binary sensor of a charger."""

    entity_description: CtekBinarySensorDescription

    @property
    def available(self) -> bool:
        """Return whether the value is current."""
        charger = self.charger
        if charger is not None and charger.readings_current:
            return True
        return not self.entity_description.live and super().available

    @property
    def is_on(self) -> bool | None:
        """Return the value."""
        charger = self.charger
        return None if charger is None else self.entity_description.value_fn(charger)


class CtekVehicleUnconfirmed(CtekChargerVehicleEntity, BinarySensorEntity):
    """On while the vehicle of the running session is only a guess."""

    @property
    def is_on(self) -> bool:
        """Return whether a person still has to confirm the vehicle."""
        running = self.coordinator.sessions.running(self._device_id)
        return running is not None and not running.confirmed
