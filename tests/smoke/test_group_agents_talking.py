"""The agents of a group chat talk while they work (item 2895): three agents the lead sends their parts at once work
side by side; one writes to another with ``message_agent`` and the other, still at work, reads it before its next step
and reacts to it; an agent that ends says its answer in the group, which the agents still at work read; and the guards
hold: a message that says nothing, a message to an agent that does not work, and more than two to the same agent are
refused, and none of it starts a run.

No network and no model service is used: a scripted model plays the lead and each agent, told apart by the name the
agent's first message gives it. An agent that reacts is a stand-in that works until what it reads holds a marker.
"""

import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Protocol

import pytest
import pytest_asyncio

from dotagent.agent.helper_reports import HELPER_SOURCE
from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.paths import workspace_dir
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import WORKING_STATUSES, AgentRecord, EventRecord, RunRecord, TeamRecord, ThreadRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

WAIT_S: float = 40.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_NAMES: tuple[str, ...] = ("Scout", "Writer", "Editor")


def _turn(tool: str, arguments: dict[str, object]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


def _finish(answer: str) -> ScriptedTurn:
    return _turn("finish", {"answer": answer, "success": True})


def _done(answer: str) -> list[ScriptedTurn]:
    """The end of an agent that may end beside another: told of the other's answer as it finishes, it is asked again."""
    return [_finish(answer), _finish(answer)]


def _shell(command: str) -> ScriptedTurn:
    return _turn("shell", {"command": command})


def _gate(*names: str) -> str:
    """A command that works until every file of ``names`` is in the workspace: it outlives what it has to, however
    slow the machine is."""
    return "; ".join(f"while [ ! -f {name} ]; do sleep 0.05; done" for name in names)


def _tell(agent: str, message: str) -> ScriptedTurn:
    return _turn("message_agent", {"agent": agent, "message": message})


def _send_all() -> ScriptedTurn:
    calls: tuple[ScriptedCall, ...] = tuple(
        ScriptedCall(tool="message_agent", arguments={"agent": name, "message": f"Do the {name} part."})
        for name in _NAMES
    )
    return ScriptedTurn(text="Plan: @Scout finds, @Writer writes, @Editor edits.", calls=calls)


class _Model(Protocol):
    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply: ...


class _Until:
    """An agent that works, a short step at a time, each leaving the file ``at_work`` in the workspace, until what its
    model is shown holds ``marker`` in a message that is not its first, and then answers with ``answer``: it reacts to
    what reached it while it worked."""

    def __init__(self, marker: str, answer: str, at_work: str) -> None:
        self._marker: str = marker
        self._at_work: str = at_work
        self._answer: str = answer
        # Each step differs: the harness stops a run that repeats one step and gets the same result.
        self._steps: int = 0

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        later: str = "\n".join(message.content for message in request.messages if message.role == "user")
        head: str = next((m.content for m in request.messages if m.role == "user"), "")
        self._steps += 1
        waits: ScriptedTurn = _shell(f"touch {self._at_work}; sleep 0.1; echo step {self._steps}")
        turn: ScriptedTurn = _finish(self._answer) if self._marker in later.replace(head, "") else waits
        return await ScriptedProvider(_PROVIDER, [turn]).complete(request, sink)


class _Cast:
    """One model for the lead and for each agent, told apart by the first message a run reads: an agent's starts with
    the group chat's opening, which names it."""

    def __init__(self, lead: Sequence[ScriptedTurn], members: Mapping[str, Sequence[ScriptedTurn] | _Until]) -> None:
        self._lead: ScriptedProvider = ScriptedProvider(_PROVIDER, lead)
        self._members: dict[str, _Model] = {
            name: turns if isinstance(turns, _Until) else ScriptedProvider(_PROVIDER, turns)
            for name, turns in members.items()
        }
        # The system prompts the agents' runs were sent, by agent.
        self.systems: dict[str, list[str]] = {}

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        first: str = next((message.content for message in request.messages if message.role == "user"), "")
        named: re.Match[str] | None = re.search(r"You are (\w+): your answer is your message", first)
        plays: _Model = self._lead if named is None else self._members[named.group(1)]
        if named is not None:
            system: str = next((message.content for message in request.messages if message.role == "system"), "")
            self.systems.setdefault(named.group(1), []).append(system)
        return await plays.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self._lead.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self._lead.list_models()

    async def aclose(self) -> None:
        return None


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(login_env: dict[str, str], cast: _Cast) -> AsyncIterator[tuple[Runtime, RunManager]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, cast)
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _until(check: Callable[[], Awaitable[bool]], what: str) -> None:
    try:
        async with asyncio.timeout(WAIT_S):
            while not await check():  # noqa: ASYNC110 - polls the store, which has nothing to wait on
                await asyncio.sleep(0.05)
    except TimeoutError:
        pytest.fail(f"timed out waiting for: {what}")


async def _team_run(runtime: Runtime, manager: RunManager) -> tuple[RunRecord, dict[str, RunRecord]]:
    """A group chat of Scout, Writer and Editor whose lead sends all three their parts at once, ended: the lead's run
    and the agents' runs by name, once each has ended."""
    agents: list[AgentRecord] = [
        await runtime.store.create_agent(name, f"The {name}", "", None, None, (), None, None) for name in _NAMES
    ]
    team: TeamRecord = await runtime.store.create_team("Desk", "Writes it up", [agent.id for agent in agents], None)
    thread: ThreadRecord = await runtime.store.create_thread("Write it up", UI_SOURCE, team.id)
    lead: RunRecord = await manager.start(
        "Write it up.", "task", SCRIPTED_MODEL, thread.id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    await asyncio.wait_for(manager.wait(lead.id), WAIT_S)
    by_id: dict[str, str] = {agent.id: agent.name for agent in agents}
    started: list[RunRecord] = [run for run in await runtime.store.list_runs(100, None) if run.parent_run_id == lead.id]
    # The lead's calls return once each agent's run has started (item 2893): the agents' runs end after it.
    runs: list[RunRecord] = [await asyncio.wait_for(manager.wait(run.id), WAIT_S) for run in started]
    return lead, {by_id[run.agent_id]: run for run in runs if run.agent_id is not None}


# The lead's runs that read its agents' replies (item 2893: its calls return once each agent's run has started, and
# the replies reach the chat as notes that start the lead's next run): one each at most.
_READ_REPORTS: tuple[ScriptedTurn, ...] = tuple(_finish("Read the replies.") for _ in _NAMES)


async def _runs_started_by_agents(runtime: Runtime) -> list[RunRecord]:
    """Every run of the store once none works, but the lead's runs that read its agents' replies (item 2893): what the
    agents' messages to each other could have started."""
    await _until(lambda: _none_working(runtime), "the lead's runs that read the replies to end")
    return [run for run in await runtime.store.list_runs(100, None) if run.source != HELPER_SOURCE]


async def _run_of(runtime: Runtime, name: str) -> RunRecord | None:
    """The run of the agent ``name``, or ``None`` before it has started."""
    for run in await runtime.store.list_runs(100, None):
        if run.agent_id is not None and (await runtime.store.get_agent(run.agent_id)).name == name:
            return run
    return None


async def _ended(runtime: Runtime, name: str) -> bool:
    run: RunRecord | None = await _run_of(runtime, name)
    return run is not None and run.status not in WORKING_STATUSES


async def _read_by(runtime: Runtime, name: str, text: str) -> bool:
    run: RunRecord | None = await _run_of(runtime, name)
    return run is not None and text in await _thread_text(runtime, run)


async def _team_run_let_go(
    runtime: Runtime, manager: RunManager, check: Callable[[], Awaitable[bool]], what: str, gate: str
) -> tuple[RunRecord, dict[str, RunRecord]]:
    """:func:`_team_run`, with the file ``gate`` put in the workspace once ``check`` holds."""
    async with asyncio.TaskGroup() as group:
        team: asyncio.Task[tuple[RunRecord, dict[str, RunRecord]]] = group.create_task(_team_run(runtime, manager))
        await _until(check, what)
        (workspace_dir() / gate).touch()
    return team.result()


async def _none_working(runtime: Runtime) -> bool:
    return not any(run.status in WORKING_STATUSES for run in await runtime.store.list_runs(100, None))


async def _results(runtime: Runtime, run_id: str) -> list[EventRecord]:
    events: list[EventRecord] = await runtime.store.list_events(run_id, 0, 500)
    return [e for e in events if e.kind == "tool_result" and e.data["tool"] == "message_agent"]


async def _thread_text(runtime: Runtime, run: RunRecord) -> str:
    return "\n".join(message.content for message in await runtime.store.load_messages(run.thread_id, 0))


async def test_an_agent_reacts_to_what_another_wrote_while_both_work_and_no_run_starts(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scout writes the price to Writer in the middle of its work; Writer, which was working on what it could, reads it
    before its next step and answers with it, while Scout still works. The three runs overlapped."""
    # The report grace is not what this checks (item 3985): a moment of it, not the product's two seconds.
    monkeypatch.setattr("dotagent.agent.manager.GROUP_REPORT_GRACE_S", 0.05)
    cast: _Cast = _Cast(
        lead=[_send_all(), _finish("Summary."), *_READ_REPORTS],
        members={
            # Scout writes once the two others are at work, and both it and Editor work until Writer has ended.
            "Scout": [
                _shell(_gate("writer_at_work", "editor_at_work")),
                _tell("Writer", "The price is 42 euro."),
                _shell(_gate("writer_ended")),
                *_done("Scout is done."),
            ],
            "Writer": _Until("The price is 42 euro.", "Writer used 42 euro.", "writer_at_work"),
            "Editor": [_shell(f"touch editor_at_work; {_gate('writer_ended')}"), *_done("Editor is done.")],
        },
    )
    async with _session(login_env, cast) as (runtime, manager):
        _, runs = await _team_run_let_go(
            runtime, manager, lambda: _ended(runtime, "Writer"), "Writer to end", "writer_ended"
        )
        assert len(runs) == 3 and {run.status for run in runs.values()} == {"done"}
        # They overlapped in time: the last started before the first ended.
        assert max(run.created_at for run in runs.values()) < min(run.finished_at or 0.0 for run in runs.values())
        scout, writer = runs["Scout"], runs["Writer"]
        assert writer.result == "Writer used 42 euro."
        # Writer read it mid-run: it ended while Scout still worked, and its thread holds Scout's note.
        assert (writer.finished_at or 0.0) < (scout.finished_at or 0.0)
        text: str = await _thread_text(runtime, writer)
        assert "[group chat] Scout, an agent of the team, wrote to you in the group while you work" in text
        assert "The price is 42 euro." in text
        [told] = await _results(runtime, scout.id)
        assert str(told.data["text"]).startswith("Delivered to Writer, who reads it before its next step.")
        # The note's event says it is an agent's, which asks no model call to give way and no run to start.
        steers: list[EventRecord] = await runtime.store.events_of_kind(writer.id, "steer", 10)
        assert [(e.data.get("of_peer"), e.data.get("reaction")) for e in steers] == [(True, "quiet")]
        assert len(await _runs_started_by_agents(runtime)) == 4
        # An agent is not told to hand parts to a team and wait for replies, which message_agent does not do for it.
        assert cast.systems["Scout"] and all("# Team" not in system for system in cast.systems["Scout"])


async def test_an_agent_that_ends_says_its_answer_to_the_agents_still_at_work(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scout ends with its answer; Editor, still at work and waiting on that result, reads it as a note and answers
    with it, before the lead has Scout's reply as a tool result."""
    # The report grace is not what this checks (item 3985): a moment of it, not the product's two seconds.
    monkeypatch.setattr("dotagent.agent.manager.GROUP_REPORT_GRACE_S", 0.05)
    cast: _Cast = _Cast(
        lead=[_send_all(), _finish("Summary."), *_READ_REPORTS],
        members={
            # Writer ends first, once Editor is at work, and Scout once Editor has read Writer's answer: Editor, which
            # ends once it has the price, holds both.
            "Scout": [_shell(_gate("writer_read")), _finish("Scout: the price is 42 euro.")],
            "Writer": [_shell(_gate("editor_at_work")), _finish("Writer is done.")],
            "Editor": _Until("the price is 42 euro.", "Editor saw 42 euro.", "editor_at_work"),
        },
    )
    async with _session(login_env, cast) as (runtime, manager):
        _, runs = await _team_run_let_go(
            runtime,
            manager,
            lambda: _read_by(runtime, "Editor", "Writer is done."),
            "Editor to read Writer's answer",
            "writer_read",
        )
        assert runs["Editor"].result == "Editor saw 42 euro."
        text: str = await _thread_text(runtime, runs["Editor"])
        assert "[group chat] Scout finished its part and said this in the group." in text
        assert "Scout: the price is 42 euro." in text and "Writer is done." in text


async def test_a_message_that_says_nothing_or_goes_to_an_agent_that_ended_or_past_the_limit_is_refused(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The report grace is not what this checks (item 3985): a moment of it, not the product's two seconds.
    monkeypatch.setattr("dotagent.agent.manager.GROUP_REPORT_GRACE_S", 0.05)
    cast: _Cast = _Cast(
        lead=[_send_all(), _finish("Summary."), *_READ_REPORTS],
        members={
            # Scout writes to Writer while Writer is at work, and to Editor once Editor has ended.
            "Scout": [
                _shell(_gate("writer_at_work")),
                _tell("Writer", "ok, ready"),
                _tell("Writer", "Use column B for the price."),
                _tell("Writer", "And column C for the date."),
                _tell("Writer", "And column D for the unit."),
                _shell(_gate("editor_ended")),
                _tell("Editor", "Check the price in column B."),
                _shell("touch scout_wrote"),
                *_done("Scout is done."),
            ],
            "Writer": [_shell(f"touch writer_at_work; {_gate('scout_wrote')}"), *_done("Writer is done.")],
            "Editor": [_finish("Editor is done.")],
        },
    )
    async with _session(login_env, cast) as (runtime, manager):
        _, runs = await _team_run_let_go(
            runtime, manager, lambda: _ended(runtime, "Editor"), "Editor to end", "editor_ended"
        )
        results: list[str] = [str(e.data["text"]) for e in await _results(runtime, runs["Scout"].id)]
        assert len(results) == 5
        assert "says nothing the other does not know" in results[0]
        assert results[1].startswith("Delivered to Writer") and results[2].startswith("Delivered to Writer")
        assert "you have written to that agent 2 times already" in results[3]
        assert "Editor does not work now" in results[4]
        # What was refused reached nobody, and nothing was started for any of it.
        text: str = await _thread_text(runtime, runs["Writer"])
        assert "column B" in text and "column C" in text
        assert "column D" not in text and text.count("wrote to you in the group while you work") == 2
        assert len(await _runs_started_by_agents(runtime)) == 4
