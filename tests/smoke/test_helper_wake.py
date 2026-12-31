"""A run that waits on a helper (item 1351): a message of the owner's ends the wait and the helper goes on in the
background, and its report reaches the chat when it ends, the way the end of a command in the background does (item
229).

The delegate call returns at once with the helper's id and that it works on (the helper is not stopped); the run reads
the owner's message and goes on; the helper's report comes as a note of Dot's to the run at work in the chat, or, with
none, a run is started to read it. A report not yet told when the daemon stops is told when it starts again. A Stop of
the run stops the helpers it let go on, before its own end is stored (item 197).

No network and no model service is used: a scripted model plays the runs, one script for the helpers and one for every
other run (they are told apart by the first words a helper is given).
"""

import asyncio
import re
import shlex
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Literal

import pytest
import pytest_asyncio

from dotagent.agent import manager as manager_module
from dotagent.agent.helper_reports import (
    HELPER_RELEASED_EVENT,
    HELPER_RESUMED_EVENT,
    HELPER_SOURCE,
    DetachedHelper,
    keep_detached,
    kept_detached,
)
from dotagent.agent.loop import AgentRun, RunOutcome
from dotagent.agent.manager import QUEUE_CHANGED_EVENT, RunManager, _HelperNote
from dotagent.agent.plan import PLAN_EVENT, plan_from_event
from dotagent.agent.plan_limit_resumes import PlanLimitResume, put
from dotagent.config import load_default_config
from dotagent.core.errors import ModelUnavailableError, RunConflict, StoreError
from dotagent.core.paths import workspace_dir
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, Message, ModelInfo, ModelReply, user_message
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.server import UI_SOURCE
from dotagent.store.endings import RESULT_RESTARTED, RESULT_SHUTDOWN, RESULT_STOPPED
from dotagent.store.models import (
    WORKING_STATUSES,
    EventRecord,
    RunRecord,
    RunStatus,
    ScheduleCommand,
    ThreadRecord,
)
from dotagent.tools.context import DelegateOutcome
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio(loop_scope="module")

GOAL: str = "Run the plan."
WAIT_S: float = 40.0
_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
# What the goal of every helper starts with: the model told apart by it plays the helper.
_HELPER_GOAL: str = "HELPER-JOB"
_NOTE_OPENING: str = "[system note] A helper that kept working in the background ended."
_CUT_NOTE_OPENING: str = "[system note] A helper that kept working in the background did not fail: a restart of Dot cut"
# A command that works until the test lets it end (:func:`_let_it_end`), so it outlives whatever the test waits for,
# however slow the machine is.
_GATED: str = "while [ ! -f go ]; do sleep 0.05; done"
# How long a test waits to see that something does not happen: what would happen comes at once.
_QUIET_S: float = 0.5


def _turn(tool: str, arguments: dict[str, object]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall(tool=tool, arguments=arguments),))


def _finish(answer: str) -> ScriptedTurn:
    return _turn("finish", {"answer": answer, "success": True})


def _delegate(name: str, **more: object) -> ScriptedCall:
    return ScriptedCall(tool="delegate", arguments={"goal": f"{_HELPER_GOAL} {name}", **more})


def _report(name: str) -> str:
    return f"Report of {name}: all good.\n\nVerification: ran the job, it passed."


class _Roles:
    """Two scripted models behind one name: the helpers' and everyone else's. The runs that are not helpers never ask
    at the same time in these tests, so the order of their turns is the order of their asks."""

    def __init__(self, main: Sequence[ScriptedTurn], helpers: Sequence[ScriptedTurn]) -> None:
        self._main: ScriptedProvider = ScriptedProvider(_PROVIDER, main)
        self._helpers: ScriptedProvider = ScriptedProvider(_PROVIDER, helpers)
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        first: str = next((message.content for message in request.messages if message.role == "user"), "")
        plays: ScriptedProvider = self._helpers if first.startswith(_HELPER_GOAL) else self._main
        return await plays.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self._main.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self._main.list_models()

    async def aclose(self) -> None:
        return None


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def login_env() -> dict[str, str]:
    return await read_login_env(load_default_config().shell.login_env_timeout_s, ())


@asynccontextmanager
async def _session(login_env: dict[str, str], model: _Roles) -> AsyncIterator[tuple[Runtime, RunManager]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await runtime.router.register(_PROVIDER, model)
            manager: RunManager = RunManager(runtime)
            try:
                yield runtime, manager
            finally:
                await manager.shutdown()
        finally:
            await close_runtime(runtime)


async def _until(check: Callable[[], Awaitable[bool]], what: str) -> None:
    """Wait until ``check`` holds; a timeout fails the test, saying what was waited for."""
    try:
        async with asyncio.timeout(WAIT_S):
            while not await check():  # noqa: ASYNC110 - polls the store, which has nothing to wait on
                await asyncio.sleep(0.05)
    except TimeoutError:
        pytest.fail(f"timed out waiting for: {what}")


async def _let_it_end() -> None:
    """The commands ``_GATED`` end now: the file they wait for is there, in the workspace they run in."""
    await asyncio.to_thread((workspace_dir() / "go").touch)


async def _start(manager: RunManager) -> RunRecord:
    return await manager.start(
        GOAL, "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


async def _ended(manager: RunManager, run_id: str) -> RunRecord:
    async with asyncio.timeout(WAIT_S):
        return await manager.wait(run_id)


async def _helpers_of(runtime: Runtime, parent: RunRecord, count: int = 1) -> list[RunRecord]:
    """The runs the run delegated, once ``count`` of them are at work in a tool call: the run that delegated them waits
    on them by then, as a stop that came while it started them is another matter."""
    found: list[RunRecord] = []

    async def there() -> bool:
        found[:] = [run for run in await runtime.store.list_runs(100, None) if run.parent_run_id == parent.id]
        if len(found) < count:
            return False
        return all([await runtime.store.events_of_kind(run.id, "tool_call", 1) for run in found])

    await _until(there, "the helpers started a tool")
    return found


async def _runs_of_chat(runtime: Runtime, thread_id: str) -> list[RunRecord]:
    return list(reversed(await runtime.store.list_runs(50, thread_id)))


async def _thread_text(runtime: Runtime, thread_id: str) -> str:
    return "\n".join(message.content for message in await runtime.store.load_messages(thread_id, 0))


async def _delegate_results(runtime: Runtime, run_id: str) -> list[str]:
    events: list[EventRecord] = await runtime.store.list_events(run_id, 0, 500)
    return [str(e.data["text"]) for e in events if e.kind == "tool_result" and e.data["tool"] == "delegate"]


async def _has_runs(runtime: Runtime, thread_id: str, count: int) -> bool:
    return len(await _runs_of_chat(runtime, thread_id)) >= count


async def _settled(runtime: Runtime, manager: RunManager, thread_id: str) -> None:
    """No run works in the chat, no report waits to be told, none is kept."""

    async def quiet() -> bool:
        working: bool = any(run.status in WORKING_STATUSES for run in await _runs_of_chat(runtime, thread_id))
        return not working and not manager._untold.get(thread_id) and await kept_detached(runtime.store) == []

    await _until(quiet, "the chat settled")


async def test_a_message_ends_the_wait_and_the_helpers_report_starts_a_run_in_the_idle_chat(
    login_env: dict[str, str],
) -> None:
    """The owner writes while the run waits: the delegate call returns, the helper is not stopped, the run reads the
    message and ends; the helper's report, told when it ends, starts a run in the chat that reads it."""
    roles: _Roles = _Roles(
        main=[
            _turn("update_plan", {"steps": [{"text": "Check the thing", "status": "in_progress"}]}),
            ScriptedTurn(text="", calls=(_delegate("one", step=1),)),
            _turn("update_plan", {"steps": [{"text": "Check the thing", "status": "skipped"}]}),
            _finish("Went on after your message."),
            _finish("Told."),
        ],
        helpers=[_turn("shell", {"command": _GATED}), _finish(_report("one"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        async with runtime.bus.subscribe_kinds(frozenset({QUEUE_CHANGED_EVENT})) as feed:
            parent: RunRecord = await _start(manager)
            (helper,) = await _helpers_of(runtime, parent)
            manager.steer(parent.id, "Do not wait for it, just say hi.", ())
            ended: RunRecord = await _ended(manager, parent.id)
            assert (ended.status, ended.result) == ("done", "Went on after your message.")
            # The helper was not stopped by the release: it works on, and the parent's page was told.
            assert (await runtime.store.get_run(helper.id)).status in WORKING_STATUSES
            (released,) = await runtime.store.events_of_kind(parent.id, HELPER_RELEASED_EVENT, 5)
            assert released.data == {"run_id": helper.id, "step": 1, "asked": False}
            [result] = await _delegate_results(runtime, parent.id)
            assert result.startswith(f"Delegated run {helper.id} on {SCRIPTED_MODEL} keeps working in the background.")
            assert "Plan step 1 stays as it is" in result and "Verification" not in result
            # The step is not closed by the release, nor, below, by the report that comes late.
            plans: list[EventRecord] = await runtime.store.events_of_kind(parent.id, PLAN_EVENT, 20)
            assert {step.status for plan in plans for step in plan_from_event(plan).steps} == {"in_progress", "skipped"}
            assert "Do not wait for it" in await _thread_text(runtime, parent.thread_id)
            # Its end starts the run that tells the chat.
            await _let_it_end()
            async with asyncio.timeout(WAIT_S):
                started_id: str = ""
                while started_id == "":
                    change: EventRecord = await feed.queue.get()
                    if change.data["thread_id"] == parent.thread_id and change.data["started_run_id"] is not None:
                        started_id = str(change.data["started_run_id"])
            told: RunRecord = await runtime.store.get_run(started_id)
            assert told.source == HELPER_SOURCE and told.parent_run_id is None
            assert (await _ended(manager, told.id)).status == "done"
        assert (await runtime.store.get_run(helper.id)).status == "done"
        text: str = await _thread_text(runtime, parent.thread_id)
        assert _NOTE_OPENING in text and "Report of one: all good." in text
        # A late report closes no plan step: it says so, and the run marks the step itself.
        assert "so no plan step was marked by it" in text and "stays as it is: read the report" in text
        await _settled(runtime, manager, parent.thread_id)


async def test_a_message_ends_the_wait_on_an_agent_of_the_team_and_the_agent_works_on(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 2263: the owner's message ends a lead's wait on an agent it messaged as it does a delegate's; the agent is
    not stopped and its reply reaches the chat when it ends."""
    roles: _Roles = _Roles(
        main=[
            _turn("message_agent", {"agent": "Scout", "message": f"{_HELPER_GOAL} scout"}),
            _finish("Went on after your message."),
            _finish("Told."),
        ],
        helpers=[_turn("shell", {"command": _GATED}), _finish(_report("lead list"))],
    )
    # An agent's report is held for others of a group chat that end with it; how long is not what is tested here.
    monkeypatch.setattr(manager_module, "GROUP_REPORT_GRACE_S", 0.2)
    async with _session(login_env, roles) as (runtime, manager):
        await runtime.store.create_agent("Scout", "Finds leads", "", None, None, (), None, None)
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        manager.steer(parent.id, "Do not wait for it, just say hi.", ())
        ended: RunRecord = await _ended(manager, parent.id)
        assert (ended.status, ended.result) == ("done", "Went on after your message.")
        assert (await runtime.store.get_run(helper.id)).status in WORKING_STATUSES
        events: list[EventRecord] = await runtime.store.list_events(parent.id, 0, 500)
        [result] = [
            str(e.data["text"]) for e in events if e.kind == "tool_result" and e.data["tool"] == "message_agent"
        ]
        assert result.startswith(f"Scout (run {helper.id}) is still working on its part.")
        assert "do not message it again for the same part" in result
        await _let_it_end()
        await _until(lambda: _has_runs(runtime, parent.thread_id, 2), "the run that reads the agent's reply")
        await _settled(runtime, manager, parent.thread_id)
        # The note names the bot whose reply it is: the report's own words (which name no one) do not.
        text: str = await _thread_text(runtime, parent.thread_id)
        assert re.search(
            rf"Scout \(run {helper.id}\) ended as done after \d+ steps\.\nReport of lead list: all good\.", text
        )


async def test_a_note_of_dot_does_not_end_the_wait_on_an_agent_of_the_team(login_env: dict[str, str]) -> None:
    """Item 2717: only the owner's own words end a lead's wait on an agent it messaged; a note of Dot's from another run
    (a helper's report, a work order, a chat's note) does not, and the lead is not told the owner wrote."""
    roles: _Roles = _Roles(
        main=[_turn("message_agent", {"agent": "Scout", "message": f"{_HELPER_GOAL} scout"}), _finish("Got it.")],
        helpers=[_turn("shell", {"command": _GATED}), _finish(_report("lead list"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        await runtime.store.create_agent("Scout", "Finds leads", "", None, None, (), None, None)
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        manager.note(parent.id, "Another bot's note.", False, None, None)
        await asyncio.sleep(_QUIET_S)
        assert (await runtime.store.get_run(helper.id)).status in WORKING_STATUSES
        assert await runtime.store.events_of_kind(parent.id, HELPER_RELEASED_EVENT, 5) == []
        await _let_it_end()
        ended: RunRecord = await _ended(manager, parent.id)
        assert (ended.status, ended.result) == ("done", "Got it.")
        events: list[EventRecord] = await runtime.store.list_events(parent.id, 0, 500)
        [result] = [
            str(e.data["text"]) for e in events if e.kind == "tool_result" and e.data["tool"] == "message_agent"
        ]
        assert result.startswith(f"Scout (run {helper.id}) ended as done")
        assert "The owner wrote to you" not in result


async def test_a_message_releases_every_delegate_call_of_the_step_together(login_env: dict[str, str]) -> None:
    roles: _Roles = _Roles(
        main=[
            ScriptedTurn(text="", calls=(_delegate("a"), _delegate("b"))),
            _finish("Went on."),
            _finish("Told once."),
            _finish("Told twice."),
        ],
        helpers=[
            _turn("shell", {"command": _GATED}),
            _turn("shell", {"command": _GATED}),
            _finish(_report("a")),
            _finish(_report("b")),
        ],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        helpers: list[RunRecord] = await _helpers_of(runtime, parent, 2)
        manager.steer(parent.id, "Stop waiting.", ())
        assert (await _ended(manager, parent.id)).status == "done"
        results: list[str] = await _delegate_results(runtime, parent.id)
        assert len(results) == 2 and all("keeps working in the background." in text for text in results)
        released: list[EventRecord] = await runtime.store.events_of_kind(parent.id, HELPER_RELEASED_EVENT, 5)
        assert {str(event.data["run_id"]) for event in released} == {helper.id for helper in helpers}
        await _let_it_end()
        await _settled(runtime, manager, parent.thread_id)
        text: str = await _thread_text(runtime, parent.thread_id)
        assert "Report of a: all good." in text and "Report of b: all good." in text
        assert {(await runtime.store.get_run(helper.id)).status for helper in helpers} == {"done"}


async def test_a_helper_started_without_a_wait_reports_to_the_run_that_goes_on_working(
    login_env: dict[str, str],
) -> None:
    """With ``wait`` false the call returns at once; the run is still at work when the helper ends, so the report
    comes to it as a note at its next step, and no run is started."""
    roles: _Roles = _Roles(
        main=[
            ScriptedTurn(text="", calls=(_delegate("quick", wait=False),)),
            _turn("shell", {"command": _GATED}),
            _finish("Read the report."),
        ],
        helpers=[_finish(_report("quick"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)

        async def handed() -> bool:
            return bool(manager._handed.get(parent.id))  # it is there from the start of the run, empty

        await _until(handed, "the report was handed to the run at work")
        await _let_it_end()
        assert (await _ended(manager, parent.id)).status == "done"
        [result] = await _delegate_results(runtime, parent.id)
        assert "keeps working in the background." in result and "You asked for no wait." in result
        assert (await runtime.store.events_of_kind(parent.id, HELPER_RELEASED_EVENT, 5))[0].data["asked"] is True
        assert "Report of quick: all good." in await _thread_text(runtime, parent.thread_id)
        assert [run.id for run in await _runs_of_chat(runtime, parent.thread_id)] == [parent.id]
        # The note is typed (item 1686): a client draws it as Dot's row and knows whose report it is.
        (helper,) = await runtime.store.list_child_runs(parent.id)
        (noted,) = await runtime.store.events_of_kind(parent.id, "steer", 5)
        assert (noted.data["of_dot"], noted.data["source"], noted.data["helper_run_id"]) == (
            True,
            "helper_report",
            helper.id,
        )
        # Its words and author are fields too (item 2899): no page reads the note's words to the model.
        assert noted.data["report"] == _report("quick")
        assert (noted.data["agent_id"], noted.data["agent_name"]) == (None, None)
        await _settled(runtime, manager, parent.thread_id)


async def test_a_part_that_shares_a_word_with_an_agent_goes_to_a_helper_at_once(login_env: dict[str, str]) -> None:
    """Item 4406: a hand-over was refused when its goal shared a word with an agent's name, until the call said which
    agents it had considered; 15 of 22 failed hand-overs of 30 days were this, and the next one was the same."""
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("Research the prices of three shops."),)), _finish("Got it.")],
        helpers=[_finish(_report("the prices"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        await runtime.store.create_agent("Research Desk", "Answers questions", "", None, None, (), None, None)
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        [result] = await _delegate_results(runtime, parent.id)
        assert "ended as done" in result, result


async def test_a_waiting_call_that_meets_its_time_limit_leaves_its_helper_at_work_and_says_so_once(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4406: a waiting call that was cut or ran into its time limit stopped its helper though the run went on, and
    an hour of work was lost. The helper works on now, the run is told once, and the report comes when it ends."""
    monkeypatch.setattr("dotagent.tools.delegate._TIMEOUT_S", 2.0)
    roles: _Roles = _Roles(
        main=[
            _turn("update_plan", {"steps": [{"text": "The long part", "status": "pending"}]}),
            ScriptedTurn(text="", calls=(_delegate("long", step=1),)),
            _turn("update_plan", {"steps": [{"text": "The long part", "status": "skipped"}]}),
            _finish("Went on."),
            _finish("Told."),
        ],
        helpers=[_turn("shell", {"command": _GATED}), _finish(_report("long"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).result == "Went on."
        [result] = await _delegate_results(runtime, parent.id)
        assert result.startswith("delegate timed out after 2s."), result
        (helper,) = await runtime.store.list_child_runs(parent.id)
        assert helper.status in WORKING_STATUSES
        text: str = await _thread_text(runtime, parent.thread_id)
        assert text.count(f"(run {helper.id}) was not stopped and works on") == 1, text
        assert "do not send the part again" in text and "Plan step 1 stays as it is" in text
        await _let_it_end()
        await _until(lambda: _has_runs(runtime, parent.thread_id, 2), "the run that reads the report")
        await _settled(runtime, manager, parent.thread_id)
        assert "Report of long: all good." in await _thread_text(runtime, parent.thread_id)
        assert (await runtime.store.get_run(helper.id)).status == "done"


async def test_a_run_that_ends_while_its_call_still_waits_takes_the_helper_with_it(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 4406: a run that ends done never read that the helper of its cut call works on, or its call is cut only
    after that end (the program of the Claude plan ends, and its open requests with it): nobody waits for the helper,
    so it ends too, the first before the run's own end is stored, and nothing is told."""
    roles: _Roles = _Roles(main=[], helpers=[_turn("shell", {"command": _GATED})] * 2)
    waits: list[asyncio.Task[DelegateOutcome]] = []
    played: Callable[[str], Callable[[AgentRun], Awaitable[RunOutcome]]] = manager_module.run_way

    async with _session(login_env, roles) as (runtime, manager):

        async def lead_way(agent: AgentRun) -> RunOutcome:
            for name in ("one", "two"):
                call: Awaitable[DelegateOutcome] = manager.delegate(
                    agent.run.id, f"{_HELPER_GOAL} {name}", "task", None, None, None, detachable=True
                )
                waits.append(asyncio.ensure_future(call))
            await _helpers_of(runtime, agent.run, 2)
            waits[0].cancel()
            await asyncio.wait({waits[0]})
            return RunOutcome(status="done", result="Ended first.", needs="")

        def way(provider: str) -> Callable[[AgentRun], Awaitable[RunOutcome]]:
            async def either(agent: AgentRun) -> RunOutcome:
                return await (played(provider) if agent.run.parent_run_id else lead_way)(agent)

            return either

        monkeypatch.setattr(manager_module, "run_way", way)
        parent: RunRecord = await _start(manager)
        ended: RunRecord = await _ended(manager, parent.id)
        assert (ended.status, ended.result) == ("done", "Ended first.")
        waits[1].cancel()
        await asyncio.wait({waits[1]})
        helpers: list[RunRecord] = await runtime.store.list_child_runs(parent.id)
        assert [helper.status for helper in helpers] == ["cancelled", "cancelled"]
        assert ended.finished_at is not None
        assert min(helper.finished_at or 0.0 for helper in helpers) <= ended.finished_at
        await _settled(runtime, manager, parent.thread_id)
        assert [run.id for run in await _runs_of_chat(runtime, parent.thread_id)] == [parent.id]
        assert "works on" not in await _thread_text(runtime, parent.thread_id)


async def test_a_helpers_report_ends_a_wait_once_and_the_result_names_who_still_works(
    login_env: dict[str, str],
) -> None:
    """Item 4406: a run sat in a wait beside its helpers and read a report only when the wait ran out."""
    waits: dict[str, object] = {"file": "never/there.txt", "every_s": 2}
    first: str = "while [ ! -f first ]; do sleep 0.05; done"
    roles: _Roles = _Roles(
        main=[
            ScriptedTurn(text="", calls=(_delegate("one", wait=False), _delegate("two", wait=False))),
            _turn("wait_until", waits),
            _turn("wait_until", {**waits, "within_minutes": 0.05}),
            _finish("Went on."),
            _finish("Told."),
        ],
        helpers=[
            _turn("shell", {"command": first}),
            _turn("shell", {"command": _GATED}),
            _finish(_report("the first")),
            _finish(_report("the second")),
        ],
    )

    async def waited(runtime: Runtime, run_id: str, kind: str) -> list[EventRecord]:
        events: list[EventRecord] = await runtime.store.events_of_kind(run_id, kind, 20)
        return [event for event in events if event.data["tool"] == "wait_until"]

    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)

        async def waiting() -> bool:
            return bool(await waited(runtime, parent.id, "tool_call"))

        await _until(waiting, "the wait at work")
        await _helpers_of(runtime, parent, 2)
        await asyncio.to_thread((workspace_dir() / "first").touch)
        assert (await _ended(manager, parent.id)).result == "Went on."
        ended, ran_out = await waited(runtime, parent.id, "tool_result")
        (at_work,) = [run for run in await runtime.store.list_child_runs(parent.id) if run.status in WORKING_STATUSES]
        said: str = str(ended.data["text"])
        assert ended.data["ok"] is True and said.startswith("A helper ended while you waited; its report follows"), said
        assert f"Still at work: {at_work.goal} (run {at_work.id})." in said, said
        # The report ended one wait: the next, which began after it was read, ran its course.
        assert "did not hold within 0.05 min" in str(ran_out.data["text"])
        await _let_it_end()
        await _settled(runtime, manager, parent.thread_id)


async def test_a_stop_while_the_run_waits_stops_the_helper_before_the_runs_end_is_stored(
    login_env: dict[str, str],
) -> None:
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("slow"),))], helpers=[_turn("shell", {"command": "sleep 60"})]
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        await manager.stop(parent.id)
        ended: RunRecord = await _ended(manager, parent.id)
        stopped: RunRecord = await runtime.store.get_run(helper.id)
        assert (ended.status, stopped.status) == ("cancelled", "cancelled")
        assert stopped.finished_at is not None and ended.finished_at is not None
        assert stopped.finished_at <= ended.finished_at


async def test_a_stop_after_the_wait_was_released_stops_the_helper_first_and_tells_nothing_of_it(
    login_env: dict[str, str],
) -> None:
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("slow"),)), _turn("shell", {"command": "sleep 60"})],
        helpers=[_turn("shell", {"command": "sleep 60"})],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        manager.steer(parent.id, "Stop waiting.", ())

        async def going_on() -> bool:
            return (
                len(await _delegate_results(runtime, parent.id)) == 1
                and (await runtime.store.get_run(parent.id)).steps >= 2
            )

        await _until(going_on, "the run went on")
        await manager.stop(parent.id)
        ended: RunRecord = await _ended(manager, parent.id)
        stopped: RunRecord = await runtime.store.get_run(helper.id)
        assert (ended.status, stopped.status) == ("cancelled", "cancelled")
        assert stopped.finished_at is not None and ended.finished_at is not None
        assert stopped.finished_at <= ended.finished_at
        # What the stop ended is told to nobody: nothing is kept, nothing waits, no run was started.
        await asyncio.sleep(0.5)
        assert await kept_detached(runtime.store) == [] and not manager._untold
        assert [run.id for run in await _runs_of_chat(runtime, parent.thread_id)] == [parent.id]


async def test_a_second_stop_while_the_end_of_a_run_with_a_released_helper_is_stored_still_stores_it(
    login_env: dict[str, str],
) -> None:
    """The run's end is stored after the helper it let go has ended; a second stop that comes meanwhile does not
    keep the end from being stored (the run's waiters are released, the daemon's stop does not hang)."""
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("slow"),)), _turn("shell", {"command": "sleep 60"})],
        helpers=[_turn("shell", {"command": "sleep 60"})],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        manager.steer(parent.id, "Stop waiting.", ())

        async def going_on() -> bool:
            return (
                len(await _delegate_results(runtime, parent.id)) == 1
                and (await runtime.store.get_run(parent.id)).steps >= 2
            )

        await _until(going_on, "the run went on")
        await manager.stop(parent.id)
        manager.cancel(parent.id)
        assert (await _ended(manager, parent.id)).status == "cancelled"
        assert (await runtime.store.get_run(helper.id)).status == "cancelled"


async def test_the_daemons_stop_while_a_run_waits_on_a_helper_ends_both(login_env: dict[str, str]) -> None:
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("slow"),))], helpers=[_turn("shell", {"command": "sleep 60"})]
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        async with asyncio.timeout(20):
            await manager.shutdown()
        assert (await runtime.store.get_run(parent.id)).status == "cancelled"
        assert (await runtime.store.get_run(helper.id)).status == "cancelled"


async def test_a_report_not_told_when_the_daemon_stopped_is_told_when_it_starts_again(
    login_env: dict[str, str],
) -> None:
    """The run ended while its helper worked on; the daemon stopped (which ends the helper too) before the helper's end
    was told. The report is kept, and the next start tells the chat, from the helper's record. With resuming off the
    helper is not resumed (item 1668): the note says the restart cut it off, not that it failed, and why."""
    roles: _Roles = _Roles(
        main=[
            ScriptedTurn(text="", calls=(_delegate("long"),)),
            _finish("Went on."),
            _finish("Told after the restart."),
        ],
        helpers=[_turn("shell", {"command": "sleep 60"})],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        manager.steer(parent.id, "Stop waiting.", ())
        assert (await _ended(manager, parent.id)).status == "done"
        await manager.shutdown()
        assert (await runtime.store.get_run(helper.id)).status == "cancelled"
        assert [one.helper_run_id for one in await kept_detached(runtime.store)] == [helper.id]
        assert len(await _runs_of_chat(runtime, parent.thread_id)) == 1
        again: RunManager = RunManager(runtime)
        again.set_resume_mode("off")
        try:
            assert await again.tell_helper_reports() == 0
            runs: list[RunRecord] = await _runs_of_chat(runtime, parent.thread_id)
            assert [run.source for run in runs][1:] == [HELPER_SOURCE]
            assert (await _ended(again, runs[1].id)).status == "done"
            text: str = await _thread_text(runtime, parent.thread_id)
            assert _CUT_NOTE_OPENING in text and f"Delegated run {helper.id}" in text and "ended as cancelled" in text
            assert "resuming cut-off runs is off" in text
            assert await kept_detached(runtime.store) == []
        finally:
            await again.shutdown()


async def test_a_helper_the_daemons_stop_cut_is_resumed_at_the_next_start_and_reports_when_it_really_ends(
    login_env: dict[str, str],
) -> None:
    """Item 1668: the daemon's stop cuts a helper that works in the background for a chat whose run ended done. The
    next start resumes it as a helper of the same run, in its own chat, from the note of the cut; the parent's page
    hears it goes on; the chat is told the resumed helper's report, which says a restart cut it and Dot resumed it."""
    roles: _Roles = _Roles(
        main=[
            ScriptedTurn(text="", calls=(_delegate("long"),)),
            _finish("Went on."),
            _finish("Read the resumed report."),
        ],
        helpers=[_turn("shell", {"command": "sleep 60"}), _finish(_report("long"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        manager.steer(parent.id, "Stop waiting.", ())
        assert (await _ended(manager, parent.id)).status == "done"
        await manager.shutdown()
        assert (await runtime.store.get_run(helper.id)).status == "cancelled"
        again: RunManager = RunManager(runtime)
        try:
            assert await again.tell_helper_reports() == 0
            [resumed] = [run for run in await _runs_of_chat(runtime, helper.thread_id) if run.id != helper.id]
            assert (resumed.parent_run_id, resumed.source) == (parent.id, helper.source)
            [moved] = await runtime.store.events_of_kind(parent.id, HELPER_RESUMED_EVENT, 5)
            assert moved.data == {"run_id": resumed.id, "from_run_id": helper.id, "step": None}
            assert [one.helper_run_id for one in await kept_detached(runtime.store)] == [resumed.id]
            assert (await _ended(again, resumed.id)).status == "done"
            assert (await runtime.store.events_of_kind(resumed.id, "resumed", 5))[0].data["cut_off"] == (
                "daemon_shutdown"
            )
            await _until(
                lambda: _has_runs(runtime, parent.thread_id, 2), "the chat was woken for the resumed helper's report"
            )
            runs: list[RunRecord] = await _runs_of_chat(runtime, parent.thread_id)
            assert runs[1].source == HELPER_SOURCE
            assert (await _ended(again, runs[1].id)).status == "done"
            text: str = await _thread_text(runtime, parent.thread_id)
            assert _NOTE_OPENING in text
            assert f"A restart of Dot cut this helper off while it worked (run {helper.id})" in text
            assert "Report of long: all good." in text and _CUT_NOTE_OPENING not in text
            await _settled(runtime, again, parent.thread_id)
        finally:
            await again.shutdown()


async def test_the_daemons_stop_keeps_the_helpers_of_a_run_it_cuts_and_the_next_start_resumes_them(
    login_env: dict[str, str],
) -> None:
    """Item 1668: the daemon's stop cuts a run that let a helper go on and is still at work. Its helper is not forgotten
    as a stop of the owner's would (that run did not fail): the next start resumes it."""
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("long"),)), _turn("shell", {"command": "sleep 60"})],
        helpers=[_turn("shell", {"command": "sleep 60"}), _finish(_report("long"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        manager.steer(parent.id, "Stop waiting.", ())

        async def going_on() -> bool:
            return (await runtime.store.get_run(parent.id)).steps >= 2

        await _until(going_on, "the run went on")
        await manager.shutdown()
        ended: RunRecord = await runtime.store.get_run(parent.id)
        cut: RunRecord = await runtime.store.get_run(helper.id)
        assert (ended.status, cut.status) == ("cancelled", "cancelled")
        assert cut.finished_at is not None and ended.finished_at is not None and cut.finished_at <= ended.finished_at
        assert [one.helper_run_id for one in await kept_detached(runtime.store)] == [helper.id]
        again: RunManager = RunManager(runtime)
        try:
            await again.tell_helper_reports()
            [resumed] = [run for run in await _runs_of_chat(runtime, helper.thread_id) if run.id != helper.id]
            assert resumed.parent_run_id == parent.id
            assert (await _ended(again, resumed.id)).status == "done"
        finally:
            await again.shutdown()


async def test_a_chat_that_cannot_be_told_at_start_keeps_its_report_and_the_start_goes_on(
    login_env: dict[str, str],
) -> None:
    """A chat whose model has no key cannot be woken for a report: the start must not fail on it (the owner has to
    reach Settings to mend the key), and the report stays kept for the chat's next run."""
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("long"),)), _finish("Went on.")],
        helpers=[_turn("shell", {"command": "sleep 60"})],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        (helper,) = await _helpers_of(runtime, parent)
        manager.steer(parent.id, "Stop waiting.", ())
        assert (await _ended(manager, parent.id)).status == "done"
        await manager.shutdown()
        again: RunManager = RunManager(runtime)
        again.set_resume_mode("off")

        async def refused(thread_id: str) -> None:
            raise ModelUnavailableError("the chat's model has no key", {"thread_id": thread_id})

        again._tell_helper_reports = refused  # type: ignore[method-assign]
        try:
            assert await again.tell_helper_reports() == 1
            assert [one.helper_run_id for one in await kept_detached(runtime.store)] == [helper.id]
            assert len(await _runs_of_chat(runtime, parent.thread_id)) == 1
        finally:
            await again.shutdown()


async def test_a_report_the_chat_could_not_be_woken_for_is_read_by_the_next_run_at_its_first_step(
    login_env: dict[str, str],
) -> None:
    """The chat's queue is held, so no run is started for the report: the owner's next message starts a run that reads
    it first."""
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("late"),)), _finish("Went on."), _finish("Read it.")],
        helpers=[_turn("shell", {"command": _GATED}), _finish(_report("late"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        await _helpers_of(runtime, parent)
        manager.steer(parent.id, "Stop waiting.", ())
        assert (await _ended(manager, parent.id)).status == "done"
        await runtime.store.hold_queue(parent.thread_id)
        await _let_it_end()

        async def waits() -> bool:
            return len(manager._untold.get(parent.thread_id, [])) == 1

        await _until(waits, "the report waits")
        assert len(await _runs_of_chat(runtime, parent.thread_id)) == 1
        assert await kept_detached(runtime.store) != []
        next_run: RunRecord = await manager.start(
            "And now?",
            "task",
            SCRIPTED_MODEL,
            parent.thread_id,
            UI_SOURCE,
            None,
            None,
            "standard",
            None,
            "yolo",
            False,
            (),
        )
        assert (await _ended(manager, next_run.id)).status == "done"
        assert "Report of late: all good." in await _thread_text(runtime, parent.thread_id)
        assert await kept_detached(runtime.store) == [] and not manager._untold


async def test_a_helper_whose_end_the_store_has_not_taken_is_kept_and_told_once_it_has(
    login_env: dict[str, str],
) -> None:
    """A helper stored as still at work (its end refused, to be stored later) is not told and not forgotten: its report
    waits, and is told when the store has the end."""
    roles: _Roles = _Roles(main=[_finish("Done."), _finish("Told.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        helper_chat: ThreadRecord = await runtime.store.create_thread("helper", "delegate")
        helper: RunRecord = await runtime.store.create_run(
            helper_chat.id, f"{_HELPER_GOAL} stored late", "task", SCRIPTED_MODEL, parent.id, "delegate",
            "medium", "standard", None, "yolo", False, None, None,
        )  # fmt: skip
        entry: DetachedHelper = DetachedHelper(
            helper_run_id=helper.id, parent_run_id=parent.id, thread_id=parent.thread_id, step=None, since=1.0
        )
        await keep_detached(runtime.store, entry)
        manager._untold[parent.thread_id] = [entry]
        await manager._tell_helper_reports(parent.thread_id)
        assert [run.id for run in await _runs_of_chat(runtime, parent.thread_id)] == [parent.id]
        assert manager._untold[parent.thread_id] == [entry] and await kept_detached(runtime.store) == [entry]
        data: JsonObject = {"status": "done", "result": _report("late"), "needs": ""}
        assert await runtime.store.end_run(helper.id, "done", _report("late"), data) is not None
        await manager._tell_helper_reports(parent.thread_id)
        told: list[RunRecord] = await _runs_of_chat(runtime, parent.thread_id)
        assert [run.source for run in told][1:] == [HELPER_SOURCE]
        assert (await _ended(manager, told[1].id)).status == "done"
        assert "Report of late: all good." in await _thread_text(runtime, parent.thread_id)
        assert await kept_detached(runtime.store) == [] and not manager._untold.get(parent.thread_id)


async def test_a_helper_whose_end_the_store_has_not_taken_is_kept_by_the_run_at_work_too(
    login_env: dict[str, str], tmp_path: Path
) -> None:
    """The same with a run at work in the chat: its notes are the way a report reaches it, and a helper the store has
    still at work is neither noted nor forgotten, so that the report comes once its end is stored."""
    # The run at work waits on a release file the test touches after the second telling, so it cannot end before the
    # report is handed to it however loaded the machine is; the bound only keeps a failure from waiting for ever.
    release: Path = tmp_path / "release-the-run-at-work"
    held: str = f"for _ in $(seq 1 600); do [ -e {shlex.quote(str(release))} ] && break; sleep 0.05; done"
    roles: _Roles = _Roles(main=[_turn("shell", {"command": held}), _finish("Read it.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)

        async def working() -> bool:
            return len(await runtime.store.events_of_kind(parent.id, "tool_call", 1)) == 1

        await _until(working, "the run is at work")
        helper_chat: ThreadRecord = await runtime.store.create_thread("helper", "delegate")
        helper: RunRecord = await runtime.store.create_run(
            helper_chat.id, f"{_HELPER_GOAL} stored late", "task", SCRIPTED_MODEL, parent.id, "delegate",
            "medium", "standard", None, "yolo", False, None, None,
        )  # fmt: skip
        entry: DetachedHelper = DetachedHelper(
            helper_run_id=helper.id, parent_run_id=parent.id, thread_id=parent.thread_id, step=None, since=1.0
        )
        await keep_detached(runtime.store, entry)
        manager._untold[parent.thread_id] = [entry]
        await manager._tell_helper_reports(parent.thread_id)
        assert manager._untold[parent.thread_id] == [entry] and await kept_detached(runtime.store) == [entry]
        assert "Report of stored: all good." not in await _thread_text(runtime, parent.thread_id)
        data: JsonObject = {"status": "done", "result": _report("stored"), "needs": ""}
        assert await runtime.store.end_run(helper.id, "done", _report("stored"), data) is not None
        await manager._tell_helper_reports(parent.thread_id)
        await asyncio.to_thread(release.touch)
        assert (await _ended(manager, parent.id)).status == "done"
        assert "Report of stored: all good." in await _thread_text(runtime, parent.thread_id)
        assert await kept_detached(runtime.store) == [] and not manager._untold.get(parent.thread_id)
        assert [run.id for run in await _runs_of_chat(runtime, parent.thread_id)] == [parent.id]


async def test_a_report_handed_to_a_run_that_ends_meanwhile_is_told_by_a_new_run(login_env: dict[str, str]) -> None:
    """Item 3777: the run a report is handed to can end while the report's note is built, and the telling its end does
    must find the report still waiting: the hand is then refused, and nobody would tell it again. The end's telling
    starts the run that reads it, and the late hand leaves it alone (item 3796)."""
    roles: _Roles = _Roles(
        main=[
            _finish("Done."),
            _turn("shell", {"command": _GATED}),
            _finish("Went on."),
            _finish("Told."),
        ],
        helpers=[],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        target: RunRecord = await manager.start(
            "And now?", "task", SCRIPTED_MODEL, parent.thread_id, UI_SOURCE, None, None, "standard", None, "yolo",
            False, (),
        )  # fmt: skip

        async def working() -> bool:
            return len(await runtime.store.events_of_kind(target.id, "tool_call", 1)) == 1

        await _until(working, "the run the report is handed to is at work")
        helper_chat: ThreadRecord = await runtime.store.create_thread("helper", "delegate")
        helper: RunRecord = await runtime.store.create_run(
            helper_chat.id, f"{_HELPER_GOAL} handed late", "task", SCRIPTED_MODEL, parent.id, "delegate",
            "medium", "standard", None, "yolo", False, None, None,
        )  # fmt: skip
        data: JsonObject = {"status": "done", "result": _report("handed"), "needs": ""}
        assert await runtime.store.end_run(helper.id, "done", _report("handed"), data) is not None
        entry: DetachedHelper = DetachedHelper(
            helper_run_id=helper.id, parent_run_id=parent.id, thread_id=parent.thread_id, step=None, since=1.0
        )
        await keep_detached(runtime.store, entry)
        manager._untold[parent.thread_id] = [entry]
        # Hold the hand in the building of its note until the run it hands to has ended and its end has come to tell.
        entered: asyncio.Event = asyncio.Event()
        release: asyncio.Event = asyncio.Event()
        follow_telling: asyncio.Event = asyncio.Event()
        note_of = manager._helper_note
        tell = manager._tell_helper_reports
        gated: bool = False
        tellings: int = 0

        async def gated_note(entry: DetachedHelper) -> _HelperNote | Literal["gone", "working"]:
            nonlocal gated
            if not gated:
                gated = True
                entered.set()
                await release.wait()
            return await note_of(entry)

        async def counted_tell(thread_id: str) -> None:
            nonlocal tellings
            tellings += 1
            if tellings == 2:
                follow_telling.set()
            await tell(thread_id)

        manager._helper_note = gated_note  # type: ignore[method-assign]
        manager._tell_helper_reports = counted_tell  # type: ignore[method-assign]
        handing: asyncio.Task[None] = asyncio.create_task(manager._tell_helper_reports(parent.thread_id))
        await entered.wait()
        await _let_it_end()
        async with asyncio.timeout(WAIT_S):
            await follow_telling.wait()
        release.set()
        await handing
        async with asyncio.timeout(15):
            await _settled(runtime, manager, parent.thread_id)
        runs: list[RunRecord] = await _runs_of_chat(runtime, parent.thread_id)
        assert [run.source for run in runs][2:] == [HELPER_SOURCE]
        assert "Report of handed: all good." in await _thread_text(runtime, parent.thread_id)


async def test_a_second_chats_launch_does_not_wait_for_a_slow_note(login_env: dict[str, str]) -> None:
    """Item 3796: building one chat's helper note holds nothing the other chats need, so a run launched in another chat
    is not held up by a slow read of a helper's record."""
    roles: _Roles = _Roles(
        main=[
            _finish("Done."),
            _turn("shell", {"command": "sleep 5"}),
            _finish("Read it."),
            _turn("shell", {"command": "sleep 5"}),
            _finish("Other chat."),
        ],
        helpers=[],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        target: RunRecord = await manager.start(
            "And now?", "task", SCRIPTED_MODEL, parent.thread_id, UI_SOURCE, None, None, "standard", None, "yolo",
            False, (),
        )  # fmt: skip

        async def working() -> bool:
            return len(await runtime.store.events_of_kind(target.id, "tool_call", 1)) == 1

        await _until(working, "the first chat's run is at work")

        async def ended_helper(thread_id: str, name: str) -> DetachedHelper:
            chat: ThreadRecord = await runtime.store.create_thread("helper", "delegate")
            helper: RunRecord = await runtime.store.create_run(
                chat.id, f"{_HELPER_GOAL} {name}", "task", SCRIPTED_MODEL, parent.id, "delegate",
                "medium", "standard", None, "yolo", False, None, None,
            )  # fmt: skip
            data: JsonObject = {"status": "done", "result": _report(name), "needs": ""}
            assert await runtime.store.end_run(helper.id, "done", _report(name), data) is not None
            entry: DetachedHelper = DetachedHelper(
                helper_run_id=helper.id, parent_run_id=parent.id, thread_id=thread_id, step=None, since=1.0
            )
            await keep_detached(runtime.store, entry)
            return entry

        slow: DetachedHelper = await ended_helper(parent.thread_id, "slow")
        manager._untold[parent.thread_id] = [slow]
        other_chat: ThreadRecord = await runtime.store.create_thread("Other chat.", UI_SOURCE)
        other: DetachedHelper = await ended_helper(other_chat.id, "other")
        manager._untold[other_chat.id] = [other]

        entered: asyncio.Event = asyncio.Event()
        release: asyncio.Event = asyncio.Event()
        note_of = manager._helper_note

        async def gated_note(entry: DetachedHelper) -> _HelperNote | Literal["gone", "working"]:
            if entry.helper_run_id == slow.helper_run_id:
                entered.set()
                await release.wait()
            return await note_of(entry)

        manager._helper_note = gated_note  # type: ignore[method-assign]
        handing: asyncio.Task[None] = asyncio.create_task(manager._tell_helper_reports(parent.thread_id))
        async with asyncio.timeout(WAIT_S):
            await entered.wait()
        try:
            # Before item 3796 the hand held the lock every chat's launch takes while it built the slow note.
            async with asyncio.timeout(5):
                await manager.start(
                    GOAL, "task", SCRIPTED_MODEL, other_chat.id, UI_SOURCE, None, None, "standard", None, "yolo",
                    False, (),
                )  # fmt: skip
        finally:
            release.set()
            await handing
        assert manager._untold.get(other_chat.id) in (None, [])


async def test_a_run_the_owner_starts_while_a_wake_builds_its_note_reads_the_report(
    login_env: dict[str, str],
) -> None:
    """Item 3796: a wake takes the reports out of the waiting list while it builds their notes. A run the owner starts
    in that time finds none at its start and makes the wake's own launch a conflict: the wake hands it the report,
    where before the report waited for a later run."""
    roles: _Roles = _Roles(
        main=[_finish("Done."), _turn("shell", {"command": _GATED}), _finish("Read it.")], helpers=[]
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        await _settled(runtime, manager, parent.thread_id)
        helper_chat: ThreadRecord = await runtime.store.create_thread("helper", "delegate")
        helper: RunRecord = await runtime.store.create_run(
            helper_chat.id, f"{_HELPER_GOAL} woken", "task", SCRIPTED_MODEL, parent.id, "delegate",
            "medium", "standard", None, "yolo", False, None, None,
        )  # fmt: skip
        data: JsonObject = {"status": "done", "result": _report("woken"), "needs": ""}
        assert await runtime.store.end_run(helper.id, "done", _report("woken"), data) is not None
        entry: DetachedHelper = DetachedHelper(
            helper_run_id=helper.id, parent_run_id=parent.id, thread_id=parent.thread_id, step=None, since=1.0
        )
        await keep_detached(runtime.store, entry)
        manager._untold[parent.thread_id] = [entry]
        entered: asyncio.Event = asyncio.Event()
        release: asyncio.Event = asyncio.Event()
        note_of = manager._helper_note

        async def gated_note(entry: DetachedHelper) -> _HelperNote | Literal["gone", "working"]:
            entered.set()
            await release.wait()
            return await note_of(entry)

        manager._helper_note = gated_note  # type: ignore[method-assign]
        waking: asyncio.Task[RunRecord | None] = asyncio.create_task(manager.wake_for_helpers(parent.thread_id))
        async with asyncio.timeout(WAIT_S):
            await entered.wait()
            owners: RunRecord = await manager.start(
                "And now?", "task", SCRIPTED_MODEL, parent.thread_id, UI_SOURCE, None, None, "standard", None, "yolo",
                False, (),
            )  # fmt: skip

        async def working() -> bool:
            return len(await runtime.store.events_of_kind(owners.id, "tool_call", 1)) == 1

        await _until(working, "the owner's run is at work")
        release.set()
        assert await waking is None
        # With the run at work, and kept until that run ends and so says it read it (item 3728).
        assert not manager._untold.get(parent.thread_id) and await kept_detached(runtime.store) == [entry]
        await _let_it_end()
        assert (await _ended(manager, owners.id)).status == "done"
        assert await kept_detached(runtime.store) == []
        assert "Report of woken: all good." in await _thread_text(runtime, parent.thread_id)
        assert [run.id for run in await _runs_of_chat(runtime, parent.thread_id)] == [parent.id, owners.id]


_PLAN_LIMIT: str = "Your Claude plan's limit is reached."


@pytest.mark.parametrize(
    ("status", "result", "error", "wakes"),
    [
        ("cancelled", RESULT_SHUTDOWN, None, True),
        ("failed", RESULT_RESTARTED, None, True),
        ("failed", _PLAN_LIMIT, {"kind": "plan_limit", "context": {"resets_at": 1.0}}, True),
        ("failed", _PLAN_LIMIT, {"kind": "plan_limit", "context": {"resets_at": None}}, True),
        ("failed", _PLAN_LIMIT, {"kind": "plan_limit", "context": {"resets_at": 4_000_000_000.0}}, False),
        ("cancelled", RESULT_STOPPED, None, False),
        ("failed", "The model said no.", {"kind": "lasting", "context": {}}, False),
    ],
    ids=["shutdown", "crash", "plan_limit_reset", "plan_limit_unnamed", "plan_limit_later", "owners_stop", "failed"],
)
async def test_a_helpers_report_wakes_a_chat_whose_newest_run_a_restart_or_the_plans_limit_ended(
    login_env: dict[str, str], status: RunStatus, result: str, error: JsonObject | None, wakes: bool
) -> None:
    """Item 1669: the chat's newest run did not end done, yet nothing of the owner's ended it: the daemon's end cut it
    off, or the Claude plan's limit ended it and the plan's window has reset (or the plan named no time). A helper's
    report then wakes the chat. A window that resets later sets a wake for that time; the owner's Stop and a failure of
    the run's own still leave the report to the owner's next run."""
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("late", wait=False),)), _finish("Went on."), _finish("Read it.")],
        helpers=[_turn("shell", {"command": _GATED}), _finish(_report("late"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        # A newer run of the chat, ended as the case says before the helper ends (as a restart or the plan's limit
        # would have ended it).
        newer: RunRecord = await runtime.store.create_run(
            parent.thread_id,
            "Go on.",
            "task",
            SCRIPTED_MODEL,
            None,
            UI_SOURCE,
            "medium",
            "standard",
            None,
            "yolo",
            False,
            None,
            None,
        )
        data: JsonObject = {"status": status, "result": result, "needs": ""}
        if error is not None:
            data["error"] = error
        assert await runtime.store.end_run(newer.id, status, result, data) is not None
        await _let_it_end()

        # The report waits in the manager's list on its way to the run that wakes, so a wake is waited for by its run;
        # a wake at the plan's reset is set after the report is in the list, once the run's end is read.
        timed: bool = error is not None and error["kind"] == "plan_limit" and not wakes

        async def told() -> bool:
            return len(await _runs_of_chat(runtime, parent.thread_id)) == 3

        async def waiting() -> bool:
            return bool(manager._untold.get(parent.thread_id)) and (
                not timed or parent.thread_id in manager._timed_wakes
            )

        if wakes:
            await _until(told, "the helper's report woke the chat")
        else:
            await _until(waiting, "the helper's report was left waiting")
        runs: list[RunRecord] = await _runs_of_chat(runtime, parent.thread_id)
        if wakes:
            assert runs[2].source == HELPER_SOURCE
            assert (await _ended(manager, runs[2].id)).status == "done"
            assert "Report of late: all good." in await _thread_text(runtime, parent.thread_id)
        else:
            assert [run.id for run in runs] == [parent.id, newer.id]
            assert len(manager._untold[parent.thread_id]) == 1
        assert (parent.thread_id in manager._timed_wakes) == timed


async def test_dont_go_on_leaves_the_helpers_report_to_wake_the_chat(login_env: dict[str, str]) -> None:
    """Item 4066: while the task waits to go on by itself the wake is held; "Don't go on" leaves the report to wake
    the chat as item 1669 does."""
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("late", wait=False),)), _finish("Went on."), _finish("Read it.")],
        helpers=[_turn("shell", {"command": _GATED}), _finish(_report("late"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        newer: RunRecord = await runtime.store.create_run(
            parent.thread_id, "Go on.", "task", SCRIPTED_MODEL, None, UI_SOURCE, "medium", "standard", None,
            "yolo", False, None, None,
        )  # fmt: skip
        data: JsonObject = {
            "status": "failed",
            "result": _PLAN_LIMIT,
            "needs": "",
            "error": {"kind": "plan_limit", "context": {"resets_at": 1.0}},
        }
        assert await runtime.store.end_run(newer.id, "failed", _PLAN_LIMIT, data) is not None
        await put(
            runtime.store,
            PlanLimitResume(run_id=newer.id, thread_id=parent.thread_id, due_at=4_000_000_000.0, count=0),
        )

        await _let_it_end()

        async def waiting() -> bool:
            return bool(manager._untold.get(parent.thread_id))

        await _until(waiting, "the helper's report was left waiting")
        assert [run.id for run in await _runs_of_chat(runtime, parent.thread_id)] == [parent.id, newer.id]

        await manager.cancel_auto_resume(newer.id)
        await _until(partial(_has_runs, runtime, parent.thread_id, 3), "the helper's report woke the chat")
        told: RunRecord = (await _runs_of_chat(runtime, parent.thread_id))[2]
        assert told.source == HELPER_SOURCE and (await _ended(manager, told.id)).status == "done"


async def test_a_helper_the_store_cannot_keep_is_stopped_and_leaves_nothing_behind(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3681: what is not kept is not followed, so it is not left standing for the life of the process."""
    roles: _Roles = _Roles(
        main=[ScriptedTurn(text="", calls=(_delegate("long", wait=False),)), _finish("Went on.")],
        helpers=[_turn("shell", {"command": "sleep 3"}), _finish(_report("long"))],
    )

    async def refused(store: object, entry: DetachedHelper) -> None:
        raise StoreError("the scripted store refused", {"run_id": entry.helper_run_id})

    monkeypatch.setattr(manager_module, "keep_detached", refused)
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        [helper] = [run for run in await runtime.store.list_runs(10, None) if run.parent_run_id == parent.id]
        assert (await _ended(manager, helper.id)).status == "cancelled"
        assert manager._detached == {} and manager._untold == {} and await kept_detached(runtime.store) == []
        [result] = await _delegate_results(runtime, parent.id)
        assert "the scripted store refused" in result


async def _ended_helper(runtime: Runtime, parent: RunRecord, name: str) -> DetachedHelper:
    """A kept helper of ``parent`` whose run ended done with the report of ``name``, not yet told."""
    helper_chat: ThreadRecord = await runtime.store.create_thread("helper", "delegate")
    helper: RunRecord = await runtime.store.create_run(
        helper_chat.id, f"{_HELPER_GOAL} {name}", "task", SCRIPTED_MODEL, parent.id, "delegate",
        "medium", "standard", None, "yolo", False, None, None,
    )  # fmt: skip
    data: JsonObject = {"status": "done", "result": _report(name), "needs": ""}
    assert await runtime.store.end_run(helper.id, "done", _report(name), data) is not None
    entry: DetachedHelper = DetachedHelper(
        helper_run_id=helper.id, parent_run_id=parent.id, thread_id=parent.thread_id, step=None, since=1.0
    )
    await keep_detached(runtime.store, entry)
    return entry


async def _at_a_tool(runtime: Runtime, manager: RunManager) -> RunRecord:
    """A run that is at work in a tool call, where it reads nothing."""
    run: RunRecord = await _start(manager)

    async def working() -> bool:
        return len(await runtime.store.events_of_kind(run.id, "tool_call", 1)) == 1

    await _until(working, "the run is at work")
    return run


async def _next_run(manager: RunManager, thread_id: str) -> RunRecord:
    return await manager.start(
        "And now?", "task", SCRIPTED_MODEL, thread_id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )


async def test_a_command_runs_inbox_takes_no_note_and_the_report_is_told_after_it(
    login_env: dict[str, str],
) -> None:
    """Item 3728: a command schedule's firing asks no model, so a note put in its inbox would never be read."""
    roles: _Roles = _Roles(main=[_finish("Told.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        chat: ThreadRecord = await runtime.store.create_thread("command", "schedule")
        command: RunRecord = await manager.start_command_firing(
            "Sleep.",
            chat.id,
            "yolo",
            (),
            False,
            None,
            ScheduleCommand(command=_GATED, cwd=None, timeout_s=30),
            (),
            False,
        )
        with pytest.raises(RunConflict):
            manager.note(command.id, "[system note] From elsewhere.", False, None, None)
        entry: DetachedHelper = await _ended_helper(runtime, command, "command")
        manager._untold[chat.id] = [entry]
        await manager._tell_helper_reports(chat.id)
        assert manager._untold[chat.id] == [entry] and await kept_detached(runtime.store) == [entry]
        await _let_it_end()
        assert (await _ended(manager, command.id)).status == "done"
        await _until(lambda: _has_runs(runtime, chat.id, 2), "the report's run")
        await _settled(runtime, manager, chat.id)
        assert "Report of command: all good." in await _thread_text(runtime, chat.id)


async def test_a_report_a_stopped_run_never_read_is_kept_for_the_next_run(login_env: dict[str, str]) -> None:
    """Item 3728: the note waits in the run's inbox while its step goes on, and the run is stopped."""
    roles: _Roles = _Roles(main=[_turn("shell", {"command": "sleep 30"}), _finish("Read it.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        run: RunRecord = await _at_a_tool(runtime, manager)
        entry: DetachedHelper = await _ended_helper(runtime, run, "stopped")
        manager._untold[run.thread_id] = [entry]
        await manager._tell_helper_reports(run.thread_id)
        await manager.stop(run.id)
        assert (await _ended(manager, run.id)).status == "cancelled"
        assert manager._untold[run.thread_id] == [entry] and await kept_detached(runtime.store) == [entry]
        again: RunRecord = await _next_run(manager, run.thread_id)
        assert (await _ended(manager, again.id)).status == "done"
        assert "Report of stopped: all good." in await _thread_text(runtime, run.thread_id)
        assert await kept_detached(runtime.store) == [] and not manager._untold


async def test_a_report_run_stopped_before_it_stored_the_report_leaves_it_to_the_next_run(
    login_env: dict[str, str],
) -> None:
    """Item 3728: the run that wakes a chat carries the report in its first message, and can be stopped while it still
    waits for a place to run."""
    roles: _Roles = _Roles(main=[_finish("Done."), _finish("Read it.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        entry: DetachedHelper = await _ended_helper(runtime, parent, "waiting")
        manager._untold[parent.thread_id] = [entry]
        slots: asyncio.Semaphore | None = manager._slots
        manager._slots = asyncio.Semaphore(0)
        woken: RunRecord | None = await manager.wake_for_helpers(parent.thread_id)
        assert woken is not None
        await manager.stop(woken.id)
        assert (await _ended(manager, woken.id)).status == "cancelled"
        assert manager._untold[parent.thread_id] == [entry] and await kept_detached(runtime.store) == [entry]
        manager._slots = slots
        again: RunRecord = await _next_run(manager, parent.thread_id)
        assert (await _ended(manager, again.id)).status == "done"
        assert "Report of waiting: all good." in await _thread_text(runtime, parent.thread_id)
        assert await kept_detached(runtime.store) == [] and not manager._untold


async def test_a_note_a_stopped_run_never_read_stays_in_its_chat_and_marks_it(login_env: dict[str, str]) -> None:
    """Item 3728: a note of another chat or a work order that no step read is a message of the chat all the same, and
    what it marks, the next run starts with."""
    roles: _Roles = _Roles(main=[_turn("shell", {"command": "sleep 30"}), _finish("Read it.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        run: RunRecord = await _at_a_tool(runtime, manager)
        manager.note(run.id, "[system note] The order came back.", True, None, None)
        await manager.stop(run.id)
        assert (await _ended(manager, run.id)).status == "cancelled"
        assert "The order came back." in await _thread_text(runtime, run.thread_id)
        assert await manager.ended_tainted(run.id)


async def test_a_kept_helper_another_process_drives_at_the_start_is_told_when_it_ends(
    login_env: dict[str, str],
) -> None:
    """Item 3728: the daemon's start finds the helper still at work elsewhere and hears its end from the relay."""
    roles: _Roles = _Roles(
        main=[_finish("Done."), _finish("Told.")],
        helpers=[_turn("shell", {"command": _GATED}), _finish(_report("elsewhere"))],
    )
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        helper: RunRecord = await manager.start(
            f"{_HELPER_GOAL} elsewhere", "task", SCRIPTED_MODEL, None, UI_SOURCE, None, None, "standard", None,
            "yolo", False, (),
        )  # fmt: skip
        await keep_detached(
            runtime.store,
            DetachedHelper(
                helper_run_id=helper.id, parent_run_id=parent.id, thread_id=parent.thread_id, step=None, since=1.0
            ),
        )
        # The daemon is another process: it has a bus of its own and hears the other's events from the store alone.
        other: Runtime = await open_runtime(eval_config(load_default_config()), login_env)
        try:
            await other.router.register(_PROVIDER, roles)
            daemon: RunManager = RunManager(other)
            try:
                cursor: int = await other.store.last_event_id()
                assert await daemon.tell_helper_reports() == 0
                await _let_it_end()
                assert (await _ended(manager, helper.id)).status == "done"
                await daemon._relay_once(cursor)
                await _until(lambda: _has_runs(other, parent.thread_id, 2), "the report's run")
                await _settled(other, daemon, parent.thread_id)
                assert "Report of elsewhere: all good." in await _thread_text(other, parent.thread_id)
            finally:
                await daemon.shutdown()
        finally:
            await close_runtime(other)


async def test_a_kept_report_that_stands_in_its_chat_is_not_told_again_at_the_start(
    login_env: dict[str, str],
) -> None:
    """Item 3728: a daemon that died after a run read a report, before that run ended, still has the helper kept."""
    roles: _Roles = _Roles(main=[_finish("Done.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        entry: DetachedHelper = await _ended_helper(runtime, parent, "read")
        note: str = f"{_NOTE_OPENING}\nDelegated run {entry.helper_run_id} on {SCRIPTED_MODEL} ended as done."
        await runtime.store.append_messages(parent.thread_id, [user_message(note, ())])
        assert await manager.tell_helper_reports() == 0
        assert await kept_detached(runtime.store) == []
        assert [run.id for run in await _runs_of_chat(runtime, parent.thread_id)] == [parent.id]


async def test_a_message_stored_as_the_stop_arrives_is_not_queued_as_well(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3849: in Dot's own loop the write committed, the stop reached its waiter, and the run's end queued the
    message the chat already held."""
    text: str = "Also look at the printer."
    roles: _Roles = _Roles(main=[_turn("shell", {"command": _GATED})], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        run: RunRecord = await _at_a_tool(runtime, manager)
        written = runtime.store.append_messages

        async def stopped_write(thread_id: str, messages: Sequence[Message]) -> None:
            await written(thread_id, messages)
            if any(message.content == text for message in messages):
                manager.cancel(run.id)
                await asyncio.sleep(0)  # where the stop reaches whoever is cancelled

        monkeypatch.setattr(runtime.store, "append_messages", stopped_write)
        manager.steer(run.id, text, ())
        await _let_it_end()
        assert (await _ended(manager, run.id)).status == "cancelled"
        stored: list[Message] = await runtime.store.load_messages(run.thread_id, 0)
        assert [message.content for message in stored].count(text) == 1
        assert await runtime.store.list_queued(run.thread_id) == []
        assert len(await runtime.store.events_of_kind(run.id, "steer", 5)) == 1


async def test_the_start_reads_a_chats_history_once_for_all_its_kept_helpers(
    login_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 3849: each kept helper loaded the whole history of its chat again."""
    roles: _Roles = _Roles(main=[_finish("Done.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        parent: RunRecord = await _start(manager)
        assert (await _ended(manager, parent.id)).status == "done"
        for name in ("first", "second"):
            entry: DetachedHelper = await _ended_helper(runtime, parent, name)
            note: str = f"{_NOTE_OPENING}\nDelegated run {entry.helper_run_id} on {SCRIPTED_MODEL} ended as done."
            await runtime.store.append_messages(parent.thread_id, [user_message(note, ())])
        loaded: list[str] = []
        load = runtime.store.load_messages

        async def counted(thread_id: str, keep_recent_images: int) -> list[Message]:
            loaded.append(thread_id)
            return await load(thread_id, keep_recent_images)

        monkeypatch.setattr(runtime.store, "load_messages", counted)
        assert await manager.tell_helper_reports() == 0
        assert loaded == [parent.thread_id]
        assert await kept_detached(runtime.store) == []


async def test_a_note_a_stopped_run_never_read_is_read_once_by_the_next_run(login_env: dict[str, str]) -> None:
    """Item 3728: the note is kept in the chat, and the chat's next run reads it from there."""
    note: str = "[system note] From elsewhere: the venue moved."
    roles: _Roles = _Roles(main=[_turn("shell", {"command": "sleep 30"}), _finish("Read it.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        run: RunRecord = await _at_a_tool(runtime, manager)
        manager.note(run.id, note, False, None, None)
        await manager.stop(run.id)
        assert (await _ended(manager, run.id)).status == "cancelled"
        again: RunRecord = await _next_run(manager, run.thread_id)
        assert (await _ended(manager, again.id)).status == "done"
        assert (await _thread_text(runtime, run.thread_id)).count(note) == 1
        assert sum(message.content.count(note) for message in roles.requests[-1].messages) == 1


@pytest.mark.parametrize("ending", ["failed", "cancelled"])
async def test_a_report_a_run_read_before_it_failed_or_was_stopped_is_not_told_again(
    login_env: dict[str, str], ending: RunStatus
) -> None:
    """Item 3728: the run read the report at its next step, then ended other than done."""
    then: ScriptedTurn = (
        _turn("finish", {"answer": "Not reached.", "success": False})
        if ending == "failed"
        else _turn("shell", {"command": "sleep 30"})
    )
    roles: _Roles = _Roles(main=[_turn("shell", {"command": _GATED}), then, _finish("And done.")], helpers=[])
    async with _session(login_env, roles) as (runtime, manager):
        run: RunRecord = await _at_a_tool(runtime, manager)
        entry: DetachedHelper = await _ended_helper(runtime, run, "read")
        manager._untold[run.thread_id] = [entry]
        await manager._tell_helper_reports(run.thread_id)
        await _let_it_end()
        if ending == "cancelled":

            async def read_it() -> bool:
                return len(await runtime.store.events_of_kind(run.id, "tool_call", 5)) == 2

            await _until(read_it, "the run read the report and went on")
            await manager.stop(run.id)
        assert (await _ended(manager, run.id)).status == ending
        assert await kept_detached(runtime.store) == [] and not manager._untold
        again: RunRecord = await _next_run(manager, run.thread_id)
        assert (await _ended(manager, again.id)).status == "done"
        assert (await _thread_text(runtime, run.thread_id)).count("Report of read: all good.") == 1
