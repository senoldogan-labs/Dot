"""A message typed after a run that failed or was cut off tells the next run how that run ended, and
hands it that run's plan (item 4063). The message decides whether to go on: the note never says to. A scripted model
plays the runs; no model is called and nothing leaves the Mac."""

import asyncio
from collections.abc import Sequence

import pytest
from test_stopped_run_goes_on import _chatting, _Recording

from dotagent.agent.continuity import OPENING_FOLDED_EVENT
from dotagent.agent.manager import RunManager
from dotagent.agent.resume import RESUMED_EVENT
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import Message, user_message
from dotagent.store.models import EventRecord, RunRecord, ThreadRecord
from dotagent.tools.meta import FINISH_TOOL, UPDATE_PLAN_TOOL

pytestmark = pytest.mark.asyncio

_GOAL: str = "Publish the release notes on the site."
_STEP: str = "Upload the page"
_WAIT_S: float = 30.0
_NOTE: str = "[system note] The run that was working in this chat"


def _call(tool: str, arguments: dict[str, object]) -> ScriptedTurn:
    return ScriptedTurn(text="", calls=(ScriptedCall.model_validate({"tool": tool, "arguments": arguments}),))


def _finish(answer: str, success: bool) -> ScriptedTurn:
    return _call(FINISH_TOOL, {"answer": answer, "success": success})


_PLAN: ScriptedTurn = _call(
    UPDATE_PLAN_TOOL, {"steps": [{"text": _STEP, "status": "in_progress"}], "targets": "100 readers by Friday"}
)
_SKIP: ScriptedTurn = _call(UPDATE_PLAN_TOOL, {"steps": [{"text": _STEP, "status": "skipped"}]})


async def _run(manager: RunManager, text: str, thread_id: str | None) -> RunRecord:
    """A message of the owner's typed in the app, and the run it starts, ended."""
    run: RunRecord = await manager.start(
        text, "task", SCRIPTED_MODEL, thread_id, "ui", None, None, "standard", None, "yolo", False, ()
    )
    return await manager.wait(run.id)


def _opening(model: _Recording, text: str) -> str:
    """The opening message of the run that ``text`` started: the user message that ends with those words."""
    for request in model.requests:
        said: list[Message] = [
            message for message in request.messages if message.role == "user" and message.content.endswith(text)
        ]
        if said:
            return said[-1].content
    raise AssertionError(f"no run read {text!r}")


async def test_a_message_after_a_failed_run_is_told_it_failed_and_takes_its_plan() -> None:
    # The plan's open step sends a finish back stall_limit (4) times before the run ends.
    failing: Sequence[ScriptedTurn] = (_PLAN, *[_finish("The upload was refused.", False)] * 5)
    model: _Recording = _Recording([*failing, _SKIP, _finish("Skipped it.", True)])
    async with _chatting(model) as (runtime, manager):
        failed: RunRecord = await _run(manager, _GOAL, None)
        assert failed.status == "failed", failed.result
        model.requests.clear()
        after: RunRecord = await _run(manager, "What is the weather like?", failed.thread_id)
        assert (after.goal, after.status) == ("What is the weather like?", "done")
        said: str = _opening(model, "What is the weather like?")
        assert said.startswith(f"{_NOTE} failed after {failed.steps} steps.")
        assert "It asks for something else: do that" in said and "check first" in said
        # Dot's own words alone, and none that send the new run back to the old task.
        assert _GOAL not in said and "You go on with it" not in said
        # It resumes nothing: it is not held to what the failed run owed, checked or did.
        assert await runtime.store.events_of_kind(after.id, RESUMED_EVENT, 2) == []
        plan: EventRecord | None = await runtime.store.last_event(failed.id, "plan")
        taken: list[EventRecord] = await runtime.store.events_of_kind(after.id, "plan", 5)
        assert plan is not None and taken[0].data["steps"] == plan.data["steps"]
        # Its targets stay behind: the goal check would hold this answer to them.
        assert plan.data["targets"] and all(event.data["targets"] == "" for event in taken)


@pytest.mark.parametrize("read_a_page", [False, True])
async def test_the_run_that_takes_the_plan_is_as_trusted_as_the_run_it_comes_from(read_a_page: bool) -> None:
    model: _Recording = _Recording([_SKIP, _finish("Answered.", True)])
    async with _chatting(model) as (runtime, manager):
        thread: ThreadRecord = await runtime.store.create_thread("Release notes", "ui")
        failed: RunRecord = await runtime.store.create_run(
            thread.id, _GOAL, "task", SCRIPTED_MODEL, None, "ui", None, "standard", None, "yolo", False, None, None
        )
        await runtime.store.add_event(failed.id, "run_queued", {"tainted": read_a_page})
        await runtime.store.add_event(failed.id, "plan", {"steps": [{"text": _STEP, "status": "in_progress"}]})
        await runtime.store.finish_run(failed.id, "failed", "The upload was refused.")
        after: RunRecord = await _run(manager, "What is the weather like?", thread.id)
        queued: EventRecord | None = await runtime.store.last_event(after.id, "run_queued")
        assert queued is not None and queued.data["tainted"] is read_a_page


async def test_a_message_after_a_cut_off_run_is_told_how_it_was_cut_off() -> None:
    waits: ScriptedTurn = _call("shell", {"command": "sleep 300"})
    model: _Recording = _Recording([waits, _finish("Done.", True)])
    async with _chatting(model) as (runtime, manager):
        async with runtime.bus.subscribe_kinds(frozenset({"tool_call"})) as called:
            run: RunRecord = await manager.start(
                _GOAL, "task", SCRIPTED_MODEL, None, "ui", None, None, "standard", None, "yolo", False, ()
            )
            await asyncio.wait_for(called.queue.get(), _WAIT_S)
        manager.cut_off(run.id)
        cut: RunRecord = await manager.wait(run.id)
        model.requests.clear()
        await _run(manager, "go on", cut.thread_id)
        said: str = _opening(model, "go on")
        assert said.startswith(f"{_NOTE} was cut off") and "told to end" in said
        assert "1 cut off while it ran" in said


async def test_a_run_on_dots_own_loop_holds_every_step_unless_a_note_folded_them() -> None:
    """Item 4122: Dot's own loop is sent the whole chat, so the note's words stand as they are and no correction
    lengthens the prompt. A continuity note from before the run it goes on from folded nothing of that run, whose
    steps all stand after the note, and so does one written since it began that took in only older work; the words
    stand then too. Once the run's own steps were folded into the summary, the opening says this session did not take
    every step itself and what it holds instead."""
    failing: Sequence[ScriptedTurn] = (_PLAN, *[_finish("The upload was refused.", False)] * 5)
    going_on: Sequence[ScriptedTurn] = (_SKIP, _finish("Done.", True))
    model: _Recording = _Recording([*failing, *going_on] * 4)
    async with _chatting(model) as (runtime, manager):
        failed: RunRecord = await _run(manager, _GOAL, None)
        model.requests.clear()
        await _run(manager, "go on", failed.thread_id)
        said: str = _opening(model, "go on")
        assert "holds what it did" in said and "did not take every step" not in said
        # The whole chat went with it: the failed run's goal and its step are in the request itself.
        sent: list[Message] = model.requests[0].messages
        assert any(_GOAL in message.content for message in sent)
        assert any(message.role == "tool" for message in sent)
        # A fold, then a run that fails after it: the note stands in the history the next run is sent, and every
        # step of the run it goes on from stands after the note, so no correction.
        note: Message = user_message(
            "[Continuity note - compaction 1 of this run. The older steps are summarised here.]", ()
        )
        await runtime.store.replace_messages(failed.thread_id, [note])
        again: RunRecord = await _run(manager, _GOAL, failed.thread_id)
        assert again.status == "failed", again.result
        model.requests.clear()
        await _run(manager, "go on again", failed.thread_id)
        said = _opening(model, "go on again")
        assert "holds what it did" in said and "did not take every step" not in said, said
        assert any(message.content.startswith("[Continuity note") for message in model.requests[0].messages)
        # A run that fails, and a fold since it began that takes in only what stood before it: the history is written
        # anew, and every step of the run still stands after the note.
        last: RunRecord = await _run(manager, _GOAL, failed.thread_id)
        assert last.status == "failed", last.result
        kept: list[Message] = await runtime.store.load_messages(failed.thread_id, 0)
        began: int = max(index for index, message in enumerate(kept) if message.content.startswith(_GOAL))
        await runtime.store.replace_messages(failed.thread_id, [note, *kept[began:]])
        model.requests.clear()
        await _run(manager, "go on after it", failed.thread_id)
        said = _opening(model, "go on after it")
        assert "holds what it did" in said and "did not take every step" not in said, said
        # The fold that takes the run itself in: its steps are the summary's now, as the run recorded
        # when it folded, and the opening is corrected.
        last = await _run(manager, _GOAL, failed.thread_id)
        assert last.status == "failed", last.result
        await runtime.bus.emit(last.id, OPENING_FOLDED_EVENT, {}, True)
        await runtime.store.replace_messages(
            failed.thread_id,
            [user_message("[Continuity note - compaction 2 of this run. The older steps are summarised here.]", ())],
        )
        model.requests.clear()
        await _run(manager, "go on from there", failed.thread_id)
        said = next(
            message.content
            for request in model.requests
            for message in request.messages
            if message.role == "user" and "go on from there" in message.content
        )
        assert "holds what it did" in said and "did not take every step of that run itself" in said, said
        assert "read back with recall" in said
        # The fold took the steps themselves out of what this run was sent.
        assert not any(message.role == "tool" for message in model.requests[0].messages)
