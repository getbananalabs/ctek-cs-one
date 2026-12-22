"""Base entity for the CTEK CS ONE integration."""

from collections.abc import Callable, Iterable

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Charger, CtekConfigEntry, CtekCoordinator


class CtekEntity(CoordinatorEntity[CtekCoordinator]):
    """Entity of one charger."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CtekCoordinator,
        device_id: str,
        description: EntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_{description.key}"
        device = coordinator.data[device_id].device
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer="CTEK",
            model=device.model or "CS ONE",
            name=device.name or "CTEK CS ONE",
            hw_version=device.hardware_version,
            sw_version=device.firmware_version,
        )

    @property
    def charger(self) -> Charger | None:
        """Return the charger, or None if it is no longer in the account."""
        return self.coordinator.data.get(self._device_id)

    @property
    def available(self) -> bool:
        """Return whether the entity has a value to show."""
        return super().available and self.charger is not None


@callback
def add_charger_entities(
    entry: CtekConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    create: Callable[[CtekCoordinator, str], Iterable[Entity]],
) -> None:
    """Add entities for all chargers, including those added to the account later."""
    coordinator = entry.runtime_data
    known: set[str] = set()
    coordinator.known.append(known)

    @callback
    def add_new() -> None:
        new = coordinator.data.keys() - known
        known.update(new)
        for device_id in new:
            async_add_entities(create(coordinator, device_id))

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))
