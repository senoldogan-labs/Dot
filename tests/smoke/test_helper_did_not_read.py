"""The owner's words to a helper that ends before reading them are not lost in silence (item 4085): they are told once
that the message was not read, its words stay on the helper's run, and no run reads them or is started with them. A
scripted model plays the runs; no model is called and nothing leaves the Mac."""

import asyncio

import pytest
from test_stopped_run_goes_on import _chatting, _Recording

from dotagent.agent.manager import RunManager
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.events import SYSTEM_RUN_ID
from dotagent.llm.types import Message
from dotagent.notify.owner import OWNER_TOLD_EVENT
from dotagent.runtime import Runtime
from dotagent.store.models import NO_PICKS, EventRecord, RunRecord

pytestmark = pytest.mark.asyncio

_WAIT_S: float = 30.0
_WORDS: str = "Use the blue logo, not the red one."
_SLEEPS: ScriptedTurn = ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 300"}),))


async def _at_work(runtime: Runtime, manager: RunManager, goal: str, source: str, parent: str | None) -> RunRecord:
    """A run in the middle of a long command."""
    async with runtime.bus.subscribe_kinds(frozenset({"tool_call"})) as called:
        run: RunRecord = await manager.start_picked(
            goal, "task", SCRIPTED_MODEL, None, source, parent, None, "standard", None, "yolo", False, (),
            NO_PICKS, owner_words=(),
        )  # fmt: skip
        while (await asyncio.wait_for(called.queue.get(), _WAIT_S)).run_id != run.id:
            pass
    return run


async def test_a_message_a_helper_ended_without_reading_is_told_once_and_kept_on_its_run() -> None:
    model: _Recording = _Recording([_SLEEPS, _SLEEPS])
    async with _chatting(model) as (runtime, manager):
        parent: RunRecord = await _at_work(runtime, manager, "Make the page.", "ui", None)
        helper: RunRecord = await _at_work(runtime, manager, "Draw the logo.", "delegate", parent.id)
        told: list[EventRecord] = []
        async with runtime.bus.subscribe_kinds(frozenset({OWNER_TOLD_EVENT})) as tells:
            manager.steer(helper.id, _WORDS, (), sent_as="key-of-the-phone")
            manager.cancel(helper.id)
            await manager.wait(helper.id)
            while not tells.queue.empty():
                told.append(tells.queue.get_nowait())
        asked: int = len(model.requests)
        notes: list[EventRecord] = await runtime.store.events_of_kind(helper.id, "steer", 5)
        messages: list[Message] = await runtime.store.load_messages(helper.thread_id, 0)
        queued: int = len(await runtime.store.list_queued(parent.thread_id))
        manager.cancel(parent.id)
        await manager.wait(parent.id)

    [tell] = told
    assert tell.run_id == SYSTEM_RUN_ID and tell.data["url"] == f"#/runs/{helper.id}"
    assert "not read" in tell.data["title"] + tell.data["text"] and _WORDS in str(tell.data["text"])
    # Kept where the owner can see it, on the helper's run, as Dot's line: not as a message that run read.
    [note] = notes
    assert "was not read" in str(note.data["text"]) and _WORDS in str(note.data["text"])
    assert (note.data["of_dot"], note.data["vouches"], note.data["sent_as"]) == (True, False, "key-of-the-phone")
    # And sent nowhere: no run's history holds it, nothing waits in a queue, and no model was asked again.
    assert not any(_WORDS in message.content for message in messages)
    assert queued == 0 and asked == 2
