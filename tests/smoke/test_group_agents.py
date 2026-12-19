"""The group agents (item 2717) on a served daemon: a bot's name is one of a kind (made on the page, renamed, imported
or made by a run), and a bot that is deleted leaves no work order of its own behind nor a run at work. No network and
no model service: the scripted model plays every run.
"""

import asyncio
import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import WORKING_STATUSES, AgentRecord, RunRecord, WorkOrderRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.team import CREATE_AGENT_TOOL

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_WAIT_S: float = 60.0
TOKEN: str = f"MARKER-{secrets.token_hex(8)}"


class _Model:
    """The scripted model, whose script a test sets."""

    def __init__(self) -> None:
        self.script: ScriptedProvider = ScriptedProvider(_PROVIDER, [])

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self.script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self.script.list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Model = _Model()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n[agent]\ngoal_mode = false',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(_PROVIDER, MODEL)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(loop_scope="module")
async def client(runtime: Runtime, manager: RunManager) -> AsyncIterator[httpx.AsyncClient]:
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
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_WAIT_S
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving


def _bot(name: str) -> dict[str, object]:
    return {
        "name": name,
        "role": "Finds sources",
        "instructions": "Prefer primary sources.",
        "effort": None,
        "approvals": "yolo",
        "tools": None,
    }


def _file(name: str) -> dict[str, object]:
    return {**_bot(name), "format": "dot-agent", "version": 1, "tools": [], "look": None}


async def _made(client: httpx.AsyncClient, name: str) -> str:
    made = await client.post("/api/agents", json=_bot(name))
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _bots(client: httpx.AsyncClient) -> list[str]:
    return [str(row["record"]["name"]) for row in (await client.get("/api/agents")).json()][1:]


async def _forget(runtime: Runtime, client: httpx.AsyncClient) -> None:
    for agent in await runtime.store.list_agents():
        assert (await client.delete(f"/api/agents/{agent.id}")).status_code == 204


async def test_a_bots_name_is_one_of_a_kind_when_it_is_made_renamed_imported_or_made_by_a_run(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    scout: str = await _made(client, "Scout")
    other: str = await _made(client, "Writer")
    # A second Scout is refused whatever its case or spacing, on the page's route and on import.
    for name in ("Scout", "  scout ", "SCOUT"):
        refused = await client.post("/api/agents", json=_bot(name))
        assert refused.status_code == 422, refused.text
        assert "already" in refused.text and "choose another name" in refused.text, refused.text
    imported = await client.post("/api/agents/import", json=_file("scout"))
    assert imported.status_code == 422, imported.text
    # A rename takes another bot's name or the lead's as little as a new bot does.
    for name in ("scout", "Dot", "dot"):
        renamed = await client.put(f"/api/agents/{other}", json=_bot(name))
        assert renamed.status_code == 422, renamed.text
    assert await _bots(client) == ["Scout", "Writer"]
    # A bot's own name in another case, and a name nobody has, are fine.
    assert (await client.put(f"/api/agents/{scout}", json=_bot("SCOUT"))).status_code == 200
    assert (await client.put(f"/api/agents/{other}", json=_bot("Editor"))).status_code == 200
    # A run that makes a bot is refused the same name by the create_agent tool.
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            ScriptedTurn(
                text="",
                calls=(
                    ScriptedCall(
                        tool=CREATE_AGENT_TOOL,
                        arguments={"name": "editor", "role": "Edits", "instructions": "Edit.", "tools": []},
                    ),
                ),
            ),
            ScriptedTurn(
                text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Done.", "success": True}),)
            ),
        ],
    )
    started = await client.post("/api/runs", json={"goal": "Make an editor", "approvals": "yolo"})
    assert started.status_code == 201, started.text
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(str(started.json()["id"]))
    assert await _bots(client) == ["SCOUT", "Editor"]
    # A duplicate that is stored already (an older home) still loads, and its bot can be changed under its own name.
    twin: AgentRecord = await runtime.store.create_agent("Scout", "Twin", "", None, None, (), None, None)
    assert await _bots(client) == ["SCOUT", "Editor", "Scout"]
    assert (await client.put(f"/api/agents/{twin.id}", json=_bot("Scout"))).status_code == 200
    assert (await client.put(f"/api/agents/{twin.id}", json=_bot("Editor"))).status_code == 422
    await _forget(runtime, client)


async def test_a_bot_is_not_deleted_while_a_run_of_it_works_and_its_orders_are_cancelled_when_it_is(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    bot: str = await _made(client, "Scout")
    MODEL.script = ScriptedProvider(
        _PROVIDER, [ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 120"}),))]
    )
    order: WorkOrderRecord = await runtime.store.add_work_order(
        bot, "Find leads", "Find two.", "", None, None, None, False
    )
    started = await client.post("/api/runs", json={"goal": "Work", "agent_id": bot})
    assert started.status_code == 201, started.text
    run_id: str = str(started.json()["id"])

    async def at_work() -> bool:
        return bool(await runtime.store.events_of_kind(run_id, "tool_call", 1))

    async with asyncio.timeout(_WAIT_S):
        while not await at_work():  # noqa: ASYNC110 - polls the store, which has nothing to wait on
            await asyncio.sleep(0.05)
    refused = await client.delete(f"/api/agents/{bot}")
    assert refused.status_code == 409, refused.text
    assert "run at work" in refused.text
    # Nothing was touched: the bot, its run (still its own) and its order stay.
    assert (await runtime.store.get_agent(bot)).id == bot
    working: RunRecord = await runtime.store.get_run(run_id)
    assert working.status in WORKING_STATUSES and working.agent_id == bot
    assert (await runtime.store.get_work_order(order.id)).status == "assigned"
    await manager.stop(run_id)
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(run_id)
    assert (await client.delete(f"/api/agents/{bot}")).status_code == 204
    cancelled: WorkOrderRecord = await runtime.store.get_work_order(order.id)
    assert cancelled.status == "cancelled" and "deleted" in cancelled.note
    listed = await client.get("/api/work-orders")
    assert [(row["order"]["status"]) for row in listed.json()] == ["cancelled"]
