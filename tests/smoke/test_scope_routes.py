"""The owner's two controls of the scopes a run registers (items 2215 and 2219), through the API of a real in-process
server over a runtime in a throw-away home:

- ``PUT /api/recon/runs-add-scopes`` switches whether runs may add a scope, at once and without a restart: off, the
  ``scope`` tool refuses its ``add`` action and the config file keeps ``[recon] runs_add_scopes = false``;
- ``POST /api/recon/scopes/remove-hosts`` (Remove on the chat's line of an added scope) takes the hosts it added back
  out of the program's scope, keeps the owner's own hosts, and drops a scope left with no host; a second Remove names
  nothing removed.

No network and no model service is used.
"""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import httpx
import pytest
import pytest_asyncio

from dotagent import scopes
from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.errors import ToolInputError
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.tools.context import ToolContext
from dotagent.tools.scope import build_scope_tool

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "scope-routes-test-token"
ORIGIN: str = "http://127.0.0.1:8766"


@dataclass(frozen=True)
class _World:
    client: httpx.AsyncClient
    runtime: Runtime
    home: Path


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def world(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[_World]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text("[browser]\nheadless = true\n", encoding="utf-8")
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    try:
        patch.setenv("DOT_HOME", str(home))
        patch.setenv("DOT_LOG_DIR", str(home / "logs"))
        patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
        runtime: Runtime = await build_runtime(load_config(home / "config.toml"))
        try:
            manager: RunManager = RunManager(runtime)
            try:
                context: ServerContext = ServerContext(
                    runtime=runtime,
                    manager=manager,
                    scheduler=None,
                    token=TOKEN,
                    host="127.0.0.1",
                    port=8766,
                    started_at=time.time(),
                    stopping=asyncio.Event(),
                )
                transport: httpx.ASGITransport = httpx.ASGITransport(app=create_app(context))
                async with httpx.AsyncClient(
                    transport=transport, base_url=ORIGIN, headers={"Authorization": f"Bearer {TOKEN}"}, timeout=60.0
                ) as client:
                    yield _World(client, runtime, home)
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)
    finally:
        patch.undo()


async def _may_add(runtime: Runtime) -> bool:
    """Whether a run's ``scope`` tool takes an ``add`` now."""
    ctx: ToolContext = cast(ToolContext, SimpleNamespace(runtime=runtime, mode="task", agent_id=None))
    try:
        await build_scope_tool().prepare({"action": "add", "program": "Mine", "hosts": ["acme.com"]}, ctx)
    except ToolInputError as error:
        assert "switched off" in error.message
        return False
    return True


async def test_the_switch_holds_scope_add_back_at_once_and_the_config_keeps_it(world: _World) -> None:
    assert (await world.client.get("/api/recon/runs-add-scopes")).json() == {"on": True}
    assert await _may_add(world.runtime)
    off: httpx.Response = await world.client.put("/api/recon/runs-add-scopes", json={"on": False})
    assert off.status_code == 200 and off.json() == {"on": False}
    assert not await _may_add(world.runtime)
    assert load_config(world.home / "config.toml").recon.runs_add_scopes is False
    on: httpx.Response = await world.client.put("/api/recon/runs-add-scopes", json={"on": True})
    assert on.json() == {"on": True}
    assert await _may_add(world.runtime)


async def test_remove_takes_back_what_a_run_added_and_keeps_the_owners_hosts(world: _World) -> None:
    scopes.add_scope("HackerOne · Acme", ("owner.acme.com", "acme.com", "api.acme-pay.io"), url="", note="5 req/s")
    scopes.add_scope("Bugcrowd · Other", ("other.org",), url="", note="")
    first: httpx.Response = await world.client.post(
        "/api/recon/scopes/remove-hosts", json={"program": "HackerOne · Acme", "hosts": ["acme.com", "api.acme-pay.io"]}
    )
    assert first.status_code == 200
    assert first.json() == {
        "program": "HackerOne · Acme",
        "removed": ["acme.com", "api.acme-pay.io"],
        "scope_left": True,
    }
    held = {scope.program: scope.hosts for scope in scopes.load_scopes()}
    assert held == {"HackerOne · Acme": ("owner.acme.com",), "Bugcrowd · Other": ("other.org",)}
    again: httpx.Response = await world.client.post(
        "/api/recon/scopes/remove-hosts", json={"program": "HackerOne · Acme", "hosts": ["acme.com"]}
    )
    assert again.json()["removed"] == []
    last: httpx.Response = await world.client.post(
        "/api/recon/scopes/remove-hosts", json={"program": "Bugcrowd · Other", "hosts": ["other.org"]}
    )
    assert last.json() == {"program": "Bugcrowd · Other", "removed": ["other.org"], "scope_left": False}
    assert [scope.program for scope in scopes.load_scopes()] == ["HackerOne · Acme"]
