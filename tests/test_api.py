"""Tests of the client."""

import asyncio
from datetime import UTC, date, datetime, timedelta
import json

import pytest

from custom_components.ctek_cs_one import api
from custom_components.ctek_cs_one.api import (
    CtekAuthError,
    CtekClient,
    CtekClientKeyError,
    CtekConnectionError,
    CtekResponseError,
    CtekUnauthorizedError,
    parse_device,
    parse_state,
)

from .fake_cloud import DEVICE_ID, FakeCloud, device, state

LIST = "/api/v3/device/list"


async def test_signs_in_once(client: CtekClient, cloud: FakeCloud) -> None:
    devices = await asyncio.gather(*(client.async_get_devices() for _ in range(3)))
    assert devices[0][0].device_id == DEVICE_ID
    assert len(cloud.token_requests) == 1


async def test_devices_can_be_wrapped(client: CtekClient, cloud: FakeCloud) -> None:
    cloud.devices = {"devices": [device()]}
    assert len(await client.async_get_devices()) == 1


async def test_renews_a_rejected_token(client: CtekClient, cloud: FakeCloud) -> None:
    await client.async_get_devices()
    cloud.valid_tokens.clear()
    cloud.return_refresh_token = False
    assert await client.async_get_devices()
    assert [request["grant_type"] for request in cloud.token_requests] == [
        "password",
        "refresh_token",
    ]
    # The service sent no new refresh token, so the old one is used again.
    cloud.valid_tokens.clear()
    assert await client.async_get_devices()
    assert cloud.token_requests[-1]["refresh_token"] == "refresh-1"


async def test_renews_once_for_parallel_requests(
    client: CtekClient, cloud: FakeCloud
) -> None:
    await client.async_get_devices()
    cloud.valid_tokens.clear()
    await asyncio.gather(*(client.async_get_devices() for _ in range(3)))
    assert len(cloud.token_requests) == 2


async def test_renews_before_expiry(client: CtekClient, cloud: FakeCloud) -> None:
    cloud.expires_in = 0.02
    await client.async_get_devices()
    await asyncio.sleep(0.03)
    await client.async_get_devices()
    assert cloud.token_requests[-1]["grant_type"] == "refresh_token"


async def test_signs_in_when_refresh_is_rejected(
    client: CtekClient, cloud: FakeCloud
) -> None:
    await client.async_get_devices()
    cloud.valid_tokens.clear()
    cloud.refresh_tokens.clear()
    assert await client.async_get_devices()
    assert [request["grant_type"] for request in cloud.token_requests] == [
        "password",
        "refresh_token",
        "password",
    ]


async def test_wrong_password(client: CtekClient, cloud: FakeCloud) -> None:
    cloud.password = "changed"
    with pytest.raises(CtekAuthError) as err:
        await client.async_get_devices()
    assert not isinstance(err.value, CtekClientKeyError)


async def test_wrong_application_key(client: CtekClient, cloud: FakeCloud) -> None:
    cloud.client_secret = "changed"
    with pytest.raises(CtekClientKeyError):
        await client.async_get_devices()


async def test_repeated_401_is_not_a_wrong_password(
    client: CtekClient, cloud: FakeCloud
) -> None:
    cloud.inner_status[LIST] = 401
    with pytest.raises(CtekUnauthorizedError) as err:
        await client.async_get_devices()
    assert not isinstance(err.value, CtekAuthError)
    assert cloud.requests.count(LIST) == 2


@pytest.mark.parametrize(
    ("path", "status", "error"),
    [
        (LIST, 500, CtekConnectionError),
        (LIST, 429, CtekConnectionError),
        (LIST, 404, CtekResponseError),
        (LIST, 200, CtekResponseError),
        ("/oauth/token", 503, CtekConnectionError),
        ("/oauth/token", 403, CtekResponseError),
    ],
)
async def test_http_errors(
    client: CtekClient,
    cloud: FakeCloud,
    path: str,
    status: int,
    error: type[Exception],
) -> None:
    cloud.status[path] = status
    with pytest.raises(error):
        await client.async_get_devices()


@pytest.mark.parametrize(
    ("status", "error"), [(400, CtekResponseError), (500, CtekConnectionError)]
)
async def test_error_inside_the_answer(
    client: CtekClient, cloud: FakeCloud, status: int, error: type[Exception]
) -> None:
    cloud.inner_status[LIST] = status
    with pytest.raises(error):
        await client.async_get_devices()


@pytest.mark.parametrize("path", [LIST, "/oauth/token"])
async def test_hanging_request_times_out(
    client: CtekClient, cloud: FakeCloud, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    assert api.REQUEST_TIMEOUT == 30
    monkeypatch.setattr(api, "REQUEST_TIMEOUT", 0.2)
    cloud.hang.add(path)
    with pytest.raises(CtekConnectionError):
        await client.async_get_devices()


async def test_hanging_stream_times_out(
    client: CtekClient, cloud: FakeCloud, monkeypatch: pytest.MonkeyPatch
) -> None:
    await client.async_get_devices()
    monkeypatch.setattr(api, "REQUEST_TIMEOUT", 0.2)
    cloud.hang.add(f"/api/v1/socket/devices/transaction/{DEVICE_ID}")
    with pytest.raises(CtekConnectionError):
        await client.async_open_stream(DEVICE_ID)


async def test_never_follows_redirects(client: CtekClient, cloud: FakeCloud) -> None:
    cloud.redirect = "http://127.0.0.1:1/elsewhere"
    with pytest.raises(CtekConnectionError):
        await client.async_get_devices()
    assert cloud.requests == ["/oauth/token"]


async def test_stream_never_follows_redirects(
    client: CtekClient, cloud: FakeCloud
) -> None:
    await client.async_get_devices()
    # The target would accept the connection.
    path = f"/api/v1/socket/devices/transaction/{DEVICE_ID}"
    cloud.redirect_from = {path: f"{path}-elsewhere"}
    with pytest.raises(CtekConnectionError):
        await client.async_open_stream(DEVICE_ID)
    assert cloud.socket_count == 0


async def test_odd_refresh_error_leads_to_sign_in(
    client: CtekClient, cloud: FakeCloud
) -> None:
    await client.async_get_devices()
    cloud.valid_tokens.clear()
    cloud.token_answer = {"error": {"code": 1}}
    assert len(await client.async_get_devices()) == 1
    assert cloud.token_requests[-1]["grant_type"] == "password"


@pytest.mark.parametrize(
    ("header", "expected"),
    [("120", 120), ("999999", 3600), ("soon", None), (None, None)],
)
async def test_retry_after(
    client: CtekClient, cloud: FakeCloud, header: str | None, expected: float | None
) -> None:
    cloud.status[LIST] = 429
    cloud.retry_after = header
    with pytest.raises(CtekConnectionError) as err:
        await client.async_get_devices()
    assert err.value.retry_after == expected


async def test_too_long_answer(
    client: CtekClient, cloud: FakeCloud, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "MAX_ANSWER_BYTES", 5000)
    assert len(await client.async_get_devices()) == 1
    cloud.devices = ["x" * 5000]
    with pytest.raises(CtekResponseError):
        await client.async_get_devices()


def test_implausible_numbers() -> None:
    parsed = parse_state(json.dumps(state(sampled_voltage=1e300, time_remaining=65535)))
    assert parsed is not None
    assert parsed.voltage is None
    assert parsed.time_remaining is None


async def test_stream_renews_a_rejected_token(
    client: CtekClient, cloud: FakeCloud
) -> None:
    await client.async_get_devices()
    cloud.valid_tokens.clear()
    async with await client.async_open_stream(DEVICE_ID) as socket:
        assert parse_state(await socket.receive_str()) is not None
    assert len(cloud.token_requests) == 2


async def test_stream_refused(client: CtekClient, cloud: FakeCloud) -> None:
    cloud.status[f"/api/v1/socket/devices/transaction/{DEVICE_ID}"] = 503
    with pytest.raises(CtekConnectionError):
        await client.async_open_stream(DEVICE_ID)


async def test_history(client: CtekClient, cloud: FakeCloud) -> None:
    cloud.history["2026-12-01"] = [
        {"time": "2026-12-04T09:30:15.25", "duration": 95, "energy_used": 6.25},
        {"time": "nonsense", "duration": 1, "energy_used": 1},
        {"time": "2026-12-04T09:30:21.5", "duration": 0, "energy_used": None},
    ]
    records = await client.async_get_history(DEVICE_ID, date(2026, 12, 21))
    assert len(records) == 1
    # The time of a record is the start of the charge.
    started = datetime(2026, 12, 4, 9, 30, 15, 250000, tzinfo=UTC)
    assert records[0].started == started
    assert records[0].ended == started + timedelta(minutes=95)
    assert (records[0].minutes, records[0].amp_hours) == (95, 6.25)
    assert await client.async_get_history(DEVICE_ID, date(2026, 11, 1)) == []


async def test_unexpected_shapes(client: CtekClient, cloud: FakeCloud) -> None:
    cloud.devices = "nonsense"
    with pytest.raises(CtekResponseError):
        await client.async_get_devices()
    cloud.history["2026-12-01"] = "nonsense"
    with pytest.raises(CtekResponseError):
        await client.async_get_history(DEVICE_ID, date(2026, 12, 1))


async def test_errors_and_reprs_reveal_nothing(
    client: CtekClient, cloud: FakeCloud, credentials: api.Credentials
) -> None:
    cloud.status["/api/v3/device/history/month"] = 500
    with pytest.raises(CtekConnectionError) as err:
        await client.async_get_history(DEVICE_ID, date(2026, 12, 1))
    assert DEVICE_ID not in str(err.value)
    assert credentials.client_secret not in repr(credentials)
    assert client._token is not None
    assert "access-1" not in repr(client._token)


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "text",
        {},
        device(device_type="CS_ONE_GEN_1"),
        device(device_type=None),
        device(device_id=" "),
    ],
)
def test_unsupported_devices(raw: object) -> None:
    assert parse_device(raw) is None


def test_device_with_missing_parts() -> None:
    parsed = parse_device({"device_id": "X", "device_type": "CS_ONE_GEN_2"})
    assert parsed is not None
    assert not parsed.connected
    assert parsed.connector_status is None


def test_firmware_update() -> None:
    offered = {"update_available": True, "firmware_version": "5.7.0"}
    parsed = parse_device(device(firmware_update=offered))
    assert parsed is not None
    assert (parsed.firmware_version, parsed.available_firmware) == ("5.6.5", "5.7.0")
    unknown = parse_device(device(firmware_update={"update_available": True}))
    assert unknown is not None
    assert unknown.available_firmware is None


@pytest.mark.parametrize(
    "text", ["", "[]", "nonsense", '{"type": "other"}', "[" * 9999]
)
def test_other_messages_are_ignored(text: str) -> None:
    assert parse_state(text) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("null", None),
        ("false", False),
        ("true", True),
        ("0", False),
        ("7", True),
        ('"0"', False),
        ('"none"', False),
        ('"E12"', True),
        ("{}", False),
        ("[1]", True),
    ],
)
def test_error_flags_of_any_type(raw: str, expected: bool | None) -> None:
    parsed = parse_state(f'{{"type": "lvAppDeviceState", "error_critical": {raw}}}')
    assert parsed is not None
    assert parsed.error_critical is expected


def test_odd_values_do_not_break_a_message() -> None:
    parsed = parse_state(
        '{"type": "lvAppDeviceState", "sampled_voltage": "x", "sampled_current": NaN,'
        ' "state_of_charge": true, "charger_state": "5",'
        ' "timestamp": "0001-01-01T00:00:00+14:00"}'
    )
    assert parsed is not None
    assert parsed.voltage is None
    assert parsed.current is None
    assert parsed.state_of_charge is None
    assert parsed.code == 5
    assert parsed.timestamp is None
