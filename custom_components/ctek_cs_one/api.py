"""Read-only client for the cloud service behind the CTEK CS ONE Gen 2 charger.

This module does not depend on Home Assistant. It keeps only the fields it needs
and never puts payloads, tokens or device identifiers into errors or logs.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
import hashlib
from http import HTTPStatus
import json
import logging
import math
import time
from typing import Any, Final
from urllib.parse import quote

import aiohttp
from yarl import URL

_LOGGER = logging.getLogger(__name__)

BASE_URL: Final = URL("https://iot.ctek.com")
DEVICE_TYPE_GEN_2: Final = "CS_ONE_GEN_2"
STATE_MESSAGE: Final = "lvAppDeviceState"
CODE_OFFLINE: Final = -1

REQUEST_TIMEOUT: Final = 30.0
TOKEN_MARGIN: Final = 300.0
# Limits far above anything the service sends. They keep a faulty answer from
# exhausting the memory or from reaching the state machine.
MAX_ANSWER_BYTES: Final = 2_000_000
MAX_MESSAGE_BYTES: Final = 100_000
MAX_NUMBER: Final = 1e9
MAX_RETRY_AFTER: Final = 3600.0

# Sent instead of the remaining time when the charger does not know it.
_TIME_UNKNOWN: Final = 65535

_TEMPORARY_OAUTH_ERRORS: Final = {"server_error", "temporarily_unavailable"}
_CLIENT_OAUTH_ERRORS: Final = {"invalid_client", "unauthorized_client"}
_FALSE_WORDS: Final = {"", "0", "false", "no", "none", "null", "ok"}


class CtekError(Exception):
    """Base class for all client errors."""


class CtekConnectionError(CtekError):
    """The service could not be reached, or it is temporarily unavailable."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        """Initialize the error."""
        super().__init__(message)
        self.retry_after = retry_after


class CtekResponseError(CtekError):
    """The service answered with an error or with something unexpected."""


class CtekUnauthorizedError(CtekResponseError):
    """The service rejected the access token."""


class CtekAuthError(CtekError):
    """The email address or password was rejected."""


class CtekClientKeyError(CtekAuthError):
    """The application key (client ID and secret) was rejected."""


@dataclass(frozen=True, slots=True, repr=False)
class Credentials:
    """Everything needed to sign in."""

    username: str
    password_hash: str
    client_id: str
    client_secret: str


@dataclass(slots=True, repr=False)
class _Token:
    access: str
    refresh: str | None
    expires_at: float


@dataclass(frozen=True, slots=True)
class Device:
    """A charger as described by the device list."""

    device_id: str
    name: str | None
    model: str | None
    hardware_version: str | None
    firmware_version: str | None
    available_firmware: str | None
    connected: bool
    connector_status: str | None


@dataclass(frozen=True, slots=True)
class ChargerState:
    """One live message."""

    code: int | None
    session_active: bool | None
    program: str | None
    voltage: float | None
    current: float | None
    state_of_charge: int | None
    time_remaining: int | None
    error_critical: bool | None
    error_recoverable: bool | None
    timestamp: datetime | None


@dataclass(frozen=True, slots=True, order=True)
class ChargeRecord:
    """One finished charge.

    The service reports its start and its duration in whole minutes, so the end
    is known to within a minute.
    """

    started: datetime
    minutes: int
    amp_hours: float

    @property
    def ended(self) -> datetime:
        """Return when the charge ended."""
        return self.started + timedelta(minutes=self.minutes)


def hash_password(password: str) -> str:
    """Return the form in which the service expects the password."""
    return hashlib.sha256(password.encode()).hexdigest()


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except ValueError, OverflowError:
        return None
    return number if abs(number) <= MAX_NUMBER else None


def _retry_after(value: str | None) -> float | None:
    """Read how long to wait. The other form of the header, a date, is ignored."""
    seconds = _number(value)
    return min(seconds, MAX_RETRY_AFTER) if seconds and seconds > 0 else None


def _integer(value: Any) -> int | None:
    number = _number(value)
    return None if number is None else round(number)


def _flag(value: Any) -> bool | None:
    """Read a flag. The shape of a real error is unknown, so accept any type."""
    if value is None or isinstance(value, bool):
        return value
    if (number := _number(value)) is not None:
        return number != 0
    if isinstance(value, str):
        return value.strip().lower() not in _FALSE_WORDS
    return bool(value)


def _timestamp(value: Any) -> datetime | None:
    """Parse an ISO 8601 time. A time without a zone is in UTC."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    try:
        return parsed.astimezone(UTC)
    except OverflowError:
        return None


def _milli(value: Any) -> float | None:
    number = _number(value)
    return None if number is None else number / 1000


def parse_device(raw: Any) -> Device | None:
    """Parse an entry of the device list, or return None if it is not supported."""
    raw = _mapping(raw)
    device_id = _text(raw.get("device_id"))
    if device_id is None or raw.get("device_type") != DEVICE_TYPE_GEN_2:
        return None
    status = _mapping(raw.get("device_status"))
    update = _mapping(raw.get("firmware_update"))
    connectors = status.get("connectors")
    connector = _mapping(
        connectors[0] if isinstance(connectors, list) and connectors else None
    )
    installed = _text(raw.get("firmware_version"))
    available = installed
    if update.get("update_available") is True:
        # Without the version it is not known, which differs from "up to date".
        available = _text(update.get("firmware_version"))
    return Device(
        device_id=device_id,
        name=_text(raw.get("device_alias")),
        model=_text(raw.get("standardized_model")) or _text(raw.get("model")),
        hardware_version=_text(raw.get("hardware_id")),
        firmware_version=installed,
        available_firmware=available,
        connected=status.get("connected") is True,
        connector_status=_text(connector.get("current_status")),
    )


def parse_state(text: str) -> ChargerState | None:
    """Parse a live message, or return None if it is not a charger state."""
    try:
        raw = _mapping(json.loads(text))
    except ValueError, RecursionError:
        return None
    if raw.get("type") != STATE_MESSAGE:
        return None
    remaining = _integer(raw.get("time_remaining"))
    return ChargerState(
        code=_integer(raw.get("charger_state")),
        session_active=_flag(raw.get("session_started")),
        program=_text(raw.get("program")),
        voltage=_milli(raw.get("sampled_voltage")),
        current=_milli(raw.get("sampled_current")),
        state_of_charge=_integer(raw.get("state_of_charge")),
        time_remaining=None if remaining == _TIME_UNKNOWN else remaining,
        error_critical=_flag(raw.get("error_critical")),
        error_recoverable=_flag(raw.get("error_recoverable")),
        timestamp=_timestamp(raw.get("timestamp")),
    )


def _parse_record(raw: Any) -> ChargeRecord | None:
    raw = _mapping(raw)
    # The time of a record is the start of the charge, not its end.
    started = _timestamp(raw.get("time"))
    amp_hours = _number(raw.get("energy_used"))
    if started is None or amp_hours is None:
        return None
    return ChargeRecord(started, _integer(raw.get("duration")) or 0, amp_hours)


async def refuse_redirects(
    request: aiohttp.ClientRequest, handler: aiohttp.ClientHandlerType
) -> aiohttp.ClientResponse:
    """Refuse redirects. A WebSocket connection has no option to turn them off."""
    response = await handler(request)
    if 300 <= response.status < 400:
        response.close()
        raise aiohttp.ClientError("Redirect refused")
    return response


class CtekClient:
    """Client for one account."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        credentials: Credentials,
        *,
        base_url: URL = BASE_URL,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._credentials = credentials
        self._base_url = base_url
        self._token: _Token | None = None
        self._token_lock = asyncio.Lock()

    async def async_get_devices(self) -> list[Device]:
        """Return the supported chargers of the account."""
        data = await self._async_get("/api/v3/device/list")
        if isinstance(data, Mapping):
            data = data.get("devices")
        if not isinstance(data, list):
            raise CtekResponseError("The device list has an unexpected shape")
        return [device for raw in data if (device := parse_device(raw)) is not None]

    async def async_get_history(
        self, device_id: str, month: date
    ) -> list[ChargeRecord]:
        """Return the charges finished in the given month."""
        data = await self._async_get(
            "/api/v3/device/history/month",
            {"deviceId": device_id, "fromDate": month.replace(day=1).isoformat()},
        )
        records = _mapping(data).get("charging_history_records") or []
        if not isinstance(records, list):
            raise CtekResponseError("The charge history has an unexpected shape")
        return [record for raw in records if (record := _parse_record(raw)) is not None]

    async def async_open_stream(
        self, device_id: str
    ) -> aiohttp.ClientWebSocketResponse:
        """Open the live data stream of a charger."""
        path = "/api/v1/socket/devices/transaction/" + quote(device_id, safe=":")
        url = self._base_url.join(URL(path, encoded=True))
        return await self._async_authorized(
            lambda token: self._async_ws_connect(url, token)
        )

    async def _async_ws_connect(
        self, url: URL, token: str
    ) -> aiohttp.ClientWebSocketResponse:
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                # No heartbeat: pings are answered even when the stream has gone
                # quiet. The caller watches for silence, which covers both cases.
                return await self._session.ws_connect(
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=aiohttp.ClientWSTimeout(ws_close=5),
                    max_msg_size=MAX_MESSAGE_BYTES,
                )
        except aiohttp.WSServerHandshakeError as err:
            if err.status == HTTPStatus.UNAUTHORIZED:
                raise CtekUnauthorizedError("The stream rejected the token") from None
            raise CtekConnectionError(
                f"The stream was refused with HTTP status {err.status}"
            ) from None
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CtekConnectionError(type(err).__name__) from None

    async def _async_authorized[T](self, call: Callable[[str], Awaitable[T]]) -> T:
        """Call with an access token. Renew it once if the service rejects it."""
        token = await self._async_token()
        try:
            return await call(token)
        except CtekUnauthorizedError:
            return await call(await self._async_token(rejected=token))

    async def _async_get(self, path: str, params: dict[str, str] | None = None) -> Any:
        """Read a resource."""
        return await self._async_authorized(
            lambda token: self._async_get_once(path, params, token)
        )

    async def _async_get_once(
        self, path: str, params: dict[str, str] | None, token: str
    ) -> Any:
        status, body = await self._async_request(
            "GET", path, token=token, params=params
        )
        body = _mapping(body)
        # An error can also be reported inside an otherwise successful answer.
        inner = _integer(body.get("status_code")) or status
        for code in (status, inner):
            if code == HTTPStatus.UNAUTHORIZED:
                raise CtekUnauthorizedError("The service rejected the token")
            if code == HTTPStatus.TOO_MANY_REQUESTS or code >= 500:
                raise CtekConnectionError(f"The service answered with status {code}")
            if code >= 300:
                raise CtekResponseError(f"The service answered with status {code}")
        if "data" not in body:
            raise CtekResponseError("The answer has no data")
        return body["data"]

    async def _async_token(self, rejected: str | None = None) -> str:
        """Return a valid access token, other than the rejected one."""
        async with self._token_lock:
            token = self._token
            if (
                token is not None
                and token.access != rejected
                and token.expires_at > time.monotonic()
            ):
                return token.access
            if token is not None and token.refresh is not None:
                try:
                    self._token = await self._async_refresh(token.refresh)
                except (CtekAuthError, CtekResponseError) as err:
                    _LOGGER.debug("Token refresh failed, signing in again: %s", err)
                else:
                    return self._token.access
            self._token = None
            self._token = await self._async_login()
            return self._token.access

    async def _async_login(self) -> _Token:
        return await self._async_request_token(
            json={
                "grant_type": "password",
                "client_id": self._credentials.client_id,
                "client_secret": self._credentials.client_secret,
                "username": self._credentials.username,
                "password": self._credentials.password_hash,
            }
        )

    async def _async_refresh(self, refresh_token: str) -> _Token:
        # Unlike the sign-in, the refresh is accepted only as a form.
        token = await self._async_request_token(
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": self._credentials.client_id,
                "client_secret": self._credentials.client_secret,
            }
        )
        if token.refresh is None:
            token.refresh = refresh_token
        return token

    async def _async_request_token(self, **kwargs: Any) -> _Token:
        status, body = await self._async_request("POST", "/oauth/token", **kwargs)
        body = _mapping(body)
        if status == HTTPStatus.TOO_MANY_REQUESTS or status >= 500:
            raise CtekConnectionError(f"Sign-in answered with status {status}")
        error = body.get("error")
        if error is not None and not isinstance(error, str):
            raise CtekResponseError(f"Unexpected sign-in answer, status {status}")
        if error in _CLIENT_OAUTH_ERRORS:
            raise CtekClientKeyError("The application key was rejected")
        if error in _TEMPORARY_OAUTH_ERRORS:
            raise CtekConnectionError("Sign-in is temporarily unavailable")
        if error == "invalid_grant":
            raise CtekAuthError("The credentials were rejected")
        access = _text(body.get("access_token"))
        if status >= 300 or error or access is None:
            raise CtekResponseError(f"Unexpected sign-in answer, status {status}")
        lifetime = _number(body.get("expires_in"))
        # Without a usable lifetime, rely on the service rejecting an old token.
        expires_at = (
            time.monotonic() + max(lifetime - TOKEN_MARGIN, lifetime / 2)
            if lifetime is not None and lifetime > 0
            else math.inf
        )
        return _Token(access, _text(body.get("refresh_token")), expires_at)

    async def _async_request(
        self, method: str, path: str, *, token: str | None = None, **kwargs: Any
    ) -> tuple[int, Any]:
        """Send a request. The timeout covers reading the whole answer."""
        # Without compression the size limit applies to what is really received.
        headers = {"Accept-Encoding": "identity"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        try:
            async with self._session.request(
                method,
                self._base_url.join(URL(path)),
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
                # Credentials must never follow a redirect to another host.
                allow_redirects=False,
                headers=headers,
                **kwargs,
            ) as response:
                if response.status in (
                    HTTPStatus.TOO_MANY_REQUESTS,
                    HTTPStatus.SERVICE_UNAVAILABLE,
                ):
                    raise CtekConnectionError(
                        f"The service answered with status {response.status}",
                        _retry_after(response.headers.get("Retry-After")),
                    )
                content = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    content += chunk
                    if len(content) > MAX_ANSWER_BYTES:
                        raise CtekResponseError("The answer is too long")
                try:
                    body = json.loads(content)
                except ValueError, RecursionError:
                    body = None
                return response.status, body
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CtekConnectionError(type(err).__name__) from None
