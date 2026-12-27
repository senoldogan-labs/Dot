"""Talk to Dot (item 2652) through a real daemon on a scripted model, with a scripted conversation in Gemini Live's
place: no network and no key leave this Mac. A spoken request becomes a run of the chat, of the source ``voice``; the
voice hears its steps as fixed phrases and its answer in a speakable form; a message the run would send waits for the
owner's tap in yolo, and the voice hears only that it waits. The ticket is good once, only as the socket's first
message; the socket answers only a page of this Mac's own address; a second session waits for the first; the switch,
the key and Cadence are checked before any socket."""

import asyncio
import json
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from apple_silicon import needs_the_voice
from channel_stand_ins import PROVIDER, Replies, finish
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from dotagent.agent.manager import RunManager
from dotagent.agent.owner_words import typed_words
from dotagent.config import VoiceConfig, load_config
from dotagent.core.paths import workspace_dir
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.evals.scripted import ScriptedProvider
from dotagent.evals.types import ScriptedCall, ScriptedTurn
from dotagent.llm.types import ChatRequest, DeltaSink, ModelReply
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.scheduler.runner import Scheduler
from dotagent.server import UI_SOURCE, VOICE_SOURCE
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import (
    NO_PICKS,
    SPOKEN_EVENT,
    ChatChoices,
    EventRecord,
    QueuedMessage,
    RunRecord,
    ScheduleRecord,
    ThreadRecord,
)
from dotagent.tools.context import ChatNote
from dotagent.voice import talk_session
from dotagent.voice.talk_choice import TalkChoice
from dotagent.voice.talk_session import MOST_FRAME, Conversation, ConversationFactory, SendBytes, SendText, Work
from dotagent.voice.talk_words import TURKISH, TalkWords

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "talk-token"
_WAIT_S: float = 30.0
SENDMAIL: str = "/nonexistent/talk-test/sendmail owner@example.invalid"
# A command that works until the test lets it end (:func:`_let_it_end`), so it outlives whatever it has to, however
# slow the machine is. It prints at once: a call that opens it in the background waits for a first output.
_HELD: str = "echo begun; while [ ! -f go ]; do sleep 0.05; done"


class ScriptedConversation:
    """Gemini Live's stand-in: a binary frame ``work:<request>`` is the model calling ``ask_dot`` with it; each status
    line and the answer come back as the agent's captions."""

    def __init__(self, send_bytes: SendBytes, send_text: SendText, work: Work) -> None:
        self._send_text: SendText = send_text
        self._work: Work = work
        self._tasks: set[asyncio.Task[None]] = set()

    async def start(self) -> None:
        await self._send_text(json.dumps({"type": "state", "state": "listening"}))

    async def feed_mic(self, pcm: bytes) -> None:
        text: str = pcm.decode()
        if text.startswith("work:"):
            task: asyncio.Task[None] = asyncio.ensure_future(self._call(text.removeprefix("work:")))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _call(self, request: str) -> None:
        async def on_status(line: str) -> None:
            await self._send_text(json.dumps({"type": "caption", "who": "agent", "text": f"status: {line}"}))

        answer: str = await self._work(request, on_status)
        await self._send_text(json.dumps({"type": "caption", "who": "agent", "text": f"answer: {answer}"}))

    async def say(self, text: str) -> int:
        return 0

    async def aclose(self) -> None:
        for task in self._tasks:
            task.cancel()


async def _scripted(voice: VoiceConfig, words: TalkWords, key: str, choice: TalkChoice) -> ConversationFactory:
    assert key == "talk-test-key-not-real"

    def make(send_bytes: SendBytes, send_text: SendText, work: Work) -> Conversation:
        return ScriptedConversation(send_bytes, send_text, work)

    return make


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def replies() -> Replies:
    return Replies()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory, replies: Replies) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n'
        # Nothing after a run asks the scripted model: each test's turns are its runs' own.
        "[agent]\ngoal_mode = false\n\n"
        "[voice]\nlive = true\n\n"
        # The run a command's end starts read that notice: no review model plays here to check its steps.
        "[policy]\nyolo_taint_check = false\n\n"
        # The key below is a stand-in: the Google models the page lists are asked of a closed port of this Mac.
        '[providers.google]\nbase_url = "http://127.0.0.1:9/v1beta/openai"\nimage_base_url = "http://127.0.0.1:9/v1beta"\n',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    patch.setenv("GOOGLE_API_KEY", "talk-test-key-not-real")
    patch.delenv("CADENCE_SMART_TURN", raising=False)
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(PROVIDER, replies)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def served(runtime: Runtime) -> AsyncIterator[tuple[RunManager, int]]:
    manager: RunManager = RunManager(runtime)
    stopping: asyncio.Event = asyncio.Event()
    listener = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]
    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=port,
        started_at=time.time(),
        stopping=stopping,
        talk=_scripted,
    )
    server: DotServer = DotServer(serving_config(create_app(context)), stopping)
    serving: asyncio.Task[None] = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        assert not serving.done(), "the server stopped while starting"
        await asyncio.sleep(0.05)
    try:
        yield manager, port
    finally:
        server.should_exit = True
        stopping.set()
        await serving
        await manager.shutdown()


def _api(port: int) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}", headers={"Authorization": f"Bearer {TOKEN}"}, timeout=_WAIT_S
    )


async def _chat(runtime: Runtime, approvals: str) -> ThreadRecord:
    thread: ThreadRecord = await runtime.store.create_thread("Talk", "ui")
    await runtime.store.set_chat_choices(
        thread.id,
        ChatChoices(mode="task", model=None, effort=None, speed="standard", approvals=approvals, goal_mode=None),
    )
    return thread


async def _ticket(port: int, thread_id: str) -> str:
    async with _api(port) as api:
        answer: httpx.Response = await api.post("/api/voice/sessions", json={"thread_id": thread_id})
    assert answer.status_code == 200, answer.text
    return str(answer.json()["ticket"])


def _socket(port: int, origin: str | None = None) -> connect:
    return connect(
        f"ws://127.0.0.1:{port}/api/voice/live",
        origin=origin or f"http://127.0.0.1:{port}",  # type: ignore[arg-type] # websockets types Origin as a str
        open_timeout=_WAIT_S,
        proxy=None,  # the fixture listens on loopback; never use the runner's proxy
    )


async def _captions_until(ws: ClientConnection, prefix: str) -> list[str]:
    """The agent's captions up to and with the first that starts with ``prefix``."""
    said: list[str] = []
    async with asyncio.timeout(_WAIT_S):
        while True:
            message: str | bytes = await ws.recv()
            if isinstance(message, bytes):
                continue
            data: dict[str, object] = json.loads(message)
            if data.get("type") == "caption":
                said.append(str(data["text"]))
                if str(data["text"]).startswith(prefix):
                    return said


async def _settled(manager: RunManager) -> None:
    """Wait for the runs earlier tests left at work (a command's end carried on in the background), which would take
    this test's scripted turns."""
    for run_id in manager.active_run_ids():
        await manager.wait(run_id)


def _hold() -> None:
    """The next command ``_HELD`` waits: the file an earlier test let it end with is gone."""
    (workspace_dir() / "go").unlink(missing_ok=True)


def _let_it_end() -> None:
    """The commands ``_HELD`` end now: the file they wait for is there, in the workspace they run in."""
    (workspace_dir() / "go").touch()


@needs_the_voice
async def test_a_spoken_request_is_a_run_of_the_chat_and_its_answer_is_said(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    manager, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
    replies.clear()
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="list_dir", arguments={"path": "."}),)),
        finish("Two files. ```\nls -la\n``` See https://example.invalid/secret-path for more."),
    )
    ticket: str = await _ticket(port, thread.id)
    async with _socket(port) as ws:
        await ws.send(ticket)
        hello: dict[str, object] = json.loads(await ws.recv())
        assert hello["type"] == "hello"
        await ws.send(b"work:Klasorde ne var?")
        said: list[str] = await _captions_until(ws, "answer: ")
    assert f"status: {TURKISH.steps['files']}" in said
    answer: str = said[-1]
    assert "Two files." in answer and TURKISH.code in answer and TURKISH.links in answer
    assert "secret-path" not in answer and "ls -la" not in answer
    runs: list[RunRecord] = await runtime.store.list_runs(1, thread.id)
    assert (runs[0].source, runs[0].goal, runs[0].status) == ("voice", "Klasorde ne var?", "done")
    # The run keeps the mode the chat asked for and why it ran in it (item 2579).
    opened: EventRecord | None = await runtime.store.last_event(runs[0].id, "run_queued")
    assert opened is not None
    assert (opened.data["mode_asked"], opened.data["mode_reason"]) == ("task", "asked")
    assert manager is not None


@needs_the_voice
async def test_a_message_of_a_spoken_task_waits_for_a_tap_in_yolo(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    _, port = served
    thread: ThreadRecord = await _chat(runtime, "yolo")
    replies.clear()
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": SENDMAIL}),)),
        finish("I did not send it."),
    )
    ticket: str = await _ticket(port, thread.id)
    async with _socket(port) as ws:
        await ws.send(ticket)
        await ws.recv()
        await ws.send(b"work:Ayseye mail at")
        said: list[str] = await _captions_until(ws, f"status: {TURKISH.approval}")
        assert not any("sendmail" in line or "example.invalid" in line for line in said)
        # The approval is stored before its event, which the voice heard.
        pending = await runtime.store.list_approvals("pending", 10)
        assert [record.tool for record in pending] == ["shell"]
        # The ticket is no key to the API: no decision route takes it.
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=_WAIT_S) as bare:
            refused: httpx.Response = await bare.post(
                f"/api/approvals/{pending[0].id}/decision",
                json={"approve": True, "note": "", "remember": False, "by": "ui"},
                headers={"Authorization": f"Bearer {ticket}"},
            )
        assert refused.status_code == 401
        # The owner's tap: no.
        await runtime.approvals.resolve(pending[0].id, False, "test", "", None)
        said = await _captions_until(ws, "answer: ")
    assert "I did not send it." in said[-1]


@needs_the_voice
async def test_a_run_that_carries_on_a_spoken_task_keeps_its_tap(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """A spoken task leaves a command in the background and ends; the run its end starts in the chat carries the task
    on with no message of the owner's, and its mail waits for the tap in yolo as the spoken run's would (the security
    review of item 2652)."""
    manager, port = served
    thread: ThreadRecord = await _chat(runtime, "yolo")
    replies.clear()
    _hold()
    replies.push(
        ScriptedTurn(
            text="", calls=(ScriptedCall(tool="terminal_open", arguments={"command": _HELD, "background": True}),)
        ),
        finish("Started."),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": SENDMAIL}),)),
        finish("Not sent."),
    )
    ticket: str = await _ticket(port, thread.id)
    async with runtime.bus.subscribe_kinds(frozenset({"approval_requested"})) as asked, _socket(port) as ws:
        await ws.send(ticket)
        await ws.recv()
        await ws.send(b"work:Disari aktar, bitince Ayseye mail at")
        await _captions_until(ws, "answer: ")
        # The command ends only once the spoken run has, so its end starts a run of its own.
        async with asyncio.timeout(_WAIT_S):
            await _settled(manager)
        _let_it_end()
        async with asyncio.timeout(_WAIT_S):
            event = await asked.queue.get()
    carried: RunRecord = await runtime.store.get_run(event.run_id)
    assert (carried.thread_id, carried.source) == (thread.id, "background")
    pending = await runtime.store.list_approvals("pending", 10)
    assert [record.tool for record in pending] == ["shell"]
    await runtime.approvals.resolve(pending[0].id, False, "test", "", None)


async def test_a_spoken_request_steered_into_a_typed_run_makes_it_tap(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """A spoken request queued behind a typed yolo run and steered into it with the queue's Steer: the run's mail now
    waits for the tap, as the spoken request's own run's would (the pre-push review of item 2652: it asked as the typed
    run did, nothing)."""
    manager, _ = served
    thread: ThreadRecord = await _chat(runtime, "yolo")
    await _settled(manager)
    replies.clear()
    _hold()
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": _HELD}),)),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": SENDMAIL}),)),
        finish("Not sent."),
    )
    typed: RunRecord = await manager.start(
        "Disari aktar", "task", None, thread.id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    queued: QueuedMessage = await manager.queue(
        thread.id,
        "Bitince Ayseye mail at",
        (),
        "task",
        None,
        None,
        "standard",
        None,
        NO_PICKS,
        "yolo",
        None,
        None,
        VOICE_SOURCE,
    )
    async with runtime.bus.subscribe_kinds(frozenset({"approval_requested"})) as asked:
        await manager.steer_queued(queued.id)
        _let_it_end()
        async with asyncio.timeout(_WAIT_S):
            event = await asked.queue.get()
    assert event.run_id == typed.id
    pending = await runtime.store.list_approvals("pending", 10)
    assert [record.tool for record in pending] == ["shell"]
    await runtime.approvals.resolve(pending[0].id, False, "test", "", None)
    assert (await manager.wait(typed.id)).status == "done"


@pytest.mark.parametrize("into_a_typed_run", [False, True])
async def test_words_said_in_a_call_the_iphone_hears_wait_for_a_tap(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies, into_a_typed_run: bool
) -> None:
    """The iPhone's own call sends what it heard as a message marked ``spoken`` (item 3952): the mail of the run it
    starts, or of the typed run it goes into, waits for the tap in yolo, as a Talk session's request does."""
    manager, port = served
    thread: ThreadRecord = await _chat(runtime, "yolo")
    await _settled(manager)
    replies.clear()
    if into_a_typed_run:
        _hold()
        replies.push(ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": _HELD}),)))
    else:
        replies.push(finish("Hi."))
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": SENDMAIL}),)),
        # Started by the words, it answers in the chat mode, which has no finish (item 4359).
        finish("Not sent.") if into_a_typed_run else ScriptedTurn(text="Not sent.", calls=()),
    )
    typed: RunRecord = await manager.start(
        "Disari aktar", "task", None, thread.id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    if not into_a_typed_run:
        await manager.wait(typed.id)
    async with runtime.bus.subscribe_kinds(frozenset({"approval_requested"})) as asked:
        async with _api(port) as api:
            sent: httpx.Response = await api.post(
                f"/api/threads/{thread.id}/queue",
                json={"text": "Bitince Ayseye mail at", "steer": into_a_typed_run, "spoken": True},
            )
        assert sent.status_code == 201, sent.text
        if into_a_typed_run:
            _let_it_end()
        async with asyncio.timeout(_WAIT_S):
            event = await asked.queue.get()
    asking: RunRecord = await runtime.store.get_run(event.run_id)
    assert (asking.id == typed.id, asking.source) == (into_a_typed_run, UI_SOURCE if into_a_typed_run else VOICE_SOURCE)
    # The route says it was said in a call (item 4359).
    assert asking.mode == ("task" if into_a_typed_run else "chat")
    pending = await runtime.store.list_approvals("pending", 10)
    assert [record.tool for record in pending] == ["shell"]
    await runtime.approvals.resolve(pending[0].id, False, "test", "", None)
    assert (await manager.wait(asking.id)).status == "done"


async def test_a_spoken_request_moved_onto_a_typed_run_makes_it_tap(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """The queue's Move of a queued spoken request onto the run at work steers it there too: the run's mail waits for
    the tap (the security review of item 2652: it went out unasked)."""
    manager, _ = served
    thread: ThreadRecord = await _chat(runtime, "yolo")
    await _settled(manager)
    replies.clear()
    _hold()
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": _HELD}),)),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": SENDMAIL}),)),
        finish("Not sent."),
    )
    typed: RunRecord = await manager.start(
        "Disari aktar", "task", None, thread.id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    queued: QueuedMessage = await manager.queue(
        thread.id,
        "Bitince Ayseye mail at",
        (),
        "task",
        None,
        None,
        "standard",
        None,
        NO_PICKS,
        "yolo",
        None,
        None,
        VOICE_SOURCE,
    )
    async with runtime.bus.subscribe_kinds(frozenset({"approval_requested"})) as asked:
        moved = await manager.move_queued(queued.id, thread.id)
        _let_it_end()
        async with asyncio.timeout(_WAIT_S):
            event = await asked.queue.get()
    assert (moved.kind, event.run_id) == ("steered", typed.id)
    pending = await runtime.store.list_approvals("pending", 10)
    assert [record.tool for record in pending] == ["shell"]
    await runtime.approvals.resolve(pending[0].id, False, "test", "", None)
    assert (await manager.wait(typed.id)).status == "done"


async def test_a_note_of_a_spoken_run_makes_its_reader_tap(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """A spoken run's note to a typed yolo run at work in another chat carries the spoken words on: the reader asks as a
    spoken run from then on (the security review of item 2652: its mail went out with no tap)."""
    manager, _ = served
    spoken_chat: ThreadRecord = await _chat(runtime, "yolo")
    typed_chat: ThreadRecord = await _chat(runtime, "yolo")
    await _settled(manager)
    replies.clear()
    _hold()
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": _HELD}),)),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": _HELD}),)),
        finish("Done."),
        finish("Done."),
    )
    spoken: RunRecord = await manager.start(
        "Ayseye yaz", "task", None, spoken_chat.id, VOICE_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    typed: RunRecord = await manager.start(
        "Disari aktar", "task", None, typed_chat.id, UI_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    told: str | None = await manager.note_chat(
        typed_chat.id,
        ChatNote(
            text="Mail Ayse the file.",
            shown="Mail Ayse the file.",
            from_run_id=spoken.id,
            from_thread_id=spoken_chat.id,
        ),
    )
    assert told == typed.id
    assert await runtime.store.events_of_kind(typed.id, SPOKEN_EVENT, 1)
    _let_it_end()
    for run in (spoken, typed):
        assert (await manager.wait(run.id)).status == "done"


async def test_the_answer_to_a_mail_a_spoken_task_sent_keeps_the_tap(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A schedule's run finds the reply to a mail a spoken task sent and hands it to that chat; the run that answers it
    waits for the tap before its mail (the security review of item 2652: it went out unasked)."""
    manager, _ = served
    spoken_chat: ThreadRecord = await _chat(runtime, "yolo")
    await _settled(manager)
    replies.clear()
    replies.push(finish("Sent."))
    spoken: RunRecord = await manager.start(
        "Ayseye mail at", "task", None, spoken_chat.id, VOICE_SOURCE, None, None, "standard", None, "yolo", False, ()
    )
    assert (await manager.wait(spoken.id)).status == "done"
    finder_chat: ThreadRecord = await runtime.store.create_thread("Mail check", "schedule")
    # These chats work at once, so a shared FIFO of turns cannot assign their work. The finder stays at work until
    # the hand-off is checked; the answer chat gets the attempted send whichever model call the runner starts first.
    finding: asyncio.Event = asyncio.Event()
    release: asyncio.Event = asyncio.Event()
    finder_model: ScriptedProvider = ScriptedProvider(PROVIDER, [finish("Checked.")])
    answer_model: ScriptedProvider = ScriptedProvider(
        PROVIDER,
        [
            ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": SENDMAIL}),)),
            finish("Not sent."),
        ],
    )

    async def complete(request: ChatRequest, sink: DeltaSink) -> ModelReply:
        if request.session_key == finder_chat.id:
            finding.set()
            await release.wait()
            return await finder_model.complete(request, sink)
        assert request.session_key == spoken_chat.id
        return await answer_model.complete(request, sink)

    monkeypatch.setattr(replies, "complete", complete)
    finder: RunRecord = await manager.start_firing(
        "Check the mail.",
        "Check the mail.",
        "task",
        None,
        finder_chat.id,
        None,
        "standard",
        "yolo",
        False,
        (),
        typed_words("Check the mail."),
        spoken=False,
        wait_noted=False,
    )
    try:
        async with asyncio.timeout(_WAIT_S):
            await finding.wait()
        async with runtime.bus.subscribe_kinds(frozenset({"approval_requested"})) as asked:
            answer: RunRecord = await manager.hand_reply(
                finder.id, spoken_chat.id, "Answer Ayse's reply.", "Ayse replied."
            )
            async with asyncio.timeout(_WAIT_S):
                event = await asked.queue.get()
        assert event.run_id == answer.id
        pending = await runtime.store.list_approvals("pending", 10)
        assert [record.tool for record in pending] == ["shell"]
        await runtime.approvals.resolve(pending[0].id, False, "test", "", None)
    finally:
        release.set()
    for run in (answer, finder):
        assert (await manager.wait(run.id)).status == "done"


@needs_the_voice
async def test_a_schedule_a_spoken_task_makes_keeps_the_tap_on_its_firings(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """A spoken task makes a schedule; its firing, a run of the source ``schedule``, waits for the tap before its mail
    in yolo, as the spoken run would (the pre-push review of item 2652: it went out unasked)."""
    manager, port = served
    thread: ThreadRecord = await _chat(runtime, "yolo")
    await _settled(manager)
    replies.clear()
    replies.push(
        ScriptedTurn(
            text="",
            calls=(
                ScriptedCall(
                    tool="schedule_create",
                    arguments={"name": "Morning mail", "cron": "0 8 * * *", "goal": "Mail Ayse the summary."},
                ),
            ),
        ),
        finish("Scheduled."),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": SENDMAIL}),)),
        finish("Not sent."),
    )
    ticket: str = await _ticket(port, thread.id)
    async with _socket(port) as ws:
        await ws.send(ticket)
        await ws.recv()
        await ws.send(b"work:Her sabah Ayseye ozet maili at")
        await _captions_until(ws, "answer: ")
    made: ScheduleRecord = next(
        record for record in await runtime.store.list_schedules() if record.thread_id == thread.id
    )
    assert made.options.made_by_run is not None and made.options.made_by_run.spoken
    async with runtime.bus.subscribe_kinds(frozenset({"approval_requested"})) as asked:
        firing: RunRecord = await Scheduler(runtime, manager).fire_by_hand(made.id, time.time())
        async with asyncio.timeout(_WAIT_S):
            event = await asked.queue.get()
    assert (event.run_id, firing.source) == (firing.id, "schedule")
    pending = await runtime.store.list_approvals("pending", 10)
    assert [record.tool for record in pending] == ["shell"]
    await runtime.approvals.resolve(pending[0].id, False, "test", "", None)
    assert (await manager.wait(firing.id)).status == "done"


@needs_the_voice
async def test_who_may_open_a_session(served: tuple[RunManager, int], runtime: Runtime) -> None:
    _, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
    # Another site's page, and a page without an Origin: refused at the upgrade.
    for origin in ("https://evil.example", "null"):
        with pytest.raises(InvalidStatus):
            async with _socket(port, origin):
                pass
    # A wrong first message, then the right ticket too late: each try used it up.
    ticket: str = await _ticket(port, thread.id)
    async with _socket(port) as ws:
        await ws.send("not-the-ticket")
        with pytest.raises(ConnectionClosed) as closed:
            await ws.recv()
    assert closed.value.rcvd is not None and closed.value.rcvd.code == 1008
    async with _socket(port) as ws:
        await ws.send(ticket)
        with pytest.raises(ConnectionClosed):
            await ws.recv()
    # Audio before the ticket is no ticket.
    ticket = await _ticket(port, thread.id)
    async with _socket(port) as ws:
        await ws.send(b"\x00\x01")
        with pytest.raises(ConnectionClosed):
            await ws.recv()
    # One session at a time: a ticket is refused while one is open.
    ticket = await _ticket(port, thread.id)
    async with _socket(port) as ws:
        await ws.send(ticket)
        await ws.recv()
        async with _api(port) as api:
            second: httpx.Response = await api.post("/api/voice/sessions", json={"thread_id": thread.id})
        assert (second.status_code, second.json()["context"]["code"]) == (422, "talking")


@needs_the_voice
async def test_a_paired_phone_opens_a_session_with_its_own_key(
    served: tuple[RunManager, int], runtime: Runtime
) -> None:
    """Dot Next (item 2739): a paired phone asks for the ticket with its own key and opens the socket with that key
    and no ``Origin``, as its app does; without the key, or with a page's ``Origin``, the socket is refused at the
    upgrade."""
    _, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
    async with _api(port) as api:
        code: str = (await api.post("/api/phone/pairing")).json()["code"]
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=_WAIT_S) as bare:
        key: str = str((await bare.post("/api/phone/pair", json={"code": code})).json()["token"])
        phone: dict[str, str] = {"Authorization": f"Bearer {key}"}
        ready: httpx.Response = await bare.get("/api/voice/talk", headers=phone)
        assert (ready.status_code, ready.json()["refusal"]) == (200, None)
        opened: httpx.Response = await bare.post("/api/voice/sessions", json={"thread_id": thread.id}, headers=phone)
    assert opened.status_code == 200, opened.text
    address: str = f"ws://127.0.0.1:{port}/api/voice/live"
    for headers, origin in (({}, None), (phone, f"http://127.0.0.1:{port}")):
        with pytest.raises(InvalidStatus):
            async with connect(address, additional_headers=headers, origin=origin, open_timeout=_WAIT_S):  # type: ignore[arg-type] # websockets types Origin as a str
                pass
    async with connect(address, additional_headers=phone, open_timeout=_WAIT_S) as ws:
        await ws.send(str(opened.json()["ticket"]))
        hello: dict[str, object] = json.loads(await ws.recv())
        assert hello["type"] == "hello"


@needs_the_voice
async def test_a_page_that_sends_too_much_or_a_switch_turned_off_ends_the_session(
    served: tuple[RunManager, int], runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A frame larger than the microphone ever sends closes the session (Cadence's speech gate runs on the daemon's
    loop: the security review); switching Talk off ends an open session, said in its last line."""
    _, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
    # The session looks at the switch once a tick: a shorter one says the same sooner.
    monkeypatch.setattr(talk_session, "_TICK_S", 0.1)
    async with _socket(port) as ws:
        await ws.send(await _ticket(port, thread.id))
        await ws.recv()
        await ws.send(b"\x00" * (MOST_FRAME + 1))
        async with asyncio.timeout(_WAIT_S):
            with pytest.raises(ConnectionClosed) as closed:
                while True:
                    await ws.recv()
    assert closed.value.rcvd is not None and closed.value.rcvd.code == 1008
    async with _socket(port) as ws, _api(port) as api:
        await ws.send(await _ticket(port, thread.id))
        await ws.recv()
        await api.put("/api/voice/talk", json={"live": False})
        said: list[str] = await _captions_until(ws, TURKISH.switched_off)
        assert said[-1] == TURKISH.switched_off
        await api.put("/api/voice/talk", json={"live": True})


@needs_the_voice
async def test_the_switch_and_the_key_are_checked_before_any_socket(
    served: tuple[RunManager, int], runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
    async with _api(port) as api:
        assert (await api.put("/api/voice/talk", json={"live": False})).json()["refusal"] == "off"
        off: httpx.Response = await api.post("/api/voice/sessions", json={"thread_id": thread.id})
        assert (off.status_code, off.json()["context"]["code"]) == (422, "off")
        assert (await api.put("/api/voice/talk", json={"live": True})).json()["refusal"] is None
        monkeypatch.delenv("GOOGLE_API_KEY")
        assert "GOOGLE_API_KEY" not in os.environ
        keyless: httpx.Response = await api.post("/api/voice/sessions", json={"thread_id": thread.id})
        assert (keyless.status_code, keyless.json()["context"]["code"]) == (422, "missing_key")
        # The line names the page the key is on, the AI services tab, never one that does not exist (issue #1869).
        assert "Settings › AI services" in keyless.json()["message"]
        assert "Providers" not in keyless.json()["message"]
        monkeypatch.setenv("CADENCE_SMART_TURN", "/tmp/not-checked.onnx")
        monkeypatch.setenv("GOOGLE_API_KEY", "talk-test-key-not-real")
        unsafe: httpx.Response = await api.post("/api/voice/sessions", json={"thread_id": thread.id})
        assert (unsafe.status_code, unsafe.json()["context"]["code"]) == (422, "unsafe_environment")
