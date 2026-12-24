"""How a run on OpenCode ends (item 552), on a real store and bus with no OpenCode server: the run's limits
(``run_max_minutes`` and ``run_max_tokens``) bind its agent as they bind Dot's own loop, and a reply that stopped at
the model's output limit ends the run failed, not done with half an answer."""

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
import pytest_asyncio

from dotagent.agent.attachments import RunInbox, UserInput
from dotagent.agent.handover import ChatCalls
from dotagent.agent.limits import LIMIT_EVENT, RunLimits
from dotagent.agent.loop import AgentRun, RunOutcome
from dotagent.core.errors import OpenCodeError
from dotagent.core.types import JsonObject
from dotagent.events import EventBus
from dotagent.llm.types import Message
from dotagent.opencode import events
from dotagent.opencode import run as run_module
from dotagent.opencode.events import (
    Compacted,
    Delivered,
    PartSeen,
    PermissionAsked,
    Piece,
    StepEnded,
    StepStarted,
    ToolSeen,
)
from dotagent.opencode.run import _Follow, _outcome, _Step
from dotagent.opencode.server import OpenCodeServer, PromptFile
from dotagent.store.db import Store
from dotagent.store.endings import PREFIX_CUT_SHORT, PREFIX_LIMIT, classify_ending
from dotagent.store.models import EventRecord, RunRecord, ThreadRecord
from dotagent.tools.meta import FinishArgs

GOAL: str = "Collect the figures of the quarter."
IDLE_STATUS: JsonObject = {"type": "session.execution.succeeded", "data": {"sessionID": "ses_1"}}


@dataclass
class _Server:
    """What the run asks of OpenCode's server: the prompts it sends the agent."""

    prompts: list[str] = field(default_factory=list)

    async def prompt(self, session_id: str, text: str, files: tuple[PromptFile, ...]) -> str:
        self.prompts.append(text)
        return f"in_{len(self.prompts)}"


@dataclass(frozen=True)
class Room:
    store: Store
    bus: EventBus
    run: RunRecord


@pytest_asyncio.fixture
async def room(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Room]:
    monkeypatch.setenv("DOT_HOME", str(tmp_path / "home"))
    store: Store = await Store.open(tmp_path / "dot.db", tmp_path / "images")
    try:
        thread: ThreadRecord = await store.create_thread("opencode", "test")
        run: RunRecord = await store.create_run(
            thread.id, GOAL, "task", "opencode:big-pickle", None, "test", "medium", "standard", None, "yolo", False,
            None, None,
        )  # fmt: skip
        yield Room(store=store, bus=EventBus(store), run=run)
    finally:
        await store.close()


def _follow(room: Room, server: _Server, limits: RunLimits | None, worked_s: float, tmp_path: Path) -> _Follow:
    """The following of a run that began ``worked_s`` seconds ago, with ``limits``; ``m1`` is the agent's message."""
    agent: AgentRun = cast(
        AgentRun,
        SimpleNamespace(inbox=RunInbox(), run=room.run, runtime=SimpleNamespace(store=room.store, bus=room.bus)),
    )
    follow: _Follow = _Follow(
        agent=agent,
        server=cast(OpenCodeServer, server),
        session_id="ses_1",
        directory=tmp_path,
        vision=False,
        queue=asyncio.Queue(),
        door="dot_1a2b3c4d_",
        silence_s=600.0,
        chat=ChatCalls(room.store, room.run.thread_id, 4000, False),
        started=time.monotonic() - worked_s,
        limits=limits,
    )
    follow.assistants["m1"] = _Step(started=time.monotonic())
    return follow


_PARTS = count()


def _step(reason: str, tokens: int = 100) -> StepEnded:
    return StepEnded(
        part_id=f"p{next(_PARTS)}",
        message_id="m1",
        input_tokens=tokens,
        output_tokens=0,
        cached_tokens=0,
        reason=reason,
    )


async def test_an_agent_that_goes_on_past_the_time_limit_is_told_once_and_then_the_run_is_over(
    room: Room, tmp_path: Path
) -> None:
    server: _Server = _Server()
    follow: _Follow = _follow(room, server, RunLimits(max_minutes=30, max_tokens=0), 3600.0, tmp_path)
    # The first step that ends past the limit tells the agent to stop and answer.
    assert not await follow.seen(_step("tool-calls"))
    assert follow.told is not None and follow.over is None
    (note,) = server.prompts
    assert "limit of this run is reached" in note and "60.0 of 30 minutes" in note
    stored: list[EventRecord] = await room.store.events_of_kind(room.run.id, LIMIT_EVENT, 10)
    assert [event.data["max_minutes"] for event in stored] == [30.0]
    # The step under way when the note arrived has not read it; the one after has, and the agent still goes on.
    assert not await follow.seen(_step("tool-calls"))
    assert follow.over is None
    assert await follow.seen(_step("tool-calls"))
    assert follow.over is not None and server.prompts == [note]
    ended: RunOutcome = _outcome(follow, "Most of the figures are in.", room.run)
    assert ended.status == "failed" and ended.result.startswith(PREFIX_LIMIT)
    assert "Most of the figures are in." in ended.result
    assert classify_ending(ended.status, ended.result) == "limit"


async def test_an_agent_that_answers_when_it_is_told_ends_the_run_done(room: Room, tmp_path: Path) -> None:
    server: _Server = _Server()
    follow: _Follow = _follow(room, server, RunLimits(max_minutes=30, max_tokens=0), 3600.0, tmp_path)
    assert not await follow.seen(_step("tool-calls"))
    assert len(server.prompts) == 1
    # Its next step ends with an answer, not with a call: the agent is done, and the run says so.
    assert not await follow.seen(_step("stop"))
    assert follow.over is None
    follow.answer = "The figures: 1, 2, 3."
    assert _outcome(follow, follow.answer, room.run) == RunOutcome(status="done", result=follow.answer, needs="")


async def test_a_limit_of_tokens_counts_the_steps_of_the_run(room: Room, tmp_path: Path) -> None:
    server: _Server = _Server()
    follow: _Follow = _follow(room, server, RunLimits(max_minutes=0, max_tokens=150), 1.0, tmp_path)
    assert not await follow.seen(_step("tool-calls", 100))
    assert follow.told is None and server.prompts == []
    assert not await follow.seen(_step("tool-calls", 100))
    assert follow.told is not None and follow.told.tokens == 200 and len(server.prompts) == 1


async def test_a_run_inside_its_limits_or_without_any_is_not_told_anything(room: Room, tmp_path: Path) -> None:
    server: _Server = _Server()
    inside: _Follow = _follow(room, server, RunLimits(max_minutes=30, max_tokens=1_000_000), 60.0, tmp_path)
    for _ in range(4):
        assert not await inside.seen(_step("tool-calls"))
    unbounded: _Follow = _follow(room, server, None, 100_000.0, tmp_path)
    for _ in range(4):
        assert not await unbounded.seen(_step("tool-calls"))
    assert (inside.told, unbounded.told, server.prompts) == (None, None, [])


@pytest.mark.parametrize("reason", ["length", "content-filter"])
async def test_a_reply_cut_short_ends_the_run_failed_with_what_cut_it(room: Room, tmp_path: Path, reason: str) -> None:
    follow: _Follow = _follow(room, _Server(), None, 1.0, tmp_path)
    assert not await follow.seen(_step(reason))
    ended: RunOutcome = _outcome(follow, "The first half of the answer and", room.run)
    assert ended.status == "failed" and ended.result.startswith(PREFIX_CUT_SHORT)
    assert f"ended with '{reason}'" in ended.result
    assert classify_ending(ended.status, ended.result) == "cut_short"


async def test_a_run_that_stopped_of_its_own_accord_is_done_with_its_answer_or_a_line_that_says_it_gave_none(
    room: Room, tmp_path: Path
) -> None:
    follow: _Follow = _follow(room, _Server(), None, 1.0, tmp_path)
    assert not await follow.seen(_step("stop"))
    assert _outcome(follow, "All done.", room.run) == RunOutcome(status="done", result="All done.", needs="")
    empty: RunOutcome = _outcome(follow, "", room.run)
    assert (empty.status, empty.result) == ("done", "OpenCode's agent finished without a closing message.")


async def test_a_finish_without_success_of_an_asked_run_hands_its_part_back_done(room: Room, tmp_path: Path) -> None:
    """Item 2243: OpenCode's agent of a run another run asked (a helper, a bot) whose finish says it did not get there
    ends done, handed back, its answer kept; the same finish of the owner's own run still ends failed."""
    follow: _Follow = _follow(room, _Server(), None, 1.0, tmp_path)
    assert not await follow.seen(_step("stop"))
    follow.finished = FinishArgs(answer="The form needs a code.", success=False)
    asked: RunRecord = room.run.model_copy(update={"parent_run_id": "run_lead"})
    back: RunOutcome = _outcome(follow, "", asked)
    assert back.status == "done" and back.result.startswith("The form needs a code.")
    assert classify_ending(back.status, back.result) == "handed_back"
    own: RunOutcome = _outcome(follow, "", room.run)
    assert (own.status, own.result) == ("failed", "The form needs a code.")


async def test_a_step_s_streamed_words_and_their_held_tail_come_under_the_step_that_wrote_them(
    room: Room, tmp_path: Path
) -> None:
    """Item 660: the stream holds back the word being written until the step ends (item 551), and the end of a step
    let it go after counting the step, so the tail came under the next step's number: the page opened a second live
    message with it, the first never took the step's ``assistant`` and kept its caret, and the answer came under both.
    A one-line answer is the case the owner met on a Zen free model."""
    follow: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    shown: list[tuple[str, dict[str, object]]] = []

    async def emit(kind: str, data: dict[str, object], persisted: bool) -> None:
        shown.append((kind, data))

    follow.emit = emit  # type: ignore[method-assign]
    words: str = "Merhaba! Size nasıl yardımcı olabilirim?"
    await follow.seen(StepStarted(part_id="start", message_id="m1"))
    await follow.seen(PartSeen(part_id="p1", message_id="m1", kind="text", text=""))
    await follow.seen(Piece(part_id="p1", message_id="m1", text=words))
    await follow.seen(_step("stop"))
    deltas: list[dict[str, object]] = [data for kind, data in shown if kind == "delta"]
    (said,) = [data for kind, data in shown if kind == "assistant"]
    assert deltas and {data["step"] for data in deltas} == {said["step"]} == {1}, shown
    assert "".join(str(data["text"]) for data in deltas) == words == said["text"], shown
    # A task's words on OpenCode may be its answer, which is its last reply: they stream as either (item 1166).
    assert all(data["says"] == "either" for data in deltas), shown


async def test_the_summary_opencode_writes_of_a_full_conversation_is_neither_shown_nor_the_answer(
    room: Room, tmp_path: Path
) -> None:
    """Item 2586: when its context filled, OpenCode wrote a summary of the conversation, and the run streamed it into
    the owner's chat as a reply. OpenCode 2 tells of it apart from the agent's steps: nothing of it streams, it is no
    step and no answer, and what it cost is counted."""
    follow: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    shown: list[tuple[str, dict[str, object]]] = []

    async def emit(kind: str, data: dict[str, object], persisted: bool) -> None:
        shown.append((kind, data))

    follow.emit = emit  # type: ignore[method-assign]
    await follow.seen(Compacted(input_tokens=150_000, output_tokens=2_000))
    assert shown == [] and follow.steps == 0 and follow.answer == ""
    counted: RunRecord | None = await room.store.get_run(room.run.id)
    assert counted is not None and (counted.input_tokens, counted.output_tokens) == (150_000, 2_000)
    # The agent's own reply after it streams and stands as the answer, as before.
    await follow.seen(StepStarted(part_id="start", message_id="m1"))
    await follow.seen(PartSeen(part_id="p1", message_id="m1", kind="text", text=""))
    await follow.seen(Piece(part_id="p1", message_id="m1", text="Sıraladım."))
    await follow.seen(_step("stop"))
    assert [data["text"] for kind, data in shown if kind == "assistant"] == ["Sıraladım."]
    assert follow.answer == "Sıraladım." and follow.steps == 1


async def test_a_call_written_into_the_words_is_neither_stored_nor_the_answer(room: Room, tmp_path: Path) -> None:
    """Item 4042: OpenCode's replies do not pass Dot's router, so the markup of a call left in its words is cut here."""
    follow: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    shown: list[tuple[str, dict[str, object]]] = []

    async def emit(kind: str, data: dict[str, object], persisted: bool) -> None:
        shown.append((kind, data))

    follow.emit = emit  # type: ignore[method-assign]
    bar: str = "\uff5cDSML\uff5c"
    written: str = f"All done.</{bar}parameter>\n</{bar}invoke>\n</{bar}tool_calls>"
    await follow.seen(StepStarted(part_id="start", message_id="m1"))
    await follow.seen(PartSeen(part_id="p1", message_id="m1", kind="text", text=written))
    await follow.seen(_step("stop"))
    assert [data["text"] for kind, data in shown if kind == "assistant"] == ["All done."]
    assert follow.answer == "All done."


def _seen(call_id: str, message_id: str, tool: str) -> ToolSeen:
    return ToolSeen(
        call_id=call_id,
        message_id=message_id,
        tool=tool,
        status="running",
        input={"command": "echo more"},
        output="",
        error="",
        started_ms=None,
        ended_ms=None,
    )


async def test_a_call_of_opencodes_own_tool_after_a_finish_drops_it(room: Room, tmp_path: Path) -> None:
    """Item 1695's pre-push review: a finish ends the run as it says only while the agent makes no call after it; its
    own tools (shell, write) do not go through Dot's door, and a call of one drops the finish too."""
    follow: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    follow.finished_calls.append(FinishArgs(answer="All done.", success=True))
    # A call of the finish's own step ran beside it, not after it: the finish stands (the third review of item 1695).
    follow.finish_step = "m0"
    follow.assistants["m0"] = _Step(started=time.monotonic())
    await follow.tool(_seen("c0", "m0", "shell"))
    assert follow.finished_calls == [FinishArgs(answer="All done.", success=True)]
    await follow.tool(
        ToolSeen(
            call_id="c1",
            message_id="m1",
            tool="shell",
            status="running",
            input={"command": "echo more"},
            output="",
            error="",
            started_ms=None,
            ended_ms=None,
        )
    )
    assert follow.finished_calls == []


def _running(call_id: str, tool: str) -> ToolSeen:
    return ToolSeen(
        call_id=call_id, message_id="m1", tool=tool, status="running", input={}, output="", error="",
        started_ms=None, ended_ms=None,
    )  # fmt: skip


async def test_a_session_that_says_nothing_fails_the_run_unless_a_tool_works_for_it(room: Room, tmp_path: Path) -> None:
    """Item 1940: a session that hangs mid-stream no longer leaves its run working forever."""
    follow: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    follow.silence_s = 0.2
    with pytest.raises(OpenCodeError) as raised:
        async with asyncio.timeout(5.0):
            await follow.follow()
    assert "said nothing for" in raised.value.message and raised.value.context["session"] == "ses_1"
    # A command at work (OpenCode's own or one of Dot's tools) is no silence, however long it takes.
    working: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    working.silence_s = 0.2
    await working.tool(_running("c1", "dot_1a2b3c4d_read_file"))
    assert working.running == {("m1", "c1")} and working.wake_in(time.monotonic()) is None
    working.heard -= 10.0
    assert not await working.quiet()
    # Its end starts the silence again.
    await working.tool(_running("c1", "dot_1a2b3c4d_read_file").model_copy(update={"status": "completed"}))
    assert working.running == set()
    with pytest.raises(OpenCodeError):
        await working.quiet()


async def test_the_time_limit_is_kept_by_the_clock_when_no_step_ends(
    room: Room, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item 1940: past ``run_max_minutes`` with no step ending (a session that hangs), the agent is told once, and the
    run is over a grace later, as it is when the agent goes on regardless."""
    monkeypatch.setattr("dotagent.opencode.run._LIMIT_GRACE_S", 0.2)
    server: _Server = _Server()
    follow: _Follow = _follow(room, server, RunLimits(max_minutes=30, max_tokens=0), 3600.0, tmp_path)
    follow.answer = "Half of the figures."
    async with asyncio.timeout(5.0):
        assert await follow.follow() == "Half of the figures."
    (note,) = server.prompts
    assert "limit of this run is reached" in note
    assert follow.over is not None
    ended: RunOutcome = _outcome(follow, follow.answer, room.run)
    assert ended.status == "failed" and classify_ending(ended.status, ended.result) == "limit"


async def test_idle_only_ends_work_after_the_owner_and_service_have_finished(room: Room, tmp_path: Path) -> None:
    follow = _follow(room, _Server(), None, 0.0, tmp_path)
    await follow.prompt("Count the folder.", ())
    idle = events.SessionIdle(session_id="ses_1")
    await follow.seen(_step("stop"))
    assert not await follow.seen(idle), "the opening prompt has not reached the service"
    await follow.seen(Delivered(inbox_id="in_1"))
    task = asyncio.create_task(asyncio.sleep(0))
    follow.asks.add(task)
    assert not await follow.seen(idle), "an owner approval has not settled"
    await follow.seen(events.SessionBusy())
    await task
    follow.asks.remove(task)
    assert not follow.settled(), "the older idle cannot beat newer work when an approval returns"
    await follow.prompt("Count the second folder too.", ())
    assert not await follow.seen(idle), "the service has not seen the owner's correction"
    await follow.seen(Delivered(inbox_id="in_2"))
    await follow.seen(StepStarted(part_id="start", message_id="m2"))
    await follow.seen(PartSeen(part_id="p2", message_id="m2", kind="text", text="All done."))
    assert not await follow.seen(_step("stop").model_copy(update={"message_id": "m2"}))
    assert await follow.seen(idle)


async def test_idle_does_not_drop_a_correction_already_moved_to_the_event_queue(room: Room, tmp_path: Path) -> None:
    follow = _follow(room, _Server(), None, 0.0, tmp_path)
    await follow.prompt("Count the folder.", ())
    await follow.seen(Delivered(inbox_id="in_1"))
    sent = UserInput(text="Count again.", files=(), question_id=None, vouches=True, said="Count again.")
    follow.agent.inbox.put_nowait(sent)
    # The idle notification was already waiting to be processed as the owner sent the correction.
    follow.agent.inbox.shutdown()
    await follow.pump_inbox()
    assert follow.agent.inbox.empty() and follow.queue.qsize() == 1
    assert not await follow.seen(events.SessionIdle(session_id="ses_1")), "the accepted correction would be discarded"


async def test_two_distinct_steps_can_report_the_same_text(room: Room, tmp_path: Path) -> None:
    follow = _follow(room, _Server(), None, 0.0, tmp_path)
    for message in ("m1", "m2"):
        await follow.seen(StepStarted(part_id="start", message_id=message))
        await follow.seen(PartSeen(part_id="text", message_id=message, kind="text", text="All done."))
        await follow.seen(_step("stop").model_copy(update={"message_id": message, "part_id": "end"}))
    rows = await room.store.events_of_kind(room.run.id, "assistant", 10)
    assert [row.data["text"] for row in rows] == ["All done.", "All done."]


async def test_an_early_idle_waits_for_the_actual_final_step(room: Room, tmp_path: Path) -> None:
    follow = _follow(room, _Server(), None, 0.0, tmp_path)
    idle = events.SessionIdle(session_id="ses_1")
    call = _running("call", "dot_1a2b3c4d_read_file")
    await follow.seen(call.model_copy(update={"status": "pending"}))
    assert not await follow.seen(idle)
    assert not follow.working(), "a pending call must still have a silence deadline"
    await follow.seen(call)
    await follow.seen(call.model_copy(update={"status": "completed"}))
    await follow.seen(call.model_copy(update={"status": "pending"}))
    await follow.seen(call)
    assert not follow.pending and not follow.running, "older snapshots cannot revive the settled call"
    assert not await follow.seen(_step("tool-calls")), "a tool result still needs an answer"
    await follow.seen(StepStarted(part_id="start", message_id="m2"))
    other = call.model_copy(update={"message_id": "m2"})
    await follow.seen(other)
    assert follow.working(), "a new message can reuse a provider call ID"
    await follow.seen(call.model_copy(update={"status": "completed"}))
    assert follow.working(), "replaying the old result cannot complete the new call"
    assert not await follow.seen(other.model_copy(update={"status": "completed"}))
    await follow.seen(PartSeen(part_id="text", message_id="m2", kind="text", text="The result."))
    assert not await follow.seen(idle), "the step is not yet committed"
    assert await follow.seen(_step("stop").model_copy(update={"message_id": "m2"}))
    assert follow.answer == "The result."
    await follow.seen(StepStarted(part_id="start", message_id="m2"))
    assert follow.settled(), "a replayed step-start cannot reopen the completed turn"


async def test_an_idle_report_cannot_hide_a_failed_permission_reply(room: Room, tmp_path: Path) -> None:
    follow = _follow(room, _Server(), None, 0.0, tmp_path)
    await follow.seen(_step("stop"))  # This idle could otherwise close the run before the queued failure.

    async def refused() -> None:
        raise OpenCodeError("permission reply refused", {"session": "ses_1"})

    task = asyncio.create_task(refused())
    follow.asks.add(task)
    await asyncio.wait([task])
    follow.queue.put_nowait(IDLE_STATUS)
    follow.decided(task)
    with pytest.raises(OpenCodeError, match="permission reply refused"):
        await follow.follow()


async def test_a_message_no_step_took_is_back_in_the_inbox_when_the_run_ends(room: Room, tmp_path: Path) -> None:
    """Item 3728: the pump moves a message from the inbox to the event queue; a stop before a step takes it left it
    there, and the run's end, which keeps what its inbox holds, did not see it."""
    follow: _Follow = _follow(room, _Server(), None, 1.0, tmp_path)
    sent: UserInput = UserInput(text="and the totals too", files=(), question_id=None, vouches=True, said="")
    follow.agent.inbox.put_nowait(sent)
    pump: asyncio.Task[None] = asyncio.create_task(follow.pump_inbox())
    await asyncio.sleep(0)
    assert follow.agent.inbox.empty() and follow.queue.qsize() == 1
    await follow.end_pumps((pump,))
    assert follow.agent.inbox.get_nowait() == sent


@pytest.mark.parametrize("stop_at", ["before the write", "during the write", "just after the commit"])
async def test_a_message_a_stop_finds_half_way_into_the_chat_is_in_the_chat_or_back_in_the_inbox(
    room: Room, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stop_at: str
) -> None:
    """Item 3849: the run took the message from its queue and the stop came while it wrote it to the chat: it was in
    neither place. A write under way commits though its waiter is cancelled."""
    follow: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    gate: SimpleNamespace = SimpleNamespace(take=lambda sent: None, tainted=False)
    monkeypatch.setattr(follow.agent, "gate", gate, raising=False)
    first: UserInput = UserInput(text="and the totals too", files=(), question_id=None, vouches=True, said="")
    later: UserInput = UserInput(text="by month", files=(), question_id=None, vouches=True, said="")

    async def stop() -> None:
        follow.agent.inbox.put_nowait(later)
        following.cancel()
        await asyncio.sleep(0)  # where the stop reaches whoever is cancelled

    written = room.store.append_messages

    async def stopped_write(thread_id: str, messages: list[Message]) -> None:
        if stop_at == "during the write":
            await stop()
            await written(thread_id, messages)
        else:
            await written(thread_id, messages)
            await stop()

    async def stopped_read(*_: object) -> Message:
        await stop()
        raise AssertionError("the stop did not reach the read of the message")

    if stop_at == "before the write":
        monkeypatch.setattr(run_module, "message_with_attachments", stopped_read)
    else:
        monkeypatch.setattr(room.store, "append_messages", stopped_write)
    follow.agent.inbox.put_nowait(first)
    pump: asyncio.Task[None] = asyncio.create_task(follow.pump_inbox())
    following: asyncio.Task[str] = asyncio.create_task(follow.follow())
    with pytest.raises(asyncio.CancelledError):
        await following
    await follow.end_pumps((pump,))

    back: list[UserInput] = [follow.agent.inbox.get_nowait() for _ in range(follow.agent.inbox.qsize())]
    stored: list[str] = [message.content for message in await room.store.load_messages(room.run.thread_id, 0)]
    told: list[EventRecord] = await room.store.events_of_kind(room.run.id, "steer", 10)
    if stop_at == "before the write":
        assert (back, stored, told) == ([first, later], [], [])
    else:
        assert (back, stored) == ([later], [first.text])
        assert [event.data["text"] for event in told] == [first.text]


async def test_a_permission_told_twice_is_decided_once(
    room: Room, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    decided: list[str] = []

    async def decide(self: _Follow, event: PermissionAsked) -> None:
        decided.append(event.request_id)

    monkeypatch.setattr(_Follow, "decide", decide)
    follow: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    first: PermissionAsked = PermissionAsked(
        request_id="per_1", action="edit", resources=("notes.md",), metadata={}, call_id="call_1", message_id="m1"
    )
    follow.ask(first)
    await asyncio.gather(*follow.asks)
    follow.ask(first)
    follow.ask(first.model_copy(update={"request_id": "per_2"}))
    await asyncio.gather(*follow.asks)
    assert decided == ["per_1", "per_2"]


async def test_a_call_of_opencodes_own_tool_is_stored_in_the_chat_with_its_masked_result(
    room: Room, tmp_path: Path
) -> None:
    """Item 4061: what the agent's own tools did was on the timeline alone, so the next model had none of it."""
    follow: _Follow = _follow(room, _Server(), None, 0.0, tmp_path)
    running: ToolSeen = ToolSeen(
        call_id="c.1", message_id="m1", tool="read", status="running", input={"filePath": "a.txt"}, output="",
        error="", started_ms=1, ended_ms=None,
    )  # fmt: skip
    key: str = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"
    follow.agent.gate = SimpleNamespace(tainted=False)  # type: ignore[misc]  # the stand-in agent
    await follow.tool(running)
    (call, waiting) = await room.store.load_messages(room.run.thread_id, 0)
    assert "interrupted before this tool finished" in waiting.content and call.tool_calls[0].name == "opencode_read"
    ended: ToolSeen = running.model_copy(update={"status": "completed", "output": f"port 8080, key {key}"})
    await follow.tool(ended)
    (call, result) = await room.store.load_messages(room.run.thread_id, 0)
    assert result.tool_call_id == call.tool_calls[0].id != "c.1" and result.role == "tool"
    assert "port 8080" in result.content and key not in result.content, result.content
    assert follow.chat.rows == 2 and follow.since_opening == 2
    # What a page says is data to the next model too: it stands in the fence of Dot's own web tools.
    page: ToolSeen = running.model_copy(
        update={
            "call_id": "c.2",
            "tool": "webfetch",
            "input": {"url": "https://a.example/x"},
            "status": "completed",
            "output": "Hi",
        }
    )
    await follow.tool(page)
    fetched: str = (await room.store.load_messages(room.run.thread_id, 0))[-1].content
    assert fetched.startswith('<web_content nonce="') and ' url="https://a.example/x">\nHi\n</web_content' in fetched
