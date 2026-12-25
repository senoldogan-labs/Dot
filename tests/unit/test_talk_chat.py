"""A Talk call's words are messages of its chat as they happen (item 2883).

The owner's spoken line is the ``goal`` of a run of the chat (source ``voice``, no model), its growing transcript the
live ``heard`` events, and the words Dot says in answer stream as ``delta`` events and end as the run's result: the
events a typed chat's view already draws. The tests run the real manager and store, with the captions Cadence sends the
page; none of them needs the voice, a model or the network.
"""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from dotagent.agent.manager import RunManager
from dotagent.config import load_default_config
from dotagent.core.errors import RunConflict
from dotagent.events import EventBus, Subscription
from dotagent.store.db import Store
from dotagent.store.models import EventRecord, RunRecord, ThreadRecord
from dotagent.voice import talk_chat
from dotagent.voice.talk_chat import HEARD_EVENT, TalkChat, joined, line_of


def caption(who: str, text: str, *, final: bool = False) -> dict[str, object]:
    return {"type": "caption", "who": who, "text": text, "final": final}


class Rig:
    """The real manager over a real store and bus, a chat, and the chat's events as a view hears them. The manager's
    runtime is a stand-in for what it does not touch here (the policy, the models, the terminals), as it is where the
    whole runtime does not open."""

    def __init__(
        self, store: Store, bus: EventBus, manager: RunManager, thread: ThreadRecord, feed: Subscription
    ) -> None:
        self.store: Store = store
        self.manager: RunManager = manager
        self.thread: ThreadRecord = thread
        self.feed: Subscription = feed
        self.chat: TalkChat = TalkChat(manager, store, bus, thread.id)
        self.queue_moved: AsyncMock = AsyncMock()

    async def settle(self) -> None:
        """Wait for the writer to take the batch and release it after its last store write."""
        async with asyncio.timeout(5):
            while True:
                async with self.chat._lock:
                    if self.chat._queue.empty():
                        return
                await asyncio.sleep(0)

    def heard(self) -> list[EventRecord]:
        return self.feed.waiting()

    async def runs(self) -> list[RunRecord]:
        return list(reversed(await self.store.list_runs(20, self.thread.id)))


@pytest.fixture
async def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Rig]:
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    bus: EventBus = EventBus(store)
    runtime: MagicMock = MagicMock()
    runtime.config = load_default_config()
    runtime.store = store
    runtime.bus = bus
    runtime.approvals.answering = asyncio.Lock()
    runtime.main_model.current.return_value = "ollama:a"
    manager: RunManager = RunManager(runtime)
    thread: ThreadRecord = await store.create_thread("call", "test")
    async with bus.subscribe(None) as feed:
        made: Rig = Rig(store, bus, manager, thread, feed)
        monkeypatch.setattr(manager, "_follow_queue", made.queue_moved)
        made.chat.start()
        try:
            yield made
        finally:
            await made.chat.finish()
            await store.close()


def test_a_caption_and_a_speech_are_lines_and_any_other_message_is_none() -> None:
    assert line_of(caption("user", "hello", final=True)) is not None
    assert line_of({"type": "speech", "phase": "start", "id": 1}) is not None
    assert line_of({"type": "state", "state": "speaking"}) is None
    assert line_of({"type": "caption", "who": "someone", "text": "x", "final": False}) is None


def test_pieces_of_a_line_that_came_together_are_one_and_a_settled_one_stays() -> None:
    lines = [
        line_of(caption("user", "what")),
        line_of(caption("user", "what is the")),
        line_of(caption("user", "what is the weather", final=True)),
        line_of(caption("agent", "It")),
        line_of(caption("agent", "It is sunny")),
    ]
    assert all(line is not None for line in lines)
    kept = joined([line for line in lines if line is not None])
    assert [(line.kind, line.text, line.final) for line in kept] == [
        ("user", "what is the weather", True),
        ("agent", "It is sunny", False),
    ]


async def test_a_spoken_line_is_a_message_of_the_chat_and_dots_words_stream_into_its_answer(rig: Rig) -> None:
    for line in (
        caption("user", "what is"),
        caption("user", "what is the weather"),
        caption("user", "what is the weather today", final=True),
    ):
        rig.chat.feed(line)
        await rig.settle()
    for line in (
        caption("agent", "It is"),
        caption("agent", "It is sunny"),
        caption("agent", "It is sunny.", final=True),
    ):
        rig.chat.feed(line)
        await rig.settle()
    runs: list[RunRecord] = await rig.runs()
    assert len(runs) == 1
    run: RunRecord = runs[0]
    assert (run.source, run.mode, run.status) == ("voice", "chat", "done")
    assert run.goal == "what is the weather today"
    assert run.result == "It is sunny."
    events: list[EventRecord] = [event for event in rig.heard() if event.run_id == run.id]
    kinds: list[str] = [event.kind for event in events]
    assert kinds[:2] == ["run_queued", "run_started"], kinds
    assert kinds[-1] == "run_finished"
    heard = [event.data["text"] for event in events if event.kind == HEARD_EVENT]
    assert heard[0] == "what is" and heard[-1] == "what is the weather today"
    assert all(event.id == 0 for event in events if event.kind in (HEARD_EVENT, "delta"))
    said: str = "".join(str(event.data["text"]) for event in events if event.kind == "delta")
    assert said == "It is sunny."
    assert all(event.data["says"] == "message" for event in events if event.kind == "delta")


async def test_the_owners_next_line_is_the_next_run_and_a_late_writing_down_of_the_answered_line_is_not(
    rig: Rig,
) -> None:
    rig.chat.feed(caption("user", "first question", final=True))
    rig.chat.feed({"type": "speech", "phase": "start", "id": 1})
    rig.chat.feed(caption("agent", "First answer."))
    await rig.settle()
    # Google's late writing-down of the line being answered comes while the voice speaks.
    rig.chat.feed(caption("user", "question", final=True))
    rig.chat.feed(caption("agent", "First answer.", final=True))
    rig.chat.feed({"type": "speech", "phase": "end", "id": 1})
    await rig.settle()
    rig.chat.feed(caption("user", "second question", final=True))
    await rig.settle()
    runs: list[RunRecord] = await rig.runs()
    assert [run.goal for run in runs] == ["first question", "second question"]
    assert runs[0].result == "First answer."
    assert runs[1].status == "running"


async def test_a_task_the_voice_hands_over_ends_the_spoken_run_first_and_its_late_final_is_not_a_second_message(
    rig: Rig,
) -> None:
    rig.chat.feed(caption("user", "check my mail"))
    await rig.settle()
    await rig.chat.hand_over()
    runs: list[RunRecord] = await rig.runs()
    assert [(run.goal, run.status) for run in runs] == [("check my mail", "done")]
    # The chat is free for the task's run.
    task: RunRecord = await rig.store.create_run(
        rig.thread.id, "task", "task", "ollama:a", None, "voice", "medium", "standard", None, "ask", False, None, "o"
    )
    await rig.store.end_run(task.id, "done", "done", {"status": "done"})
    # The line's settled caption comes after the work call: the same line, said again with more.
    rig.chat.feed(caption("user", "check my mail please", final=True))
    await rig.settle()
    spoken: list[RunRecord] = [run for run in await rig.runs() if run.id == runs[0].id]
    assert spoken[0].goal == "check my mail please"
    assert len(await rig.runs()) == 2
    # What Dot says of the task's answer is the task's message, not a run of this chat.
    rig.chat.feed(caption("agent", "Your mail is read.", final=True))
    await rig.settle()
    assert len(await rig.runs()) == 2


async def test_a_run_at_work_in_the_chat_keeps_the_line_out_and_the_next_line_tries_again(rig: Rig) -> None:
    # A run holding the chat, as a typed message's or a task's does (here a spoken run of another call).
    held: RunRecord = await rig.manager.open_spoken(rig.thread.id, "typed")
    rig.chat.feed(caption("user", "spoken while a run works", final=True))
    await rig.settle()
    assert [run.id for run in await rig.runs()] == [held.id]
    await rig.manager.end_spoken(held, "ok")
    rig.chat.feed(caption("user", "second line", final=True))
    await rig.settle()
    assert [run.goal for run in await rig.runs()] == ["typed", "second line"]


async def test_the_open_run_holds_the_chat_until_it_ends_and_a_quiet_call_frees_it(rig: Rig) -> None:
    run: RunRecord = await rig.manager.open_spoken(rig.thread.id, "hello")
    with pytest.raises(RunConflict):
        await rig.manager.open_spoken(rig.thread.id, "again")
    await rig.manager.end_spoken(run, "Hi.")
    again: RunRecord = await rig.manager.open_spoken(rig.thread.id, "again")
    await rig.manager.end_spoken(again, "")
    # The end of each moves the chat's queue on, as any run's end does.
    assert [call.args[1] for call in rig.queue_moved.await_args_list] == ["done", "done"]
    assert [(run.goal, run.status, run.result) for run in await rig.runs()] == [
        ("hello", "done", "Hi."),
        ("again", "done", ""),
    ]


async def test_the_end_of_the_call_ends_the_open_run(rig: Rig) -> None:
    rig.chat.feed(caption("user", "are you there"))
    await rig.settle()
    await rig.chat.finish()
    runs: list[RunRecord] = await rig.runs()
    assert [(run.goal, run.status) for run in runs] == [("are you there", "done")]


async def test_feeding_the_chat_never_waits_for_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The call's captions go to the page first and to the chat beside it: a chat whose store is stuck holds nothing."""
    monkeypatch.setattr(talk_chat, "HAND_OVER_S", 0.1)
    writing: asyncio.Event = asyncio.Event()

    async def stalled_open(_thread: str, _words: str) -> RunRecord:
        writing.set()
        return await asyncio.Future[RunRecord]()

    manager: Mock = Mock(spec=RunManager, open_spoken=stalled_open)
    chat: TalkChat = TalkChat(manager, Mock(), Mock(spec=EventBus), "chat")
    chat.start()
    try:
        started: float = time.monotonic()
        for index in range(200):
            chat.feed(caption("user", f"word {index}"))
            chat.feed({"type": "speech", "phase": "start", "id": index})
        assert time.monotonic() - started < 0.1
        await asyncio.wait_for(writing.wait(), 3)
        # A task the voice hands over waits no longer than its bound for a chat that does not answer.
        waited: float = time.monotonic()
        await chat.hand_over()
        assert time.monotonic() - waited < 1
    finally:
        await chat.finish()
