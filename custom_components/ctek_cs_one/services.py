"""Actions of the CTEK CS ONE integration."""

import probatio as vol

from homeassistant.components.select import DOMAIN as SELECT_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, service

from .const import ATTR_SESSION_ID, ATTR_VEHICLE, DOMAIN, SERVICE_ASSIGN_VEHICLE


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    # Targets the Vehicle select of a charger, which knows its sessions.
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_ASSIGN_VEHICLE,
        entity_domain=SELECT_DOMAIN,
        schema={
            vol.Required(ATTR_VEHICLE): cv.string,
            vol.Optional(ATTR_SESSION_ID): cv.string,
        },
        func="async_assign_vehicle",
    )
