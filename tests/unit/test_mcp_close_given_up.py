"""A connected server that hangs does not hold Dot's end (item 4291): the release of one session and the close of
the hub both give up on it within a few seconds, even when it ignores being cancelled. A scripted server that
ignores its close and a term signal is gone when the close comes back, whether it hung while it opened or once
connected, and the close is back inside its deadline (item 4309)."""

import asyncio
import contextlib
import os
import signal
import sys
import time
from pathlib import Path
from typing import cast

import pytest
from structlog.testing import capture_logs

from dotagent.config import McpServerConfig
from dotagent.mcp import connection as connection_module
from dotagent.mcp import hub as hub_module
from dotagent.mcp.connection import Client, McpConnection, _Live, _release
from dotagent.mcp.hub import McpHub, open_hub, opening_hub
from dotagent.policy.sandbox import UNSANDBOXED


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
    with capture_logs() as logs:
        await asyncio.wait_for(hub.close(), 5)
    assert time.monotonic() - began < 2
    assert [entry.get("servers") for entry in logs if entry.get("event") == "mcp_close_given_up"] == [["held"]]
    hangs.let_go.set()
    await asyncio.sleep(0.1)


async def test_the_servers_of_a_start_that_was_cut_are_given_up_on_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hub_module, "_CLOSE_S", 0.3)
    hangs = _Hangs()
    connected = _HangingConnection(hangs)
    began: float = time.monotonic()
    await asyncio.wait_for(hub_module._close_all([cast(McpConnection, connected)], time.monotonic() + 0.3), 5)
    assert time.monotonic() - began < 2
    hangs.let_go.set()
    await asyncio.sleep(0.1)


# A server that writes its process id, ignores a term signal and never ends on its own: in "never" it also never
# answers, so it hangs while it opens; in "serve" it answers as a real server and then ignores its close (the
# serving thread ends with its input, the process stays).
_HUNG_SERVER: str = """
import os, signal, sys, threading, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
open(sys.argv[1] + ".tmp", "w").write(str(os.getpid())); os.replace(sys.argv[1] + ".tmp", sys.argv[1])
if sys.argv[2] == "serve":
    from mcp.server.mcpserver import MCPServer
    server = MCPServer("hung")
    @server.tool()
    def ping() -> str:
        return "pong"
    threading.Thread(target=server.run, args=("stdio",), daemon=True).start()
while True:
    time.sleep(60)
"""


def _hung_config(tmp_path: Path, mode: str, startup_timeout_s: float, name: str = "hung") -> McpServerConfig:
    tmp_path.mkdir(exist_ok=True)
    script: Path = tmp_path / "hung_server.py"
    script.write_text(_HUNG_SERVER, encoding="utf-8")
    return McpServerConfig(
        name=name,
        command=sys.executable,
        args=[str(script), str(tmp_path / "pid"), mode],
        cwd=str(tmp_path),
        startup_timeout_s=startup_timeout_s,
    )


def _read_pid(pid_file: Path) -> int:
    deadline: float = time.monotonic() + 10
    while time.monotonic() < deadline:
        if pid_file.exists() and pid_file.read_text(encoding="utf-8").strip():
            return int(pid_file.read_text(encoding="utf-8"))
        time.sleep(0.02)
    raise AssertionError("the scripted server never wrote its process id")


async def _server_pid(tmp_path: Path) -> int:
    return await asyncio.to_thread(_read_pid, tmp_path / "pid")


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def _wait_gone(pid: int) -> bool:
    deadline: float = time.monotonic() + 0.5
    while time.monotonic() < deadline and not _gone(pid):
        time.sleep(0.02)
    return _gone(pid)


async def _assert_gone(pid: int) -> None:
    assert await asyncio.to_thread(_wait_gone, pid), f"the hung server process {pid} outlived the close"


def _kill(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)


async def test_a_server_hung_while_it_opens_is_gone_when_the_close_comes_back(tmp_path: Path) -> None:
    # It never answers, so its start times out and it is already being ended when the close comes: cancelling
    # that ending again leaves the process running (item 4309).
    hub: McpHub = opening_hub([_hung_config(tmp_path, "never", 2.0)], dict(os.environ), UNSANDBOXED, lambda _: None)
    pid: int = await _server_pid(tmp_path)
    try:
        await asyncio.sleep(2.8)  # past the start's timeout, inside the ending of the server
        assert not _gone(pid), "the server ended before the close came, so its ending was never interrupted"
        began: float = time.monotonic()
        await asyncio.wait_for(hub.close(), 20)
        assert time.monotonic() - began < 9, "the close came back after its deadline"
        await _assert_gone(pid)
    finally:
        _kill(pid)


async def test_a_connected_server_that_ignores_its_close_is_gone_when_the_close_comes_back(tmp_path: Path) -> None:
    hub: McpHub = await open_hub([_hung_config(tmp_path, "serve", 30.0)], dict(os.environ))
    pid: int = await _server_pid(tmp_path)
    try:
        assert hub.connected() == ("hung",)
        began: float = time.monotonic()
        await asyncio.wait_for(hub.close(), 20)
        assert time.monotonic() - began < 9, "the close came back after its deadline"
        await _assert_gone(pid)
    finally:
        _kill(pid)


async def test_a_server_that_had_connected_does_not_wait_for_the_one_that_still_hangs_as_it_opens(
    tmp_path: Path,
) -> None:
    # Each takes the client some 4 s to kill: one after the other they would take 8 s.
    configs = [_hung_config(tmp_path / "a", "serve", 30.0, "served"), _hung_config(tmp_path / "b", "never", 30.0)]
    hub: McpHub = opening_hub(configs, dict(os.environ), UNSANDBOXED, lambda _: None)
    pids: list[int] = [await _server_pid(tmp_path / "a"), await _server_pid(tmp_path / "b")]
    try:
        await asyncio.sleep(2.0)  # the first has connected by now
        began: float = time.monotonic()
        await asyncio.wait_for(hub.close(), 20)
        assert time.monotonic() - began < 6.5, "the servers were ended one after the other"
        for pid in pids:
            await _assert_gone(pid)
    finally:
        for pid in pids:
            _kill(pid)


async def test_an_opening_still_hanging_at_the_deadline_is_named_with_the_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hub_module, "_CLOSE_S", 0.3)
    hangs = _Hangs()
    hub = McpHub({}, (), (), {"held": McpServerConfig(name="held", command="held")}, {}, {})
    hub._opening = asyncio.create_task(hangs.run())
    await asyncio.sleep(0)  # let the opening start, so the close cancels a running ending
    with capture_logs() as logs:
        await asyncio.wait_for(hub.close(), 5)
    named: list[dict[str, object]] = [entry for entry in logs if entry.get("event") == "mcp_close_given_up"]
    assert [(entry.get("starting"), entry.get("seconds")) for entry in named] == [(["held"], 0.3)]
    hangs.let_go.set()
    await hub._opening
