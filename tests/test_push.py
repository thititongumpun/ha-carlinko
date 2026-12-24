import asyncio
import json

import aiohttp
import pytest
from test_api import LIVE, _FakeApi

from carlinko import push


class _Msg:
    def __init__(self, data, type_=aiohttp.WSMsgType.TEXT):
        self.type, self.data = type_, data


class _Sock:
    """Scripted frames; once the script is empty, receive() times out (a quiet socket)."""

    def __init__(self, frames):
        self.frames, self.sent, self.closed = list(frames), [], False

    async def send_json(self, obj):
        self.sent.append(obj)

    async def receive(self, timeout=None):
        if self.frames:
            return self.frames.pop(0)
        await asyncio.sleep(min(timeout or 0.01, 0.01))
        raise TimeoutError

    async def close(self):
        self.closed = True


LOGIN_OK = _Msg(json.dumps({"action": 1, "code": "0000"}))
PUSH = _Msg(json.dumps({"action": 6, "msg": "来新消息了", "data": LIVE}))
REPLY = _Msg(json.dumps({"action": 6, "msg": "成功", "data": "77"}))


def _api(token="tok"):
    api = _FakeApi([])
    api.token = token

    async def url(sn):
        return "ws://x"

    api.ws_url = url
    return api


def _run(sock, api, monkeypatch, **consts):
    for k, v in {"WS_HEARTBEAT_S": 0.01, "WS_REPLY_TIMEOUT_S": 10, "WS_SILENCE_S": 0.2, **consts}.items():
        monkeypatch.setattr(push, k, v)
    got = []

    async def connect(url):
        return sock

    ps = push.PushSocket(api, "V1", "SN1", got.append, connect=connect)
    asyncio.run(asyncio.wait_for(ps._session(), 2))
    return ps, got


def test_next_delay():
    assert push.next_delay(3, 5) == 6 and push.next_delay(96, 5) == 120 and push.next_delay(120, 5) == 120
    assert push.next_delay(120, 120) == 3


def test_session_logs_in_forwards_only_pushes_and_heartbeats(monkeypatch):
    sock, api = _Sock([LOGIN_OK, REPLY, PUSH, _Msg("not json")]), _api()
    ps, got = _run(sock, api, monkeypatch)  # ends on the silence watchdog
    assert sock.sent[0] == {"action": 1, "data": {"token": "tok", "vehicleId": "V1"}}
    assert got == [LIVE]
    assert {"action": 0, "data": {"sn": "SN1"}} in sock.sent
    assert sock.closed and api.logins == 0


def test_refused_login_closes_without_logging_in(monkeypatch):
    sock, api = _Sock([_Msg(json.dumps({"action": 1, "code": "9997"})), PUSH]), _api()
    _, got = _run(sock, api, monkeypatch)
    assert got == [] and sock.closed and api.logins == 0


def test_no_token_never_connects(monkeypatch):
    sock = _Sock([])
    ps, got = _run(sock, _api(token=None), monkeypatch)
    assert sock.sent == [] and got == []


def test_unanswered_heartbeat_closes(monkeypatch):
    sock, api = _Sock([LOGIN_OK]), _api()
    _run(sock, api, monkeypatch, WS_REPLY_TIMEOUT_S=0.05, WS_SILENCE_S=10)  # ends well before the 2 s guard
    assert sock.closed


def test_bad_blob_handler_does_not_end_session(monkeypatch):
    sock, api = _Sock([LOGIN_OK, PUSH, PUSH]), _api()
    calls = []

    def boom(blob):
        calls.append(blob)
        raise ValueError("bad")

    monkeypatch.setattr(push, "WS_HEARTBEAT_S", 0.01)
    monkeypatch.setattr(push, "WS_SILENCE_S", 0.2)

    async def connect(url):
        return sock

    asyncio.run(asyncio.wait_for(push.PushSocket(api, "V1", "SN1", boom, connect=connect)._session(), 2))
    assert len(calls) == 2


def test_run_survives_connect_errors(monkeypatch):
    monkeypatch.setattr(push, "WS_BACKOFF_MIN_S", 0.001)
    monkeypatch.setattr(push, "WS_BACKOFF_MAX_S", 0.002)
    n = []

    async def connect(url):
        n.append(1)
        raise OSError("down")

    ps = push.PushSocket(_api(), "V1", "SN1", lambda b: None, connect=connect)

    async def main():
        t = asyncio.create_task(ps.run())
        await asyncio.sleep(0.05)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t

    asyncio.run(main())
    assert len(n) >= 3


def test_login_timeout_closes(monkeypatch):
    sock = _Sock([])
    _, got = _run(sock, _api(), monkeypatch, WS_LOGIN_TIMEOUT_S=0.05)
    assert sock.closed and len(sock.sent) == 1 and sock.sent[0]["action"] == 1 and got == []


def test_non_text_frame_ends_session(monkeypatch):
    frames = [LOGIN_OK, _Msg(None, aiohttp.WSMsgType.PING), PUSH, _Msg(None, aiohttp.WSMsgType.CLOSED)]
    sock = _Sock(frames)
    _, got = _run(sock, _api(), monkeypatch, WS_SILENCE_S=10)
    assert got == [LIVE] and sock.closed


def test_push_logs_carry_no_sn_vehicle_id_or_token(monkeypatch, caplog):
    async def connect(url):
        if not sock.sent:
            return sock
        raise OSError("handshake failed, url=URL('ws://h:4002/SN987?token=SECRET')")

    async def stop(delay):
        if len(delays) == 1:
            raise asyncio.CancelledError
        delays.append(delay)

    sock, delays = _Sock([_Msg("", aiohttp.WSMsgType.CLOSED)]), []
    ps = push.PushSocket(_api("SECRET"), "V987", "SN987", print, connect=connect, label="car 1")
    monkeypatch.setattr(push.asyncio, "sleep", stop)
    with caplog.at_level("DEBUG", logger="carlinko"), pytest.raises(asyncio.CancelledError):
        asyncio.run(ps.run())
    assert "push socket car 1: login sent" in caplog.text and "ws://h:4002" in caplog.text
    assert "987" not in caplog.text and "SECRET" not in caplog.text
