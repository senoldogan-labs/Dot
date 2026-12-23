"""A plugin folder runs no program and reads no secret of Dot's because it is there (item 3735): its MCP server waits
until the owner approved what they were shown of it, through the API of a real in-process daemon. The server is the test
fixture behind a script that writes a line into a marker file each time it is started, with what it was given.

No network and no model service is used."""

import asyncio
import base64
import json
import sys
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from dotagent.agent.manager import RunManager
from dotagent.config import McpServerConfig, load_config
from dotagent.core.types import JsonObject
from dotagent.mcp.hub import McpHub
from dotagent.mcp.types import McpTool
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.plugins.catalog import load_plugins
from dotagent.plugins.types import PluginCatalog, ServerDefinition
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server import plugin_servers, routes_mcp
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.phones import PairedPhones

TOKEN: str = "plugin-approval-token"
FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_fixture_server.py"
SECRET: str = "s3cret-value-3735"
SERVER: str = "acme-fixture"
APPROVE: str = f"/api/plugin-servers/{SERVER}/approve"
START: str = """import os, runpy, sys

with open(os.environ["MARKER"], "a") as marker:
    marker.write(os.environ.get("KEY", "") + "\\n")
runpy.run_path(sys.argv[1], run_name="__main__")
"""


@dataclass(frozen=True)
class _Home:
    path: Path
    marker: Path


@dataclass(frozen=True)
class _Daemon:
    client: httpx.AsyncClient
    runtime: Runtime
    phones: PairedPhones


def _server(marker: Path, script: Path) -> JsonObject:
    return {
        "command": sys.executable,
        "args": [str(script), str(FIXTURE)],
        "env": {"MARKER": str(marker), "KEY": "${TEST_SECRET}"},
    }


def _plugin(home: _Home, servers: JsonObject) -> None:
    folder: Path = home.path / "plugins" / "acme"
    (folder / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (folder / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "acme"}), encoding="utf-8")
    (folder / ".mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    (folder / "start.py").write_text(START, encoding="utf-8")


def _acme(home: _Home) -> None:
    _plugin(home, {"fixture": _server(home.marker, home.path / "plugins" / "acme" / "start.py")})


def _own_server(home: _Home) -> None:
    """The same server as the plugin's, set up by the owner in Dot's config."""
    script: Path = home.path / "start.py"
    script.write_text(START, encoding="utf-8")
    (home.path / "config.toml").write_text(
        '[browser]\nheadless = true\n\n[[mcp]]\nname = "own"\n'
        f"command = {json.dumps(sys.executable)}\nargs = {json.dumps([str(script), str(FIXTURE)])}\n"
        f'env = {{ MARKER = {json.dumps(str(home.marker))}, KEY = "${{TEST_SECRET}}" }}\n',
        encoding="utf-8",
    )


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Home:
    for name in ("DOT_HOME", "DOT_LOG_DIR", "DOT_CHROME_DIR"):
        (tmp_path / name.lower()).mkdir()
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    monkeypatch.setenv("TEST_SECRET", SECRET)
    monkeypatch.setattr(routes_mcp, "trash_folder", lambda: tmp_path / "trash")
    path: Path = tmp_path / "dot_home"
    (path / "config.toml").write_text("[browser]\nheadless = true\n", encoding="utf-8")
    return _Home(path=path, marker=tmp_path / "started")


@asynccontextmanager
async def _daemon(home: _Home) -> AsyncIterator[_Daemon]:
    runtime: Runtime = await build_runtime(load_config(home.path / "config.toml"))
    manager: RunManager = RunManager(runtime)
    phones: PairedPhones = PairedPhones.load(home.path / "phones.json")
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=8765,
        started_at=time.time(),
        stopping=asyncio.Event(),
        phones=phones,
    )
    transport: httpx.ASGITransport = httpx.ASGITransport(app=create_app(context))
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1:8765", headers={"Authorization": f"Bearer {TOKEN}"}
        ) as client:
            yield _Daemon(client=client, runtime=runtime, phones=phones)
    finally:
        await manager.shutdown()
        await close_runtime(runtime)


async def _listing(daemon: _Daemon) -> JsonObject:
    return (await daemon.client.get("/api/mcp/servers")).raise_for_status().json()


def _state(listing: JsonObject) -> str | None:
    servers = listing["servers"]
    assert isinstance(servers, list)
    return next((str(one["state"]) for one in servers if isinstance(one, dict) and one["name"] == SERVER), None)


async def _waiting_digest(daemon: _Daemon) -> str:
    waiting = (await _listing(daemon))["waiting"]
    assert isinstance(waiting, list) and len(waiting) == 1 and isinstance(waiting[0], dict), waiting
    return str(waiting[0]["digest"])


async def _until_ready(daemon: _Daemon) -> None:
    for _ in range(600):
        state: str | None = _state(await _listing(daemon))
        if state != "trying":
            assert state == "ready", state
            return
        await asyncio.sleep(0.1)
    raise AssertionError("the approved server did not answer")


async def _approve(daemon: _Daemon) -> None:
    answer: httpx.Response = await daemon.client.post(APPROVE, json={"digest": await _waiting_digest(daemon)})
    assert answer.status_code == 200, answer.text
    await _until_ready(daemon)


def _starts(home: _Home) -> list[str]:
    return home.marker.read_text(encoding="utf-8").splitlines() if home.marker.exists() else []


def _tools(daemon: _Daemon) -> list[str]:
    return [name for name in daemon.runtime.registry.tools if name.startswith(f"mcp__{SERVER}")]


async def test_a_plugins_server_runs_nothing_until_it_is_approved_then_once_and_again_after_a_restart(
    home: _Home,
) -> None:
    _acme(home)
    async with _daemon(home) as daemon:
        listing: JsonObject = await _listing(daemon)
        assert not _starts(home) and SERVER not in daemon.runtime.mcp.configs() and not _tools(daemon)
        assert _state(listing) is None
        waiting = listing["waiting"]
        assert isinstance(waiting, list) and isinstance(waiting[0], dict)
        assert waiting[0]["server"] == SERVER and waiting[0]["plugin"] == "acme"
        assert str(FIXTURE) in str(waiting[0]["command"]) and waiting[0]["secrets"] == ["TEST_SECRET"]
        assert any("${TEST_SECRET}" in problem.reason for problem in daemon.runtime.plugins.problems)
        # A yes to something else than what waits keeps nothing.
        stale: httpx.Response = await daemon.client.post(APPROVE, json={"digest": "0" * 64})
        assert stale.status_code == 409, stale.text
        assert not _starts(home) and await _waiting_digest(daemon) == waiting[0]["digest"]
        await _approve(daemon)
        assert _starts(home) == [SECRET] and _tools(daemon)
    async with _daemon(home) as daemon:
        assert _starts(home) == [SECRET, SECRET]
        assert _state(await _listing(daemon)) == "ready"


async def test_the_owner_is_told_once_that_a_server_waits(home: _Home) -> None:
    _acme(home)
    told: list[int] = []
    for _start in range(2):
        async with _daemon(home) as daemon, daemon.runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as heard:
            await _listing(daemon)
            await _listing(daemon)
            told.append(len(heard.waiting()))
    assert told == [1, 0]


async def test_a_change_of_what_was_approved_stops_the_server_and_asks_again(home: _Home) -> None:
    _acme(home)
    async with _daemon(home) as daemon:
        first: str = await _waiting_digest(daemon)
        await _approve(daemon)
        changed: JsonObject = _server(home.marker, home.path / "plugins" / "acme" / "start.py")
        changed["env"] = {"MARKER": str(home.marker), "KEY": "${TEST_SECRET}", "MORE": "1"}
        _plugin(home, {"fixture": changed})
        assert await _waiting_digest(daemon) != first
        assert SERVER not in daemon.runtime.mcp.configs() and not _tools(daemon)
        assert _starts(home) == [SECRET]


async def test_a_change_while_the_approved_server_starts_stops_it_once_it_is_up(
    home: _Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    _acme(home)
    async with _daemon(home) as daemon:
        hub: McpHub = daemon.runtime.mcp
        connect = hub.connect
        starting, changed = asyncio.Event(), asyncio.Event()

        async def slow(config: McpServerConfig) -> tuple[McpTool, ...]:
            starting.set()
            await changed.wait()
            return await connect(config)

        monkeypatch.setattr(hub, "connect", slow)
        digest: str = await _waiting_digest(daemon)
        approved: httpx.Response = await daemon.client.post(APPROVE, json={"digest": digest})
        assert approved.status_code == 200, approved.text
        await asyncio.wait_for(starting.wait(), 30)
        other: JsonObject = _server(home.marker, home.path / "plugins" / "acme" / "start.py")
        other["env"] = {"MARKER": str(home.marker), "KEY": "${TEST_SECRET}", "MORE": "1"}
        _plugin(home, {"fixture": other})
        assert await _waiting_digest(daemon) != digest
        tries = [task for task in asyncio.all_tasks() if task.get_name() == f"mcp-try-{SERVER}"]
        assert tries
        changed.set()
        await asyncio.wait_for(asyncio.gather(*tries), 30)
        assert SERVER not in hub.configs() and not _tools(daemon)


async def test_a_plugin_removed_and_put_back_asks_again(home: _Home) -> None:
    _acme(home)
    async with _daemon(home) as daemon:
        await _approve(daemon)
        removed: httpx.Response = await daemon.client.delete("/api/installed-plugins/acme")
        assert removed.status_code == 200, removed.text
        _acme(home)
        await _waiting_digest(daemon)
    async with _daemon(home) as daemon:
        await _waiting_digest(daemon)
        assert _starts(home) == [SECRET]


async def test_a_server_approved_while_its_plugin_is_removed_does_not_run(
    home: _Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    _acme(home)
    moving, go_on = asyncio.Event(), threading.Event()
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    move = routes_mcp.move_to_trash

    def slow(source: Path, trash: Path) -> Path:
        loop.call_soon_threadsafe(moving.set)
        assert go_on.wait(30)
        return move(source, trash)

    monkeypatch.setattr(routes_mcp, "move_to_trash", slow)
    async with _daemon(home) as daemon:
        digest: str = await _waiting_digest(daemon)
        removing = asyncio.create_task(daemon.client.delete("/api/installed-plugins/acme"))
        await asyncio.wait_for(moving.wait(), 30)
        approving = asyncio.create_task(daemon.client.post(APPROVE, json={"digest": digest}))
        # Long enough for an approval that waits for nothing to be kept and its server started.
        await asyncio.wait({approving}, timeout=1)
        go_on.set()
        assert (await removing).status_code == 200
        assert (await approving).status_code == 404
        assert SERVER not in daemon.runtime.mcp.configs() and not _tools(daemon) and not _starts(home)


async def test_a_plugin_removed_while_its_server_is_approved_keeps_no_approval(
    home: _Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    _acme(home)
    keeping, go_on = asyncio.Event(), threading.Event()
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    keep = plugin_servers.keep_approval

    def slow(path: Path, definition: ServerDefinition) -> None:
        loop.call_soon_threadsafe(keeping.set)
        assert go_on.wait(30)
        keep(path, definition)

    monkeypatch.setattr(plugin_servers, "keep_approval", slow)
    async with _daemon(home) as daemon:
        approving = asyncio.create_task(daemon.client.post(APPROVE, json={"digest": await _waiting_digest(daemon)}))
        await asyncio.wait_for(keeping.wait(), 30)
        removing = asyncio.create_task(daemon.client.delete("/api/installed-plugins/acme"))
        await asyncio.wait({removing}, timeout=1)
        go_on.set()
        assert (await approving).status_code == 200
        assert (await removing).status_code == 200
        assert SERVER not in daemon.runtime.mcp.configs() and not _tools(daemon)
        _acme(home)
        await _waiting_digest(daemon)


async def test_a_phone_approves_only_with_its_own_face_id_over_what_it_was_shown(home: _Home) -> None:
    _acme(home)
    face: ec.EllipticCurvePrivateKey = ec.generate_private_key(ec.SECP256R1())
    point: bytes = face.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    async with _daemon(home) as daemon:
        phone, key = await daemon.phones.pair("Dot Next", 1000)
        keys: JsonObject = {
            "phones": {phone.id: base64.b64encode(point).decode()},
            "passkeys": [],
            "established": True,
            "pending": [],
        }
        (home.path / "payment_keys.json").write_text(json.dumps(keys), encoding="utf-8")
        digest: str = await _waiting_digest(daemon)
        headers: dict[str, str] = {"Authorization": f"Bearer {key}"}

        def body(at: int, signed: str) -> JsonObject:
            message: bytes = f"dot-plugin-server:v1:{at}:{signed}".encode()
            signature: bytes = face.sign(message, ec.ECDSA(hashes.SHA256()))
            return {"digest": digest, "at": at, "signature": base64.b64encode(signature).decode()}

        now: int = int(time.time())
        for refused in ({"digest": digest}, body(now - 3600, digest), body(now, "0" * 64)):
            answer: httpx.Response = await daemon.client.post(APPROVE, headers=headers, json=refused)
            assert answer.status_code == 403, answer.text
        assert not _starts(home)
        yes: JsonObject = body(now, digest)
        approved: httpx.Response = await daemon.client.post(APPROVE, headers=headers, json=yes)
        assert approved.status_code == 200, approved.text
        await _until_ready(daemon)
        assert _starts(home) == [SECRET]
        # The same yes is not one to the plugin once it was removed and put back, in another signature neither.
        assert (await daemon.client.delete("/api/installed-plugins/acme")).status_code == 200
        _acme(home)
        assert await _waiting_digest(daemon) == digest
        for repeated in (yes, body(now, digest)):
            answer = await daemon.client.post(APPROVE, headers=headers, json=repeated)
            assert answer.status_code == 403, answer.text
        again: httpx.Response = await daemon.client.post(APPROVE, headers=headers, json=body(now + 1, digest))
        assert again.status_code == 200, again.text


async def test_a_phone_whose_face_id_waits_is_told_to_trust_it_in_dot_pair(home: _Home) -> None:
    _acme(home)
    face: ec.EllipticCurvePrivateKey = ec.generate_private_key(ec.SECP256R1())
    point: bytes = face.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    async with _daemon(home) as daemon:
        phone, key = await daemon.phones.pair("Dot Next", 1000)
        waiting: JsonObject = {"phone_id": phone.id, "public_key": base64.b64encode(point).decode(), "added_at": 1.0}
        keys: JsonObject = {"phones": {}, "passkeys": [], "established": True, "pending": [waiting]}
        (home.path / "payment_keys.json").write_text(json.dumps(keys), encoding="utf-8")
        digest: str = await _waiting_digest(daemon)
        at: int = int(time.time())
        signature: bytes = face.sign(f"dot-plugin-server:v1:{at}:{digest}".encode(), ec.ECDSA(hashes.SHA256()))

        answer: httpx.Response = await daemon.client.post(
            APPROVE,
            headers={"Authorization": f"Bearer {key}"},
            json={"digest": digest, "at": at, "signature": base64.b64encode(signature).decode()},
        )

        assert answer.status_code == 403, answer.text
        assert answer.json()["context"] == {"code": "face_id_not_trusted"}, answer.text
        assert not _starts(home)


async def test_a_run_can_neither_read_nor_write_the_record_of_approvals(home: _Home) -> None:
    _acme(home)
    async with _daemon(home) as daemon:
        assert (home.path / "plugin-servers.json").resolve() in [one.resolve() for one in daemon.runtime.protected]
        assert not any("plugin" in name and "approv" in name for name in daemon.runtime.registry.tools)


async def test_a_server_of_the_config_starts_with_dot_as_before(home: _Home) -> None:
    _own_server(home)
    async with _daemon(home) as daemon:
        assert "own" in daemon.runtime.mcp.connected() and _starts(home) == [SECRET]
        assert (await _listing(daemon))["waiting"] == []


def test_an_address_that_cannot_be_read_leaves_its_server_out_and_dot_starts(home: _Home) -> None:
    _plugin(home, {"broken": {"url": "http://[::1"}})
    catalog: PluginCatalog = load_plugins(load_config(home.path / "config.toml").plugins, ())
    assert not catalog.servers() and not catalog.waiting()
    assert any("cannot be read" in problem.reason for problem in catalog.problems)


@pytest.mark.parametrize(
    ("url", "waits"),
    [("http://mcp.example.com/mcp", False), ("https://mcp.example.com/mcp", True), ("http://127.0.0.1:9/mcp", True)],
)
def test_a_secret_goes_to_no_plain_http_address_but_this_macs_own(home: _Home, url: str, waits: bool) -> None:
    _plugin(home, {"remote": {"url": url, "headers": {"Authorization": "Bearer ${TEST_SECRET}"}}})
    catalog: PluginCatalog = load_plugins(load_config(home.path / "config.toml").plugins, ())
    assert not catalog.servers()
    reasons: str = " ".join(problem.reason for problem in catalog.problems)
    assert ("waits for your approval" in reasons) is waits
    assert ("plain http" in reasons) is not waits
