"""Talk to Dot (item 2704): the voice that has to come back. A real Cadence conversation (its speech gate, its turns,
its Gemini Live bridge) runs in the daemon against a stand-in for Google's Live server (``live_stand_in``). A caller
that sends no sound is told, a session that breaks says so, and the daemon's own log says where it stopped."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
import pytest_asyncio
from apple_silicon import needs_the_voice
from channel_stand_ins import PROVIDER, Replies
from live_stand_in import LiveRecord, start_live_stand_in
from structlog.testing import capture_logs
from websockets.asyncio.client import ClientConnection, connect
from websockets.asyncio.server import Server
from websockets.exceptions import ConnectionClosed

from dotagent.agent.manager import RunManager
from dotagent.config import VoiceConfig, load_config
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.runtime import Runtime, build_runtime, close_runtime
from dotagent.server.app import create_app
from dotagent.server.context import ServerContext
from dotagent.server.daemon import DotServer, bind_listener, serving_config
from dotagent.store.models import ThreadRecord
from dotagent.voice import talk_session
from dotagent.voice.talk_choice import TalkChoice
from dotagent.voice.talk_session import Conversation, ConversationFactory, SendBytes, SendText, Work, cadence_factory
from dotagent.voice.talk_words import WORDS, TalkWords

pytestmark = [pytest.mark.asyncio(loop_scope="module"), needs_the_voice]

TOKEN: str = "talk-voice-token"
KEY: str = "talk-voice-key-not-real"
_WAIT_S: float = 30.0
_FRAME: int = 640  # 20 ms of the page's microphone: 16 kHz mono 16-bit


class CompleteJudge:
    """Smart Turn's stand-in: a pause is the end of the turn."""

    def __call__(self, samples: object) -> float:
        return 0.99


class BrokenConversation:
    """A conversation whose speech gate breaks on the first frame of sound."""

    def __init__(self, send_text: SendText) -> None:
        self._send_text: SendText = send_text

    async def start(self) -> None:
        await self._send_text(json.dumps({"type": "state", "state": "listening"}))

    async def feed_mic(self, pcm: bytes) -> None:
        raise ValueError("the speech gate broke")

    async def say(self, text: str) -> int:
        return 0

    async def aclose(self) -> None:
        return None


class HandingConversation:
    """A conversation whose voice hands a request to Dot (``ask_dot``) soon after it starts, as it does for "do a
    research for me": the request becomes a run of the chat, and the call goes on while it works."""

    def __init__(self, send_text: SendText, work: Work, request: str) -> None:
        self._send_text: SendText = send_text
        self._work: Work = work
        self._request: str = request
        self._handing: asyncio.Task[str] | None = None

    async def start(self) -> None:
        await self._send_text(json.dumps({"type": "state", "state": "listening"}))
        self._handing = asyncio.ensure_future(self._hand())

    async def _hand(self) -> str:
        await asyncio.sleep(1.0)
        return await self._work(self._request, None)

    async def feed_mic(self, pcm: bytes) -> None:
        return None

    async def say(self, text: str) -> int:
        return 0

    async def aclose(self) -> None:
        if self._handing is not None:
            self._handing.cancel()


class Live:
    """What the next sessions' conversations are made of: Cadence's with or without a judge, or a test's own."""

    def __init__(self, records: list[LiveRecord]) -> None:
        self.records: list[LiveRecord] = records
        self.own_turns: bool = False
        self.broken: bool = False
        # The request the voice hands to Dot as soon as the session starts; None for a conversation that hands none.
        self.handing: str | None = None


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def replies() -> Replies:
    return Replies()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def runtime(tmp_path_factory: pytest.TempPathFactory, replies: Replies) -> AsyncIterator[Runtime]:
    home: Path = tmp_path_factory.mktemp("home")
    (home / "config.toml").write_text(
        f'[browser]\nheadless = true\n\n[models]\nmain = "{SCRIPTED_MODEL}"\n\n'
        '[agent]\ngoal_mode = false\nlessons = "off"\nplaybooks = false\n\n'
        "[voice]\nlive = true\n\n"
        "[policy]\nyolo_taint_check = false\n\n"
        '[providers.google]\nbase_url = "http://127.0.0.1:9/v1beta/openai"\nimage_base_url = "http://127.0.0.1:9/v1beta"\n',
        encoding="utf-8",
    )
    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setenv("DOT_HOME", str(home))
    patch.setenv("DOT_CHROME_DIR", str(tmp_path_factory.mktemp("chrome")))
    patch.setenv("GOOGLE_API_KEY", KEY)
    patch.delenv("CADENCE_SMART_TURN", raising=False)
    built: Runtime = await build_runtime(load_config(home / "config.toml"))
    await built.router.register(PROVIDER, replies)
    try:
        yield built
    finally:
        await close_runtime(built)
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def live() -> AsyncIterator[Live]:
    """Cadence's Gemini Live address, pointed at the stand-in for the whole module."""
    records: list[LiveRecord] = []
    server: Server
    server, url = await start_live_stand_in(records)
    from cadence.local import gemini_live

    patch: pytest.MonkeyPatch = pytest.MonkeyPatch()
    patch.setattr(gemini_live, "URL", url)
    try:
        yield Live(records)
    finally:
        patch.undo()
        server.close()
        await server.wait_closed()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def served(runtime: Runtime, live: Live) -> AsyncIterator[tuple[RunManager, int]]:
    manager: RunManager = RunManager(runtime)
    stopping: asyncio.Event = asyncio.Event()
    listener = bind_listener("127.0.0.1", 0)
    port: int = listener.getsockname()[1]

    async def conversations(voice: VoiceConfig, words: TalkWords, key: str, choice: TalkChoice) -> ConversationFactory:
        assert key == KEY
        if live.handing is not None:
            request: str = live.handing

            def handing(send_bytes: SendBytes, send_text: SendText, work: Work) -> Conversation:
                return HandingConversation(send_text, work, request)

            return handing
        if live.broken:

            def broken(send_bytes: SendBytes, send_text: SendText, work: Work) -> Conversation:
                return BrokenConversation(send_text)

            return broken
        return cadence_factory(
            voice.language, words, voice.model, key, CompleteJudge() if live.own_turns else None, choice
        )

    context: ServerContext = ServerContext(
        runtime=runtime,
        manager=manager,
        scheduler=None,
        token=TOKEN,
        host="127.0.0.1",
        port=port,
        started_at=time.time(),
        stopping=stopping,
        talk=conversations,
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


def _events(logs: list[dict[str, Any]], event: str) -> list[dict[str, Any]]:
    return [line for line in logs if line["event"] == event]


async def _logged(logs: list[dict[str, Any]], event: str) -> dict[str, Any]:
    """The daemon's line ``event``, waited for: a session's last line comes after its socket closed."""
    async with asyncio.timeout(_WAIT_S):
        while not _events(logs, event):  # noqa: ASYNC110 - the log has no event of its own
            await asyncio.sleep(0.1)
    return _events(logs, event)[-1]


async def _session(port: int, thread: ThreadRecord) -> ClientConnection:
    """A socket past the guard and the ticket, as the page's client opens one."""
    async with _api(port) as api:
        answer: httpx.Response = await api.post("/api/voice/sessions", json={"thread_id": thread.id})
    assert answer.status_code == 200, answer.text
    ws: ClientConnection = await connect(
        f"ws://127.0.0.1:{port}/api/voice/live",
        origin=f"http://127.0.0.1:{port}",  # type: ignore[arg-type] # websockets types Origin as a str
        open_timeout=_WAIT_S,
    )
    await ws.send(str(answer.json()["ticket"]))
    return ws


async def _until_ended(ws: ClientConnection, silence: bytes | None) -> list[dict[str, Any]]:
    """The session's text messages up to its ``ended`` state, while the page sends ``silence`` (nothing, when None) as a
    microphone would."""
    messages: list[dict[str, Any]] = []

    async def talk() -> None:
        while silence is not None:
            try:
                await ws.send(silence)
            except ConnectionClosed:
                return
            await asyncio.sleep(0.02)

    sending: asyncio.Task[None] = asyncio.ensure_future(talk())
    try:
        async with asyncio.timeout(_WAIT_S):
            while True:
                message: str | bytes = await ws.recv()
                if isinstance(message, bytes):
                    continue
                data: dict[str, Any] = json.loads(message)
                messages.append(data)
                if data.get("type") == "state" and data.get("state") == "ended":
                    return messages
    finally:
        sending.cancel()


@pytest.mark.parametrize("silence", [None, bytes(_FRAME)], ids=["no_frames", "only_zeros"])
async def test_a_page_that_sends_no_sound_is_told_and_the_log_says_where_it_stopped(
    served: tuple[RunManager, int],
    runtime: Runtime,
    live: Live,
    monkeypatch: pytest.MonkeyPatch,
    silence: bytes | None,
) -> None:
    """A page whose microphone gives nothing (no frame, or a muted one's zeros) is not a session that went well: the
    voice says so in a line of its own, the session ends, and its log line says the page sent nothing."""
    _, port = served
    monkeypatch.setattr(talk_session, "NO_SOUND_WARN_S", 0.5)
    monkeypatch.setattr(talk_session, "NO_SOUND_END_S", 1.5)
    watch = talk_session._watch

    async def watch_on_test_time(
        clock: talk_session._Clock,
        bridge: talk_session.TalkBridge,
        limits: talk_session.TalkLimits,
        live: Callable[[], bool],
        lags: list[float],
        _loop: asyncio.AbstractEventLoop,
        warn: Callable[[talk_session.Silence], Awaitable[None]],
        thread_id: str,
    ) -> str:
        # Keep the real sleeps and socket, but let each watchdog tick advance its clock exactly one second.
        # Otherwise a slow voice handshake or a stalled runner can cross the end deadline before the first tick.
        samples = count(1)
        loop = cast(asyncio.AbstractEventLoop, SimpleNamespace(time=lambda: clock.opened + next(samples) // 2))
        return await watch(clock, bridge, limits, live, lags, loop, warn, thread_id)

    monkeypatch.setattr(talk_session, "_watch", watch_on_test_time)
    live.own_turns = False
    live.broken = False
    thread: ThreadRecord = await runtime.store.create_thread("Talk", "ui")
    words: TalkWords = WORDS["tr"]
    with capture_logs() as logs:
        ws: ClientConnection = await _session(port, thread)
        messages: list[dict[str, Any]] = await _until_ended(ws, silence)
        ended: dict[str, Any] = await _logged(logs, "voice_session_ended")
        await ws.close()
    said: list[dict[str, Any]] = [message for message in messages if message.get("type") == "caption"]
    assert [(line["text"], line["final"]) for line in said] == [(words.no_sound, False), (words.no_sound, True)], said
    verdict: str = "page_sent_nothing" if silence is None else "mic_silent"
    assert (ended["verdict"], ended["why"]) == (verdict, "no_frames" if silence is None else "mic_silent"), ended
    assert ended["frames_in"] == (0 if silence is None else ended["frames_zero"]), ended
    assert _events(logs, "voice_page_silent")[0]["why"] == ended["why"]


async def test_a_session_that_breaks_says_so_and_is_not_filed_as_a_page_that_closed(
    served: tuple[RunManager, int], runtime: Runtime, live: Live
) -> None:
    """What stops a session is in the log as an error with its type, the page is told the voice is gone, and the
    session's last line says it ended in error: it used to end as ``closed``, as if the page had gone."""
    _, port = served
    live.broken = True
    thread: ThreadRecord = await runtime.store.create_thread("Talk", "ui")
    words: TalkWords = WORDS["tr"]
    try:
        with capture_logs() as logs:
            ws: ClientConnection = await _session(port, thread)
            messages: list[dict[str, Any]] = await _until_ended(ws, b"\x01\x02" * (_FRAME // 2))
            ended: dict[str, Any] = await _logged(logs, "voice_session_ended")
            await ws.close()
    finally:
        live.broken = False
    said: list[str] = [str(message["text"]) for message in messages if message.get("type") == "caption"]
    assert said[-1] == words.unreachable, said
    assert _events(logs, "voice_session_failed")[0]["error"] == "ValueError"
    assert (ended["why"], ended["verdict"]) == ("error", "nothing_heard"), ended
