"""The connected MCP servers (items 279 and 316), for real: an MCP server that is its own authorization server, served
in this process (the MCP library's own, with a provider that says yes to every sign-in), and Dot's own server in front
of a runtime. Added by its address, the server asks for a sign-in: the page the add answers with is followed as a
browser would, to Dot's ``/oauth/callback``, and the server is then offered to runs with its tool, kept with its sign-in
(readable by the owner alone) and connected again at the next start, its token renewed once it ran out. A server whose
sign-in is gone is left out with words that send the owner to Settings › Connect apps; Remove forgets the server and its
sign-in. A server open to all is added without a sign-in, and a bad name, a page of another address and a stray callback
are refused.

Nothing is mocked but macOS's answers: real HTTP servers on free ports and the real client library."""

import asyncio
import json
import os
import secrets
import socket
import stat
import sys
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
import uvicorn
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.mcpserver import MCPServer
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from mcp.types import CallToolResult, TextContent
from pydantic import AnyUrl
from starlette.types import ASGIApp

from dotagent.agent.manager import RunManager
from dotagent.config import McpOwnerClient, McpServerConfig, load_config
from dotagent.core.paths import connected_servers_path, env_file_path
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.mcp import google_client, signin
from dotagent.mcp.catalogue import (
    GOOGLE_CLIENT_NAMES,
    MCP_SERVICES,
    McpService,
    ServiceSecret,
    SetupStep,
    client_names,
)
from dotagent.mcp.connected import keep_connected, read_connected
from dotagent.mcp.google_client import share_google_client
from dotagent.mcp.hub import McpHub, open_hub
from dotagent.mcp.signin import SIGN_IN_AGAIN, kept_sign_in, read_sign_in, sign_in_path
from dotagent.mcp.types import McpGoogleReturn, McpTool
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.secrets import parse_env_file, remove_env_value, write_env_value
from dotagent.server import routes_mcp
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.meta import FINISH_TOOL

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "mcp-sign-in-token"
SCOPE: str = "tools"
# Tokens of the test's authorization server run out this soon, so that the test sees one renewed.
LIFETIME_S: int = 3
START_TIMEOUT_S: float = 15.0
READY_WITHIN_S: float = 30.0
_POLL_S: float = 0.02
# The tools of the server that offers many: more than the 30 Dot once took from a server without a choice.
_MANY_TOOLS: int = 40
FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_fixture_server.py"
_PHONE_PX: int = 860
# The name a phone reaches the daemon at, through the tailnet's proxy (item 2459).
TAILNET_NAME: str = "dot-mac.tailnet-test.ts.net"
_SCRIPTED_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
PHONE_ORIGIN: str = f"https://{TAILNET_NAME}"


def _expire_kept(path: Path) -> None:
    """Put a kept sign-in's expiry in the past, instead of sleeping its token's lifetime out (item 3985)."""
    record: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    record["expires_at"] = time.time() - 1
    path.write_text(json.dumps(record), encoding="utf-8")


@dataclass
class _YesSayer:
    """An authorization server in memory that says yes to every sign-in, and counts the sign-ins and renewals."""

    clients: dict[str, OAuthClientInformationFull] = field(default_factory=dict)
    codes: dict[str, AuthorizationCode] = field(default_factory=dict)
    access: dict[str, AccessToken] = field(default_factory=dict)
    refresh: dict[str, RefreshToken] = field(default_factory=dict)
    authorized: int = 0
    renewed: int = 0

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        return self.clients.get(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        assert client_info.client_id is not None
        self.clients[client_info.client_id] = client_info

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        assert client.client_id is not None
        self.authorized += 1
        code: str = secrets.token_urlsafe(16)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [SCOPE],
            expires_at=time.time() + 300,
            client_id=client.client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        return self.codes.get(authorization_code)

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        del self.codes[authorization_code.code]
        return self._issue(authorization_code.client_id, authorization_code.scopes, authorization_code.resource)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        return self.refresh.get(refresh_token)

    async def exchange_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]
    ) -> OAuthToken:
        self.renewed += 1
        del self.refresh[refresh_token.token]
        return self._issue(refresh_token.client_id, scopes or refresh_token.scopes, refresh_token.resource)

    async def load_access_token(self, token: str) -> AccessToken | None:
        found: AccessToken | None = self.access.get(token)
        if found is None or (found.expires_at is not None and found.expires_at < time.time()):
            return None
        return found

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        self.access.pop(token.token, None)
        self.refresh.pop(token.token, None)

    def forget_everyone(self) -> None:
        """Every sign-in ends: the tokens given so far are good for nothing."""
        self.access.clear()
        self.refresh.clear()

    def _issue(self, client_id: str, scopes: list[str], resource: str | None) -> OAuthToken:
        access: str = secrets.token_urlsafe(24)
        refresh: str = secrets.token_urlsafe(24)
        self.access[access] = AccessToken(
            token=access,
            client_id=client_id,
            scopes=scopes,
            expires_at=int(time.time()) + LIFETIME_S,
            resource=resource,
        )
        self.refresh[refresh] = RefreshToken(token=refresh, client_id=client_id, scopes=scopes, resource=resource)
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=LIFETIME_S,
            refresh_token=refresh,
            scope=" ".join(scopes),
        )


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


async def _stop(served: _Served) -> None:
    served.server.should_exit = True
    await served.task


def _auth_server(name: str, provider: _YesSayer, base: str) -> MCPServer:
    """An MCP server ``name`` that is its own authorization server at ``base``, with no tool yet."""
    return MCPServer(
        name,
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=base,
            resource_server_url=f"{base}/mcp",
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]
            ),
            required_scopes=[SCOPE],
            validate_token_resource=True,
        ),
    )


# The OAuth client the owner registered with the server that registers none (item 2111).
OWNED_ID: str = "owner-registered-client"
OWNED_SECRET: str = "owner-registered-secret"


def _owned_server(provider: _YesSayer, base: str) -> MCPServer:
    """An MCP server that is its own authorization server at ``base`` and registers no client, as Google's and
    Slack's: only a client registered with it beforehand, the owner's, signs in. One tool."""
    server: MCPServer = MCPServer(
        "owned",
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=base,
            resource_server_url=f"{base}/mcp",
            client_registration_options=ClientRegistrationOptions(
                enabled=False, valid_scopes=[SCOPE], default_scopes=[SCOPE]
            ),
            required_scopes=[SCOPE],
            validate_token_resource=True,
        ),
    )

    @server.tool()
    def whoami() -> str:
        """Who the caller is signed in as."""
        return "the owner, through their own client"

    return server


def _signed_server(provider: _YesSayer, base: str) -> MCPServer:
    """An MCP server that is its own authorization server at ``base``, with one tool."""
    server: MCPServer = _auth_server("signed", provider, base)

    @server.tool()
    def whoami() -> str:
        """Who the caller is signed in as."""
        return "the owner, signed in"

    return server


def _many_signed_server(provider: _YesSayer, base: str) -> MCPServer:
    """An MCP server that is its own authorization server at ``base``, with many tools (more than the 30 Dot once
    took from a server without a choice, item 524)."""
    server: MCPServer = _auth_server("many", provider, base)

    def tool(number: int) -> None:
        def run() -> str:
            return f"tool {number:02d} ran"

        server.add_tool(run, name=f"tool_{number:02d}", description=f"Does the {number:02d}th thing of the many.")

    for number in range(_MANY_TOOLS):
        tool(number)
    return server


def _open_server() -> MCPServer:
    """An MCP server open to all, with one tool."""
    server: MCPServer = MCPServer("open")

    @server.tool()
    def ping() -> str:
        """Answer pong."""
        return "pong"

    return server


@dataclass(frozen=True)
class _World:
    runtime: Runtime
    dot: str
    provider: _YesSayer
    signed: str
    open: str
    owned_provider: _YesSayer
    owned: str
    manager: RunManager


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def world(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[_World]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[server]\nreach = ["{TAILNET_NAME}"]\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n'
        f'[[mcp]]\nname = "fixture"\ncommand = {json.dumps(sys.executable)}\nargs = [{json.dumps(str(FIXTURE))}]'
        "\n\n[agent]"
        "\ngoal_mode = false",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_LOG_DIR", str(home / "logs"))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    provider: _YesSayer = _YesSayer()
    signed_listener: socket.socket = bind_listener("127.0.0.1", 0)
    signed_base: str = f"http://127.0.0.1:{signed_listener.getsockname()[1]}"
    signed: _Served = await _serve(_signed_server(provider, signed_base).streamable_http_app(), signed_listener)
    opened: _Served = await _serve(_open_server().streamable_http_app(), bind_listener("127.0.0.1", 0))
    owned_provider: _YesSayer = _YesSayer()
    owned_listener: socket.socket = bind_listener("127.0.0.1", 0)
    owned_base: str = f"http://127.0.0.1:{owned_listener.getsockname()[1]}"
    owned: _Served = await _serve(_owned_server(owned_provider, owned_base).streamable_http_app(), owned_listener)
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    manager: RunManager = RunManager(runtime)
    stopping: asyncio.Event = asyncio.Event()
    listener: socket.socket = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    # Registered with the server by the owner, for the address Dot's page comes back to; its secret is sent the way
    # every authorization server takes it (RFC 6749 2.3.1), which Dot uses when the server lists it.
    owned_provider.clients[OWNED_ID] = OAuthClientInformationFull(
        client_id=OWNED_ID,
        client_secret=OWNED_SECRET,
        token_endpoint_auth_method="client_secret_basic",
        redirect_uris=[AnyUrl(f"http://127.0.0.1:{port}/oauth/callback")],
        grant_types=["authorization_code", "refresh_token"],
        scope=SCOPE,
    )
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
        yield _World(
            runtime=runtime,
            dot=f"http://127.0.0.1:{port}",
            provider=provider,
            signed=signed.url,
            open=opened.url,
            owned_provider=owned_provider,
            owned=owned.url,
            manager=manager,
        )
    finally:
        dot.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()
        await close_runtime(runtime)
        await _stop(opened)
        await _stop(signed)
        await _stop(owned)
        patch.undo()


def _client(world: _World) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=world.dot, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=60.0)


async def _server_view(client: httpx.AsyncClient, name: str) -> dict[str, object]:
    response: httpx.Response = await client.get("/api/mcp/servers")
    assert response.status_code == 200, response.text
    found: list[dict[str, object]] = [view for view in response.json()["servers"] if view["name"] == name]
    assert len(found) == 1, response.json()
    return found[0]


async def _ready(client: httpx.AsyncClient, name: str) -> dict[str, object]:
    async with asyncio.timeout(READY_WITHIN_S):
        while True:
            view: dict[str, object] = await _server_view(client, name)
            if view["state"] not in ("trying", "signing_in"):
                return view
            await asyncio.sleep(_POLL_S)


async def _called(hub: McpHub, server: str, tool_name: str) -> str:
    tool: McpTool = next(tool for tool in hub.tools if tool.server == server and tool.remote_name == tool_name)
    result: CallToolResult = (await hub.call(tool, {}, sandbox=hub.sandbox)).result
    assert not result.is_error, result
    texts: list[str] = [block.text for block in result.content if isinstance(block, TextContent)]
    return "".join(texts)


async def test_a_server_that_asks_signs_in_in_the_browser_and_stays_signed_in(world: _World) -> None:
    async with _client(world) as client:
        added: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={"service": None, "name": "signed", "address": f"{world.signed}/mcp", "origin": world.dot},
        )
        assert added.status_code == 200, added.text
        asking: dict[str, object] = added.json()
        assert (asking["state"], asking["origin"]) == ("signing_in", "connected")
        link: object = asking["link"]
        assert isinstance(link, str) and link.startswith(f"{world.signed}/authorize?")
        # The owner's browser: the authorization server's page says yes and sends it back to Dot.
        async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as browser:
            back: httpx.Response = await browser.get(link)
        assert back.status_code == 200, back.text
        assert str(back.url).startswith(f"{world.dot}/oauth/callback?")
        assert "Back from signed</h1>" in back.text and "Dot is finishing the sign-in" in back.text
        ready: dict[str, object] = await _ready(client, "signed")
        assert (ready["state"], ready["tools"], ready["signs_in"], ready["error"]) == (
            "ready",
            ["whoami"],
            True,
            None,
        )
        # Offered to the runs that start now, and called through the hub.
        assert "mcp__signed__whoami" in world.runtime.registry.tools
        assert await _called(world.runtime.mcp, "signed", "whoami") == "the owner, signed in"
        assert world.provider.authorized == 1
    # Kept for the next start: the address, and the sign-in in a file the owner alone reads.
    (kept,) = read_connected(connected_servers_path()).servers
    assert (kept.name, kept.url, kept.oauth) == ("signed", f"{world.signed}/mcp", True)
    path: Path = sign_in_path("signed")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    stored = read_sign_in(path)
    assert stored is not None and stored.tokens is not None and stored.redirect_uri == f"{world.dot}/oauth/callback"
    # Where the token is renewed is kept with it, and given back to the next start's sign-in (the review of every
    # module: without it a token endpoint that is not /token of the server's origin answered 404 at every start).
    assert stored.metadata is not None and str(stored.metadata.token_endpoint).startswith(world.signed)
    assert kept_sign_in(kept).context.oauth_metadata == stored.metadata
    # The next start, once the token ran out: it is renewed, and no one is asked to sign in again.
    _expire_kept(path)
    renewed_before: int = world.provider.renewed
    hub: McpHub = await open_hub([kept], {})
    try:
        assert hub.failures == ()
        assert await _called(hub, "signed", "whoami") == "the owner, signed in"
    finally:
        await hub.close()
    assert world.provider.renewed > renewed_before
    assert world.provider.authorized == 1


async def test_a_server_added_with_the_owners_client_signs_in_with_it_and_keeps_it_in_dot_s_env_file(
    world: _World,
) -> None:
    """Item 2111: a server whose authorization server registers no client is added by its address with the OAuth
    client the owner registered there; Dot signs in with it (PKCE, the scope, the resource, the secret), keeps its id
    and secret in its .env and no record holds them, renews the token with it, and Remove takes them out."""
    async with _client(world) as client:
        added: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={
                "service": None,
                "name": "owned",
                "address": f"{world.owned}/mcp",
                "origin": world.dot,
                "client": {"client_id": OWNED_ID, "client_secret": OWNED_SECRET, "scopes": [SCOPE]},
            },
        )
        assert added.status_code == 200, added.text
        asking: dict[str, object] = added.json()
        assert (asking["state"], asking["owner_client"]) == ("signing_in", True)
        link: object = asking["link"]
        assert isinstance(link, str) and link.startswith(f"{world.owned}/authorize?")
        assert OWNED_SECRET not in link and parse_qs(urlsplit(link).query)["client_id"] == [OWNED_ID]
        async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as browser:
            back: httpx.Response = await browser.get(link)
        assert back.status_code == 200 and str(back.url).startswith(f"{world.dot}/oauth/callback?"), back.text
        ready: dict[str, object] = await _ready(client, "owned")
        assert (ready["state"], ready["tools"], ready["signs_in"], ready["owner_client"], ready["error"]) == (
            "ready",
            ["whoami"],
            True,
            True,
            None,
        )
        assert await _called(world.runtime.mcp, "owned", "whoami") == "the owner, through their own client"
        assert world.owned_provider.authorized == 1 and world.owned_provider.clients.keys() == {OWNED_ID}
    (kept,) = [server for server in read_connected(connected_servers_path()).servers if server.name == "owned"]
    assert kept.oauth and kept.owner_client is not None
    assert (kept.owner_client.client_id, kept.owner_client.client_secret, kept.owner_client.scopes) == (
        "${MCP_OWNED_CLIENT_ID}",
        "${MCP_OWNED_CLIENT_SECRET}",
        [SCOPE],
    )
    env: dict[str, str] = parse_env_file(env_file_path().read_text(encoding="utf-8"))
    assert (env["MCP_OWNED_CLIENT_ID"], env["MCP_OWNED_CLIENT_SECRET"]) == (OWNED_ID, OWNED_SECRET)
    assert OWNED_SECRET not in connected_servers_path().read_text(encoding="utf-8")
    assert OWNED_SECRET not in sign_in_path("owned").read_text(encoding="utf-8")
    # The next start, once the token ran out: renewed with the owner's client, and no one is asked to sign in again.
    _expire_kept(sign_in_path("owned"))
    renewed_before: int = world.owned_provider.renewed
    hub: McpHub = await open_hub([kept], {})
    try:
        assert hub.failures == ()
        assert await _called(hub, "owned", "whoami") == "the owner, through their own client"
    finally:
        await hub.close()
    assert world.owned_provider.renewed > renewed_before and world.owned_provider.authorized == 1
    async with _client(world) as client:
        removed: httpx.Response = await client.delete("/api/mcp/servers/owned")
        assert removed.status_code == 200, removed.text
    left: dict[str, str] = parse_env_file(env_file_path().read_text(encoding="utf-8"))
    assert "MCP_OWNED_CLIENT_ID" not in left and "MCP_OWNED_CLIENT_SECRET" not in left
    assert not sign_in_path("owned").exists()


async def test_only_githubs_connected_app_has_a_read_only_switch(world: _World) -> None:
    """Item 2113: the switch is GitHub's, added on the page; a server of the config is refused, one Dot has not, not
    found."""
    async with _client(world) as client:
        other: httpx.Response = await client.put("/api/mcp/servers/fixture/read-only", json={"on": True})
        assert other.status_code == 409, other.text
        none: httpx.Response = await client.put("/api/mcp/servers/nowhere/read-only", json={"on": True})
        assert none.status_code == 404, none.text


async def test_a_server_whose_sign_in_is_gone_is_left_out_with_where_to_sign_in(world: _World) -> None:
    (kept,) = read_connected(connected_servers_path()).servers
    world.provider.forget_everyone()
    hub: McpHub = await open_hub([kept], {})
    try:
        (failure,) = hub.failures
    finally:
        await hub.close()
    assert (failure.server, failure.error) == ("signed", SIGN_IN_AGAIN)
    assert world.provider.authorized == 1


async def test_remove_forgets_the_server_and_its_sign_in(world: _World) -> None:
    async with _client(world) as client:
        removed: httpx.Response = await client.delete("/api/mcp/servers/signed")
        assert removed.status_code == 200, removed.text
        assert "signed" not in [view["name"] for view in removed.json()["servers"]]
    assert "mcp__signed__whoami" not in world.runtime.registry.tools
    assert "signed" not in world.runtime.mcp.connected()
    assert read_connected(connected_servers_path()).servers == ()
    assert not sign_in_path("signed").exists()


async def test_a_server_that_signs_in_offers_all_its_tools_and_has_them_chosen_with_its_sign_in(
    world: _World,
) -> None:
    """Item 499: the try signs in and the server is ready with every tool it lists, however many (item 524); Choose
    tools lists them and connects the chosen with the sign-in the try gave, which is kept with them."""
    provider: _YesSayer = _YesSayer()
    listener: socket.socket = bind_listener("127.0.0.1", 0)
    base: str = f"http://127.0.0.1:{listener.getsockname()[1]}"
    served: _Served = await _serve(_many_signed_server(provider, base).streamable_http_app(), listener)
    try:
        async with _client(world) as client:
            added: httpx.Response = await client.post(
                "/api/mcp/servers",
                json={"service": None, "name": "many", "address": f"{base}/mcp", "origin": world.dot},
            )
            assert added.status_code == 200, added.text
            link: object = added.json()["link"]
            assert isinstance(link, str)
            async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as browser:
                assert (await browser.get(link)).status_code == 200
            ready: dict[str, object] = await _ready(client, "many")
            assert (ready["state"], ready["picks_tools"], ready["signs_in"]) == ("ready", True, True)
            assert len(ready["tools"]) == _MANY_TOOLS  # type: ignore[arg-type]
            offered: httpx.Response = await client.get("/api/mcp/servers/many/offered")
            assert offered.status_code == 200, offered.text
            assert (len(offered.json()["tools"]), offered.json()["allow"]) == (_MANY_TOOLS, [])
            chosen: httpx.Response = await client.put("/api/mcp/servers/many/allow", json={"tools": ["tool_01"]})
            assert chosen.status_code == 200, chosen.text
            assert (chosen.json()["state"], chosen.json()["tools"]) == ("ready", ["tool_01"])
            assert await _called(world.runtime.mcp, "many", "tool_01") == "tool 01 ran"
            (kept,) = read_connected(connected_servers_path()).servers
            assert (kept.name, kept.oauth, kept.allow) == ("many", True, ["tool_01"])
            assert provider.authorized == 1
            removed: httpx.Response = await client.delete("/api/mcp/servers/many")
            assert removed.status_code == 200, removed.text
    finally:
        await _stop(served)


async def test_a_server_open_to_all_is_added_without_a_sign_in(world: _World) -> None:
    async with _client(world) as client:
        added: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={"service": None, "name": "open", "address": f"{world.open}/mcp", "origin": world.dot},
        )
        assert added.status_code == 200, added.text
        view: dict[str, object] = added.json()
        if view["state"] == "trying":
            view = await _ready(client, "open")
        assert (view["state"], view["tools"], view["signs_in"]) == ("ready", ["ping"], False)
        assert await _called(world.runtime.mcp, "open", "ping") == "pong"
        assert not sign_in_path("open").exists()
        listed: httpx.Response = await client.get("/api/mcp/servers")
        services: dict[str, bool] = {service["id"]: service["added"] for service in listed.json()["services"]}
        assert services["notion"] is False and "deepwiki" in services


async def test_a_sign_in_the_owner_says_no_to_says_nothing_was_saved_and_the_server_is_left_out(
    world: _World,
) -> None:
    async with _client(world) as client:
        added: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={"service": None, "name": "refused", "address": f"{world.signed}/mcp", "origin": world.dot},
        )
        assert added.status_code == 200, added.text
        link: object = added.json()["link"]
        assert isinstance(link, str)
        # The owner's browser comes back with the authorization server's no in place of its code.
        state: str = parse_qs(urlsplit(link).query)["state"][0]
        async with httpx.AsyncClient(base_url=world.dot, timeout=30.0) as browser:
            came: httpx.Response = await browser.get(
                "/oauth/callback",
                params={"state": state, "error": "server_error", "error_description": "It could not ask you."},
            )
        assert came.status_code == 200, came.text
        assert "Not signed in to refused</h1>" in came.text and "nothing was saved" in came.text
        assert "server_error: It could not ask you." in came.text
        # The server is named by its host, not by the whole address.
        assert urlsplit(world.signed).netloc in came.text and f"{world.signed}/mcp" not in came.text
        left: dict[str, object] = await _ready(client, "refused")
        assert left["state"] == "left_out" and left["tools"] == []
        removed: httpx.Response = await client.delete("/api/mcp/servers/refused")
        assert removed.status_code == 200, removed.text


async def test_a_bad_name_an_unknown_page_and_a_stray_callback_are_refused(world: _World) -> None:
    async with _client(world) as client:
        bad: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={"service": None, "name": "Not A Name", "address": f"{world.open}/mcp", "origin": world.dot},
        )
        assert bad.status_code == 422, bad.text
        assert "lowercase letters" in bad.text
        elsewhere: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={"service": "notion", "name": None, "address": None, "origin": "https://evil.example"},
        )
        assert elsewhere.status_code == 422, elsewhere.text
    async with httpx.AsyncClient(base_url=world.dot, timeout=30.0) as browser:
        stray: httpx.Response = await browser.get("/oauth/callback", params={"state": "made-up", "code": "x"})
    assert stray.status_code == 400
    assert "This sign-in has ended" in stray.text


async def test_a_service_s_secrets_go_into_dot_s_env_file_and_its_server_refers_to_them(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 408: a service of the catalogue that takes a key is added with the key, which Dot keeps in its .env under
    ``MCP_<SERVICE>_<NAME>``; the server's env refers to it by that name, so no record holds the value and the answer
    carries none; a key missing is refused by name. The command here answers nothing, so the server is left out."""
    keyed: McpService = McpService(
        id="keyed",
        name="Keyed",
        does="A service that takes a key.",
        command="/usr/bin/false",
        env={"KEYED_TOKEN": "${KEYED_TOKEN}"},
        secrets=(ServiceSecret(name="KEYED_TOKEN", label="Token", help="https://example.com/keys"),),
    )
    monkeypatch.setattr(routes_mcp, "MCP_SERVICES", (*MCP_SERVICES, keyed))
    body: dict[str, object] = {"service": "keyed", "name": None, "address": None, "origin": world.dot}
    async with _client(world) as client:
        listed: httpx.Response = await client.get("/api/mcp/servers")
        service: dict[str, object] = next(one for one in listed.json()["services"] if one["id"] == "keyed")
        assert (service["kind"], service["command"]) == ("local", "/usr/bin/false")
        assert [secret["name"] for secret in service["secrets"]] == ["KEYED_TOKEN"]  # type: ignore[index]
        refused: httpx.Response = await client.post("/api/mcp/servers", json={**body, "secrets": {}})
        assert refused.status_code == 422 and "KEYED_TOKEN" in refused.text, refused.text
        added: httpx.Response = await client.post(
            "/api/mcp/servers", json={**body, "secrets": {"KEYED_TOKEN": "s3cret-value"}}
        )
        assert added.status_code == 200, added.text
        assert "s3cret-value" not in added.text
        assert (added.json()["address"], added.json()["origin"]) == ("/usr/bin/false", "connected")
    assert parse_env_file(env_file_path().read_text(encoding="utf-8"))["MCP_KEYED_KEYED_TOKEN"] == "s3cret-value"
    assert all(server.name != "keyed" for server in read_connected(connected_servers_path()).servers)


async def _phone_key(client: httpx.AsyncClient) -> str:
    code: str = (await client.post("/api/phone/pairing")).json()["code"]
    paired: httpx.Response = await client.post(
        "/api/phone/pair", json={"code": code}, headers={"Host": TAILNET_NAME, "Origin": PHONE_ORIGIN}
    )
    assert paired.status_code == 200, paired.text
    return str(paired.json()["token"])


async def _played_whoami(world: _World, tool: str) -> str:
    """What ``tool`` answered in a run the scripted model plays on ``world``'s daemon as it runs: it calls the tool and
    finishes."""
    calls: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments={}),))
    done: ScriptedTurn = ScriptedTurn(
        text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Signed in.", "success": True}),)
    )
    await world.runtime.router.register(_SCRIPTED_PROVIDER, ScriptedProvider(_SCRIPTED_PROVIDER, [calls, done]))
    run: RunRecord = await world.manager.start(
        "Say who I am signed in as.",
        "task",
        SCRIPTED_MODEL,
        None,
        EVAL_SOURCE,
        None,
        None,
        "standard",
        None,
        # An MCP tool that says nothing of what it does is asked about in the other modes (the policy's preset).
        "yolo",
        False,
        (),
    )
    async with asyncio.timeout(READY_WITHIN_S):
        record: RunRecord = await world.manager.wait(run.id)
    assert record.status == "done", record.result
    events: list[EventRecord] = await world.runtime.store.list_events(run.id, 0, 1_000)
    return json.dumps([event.data for event in events if event.kind == "tool_result"])


async def test_a_phone_adds_a_service_of_the_list_signs_in_on_its_own_and_is_sent_back_to_the_app(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2459: a phone adds a service of the list that signs in with Dot's own client, and nothing else. Its sign-in
    comes back to the daemon at the tailnet address the phone reaches it at, which trades the code and keeps the
    tokens, and sends the phone's sign-in sheet on to Dot Next's own address with the server and how it came out, no
    code and no token. A service whose sign-in comes back to the Mac alone, a secret a service does not name and a
    server by its address are still refused to a phone."""
    phoned: McpService = McpService(
        id="phoned", name="Phoned", does="A service a phone adds.", url=f"{world.signed}/mcp", signs_in=True
    )
    mac_alone: McpService = phoned.model_copy(update={"id": "mac-alone", "mac_callback_only": True})
    money: McpService = phoned.model_copy(update={"id": "money", "moves_money": True})
    keyed: McpService = McpService(
        id="keyed-remote",
        name="Keyed",
        does="A service that takes a key.",
        url=f"{world.open}/mcp",
        headers={"Authorization": "Bearer ${KEYED_TOKEN}"},
        secrets=(ServiceSecret(name="KEYED_TOKEN", label="Token", help=None),),
    )
    monkeypatch.setattr(routes_mcp, "MCP_SERVICES", (*MCP_SERVICES, phoned, mac_alone, keyed, money))
    async with _client(world) as client:
        phone: dict[str, str] = {"Authorization": f"Bearer {await _phone_key(client)}"}
        services: list[dict[str, object]] = (await client.get("/api/mcp/servers", headers=phone)).json()["services"]
        flags: dict[object, object] = {one["id"]: one["phone"] for one in services}
        assert (flags["phoned"], flags["mac-alone"], flags["keyed-remote"], flags["linear"], flags["money"]) == (
            True,
            False,
            False,
            True,
            False,
        )
        # What a phone may add (item 4010) takes in the service that asks for a key.
        adds: dict[object, object] = {one["id"]: one["phone_add"] for one in services}
        assert (adds["phoned"], adds["mac-alone"], adds["keyed-remote"], adds["money"]) == (True, False, True, False)
        why: dict[object, object] = {one["id"]: one["mac_only"] for one in services}
        assert (why["phoned"], why["mac-alone"], why["money"]) == (None, "signs_in_on_mac", "moves_money")
        # The payment services of the list are added on the Mac alone (Plaid left the catalogue in item 3417).
        assert not any(flags[name] for name in ("stripe", "paypal", "mercury", "ramp"))
        assert "plaid" not in flags
        refused: list[dict[str, object]] = [
            {"service": "mac-alone", "name": None, "address": None},
            {"service": "keyed-remote", "name": None, "address": None, "secrets": {"OTHER": "k"}},
            {"service": None, "name": "mine", "address": f"{world.open}/mcp"},
            {"service": "phoned", "name": "renamed", "address": None},
            {"service": "money", "name": None, "address": None},
        ]
        for body in refused:
            answer: httpx.Response = await client.post(
                "/api/mcp/servers", json={**body, "origin": PHONE_ORIGIN, "back": "app"}, headers=phone
            )
            assert answer.status_code == 403 and "a phone cannot" in answer.json()["message"], (body, answer.text)
        # A server the owner added on the Mac under a service's name is never replaced from a phone.
        on_mac: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={"service": None, "name": "linear", "address": f"{world.open}/mcp", "origin": world.dot},
        )
        assert on_mac.status_code == 200, on_mac.text
        replaced: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={"service": "linear", "name": None, "address": None, "origin": PHONE_ORIGIN, "back": "app"},
            headers=phone,
        )
        assert replaced.status_code == 403 and "a phone cannot" in replaced.json()["message"], replaced.text
        assert (await client.delete("/api/mcp/servers/linear")).status_code == 200
        added: httpx.Response = await client.post(
            "/api/mcp/servers",
            json={"service": "phoned", "name": None, "address": None, "origin": PHONE_ORIGIN, "back": "app"},
            headers=phone,
        )
        assert added.status_code == 200, added.text
        assert (added.json()["state"], added.json()["origin"]) == ("signing_in", "connected")
        link: str = added.json()["link"]
        assert parse_qs(urlsplit(link).query)["redirect_uri"] == [f"{PHONE_ORIGIN}/oauth/callback"]
        # The phone's sign-in sheet: the authorization server says yes and sends it to the tailnet address, which the
        # proxy hands to the daemon.
        async with httpx.AsyncClient(timeout=30.0) as sheet:
            said_yes: httpx.Response = await sheet.get(link)
        assert said_yes.status_code == 302, said_yes.text
        callback = urlsplit(said_yes.headers["location"])
        assert f"{callback.scheme}://{callback.netloc}" == PHONE_ORIGIN
        async with httpx.AsyncClient(base_url=world.dot, timeout=30.0) as sheet:
            back: httpx.Response = await sheet.get(f"{callback.path}?{callback.query}", headers={"Host": TAILNET_NAME})
        assert back.status_code == 303, back.text
        assert back.headers["location"] == "dotnext://connect-apps/signed-in?server=phoned&outcome=back"
        ready: dict[str, object] = await _ready(client, "phoned")
        assert (ready["state"], ready["tools"], ready["signs_in"]) == ("ready", ["whoami"], True)
        assert "mcp__phoned__whoami" in world.runtime.registry.tools
        # The next run of the daemon that never restarted calls the new tool and is answered by the server.
        assert "the owner, signed in" in await _played_whoami(world, "mcp__phoned__whoami")
        # The tokens are the daemon's, kept as a sign-in from the Mac is.
        stored = read_sign_in(sign_in_path("phoned"))
        assert stored is not None and stored.tokens is not None
        assert stored.redirect_uri == f"{PHONE_ORIGIN}/oauth/callback"
        removed: httpx.Response = await client.delete("/api/mcp/servers/phoned", headers=phone)
        assert removed.status_code == 200, removed.text


async def test_a_phone_adds_a_service_that_takes_the_owners_client_at_the_address_it_was_shown(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4010: the list says to a phone which address to register for a sign-in it starts, and the sign-in then
    comes back to that one; what a sign-in on Google's page would need of the client goes with its link (item 4135).
    The client's id and secret typed on the phone are kept as the Mac's are, not asked for again once Dot holds them,
    and go with the server."""
    own: McpService = McpService(
        id="own-phone",
        name="Own",
        does="A service that takes a client of the owner's.",
        url=f"{world.owned}/mcp",
        signs_in=True,
        secrets=(
            ServiceSecret(name="CLIENT_ID", label="OAuth client ID", help=None),
            ServiceSecret(name="CLIENT_SECRET", label="OAuth client secret", help=None),
        ),
        owner_client=McpOwnerClient(
            client_id="${CLIENT_ID}",
            client_secret="${CLIENT_SECRET}",
            scopes=[SCOPE],
            authorize_params={},
            issuer=None,
        ),
        setup="Make a client.",
        steps=(SetupStep(text="Make a client.", redirect=True),),
    )
    monkeypatch.setattr(routes_mcp, "MCP_SERVICES", (*MCP_SERVICES, own))

    async def refused(_link: str, redirect_uri: str, _client: httpx.AsyncClient) -> McpGoogleReturn:
        return McpGoogleReturn(address=redirect_uri, clients_page="https://clients.example.test", refused=True)

    # The server here stands in for Google, whose own address is never asked from a test.
    monkeypatch.setattr(signin, "google_return", refused)
    world.owned_provider.clients["phone-client"] = OAuthClientInformationFull(
        client_id="phone-client",
        client_secret=OWNED_SECRET,
        token_endpoint_auth_method="client_secret_basic",
        redirect_uris=[AnyUrl(f"{PHONE_ORIGIN}/oauth/callback")],
        grant_types=["authorization_code", "refresh_token"],
        scope=SCOPE,
    )
    async with _client(world) as client:
        phone: dict[str, str] = {"Authorization": f"Bearer {await _phone_key(client)}"}

        async def listed(query: dict[str, str]) -> dict[str, object]:
            answer: httpx.Response = await client.get("/api/mcp/servers", params=query, headers=phone)
            assert answer.status_code == 200, answer.text
            return next(one for one in answer.json()["services"] if one["id"] == "own-phone")

        assert (await listed({}))["redirect"] is None
        assert (await listed({"origin": "https://else.example"}))["redirect"] is None
        shown: dict[str, object] = await listed({"origin": PHONE_ORIGIN})
        assert (shown["phone_add"], shown["redirect"]) == (True, f"{PHONE_ORIGIN}/oauth/callback")
        assert shown["steps"] == [{"text": "Make a client.", "link": None, "redirect": True}]
        given: dict[str, str] = {"CLIENT_ID": "phone-client", "CLIENT_SECRET": OWNED_SECRET}
        body: dict[str, object] = {"service": "own-phone", "origin": PHONE_ORIGIN, "back": "app"}
        for secrets_given in (given, {}):
            added: httpx.Response = await client.post(
                "/api/mcp/servers", json={**body, "secrets": secrets_given}, headers=phone
            )
            assert added.status_code == 200, added.text
            assert OWNED_SECRET not in added.text
            assert added.json()["google_return"] == {
                "address": shown["redirect"],
                "clients_page": "https://clients.example.test",
                "refused": True,
            }
            link: str = added.json()["link"]
            assert parse_qs(urlsplit(link).query)["redirect_uri"] == [shown["redirect"]]
            async with httpx.AsyncClient(timeout=30.0) as sheet:
                said_yes: httpx.Response = await sheet.get(link)
            callback = urlsplit(said_yes.headers["location"])
            async with httpx.AsyncClient(base_url=world.dot, timeout=30.0) as sheet:
                back: httpx.Response = await sheet.get(
                    f"{callback.path}?{callback.query}", headers={"Host": TAILNET_NAME}
                )
            assert back.headers["location"] == "dotnext://connect-apps/signed-in?server=own-phone&outcome=back"
            assert (await _ready(client, "own-phone"))["state"] == "ready"
        assert [one["set"] for one in (await listed({}))["secrets"]] == [True, True]
        assert (await client.delete("/api/mcp/servers/own-phone", headers=phone)).status_code == 200
    env: dict[str, str] = parse_env_file(env_file_path().read_text(encoding="utf-8"))
    assert not [name for name in env if name.startswith("MCP_OWN_PHONE_")]


_GOOGLE_ID: str = "one-google-client"
_GOOGLE_SECRET: str = "one-google-client-secret"


def _google_stand_ins(world: _World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list's Gmail and Google Drive, reached at two servers of this process that register no client of ours, and
    one client the owner registered with both."""
    at: dict[str, str] = {"gmail": f"{world.owned}/mcp", "google-drive": f"{world.signed}/mcp"}
    client: McpOwnerClient = McpOwnerClient(
        client_id="${CLIENT_ID}",
        client_secret="${CLIENT_SECRET}",
        scopes=[SCOPE],
        authorize_params={},
        issuer=None,
    )
    services: tuple[McpService, ...] = tuple(
        one.model_copy(update={"url": at[one.id], "owner_client": client}) if one.id in at else one
        for one in MCP_SERVICES
    )
    monkeypatch.setattr(routes_mcp, "MCP_SERVICES", services)
    monkeypatch.setattr(google_client, "MCP_SERVICES", services)
    for provider in (world.owned_provider, world.provider):
        provider.clients[_GOOGLE_ID] = OAuthClientInformationFull(
            client_id=_GOOGLE_ID,
            client_secret=_GOOGLE_SECRET,
            token_endpoint_auth_method="client_secret_basic",
            redirect_uris=[AnyUrl(f"{PHONE_ORIGIN}/oauth/callback")],
            grant_types=["authorization_code", "refresh_token"],
            scope=SCOPE,
        )


async def _phone_adds(client: httpx.AsyncClient, phone: dict[str, str], service: str, typed: dict[str, str]) -> str:
    """A phone's add of ``service``; the sign-in page it answers with."""
    added: httpx.Response = await client.post(
        "/api/mcp/servers",
        json={"service": service, "origin": PHONE_ORIGIN, "back": "app", "secrets": typed},
        headers=phone,
    )
    assert added.status_code == 200, added.text
    link: object = added.json()["link"]
    assert isinstance(link, str), added.text
    return link


async def _says_yes(world: _World, link: str) -> None:
    async with httpx.AsyncClient(timeout=30.0) as sheet:
        said_yes: httpx.Response = await sheet.get(link)
    callback = urlsplit(said_yes.headers["location"])
    async with httpx.AsyncClient(base_url=world.dot, timeout=30.0) as sheet:
        await sheet.get(f"{callback.path}?{callback.query}", headers={"Host": TAILNET_NAME})


def _shared() -> tuple[str | None, str | None]:
    env: dict[str, str] = parse_env_file(env_file_path().read_text(encoding="utf-8"))
    return env.get(GOOGLE_CLIENT_NAMES[0]), env.get(GOOGLE_CLIENT_NAMES[1])


async def test_one_google_client_serves_gmail_and_drive_and_stays_after_both_are_removed(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4041: a Mac that holds the client under Drive's names alone offers it to Gmail, which connects with nothing
    typed; removing both keeps it, and both connect again with nothing typed."""
    _google_stand_ins(world, monkeypatch)
    old: tuple[str, str] = client_names("google-drive")
    for name, value in zip(old, (_GOOGLE_ID, _GOOGLE_SECRET), strict=True):
        write_env_value(env_file_path(), name, value)
    drive: McpOwnerClient = McpOwnerClient(
        client_id="${" + old[0] + "}",
        client_secret="${" + old[1] + "}",
        scopes=[SCOPE],
        authorize_params={},
        issuer=None,
    )
    keep_connected(
        connected_servers_path(),
        McpServerConfig(
            name="google-drive", url=f"{world.signed}/mcp", transport="http", oauth=True, owner_client=drive
        ),
    )
    share_google_client(connected_servers_path(), env_file_path(), ())
    async with _client(world) as client:
        phone: dict[str, str] = {"Authorization": f"Bearer {await _phone_key(client)}"}
        await _says_yes(world, await _phone_adds(client, phone, "gmail", {}))
        assert (await _ready(client, "gmail"))["state"] == "ready"
        for name in ("gmail", "google-drive"):
            assert (await client.delete(f"/api/mcp/servers/{name}", headers=phone)).status_code == 200
        assert _shared() == (_GOOGLE_ID, _GOOGLE_SECRET)
        for name in ("google-drive", "gmail"):
            await _says_yes(world, await _phone_adds(client, phone, name, {}))
            assert (await _ready(client, name))["state"] == "ready"
        for name in ("gmail", "google-drive"):
            assert (await client.delete(f"/api/mcp/servers/{name}")).status_code == 200
    assert _shared() == (_GOOGLE_ID, _GOOGLE_SECRET)
    for name in GOOGLE_CLIENT_NAMES:
        remove_env_value(env_file_path(), name)


async def test_two_wrong_google_clients_tried_at_once_leave_the_one_that_worked(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4041: a client typed for one Google app never takes the place of the shared one unless it works, also when
    another typed for a second app is still waiting for its sign-in."""
    _google_stand_ins(world, monkeypatch)
    for name, value in zip(GOOGLE_CLIENT_NAMES, (_GOOGLE_ID, _GOOGLE_SECRET), strict=True):
        write_env_value(env_file_path(), name, value)
    async with _client(world) as client:
        phone: dict[str, str] = {"Authorization": f"Bearer {await _phone_key(client)}"}
        first: str = await _phone_adds(
            client, phone, "gmail", {"CLIENT_ID": _GOOGLE_ID, "CLIENT_SECRET": "wrong-secret-one"}
        )
        second: str = await _phone_adds(
            client, phone, "google-drive", {"CLIENT_ID": _GOOGLE_ID, "CLIENT_SECRET": "wrong-secret-two"}
        )
        await _says_yes(world, second)
        assert (await _ready(client, "google-drive"))["state"] == "left_out"
        assert _shared() == (_GOOGLE_ID, _GOOGLE_SECRET)
        await _says_yes(world, first)
        assert (await _ready(client, "gmail"))["state"] == "left_out"
        assert _shared() == (_GOOGLE_ID, _GOOGLE_SECRET)
        for name in ("gmail", "google-drive"):
            assert (await client.delete(f"/api/mcp/servers/{name}")).status_code == 200
    for name in GOOGLE_CLIENT_NAMES:
        remove_env_value(env_file_path(), name)


async def test_a_google_client_that_connected_one_app_stays_when_the_other_apps_try_is_declined(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4041: a client typed for Gmail, still waiting for its sign-in, connects Drive with nothing typed; Gmail's
    try, declined after that, does not bring the client from before back."""
    _google_stand_ins(world, monkeypatch)
    for name in GOOGLE_CLIENT_NAMES:
        write_env_value(env_file_path(), name, "the-client-from-before")
    async with _client(world) as client:
        phone: dict[str, str] = {"Authorization": f"Bearer {await _phone_key(client)}"}
        waiting: str = await _phone_adds(
            client, phone, "gmail", {"CLIENT_ID": _GOOGLE_ID, "CLIENT_SECRET": _GOOGLE_SECRET}
        )
        await _says_yes(world, await _phone_adds(client, phone, "google-drive", {}))
        assert (await _ready(client, "google-drive"))["state"] == "ready"
        async with httpx.AsyncClient(timeout=30.0) as sheet:
            callback = urlsplit((await sheet.get(waiting)).headers["location"])
        state: str = parse_qs(callback.query)["state"][0]
        async with httpx.AsyncClient(base_url=world.dot, timeout=30.0) as sheet:
            await sheet.get(
                callback.path, params={"error": "access_denied", "state": state}, headers={"Host": TAILNET_NAME}
            )
        assert (await _ready(client, "gmail"))["state"] == "left_out"
        assert _shared() == (_GOOGLE_ID, _GOOGLE_SECRET)
        for name in ("gmail", "google-drive"):
            assert (await client.delete(f"/api/mcp/servers/{name}")).status_code == 200
    for name in GOOGLE_CLIENT_NAMES:
        remove_env_value(env_file_path(), name)
