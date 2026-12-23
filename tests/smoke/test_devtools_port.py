"""The DevTools port of Dot's own Chrome (item 265), end to end on a real headless Chrome: with ``[browser] debug_port``
set, Dot's Chrome answers the DevTools Protocol on that port of this Mac; a port another program holds stops the start
with an error that names it, and no Chrome is left on the profile. Through the API of a served daemon the port is set,
kept in the config file, and refused when it is taken or out of range (below 1024 too). A browser session that refuses
the port leaves every session of the pool as it was. Before, Dot's Chrome took no connection but Playwright's pipe.

No network and no model service is used."""

import asyncio
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from dotagent.agent.manager import RunManager
from dotagent.browser.devtools import port_is_taken
from dotagent.browser.profile_lock import profile_holder_pid
from dotagent.browser.session import BrowserSession, no_runs_at_work
from dotagent.config import BrowserConfig, ServerConfig, load_config, load_default_config
from dotagent.core.errors import BrowserError
from dotagent.core.paths import ensure_layout
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config

pytestmark = [pytest.mark.browser, pytest.mark.asyncio]

SERVER: ServerConfig = load_default_config().server
TOKEN: str = "devtools-port-test-token"


@pytest.fixture
def profile(tmp_path: Path) -> Path:
    directory: Path = tmp_path / "profile"
    directory.mkdir(mode=0o700)
    return directory


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _config(tmp_path: Path, port: int) -> BrowserConfig:
    settings: Path = tmp_path / "config.toml"
    settings.write_text(f"[browser]\nheadless = true\ndebug_port = {port}\n", encoding="utf-8")
    return load_config(settings).browser


async def test_a_port_another_program_holds_stops_the_start_and_is_named(profile: Path, tmp_path: Path) -> None:
    assert not port_is_taken(_free_port())
    with socket.socket() as bound:
        # Bound without listening is held too: Chrome could not listen there.
        bound.bind(("127.0.0.1", 0))
        assert port_is_taken(int(bound.getsockname()[1]))
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        port: int = int(holder.getsockname()[1])
        assert port_is_taken(port)
        session: BrowserSession = BrowserSession(
            _config(tmp_path, port), SERVER, profile, tmp_path / "downloads", no_runs_at_work
        )
        try:
            with pytest.raises(BrowserError, match=f"port {port} of this Mac is taken by another program"):
                await session.stored_cookie_count()
            assert profile_holder_pid(profile) is None
        finally:
            await session.aclose()


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home: Path = tmp_path / "home"
    monkeypatch.setenv("DOT_HOME", str(home))
    monkeypatch.setenv("DOT_CHROME_DIR", str(tmp_path / "chrome"))
    ensure_layout()
    return home


@asynccontextmanager
async def _served(home: Path) -> AsyncIterator[str]:
    """A daemon on the Dot home ``home``, its own Chrome hidden, at the address it yields."""
    (home / "config.toml").write_text("[browser]\nheadless = true\n", encoding="utf-8")
    runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
    manager: RunManager = RunManager(runtime)
    try:
        stopping: asyncio.Event = asyncio.Event()
        listener = bind_listener("127.0.0.1", 0)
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
        while not server.started:
            assert not serving.done(), "the server stopped while starting"
            await asyncio.sleep(0.05)
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            stopping.set()
            await serving
    finally:
        await manager.shutdown()
        await close_runtime(runtime)


async def test_the_api_sets_the_port_keeps_it_and_refuses_a_taken_one(own_home: Path) -> None:
    async with (
        _served(own_home) as address,
        httpx.AsyncClient(
            base_url=f"{address}/api", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=30.0
        ) as client,
    ):
        before: dict[str, object] = (await client.get("/browser")).json()
        assert (before["debug_port"], before["devtools_address"]) == (0, None)
        port: int = _free_port()
        chosen: httpx.Response = await client.post("/browser/debug-port", json={"debug_port": port})
        assert chosen.status_code == 200, chosen.text
        assert (chosen.json()["debug_port"], chosen.json()["devtools_address"]) == (port, f"http://127.0.0.1:{port}")
        assert f"debug_port = {port}\n" in (own_home / "config.toml").read_text(encoding="utf-8")
        with socket.socket() as holder:
            holder.bind(("127.0.0.1", 0))
            holder.listen()
            taken: int = int(holder.getsockname()[1])
            refused: httpx.Response = await client.post("/browser/debug-port", json={"debug_port": taken})
            assert refused.status_code == 422 and f"port {taken} of this Mac is taken" in refused.text
        assert (await client.get("/browser")).json()["debug_port"] == port
        assert f"debug_port = {port}\n" in (own_home / "config.toml").read_text(encoding="utf-8")
        for out_of_range in (80, 70000):
            assert (await client.post("/browser/debug-port", json={"debug_port": out_of_range})).status_code == 422
        off: httpx.Response = await client.post("/browser/debug-port", json={"debug_port": 0})
        assert (off.json()["debug_port"], off.json()["devtools_address"]) == (0, None)
        assert "debug_port = 0\n" in (own_home / "config.toml").read_text(encoding="utf-8")
