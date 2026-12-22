"""Live data stream with a watchdog for connections that go quiet."""

import asyncio
from collections.abc import Callable
import logging
import random
import time

import aiohttp

from .api import ChargerState, CtekAuthError, CtekClient, CtekError, parse_state
from .const import STREAM_BACKOFF_MAX, STREAM_BACKOFF_MIN, STREAM_SILENCE_ACTIVE

_LOGGER = logging.getLogger(__name__)


class ChargerStream:
    """Keep the stream of one charger open and pass its messages on."""

    def __init__(
        self,
        client: CtekClient,
        device_id: str,
        *,
        on_state: Callable[[ChargerState], bool],
        on_connection: Callable[[bool], None],
        on_auth_error: Callable[[], None],
        silence_limit: Callable[[], float],
    ) -> None:
        """Initialize the stream."""
        self._client = client
        self._device_id = device_id
        self._on_state = on_state
        self._on_connection = on_connection
        self._on_auth_error = on_auth_error
        self._silence_limit = silence_limit

    async def async_run(self) -> None:
        """Run until canceled or until the credentials are rejected."""
        backoff = STREAM_BACKOFF_MIN
        while True:
            started = time.monotonic()
            quiet = False
            try:
                quiet = await self._async_run_once()
            except CtekAuthError:
                self._on_auth_error()
                return
            except CtekError as err:
                _LOGGER.debug("Live data stream failed: %s", err)
            except Exception:
                _LOGGER.exception("Unexpected error in the live data stream")
            finally:
                self._on_connection(False)
            if quiet:
                # Expected behavior of the service. Reconnect right away.
                _LOGGER.debug("Live data stream went quiet, reconnecting")
                backoff = STREAM_BACKOFF_MIN
                continue
            if time.monotonic() - started >= STREAM_SILENCE_ACTIVE:
                backoff = STREAM_BACKOFF_MIN
            await asyncio.sleep(backoff * random.uniform(0.8, 1.2))
            backoff = min(backoff * 2, STREAM_BACKOFF_MAX)

    async def _async_run_once(self) -> bool:
        """Read one connection. Return True if it went quiet, False if it closed."""
        async with await self._client.async_open_stream(self._device_id) as socket:
            self._on_connection(True)
            # Only new data counts. A repeated message does not prove that the
            # stream still works.
            last_news = time.monotonic()
            while True:
                remaining = last_news + self._silence_limit() - time.monotonic()
                if remaining <= 0:
                    return True
                try:
                    async with asyncio.timeout(remaining):
                        message = await socket.receive()
                except TimeoutError:
                    return True
                if message.type is aiohttp.WSMsgType.TEXT:
                    state = parse_state(message.data)
                    if state is not None and self._on_state(state):
                        last_news = time.monotonic()
                elif message.type is not aiohttp.WSMsgType.BINARY:
                    return False
