"""Per-vehicle WebSocket session loop. HA-free; never logs in (a refused token just backs off)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from .api import no_ids, push_blob
from .const import (
    USER_AGENT,
    WS_BACKOFF_MAX_S,
    WS_BACKOFF_MIN_S,
    WS_HEARTBEAT_S,
    WS_LOGIN_TIMEOUT_S,
    WS_REPLY_TIMEOUT_S,
    WS_SILENCE_S,
    WS_STABLE_S,
)

_LOGGER = logging.getLogger(__name__)
_TEXT = aiohttp.WSMsgType.TEXT
_PING_PONG = (aiohttp.WSMsgType.PING, aiohttp.WSMsgType.PONG)


def next_delay(delay: float, session_s: float) -> float:
    """Reconnect backoff: reset after a stable session, else double up to the cap."""
    if session_s >= WS_STABLE_S:
        return WS_BACKOFF_MIN_S
    return min(delay * 2, WS_BACKOFF_MAX_S)


def _action(text: str) -> Any:
    try:
        msg = json.loads(text)
    except ValueError:
        return None
    return msg if isinstance(msg, dict) else None


class PushSocket:
    def __init__(
        self,
        api,
        vehicle_id: str,
        device_sn: str,
        on_blob: Callable[[str], None],
        connect: Callable[[str], Awaitable[Any]] | None = None,
        label: str = "car",
    ) -> None:
        self._api, self._vid, self._sn, self._on_blob = api, vehicle_id, device_sn, on_blob
        self._label = label  # names the car in logs, which must not carry its SN
        self._connect = connect or self._default_connect

    async def _default_connect(self, url: str):
        async with asyncio.timeout(WS_LOGIN_TIMEOUT_S):
            return await self._api._session.ws_connect(
                url, headers={"User-Agent": USER_AGENT}, heartbeat=None
            )

    async def run(self) -> None:
        delay = WS_BACKOFF_MIN_S
        while True:
            started = time.monotonic()
            try:
                await self._session()
            except Exception as err:  # noqa: BLE001 - polling must never be affected
                _LOGGER.debug("push socket %s: %s", self._label, no_ids(repr(err)))
            if time.monotonic() - started >= WS_STABLE_S:
                delay = WS_BACKOFF_MIN_S
            await asyncio.sleep(delay)
            delay = next_delay(delay, 0)  # double for the next failure

    async def _session(self) -> None:
        token = self._api.token
        if not token:
            return
        sock = await self._connect(await self._api.ws_url(self._sn))
        try:
            await sock.send_json({"action": 1, "data": {"token": token, "vehicleId": self._vid}})
            _LOGGER.debug("push socket %s: login sent (token redacted)", self._label)
            if not await self._login(sock):
                return
            await self._listen(sock)
        finally:
            await sock.close()

    async def _login(self, sock) -> bool:
        deadline = time.monotonic() + WS_LOGIN_TIMEOUT_S
        while (left := deadline - time.monotonic()) > 0:
            try:
                msg = await sock.receive(timeout=left)
            except TimeoutError:
                return False
            if msg.type != _TEXT:
                if msg.type in _PING_PONG:
                    continue
                return False
            data = _action(msg.data)
            if data and data.get("action") == 1:
                return str(data.get("code")) == "0000"
        return False

    async def _listen(self, sock) -> None:
        now = time.monotonic()
        last_push = last_beat = now
        unanswered = None  # when the oldest unanswered heartbeat went out
        while True:
            try:
                msg = await sock.receive(timeout=WS_HEARTBEAT_S)
            except TimeoutError:
                msg = None
            now = time.monotonic()
            if msg is not None:
                if msg.type in _PING_PONG:
                    pass
                elif msg.type != _TEXT:
                    return
                else:
                    # any text frame proves the link is alive; only real pushes reset the silence watchdog
                    unanswered = None
                    if (blob := push_blob(msg.data)) is not None:
                        last_push = now
                        try:
                            self._on_blob(blob)
                        except Exception as err:  # noqa: BLE001
                            _LOGGER.warning("push blob handler failed: %r", err)
            if unanswered is not None and now - unanswered >= WS_REPLY_TIMEOUT_S:
                return
            if now - last_push >= WS_SILENCE_S:
                return
            if now - last_beat >= WS_HEARTBEAT_S:
                await sock.send_json({"action": 0, "data": {"sn": self._sn}})
                last_beat = now
                unanswered = unanswered or now
