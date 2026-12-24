"""A run the owner stopped goes on from where it stopped (item 2278): Continue resumes it with its steps above and its
ledger restored, and the owner's next message in its chat is told that the run was stopped and what the message means,
so that a question is answered and "go on" goes on, neither from the start. A scripted model plays the runs; no model
is called and nothing leaves the Mac."""

import asyncio
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

import pytest

from dotagent.agent.manager import RunManager
from dotagent.agent.resume import RESUME_SOURCE, RESUMED_EVENT
from dotagent.config import load_default_config
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, Message, ModelInfo, ModelReply
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.models import ChatChoices, EventRecord, RunRecord
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
_GOAL: str = "Count the files of the folder and write the count down."
_WAIT_S: float = 30.0
_FIRST: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "echo one"}),))
# Long enough to be stopped in; the Stop ends it long before.
_WAITS: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 300"}),))
_FINISH: ScriptedTurn = ScriptedTurn(
    text="", calls=(ScriptedCall(tool="finish", arguments={"answer": "Done.", "success": True}),)
)


class _Recording:
    """The scripted model, keeping every request it was sent."""

    def __init__(self, turns: Sequence[ScriptedTurn]) -> None:
        self._script: ScriptedProvider = ScriptedProvider(_PROVIDER, turns)
        self.requests: list[ChatRequest] = []

    @property
    def name(self) -> str:
        return _PROVIDER

    async def complete(self, request: ChatRequest, sink: DeltaSink) -> ModelReply:
        self.requests.append(request)
        return await self._script.complete(request, sink)

    async def model_info(self, model: str) -> ModelInfo:
        return await self._script.model_info(model)

    async def list_models(self) -> tuple[ModelInfo, ...]:
        return await self._script.list_models()

    async def aclose(self) -> None:
        await self._script.aclose()


@asynccontextmanager
async def _chatting(model: _Recording) -> AsyncIterator[tuple[Runtime, RunManager]]:
    with scratch_home() as home, eval_environment(home, {}):
        runtime: Runtime = await open_runtime(eval_config(load_default_config()), await read_login_env(10.0, ()))
        manager: RunManager = RunManager(runtime)
        try:
            await runtime.router.register(_PROVIDER, model)
            yield runtime, manager
        finally:
            await manager.shutdown()
            await close_runtime(runtime)


async def _stopped_in_its_second_step(runtime: Runtime, manager: RunManager) -> RunRecord:
    """A run of the owner's that took one step and was stopped while the command of its second ran."""
    run: RunRecord = await manager.start(
        _GOAL, "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, "yolo", False, ()
    )
    return await _stopped_at(runtime, manager, run, 2)


async def _stopped_at(runtime: Runtime, manager: RunManager, run: RunRecord, calls: int) -> RunRecord:
    """``run`` stopped by the owner once it has made ``calls`` calls."""
    deadline: float = time.monotonic() + _WAIT_S
    while len(await runtime.store.events_of_kind(run.id, "tool_call", 5)) < calls:
        assert time.monotonic() < deadline, f"the run never made its call {calls}"
        await asyncio.sleep(0.05)
    manager.cancel(run.id)
    stopped: RunRecord = await manager.wait(run.id)
    assert stopped.status == "cancelled" and stopped.steps >= 1
    return stopped


def _told(request: ChatRequest, lead: str) -> str:
    """The message of ``request`` that begins with ``lead``: the run's opening, among the notes around it."""
    said: list[Message] = [
        message for message in request.messages if message.role == "user" and message.content.startswith(lead)
    ]
    assert len(said) == 1, [message.content[:80] for message in request.messages if message.role == "user"]
    return said[0].content


async def test_continue_resumes_a_run_the_owner_stopped_with_its_steps_above() -> None:
    model: _Recording = _Recording([_FIRST, _WAITS, _FINISH])
    async with _chatting(model) as (runtime, manager):
        stopped: RunRecord = await _stopped_in_its_second_step(runtime, manager)
        # The run's page offers Continue: before, a stopped run could only be tried again from before its message.
        assert await manager.resumable(stopped)
        resumed: RunRecord = await manager.resume(stopped.id)
        assert (await manager.wait(resumed.id)).status == "done"
        assert (resumed.thread_id, resumed.source, resumed.goal) == (stopped.thread_id, RESUME_SOURCE, _GOAL)
        assert (stopped.goes_on, resumed.goes_on) == (False, True)
        note: str = _told(
            model.requests[-1],
            "[system note] The owner stopped the run that worked on this goal, and now says to go on with it.",
        )
        assert "it was cut off while it ran" in note and "Pick up where it left off: do not redo what is done" in note
        # Every step it took stands above the note: the first command and its output are in what the model reads.
        seen: str = "\n".join(message.content for message in model.requests[-1].messages)
        assert "echo one" in str(model.requests[-1].messages) and "one" in seen
        events: list[EventRecord] = await runtime.store.events_of_kind(resumed.id, RESUMED_EVENT, 2)
        assert [event.data["cut_off"] for event in events] == ["stopped"]
        # Only the newest run of the chat goes on: the stopped one is behind the resumed one now.
        assert not await manager.resumable(await runtime.store.get_run(stopped.id))


async def test_the_owners_next_message_after_a_stop_is_told_the_run_was_stopped_and_decides() -> None:
    model: _Recording = _Recording([_FIRST, _WAITS, _FINISH])
    async with _chatting(model) as (runtime, manager):
        stopped: RunRecord = await _stopped_in_its_second_step(runtime, manager)
        asked: RunRecord = await manager.start(
            "Why did it take so long?", "task", SCRIPTED_MODEL, stopped.thread_id, "ui", None, None, "standard", None,
            "yolo", False, (),
        )  # fmt: skip
        assert (await manager.wait(asked.id)).status == "done"
        # The run's goal is the owner's own words; the note stands in front of them in what the model reads.
        assert asked.goal == "Why did it take so long?"
        said: str = _told(
            model.requests[-1], "[system note] The owner stopped the run that was working in this chat, after"
        )
        assert said.endswith("Why did it take so long?")
        assert "It asks a question: answer it" in said and "1 cut off while it ran" in said
        # Dot's own words alone: the stopped run's goal and its command are in the chat above, not in the note.
        assert _GOAL not in said and "sleep 300" not in said
        # It takes over neither the plan nor the ledger of the stopped run: it is no resumed run.
        assert await runtime.store.events_of_kind(asked.id, RESUMED_EVENT, 2) == []
        # The note is told once: the chat's newest run is the answered one, which ended done.
        assert not await manager.resumable(await runtime.store.get_run(stopped.id))


async def test_a_message_to_a_chat_whose_run_ended_done_is_told_nothing() -> None:
    model: _Recording = _Recording([_FINISH, _FINISH])
    async with _chatting(model) as (_, manager):
        first: RunRecord = await manager.start(
            _GOAL, "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, "yolo", False, ()
        )
        assert (await manager.wait(first.id)).status == "done"
        second: RunRecord = await manager.start(
            "Thanks.", "task", SCRIPTED_MODEL, first.thread_id, "ui", None, None, "standard", None, "yolo", False, ()
        )
        assert (await manager.wait(second.id)).status == "done"
        assert "The owner stopped the run" not in str(model.requests[-1].messages)


async def test_a_stopped_run_goes_on_with_its_steps_on_the_model_the_owner_picks() -> None:
    """Item 4048: the picked model is handed the steps already taken, and the chat keeps its own model."""
    model: _Recording = _Recording([_FIRST, _WAITS, _FINISH])
    async with _chatting(model) as (runtime, manager):
        stopped: RunRecord = await _stopped_in_its_second_step(runtime, manager)
        resumed: RunRecord = await manager.resume_on(stopped.id, "ollama:backup-model")
        assert (await manager.wait(resumed.id)).status == "done"
        assert (resumed.thread_id, resumed.source, resumed.goal) == (stopped.thread_id, RESUME_SOURCE, _GOAL)
        assert (resumed.model, model.requests[-1].model) == ("ollama:backup-model", "backup-model")
        assert "echo one" in str(model.requests[-1].messages)
        kept: ChatChoices | None = await runtime.store.chat_choices(stopped.thread_id)
        assert kept is not None and kept.model == SCRIPTED_MODEL


async def test_a_task_on_a_picked_model_stays_there_until_the_owner_picks_another_in_its_chat() -> None:
    """Item 4048: the chat's own model is no pick over the task's. Continue took a stopped task back to the model that
    had just reached its limit."""
    model: _Recording = _Recording([_FIRST, _WAITS, _WAITS, _WAITS, _FINISH])
    async with _chatting(model) as (runtime, manager):
        stopped: RunRecord = await _stopped_in_its_second_step(runtime, manager)
        moved: RunRecord = await manager.resume_on(stopped.id, "ollama:backup-model")
        await _stopped_at(runtime, manager, moved, 1)
        again: RunRecord = await manager.resume(moved.id)
        assert again.model == "ollama:backup-model"
        await _stopped_at(runtime, manager, again, 1)
        kept: ChatChoices | None = await runtime.store.chat_choices(stopped.thread_id)
        assert kept is not None and kept.model == SCRIPTED_MODEL
        await runtime.store.set_chat_choices(
            stopped.thread_id, kept.model_copy(update={"model": "ollama:the-owners-pick"})
        )
        picked: RunRecord = await manager.resume(again.id)
        assert (picked.model, (await manager.wait(picked.id)).status) == ("ollama:the-owners-pick", "done")
