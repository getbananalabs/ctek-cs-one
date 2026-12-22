"""Start and end of charging sessions, for the CTEK CS ONE integration."""

from typing import Any, Final

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ATTR_CONFIRMED, ATTR_DISCARDED, ATTR_SESSION_ID, ATTR_VEHICLE
from .coordinator import CtekConfigEntry
from .entity import CtekChargerVehicleEntity, add_charger_entities
from .sessions import SessionEvent, SessionEventType

PARALLEL_UPDATES = 0

CHARGE_EVENTS: Final = EventEntityDescription(
    key="charge_events",
    translation_key="charge_events",
    event_types=list(SessionEventType),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CtekConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the session events of each charger, if there are vehicles."""
    if entry.runtime_data.book is None:
        return
    add_charger_entities(
        entry,
        async_add_entities,
        lambda coordinator, device_id: [
            CtekChargeEvents(coordinator, device_id, CHARGE_EVENTS)
        ],
    )


class CtekChargeEvents(CtekChargerVehicleEntity, EventEntity):
    """A session started or ended, with its vehicle."""

    async def async_added_to_hass(self) -> None:
        """Listen for sessions."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_session_listener(
                self._device_id, self._handle_session
            )
        )

    @callback
    def _handle_session(self, event: SessionEvent) -> None:
        session = event.session
        attributes: dict[str, Any] = {
            ATTR_SESSION_ID: session.session_id,
            ATTR_VEHICLE: self.vehicle_name(session.vehicle),
            ATTR_CONFIRMED: session.confirmed,
        }
        if event.event_type is SessionEventType.ENDED:
            attributes["minutes"] = session.minutes
            attributes["amp_hours"] = session.amp_hours
            # A discarded charge was too short to keep. Its ID leads nowhere.
            attributes[ATTR_DISCARDED] = event.discarded
        self._trigger_event(event.event_type, attributes)
        self.async_write_ha_state()
