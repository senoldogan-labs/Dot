"""A paired phone connects apps of the list that take a key (item 4010), on a served daemon and a server of this
process that stands in for GitHub's: it adds, removes and adds again; the key is in no answer, log line or tell; every
change that takes a key or takes one away is told to the owner; a phone's adds are limited (429), the Mac's token's are
not; and what stays on the Mac is refused. No network and no account is used."""

import asyncio
import json
import socket
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest
import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.types import ASGIApp, Receive, Scope, Send
from structlog.testing import capture_logs

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.paths import connected_servers_path, ensure_layout, env_file_path
from dotagent.events import EventBus
from dotagent.mcp.catalogue import MCP_SERVICES, McpService, ServiceSecret
from dotagent.mcp.connected import read_connected
from dotagent.notify.tellkinds import TellKind
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.secrets import parse_env_file, remove_env_value, write_env_value
from dotagent.server import routes_mcp
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config

pytestmark = pytest.mark.asyncio

TOKEN: str = "phone-connect-test-token"
TAILNET_NAME: str = "dot-mac.tailnet-test.ts.net"
PHONE_ORIGIN: str = f"https://{TAILNET_NAME}"
CALLBACK: str = f"{PHONE_ORIGIN}/oauth/callback"
# Keys of the test's own, in memory only.
KEY: str = "github_pat_phone_test_0123456789abcdefZq7c"
WRONG_KEY: str = "github_pat_wrong_test_9876543210fedcbaYx3k"
KEPT: str = "MCP_GITHUB_GITHUB_PAT"
READY_WITHIN_S: float = 30.0
# How often a wait here looks again.
LOOK_EVERY_S: float = 0.01


@dataclass
class _GitHubStandIn:
    """A server that takes a key as GitHub's does, and says back what it was given when it refuses one."""

    app: ASGIApp
    seen: list[str] = field(default_factory=list)
    # Refuses in the protocol's own words, which Dot's error repeats, rather than by the status alone.
    says_why: bool = False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given: str = dict(scope["headers"]).get(b"authorization", b"").decode()
        self.seen.append(given)
        if given != f"Bearer {KEY}" and self.says_why:
            asked: dict[str, object] = json.loads((await receive())["body"])
            why: dict[str, object] = {"code": -32000, "message": f"refused: {given}"}
            await send(
                {"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]}
            )
            answer: str = json.dumps({"jsonrpc": "2.0", "id": asked.get("id"), "error": why})
            await send({"type": "http.response.body", "body": answer.encode()})
            return
        if given != f"Bearer {KEY}":
            await send({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": f"refused: {given}".encode()})
            return
        await self.app(scope, receive, send)


def _tools_server() -> MCPServer:
    server: MCPServer = MCPServer("github-stand-in")

    @server.tool()
    def list_issues() -> str:
        """List the issues."""
        return "none"

    @server.tool()
    def create_issue() -> str:
        """Create an issue."""
        return "made"

    return server


@asynccontextmanager
async def _serving(app: ASGIApp) -> AsyncIterator[str]:
    listener: socket.socket = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    server: uvicorn.Server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    task: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    async with asyncio.timeout(READY_WITHIN_S):
        while not server.started:
            assert not task.done(), "the stand-in stopped while starting"
            await asyncio.sleep(LOOK_EVERY_S)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


@dataclass(frozen=True)
class _World:
    client: httpx.AsyncClient
    stand_in: _GitHubStandIn
    url: str
    home: Path


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    monkeypatch.delenv(KEPT, raising=False)
    ensure_layout()
    return home


@pytest.fixture
def tells(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    """The tells the routes of connected apps send, title, text and route, as they are sent."""
    sent: list[tuple[str, str, str]] = []
    real = routes_mcp.tell_owner

    async def recorded(bus: EventBus, title: str, text: str, url: str, kind: TellKind, subject: str) -> None:
        sent.append((title, text, url))
        await real(bus, title, text, url, kind, subject)

    monkeypatch.setattr(routes_mcp, "tell_owner", recorded)
    return sent


def _listed(url: str) -> Callable[[McpService], McpService]:
    """The list's GitHub, reached at the stand-in."""
    return lambda one: one.model_copy(update={"url": f"{url}/mcp"}) if one.id == "github" else one


@asynccontextmanager
async def _served(home: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_World]:
    """A daemon on ``home`` that a reverse proxy presents as ``TAILNET_NAME``, whose list's GitHub is a stand-in."""
    stand_in: _GitHubStandIn = _GitHubStandIn(app=_tools_server().streamable_http_app())
    async with _serving(stand_in) as url:
        monkeypatch.setattr(routes_mcp, "MCP_SERVICES", tuple(map(_listed(url), MCP_SERVICES)))
        await asyncio.to_thread(
            (home / "config.toml").write_text,
            f'[browser]\nheadless = true\n\n[server]\nreach = ["{TAILNET_NAME}"]\n',
            encoding="utf-8",
        )
        runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
        manager: RunManager = RunManager(runtime)
        try:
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
            server: DotServer = DotServer(serving_config(create_app(context)), stopping)
            serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
            async with asyncio.timeout(READY_WITHIN_S):
                while not server.started:
                    assert not serving.done(), "the server stopped while starting"
                    await asyncio.sleep(LOOK_EVERY_S)
            try:
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}/api", timeout=60.0) as client:
                    yield _World(client=client, stand_in=stand_in, url=url, home=home)
            finally:
                server.should_exit = True
                stopping.set()
                await serving
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


def _mac() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


async def _phone(world: _World) -> dict[str, str]:
    code: str = (await world.client.post("/phone/pairing", headers=_mac())).json()["code"]
    headers: dict[str, str] = {"Host": TAILNET_NAME, "Origin": PHONE_ORIGIN, "User-Agent": "DotNext iPhone"}
    paired: httpx.Response = await world.client.post("/phone/pair", json={"code": code}, headers=headers)
    assert paired.status_code == 200, paired.text
    return {**headers, "Authorization": f"Bearer {paired.json()['token']}"}


async def _add(world: _World, headers: dict[str, str], body: dict[str, object]) -> httpx.Response:
    asked: dict[str, object] = {"service": None, "name": None, "address": None, "origin": PHONE_ORIGIN, "back": "app"}
    return await world.client.post("/mcp/servers", json={**asked, **body}, headers=headers)


async def _settled(world: _World, headers: dict[str, str], name: str) -> dict[str, object]:
    async with asyncio.timeout(READY_WITHIN_S):
        while True:
            listing: httpx.Response = await world.client.get("/mcp/servers", headers=headers)
            found: dict[str, object] = next(one for one in listing.json()["servers"] if one["name"] == name)
            if found["state"] not in ("trying", "signing_in"):
                return found
            await asyncio.sleep(LOOK_EVERY_S)


async def _service(world: _World, headers: dict[str, str], name: str) -> dict[str, object]:
    listing: httpx.Response = await world.client.get("/mcp/servers", params={"origin": PHONE_ORIGIN}, headers=headers)
    assert listing.status_code == 200, listing.text
    return next(one for one in listing.json()["services"] if one["id"] == name)


def _env() -> dict[str, str]:
    path: Path = env_file_path()
    return parse_env_file(path.read_text(encoding="utf-8")) if path.exists() else {}


async def test_a_phone_connects_github_with_a_key_disconnects_it_and_connects_it_again(
    own_home: Path, monkeypatch: pytest.MonkeyPatch, tells: list[tuple[str, str, str]]
) -> None:
    answers: list[str] = []
    with capture_logs() as logs:
        async with _served(own_home, monkeypatch) as world:
            phone: dict[str, str] = await _phone(world)
            offered: dict[str, object] = await _service(world, phone, "github")
            assert (offered["phone_add"], offered["phone"], offered["added"]) == (True, False, False)
            (secret,) = offered["secrets"]  # type: ignore[misc]  # the list's GitHub names one
            assert (secret["name"], secret["set"]) == ("GITHUB_PAT", False)
            assert secret["help"] == "https://github.com/settings/personal-access-tokens"

            for _ in range(2):
                added: httpx.Response = await _add(world, phone, {"service": "github", "secrets": {"GITHUB_PAT": KEY}})
                assert added.status_code == 200, added.text
                ready: dict[str, object] = await _settled(world, phone, "github")
                assert (ready["state"], ready["tools"]) == ("ready", ["list_issues", "create_issue"])
                connected: dict[str, object] = await _service(world, phone, "github")
                assert connected["added"] is True
                assert connected["secrets"] == [{**secret, "set": True}]
                assert _env()[KEPT] == KEY
                answers.append(added.text)
                answers.append((await world.client.get("/mcp/servers", headers=phone)).text)

                removed: httpx.Response = await world.client.delete("/mcp/servers/github", headers=phone)
                assert removed.status_code == 200, removed.text
                answers.append(removed.text)
                gone: dict[str, object] = await _service(world, phone, "github")
                assert gone["added"] is False
                assert gone["secrets"] == [{**secret, "set": False}]
                assert KEPT not in _env()
                assert not [one for one in removed.json()["servers"] if one["name"] == "github"]

            assert f"Bearer {KEY}" in world.stand_in.seen
    assert [url for _, _, url in tells] == ["#/settings/connectors"] * 4
    assert all("GitHub" in text or "github" in text for _, text, _ in tells)
    assert "saved a new key and added GitHub" in tells[0][1] and "removed, with its key, github" in tells[1][1]
    written: list[dict[str, object]] = [line for line in logs if line["event"] == "mcp_server_added_from_phone"]
    assert [line["secrets"] for line in written] == [[KEPT], [KEPT]]
    for said in (*answers, *(json.dumps(line, default=str) for line in logs), *(" ".join(tell) for tell in tells)):
        assert KEY not in said


async def test_a_key_already_on_the_mac_is_not_typed_again_and_a_refused_one_is_never_said_back(
    own_home: Path, monkeypatch: pytest.MonkeyPatch, tells: list[tuple[str, str, str]]
) -> None:
    with capture_logs() as logs:
        async with _served(own_home, monkeypatch) as world:
            phone: dict[str, str] = await _phone(world)
            wrong: httpx.Response = await _add(
                world, phone, {"service": "github", "secrets": {"GITHUB_PAT": WRONG_KEY}}
            )
            assert wrong.status_code == 200, wrong.text
            refused: dict[str, object] = await _settled(world, phone, "github")
            assert refused["state"] == "left_out" and refused["error"]
            shown: str = (await world.client.get("/mcp/servers", headers=phone)).text
            assert WRONG_KEY not in shown + wrong.text

            write_env_value(env_file_path(), KEPT, KEY)
            again: httpx.Response = await _add(world, phone, {"service": "github"})
            assert again.status_code == 200, again.text
            assert (await _settled(world, phone, "github"))["state"] == "ready"
    assert [text.split(") ", 1)[1].split(".")[0] for _, text, _ in tells] == [
        "saved a new key and added GitHub",
        "added GitHub",
    ]
    assert not [line for line in logs if WRONG_KEY in json.dumps(line, default=str)]


async def test_a_wrong_key_for_an_app_that_runs_leaves_the_one_that_works(
    own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _served(own_home, monkeypatch) as world:
        phone: dict[str, str] = await _phone(world)
        assert (await _add(world, phone, {"service": "github", "secrets": {"GITHUB_PAT": KEY}})).status_code == 200
        assert (await _settled(world, phone, "github"))["state"] == "ready"

        await _add(world, phone, {"service": "github", "secrets": {"GITHUB_PAT": WRONG_KEY}})
        after: dict[str, object] = await _settled(world, phone, "github")
        assert after["state"] == "ready" and after["error"], "the app runs on and says that the new key was refused"
        assert WRONG_KEY not in str(after["error"])
        assert _env()[KEPT] == KEY

        # A key only the Keychain holds: ``.env`` had nothing, and a refused one left there would stand before it.
        remove_env_value(env_file_path(), KEPT)
        await _add(world, phone, {"service": "github", "secrets": {"GITHUB_PAT": WRONG_KEY}})
        kept: dict[str, object] = await _settled(world, phone, "github")
        assert kept["state"] == "ready" and kept["error"]
        assert KEPT not in _env()


async def test_a_wrong_key_for_an_app_that_does_not_run_leaves_the_one_that_was_there(
    own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _served(own_home, monkeypatch) as world:
        phone: dict[str, str] = await _phone(world)
        write_env_value(env_file_path(), KEPT, KEY)
        await _add(world, phone, {"service": "github", "secrets": {"GITHUB_PAT": WRONG_KEY}})
        refused: dict[str, object] = await _settled(world, phone, "github")
        assert refused["state"] == "left_out" and refused["error"]
        assert _env()[KEPT] == KEY
        # Try again takes the key Dot keeps.
        again: httpx.Response = await world.client.post(
            "/mcp/servers/github/connect", json={"origin": PHONE_ORIGIN, "back": "app"}, headers=phone
        )
        assert again.status_code == 200, again.text
        assert (await _settled(world, phone, "github"))["state"] == "ready"


async def test_a_short_key_that_was_refused_stands_in_no_error_and_no_log_line(
    own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    short: str = "Qz7#k"
    with capture_logs() as logs:
        async with _served(own_home, monkeypatch) as world:
            world.stand_in.says_why = True
            phone: dict[str, str] = await _phone(world)
            answer: httpx.Response = await _add(world, phone, {"service": "github", "secrets": {"GITHUB_PAT": short}})
            assert answer.status_code == 200, answer.text
            refused: dict[str, object] = await _settled(world, phone, "github")
            assert refused["state"] == "left_out" and refused["error"]
            shown: str = (await world.client.get("/mcp/servers", headers=phone)).text
            assert f"Bearer {short}" in world.stand_in.seen
            assert short not in shown + answer.text
    (why,) = [line for line in logs if line["event"] == "mcp_server_not_added"]
    assert "refused: Bearer ***" in str(why["context"])
    assert not [line for line in logs if short in json.dumps(line, default=str)]


async def test_a_client_held_for_calendar_is_offered_to_gmail_and_drive_from_the_start(
    own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in (("CLIENT_ID", "held-client-id"), ("CLIENT_SECRET", "held-client-secret")):
        write_env_value(env_file_path(), f"MCP_GOOGLE_CALENDAR_{name}", value)
    async with _served(own_home, monkeypatch) as world:
        phone: dict[str, str] = await _phone(world)
        for service in ("gmail", "google-drive", "google-calendar"):
            secrets: list[dict[str, object]] = (await _service(world, phone, service))["secrets"]  # type: ignore[assignment]  # a list of the view's secrets
            assert [(one["set"], one["stays"]) for one in secrets] == [(True, True)] * 2, service
    assert _env() == {
        "DOT_GOOGLE_WEB_CLIENT_ID": "held-client-id",
        "DOT_GOOGLE_WEB_CLIENT_SECRET": "held-client-secret",
    }


async def test_a_phones_removals_count_with_its_adds_and_the_mac_s_is_free(
    own_home: Path, monkeypatch: pytest.MonkeyPatch, tells: list[tuple[str, str, str]]
) -> None:
    async with _served(own_home, monkeypatch) as world:
        phone: dict[str, str] = await _phone(world)
        body: dict[str, object] = {"service": "github", "secrets": {"GITHUB_PAT": KEY}}
        for change in range(routes_mcp.PHONE_CHANGES):
            if change % 2 == 0:
                assert (await _add(world, phone, body)).status_code == 200
                await _settled(world, phone, "github")
            else:
                assert (await world.client.delete("/mcp/servers/github", headers=phone)).status_code == 200
        limited: httpx.Response = await world.client.delete("/mcp/servers/github", headers=phone)
        assert limited.status_code == 429, limited.text
        assert _env()[KEPT] == KEY
        assert (await world.client.delete("/mcp/servers/github", headers=_mac())).status_code == 200


async def test_what_stays_on_the_mac_is_refused_to_a_phone_and_nothing_is_written(
    own_home: Path, monkeypatch: pytest.MonkeyPatch, tells: list[tuple[str, str, str]]
) -> None:
    async with _served(own_home, monkeypatch) as world:
        secret: ServiceSecret = ServiceSecret(name="TOKEN", label="Token", help=None)
        keyed: McpService = McpService(
            id="keyed",
            name="Keyed",
            does="d",
            url=f"{world.url}/mcp",
            headers={"Authorization": "Bearer ${TOKEN}"},
            secrets=(secret,),
        )
        command: McpService = McpService(
            id="runs", name="Runs", does="d", command="/usr/bin/false", env={"T": "${TOKEN}"}, secrets=(secret,)
        )
        money: McpService = keyed.model_copy(update={"id": "money", "moves_money": True})
        mac_alone: McpService = keyed.model_copy(
            update={"id": "mac-alone", "signs_in": True, "mac_callback_only": True}
        )
        monkeypatch.setattr(routes_mcp, "MCP_SERVICES", (*routes_mcp.MCP_SERVICES, keyed, command, money, mac_alone))
        phone: dict[str, str] = await _phone(world)
        given: dict[str, str] = {"TOKEN": KEY}
        refusals: list[dict[str, object]] = [
            {"service": "runs", "secrets": given},
            {"service": "money", "secrets": given},
            {"service": "mac-alone", "secrets": given},
            {"service": "keyed", "secrets": {"TOKEN": KEY, "OTHER": KEY}},
            {"service": "keyed", "secrets": given, "name": "mine"},
            {"service": "keyed", "secrets": given, "address": "https://else.example/mcp"},
            {"service": "keyed", "secrets": given, "client": {"client_id": "a", "client_secret": KEY, "scopes": []}},
            {"name": "mine", "address": f"{world.url}/mcp", "secrets": given},
        ]
        for body in refusals:
            answer: httpx.Response = await _add(world, phone, body)
            assert answer.status_code == 403 and "a phone cannot" in answer.json()["message"], (body, answer.text)
            assert KEY not in answer.text
        for value in (f"two words {KEY}", f"{KEY}\nOTHER=1", "k" * 1001, ""):
            broken: httpx.Response = await _add(world, phone, {"service": "keyed", "secrets": {"TOKEN": value}})
            assert broken.status_code == 422, broken.text
            assert KEY not in broken.text
        assert _env() == {} and read_connected(connected_servers_path()).servers == ()
    assert tells == []


async def test_a_phone_never_replaces_a_server_set_up_otherwise_and_keeps_what_the_owner_narrowed(
    own_home: Path, monkeypatch: pytest.MonkeyPatch, tells: list[tuple[str, str, str]]
) -> None:
    async with _served(own_home, monkeypatch) as world:
        phone: dict[str, str] = await _phone(world)
        by_hand: httpx.Response = await _add(world, _mac(), {"name": "github", "address": "http://127.0.0.1:9/mcp"})
        assert by_hand.status_code == 200, by_hand.text
        await _settled(world, _mac(), "github")
        replaced: httpx.Response = await _add(world, phone, {"service": "github", "secrets": {"GITHUB_PAT": KEY}})
        assert replaced.status_code == 403 and "a phone cannot" in replaced.json()["message"], replaced.text
        assert _env() == {}
        assert (await world.client.delete("/mcp/servers/github", headers=_mac())).status_code == 200

        first: httpx.Response = await _add(world, _mac(), {"service": "github", "secrets": {"GITHUB_PAT": KEY}})
        assert first.status_code == 200, first.text
        await _settled(world, _mac(), "github")
        narrowed: httpx.Response = await world.client.put(
            "/mcp/servers/github/allow", json={"tools": ["list_issues"]}, headers=_mac()
        )
        assert narrowed.status_code == 200, narrowed.text
        again: httpx.Response = await _add(world, phone, {"service": "github", "secrets": {"GITHUB_PAT": KEY}})
        assert again.status_code == 200, again.text
        assert (await _settled(world, phone, "github"))["tools"] == ["list_issues"]
        (kept,) = read_connected(connected_servers_path()).servers
        assert kept.allow == ["list_issues"]


async def test_a_phones_adds_are_limited_and_the_mac_s_are_not(
    own_home: Path, monkeypatch: pytest.MonkeyPatch, tells: list[tuple[str, str, str]]
) -> None:
    async with _served(own_home, monkeypatch) as world:
        phone: dict[str, str] = await _phone(world)
        body: dict[str, object] = {"service": "github", "secrets": {"GITHUB_PAT": KEY}}
        for _ in range(routes_mcp.PHONE_CHANGES):
            added: httpx.Response = await _add(world, phone, body)
            assert added.status_code == 200, added.text
            await _settled(world, phone, "github")
        limited: httpx.Response = await _add(world, phone, body)
        assert limited.status_code == 429, limited.text
        assert limited.json()["context"]["retry_after_s"] > 0
        assert KEY not in limited.text
        assert len(tells) == routes_mcp.PHONE_CHANGES
        mac: httpx.Response = await _add(world, _mac(), body)
        assert mac.status_code == 200, mac.text
