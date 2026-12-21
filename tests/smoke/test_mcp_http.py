"""MCP servers reached at a URL: the fixture server is served in this process over streamable HTTP and over SSE, behind
a check of the Authorization header, and connected to the way a user configures it. A wrong token and a closed port
are reported as such. Nothing is mocked: a real HTTP server on a free port, the real client library."""

import asyncio
import importlib.util
import json
import os
import socket
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest
import pytest_asyncio
import uvicorn
from mcp import Client, MCPError
from mcp.server.mcpserver import MCPServer
from mcp.types import (
    CONNECTION_CLOSED,
    INTERNAL_ERROR,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    CallToolResult,
    EmptyResult,
    RequestParamsMeta,
    TextContent,
)
from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from structlog.testing import capture_logs

from dotagent.config import McpServerConfig
from dotagent.core.errors import McpError
from dotagent.core.types import JsonObject
from dotagent.mcp import connection as connection_module
from dotagent.mcp.hub import McpHub, ServerReport, inspect_servers, open_hub
from dotagent.mcp.types import McpTool

pytestmark = [pytest.mark.asyncio(loop_scope="module"), pytest.mark.usefixtures("environment")]

FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_fixture_server.py"
TOKEN: str = "http-fixture-token"
TOKEN_VARIABLE: str = "DOT_TEST_HTTP_TOKEN"
START_TIMEOUT_S: float = 15.0
REPORTED_WITHIN_S: float = 10.0


def _fixture_server() -> MCPServer:
    spec = importlib.util.spec_from_file_location("mcp_fixture_server", FIXTURE)
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server: MCPServer = module.server
    return server


class _BearerGuard:
    """An ASGI wrapper that lets a request through only with the expected Authorization header; 401 otherwise."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self._app = app
        self._expected = f"Bearer {token}"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and Headers(scope=scope).get("authorization") != self._expected:
            await Response("who are you?", status_code=401)(scope, receive, send)
            return
        await self._app(scope, receive, send)


@dataclass(frozen=True)
class _Served:
    port: int
    server: uvicorn.Server
    task: asyncio.Task[None]


async def _serve(app: ASGIApp) -> _Served:
    return await _serve_on(app, 0)


async def _serve_on(app: ASGIApp, port: int) -> _Served:
    server: uvicorn.Server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task: asyncio.Task[None] = asyncio.create_task(server.serve())
    deadline: float = time.monotonic() + START_TIMEOUT_S
    while not server.started:
        if task.done():
            task.result()
            raise AssertionError("the HTTP server stopped before it started")
        assert time.monotonic() < deadline, "the HTTP server did not start in time"
        await asyncio.sleep(0.05)
    port: int = server.servers[0].sockets[0].getsockname()[1]
    return _Served(port=port, server=server, task=task)


async def _stop(served: _Served) -> None:
    served.server.should_exit = True
    await served.task


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


@pytest.fixture(scope="module")
def environment(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    home: Path = tmp_path_factory.mktemp("home")
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_LOG_DIR", str(home / "logs"))
    patch.setenv(TOKEN_VARIABLE, TOKEN)
    yield
    patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def http_port() -> AsyncIterator[int]:
    served: _Served = await _serve(_BearerGuard(_fixture_server().streamable_http_app(), TOKEN))
    try:
        yield served.port
    finally:
        await _stop(served)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def sse_port() -> AsyncIterator[int]:
    served: _Served = await _serve(_BearerGuard(_fixture_server().sse_app(), TOKEN))
    try:
        yield served.port
    finally:
        await _stop(served)


def _login_env() -> dict[str, str]:
    return dict(os.environ)


def _http(name: str, port: int, header: str) -> McpServerConfig:
    return McpServerConfig(
        name=name, url=f"http://127.0.0.1:{port}/mcp", headers={"Authorization": header}, call_timeout_s=5.0
    )


def _sse(name: str, port: int, header: str) -> McpServerConfig:
    return McpServerConfig(
        name=name,
        url=f"http://127.0.0.1:{port}/sse",
        transport="sse",
        headers={"Authorization": header},
        call_timeout_s=5.0,
    )


async def _add_through(hub: McpHub, server: str) -> str:
    names: set[str] = {tool.exposed_name for tool in hub.tools}
    assert f"mcp__{server}__add" in names, names
    add: McpTool = next(tool for tool in hub.tools if tool.server == server and tool.remote_name == "add")
    result: CallToolResult = (await hub.call(add, {"a": 2, "b": 3}, sandbox=hub.sandbox)).result
    assert not result.is_error, result
    (block,) = result.content
    assert isinstance(block, TextContent)
    return block.text


async def test_a_server_at_a_url_is_reached_over_streamable_http_with_its_headers(http_port: int) -> None:
    hub: McpHub = await open_hub([_http("docs", http_port, f"Bearer ${{{TOKEN_VARIABLE}}}")], _login_env())
    try:
        assert await _add_through(hub, "docs") == "5"
    finally:
        await hub.close()


async def test_a_server_at_a_url_is_reached_over_sse_when_asked(sse_port: int) -> None:
    hub: McpHub = await open_hub([_sse("legacy", sse_port, f"Bearer ${{{TOKEN_VARIABLE}}}")], _login_env())
    try:
        assert await _add_through(hub, "legacy") == "5"
    finally:
        await hub.close()


async def test_a_wrong_token_is_reported_as_a_refused_connection_without_the_headers(
    http_port: int, sse_port: int
) -> None:
    started: float = time.monotonic()
    reports: tuple[ServerReport, ...] = await inspect_servers(
        [_http("docs", http_port, "Bearer wrong"), _sse("legacy", sse_port, "Bearer wrong")], _login_env()
    )
    assert time.monotonic() - started < REPORTED_WITHIN_S
    for report in reports:
        assert report.error is not None and "refused the connection" in report.error, report
        assert "check the url, the headers" in report.error
        assert report.detail["url"] == f"http://127.0.0.1:{http_port if report.server == 'docs' else sse_port}/" + (
            "mcp" if report.server == "docs" else "sse"
        )
        assert "headers" not in report.detail
        assert "wrong" not in str(report.detail)


async def test_a_closed_port_is_reported_as_unreachable_quickly() -> None:
    nobody: McpServerConfig = McpServerConfig(name="nobody", url=f"http://127.0.0.1:{_closed_port()}/mcp")
    started: float = time.monotonic()
    (report,) = await inspect_servers([nobody], _login_env())
    assert time.monotonic() - started < REPORTED_WITHIN_S
    assert report.error is not None and "could not be reached" in report.error, report
    assert report.detail["transport"] == "http"
    assert "stderr_tail" not in report.detail


@pytest.mark.parametrize(
    ("code", "words", "again"),
    [
        (CONNECTION_CLOSED, "Connection closed", True),
        (INVALID_REQUEST, "Session terminated", True),
        (INTERNAL_ERROR, "Server returned an error response", True),
        (METHOD_NOT_FOUND, "Method not found", False),
    ],
)
async def test_a_quiet_session_is_pinged_and_connected_again_unless_its_server_answers(
    http_port: int, monkeypatch: pytest.MonkeyPatch, code: int, words: str, again: bool
) -> None:
    """Item 513: Tavily's session went quiet for 17 minutes, its connection broke, and the four searches sent on it
    failed at once. A session quiet for a while (here, any) is pinged before it is used. One whose ping finds it gone
    (the connection closed, its server ended the session or failed: the library's own errors, raised here once) is
    connected again, and the call goes on the new one; a server that answers the ping with not knowing it is there,
    and its session is used as it is. The call is of wipe, which declares no hints and is never called twice."""
    monkeypatch.setattr(connection_module, "_QUIET_CHECK_S", 0.0)
    # A session of the protocol that has a ping (the SDK's server here speaks the modern one, which has none).
    monkeypatch.setattr(connection_module, "MODERN_PROTOCOL_VERSIONS", ())
    pinged: list[Client] = []
    ping: Callable[..., Awaitable[EmptyResult]] = Client.send_ping

    async def answered_once(self: Client, *, meta: RequestParamsMeta | None = None) -> EmptyResult:
        pinged.append(self)
        if len(pinged) == 1:
            raise MCPError(code, words)
        return await ping(self, meta=meta)

    monkeypatch.setattr(Client, "send_ping", answered_once)
    hub: McpHub = await open_hub([_http("docs", http_port, f"Bearer ${{{TOKEN_VARIABLE}}}")], _login_env())
    try:
        wipe: McpTool = next(tool for tool in hub.tools if tool.server == "docs" and tool.remote_name == "wipe")
        with capture_logs() as logs:
            result: CallToolResult = (await hub.call(wipe, {"target": "the cache"}, sandbox=hub.sandbox)).result
        assert not result.is_error, result
        (block,) = result.content
        assert isinstance(block, TextContent) and block.text == "wiped the cache"
        events: list[object] = [entry["event"] for entry in logs]
        if again:
            assert events[:2] == ["mcp_server_quiet_session_gone", "mcp_server_restart"], events
        else:
            assert "mcp_server_restart" not in events and "mcp_server_quiet_session_gone" not in events, events
        # The session the call went on was not pinged again: a new one is fresh, and one that answered is too.
        assert len(pinged) == 1
    finally:
        await hub.close()


async def test_a_quiet_session_of_the_modern_protocol_is_not_pinged(
    http_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review of every module: the modern protocol has no ping (the SDK warns it is removed, and a server may refuse
    it, which read as a session gone and connected again each quiet minute); a call that fails reconnects instead."""
    monkeypatch.setattr(connection_module, "_QUIET_CHECK_S", 0.0)
    pinged: list[Client] = []

    async def counted(self: Client, *, meta: RequestParamsMeta | None = None) -> EmptyResult:
        pinged.append(self)
        raise MCPError(INTERNAL_ERROR, "a ping should not be sent")

    monkeypatch.setattr(Client, "send_ping", counted)
    hub: McpHub = await open_hub([_http("docs", http_port, f"Bearer ${{{TOKEN_VARIABLE}}}")], _login_env())
    try:
        wipe: McpTool = next(tool for tool in hub.tools if tool.server == "docs" and tool.remote_name == "wipe")
        with capture_logs() as logs:
            result: CallToolResult = (await hub.call(wipe, {"target": "the cache"}, sandbox=hub.sandbox)).result
        assert not result.is_error, result
        assert pinged == [] and "mcp_server_restart" not in [entry["event"] for entry in logs]
    finally:
        await hub.close()


class _SessionEnder:
    """An ASGI wrapper that, once ``end_next`` is set, answers the next tool call as a server built on the MCP SDK
    answers a request of a session it ended or never knew: HTTP 404 with a JSON-RPC error of its own words in the body
    (``streamable_http_manager.py``: "Session not found"), its id null, as the server had not read the request. Every
    other request goes through."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app
        self.end_next: bool = False
        self.end_message: str = "Session not found"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not (self.end_next and scope["type"] == "http" and scope["method"] == "POST"):
            await self._app(scope, receive, send)
            return
        body: bytes = b""
        more: bool = True
        while more:
            message = await receive()
            body += message.get("body", b"")
            more = message.get("more_body", False)
        asked: JsonObject = json.loads(body)
        if asked.get("method") != "tools/call":
            replayed: bool = False

            async def again() -> Message:
                nonlocal replayed
                if replayed:
                    return await receive()
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}

            await self._app(scope, again, send)
            return
        self.end_next = False
        error: JsonObject = {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": INVALID_REQUEST, "message": self.end_message},
        }
        await JSONResponse(error, status_code=404)(scope, receive, send)


async def test_a_session_its_server_ended_fails_a_call_once_and_the_next_call_connects_again() -> None:
    """Item 513: a call on a session its server ended is a connection lost, not a call refused. The server answers
    with a 404 that holds a JSON-RPC error in its own words, as servers built on the MCP SDK do; the call fails, and
    the next call connects again rather than fail on the same session. wipe declares no hints, so its failed call is
    not repeated."""
    ender: _SessionEnder = _SessionEnder(_BearerGuard(_fixture_server().streamable_http_app(), TOKEN))
    served: _Served = await _serve(ender)
    hub: McpHub = await open_hub([_http("docs", served.port, f"Bearer ${{{TOKEN_VARIABLE}}}")], _login_env())
    try:
        wipe: McpTool = next(tool for tool in hub.tools if tool.server == "docs" and tool.remote_name == "wipe")
        assert not (await hub.call(wipe, {"target": "the cache"}, sandbox=hub.sandbox)).result.is_error
        ender.end_next = True
        with pytest.raises(McpError, match="closed the connection while running wipe") as lost:
            await hub.call(wipe, {"target": "the cache"}, sandbox=hub.sandbox)
        assert lost.value.context["error"] == "Session not found"
        with capture_logs() as logs:
            result: CallToolResult = (await hub.call(wipe, {"target": "the cache"}, sandbox=hub.sandbox)).result
        assert not result.is_error, result
        assert "mcp_server_restart" in [entry["event"] for entry in logs]
    finally:
        await hub.close()
        await _stop(served)


async def test_a_lost_mcp_session_masks_its_connection_log() -> None:
    marker: str = "local-fixture-value"
    ender = _SessionEnder(_BearerGuard(_fixture_server().streamable_http_app(), TOKEN))
    served: _Served = await _serve(ender)
    address: str = f"http://127.0.0.1:{served.port}/mcp?code={marker}"
    ender.end_message = f"Session not found at {address}"
    config: McpServerConfig = _http("docs", served.port, f"Bearer ${{{TOKEN_VARIABLE}}}").model_copy(
        update={"url": address}
    )
    hub: McpHub = await open_hub([config], _login_env())
    try:
        wipe: McpTool = next(tool for tool in hub.tools if tool.remote_name == "wipe")
        ender.end_next = True
        with capture_logs() as logs, pytest.raises(McpError, match="closed the connection"):
            await hub.call(wipe, {"target": "sample"}, sandbox=hub.sandbox)
        (lost,) = [entry for entry in logs if entry["event"] == "mcp_server_connection_lost"]
        assert "Session not found" in str(lost["error"])
        assert marker not in str(lost["error"])
    finally:
        await hub.close()
        await _stop(served)
