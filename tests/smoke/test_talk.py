"""Talk to Dot (item 2652) through a real daemon on a scripted model, with a scripted conversation in Gemini Live's
place: no network and no key leave this Mac. A spoken request becomes a run of the chat, of the source ``voice``; the
voice hears its steps as fixed phrases and its answer in a speakable form; a message the run would send waits for the
owner's tap in yolo, and the voice hears only that it waits. The ticket is good once, only as the socket's first
message; the socket answers only a page of this Mac's own address; a second session waits for the first; the switch,
the key and Cadence are checked before any socket."""

import asyncio
import json
import os
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from channel_stand_ins import PROVIDER, Replies, finish
from playwright.async_api import Browser, BrowserContext, Locator, Page, Request, Route, async_playwright, expect
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from dotagent.agent.manager import RunManager
from dotagent.agent.owner_words import typed_words
from dotagent.config import VoiceConfig, load_config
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
from dotagent.server.links import ui_url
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
from dotagent.voice.talk_choice import TalkChoice
from dotagent.voice.talk_session import MOST_FRAME, Conversation, ConversationFactory, SendBytes, SendText, Work
from dotagent.voice.talk_words import TURKISH, TalkWords

pytestmark = pytest.mark.asyncio(loop_scope="module")

TOKEN: str = "talk-token"
_WAIT_S: float = 30.0
SENDMAIL: str = "/nonexistent/talk-test/sendmail owner@example.invalid"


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


# Cadence's page client where a browser test watches what Talk starts and when: a session that records itself and
# starts nothing. The code under test is talk.js, never Cadence's script (a fake client, as issue #1852 asks for).
FAKE_CLIENT: str = """
  window.__talk = { sessions: 0, started: 0, stopped: 0 };
  window.CadenceVoice = () => {
    window.__talk.sessions += 1;
    return {
      start: async () => { window.__talk.started += 1; },
      stop: () => { window.__talk.stopped += 1; },
    };
  };
"""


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


def _record_sessions(page: Page) -> list[str]:
    """The page's requests for a session's ticket, as they are made."""
    posts: list[str] = []

    def seen(request: Request) -> None:
        if request.url.endswith("/api/voice/sessions"):
            posts.append(request.url)

    page.on("request", seen)
    return posts


async def _hold_readiness(page: Page) -> tuple[asyncio.Event, asyncio.Event]:
    """Hold the page's readiness read (`GET /api/voice/talk`) until the test lets it go; says when it was asked."""
    asked: asyncio.Event = asyncio.Event()
    release: asyncio.Event = asyncio.Event()

    async def hold(route: Route) -> None:
        asked.set()
        await release.wait()
        await route.continue_()

    await page.route("**/api/voice/talk", hold)
    return asked, release


@asynccontextmanager
async def _composer_page(runtime: Runtime, manager: RunManager, port: int, thread: ThreadRecord) -> AsyncIterator[Page]:
    """A real headless Chrome on the page of a run of ``thread``, the Talk button of its composer ready."""
    async with _api(port) as api:
        started: httpx.Response = await api.post("/api/runs", json={"goal": "Hi", "thread_id": thread.id})
    assert started.status_code == 201, started.text
    run_id: str = str(started.json()["id"])
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(run_id)
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(
            channel=runtime.config.browser.channel,
            headless=True,
            args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
        )
        context: BrowserContext = await browser.new_context(permissions=["microphone"])
        page: Page = await context.new_page()
        await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
        await page.add_init_script(FAKE_CLIENT)
        await page.goto(ui_url("127.0.0.1", port, TOKEN))
        await page.goto(f"http://127.0.0.1:{port}/#/runs/{run_id}")
        try:
            yield page
        finally:
            await browser.close()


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


async def test_a_run_that_carries_on_a_spoken_task_keeps_its_tap(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """A spoken task leaves a command in the background and ends; the run its end starts in the chat carries the task
    on with no message of the owner's, and its mail waits for the tap in yolo as the spoken run's would (the security
    review of item 2652)."""
    _, port = served
    thread: ThreadRecord = await _chat(runtime, "yolo")
    replies.clear()
    replies.push(
        ScriptedTurn(
            text="", calls=(ScriptedCall(tool="terminal_open", arguments={"command": "sleep 4", "background": True}),)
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
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 2"}),)),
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
        replies.push(ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 2"}),)))
    else:
        replies.push(finish("Hi."))
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": SENDMAIL}),)),
        finish("Not sent."),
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
        async with asyncio.timeout(_WAIT_S):
            event = await asked.queue.get()
    asking: RunRecord = await runtime.store.get_run(event.run_id)
    assert (asking.id == typed.id, asking.source) == (into_a_typed_run, UI_SOURCE if into_a_typed_run else VOICE_SOURCE)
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
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 2"}),)),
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
    replies.push(
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 2"}),)),
        ScriptedTurn(text="", calls=(ScriptedCall(tool="shell", arguments={"command": "sleep 2"}),)),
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


async def test_only_cadences_page_client_is_served(served: tuple[RunManager, int]) -> None:
    """The Talk button's files are served, Cadence's demo page is not (the pre-push review of item 2652)."""
    _, port = served
    async with _api(port) as api:
        for served_file in ("cadence-voice.js", "worklets.js", "acks/default/ack-0-0.pcm", "acks/default/index.json"):
            assert (await api.get(f"/voice/static/{served_file}")).status_code == 200, served_file
        for demo in ("index.html", "INDEX.HTML", "Index.html", "./index.html", "acks/../index.html"):
            assert (await api.get(f"/voice/static/{demo}")).status_code == 404, demo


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


async def test_a_page_that_sends_too_much_or_a_switch_turned_off_ends_the_session(
    served: tuple[RunManager, int], runtime: Runtime
) -> None:
    """A frame larger than the microphone ever sends closes the session (Cadence's speech gate runs on the daemon's
    loop: the security review); switching Talk off ends an open session, said in its last line."""
    _, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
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


@pytest.mark.browser
async def test_the_call_in_the_chats_menu_opens_the_call_screen_and_escape_ends_it(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """In a real browser with a fake microphone (item 2744): the composer has no Talk button; "Call Dot" in the chat's ⋯
    menu loads Cadence's client from the daemon, opens the socket past the guard with its ticket as the first message,
    and shows the call screen over the page: Dot's name, the voice's state, the call's clock, Mute and End, with the
    focus inside it. Mute turns the microphone off and on; Escape ends the call and the screen goes. The page throws
    nothing."""
    manager, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
    replies.clear()
    replies.push(finish("Hi."))
    async with _api(port) as api:
        started: httpx.Response = await api.post("/api/runs", json={"goal": "Hi", "thread_id": thread.id})
    assert started.status_code == 201, started.text
    async with asyncio.timeout(_WAIT_S):
        await manager.wait(str(started.json()["id"]))
    async with async_playwright() as playwright:
        browser: Browser = await playwright.chromium.launch(
            channel=runtime.config.browser.channel,
            headless=True,
            args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
        )
        context: BrowserContext = await browser.new_context(permissions=["microphone"])
        page: Page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script("sessionStorage.setItem('dot.opened', '1')")
        # The microphone's streams the page opens, to read whether Mute turned their tracks off.
        await page.add_init_script(
            "const open = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices); window.__streams = [];"
            " navigator.mediaDevices.getUserMedia = async (asked) => { const stream = await open(asked);"
            " window.__streams.push(stream); return stream; };"
        )
        await page.goto(ui_url("127.0.0.1", port, TOKEN))
        await page.goto(f"http://127.0.0.1:{port}/#/runs/{started.json()['id']}")
        await expect(page.locator(".composer textarea").first).to_be_visible()
        await expect(page.locator(".composer .talk-button")).to_have_count(0)
        await page.locator(".stage-more").click()
        await page.get_by_role("menuitem", name="Call Dot").click()
        screen: Locator = page.get_by_role("dialog", name="Call with Dot")
        await expect(screen).to_be_visible()
        await expect(screen.locator(".call-name")).to_have_text("Dot")
        await expect(screen.locator(".call-state")).to_have_text("Listening")
        await expect(screen.locator(".call-clock")).to_have_text(re.compile(r"^0:\d\d$"))
        assert await runtime_talking(port) == thread.id
        mute: Locator = screen.get_by_role("button", name="Mute the microphone")
        end: Locator = screen.get_by_role("button", name="End the call")
        gear: Locator = screen.get_by_role("button", name="Voice settings")
        await expect(end).to_be_focused()
        await page.keyboard.press("Tab")
        await expect(gear).to_be_focused()
        await page.keyboard.press("Tab")
        await expect(mute).to_be_focused()
        await page.keyboard.press("Tab")
        await expect(end).to_be_focused()
        await mute.click()
        unmute: Locator = screen.get_by_role("button", name="Turn the microphone on")
        await expect(unmute).to_have_attribute("aria-pressed", "true")
        assert await page.evaluate("() => document.querySelector('.call-screen').classList.contains('muted')")
        tracks: str = "() => window.__streams.flatMap((stream) => stream.getAudioTracks()).map((one) => one.enabled)"
        enabled: list[bool] = await page.evaluate(tracks)
        assert enabled != [] and not any(enabled), enabled
        await unmute.click()
        await expect(mute).to_have_attribute("aria-pressed", "false")
        assert all(await page.evaluate(tracks))
        await page.keyboard.press("Escape")
        await expect(page.locator(".call-screen")).to_have_count(0)
        async with asyncio.timeout(_WAIT_S):
            while await runtime_talking(port) is not None:  # noqa: ASYNC110
                await asyncio.sleep(0.1)
        await browser.close()
    assert errors == []


@pytest.mark.browser
async def test_a_talk_start_whose_chat_closes_makes_no_session(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """Talk pressed, then its chat left before the daemon's readiness read answers: the continuation that resumes
    after the await makes no session, asks for no microphone and takes no ticket (issue #1852)."""
    manager, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
    replies.clear()
    replies.push(finish("Hi."))
    errors: list[str] = []
    async with _composer_page(runtime, manager, port, thread) as page:
        page.on("pageerror", lambda error: errors.append(str(error)))
        posts: list[str] = _record_sessions(page)
        asked, release = await _hold_readiness(page)
        await _call_dot(page)
        async with asyncio.timeout(_WAIT_S):
            await asked.wait()
        # The chat closes while the daemon is still answering.
        await page.evaluate("location.hash = '#/settings/general'")
        await expect(page.locator(".composer textarea")).to_have_count(0)
        release.set()
        await page.wait_for_timeout(750)
        assert posts == []
        assert await page.evaluate("window.__talk.sessions") == 0
        assert await page.evaluate("window.__talk.started") == 0
    assert errors == []
    assert await runtime_talking(port) is None


@pytest.mark.browser
async def test_a_second_press_while_talk_starts_begins_no_second_session(
    served: tuple[RunManager, int], runtime: Runtime, replies: Replies
) -> None:
    """Two presses while the readiness read is in flight begin one session, not two (issue #1852)."""
    manager, port = served
    thread: ThreadRecord = await _chat(runtime, "ask")
    replies.clear()
    replies.push(finish("Hi."))
    async with _composer_page(runtime, manager, port, thread) as page:
        asked, release = await _hold_readiness(page)
        await _call_dot(page)
        async with asyncio.timeout(_WAIT_S):
            await asked.wait()
        await _call_dot(page)
        release.set()
        await expect(page.get_by_role("dialog", name="Call with Dot")).to_be_visible()
        await page.wait_for_timeout(500)
        assert await page.evaluate("window.__talk.sessions") == 1
        assert await page.evaluate("window.__talk.started") == 1


async def _call_dot(page: Page) -> None:
    """Press "Call Dot" in the chat's ⋯ menu (item 2744: the composer has no Talk button)."""
    await page.locator(".stage-more").click()
    await page.get_by_role("menuitem", name="Call Dot").click()


async def runtime_talking(port: int) -> str | None:
    async with _api(port) as api:
        state: httpx.Response = await api.get("/api/voice/talk")
    return state.json()["talking_in"]
