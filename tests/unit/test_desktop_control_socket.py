"""Item 4027: the socket a phone steers the Mac by. Only the phone that holds the Mac gets a hand there, what it sends
is handed on in order, a message Dot cannot read ends the connection without being repeated anywhere, and an end of the
hold is said and closes it. The hand here is a stand-in; the real one is in test_control_hand."""

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from structlog.testing import capture_logs
from tests.unit.test_desktop_hold_routes import PORT, TOKEN, _app, _client, _live_hold

from dotagent.core.errors import DesktopError
from dotagent.desktop.control_events import ControlBatch
from dotagent.desktop.remote_hold import Lease
from dotagent.desktop.types import Rect
from dotagent.server import routes_desktop_control

PATH: str = f"ws://127.0.0.1:{PORT}/api/desktop/control"
MOVE: dict[str, object] = {"seq": 1, "at_ms": 5, "events": [{"kind": "move", "x": 0.5, "y": 0.5}]}


class _Over(SimpleNamespace):
    kind: str = "ended"

    def model_dump_json(self) -> str:
        return '{"kind":"ended","reason":"drop"}'


class _Hand:
    """What the socket needs of a hand: it takes the hold as the real one does, and keeps what it is given."""

    def __init__(self, env: SimpleNamespace, tell: Callable[[_Over], None]) -> None:
        self.env: SimpleNamespace = env
        self.tell: Callable[[_Over], None] = tell
        self.display: SimpleNamespace = SimpleNamespace(bounds=Rect(0, 0, 1710, 1112))
        self.batches: list[ControlBatch] = []
        self.full: bool = False
        self.started: bool = False
        self.closed: threading.Event = threading.Event()

    def take(self, phone_id: str, hold_id: str) -> Lease:
        hold = self.env.ctx.remote_hold
        lease = hold.attach(phone_id, hold_id, self, lambda: self.tell(_Over()), hold.now())
        lease.applied_seq = 7
        return lease

    def start(self) -> None:
        self.started = True

    def submit(self, batch: ControlBatch) -> bool:
        self.batches.append(batch)
        return not self.full

    def close(self) -> None:
        self.closed.set()


async def _steered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    env = await _app(tmp_path, monkeypatch)
    env.hands = []

    async def make(_ctx: object, told: "asyncio.Queue[_Over]", loop: asyncio.AbstractEventLoop) -> _Hand:
        env.hands.append(_Hand(env, lambda what: loop.call_soon_threadsafe(told.put_nowait, what)))
        return env.hands[-1]

    monkeypatch.setattr(routes_desktop_control, "_mac_hand", make)
    return env


def _refused(client: TestClient, headers: dict[str, str], hello: dict[str, str]) -> str | None:
    """Why the socket gives no hand: what it said before it closed, if anything."""
    with client.websocket_connect(PATH, headers=headers) as ws:
        ws.send_json(hello)
        said = ws.receive()
        if said["type"] == "websocket.close":
            assert said["code"] == 1008
            return None
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()
        return said["text"]


async def test_the_holding_phone_gets_a_hand_and_its_messages_reach_it_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = await _steered(tmp_path, monkeypatch)
    with _client(env) as client:
        hold_id = _live_hold(client, env)
        with client.websocket_connect(PATH, headers=env.owner) as ws:
            ws.send_json({"hold_id": hold_id})
            said = {"kind": "ready", "width": 1710.0, "height": 1112.0, "applied_seq": 7, "corrects": True}
            assert ws.receive_json() == said
            for seq in (8, 9):
                ws.send_json({**MOVE, "seq": seq})
            assert client.delete(f"/api/desktop/hold/{hold_id}", headers=env.owner).status_code == 204
            assert ws.receive_json() == {"kind": "ended", "reason": "drop"}  # and then it closes
            with pytest.raises(WebSocketDisconnect):
                ws.receive_text()
        (hand,) = env.hands
        assert hand.closed.wait(5) and hand.started
        assert [batch.seq for batch in hand.batches] == [8, 9]


async def test_no_other_key_or_hold_gets_a_hand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _steered(tmp_path, monkeypatch)
    with _client(env) as client:
        hold_id = _live_hold(client, env)
        lease = env.ctx.remote_hold.lease
        for headers in ({"Authorization": f"Bearer {TOKEN}"}, {"Authorization": "Bearer made-up"}, {}):
            with pytest.raises(WebSocketDisconnect), client.websocket_connect(PATH, headers=headers) as ws:
                ws.receive_text()
        assert "another phone holds the Mac" in str(_refused(client, env.other, {"hold_id": hold_id}))
        assert "no such hold is live" in str(_refused(client, env.owner, {"hold_id": "0123456789abcdef"}))
        assert _refused(client, env.owner, {"hold": hold_id}) is None
        monkeypatch.setattr(routes_desktop_control, "_FIRST_S", 0.05)
        with client.websocket_connect(PATH, headers=env.owner) as ws, pytest.raises(WebSocketDisconnect):
            ws.receive_text()  # a socket that says nothing is not kept
        assert env.ctx.remote_hold.lease is lease and lease.hand is None  # none of them touched the hold


async def test_a_mac_that_gives_no_hand_says_why(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _steered(tmp_path, monkeypatch)

    async def broken(*_: object) -> _Hand:
        raise DesktopError("Accessibility is not allowed for Dot", {})

    monkeypatch.setattr(routes_desktop_control, "_mac_hand", broken)
    with _client(env) as client:
        hold_id = _live_hold(client, env)
        said = _refused(client, env.owner, {"hold_id": hold_id})
        assert said is not None and "not_ready" in said and "Accessibility" in said


@pytest.mark.parametrize("bad", ["words", "long", "flood"])
async def test_a_message_dot_cannot_take_ends_the_connection_and_is_repeated_nowhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    env = await _steered(tmp_path, monkeypatch)
    typed = '{"seq": 8, "at_ms": 1, "events": [{"kind": "text", "text": "my secret words", "more": 1}]}'
    with _client(env) as client, capture_logs() as logs:
        hold_id = _live_hold(client, env)
        with client.websocket_connect(PATH, headers=env.owner) as ws:
            ws.send_json({"hold_id": hold_id})
            assert ws.receive_json()["kind"] == "ready"
            env.hands[0].full = bad == "flood"
            if bad == "flood":
                ws.send_json(MOVE)
            else:
                ws.send_text(typed if bad == "words" else typed + " " * 40_000)
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_text()
        assert closed.value.code == 1008 and env.hands[0].closed.wait(5)
        assert env.ctx.remote_hold.lease is not None  # the phone may come back within the hold's minute
    assert "secret words" not in str(logs)


async def test_unpairing_ends_the_connection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = await _steered(tmp_path, monkeypatch)
    with _client(env) as client:
        hold_id = _live_hold(client, env)
        with client.websocket_connect(PATH, headers=env.owner) as ws:
            ws.send_json({"hold_id": hold_id})
            assert ws.receive_json()["kind"] == "ready"
            main = {"Authorization": f"Bearer {TOKEN}"}
            assert client.delete(f"/api/phone/phones/{env.owner_id}", headers=main).status_code == 204
            assert env.hands[0].closed.wait(5) and env.ctx.remote_hold.lease is None
