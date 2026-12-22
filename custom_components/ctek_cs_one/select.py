"""The vehicle on a charger, for the CTEK CS ONE integration."""

from typing import Any, Final

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ATTR_CONFIRMED, ATTR_SESSION_ID, ATTR_VEHICLE_IDS, DOMAIN
from .coordinator import CtekConfigEntry
from .entity import CtekChargerVehicleEntity, add_charger_entities
from .sessions import UnknownSessionError

PARALLEL_UPDATES = 0

VEHICLE: Final = SelectEntityDescription(key="vehicle", translation_key="vehicle")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CtekConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the vehicle of each charger, if there are vehicles."""
    if entry.runtime_data.book is None:
        return
    add_charger_entities(
        entry,
        async_add_entities,
        lambda coordinator, device_id: [
            CtekVehicleSelect(coordinator, device_id, VEHICLE)
        ],
    )


class CtekVehicleSelect(CtekChargerVehicleEntity, SelectEntity):
    """The vehicle on the charger, or the one for the next charge when idle.

    Choosing a vehicle confirms the running session. The vehicle_ids attribute
    gives the stable ID of each vehicle by name, for automations that have to
    survive renaming.
    """

    _unrecorded_attributes = frozenset({ATTR_SESSION_ID, ATTR_VEHICLE_IDS})

    @property
    def options(self) -> list[str]:
        """Return the names of the vehicles."""
        return list(self.coordinator.vehicles.values())

    @property
    def current_option(self) -> str | None:
        """Return the vehicle on the charger."""
        return self.vehicle_name(
            self.coordinator.sessions.current_vehicle(self._device_id)
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the running session and whether its vehicle is confirmed."""
        running = self.coordinator.sessions.running(self._device_id)
        return {
            ATTR_SESSION_ID: None if running is None else running.session_id,
            ATTR_CONFIRMED: None if running is None else running.confirmed,
            ATTR_VEHICLE_IDS: {
                name: vehicle_id
                for vehicle_id, name in self.coordinator.vehicles.items()
            },
        }

    async def async_select_option(self, option: str) -> None:
        """Set the vehicle on the charger, or for the next charge."""
        self.coordinator.async_choose_vehicle(self._device_id, self._vehicle_id(option))

    async def async_assign_vehicle(
        self, vehicle: str, session_id: str | None = None
    ) -> None:
        """Set the vehicle of a session, by default the running or latest one."""
        vehicle_id = self._vehicle_id(vehicle)
        try:
            self.coordinator.async_assign_vehicle(
                self._device_id, vehicle_id, session_id
            )
        except UnknownSessionError as err:
            if session_id is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="no_session"
                ) from err
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_session",
                translation_placeholders={"session_id": session_id},
            ) from err

    def _vehicle_id(self, vehicle: str) -> str:
        """Return the ID of a vehicle given by its name or its ID."""
        wanted = vehicle.strip()
        if wanted in self.coordinator.vehicles:
            return wanted
        for vehicle_id, name in self.coordinator.vehicles.items():
            if name.casefold() == wanted.casefold():
                return vehicle_id
        # Names of vehicles are not repeated, as the message may end up in the log.
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="unknown_vehicle"
        )
