"""Creation of the client inside Home Assistant."""

from aiohttp import DummyCookieJar

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import Credentials, CtekClient, refuse_redirects


def create_client(hass: HomeAssistant, credentials: Credentials) -> CtekClient:
    """Create a client with a session of its own."""
    return CtekClient(
        async_create_clientsession(
            hass, cookie_jar=DummyCookieJar(), middlewares=(refuse_redirects,)
        ),
        credentials,
    )
