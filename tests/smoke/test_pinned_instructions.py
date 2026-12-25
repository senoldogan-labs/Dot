"""A chat keeps the instructions it began with (item 2268): the second message of a chat sends the first one's system
message though a bot was made meanwhile, and a note under it says so, once; a rewind that takes the note out has it
written again; another approval mode writes the instructions again; a chat deleted takes what it kept with it. A
scripted model plays the runs; no model is called and nothing leaves the Mac."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime, tzinfo
from typing import Self

import pytest

from dotagent.agent import prompt
from dotagent.agent.loop import FREE_MODE_LINE
from dotagent.agent.manager import RunManager
from dotagent.agent.prompt_pin import CHANGES_LEAD, PIN_EVENT
from dotagent.config import load_default_config
from dotagent.core.types import JsonObject
from dotagent.evals.runner import SCRIPTED_MODEL, eval_config, eval_environment, scratch_home
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.router import parse_model_ref
from dotagent.llm.types import ChatRequest, DeltaSink, Message, ModelInfo, ModelReply
from dotagent.policy.types import ApprovalMode
from dotagent.runtime import Runtime, close_runtime, open_runtime
from dotagent.store.db import PROMPT_PIN_KEY
from dotagent.store.models import EventRecord, RunRecord
from dotagent.tools.delegate import DELEGATE_SOURCE
from dotagent.tools.shell import read_login_env

pytestmark = pytest.mark.asyncio

_PROVIDER: str = parse_model_ref(SCRIPTED_MODEL).provider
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


async def _message(manager: RunManager, text: str, thread_id: str | None, approvals: ApprovalMode) -> RunRecord:
    run: RunRecord = await manager.start(
        text, "task", SCRIPTED_MODEL, thread_id, "ui", None, None, "standard", None, approvals, False, ()
    )
    assert (await manager.wait(run.id)).status == "done"
    return run


async def _pin_event(runtime: Runtime, run_id: str) -> JsonObject:
    events: list[EventRecord] = await runtime.store.events_of_kind(run_id, PIN_EVENT, 5)
    assert len(events) == 1
    return events[0].data


def _notes(messages: Sequence[Message]) -> list[str]:
    return [message.content for message in messages if message.role == "user" and CHANGES_LEAD in message.content]


async def test_a_bot_made_between_two_messages_leaves_the_system_message_as_it_was_and_is_told_in_a_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # This test changes only the team. A wall-clock midnight also changes the listed environment, which is covered
    # separately by test_prompt_pin.py. Freeze only the instruction date, not the turn clock or other run timing.
    class InstructionDate(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls(2026, 12, 24, 12, tzinfo=tz)

    monkeypatch.setattr(prompt, "datetime", InstructionDate)
    model: _Recording = _Recording([_FINISH] * 4)
    async with _chatting(model) as (runtime, manager):
        await runtime.store.create_agent("Scout", "Finds leads", "", None, None, (), None, None)
        first: RunRecord = await _message(manager, "Find three leads.", None, "yolo")
        began: Message = model.requests[0].messages[0]
        assert "Scout: Finds leads" in began.content
        assert await _pin_event(runtime, first.id) == {"reason": "first", "changed": [], "told": False}
        await runtime.store.create_agent("Editor", "Edits the copy", "", None, None, (), None, None)
        second: RunRecord = await _message(manager, "And write to the first.", first.thread_id, "yolo")
        sent: tuple[Message, ...] = model.requests[1].messages
        # The same bytes: the provider reads the instructions and the first message's history from its cache.
        assert sent[0] == began and "Editor" not in sent[0].content
        assert await _pin_event(runtime, second.id) == {"reason": "kept", "changed": ["team"], "told": True}
        [note] = _notes(sent)
        assert "Team:\nNow also:\n  - Editor: Edits the copy" in note and "Scout" not in note
        # The third message finds nothing new: the note of the second stands before it, and no other is written.
        third: RunRecord = await _message(manager, "Thanks.", first.thread_id, "yolo")
        assert model.requests[2].messages[0] == began
        assert _notes(model.requests[2].messages) == [note]
        assert await _pin_event(runtime, third.id) == {"reason": "kept", "changed": ["team"], "told": False}
        # Another approval mode is another rule: the instructions are written again, as they stand now.
        asked: RunRecord = await _message(manager, "Once more.", first.thread_id, "ask")
        rewritten: Message = model.requests[3].messages[0]
        assert rewritten != began and "Editor: Edits the copy" in rewritten.content
        assert (await _pin_event(runtime, asked.id))["reason"] == "rules"


async def test_a_note_a_rewind_took_out_of_the_chat_is_written_again_and_a_deleted_chat_keeps_nothing() -> None:
    """Whether the chat was told is read from its history: the rewind of the latest run deletes the message that held
    the note without writing the history anew, and the next run tells it again (the pre-push review of this item)."""
    model: _Recording = _Recording([_FINISH] * 3)
    async with _chatting(model) as (runtime, manager):
        await runtime.store.create_agent("Scout", "Finds leads", "", None, None, (), None, None)
        first: RunRecord = await _message(manager, "Find three leads.", None, "yolo")
        began: Message = model.requests[0].messages[0]
        await runtime.store.create_agent("Editor", "Edits the copy", "", None, None, (), None, None)
        second: RunRecord = await _message(manager, "And write to the first.", first.thread_id, "yolo")
        [note] = _notes(model.requests[1].messages)
        await runtime.store.rewind_chat(second.id, [run.id for run in await runtime.store.runs_from(second.id)])
        again: RunRecord = await _message(manager, "Write to the second one.", first.thread_id, "yolo")
        sent: tuple[Message, ...] = model.requests[2].messages
        assert sent[0] == began
        assert _notes(sent) == [note]
        assert await _pin_event(runtime, again.id) == {"reason": "kept", "changed": ["team"], "told": True}
        # The pin stands in the key/value table under the chat's id and goes with the chat.
        assert await runtime.store.kv_get(f"{PROMPT_PIN_KEY}{first.thread_id}") is not None
        await runtime.store.delete_threads([first.thread_id])
        assert await runtime.store.kv_get(f"{PROMPT_PIN_KEY}{first.thread_id}") is None


async def test_a_part_delegated_to_a_plain_helper_keeps_no_instructions() -> None:
    """A helper's chat of its own is followed by no second run: it sends the instructions of the moment and keeps
    nothing (dozens of them a day would each leave some thousands of characters behind)."""
    model: _Recording = _Recording([_FINISH])
    async with _chatting(model) as (runtime, manager):
        run: RunRecord = await manager.start(
            "Count the files.", "task", SCRIPTED_MODEL, None, DELEGATE_SOURCE, None, None, "standard", None, "yolo",
            False, (),
        )  # fmt: skip
        assert (await manager.wait(run.id)).status == "done"
        assert await runtime.store.events_of_kind(run.id, PIN_EVENT, 5) == []
        assert await runtime.store.kv_get(f"{PROMPT_PIN_KEY}{run.thread_id}") is None


async def test_a_run_in_free_mode_reads_the_rules_it_is_decided_by_and_the_next_one_its_own_again() -> None:
    """Item 4100: free mode is decided as yolo, so the run is told yolo's rules, the wait of a payment among them, and
    no preset; its line says how it differs. With free mode off, the chat's next message is told its own rules."""
    model: _Recording = _Recording([_FINISH] * 2)
    async with _chatting(model) as (runtime, manager):
        runtime.approvals.switch_free(True)
        first: RunRecord = await _message(manager, "Find three leads.", None, "ask")
        free: str = model.requests[0].messages[0].content
        assert "yolo: nothing waits for the user but a payment" in free and FREE_MODE_LINE.strip() in free
        assert "- Approval preset: " not in free
        runtime.approvals.switch_free(False)
        await _message(manager, "And three more.", first.thread_id, "ask")
        asked: str = model.requests[1].messages[0].content
        assert "yolo: nothing waits" not in asked and "free mode is on" not in asked
        assert "- Approval preset: " in asked
