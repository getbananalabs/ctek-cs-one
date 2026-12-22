"""Fake CTEK cloud. All identifiers and credentials are made up."""

import asyncio
from datetime import UTC, datetime, timedelta
import hashlib
from typing import Any

from aiohttp import WSCloseCode, web

USERNAME = "driver@example.com"
PASSWORD = "correct horse"
CLIENT_ID = "test-client"
CLIENT_SECRET = "test-secret"
DEVICE_ID = "TEST-0001"
PASSKEY = "424242"
MAC = "00:00:5e:00:53:01"


def device(device_id: str = DEVICE_ID, **changes: Any) -> dict[str, Any]:
    return {
        "device_id": device_id,
        "device_alias": "Test charger",
        "device_type": "CS_ONE_GEN_2",
        "model": "40-000",
        "standardized_model": "CS ONE",
        "hardware_id": "HW1",
        "firmware_id": "build-5.6.5-long-name",
        "firmware_version": "5.6.5",
        "owner": "Secret Owner",
        "device_status": {
            "connected": True,
            "connectors": [{"id": 1, "current_status": "Available"}],
        },
        "firmware_update": {"update_available": False},
        "device_info": {"mac_address": MAC, "passkey": PASSKEY},
        **changes,
    }


def offline_device() -> dict[str, Any]:
    return device(
        device_status={
            "connected": False,
            "connectors": [{"id": 1, "current_status": "Offline"}],
        }
    )


def state(**changes: Any) -> dict[str, Any]:
    return {
        "type": "lvAppDeviceState",
        "device_id": DEVICE_ID,
        "session_started": True,
        "program": "APTO",
        "charger_state": 5,
        "sampled_voltage": 13400,
        "sampled_current": 7250,
        "state_of_charge": 60,
        "time_remaining": 26,
        "error_critical": False,
        "error_recoverable": False,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        **changes,
    }


def history_record(ended: datetime, minutes: int, amp_hours: float) -> dict[str, Any]:
    """A record of the charge history. Its time is the start of the charge.

    A time without a zone is in UTC, as the service sends it.
    """
    if ended.tzinfo is not None:
        ended = ended.astimezone(UTC).replace(tzinfo=None)
    return {
        "time": (ended - timedelta(minutes=minutes)).isoformat(),
        "duration": minutes,
        "energy_used": amp_hours,
    }


def idle_state(code: int = 1, **changes: Any) -> dict[str, Any]:
    return state(
        charger_state=code,
        session_started=False,
        program=None,
        sampled_voltage=None,
        sampled_current=None,
        state_of_charge=None,
        time_remaining=None,
        **changes,
    )


class FakeCloud:
    """The parts of the service that the integration uses."""

    def __init__(self) -> None:
        self.devices: Any = [device()]
        self.history: dict[str, Any] = {}
        self.last_state: dict[str, Any] | None = state()
        self.token_requests: list[dict[str, Any]] = []
        self.requests: list[str] = []
        self.valid_tokens: set[str] = set()
        self.refresh_tokens: set[str] = set()
        self.return_refresh_token = True
        self.expires_in: Any = 86400
        self.password = PASSWORD
        self.client_secret = CLIENT_SECRET
        self.sockets: list[web.WebSocketResponse] = []
        self.socket_devices: list[str] = []
        self.socket_count = 0
        self.close_sockets_at_once = False
        self.hang: set[str] = set()
        self.hung = asyncio.Event()
        self.status: dict[str, int] = {}
        self.inner_status: dict[str, int] = {}
        self.redirect: str | None = None
        self.redirect_from: dict[str, str] = {}
        self.retry_after: str | None = None
        self.token_answer: dict[str, Any] | None = None
        self._release = asyncio.Event()

        self.app = web.Application(middlewares=[self._middleware])
        self.app.router.add_post("/oauth/token", self._token)
        self.app.router.add_get("/api/v3/device/list", self._list)
        self.app.router.add_get("/api/v3/device/history/month", self._history)
        self.app.router.add_get(
            "/api/v1/socket/devices/transaction/{device_id}", self._socket
        )
        self.app.on_shutdown.append(self._shutdown)

    async def _shutdown(self, _: web.Application) -> None:
        self._release.set()
        for socket in self.sockets:
            await socket.close(code=WSCloseCode.GOING_AWAY)

    @web.middleware
    async def _middleware(self, request: web.Request, handler: Any) -> Any:
        path = request.path
        self.requests.append(path)
        if path in self.hang:
            self.hung.set()
            await self._release.wait()
        if path in self.redirect_from:
            raise web.HTTPTemporaryRedirect(self.redirect_from[path])
        if self.redirect is not None:
            raise web.HTTPTemporaryRedirect(self.redirect)
        if path in self.status:
            headers = {"Retry-After": self.retry_after} if self.retry_after else None
            return web.Response(
                status=self.status[path], text="<html>error</html>", headers=headers
            )
        if path != "/oauth/token":
            token = request.headers.get("Authorization", "").removeprefix("Bearer ")
            if token not in self.valid_tokens:
                return web.json_response({"status_code": 401}, status=401)
        if path in self.inner_status:
            return web.json_response(
                {
                    "data": None,
                    "status_code": self.inner_status[path],
                    "status_message": "reason",
                }
            )
        return await handler(request)

    async def _token(self, request: web.Request) -> web.Response:
        is_json = request.content_type == "application/json"
        body = dict(await (request.json() if is_json else request.post()))
        self.token_requests.append(body)
        if self.token_answer is not None and body["grant_type"] == "refresh_token":
            return web.json_response(self.token_answer, status=400)
        if (body["client_id"], body["client_secret"]) != (
            CLIENT_ID,
            self.client_secret,
        ):
            return web.json_response({"error": "invalid_client"}, status=401)
        if body["grant_type"] == "password":
            expected = hashlib.sha256(self.password.encode()).hexdigest()
            accepted = (
                is_json
                and body["username"] == USERNAME
                and body["password"] == expected
            )
        else:
            accepted = not is_json and body["refresh_token"] in self.refresh_tokens
        if not accepted:
            return web.json_response(
                {"error": "invalid_grant", "error_description": "no"}, status=400
            )
        number = len(self.token_requests)
        self.valid_tokens.add(f"access-{number}")
        answer = {"access_token": f"access-{number}", "expires_in": self.expires_in}
        if self.return_refresh_token:
            self.refresh_tokens.add(f"refresh-{number}")
            answer["refresh_token"] = f"refresh-{number}"
        return web.json_response(answer)

    @staticmethod
    def _answer(data: Any) -> web.Response:
        return web.json_response(
            {"data": data, "status_code": 200, "status_message": "OK", "timestamp": ""}
        )

    async def _list(self, _: web.Request) -> web.Response:
        return self._answer(self.devices)

    async def _history(self, request: web.Request) -> web.Response:
        assert request.query["fromDate"].endswith("-01")
        records = self.history.get(request.query["fromDate"])
        return self._answer({"charging_history_records": records})

    async def _socket(self, request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.socket_count += 1
        self.sockets.append(socket)
        self.socket_devices.append(request.match_info["device_id"])
        if self.last_state is not None:
            await socket.send_json(self.last_state)
        if self.close_sockets_at_once:
            await socket.close()
            return socket
        async for _ in socket:
            pass
        return socket

    async def send(self, message: dict[str, Any] | str) -> None:
        """Send a message on the newest connection."""
        if isinstance(message, str):
            await self.sockets[-1].send_str(message)
            return
        self.last_state = message
        await self.sockets[-1].send_json(message)

    async def send_to(self, device_id: str, message: dict[str, Any]) -> None:
        """Send a message on the newest connection of a charger."""
        index = (
            len(self.socket_devices) - 1 - self.socket_devices[::-1].index(device_id)
        )
        await self.sockets[index].send_json({**message, "device_id": device_id})
