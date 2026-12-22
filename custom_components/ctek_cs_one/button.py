"""Confirm the vehicle on a charger, for the CTEK CS ONE integration.

The button only changes what Home Assistant keeps about a charge. It never sends
anything to the charger.
"""

from typing import Final

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import CtekConfigEntry
from .entity import CtekChargerVehicleEntity, add_charger_entities

PARALLEL_UPDATES = 0

CONFIRM_VEHICLE: Final = ButtonEntityDescription(
    key="confirm_vehicle", translation_key="confirm_vehicle"
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CtekConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button of each charger, if there are vehicles."""
    if entry.runtime_data.book is None:
        return
    add_charger_entities(
        entry,
        async_add_entities,
        lambda coordinator, device_id: [
            CtekConfirmVehicle(coordinator, device_id, CONFIRM_VEHICLE)
        ],
    )


class CtekConfirmVehicle(CtekChargerVehicleEntity, ButtonEntity):
    """Confirm the guessed vehicle of the running charge.

    Choosing the vehicle that the Vehicle select already shows does not reach
    Home Assistant, so a correct guess is confirmed here.

    The button is unavailable while no charge waits for confirmation: when idle,
    and once the vehicle is confirmed. That hides it from dashboards and voice
    assistants exactly when pressing it would do nothing. It does not mean that
    the charger or the cloud is unreachable.
    """

    @property
    def available(self) -> bool:
        """Return whether a running charge waits for confirmation."""
        running = self.coordinator.sessions.running(self._device_id)
        return super().available and running is not None and not running.confirmed

    async def async_press(self) -> None:
        """Confirm the vehicle of the running charge."""
        running = self.coordinator.sessions.running(self._device_id)
        if running is None or running.confirmed or running.vehicle is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="nothing_to_confirm"
            )
        self.coordinator.async_choose_vehicle(self._device_id, running.vehicle)
