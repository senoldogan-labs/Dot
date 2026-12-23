"""Agents (item 86) through the API and the real loop: an agent runs in its own voice, within its own tools, with the
notes and skills it learned (item 94), and its chats stay when it goes; a run makes a lasting teammate; an agent may be
given a tool that joined the registry after the daemon started, and meets the owner once, in its first chat, on its own
reasoning level too. The scripted model answers."""

import asyncio
import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager
from dotagent.agent.playbooks import Playbook, playbook_name, read_meta, write_playbook
from dotagent.agent.review import PlaybookDraft
from dotagent.config import load_config
from dotagent.core.paths import playbooks_dir
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.memory.service import save_memory
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.team import CREATE_AGENT_TOOL, MESSAGE_AGENT_TOOL

pytestmark = pytest.mark.asyncio(loop_scope="module")

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_RUN_WAIT_S: float = 60.0
TOKEN: str = f"MARKER-{secrets.token_hex(8)}"
FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "Two sources.", "success": True}),)
)
NOTE: str = "Primary sources on the matter are listed in the ministry's own register first."
SKILL_KIND: str = "source check"
SKILL_NAME: str = playbook_name(SKILL_KIND)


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
    # Developer mode on (item 3020): the test reads the technical controls as they were before the switch.
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"'
        "\n\n[memory]\nembed_enabled = false\n\n[agent]"
        "\ngoal_mode = false"
        "\n\n[assistant]\ndeveloper_mode = true",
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


def _agent(tools: list[str] | None) -> dict[str, object]:
    return {
        "name": "Scout",
        "role": "Finds and checks sources",
        "instructions": "Prefer primary sources. Say what you could not confirm.",
        "effort": None,
        "approvals": "yolo",
        "tools": tools,
    }


def _skill(agent_id: str) -> Playbook:
    """A learned skill of the agent, as a run of its would have written it."""
    return Playbook(
        name=SKILL_NAME,
        kind=SKILL_KIND,
        host="register.example.gov",
        draft=PlaybookDraft(
            kind=SKILL_KIND,
            description="Look a claim up in the ministry register and quote the entry.",
            when="A goal that asks to check a claim against the register.",
            steps=("Open the register's search.", "Search <claim> and quote the entry."),
            parameters=("<claim>: the claim to check",),
        ),
        run_id="run-earlier",
        agent_id=agent_id,
        goal="Check the claim",
        written_at=time.time(),
        acting_steps=4,
        tainted=False,
    )


def _handed(request: ChatRequest) -> str:
    """Everything the model was handed: the instructions and the messages. A note recalled for a goal stands under
    the goal, not in the instructions (item 404), so a test of what a run was told reads both."""
    return "\n".join(message.content for message in request.messages)


def _system_prompt(request: ChatRequest) -> str:
    return next(message.content for message in request.messages if message.role == "system")


async def _finished(client: httpx.AsyncClient, manager: RunManager, body: dict[str, object]) -> str:
    """Start a run through the API with ``body`` and wait for its end; its id."""
    started = await client.post("/api/runs", json=body)
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run_id)
    return run_id


async def test_an_agent_is_made_runs_in_its_own_voice_and_bounds_and_leaves_its_chats_to_dot(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    refused = await client.post("/api/agents", json=_agent(["no_such_tool"]))
    assert refused.status_code == 422, refused.text
    # The agent may read skills too, so its runs are offered its own learned skill under Skills (item 94).
    made = await client.post("/api/agents", json=_agent(["shell", "skill"]))
    assert made.status_code == 201, made.text
    agent_id: str = made.json()["id"]
    listed = await client.get("/api/agents")
    assert [row["record"]["id"] for row in listed.json()] == ["dot", agent_id]
    assert listed.json()[1]["latest"] is None
    for forbidden in (client.put("/api/agents/dot", json=_agent([])), client.delete("/api/agents/dot")):
        answer = await forbidden
        assert answer.status_code == 422, answer.text

    MODEL.script = ScriptedProvider(_PROVIDER, [FINISH])
    started = await client.post("/api/runs", json={"goal": "Find two sources on the matter", "agent_id": agent_id})
    assert started.status_code == 201, started.text
    run_id: str = started.json()["id"]
    assert started.json()["agent_id"] == agent_id
    # The agent's approvals bound the run; its model is the configured one, since the agent names none.
    assert started.json()["approvals"] == "yolo"
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run_id)
    detail = await client.get(f"/api/runs/{run_id}")
    assert detail.json()["run"]["status"] == "done", detail.text
    assert detail.json()["agent"]["name"] == "Scout"
    # The prompt opens in the agent's voice; the tools offered are the one it names and the core ones.
    request: ChatRequest = MODEL.requests[-1]
    system: str = next(message.content for message in request.messages if message.role == "system")
    assert system.startswith("You are Scout, an agent the owner made: Finds and checks sources."), system[:200]
    assert "Prefer primary sources." in system
    offered: set[str] = {spec.name for spec in request.tools}
    assert "shell" in offered and FINISH_TOOL in offered
    assert "fetch" not in offered, offered
    page = await client.get(f"/api/agents/{agent_id}")
    assert [run["id"] for run in page.json()["runs"]] == [run_id]
    # The run's row in the activity wears the agent's face.
    activity = await client.get("/api/activity")
    recent = [row for row in activity.json()["recent"] if row["id"] == run_id]
    assert [row["actor_id"] for row in recent] == [agent_id], activity.text

    # The agent keeps its own (item 94): a note of its run and a skill of its own reach its next run, in the prompt's
    # notes and under Skills, and not Dot's run; its page lists the skill.
    saved = await save_memory(runtime.memory, NOTE, (), run_id, agent_id, None, False)
    note_id: str = saved.record.id
    await asyncio.to_thread(write_playbook, playbooks_dir(), _skill(agent_id))
    MODEL.script = ScriptedProvider(_PROVIDER, [FINISH, FINISH])
    second_id: str = await _finished(client, manager, {"goal": "Find two sources on the matter", "agent_id": agent_id})
    own_handed: str = _handed(MODEL.requests[-1])
    assert NOTE in own_handed and SKILL_NAME in own_handed, own_handed[-1500:]
    # The note comes under the goal and the skill is listed in the instructions (item 404).
    assert NOTE not in _system_prompt(MODEL.requests[-1]) and SKILL_NAME in _system_prompt(MODEL.requests[-1])
    dots_id: str = await _finished(client, manager, {"goal": "Find two sources on the matter"})
    dots_handed: str = _handed(MODEL.requests[-1])
    assert NOTE not in dots_handed and SKILL_NAME not in dots_handed, dots_handed[-1500:]
    page = await client.get(f"/api/agents/{agent_id}")
    learned = page.json()["learned"]
    assert set(learned) == {"skills"}
    assert [(skill["name"], skill["agent_id"], skill["shared"]) for skill in learned["skills"]] == [
        (SKILL_NAME, agent_id, False)
    ]
    assert [run["id"] for run in page.json()["runs"]] == [second_id, run_id]
    assert dots_id != second_id
    # The Memory page names the agent on the note; shared, the skill reaches Dot's run too.
    memories = await client.get("/api/memories")
    assert memories.json()["agents"] == {agent_id: "Scout"}
    assert [note["agent_id"] for note in memories.json()["items"] if note["id"] == note_id] == [agent_id]
    shared = await client.put(f"/api/skills/learned/{SKILL_NAME}", json={"shared": True})
    assert shared.status_code == 200 and shared.json()["items"][0]["shared"] is True, shared.text
    MODEL.script = ScriptedProvider(_PROVIDER, [FINISH])
    await _finished(client, manager, {"goal": "Find two sources on the matter"})
    assert SKILL_NAME in _system_prompt(MODEL.requests[-1]) and NOTE not in _handed(MODEL.requests[-1])

    gone = await client.delete(f"/api/agents/{agent_id}")
    assert gone.status_code == 204, gone.text
    assert (await client.get(f"/api/runs/{run_id}")).json()["run"]["agent_id"] is None
    assert (await client.get(f"/api/agents/{agent_id}")).status_code == 404
    # Its note and its skill stay, as Dot's.
    assert (await runtime.store.get_memory(note_id)).agent_id is None
    assert read_meta(playbooks_dir() / SKILL_NAME).agent_id is None


async def test_a_run_makes_a_lasting_teammate_and_learns_of_it_at_its_next_step(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    make: ScriptedTurn = ScriptedTurn(
        text="",
        calls=(
            ScriptedCall(
                tool=CREATE_AGENT_TOOL,
                arguments={"name": "Pilot", "role": "Writes copy", "instructions": "Be brief.", "tools": ["shell"]},
            ),
        ),
    )
    MODEL.script = ScriptedProvider(_PROVIDER, [make, FINISH])
    run_id: str = await _finished(
        client, manager, {"goal": "Set up a copywriter for the recurring newsletter", "approvals": "yolo"}
    )
    detail = await client.get(f"/api/runs/{run_id}")
    assert detail.json()["run"]["status"] == "done", detail.text
    agents = (await client.get("/api/agents")).json()
    pilot = next(row["record"] for row in agents if row["record"]["name"] == "Pilot")
    assert (pilot["role"], pilot["tools"], pilot["made_by"]) == ("Writes copy", ["shell"], run_id)
    # The first step offered message_agent though the run could make a teammate before it had one; create_agent is in
    # the team's group, off until the task needs it ([agent] tool_surface "grouped"), and the call of it ran all the
    # same and turned the group on for the second step, whose request carries the note of the newcomer.
    first, second = MODEL.requests[-2], MODEL.requests[-1]
    offered: set[str] = {spec.name for spec in first.tools}
    assert MESSAGE_AGENT_TOOL in offered and CREATE_AGENT_TOOL not in offered, offered
    assert CREATE_AGENT_TOOL in {spec.name for spec in second.tools}
    notes: list[str] = [
        message.content
        for message in second.messages
        if isinstance(message.content, str) and "joined the team" in message.content
    ]
    assert notes and "- Pilot: Writes copy" in notes[0], [m.content for m in second.messages][-3:]
    # A second run with the same name is refused and told whom to message instead.
    MODEL.script = ScriptedProvider(_PROVIDER, [make, FINISH])
    again: str = await _finished(client, manager, {"goal": "Set up a copywriter again", "approvals": "yolo"})
    refused = [
        message.content
        for message in MODEL.requests[-1].messages
        if isinstance(message.content, str) and "an agent has that name already" in message.content
    ]
    assert refused, again
    assert len([row for row in (await client.get("/api/agents")).json() if row["record"]["name"] == "Pilot"]) == 1
    # The teammate goes the way any agent goes, so the next test starts with Dot alone.
    assert (await client.delete(f"/api/agents/{pilot['id']}")).status_code == 204


async def test_an_agent_may_be_given_a_tool_that_joined_the_registry_after_the_daemon_started(
    runtime: Runtime, client: httpx.AsyncClient
) -> None:
    """Item 689: an app connected from the Apps page joins the registry (``refresh_mcp_tools``) while the daemon runs;
    its tools are listed and an agent may name them, with no restart."""
    name: str = "mcp__demo__ping"
    refused = await client.post("/api/agents", json=_agent([name]))
    assert refused.status_code == 422, refused.text
    runtime.registry.tools[name] = runtime.registry.tools["shell"]
    try:
        assert name in (await client.get("/api/tools")).json()
        made = await client.post("/api/agents", json=_agent([name]))
        assert made.status_code == 201, made.text
        assert made.json()["tools"] == [name]
        assert (await client.delete(f"/api/agents/{made.json()['id']}")).status_code == 204
    finally:
        del runtime.registry.tools[name]
    assert name not in (await client.get("/api/tools")).json()
    assert (await client.post("/api/agents", json=_agent([name]))).status_code == 422


async def test_an_agent_just_made_meets_the_owner_in_its_first_chat_once(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Item 993, the owner's word of 2026-11-05 on another agent app: an agent named and opened greets the owner in its
    role and asks what they want from it. Its first meeting is a chat run of the agent, in the owner's language, whose
    goal the conversation does not draw as the owner's; an agent that has a chat has met them, and Dot has its own
    first conversation."""
    made = await client.post("/api/agents", json=_agent(None))
    assert made.status_code == 201, made.text
    agent_id: str = made.json()["id"]
    MODEL.script = ScriptedProvider(_PROVIDER, [FINISH])
    met = await client.post(f"/api/agents/{agent_id}/welcome", json={"language": "Turkish"})
    assert met.status_code == 201, met.text
    run = met.json()
    assert (run["agent_id"], run["source"], run["mode"]) == (agent_id, "welcome", "chat")
    assert "Scout, Finds and checks sources" in run["goal"] and "in Turkish" in run["goal"]
    assert "ask_user" not in run["goal"] and "Call no tool" in run["goal"]
    assert run["model"] == runtime.main_model.current()
    # Dot's words around a name and a role a run may have written are no instruction of the owner's (the pre-push
    # review), and the chat is named after the agent.
    assert run["goal"] not in manager.instructions_of(run["id"])
    assert (await runtime.store.get_thread(run["thread_id"])).title == "Scout"
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(run["id"])
    again = await client.post(f"/api/agents/{agent_id}/welcome", json={"language": "Turkish"})
    assert again.status_code == 409, again.text
    assert (await client.post("/api/agents/dot/welcome", json={"language": "Turkish"})).status_code == 422
    assert (await client.post(f"/api/agents/{agent_id}/welcome", json={"language": ""})).status_code == 422
    assert (await client.delete(f"/api/agents/{agent_id}")).status_code == 204


async def test_the_first_meeting_of_an_agent_with_its_own_reasoning_level_still_starts(
    runtime: Runtime, manager: RunManager, client: httpx.AsyncClient
) -> None:
    """Item 1962's review: the meeting runs on the fast model, which need not offer the level the agent was made with,
    so the agent's level is left off it; the agent must greet, not be refused."""
    agent = await runtime.store.create_agent("Scribe", "Writes", "Be brief.", "high", None, (), None, None)
    MODEL.script = ScriptedProvider(_PROVIDER, [FINISH])
    met = await client.post(f"/api/agents/{agent.id}/welcome", json={"language": "Turkish"})
    assert met.status_code == 201, met.text
    async with asyncio.timeout(_RUN_WAIT_S):
        await manager.wait(met.json()["id"])
    assert (await client.delete(f"/api/agents/{agent.id}")).status_code == 204
