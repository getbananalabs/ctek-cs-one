"""Creation of the client inside Home Assistant."""

from collections.abc import Mapping
from typing import Any

from aiohttp import DummyCookieJar

from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import Credentials, CtekClient, refuse_redirects
from .const import CONF_PASSWORD_HASH


def create_client(hass: HomeAssistant, data: Mapping[str, Any]) -> CtekClient:
    """Create a client for the data of a config entry, with a session of its own."""
    return CtekClient(
        async_create_clientsession(
            hass, cookie_jar=DummyCookieJar(), middlewares=(refuse_redirects,)
        ),
        Credentials(
            username=data[CONF_USERNAME],
            password_hash=data[CONF_PASSWORD_HASH],
            client_id=data[CONF_CLIENT_ID],
            client_secret=data[CONF_CLIENT_SECRET],
        ),
    )
