"""The team (item 87) through the real loop and the API: a run of Dot's sends an agent a message with message_agent, the
agent answers in a run of its own (its voice, its tools, the team source), the reply comes back as the tool's result,
and the API shows the exchange. An agent answers in the stricter of its own approvals and the sender's (item 135). Dot
builds a team of its own within bounds, and a run in another chat uses it (item 307). No network and no model service:
the scripted model plays every run."""

import asyncio
import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.bounds import AGENT_CORE_TOOLS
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
from dotagent.store.endings import classify_ending
from dotagent.store.models import RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.team import CREATE_AGENT_TOOL, MESSAGE_AGENT_TOOL, TEAM_SOURCE

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_RUN_WAIT_S: float = 60.0
TOKEN: str = f"MARKER-{secrets.token_hex(8)}"


class _Recorder:
    """The scripted model, keeping every request it is sent."""

    def __init__(self) -> None:
        self.script: ScriptedProvider = ScriptedProvider(_PROVIDER, [])
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        return await self.script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self.script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self.script.list_models()

    async def aclose(self) -> None:
        return None


MODEL: _Recorder = _Recorder()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n'
        '[agent]\ngoal_mode = false\ntool_surface = "full"',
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
            base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_RUN_WAIT_S
        ) as http:
            yield http
    finally:
        server.should_exit = True
        stopping.set()
        await serving


def _turn(tool: str, arguments: dict[str, str | bool]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


def _system(request: ChatRequest) -> str:
    return next(message.content for message in request.messages if message.role == "system")


async def test_a_run_messages_an_agent_and_reads_its_reply_and_the_api_shows_the_exchange(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    made = await client.post(
        "/api/agents",
        json={
            "name": "Scout",
            "role": "Finds and checks sources",
            "instructions": "Prefer primary sources.",
            "effort": None,
            "approvals": None,
            "tools": ["shell"],
        },
    )
    assert made.status_code == 201, made.text
    agent_id: str = made.json()["id"]
    # Dot's run sends the message, Scout's run answers it, Dot's run ends with the reply: the script plays them in turn.
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            _turn(MESSAGE_AGENT_TOOL, {"agent": "scout", "message": "Find two sources on the matter and name them."}),
            _turn(FINISH_TOOL, {"answer": "Two sources: A and B.", "success": True}),
            _turn(FINISH_TOOL, {"answer": "Scout found A and B.", "success": True}),
        ],
    )
    started = await client.post("/api/runs", json={"goal": "Ask the team for two sources", "approvals": "yolo"})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run_id)
    detail = await client.get(f"/api/runs/{run_id}")
    assert detail.json()["run"]["status"] == "done", detail.text
    children: list[RunRecord] = await runtime.store.list_child_runs(run_id)
    assert len(children) == 1
    child: RunRecord = children[0]
    assert (child.source, child.agent_id, child.status, child.result) == (
        TEAM_SOURCE,
        agent_id,
        "done",
        "Two sources: A and B.",
    )
    # Dot's prompt lists the team and offers the tool; Scout's prompt opens in its voice and offers no messaging.
    first: ChatRequest = MODEL.requests[0]
    assert "# Team" in _system(first) and "  - Scout: Finds and checks sources" in _system(first)
    assert MESSAGE_AGENT_TOOL in {spec.name for spec in first.tools}
    scouts: ChatRequest = MODEL.requests[1]
    assert _system(scouts).startswith("You are Scout, an agent the owner made"), _system(scouts)[:120]
    assert MESSAGE_AGENT_TOOL not in {spec.name for spec in scouts.tools}
    # The reply reached Dot's run as the tool's result.
    last: ChatRequest = MODEL.requests[2]
    tool_results: list[str] = [message.content for message in last.messages if message.role == "tool"]
    assert any(
        text.startswith(f"Scout (run {child.id}) ended as done after 1 steps.\nTwo sources: A and B.")
        for text in tool_results
    ), tool_results
    # The thread of the team, and the agent's page.
    team = await client.get("/api/team")
    assert [
        (m["from_id"], m["to_id"], m["message"], m["reply"], m["run_id"], m["parent_run_id"])
        for m in team.json()["messages"]
    ] == [("dot", agent_id, "Find two sources on the matter and name them.", "Two sources: A and B.", child.id, run_id)]
    page = await client.get(f"/api/agents/{agent_id}")
    assert [m["run_id"] for m in page.json()["messages"]] == [child.id]


async def test_an_agent_that_runs_yolo_answers_a_run_that_asks_by_asking(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    made = await client.post(
        "/api/agents",
        json={
            "name": "Courier",
            "role": "Runs errands",
            "instructions": "Be brief.",
            "effort": None,
            "approvals": "yolo",
            "tools": ["shell"],
        },
    )
    assert made.status_code == 201, made.text
    for asked, answered in (("ask", "ask"), ("auto", "auto"), ("yolo", "yolo")):
        MODEL.script = ScriptedProvider(
            _PROVIDER,
            [
                _turn(MESSAGE_AGENT_TOOL, {"agent": "courier", "message": "Say done."}),
                _turn(FINISH_TOOL, {"answer": "done", "success": True}),
                _turn(FINISH_TOOL, {"answer": "Courier said done.", "success": True}),
            ],
        )
        started = await client.post("/api/runs", json={"goal": "Ask Courier to say done", "approvals": asked})
        assert started.status_code == 201, started.text
        run_id: str = started.json()["id"]
        async with asyncio.timeout(_RUN_WAIT_S):
            await manager.wait(run_id)
        (child,) = await runtime.store.list_child_runs(run_id)
        assert (child.status, child.approvals) == ("done", answered), (asked, child)


async def test_an_agent_that_does_not_reach_its_part_hands_it_back_done_with_why(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Item 2243: an agent asked for a part whose finish says it did not get there ends done, handed back, its answer
    saying why, not failed in its own chat; the run that asked reads it as a part not done, with that answer."""
    made = await client.post(
        "/api/agents",
        json={
            "name": "Filler",
            "role": "Fills forms",
            "instructions": "Be brief.",
            "effort": None,
            "approvals": "yolo",
        },
    )
    assert made.status_code == 201, made.text
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            _turn(MESSAGE_AGENT_TOOL, {"agent": "Filler", "message": "Submit the form."}),
            _turn(FINISH_TOOL, {"answer": "The form needs a code sent to the owner's phone.", "success": False}),
            _turn(FINISH_TOOL, {"answer": "Filler needs the owner's code.", "success": True}),
        ],
    )
    started = await client.post("/api/runs", json={"goal": "Ask Filler to submit the form", "approvals": "yolo"})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run_id)
    (child,) = await runtime.store.list_child_runs(run_id)
    assert child.status == "done", child
    assert classify_ending(child.status, child.result, child.end_reason) == "handed_back"
    assert child.result.startswith("The form needs a code sent to the owner's phone.")
    results: list[str] = [message.content for message in MODEL.requests[-1].messages if message.role == "tool"]
    assert any("ended as handed back" in result and "a code sent to the owner's phone" in result for result in results)


async def test_a_bot_bounded_to_some_tools_makes_bots_within_them(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Items 307 and 2242: a run of a bot that names its tools hands on none beyond them: a bot it makes that asks for
    another is refused, and one that names none gets the maker's own tools, not every tool."""
    made = await client.post(
        "/api/agents",
        json={
            "name": "Bounded Maker",
            "role": "Makes helpers",
            "instructions": "Be brief.",
            "effort": None,
            "approvals": "yolo",
            "tools": ["read_file", CREATE_AGENT_TOOL],
        },
    )
    assert made.status_code == 201, made.text
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            ScriptedTurn(
                text="",
                calls=(
                    _make("Scribbler", "Scribbles notes", ["write_file"]),
                    _make("Margin Keeper", "Keeps the margins", []),
                ),
            ),
            ScriptedTurn(text="Made Margin Keeper.", calls=()),
        ],
    )
    asked: int = len(MODEL.requests)
    started = await client.post(
        "/api/runs",
        json={"goal": "Make two helpers", "approvals": "yolo", "mode": "chat", "agent_id": made.json()["id"]},
    )
    assert started.status_code == 201, started.text
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(started.json()["id"])
    results: list[str] = [message.content for message in MODEL.requests[asked + 1].messages if message.role == "tool"]
    assert "an agent gets only tools this run has, not write_file" in results
    agents: dict[str, list[str]] = {
        row["record"]["name"]: row["record"]["tools"] for row in (await client.get("/api/agents")).json()
    }
    assert "Scribbler" not in agents
    assert agents["Margin Keeper"] == sorted(["read_file", CREATE_AGENT_TOOL])


def _make(name: str, role: str, tools: list[str]) -> ScriptedCall:
    return ScriptedCall(
        tool=CREATE_AGENT_TOOL,
        arguments={
            "name": name,
            "role": role,
            "instructions": f"You are the team's {role.lower()}.",
            "tools": tools,
            # Item 950: with a team, the nearest agents and why none fits.
            "agents_considered": "None of the team does this yet.",
        },
    )


async def _chat(client: httpx.AsyncClient, manager: RunManager, goal: str) -> str:
    """A chat of its own, so that the script holds; it
    ends with a reply in words, as a chat does, while the agents' runs it starts are tasks that end with finish."""
    started = await client.post("/api/runs", json={"goal": goal, "approvals": "yolo", "mode": "chat"})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run_id)
    return run_id


async def test_dot_builds_a_team_within_its_bounds_and_a_run_of_another_chat_sends_it_work_by_name(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Item 307: a run makes its agents, each with the tools named, or every tool when it names none (item 2242; as
    many as the work needs, item 951: eight here, where six a run were made before), and sends one of them work at
    once; the Agents list shows the team as made by that run; a run in another chat is told of the team and sends
    another member work by its name."""
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            ScriptedTurn(
                text="",
                calls=(
                    _make("Reader", "Reads the sources", ["read_file"]),
                    _make("Writer", "Writes the summary", ["write_file", "read_file"]),
                    _make("Planner", "Plans the campaign", []),
                    _make("Checker", "Checks the summary", ["read_file"]),
                    _make("Editor", "Edits the summary", ["read_file"]),
                    _make("Linker", "Checks the links", ["read_file"]),
                    _make("Speller", "Checks the spelling", ["read_file"]),
                    _make("Extra", "Does one thing too many", ["read_file"]),
                ),
            ),
            _turn(MESSAGE_AGENT_TOOL, {"agent": "Reader", "message": "Read notes.txt and say what it holds."}),
            _turn(FINISH_TOOL, {"answer": "It holds the plan.", "success": True}),
            ScriptedTurn(text="The team is set up and Reader read the notes.", calls=()),
        ],
    )
    asked: int = len(MODEL.requests)
    builder: str = await _chat(client, manager, "Summarize the sources with a small team")
    assert (await runtime.store.get_run(builder)).status == "done"
    rows = (await client.get("/api/agents")).json()
    made: dict[str, dict[str, object]] = {
        row["record"]["name"]: row["record"] for row in rows if row["record"]["made_by"] == builder
    }
    assert {name: record["tools"] for name, record in made.items()} == {
        "Reader": ["read_file"],
        "Writer": ["write_file", "read_file"],
        # None named is every tool (item 2242), kept as none named.
        "Planner": [],
        "Checker": ["read_file"],
        "Editor": ["read_file"],
        "Linker": ["read_file"],
        "Speller": ["read_file"],
        "Extra": ["read_file"],
    }
    # No call was refused: the eighth agent was made too (item 951).
    results: list[str] = [message.content for message in MODEL.requests[asked + 1].messages if message.role == "tool"]
    assert not [result for result in results if "a run makes at most" in result or "only tools" in result]
    # Reader answered in a run of its own, in its voice, with Dot's instructions and no tool beyond its own.
    readers: ChatRequest = MODEL.requests[asked + 2]
    assert _system(readers).startswith("You are Reader, an agent Dot made: Reads the sources.")
    assert "Dot's instructions to you" in _system(readers)
    assert {spec.name for spec in readers.tools} <= {"read_file", *AGENT_CORE_TOOLS}
    (child,) = await runtime.store.list_child_runs(builder)
    assert (child.agent_id, child.status, child.result) == (made["Reader"]["id"], "done", "It holds the plan.")

    # A run in another chat is told of the team and sends Writer work by its name.
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            _turn(MESSAGE_AGENT_TOOL, {"agent": "writer", "message": "Write a two-line summary of the plan."}),
            _turn(FINISH_TOOL, {"answer": "Line one. Line two.", "success": True}),
            ScriptedTurn(text="Writer wrote the summary.", calls=()),
        ],
    )
    asked = len(MODEL.requests)
    user: str = await _chat(client, manager, "Get the summary written")
    assert (await runtime.store.get_run(user)).thread_id != (await runtime.store.get_run(builder)).thread_id
    system: str = _system(MODEL.requests[asked])
    assert "  - Reader: Reads the sources" in system and "  - Writer: Writes the summary" in system
    (written,) = await runtime.store.list_child_runs(user)
    assert (written.agent_id, written.status, written.result) == (made["Writer"]["id"], "done", "Line one. Line two.")
    for record in made.values():
        assert (await client.delete(f"/api/agents/{record['id']}")).status_code == 204


async def test_an_agent_of_a_ready_team_hands_its_teammate_a_part_from_its_own_chat(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Item 512: Competitor Watch's chat delegated the Growth team's work to helpers, as its tools named delegate and
    not message_agent. A team's agents can message one another now, and a member's run is told its team, its
    teammates first: Competitor Watch sends Paid Media a part from its own chat."""
    used = await client.post("/api/agent-teams/growth/use")
    assert used.status_code == 201, used.text
    members: dict[str, str] = {record["name"]: record["id"] for record in used.json()["made"]}
    MODEL.script = ScriptedProvider(
        _PROVIDER,
        [
            _turn(MESSAGE_AGENT_TOOL, {"agent": "paid media", "message": "Say how last week's ads did."}),
            _turn(FINISH_TOOL, {"answer": "The ads did well.", "success": True}),
            ScriptedTurn(text="Paid Media says the ads did well.", calls=()),
        ],
    )
    asked: int = len(MODEL.requests)
    started = await client.post(
        "/api/runs",
        json={
            "goal": "How did the ads do?",
            "approvals": "yolo",
            "mode": "chat",
            "agent_id": members["Competitor Watch"],
        },
    )
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run_id)
    first: ChatRequest = MODEL.requests[asked]
    assert MESSAGE_AGENT_TOOL in {spec.name for spec in first.tools}
    system: str = _system(first)
    assert "- You are in the Growth team: your teammates come first" in system
    listed: list[str] = [line for line in system.splitlines() if line.startswith("  - ")]
    assert listed[:3] == [
        f"  - {name} (Growth team): {role}"
        for name, role in (
            ("Paid Media", "Reads the ad results and says what to change"),
            ("Product Performance", "Watches the product's numbers and reports what moved"),
            ("Sales Outbound", "Finds prospects that fit and drafts a first email to each"),
        )
    ], listed
    (child,) = await runtime.store.list_child_runs(run_id)
    assert (child.source, child.agent_id, child.status, child.result) == (
        TEAM_SOURCE,
        members["Paid Media"],
        "done",
        "The ads did well.",
    )
    for agent_id in members.values():
        assert (await client.delete(f"/api/agents/{agent_id}")).status_code == 204


async def test_a_group_chat_hands_every_agent_its_part_at_once_with_the_chats_conversation(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 831: in a chat with a team, the run that leads it says the plan and sends each agent its part in one reply;
    the agents work at once, each reading who is in the chat, its part and the chat's conversation, fenced, and its
    goal is the part alone; the lead ends with the owner's answer."""
    ids: dict[str, str] = {}
    for name, role in (("Planner", "Plans the launch"), ("Writer", "Writes the copy"), ("Auditor", "Checks budgets")):
        made = await client.post(
            "/api/agents",
            json={"name": name, "role": role, "instructions": "", "effort": None, "approvals": None,
                  "tools": ["shell"]},
        )  # fmt: skip
        assert made.status_code == 201, made.text
        ids[name] = made.json()["id"]
    team = await client.post(
        "/api/teams", json={"name": "Launch", "purpose": "Ship the launch", "agents": [ids["Planner"], ids["Writer"]]}
    )
    assert team.status_code == 201, team.text
    plan: ScriptedTurn = ScriptedTurn(
        text="Plan: @Planner sets the dates, @Writer drafts the post.",
        calls=(
            ScriptedCall(tool=MESSAGE_AGENT_TOOL, arguments={"agent": "Planner", "message": "Set the launch dates."}),
            ScriptedCall(tool=MESSAGE_AGENT_TOOL, arguments={"agent": "Writer", "message": "Draft the launch post."}),
            # An agent of the owner's outside the team (the pre-push review): not in the chat, it reads its part alone.
            ScriptedCall(tool=MESSAGE_AGENT_TOOL, arguments={"agent": "Auditor", "message": "Check the budget."}),
        ),
    )
    MODEL.requests.clear()
    goal: str = "Plan the launch of the app"
    lead_answer: str = "Dates are set and the post is drafted."

    async def play_group_turn(request: ChatRequest, sink: DeltaSink) -> ModelReply:
        MODEL.requests.append(request)
        opening: str = next(message.content for message in request.messages if message.role == "user")
        if opening == goal:
            turn: ScriptedTurn = (
                _turn(FINISH_TOOL, {"answer": lead_answer, "success": True})
                if any(message.role == "assistant" for message in request.messages)
                else plan
            )
        else:
            # Peers can receive a message from an agent that finished first and need another finish.
            turn = _turn(FINISH_TOOL, {"answer": "My part is done.", "success": True})
        return await ScriptedProvider(_PROVIDER, [turn]).complete(request, sink)

    monkeypatch.setattr(MODEL, "complete", play_group_turn)
    started = await client.post("/api/runs", json={"goal": goal, "approvals": "yolo", "team_id": team.json()["id"]})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    async with asyncio.timeout(_RUN_WAIT_S):
        lead: RunRecord = await manager.wait(run_id)
        assert (lead.status, lead.result) == ("done", lead_answer)
        for child in await runtime.store.list_child_runs(run_id):
            await manager.wait(child.id)
    # The lead is told the chat is a group chat and how to lead it.
    lead_prompt: str = _system(MODEL.requests[0])
    assert "This chat is a group chat" in lead_prompt and "naming each agent as @Name" in lead_prompt
    children: list[RunRecord] = await runtime.store.list_child_runs(run_id)
    assert sorted((child.agent_id, child.goal, child.status) for child in children) == sorted(
        [
            (ids["Planner"], "Set the launch dates.", "done"),
            (ids["Writer"], "Draft the launch post.", "done"),
            (ids["Auditor"], "Check the budget.", "done"),
        ]
    )
    # Both started before either ended: they worked at once.
    assert max(child.created_at for child in children) < min(child.finished_at or 0.0 for child in children)
    # Each agent read the group, its part and the chat's conversation, fenced.
    every: list[str] = [
        next(message.content for message in request.messages if message.role == "user")
        for request in MODEL.requests[1:]
        if "This chat is a group chat" not in _system(request)
        and not any(message.role == "assistant" for message in request.messages)
    ]
    assert "Check the budget." in every
    openings: list[str] = [opening for opening in every if opening != "Check the budget."]
    assert len(openings) == 2
    for opening in openings:
        assert opening.startswith('[Group chat "Launch": the owner, Dot, who leads it, and the agents ')
        assert "<group_chat nonce=" in opening and "The owner: Plan the launch of the app" in opening
        assert "Answer as your message to the group" in opening
    assert {("Set the launch dates." in opening, "Draft the launch post." in opening) for opening in openings} == {
        (True, False),
        (False, True),
    }
