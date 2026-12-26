"""A schedule that runs as one of the owner's agents (item 462), through a real scheduler and the daemon's routes with a
stand-in model: its run carries the agent, is offered the agent's tools only, and takes the schedule's approvals, else
the agent's, else the configured ones, yolo kept wherever it was chosen; a change that does not name the agent keeps it;
deleting the agent switches its schedules off; a cut-off run of an agent goes on as it."""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.bounds import AGENT_CORE_TOOLS
from dotagent.agent.manager import RunManager
from dotagent.config import load_config
from dotagent.core.types import JsonObject
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler.runner import Scheduler
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.server.views import ScheduleView
from dotagent.store.endings import RESULT_SHUTDOWN
from dotagent.store.models import AgentRecord, RunRecord, ScheduleOptions, ScheduleRecord, TeamRecord, ThreadRecord

pytestmark = [pytest.mark.asyncio(loop_scope="module")]

TOKEN: str = "schedule-agent-token"
OPUS: str = "anthropic:claude-opus-5-5"
_WAIT_S: float = 60.0
# The one tool the agents of these tests may use, besides the core ones every agent has.
_TOOL: str = "read_file"


class Offered:
    """A provider that finishes every step at once, and keeps the names of the tools each request offered."""

    def __init__(self) -> None:
        self.tools: list[frozenset[str]] = []

    @property
    def name(self) -> str:
        return "anthropic"

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.tools.append(frozenset(spec.name for spec in request.tools))
        answer: JsonObject = {"answer": "Done.", "success": True}
        finish: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool="finish", arguments=answer),))
        return await ScriptedProvider(self.name, [finish]).complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return ModelInfo(
            id=model,
            vision=True,
            tools=True,
            thinking=True,
            efforts=("low", "medium", "high"),
            free=False,
        )

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return (await self.model_info("claude-opus-5-5"),)

    async def aclose(self) -> None:
        return None


MODEL: Offered = Offered()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    # Yolo is the configured mode: a schedule and an agent that both leave the approvals open run yolo.
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{OPUS}"\n\n[policy]\napprovals = "yolo"\n\n'
        "[agent]\ngoal_mode = false\n",
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register("anthropic", MODEL)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def manager(runtime: Runtime) -> AsyncIterator[RunManager]:
    built: RunManager = RunManager(runtime)
    try:
        yield built
    finally:
        await built.shutdown()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def scheduler(runtime: Runtime, manager: RunManager) -> AsyncIterator[Scheduler]:
    built: Scheduler = Scheduler(runtime, manager)
    try:
        yield built
    finally:
        await built.drain()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def client(runtime: Runtime, manager: RunManager, scheduler: Scheduler) -> AsyncIterator[httpx.AsyncClient]:
    stopping: asyncio.Event = asyncio.Event()
    listener = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=scheduler,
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


async def _agent(client: httpx.AsyncClient, name: str, approvals: str | None) -> AgentRecord:
    body: JsonObject = {
        "name": name,
        "role": "Reads files",
        "instructions": "Answer in one word.",
        "effort": None,
        "approvals": approvals,
        "tools": [_TOOL],
    }
    made: httpx.Response = await client.post("/api/agents", json=body)
    assert made.status_code == 201, made.text
    return AgentRecord.model_validate(made.json())


async def _schedule(client: httpx.AsyncClient, body: JsonObject) -> ScheduleRecord:
    created: httpx.Response = await client.post("/api/schedules", json=body)
    assert created.status_code == 201, created.text
    return ScheduleRecord.model_validate(created.json()["record"])


async def _fired(runtime: Runtime, manager: RunManager, scheduler: Scheduler, schedule_id: str) -> RunRecord:
    """Fire the schedule at its time; its run once it has ended and its watch is over."""
    due: ScheduleRecord = await runtime.store.get_schedule(schedule_id)
    assert due.next_run_at is not None
    await scheduler.tick(due.next_run_at + 1)
    run_id: str = scheduler._in_flight[schedule_id]
    async with asyncio.timeout(_WAIT_S):
        ended: RunRecord = await manager.wait(run_id)
        await scheduler.drain()
    return ended


async def test_a_schedule_runs_as_its_agent_with_the_agents_tools_and_the_approvals_in_order(
    runtime: Runtime, manager: RunManager, scheduler: Scheduler, client: httpx.AsyncClient
) -> None:
    asking: AgentRecord = await _agent(client, "Asker", "ask")
    daring: AgentRecord = await _agent(client, "Darer", "yolo")
    open_: AgentRecord = await _agent(client, "Opener", None)
    every: JsonObject = {"goal": "Look.", "cron": "*/5 * * * *"}
    cases: list[tuple[JsonObject, str]] = [
        # The schedule's yolo is kept over its agent's ask.
        ({"name": "yolo over ask", "agent_id": asking.id, "approvals": "yolo"}, "yolo"),
        # Default takes the agent's yolo.
        ({"name": "the agent's yolo", "agent_id": daring.id}, "yolo"),
        # Neither chose: the configured mode, yolo here.
        ({"name": "the configured yolo", "agent_id": open_.id}, "yolo"),
        # Default takes the agent's ask, which the form's Default names.
        ({"name": "the agent's ask", "agent_id": asking.id}, "ask"),
    ]
    for body, approvals in cases:
        schedule: ScheduleRecord = await _schedule(client, every | body)
        offered_before: int = len(MODEL.tools)
        ran: RunRecord = await _fired(runtime, manager, scheduler, schedule.id)
        assert (ran.status, ran.source, ran.agent_id, ran.approvals) == (
            "done",
            "schedule",
            body["agent_id"],
            approvals,
        ), (body, ran)
        offered: list[frozenset[str]] = MODEL.tools[offered_before:]
        assert offered and all(tools <= {_TOOL, *AGENT_CORE_TOOLS} for tools in offered), offered
    # A schedule of Dot's runs as before: no agent, and Dot's tools.
    dots: ScheduleRecord = await _schedule(client, every | {"name": "Dot's"})
    offered_before = len(MODEL.tools)
    ran = await _fired(runtime, manager, scheduler, dots.id)
    assert (ran.agent_id, ran.approvals) == (None, "yolo")
    assert "web_search" in MODEL.tools[offered_before], MODEL.tools[offered_before]


async def test_a_change_keeps_the_agent_unless_it_names_another_and_dot_or_an_unknown_agent_is_refused(
    client: httpx.AsyncClient,
) -> None:
    scout: AgentRecord = await _agent(client, "Scout", None)
    schedule: ScheduleRecord = await _schedule(
        client, {"name": "kept", "goal": "Look.", "cron": "0 9 * * *", "agent_id": scout.id}
    )
    whole: JsonObject = {
        "name": "kept",
        "goal": "Look again.",
        "cron": "0 9 * * *",
        "at": None,
        "mode": "task",
        "model": None,
        "effort": None,
        "approvals": None,
        "goal_mode": None,
        "timezone": None,
        "enabled": True,
    }
    # A client that does not know of agents leaves the agent out: the schedule keeps it.
    changed: httpx.Response = await client.patch(f"/api/schedules/{schedule.id}", json=whole)
    assert changed.status_code == 200, changed.text
    assert changed.json()["record"]["options"]["agent_id"] == scout.id
    assert changed.json()["agent"]["name"] == "Scout"
    unknown: httpx.Response = await client.patch(f"/api/schedules/{schedule.id}", json=whole | {"agent_id": "agt_gone"})
    assert unknown.status_code == 404, unknown.text
    dots: httpx.Response = await client.patch(f"/api/schedules/{schedule.id}", json=whole | {"agent_id": None})
    assert dots.status_code == 200, dots.text
    assert (dots.json()["record"]["options"]["agent_id"], dots.json()["agent"]) == (None, None)
    named_dot: httpx.Response = await client.post(
        "/api/schedules", json={"name": "Dot by name", "goal": "Look.", "cron": "0 9 * * *", "agent_id": "dot"}
    )
    assert named_dot.status_code == 422, named_dot.text


async def test_a_cut_off_run_of_an_agent_goes_on_as_it(runtime: Runtime, manager: RunManager) -> None:
    agent: AgentRecord = await runtime.store.create_agent(
        "Resumer", "Reads files", "", None, "yolo", (_TOOL,), None, None
    )
    thread: ThreadRecord = await runtime.store.create_thread("Look.", "schedule")
    cut: RunRecord = await runtime.store.create_run(
        thread.id,
        "Look.",
        "task",
        OPUS,
        None,
        "schedule",
        "high",
        "standard",
        None,
        "yolo",
        False,
        agent.id,
        None,
    )
    await runtime.store.finish_run(cut.id, "cancelled", RESULT_SHUTDOWN)
    resumed: RunRecord = await manager.resume(cut.id)
    async with asyncio.timeout(_WAIT_S):
        ended: RunRecord = await manager.wait(resumed.id)
    assert (ended.agent_id, ended.status) == (agent.id, "done")


async def _stored(runtime: Runtime, name: str, agent_id: str | None, thread_id: str | None) -> str:
    """A schedule as the store keeps it, switched off, which the routes cannot put in a chat of their choosing."""
    options: ScheduleOptions = ScheduleOptions(
        model=None,
        effort=None,
        speed=None,
        approvals=None,
        goal_mode=None,
        timezone=None,
        history_runs=None,
        same_chat=None,
        stop_after_failures=None,
        notify=None,
        agent_id=agent_id,
        made_by_run=None,
    )
    made: ScheduleRecord = await runtime.store.add_schedule(
        name, "0 9 * * *", None, "Look.", "task", None, options, thread_id, False
    )
    return made.id


async def test_a_bots_page_and_a_teams_page_get_the_rows_they_would_have_picked_from_all(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    """Item 4259: the filter is the phone's own rule, over every row of the whole list."""
    bot: AgentRecord = await _agent(client, "İpek 🕘", None)
    team: TeamRecord = await runtime.store.create_team("Desk", "", (bot.id,), None)
    chat: ThreadRecord = await runtime.store.create_thread("Desk", "user", team_id=team.id)
    lone: ThreadRecord = await runtime.store.create_thread("Alone", "user")
    await _stored(runtime, "the bot's, in the team's chat", bot.id, chat.id)
    await _stored(runtime, "Dot's, in the team's chat", None, chat.id)
    await _stored(runtime, "a gone bot's", "agt_gone", lone.id)
    listed: list[JsonObject] = (await client.get("/api/schedules")).json()
    everything: list[tuple[JsonObject, ScheduleView]] = [(row, ScheduleView.model_validate(row)) for row in listed]
    # A profile counts a row for the bot the row names; one that names none is Dot's (`BotProfile.routinesWords`).
    for owner in (bot.id, "dot", "agt_gone", ""):
        asked: httpx.Response = await client.get("/api/schedules", params={"agent": owner})
        assert asked.json() == [row for row, view in everything if (view.agent.id if view.agent else "dot") == owner]
    # A team's page holds the rows that go on in one of its chats (`ScheduleScope.chats`).
    for team_id, chats in ((team.id, {chat.id}), ("team_gone", set[str]())):
        asked = await client.get("/api/schedules", params={"team": team_id})
        assert asked.json() == [row for row, view in everything if view.record.thread_id in chats], team_id


async def test_the_schedules_read_without_a_filter_it_knows_still_answers_every_schedule(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    """The list of Scheduled tasks, and a phone that sends more than this Mac reads, get the whole list."""
    await _stored(runtime, "one more", None, None)
    stored: set[str] = {record.id for record in await runtime.store.list_schedules()}
    for query in ({}, {"later": "word"}):
        answer: httpx.Response = await client.get("/api/schedules", params=query)
        assert answer.status_code == 200, answer.text
        assert {row["record"]["id"] for row in answer.json()} == stored
