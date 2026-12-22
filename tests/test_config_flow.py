"""Tests of the config flow."""

from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.ctek_cs_one.api import CtekClient, hash_password
from custom_components.ctek_cs_one.const import DOMAIN

from .fake_cloud import CLIENT_ID, CLIENT_SECRET, PASSWORD, USERNAME, FakeCloud, device

INPUT = {
    "username": f" {USERNAME} ",
    "password": PASSWORD,
    "client_id": CLIENT_ID,
    "client_secret": f"{CLIENT_SECRET}\n",
}


async def start(hass: HomeAssistant) -> Any:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


@pytest.fixture
def no_setup() -> Any:
    with patch("custom_components.ctek_cs_one.async_setup_entry", return_value=True):
        yield


async def test_user(hass: HomeAssistant, cloud: FakeCloud, no_setup: None) -> None:
    result = await start(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert USERNAME not in result["title"]
    assert result["result"].unique_id == USERNAME
    assert result["data"] == {
        "username": USERNAME,
        "password_hash": hash_password(PASSWORD),
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
    }


@pytest.mark.parametrize(
    ("change", "errors"),
    [
        ({"password": "changed"}, {"password": "invalid_auth"}),
        ({"client_secret": "changed"}, {"client_id": "invalid_client_key"}),
        ({"status": {"/oauth/token": 500}}, {"base": "cannot_connect"}),
        ({"status": {"/oauth/token": 404}}, {"base": "unexpected_response"}),
        ({"devices": []}, {"base": "no_chargers"}),
        ({"devices": [device(device_type="CS_ONE_GEN_1")]}, {"base": "no_chargers"}),
    ],
)
async def test_errors_can_be_corrected(
    hass: HomeAssistant,
    cloud: FakeCloud,
    no_setup: None,
    change: dict[str, Any],
    errors: dict[str, str],
) -> None:
    before = {key: getattr(cloud, key) for key in change}
    for key, new in change.items():
        setattr(cloud, key, new)
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["errors"] == errors
    suggested = {
        str(field): (field.description or {}).get("suggested_value")
        for field in result["data_schema"].schema
    }
    assert suggested["password"] is None
    assert suggested["client_secret"] is None
    for key, old in before.items():
        setattr(cloud, key, old)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_unexpected_error(hass: HomeAssistant, cloud: FakeCloud) -> None:
    result = await start(hass)
    with patch.object(CtekClient, "async_get_devices", side_effect=ZeroDivisionError):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], INPUT
        )
    assert result["errors"] == {"base": "unknown"}


async def test_already_configured(
    hass: HomeAssistant, cloud: FakeCloud, entry: MockConfigEntry
) -> None:
    result = await start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**INPUT, "username": USERNAME.upper()}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert not cloud.requests


@pytest.mark.parametrize("kind", ["reauth", "reconfigure"])
async def test_new_credentials(
    hass: HomeAssistant,
    cloud: FakeCloud,
    entry: MockConfigEntry,
    no_setup: None,
    kind: str,
) -> None:
    cloud.password = "new password"
    result = await getattr(entry, f"start_{kind}_flow")(hass)
    assert result["description_placeholders"]["username"] == USERNAME
    configure = hass.config_entries.flow.async_configure
    result = await configure(result["flow_id"], {"password": "wrong"})
    assert result["errors"] == {"password": "invalid_auth"}
    result = await configure(result["flow_id"], {"password": "new password"})
    assert result["reason"] == f"{kind}_successful"
    assert entry.data["password_hash"] == hash_password("new password")
    assert entry.data["client_secret"] == CLIENT_SECRET
    await hass.async_block_till_done()


async def test_new_application_key(
    hass: HomeAssistant, cloud: FakeCloud, entry: MockConfigEntry, no_setup: None
) -> None:
    cloud.client_secret = "new secret"
    result = await entry.start_reauth_flow(hass)
    configure = hass.config_entries.flow.async_configure
    result = await configure(result["flow_id"], {"password": PASSWORD})
    assert result["errors"] == {"client_id": "invalid_client_key"}
    result = await configure(
        result["flow_id"], {"password": PASSWORD, "client_secret": "new secret"}
    )
    assert result["reason"] == "reauth_successful"
    assert entry.data["client_id"] == CLIENT_ID
    assert entry.data["client_secret"] == "new secret"
    await hass.async_block_till_done()


async def test_new_credentials_without_a_charger(
    hass: HomeAssistant, cloud: FakeCloud, entry: MockConfigEntry, no_setup: None
) -> None:
    cloud.devices = []
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": PASSWORD}
    )
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
