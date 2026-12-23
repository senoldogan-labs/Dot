"""The tools of an MCP server that offers many (items 426 and 524), for real: a server of 32 tools, served in this
process over streamable HTTP and added by its address. It is ready with every one of them, and the server comes back
with just the tools the owner ticks for the runs that start next, or with all of them and no list when every one is
ticked. A server set up in Dot's config, or one that is not there, is refused."""

import asyncio
import json
import socket
import sys
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.types import ASGIApp

from dotagent.agent.manager import RunManager
from dotagent.config import McpServerConfig, load_config
from dotagent.core.errors import ConfigError
from dotagent.core.paths import connected_servers_path
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.mcp.connected import read_connected
from dotagent.mcp.types import McpTool
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "tool-choice-token"
FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_fixture_server.py"
START_TIMEOUT_S: float = 15.0
READY_WITHIN_S: float = 30.0
_POLL_S: float = 0.2
# More than the 30 Dot once took from a server without a choice.
_TOOLS: int = 32


def _many_server() -> MCPServer:
    """An MCP server open to all, with many tools."""
    server: MCPServer = MCPServer("many")

    def tool(number: int) -> None:
        def run() -> str:
            return f"tool {number:02d} ran"

        server.add_tool(run, name=f"tool_{number:02d}", description=f"Does the {number:02d}th thing of the many.")

    for number in range(_TOOLS):
        tool(number)
    return server


@dataclass(frozen=True)
class _Served:
    url: str
    server: uvicorn.Server
    task: asyncio.Task[None]


async def _serve(app: ASGIApp, listener: socket.socket) -> _Served:
    port: int = listener.getsockname()[1]
    server: uvicorn.Server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    task: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    deadline: float = time.monotonic() + START_TIMEOUT_S
    while not server.started:
        if task.done():
            task.result()
            raise AssertionError("the HTTP server stopped before it started")
        assert time.monotonic() < deadline, "the HTTP server did not start in time"
        await asyncio.sleep(0.05)
    return _Served(url=f"http://127.0.0.1:{port}", server=server, task=task)


@dataclass(frozen=True)
class _World:
    runtime: Runtime
    dot: str
    many: str


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def world(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[_World]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n'
        f'[[mcp]]\nname = "fixture"\ncommand = {json.dumps(sys.executable)}\nargs = [{json.dumps(str(FIXTURE))}]'
        "\n\n[agent]"
        "\ngoal_mode = false",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_LOG_DIR", str(home / "logs"))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    many: _Served = await _serve(_many_server().streamable_http_app(), bind_listener("127.0.0.1", 0))
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    manager: RunManager = RunManager(runtime)
    stopping: asyncio.Event = asyncio.Event()
    listener: socket.socket = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=port,
        started_at=time.time(),
        stopping=stopping,
    )
    dot: DotServer = DotServer(serving_config(create_app(context)), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(dot.serve(sockets=[listener]))
    while not dot.started:
        assert not serving.done(), "Dot's server stopped while starting"
        await asyncio.sleep(0.05)
    try:
        yield _World(runtime=runtime, dot=f"http://127.0.0.1:{port}", many=many.url)
    finally:
        dot.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()
        await close_runtime(runtime)
        many.server.should_exit = True
        await many.task
        patch.undo()


def _client(world: _World) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=world.dot, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=60.0)


async def _view(client: httpx.AsyncClient, name: str) -> dict[str, object]:
    response: httpx.Response = await client.get("/api/mcp/servers")
    assert response.status_code == 200, response.text
    found: list[dict[str, object]] = [view for view in response.json()["servers"] if view["name"] == name]
    assert len(found) == 1, response.json()
    return found[0]


async def _settled(client: httpx.AsyncClient, name: str) -> dict[str, object]:
    async with asyncio.timeout(READY_WITHIN_S):
        while True:
            view: dict[str, object] = await _view(client, name)
            if view["state"] not in ("trying", "signing_in"):
                return view
            await asyncio.sleep(_POLL_S)


async def _added(world: _World, client: httpx.AsyncClient, name: str) -> dict[str, object]:
    response: httpx.Response = await client.post(
        "/api/mcp/servers", json={"service": None, "name": name, "address": f"{world.many}/mcp", "origin": world.dot}
    )
    assert response.status_code == 200, response.text
    return await _settled(client, name)


async def test_a_server_of_many_tools_is_ready_with_all_of_them_and_offers_just_the_chosen(world: _World) -> None:
    names: list[str] = [f"tool_{number:02d}" for number in range(_TOOLS)]
    async with _client(world) as client:
        ready: dict[str, object] = await _added(world, client, "many")
        # Ready with every tool it lists, and the page is told it may cut them down.
        assert (ready["state"], ready["origin"], ready["picks_tools"]) == ("ready", "connected", True), ready
        assert ready["tools"] == names, ready
        assert sorted(tool.remote_name for tool in world.runtime.mcp.tools if tool.server == "many") == names
        # What it offers, in its own order, and no allow list yet.
        offered: httpx.Response = await client.get("/api/mcp/servers/many/offered")
        assert offered.status_code == 200, offered.text
        listing: dict[str, object] = offered.json()
        assert "limit" not in listing and listing["allow"] == [], listing
        assert [tool["name"] for tool in listing["tools"]] == names  # type: ignore[attr-defined]
        assert listing["tools"][3] == {"name": "tool_03", "description": "Does the 03th thing of the many."}  # type: ignore[index]
        # A name the server does not list and none are refused, and nothing changes.
        unknown: httpx.Response = await client.put("/api/mcp/servers/many/allow", json={"tools": ["tool_01", "nope"]})
        assert unknown.status_code == 422 and "nope" in unknown.text, unknown.text
        none: httpx.Response = await client.put("/api/mcp/servers/many/allow", json={"tools": []})
        assert none.status_code == 422, none.text
        assert len([tool for tool in world.runtime.mcp.tools if tool.server == "many"]) == _TOOLS
        # The chosen two come back as the server's tools, in the server's order, whichever order they were sent in.
        chosen: httpx.Response = await client.put("/api/mcp/servers/many/allow", json={"tools": ["tool_03", "tool_01"]})
        assert chosen.status_code == 200, chosen.text
        cut: dict[str, object] = chosen.json()
        assert (cut["state"], cut["tools"], cut["picks_tools"]) == ("ready", ["tool_01", "tool_03"], True), cut
        assert sorted(tool.remote_name for tool in world.runtime.mcp.tools if tool.server == "many") == [
            "tool_01",
            "tool_03",
        ]
        # The choice is kept with the server, so a restart offers the same two.
        kept = {config.name: config for config in read_connected(connected_servers_path()).servers}
        assert kept["many"].allow == ["tool_01", "tool_03"]
        # Every one chosen keeps no list: the server offers all of its tools again, those it adds later too.
        everything: httpx.Response = await client.put("/api/mcp/servers/many/allow", json={"tools": names})
        assert everything.status_code == 200 and everything.json()["tools"] == names, everything.text
        kept = {config.name: config for config in read_connected(connected_servers_path()).servers}
        assert kept["many"].allow == []
        # The page's own servers only: one set up in Dot's config, and one that is not there, are refused.
        config_set: httpx.Response = await client.put("/api/mcp/servers/fixture/allow", json={"tools": ["add"]})
        assert config_set.status_code == 409, config_set.text
        assert (await client.get("/api/mcp/servers/fixture/offered")).status_code == 409
        assert (await client.get("/api/mcp/servers/nothing/offered")).status_code == 404
        # Removed, it leaves no record behind, and a try that failed before is not left to show again.
        removed: httpx.Response = await client.delete("/api/mcp/servers/many")
        assert removed.status_code == 200, removed.text
        assert all(view["name"] != "many" for view in removed.json()["servers"])
        assert all(config.name != "many" for config in read_connected(connected_servers_path()).servers)


async def test_a_choice_that_cannot_connect_is_not_kept_and_the_owner_may_choose_again(world: _World) -> None:
    """The server goes away between the list and the choice: the connection fails, the choice is not written down, and
    the server stays as it was, with its tools and its **Choose tools**."""
    async with _client(world) as client:
        ready: dict[str, object] = await _added(world, client, "many")
        assert (ready["state"], ready["picks_tools"]) == ("ready", True), ready
        listing: httpx.Response = await client.get("/api/mcp/servers/many/offered")
        assert listing.status_code == 200, listing.text
        real = world.runtime.mcp.connect

        async def refused(config: McpServerConfig) -> tuple[McpTool, ...]:
            raise ConfigError("the server is not answering", {"server": config.name})

        world.runtime.mcp.connect = refused  # type: ignore[method-assign]
        try:
            chosen: httpx.Response = await client.put("/api/mcp/servers/many/allow", json={"tools": ["tool_01"]})
        finally:
            world.runtime.mcp.connect = real  # type: ignore[method-assign]
        assert chosen.status_code >= 400, chosen.text
        # The refused choice is not on disk: the server keeps no allow list.
        written = {config.name: config for config in read_connected(connected_servers_path()).servers}
        assert "many" not in written or written["many"].allow == [], written.get("many")
        again: dict[str, object] = await _view(client, "many")
        assert (again["state"], again["picks_tools"], len(again["tools"])) == ("ready", True, _TOOLS), again  # type: ignore[arg-type]
        retry: httpx.Response = await client.put("/api/mcp/servers/many/allow", json={"tools": ["tool_02"]})
        assert retry.status_code == 200 and retry.json()["tools"] == ["tool_02"], retry.text
        await client.delete("/api/mcp/servers/many")
