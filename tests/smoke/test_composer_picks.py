"""The composer's picks (item 318). An MCP server picked for a message is on from its run's first step, and without the
pick its group is off (a grouped run, the fixture MCP server); a picked skill and Plan first follow the owner's words in
the run's first message, while the run's goal stays the owner's words; a queued message keeps its picks; picks a run
cannot start with are refused, and nothing starts; Save skill writes the skill of a run that ended done after fewer
acting steps than a skill needs on its own, and refuses a run with none.

No network and no model service is used: the scripted model plays the runs and answers as the review model too; the
homes are throw-away directories."""

import asyncio
import sys
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from dotagent.agent.manager import RunManager, message_words
from dotagent.agent.picks import PICKS_EVENT
from dotagent.agent.playbooks import playbook_name
from dotagent.agent.review import PLAYBOOK_TOOL
from dotagent.config import AppConfig, McpServerConfig, ToolSurface, load_default_config
from dotagent.core.paths import playbooks_dir
from dotagent.core.types import FrozenModel, JsonObject
from dotagent.evals import EVAL_SOURCE
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.store.models import NO_PICKS, EventRecord, QueuedMessage, RunPicks, RunRecord
from dotagent.tools.meta import FINISH_TOOL
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

FIXTURE: Path = Path(__file__).resolve().parent.parent / "fixtures" / "mcp_fixture_server.py"
SERVER: str = "fixture"
GROUP: str = f"mcp__{SERVER}"
SKILL_NAME: str = "weekly-report"
SKILL_STEPS: str = "MARKER-weekly-report-steps: one line a project, the late ones first."
SKILL: str = (
    f'---\nname: {SKILL_NAME}\ndescription: "Write the weekly report as the owner likes it."\n---\n'
    f"# The weekly report\n\n{SKILL_STEPS}\n"
)
GOAL: str = "Add two and three, then tell me the sum."
KIND: str = "Add two numbers"
# A source of the owner's own: an eval's run gives no skill.
SOURCE: str = "test"
# One of Zen's free models, whose run is OpenCode's own agent (item 283); no OpenCode is started, since it is refused.
OPENCODE_MODEL: str = "opencode:big-pickle"
TOKEN: str = "composer-picks-test-token"
WAIT_S: float = 60.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_MAX_EVENTS: int = 10_000


class RecordingProvider:
    """The scripted model, keeping every request it is sent."""

    def __init__(self, script: ScriptedProvider) -> None:
        self._script: ScriptedProvider = script
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return self._script.name

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        return await self._script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self._script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self._script.list_models()

    async def aclose(self) -> None:
        await self._script.aclose()


class Played(FrozenModel):
    """A run that is over: its record, the requests of its steps, its tool_groups events and its picks events."""

    record: RunRecord
    steps: tuple[ChatRequest, ...]
    groups: tuple[JsonObject, ...]
    picks: tuple[JsonObject, ...]


def _turn(*calls: ScriptedCall) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=calls)


DONE: ScriptedTurn = _turn(ScriptedCall(tool=FINISH_TOOL, arguments={"answer": "The sum is 5.", "success": True}))
# The write and its read back in one step, as a run must look before it ends done (item 2096).
WRITE: ScriptedTurn = _turn(
    ScriptedCall(tool="write_file", arguments={"path": "sum.txt", "content": "5\n"}),
    ScriptedCall(tool="read_file", arguments={"path": "sum.txt"}),
)
# The skill writer's answer, as the review model gives it.
SKILL_WRITTEN: ScriptedTurn = _turn(
    ScriptedCall(
        tool=PLAYBOOK_TOOL,
        arguments={
            "kind": KIND,
            "description": "Add two numbers and keep the sum in a file.",
            "when": "A goal that asks for a sum to keep.",
            "steps": ["Write the sum of <a> and <b> to <file> with write_file."],
            "parameters": ["<a>, <b>: the numbers", "<file>: the file's path"],
        },
    )
)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


def _config(surface: ToolSurface) -> AppConfig:
    """An eval run's configuration with its tools offered as ``surface`` says, the fixture MCP server and the scripted
    model as the review model too."""
    config: AppConfig = eval_config(load_default_config())
    return config.model_copy(
        update={
            "agent": config.agent.model_copy(update={"tool_surface": surface}),
            "models": config.models.model_copy(update={"main": SCRIPTED_MODEL}),
            "mcp": [McpServerConfig(name=SERVER, command=sys.executable, args=[str(FIXTURE)])],
            # Developer mode on (item 3020): the test reads the technical controls as they were before the switch.
            "assistant": config.assistant.model_copy(update={"developer_mode": True}),
        }
    )


def _write_skill(home: Path) -> None:
    folder: Path = home / "skills" / SKILL_NAME
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(SKILL, encoding="utf-8")


@asynccontextmanager
async def _daemon(
    login_env: dict[str, str], config: AppConfig, turns: Sequence[ScriptedTurn]
) -> AsyncIterator[tuple[Runtime, RunManager, RecordingProvider]]:
    """The daemon's runtime and run manager in the home of the environment, whose model plays ``turns``."""
    runtime: Runtime = await open_runtime(config, login_env)
    try:
        model: RecordingProvider = RecordingProvider(ScriptedProvider(_PROVIDER, list(turns)))
        await runtime.router.register(_PROVIDER, model)
        manager: RunManager = RunManager(runtime)
        try:
            yield runtime, manager, model
        finally:
            await manager.shutdown()
    finally:
        await close_runtime(runtime)


def _context(runtime: Runtime, manager: RunManager, port: int, stopping: asyncio.Event) -> ServerContext:
    return ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=port,
        started_at=time.time(),
        stopping=stopping,
    )


@asynccontextmanager
async def _client(runtime: Runtime, manager: RunManager) -> AsyncIterator[httpx.AsyncClient]:
    """The daemon's API, in this process."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(_context(runtime, manager, 8765, asyncio.Event()))),
        base_url="http://127.0.0.1:8765",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        yield client


def _kind(events: Sequence[EventRecord], kind: str) -> tuple[JsonObject, ...]:
    return tuple(event.data for event in events if event.kind == kind)


async def _ended(runtime: Runtime, manager: RunManager, model: RecordingProvider, run_id: str, asked: int) -> Played:
    """The run ``run_id`` once it is over, with the requests its model was sent after the first ``asked``."""
    async with asyncio.timeout(WAIT_S):
        record: RunRecord = await manager.wait(run_id)
    events: list[EventRecord] = await runtime.store.list_events(run_id, 0, _MAX_EVENTS)
    return Played(
        record=record,
        steps=tuple(request for request in model.requests[asked:] if request.session_key == record.thread_id),
        groups=_kind(events, "tool_groups"),
        picks=_kind(events, PICKS_EVENT),
    )


async def _play(
    runtime: Runtime, manager: RunManager, model: RecordingProvider, picks: RunPicks, source: str, approvals: str
) -> Played:
    """``GOAL`` as a task run in a chat of its own, sent with ``picks``, once it is over."""
    asked: int = len(model.requests)
    run: RunRecord = await manager.start_picked(
        GOAL,
        "task",
        SCRIPTED_MODEL,
        None,
        source,
        None,
        None,
        "standard",
        None,
        approvals,
        False,
        (),
        picks,
        owner_words=message_words(GOAL, source),
    )
    return await _ended(runtime, manager, model, run.id, asked)


def _named(event: JsonObject, key: str) -> list[str]:
    value: object = event[key]
    assert isinstance(value, list), event
    return [str(name) for name in value]


def _opening(played: Played) -> str:
    """The owner's message as the run's first request gave it to the model."""
    content: object = next(message for message in played.steps[0].messages if message.role == "user").content
    assert isinstance(content, str), content
    return content


async def test_a_picked_server_is_on_from_the_first_step_and_without_the_pick_its_group_is_off(
    login_env: dict[str, str],
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, _config("grouped"), [DONE, DONE]) as (runtime, manager, model):
            picked: Played = await _play(
                runtime, manager, model, RunPicks(plugins=(SERVER,), skills=(), plan_first=False), EVAL_SOURCE, "ask"
            )
            plain: Played = await _play(runtime, manager, model, NO_PICKS, EVAL_SOURCE, "ask")
    assert (picked.record.status, plain.record.status) == ("done", "done")
    # The server's group is the run's either way: with the pick it is on from step 0, without it off.
    assert GROUP in _named(picked.groups[0], "on"), picked.groups[0]
    assert GROUP in _named(plain.groups[0], "off"), plain.groups[0]
    assert f"{GROUP}__add" in [spec.name for spec in picked.steps[0].tools]
    assert not [spec.name for spec in plain.steps[0].tools if spec.name.startswith(f"{GROUP}__")]
    # The first message is the owner's words, then the pick; the run's goal stays the owner's words.
    assert _opening(picked) == (
        f"{GOAL}\n\n{_what_the_chips_are(f'the connected app (MCP server) {SERVER}')}\n\n[Picked in the composer] The "
        f"owner picked the MCP servers {SERVER} for this message: use their tools ({GROUP}__…) for it where they fit."
    )
    assert _opening(plain) == GOAL
    assert picked.record.goal == GOAL
    assert list(picked.picks) == [{"plugins": [SERVER], "skills": [], "plan_first": False, "accounts": []}]
    assert plain.picks == ()


def _what_the_chips_are(things: str) -> str:
    """The line that tells the model what the chips of the message are (item 947)."""
    return (
        f"[Picked in the composer] The owner's message carries these picks, shown as chips before its words: {things}. "
        "When the message says this, these, it or them, or speaks of a plugin, an app, an account or a skill without "
        "naming it, it means them, whatever it calls them; answer about them."
    )


async def test_a_picked_skill_and_plan_first_follow_the_owners_words_in_the_first_message(
    login_env: dict[str, str],
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        _write_skill(home)
        async with _daemon(login_env, _config("full"), [DONE]) as (runtime, manager, model):
            played: Played = await _play(
                runtime, manager, model, RunPicks(plugins=(), skills=(SKILL_NAME,), plan_first=True), UI_SOURCE, "ask"
            )
    assert played.record.status == "done"
    assert played.record.goal == GOAL
    words, chips, plan, skills, skill = _opening(played).split("\n\n", 4)
    assert words == GOAL
    assert chips == _what_the_chips_are(f"the skill {SKILL_NAME}")
    assert plan == (
        "[Picked in the composer] Plan first: before you change anything, write your plan with update_plan, then ask "
        "the owner with ask_user, with wait, whether to go ahead, and act only once they agree."
    )
    assert skills == "[Picked in the composer] The owner picked the skills below for this message."
    # The skill as the skill tool gives it: what it is and where, then its instructions inside their fence.
    assert skill.startswith(f"Skill {SKILL_NAME} (home), folder "), skill
    assert f'name="{SKILL_NAME}" version="' in skill and SKILL_STEPS in skill, skill
    assert list(played.picks) == [{"plugins": [], "skills": [SKILL_NAME], "plan_first": True, "accounts": []}]


async def _following(runtime: Runtime, run: RunRecord) -> RunRecord:
    """The run that followed ``run`` in its chat, once there is one."""
    deadline: float = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        newest: list[RunRecord] = await runtime.store.list_runs(1, run.thread_id)
        if newest and newest[0].id != run.id:
            return newest[0]
        await asyncio.sleep(0.05)
    raise AssertionError(f"no run followed {run.id} in {WAIT_S} s")


async def test_a_queued_message_keeps_its_picks(login_env: dict[str, str]) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with _daemon(login_env, _config("grouped"), [DONE, DONE]) as (runtime, manager, model):
            first: Played = await _play(runtime, manager, model, NO_PICKS, EVAL_SOURCE, "ask")
            asked: int = len(model.requests)
            await manager.queue(
                first.record.thread_id,
                GOAL,
                (),
                "task",
                SCRIPTED_MODEL,
                None,
                "standard",
                None,
                RunPicks(plugins=(SERVER,), skills=(), plan_first=False),
                "ask",
                False,
                None,
                EVAL_SOURCE,
            )
            # With no run at work in the chat, the message starts at once as its next run, with the server on.
            following: RunRecord = await _following(runtime, first.record)
            played: Played = await _ended(runtime, manager, model, following.id, asked)
    assert GROUP in _named(first.groups[0], "off"), first.groups[0]
    assert played.record.status == "done"
    assert GROUP in _named(played.groups[0], "on"), played.groups[0]
    assert list(played.picks) == [{"plugins": [SERVER], "skills": [], "plan_first": False, "accounts": []}]


async def test_picks_a_run_cannot_start_with_are_refused_and_nothing_starts(login_env: dict[str, str]) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _daemon(login_env, _config("full"), [DONE, DONE]) as (runtime, manager, model),
            _client(runtime, manager) as client,
        ):
            bounded: httpx.Response = await client.post(
                "/api/agents",
                json={
                    "name": "Note keeper",
                    "role": "Keeps notes",
                    "instructions": "",
                    "effort": None,
                    "approvals": None,
                    "tools": ["memory"],
                },
            )
            assert bounded.status_code == 201, bounded.text
            refused: dict[str, tuple[JsonObject, str]] = {
                "a server that is not connected": (
                    {"plugins": ["nowhere"]},
                    f"the MCP server nowhere is not connected (the servers connected now: {SERVER}); Settings › "
                    "Connect apps says why",
                ),
                "a skill not offered": ({"skills": ["nope"]}, "no skill offered to this run is called nope"),
                "Plan first in yolo": (
                    {"plan_first": True, "approvals": "yolo"},
                    "Plan first asks the owner before the run acts, and this run cannot ask (a yolo run is not asked)",
                ),
                "Plan first in a chat": (
                    {"plan_first": True, "mode": "chat"},
                    "Plan first is for task and research runs: a chat changes nothing",
                ),
                "picks on one of OpenCode's models": (
                    {"plugins": [SERVER], "model": OPENCODE_MODEL},
                    f"{OPENCODE_MODEL} works as OpenCode's own agent, which takes no plugins, skills or Plan first",
                ),
            }
            for case, (fields, says) in refused.items():
                answer: httpx.Response = await client.post(
                    "/api/runs", json={"goal": GOAL, "model": SCRIPTED_MODEL, **fields}
                )
                assert answer.status_code == 422, (case, answer.text)
                assert says in answer.text, (case, answer.text)
            assert await runtime.store.list_runs(10, None) == []
            # A server the owner picks for a message to an agent is open to its run, whatever the agent's tools (item
            # 415): before, it was refused as "not connected".
            for_agent: httpx.Response = await client.post(
                "/api/runs",
                json={"goal": GOAL, "model": SCRIPTED_MODEL, "plugins": [SERVER], "agent_id": bounded.json()["id"]},
            )
            assert for_agent.status_code == 201, for_agent.text
            by_agent: Played = await _ended(runtime, manager, model, for_agent.json()["id"], 0)
            assert f"{GROUP}__add" in [spec.name for spec in by_agent.steps[0].tools]
            assert "memory" in [spec.name for spec in by_agent.steps[0].tools]
            assert "write_file" not in [spec.name for spec in by_agent.steps[0].tools]
            # Picks the run can start with start it.
            started: httpx.Response = await client.post(
                "/api/runs", json={"goal": GOAL, "model": SCRIPTED_MODEL, "plugins": [SERVER]}
            )
            assert started.status_code == 201, started.text
            played: Played = await _ended(runtime, manager, model, started.json()["id"], 0)
            # A queued message with picks is not steered into a run at work, which could not take them: it stays.
            queued: QueuedMessage = await runtime.store.add_queued(
                played.record.thread_id,
                GOAL,
                (),
                "task",
                None,
                None,
                "standard",
                None,
                RunPicks(plugins=(SERVER,), skills=(), plan_first=False),
                None,
                None,
                None,
                SOURCE,
            )
            steered: httpx.Response = await client.post(f"/api/queue/{queued.id}/steer")
            left: list[QueuedMessage] = await runtime.store.list_queued(played.record.thread_id)
    assert played.record.status == "done"
    assert list(played.picks) == [{"plugins": [SERVER], "skills": [], "plan_first": False, "accounts": []}]
    assert steered.status_code == 422, steered.text
    assert "starts a run of its own, since the run at work cannot take them" in steered.text, steered.text
    assert [message.id for message in left] == [queued.id]


async def test_save_skill_writes_the_skill_of_a_run_that_ended_done_and_refuses_one_with_no_acting_step(
    login_env: dict[str, str],
) -> None:
    with scratch_home() as home, eval_environment(home, {}):
        async with (
            _daemon(login_env, _config("full"), [WRITE, DONE, SKILL_WRITTEN, DONE]) as (runtime, manager, model),
            _client(runtime, manager) as client,
        ):
            # No run writes a skill by itself: only the owner's word saves one.
            acted: Played = await _play(runtime, manager, model, NO_PICKS, SOURCE, "ask")
            assert not playbooks_dir().exists() or not any(playbooks_dir().iterdir())
            saved: httpx.Response = await client.post(f"/api/runs/{acted.record.id}/skill")
            assert saved.status_code == 201, saved.text
            assert saved.json() == {"name": playbook_name(KIND), "updated": False}
            assert (playbooks_dir() / playbook_name(KIND) / "SKILL.md").is_file()
            idle: Played = await _play(runtime, manager, model, NO_PICKS, SOURCE, "ask")
            refused: httpx.Response = await client.post(f"/api/runs/{idle.record.id}/skill")
            assert refused.status_code == 422, refused.text
            assert "it took no acting step, so it did nothing a skill could repeat" in refused.text
    assert (acted.record.status, idle.record.status) == ("done", "done")
