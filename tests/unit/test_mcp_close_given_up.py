"""A connected server that hangs does not hold Dot's end (item 4291): the release of one session and the close of
the hub both give up on it within a few seconds, even when it ignores being cancelled."""

import asyncio
import time
from types import SimpleNamespace
from typing import cast

import pytest

from dotagent.config import McpServerConfig
from dotagent.mcp import connection as connection_module
from dotagent.mcp import hub as hub_module
from dotagent.mcp.connection import Client, McpConnection, _Live, _release
from dotagent.mcp.hub import McpHub


class _Hangs:
    """Work that ends only when let go, however often it is cancelled."""

    def __init__(self) -> None:
        self.let_go: asyncio.Event = asyncio.Event()

    async def run(self) -> None:
        while not self.let_go.is_set():
            try:
                await self.let_go.wait()
            except asyncio.CancelledError:
                continue


async def test_a_session_that_never_ends_is_given_up_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connection_module, "_STOP_GRACE_S", 0.2)
    monkeypatch.setattr(connection_module, "_GIVE_UP_S", 0.2)
    hangs = _Hangs()
    owner: asyncio.Task[None] = asyncio.create_task(hangs.run())
    live = _Live(client=cast(Client, None), owner=owner, stop=asyncio.Event(), broken=False, answered_at=0.0)
    began: float = time.monotonic()
    await asyncio.wait_for(_release(live, McpServerConfig(name="held", command="held")), 5)
    assert time.monotonic() - began < 2
    hangs.let_go.set()
    await owner


class _HangingConnection:
    name = "held"

    def __init__(self, hangs: _Hangs) -> None:
        self._hangs = hangs

    async def close(self) -> None:
        await self._hangs.run()


async def test_the_hub_close_gives_up_on_a_hanging_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hub_module, "_CLOSE_S", 0.3)
    hangs = _Hangs()
    hub = McpHub({"held": cast(McpConnection, _HangingConnection(hangs))}, (), (), {}, {}, {})
    began: float = time.monotonic()
    await asyncio.wait_for(hub.close(), 5)
    assert time.monotonic() - began < 2
    hangs.let_go.set()
    await asyncio.sleep(0.1)


async def test_the_servers_of_a_start_that_was_cut_are_given_up_on_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hub_module, "_CLOSE_S", 0.3)
    hangs = _Hangs()
    connected = SimpleNamespace(connection=_HangingConnection(hangs))
    began: float = time.monotonic()
    await asyncio.wait_for(hub_module._close_all([cast(hub_module._Connected, connected)]), 5)
    assert time.monotonic() - began < 2
    hangs.let_go.set()
    await asyncio.sleep(0.1)
