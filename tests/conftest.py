"""Fixtures."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from types import MappingProxyType, SimpleNamespace
from typing import Any

import aiohttp
from aiohttp.test_utils import TestServer
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from yarl import URL

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant

from custom_components.ctek_cs_one import coordinator, sensor
from custom_components.ctek_cs_one.api import (
    Credentials,
    CtekClient,
    hash_password,
    refuse_redirects,
)
from custom_components.ctek_cs_one.const import DOMAIN

from .fake_cloud import CLIENT_ID, CLIENT_SECRET, PASSWORD, USERNAME, FakeCloud


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from this repository."""


@pytest.fixture
async def server(socket_enabled: None) -> AsyncGenerator[TestServer]:
    cloud = FakeCloud()
    test_server = TestServer(cloud.app)
    test_server.cloud = cloud  # type: ignore[attr-defined]
    await test_server.start_server(shutdown_timeout=0.1)
    yield test_server
    await test_server.close()


@pytest.fixture
def cloud(server: TestServer, monkeypatch: pytest.MonkeyPatch) -> FakeCloud:
    """Point the integration to the fake cloud."""
    monkeypatch.setitem(
        CtekClient.__init__.__kwdefaults__, "base_url", URL(str(server.make_url("/")))
    )
    return server.cloud  # type: ignore[attr-defined,no-any-return]


@pytest.fixture
def credentials() -> Credentials:
    return Credentials(USERNAME, hash_password(PASSWORD), CLIENT_ID, CLIENT_SECRET)


@pytest.fixture
async def client(
    cloud: FakeCloud, credentials: Credentials
) -> AsyncGenerator[CtekClient]:
    async with aiohttp.ClientSession(middlewares=(refuse_redirects,)) as session:
        yield CtekClient(session, credentials)


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="CTEK CS ONE",
        unique_id=USERNAME,
        data={
            "username": USERNAME,
            "password_hash": hash_password(PASSWORD),
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
    )
    entry.add_to_hass(hass)
    return entry


def add_vehicle(hass: HomeAssistant, entry: MockConfigEntry, title: str) -> str:
    subentry = ConfigSubentry(
        data=MappingProxyType({}), subentry_type="vehicle", title=title, unique_id=None
    )
    hass.config_entries.async_add_subentry(entry, subentry)
    return subentry.subentry_id


@pytest.fixture
def vehicles(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    return {
        title: add_vehicle(hass, entry, title) for title in ("Family car", "Camper")
    }


@pytest.fixture
async def setup(
    hass: HomeAssistant, cloud: FakeCloud, entry: MockConfigEntry
) -> AsyncGenerator[Callable[[], Awaitable[None]]]:
    async def run() -> None:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    yield run
    exists = hass.config_entries.async_get_entry(entry.entry_id) is not None
    if exists and entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)


class Clock:
    """Clock of the integration that tests can move.

    Freezing the time would stop the event loop and with it the fake cloud.
    """

    def __init__(self) -> None:
        self._offset = timedelta()

    def tick(self, delta: timedelta) -> None:
        self._offset += delta

    def utcnow(self) -> datetime:
        return datetime.now(UTC) + self._offset

    def iso(self) -> str:
        return self.utcnow().isoformat()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    for module in (coordinator, sensor):
        monkeypatch.setattr(module, "dt_util", SimpleNamespace(utcnow=clock.utcnow))
    return clock


async def until(condition: Callable[[], Any], limit: float = 5) -> None:
    """Wait for something that happens over the network."""
    async with asyncio.timeout(limit):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.01)
