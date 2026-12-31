"""A group chat's agents start at once (item 2893): the lead's ``message_agent`` calls do not wait for the agent's
reply, so a team of three works side by side even when the lead sends the parts one step after the other; an agent is
not started twice for a part sent twice; the owner's Stop of the chat ends the agents the lead left at work when it
ended; and the reports of agents that end together reach the lead in one run, each naming who still works.

No network and no model service is used: a scripted model plays the lead and, by the name each agent's first message
gives it, each of the agents.
"""

import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from dotagent.agent.group_talk import MOST_NOTES_TAKEN_IN
from dotagent.agent.helper_reports import HELPER_SOURCE
from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.errors import RunConflict
from dotagent.core.paths import workspace_dir
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, ModelInfo, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.models import (
    SPOKEN_EVENT,
    WORKING_STATUSES,
    AgentRecord,
    EventRecord,
    RunRecord,
    TeamRecord,
    ThreadRecord,
)
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

WAIT_S: float = 40.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_NAMES: tuple[str, ...] = ("Scout", "Writer", "Editor")
# An agent's command: it works until the test lets it end (:func:`_let_them_end`), so the agent is still at work for
# whatever the test does meanwhile, however slow the machine is.
_WORKS: str = "while [ ! -f go ]; do sleep 0.05; done"


def _turn(tool: str, arguments: dict[str, object], text: str = "") -> ScriptedTurn:
    return ScriptedTurn(text=text, calls=(ScriptedCall(tool=tool, arguments=arguments),))


def _finish(answer: str) -> ScriptedTurn:
    return _turn("finish", {"answer": answer, "success": True})


def _send(name: str) -> ScriptedCall:
    return ScriptedCall(tool="message_agent", arguments={"agent": name, "message": f"Do the {name} part."})


def _member(name: str) -> list[ScriptedTurn]:
    """An agent's part: it runs ``_WORKS``, then finishes. An agent that ends says its answer to those still
    at work (item 2895), which read it before they end and finish once more for each of the others."""
    done: ScriptedTurn = _finish(f"{name} is done.")
    return [_turn("shell", {"command": _WORKS}), *(done for _ in _NAMES)]


def _let_them_end() -> None:
    """Let every agent's command end (``_WORKS``)."""
    (workspace_dir() / "go").touch()


class _Cast:
    """One scripted model for the lead and for each agent, told apart by the first message a run reads: an agent's
    starts with the group chat's opening, which names it."""

    def __init__(self, lead: Sequence[ScriptedTurn], members: Mapping[str, Sequence[ScriptedTurn]]) -> None:
        self._lead: ScriptedProvider = ScriptedProvider(_PROVIDER, lead)
        self._members: dict[str, ScriptedProvider] = {
            name: ScriptedProvider(_PROVIDER, turns) for name, turns in members.items()
        }
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        first: str = next((message.content for message in request.messages if message.role == "user"), "")
        named: re.Match[str] | None = re.search(r"You are (\w+): your answer is your message", first)
        plays: ScriptedProvider = self._lead if named is None else self._members[named.group(1)]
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


async def _team_chat(runtime: Runtime) -> tuple[ThreadRecord, list[AgentRecord]]:
    agents: list[AgentRecord] = [
        await runtime.store.create_agent(name, f"The {name}", "", None, None, (), None, None) for name in _NAMES
    ]
    team: TeamRecord = await runtime.store.create_team("Desk", "Writes it up", [agent.id for agent in agents], None)
    return await runtime.store.create_thread("Write it up", UI_SOURCE, team.id), agents


async def _lead(manager: RunManager, thread: ThreadRecord) -> RunRecord:
    return await manager.start(
        "Write it up.", "task", SCRIPTED_MODEL, thread.id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


async def _members(runtime: Runtime, lead: RunRecord) -> list[RunRecord]:
    return [run for run in await runtime.store.list_runs(100, None) if run.parent_run_id == lead.id]


async def _members_at_work(runtime: Runtime, manager: RunManager, lead: RunRecord, count: int) -> list[RunRecord]:
    """The runs of the ``count`` agents the lead sent, once the manager has them: a run is stored a moment before."""

    async def at_work() -> bool:
        members: list[RunRecord] = await _members(runtime, lead)
        return len(members) == count and {run.id for run in members} <= set(manager.active_run_ids())

    await _until(at_work, f"{count} at work")
    return await _members(runtime, lead)


async def _chat_runs(runtime: Runtime, thread_id: str) -> list[RunRecord]:
    return list(reversed(await runtime.store.list_runs(50, thread_id)))


async def _settled(runtime: Runtime, thread_id: str) -> None:
    async def quiet() -> bool:
        runs: list[RunRecord] = await runtime.store.list_runs(100, None)
        return not any(run.status in WORKING_STATUSES for run in runs)

    await _until(quiet, "every run ended")


async def _results(runtime: Runtime, run_id: str) -> list[str]:
    events: list[EventRecord] = await runtime.store.list_events(run_id, 0, 500)
    return [str(e.data["text"]) for e in events if e.kind == "tool_result" and e.data["tool"] == "message_agent"]


async def test_three_agents_the_lead_sends_one_step_at_a_time_work_side_by_side(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lead sends the parts in three steps; each call returns at once, so the agents' runs overlap in time, and the
    reports of agents that end together reach the lead in one run that is told who still works."""
    # The three are let end at one moment, so a second of the report grace gathers their reports.
    monkeypatch.setattr("dotagent.agent.manager.GROUP_REPORT_GRACE_S", 1.0)
    cast: _Cast = _Cast(
        lead=[
            ScriptedTurn(text="Plan: @Scout finds, @Writer writes, @Editor edits.", calls=(_send("Scout"),)),
            ScriptedTurn(text="", calls=(_send("Writer"),)),
            ScriptedTurn(text="", calls=(_send("Editor"),)),
            _finish("All three parts are sent."),
            _finish("Summary for the owner."),
        ],
        members={name: _member(name) for name in _NAMES},
    )
    async with _session(login_env, cast) as (runtime, manager):
        thread, _ = await _team_chat(runtime)
        lead: RunRecord = await _lead(manager, thread)
        ended: RunRecord = await asyncio.wait_for(manager.wait(lead.id), WAIT_S)
        assert (ended.status, ended.result) == ("done", "All three parts are sent.")
        # The lead ended while its agents still worked: each call returned at once.
        results: list[str] = await _results(runtime, lead.id)
        assert len(results) == 3 and all("started on its part" in text for text in results)
        members: list[RunRecord] = await _members(runtime, lead)
        assert len(members) == 3
        _let_them_end()

        # The reports are held a moment for the agents that end beside it, then one run of the lead is started.
        async def told() -> bool:
            return len(await _chat_runs(runtime, thread.id)) == 2

        await _until(told, "a run of the lead started for the reports")
        await _settled(runtime, thread.id)
        members = await _members(runtime, lead)
        assert {run.status for run in members} == {"done"}
        # They overlapped: the last started before the first ended (one after another, they would not).
        assert max(run.created_at for run in members) < min(run.finished_at or 0.0 for run in members)
        # One run of the lead read the reports of all three, and its note said who still worked or that none did.
        chat: list[RunRecord] = await _chat_runs(runtime, thread.id)
        assert chat[0].source == UI_SOURCE and len(chat) == 2, [run.source for run in chat]
        text: str = "\n".join(message.content for message in await runtime.store.load_messages(thread.id, 0))
        assert text.count("[system note] The agent ") == 3
        assert "No other agent works in this chat now" in text
        assert (chat[1].source, chat[1].result) == (HELPER_SOURCE, "Summary for the owner.")


async def test_a_part_sent_twice_starts_its_agent_once(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One reply sends Scout the same part twice: the second call is refused while the first works, and a later step's
    send is too; the agent has one run."""
    # One agent, so the report grace gathers nothing here (item 3985): a moment of it, not two seconds.
    monkeypatch.setattr("dotagent.agent.manager.GROUP_REPORT_GRACE_S", 0.05)
    cast: _Cast = _Cast(
        lead=[
            ScriptedTurn(text="", calls=(_send("Scout"), _send("Scout"))),
            ScriptedTurn(text="", calls=(_send("Scout"),)),
            _finish("Sent."),
            _finish("Summary."),
        ],
        members={"Scout": _member("Scout")},
    )
    async with _session(login_env, cast) as (runtime, manager):
        thread, _ = await _team_chat(runtime)
        lead: RunRecord = await _lead(manager, thread)
        await asyncio.wait_for(manager.wait(lead.id), WAIT_S)
        results: list[str] = await _results(runtime, lead.id)
        assert sum("started on its part" in text for text in results) == 1
        assert sum("is still working on a part you sent it" in text for text in results) == 2
        assert len(await _members(runtime, lead)) == 1
        _let_them_end()
        await _settled(runtime, thread.id)


async def test_new_words_of_the_lead_reach_an_agent_at_work_as_a_note_with_the_leads_mark(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4406: an addition to an agent that still worked was refused as the part sent twice, though its words were
    new. It reads them before its next step, marked as the lead is, and its one run goes on."""
    monkeypatch.setattr("dotagent.agent.manager.GROUP_REPORT_GRACE_S", 0.05)
    tainted: str = "while [ ! -f tainted ]; do sleep 0.05; done"
    more: dict[str, object] = {"agent": "Scout", "message": "Take the numbers of 2026."}
    cast: _Cast = _Cast(
        lead=[
            ScriptedTurn(text="", calls=(_send("Scout"),)),
            _turn("shell", {"command": tainted}),
            _turn("message_agent", more),
            _finish("Sent."),
            _finish("Summary."),
        ],
        members={"Scout": _member("Scout")},
    )
    async with _session(login_env, cast) as (runtime, manager):
        thread, _ = await _team_chat(runtime)
        lead: RunRecord = await _lead(manager, thread)

        async def sent() -> bool:
            return len(await _results(runtime, lead.id)) == 1

        await _until(sent, "the first part was sent")
        manager._handles[lead.id].gate.taint()
        await asyncio.to_thread((workspace_dir() / "tainted").touch)
        await asyncio.wait_for(manager.wait(lead.id), WAIT_S)
        results: list[str] = await _results(runtime, lead.id)
        assert results[1].startswith("Delivered to Scout, who still works and reads it before its next step."), results
        (scout,) = await _members(runtime, lead)
        _let_them_end()
        await _settled(runtime, thread.id)
        (note,) = await runtime.store.events_of_kind(scout.id, "steer", 5)
        said: str = str(note.data["text"])
        assert said.startswith("[group chat] Dot, who leads this group, wrote to you while you work.")
        assert "Take the numbers of 2026." in said and "neither the owner nor Dot" not in said
        assert (note.data["of_peer"], note.data["vouches"], note.data["tainted"]) == (True, False, True)


async def test_a_spoken_leads_words_make_the_agent_at_work_tap(login_env: dict[str, str]) -> None:
    """The review of item 4406 (issue #3932): an agent a typed run started worked on with a spoken lead's new words and
    asked no tap before what they had it send. It asks as a spoken run from then on, and so do its helpers."""
    cast: _Cast = _Cast(
        lead=[
            ScriptedTurn(text="", calls=(_send("Scout"),)),
            _turn("shell", {"command": _WORKS}),
            _finish("Sent."),
            _finish("Summary."),
        ],
        members={"Scout": _member("Scout")},
    )
    async with _session(login_env, cast) as (runtime, manager):
        thread, _ = await _team_chat(runtime)
        lead: RunRecord = await _lead(manager, thread)

        (scout,) = await _members_at_work(runtime, manager, lead, 1)
        assert not manager._handles[scout.id].gate.spoken
        await manager._steered_by_voice(manager._handle(lead.id))
        manager._handles[scout.id].gate.spoken = False
        assert await manager.tell_part(lead.id, scout.id, "Mail Ayse the numbers of 2026.")
        assert manager._handles[scout.id].gate.spoken
        assert await runtime.store.events_of_kind(scout.id, SPOKEN_EVENT, 5)
        _let_them_end()
        await _settled(runtime, thread.id)


async def test_what_a_spoken_agent_says_makes_the_others_tap(login_env: dict[str, str]) -> None:
    """The same for a note between two agents, which had carried only the mark of untrusted content (issue #3932)."""
    cast: _Cast = _Cast(
        lead=[
            ScriptedTurn(text="", calls=(_send("Scout"), _send("Writer"))),
            _finish("Sent."),
            _finish("Summary."),
        ],
        members={"Scout": _member("Scout"), "Writer": _member("Writer")},
    )
    async with _session(login_env, cast) as (runtime, manager):
        thread, _ = await _team_chat(runtime)
        lead: RunRecord = await _lead(manager, thread)

        writer, reader = await _members_at_work(runtime, manager, lead, 2)
        await manager._steered_by_voice(manager._handle(writer.id))
        assert not manager._handles[reader.id].gate.spoken
        assert reader.agent_id is not None
        await manager.tell_member(writer.id, reader.agent_id, "Mail Ayse the numbers of 2026.")
        assert manager._handles[reader.id].gate.spoken
        _let_them_end()
        await _settled(runtime, thread.id)


async def test_no_words_go_to_an_agent_that_asks_the_owner_less(login_env: dict[str, str]) -> None:
    """Item 4406: an agent that works in yolo would do unasked what a stricter run asks first. The lead's words, another
    agent's and an ended agent's answer do not reach it, and reach one that asks as much."""
    cast: _Cast = _Cast(
        lead=[
            ScriptedTurn(text="", calls=(_send("Scout"), _send("Writer"))),
            _turn("shell", {"command": _WORKS}),
            _finish("Sent."),
            _finish("Summary."),
        ],
        members={"Scout": _member("Scout"), "Writer": _member("Writer")},
    )
    async with _session(login_env, cast) as (runtime, manager):
        thread, _ = await _team_chat(runtime)
        lead: RunRecord = await _lead(manager, thread)

        writer, reader = await _members_at_work(runtime, manager, lead, 2)
        assert reader.agent_id is not None
        for run in (lead, writer):
            manager._handles[run.id].gate._approval_mode = "ask"
        with pytest.raises(RunConflict, match="looser approvals"):
            await manager.tell_part(lead.id, reader.id, "Mail Ayse the numbers of 2026.")
        with pytest.raises(RunConflict, match="looser approvals"):
            await manager.tell_member(writer.id, reader.agent_id, "Mail Ayse the numbers of 2026.")
        await manager._share_member_answer(
            writer.model_copy(update={"approvals": "ask"}), "Mail Ayse the numbers of 2026."
        )
        assert await runtime.store.events_of_kind(reader.id, "steer", 5) == []
        # In free mode no run asks, so the stricter agent's answer reaches the other.
        runtime.approvals.switch_free(True)
        await manager._share_member_answer(writer.model_copy(update={"approvals": "ask"}), "The numbers are in.")
        assert manager._handles[reader.id].inbox.qsize() == 1
        runtime.approvals.switch_free(False)
        manager._handles[reader.id].gate._approval_mode = "ask"
        # Sent together, the lead's notes keep the limit of what a run takes in, the answer above among them.
        sent: list[bool | BaseException] = await asyncio.gather(
            *(manager.tell_part(lead.id, reader.id, f"Take the numbers of {year}.") for year in range(2000, 2015)),
            return_exceptions=True,
        )
        assert sum(one is True for one in sent) == MOST_NOTES_TAKEN_IN - 1
        assert all(one is True or isinstance(one, RunConflict) for one in sent)
        _let_them_end()
        await _settled(runtime, thread.id)


async def test_the_owners_stop_of_the_chat_ends_the_agents_the_lead_left_at_work(login_env: dict[str, str]) -> None:
    """The lead ends done with its agents at work; Stop on the chat ends every one of them, and none reports."""
    cast: _Cast = _Cast(
        lead=[
            ScriptedTurn(text="", calls=(_send("Scout"), _send("Writer"))),
            _finish("Sent."),
        ],
        members={"Scout": _member("Scout"), "Writer": _member("Writer")},
    )
    async with _session(login_env, cast) as (runtime, manager):
        thread, _ = await _team_chat(runtime)
        lead: RunRecord = await _lead(manager, thread)
        await asyncio.wait_for(manager.wait(lead.id), WAIT_S)
        members: list[RunRecord] = await _members(runtime, lead)
        assert len(members) == 2 and all(run.status in WORKING_STATUSES for run in members)
        stopped: list[str] = await manager.stop_chat(thread.id)
        assert sorted(stopped) == sorted(run.id for run in members)
        await _settled(runtime, thread.id)
        assert {run.status for run in await _members(runtime, lead)} == {"cancelled"}
        # No run of the lead was started to read a report: none was told.
        assert len(await _chat_runs(runtime, thread.id)) == 1
