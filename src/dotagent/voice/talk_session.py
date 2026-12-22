"""A Talk session (item 2652): the page's microphone and speaker to Gemini Live through Cadence, over the daemon's one
WebSocket, ``/api/voice/live``.

The socket's first message is the ticket (:mod:`dotagent.voice.talk_tickets`), read within :data:`FIRST_MESSAGE_S`;
nothing of Cadence starts before it is checked, and anything else closes the socket with 1008. Then the page's frames
go to the conversation (``feed_mic``) and its control messages to Cadence's own reader (``handle_control``, its test
controls off), and what the conversation says goes back. A session ends when the page stops it or the socket drops,
after ``[voice] idle_minutes`` with nobody speaking and no work call open, at ``[voice] most_minutes`` whatever happens,
when the owner switches Talk off, or when the page sends more than :data:`MOST_FRAMES_PER_S` frames or
:data:`MOST_BYTES_PER_S` bytes a second, or a frame larger than :data:`MOST_FRAME`: the microphone is 32 KB a second,
and Cadence's speech gate runs on the daemon's loop, so a page that sent more would hold it (the security review).
While it is open the daemon's loop lag is measured each second, and its p50 and p99 are logged as it ends
(``voice_session_ended``): the threshold the design set is 50 ms at p99.

What a session heard and said is counted (:mod:`dotagent.voice.talk_tally`) and logged as it ends: the page's
microphone frames in, the voice's audio frames out, the turns heard and said with their seconds (never the words), and
a ``verdict`` that says where a silent session stopped (item 2704). A page that sends no microphone frame, or only
zeros, for :data:`NO_SOUND_WARN_S` is told so in a line of the voice's; at :data:`NO_SOUND_END_S` the session ends, and
says why. A session that fails says so in its log (``voice_session_failed``) and ends as ``error``, not as a page that
closed. Cadence's own log lines go to Dot's log (:mod:`dotagent.voice.talk_logs`).

Cadence is imported only here and only when a session starts: onnxruntime has no wheel for an
Intel Mac, which goes without it, and ``POST /api/voice/sessions`` says so before any socket.
"""

import asyncio
import dataclasses
import json
import statistics
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from starlette.websockets import WebSocket, WebSocketState

from dotagent.config import VoiceConfig
from dotagent.core.logs import get_logger
from dotagent.voice.talk_bridge import StatusSink, TalkBridge, shown_attachment
from dotagent.voice.talk_choice import TalkChoice, pace_instruction
from dotagent.voice.talk_logs import bridge_cadence_logs
from dotagent.voice.talk_tally import Silence, Tally, Turn
from dotagent.voice.talk_tickets import TICKET_MAX_CHARS, Redeemed, Tickets
from dotagent.voice.talk_words import TalkLanguage, TalkWords

if TYPE_CHECKING:
    from cadence.local.turn_end import Judge

log = get_logger(__name__)

FIRST_MESSAGE_S: float = 5.0
MOST_FRAME: int = 16 * 1024
MOST_FRAMES_PER_S: int = 100
MOST_BYTES_PER_S: int = 64 * 1024
_POLICY_CLOSE: int = 1008
_ERROR_CLOSE: int = 1011
# What Google's refusal says when the owner's credit is used up (item 3809), and when a limit of the key's plan is
# reached, which a free key meets and which passes by itself (item 3816). A refused handshake carries its status alone.
_NO_CREDIT_SIGNS: tuple[str, ...] = ("credits are depleted", "credit balance is depleted", "(http 402)")
_LIMIT_SIGNS: tuple[str, ...] = ("exceeded your current quota", "resource has been exhausted", "(http 429)")
_TICK_S: float = 1.0
# A page whose microphone gave nothing to hear (no frame, or only zeros) is told so after this long, and the session
# ends after the longer one: the first time the browser asks for the microphone, the owner needs a while to say yes.
NO_SOUND_WARN_S: float = 20.0
NO_SOUND_END_S: float = 60.0
# The variable that makes Cadence load a Smart Turn model of its own, which it does not check against its sha256.
UNSAFE_ENVIRONMENT: tuple[str, ...] = ("CADENCE_SMART_TURN",)
# What the page is told the conversation's lines are about, to tell its idle time by.
_ACTIVE_KINDS: frozenset[str] = frozenset({"caption", "gate", "speech"})

type SendBytes = Callable[[bytes], Awaitable[None]]
type SendText = Callable[[str], Awaitable[None]]
type Work = Callable[[str, StatusSink | None], Awaitable[str]]
type RefusalCode = Literal["off", "unavailable", "missing_key", "unsafe_environment", "talking"]


class Conversation(Protocol):
    """What a session needs of its conversation: Cadence's ``GeminiLiveConversation``, or a test's stand-in."""

    async def start(self) -> None: ...

    async def feed_mic(self, pcm: bytes) -> None: ...

    async def say(self, text: str) -> int: ...

    async def aclose(self) -> None: ...


type ConversationFactory = Callable[[SendBytes, SendText, Work], Conversation]
# Builds a session's conversations from the voice's settings, its words, the key and the call screen's choice of voice
# and pace (Cadence's own, or a test's).
type FactoryMaker = Callable[[VoiceConfig, TalkWords, str, TalkChoice], Awaitable[ConversationFactory]]
# Reads a page's control message into the conversation (Cadence's ``handle_control``, its test controls off).
type ControlReader = Callable[[Conversation, str], Awaitable[None]]


@dataclass(frozen=True)
class TalkLimits:
    idle_s: float
    most_s: float


@dataclass(frozen=True)
class Readiness:
    """Whether Talk can start on this Mac, from what is known before a ticket: the owner's switch, Cadence, the key, the
    daemon's environment."""

    live: bool
    cadence: bool
    key: bool
    unsafe_environment: bool


def talk_refusal(ready: Readiness) -> RefusalCode | None:
    """Why Talk cannot start, the first reason the owner can act on; ``None`` when it can."""
    if not ready.live:
        return "off"
    if not ready.cadence:
        return "unavailable"
    if ready.unsafe_environment:
        return "unsafe_environment"
    if not ready.key:
        return "missing_key"
    return None


def unsafe_environment(environment: dict[str, str]) -> bool:
    return any(environment.get(name) for name in UNSAFE_ENVIRONMENT)


def cadence_static() -> Path:
    """The folder of Cadence's page client (``cadence-voice.js``), its worklets and its sounds."""
    from cadence.local.server import STATIC

    return STATIC


def cadence_importable() -> bool:
    """Whether Cadence's voice is installed here (not on an Intel Mac)."""
    try:
        import cadence.local.gemini_live  # noqa: F401 - imported only where it is there
    except ImportError:
        return False
    return True


# The ends of a session the page is told of in a line of its own.
_SAID_ENDS: frozenset[str] = frozenset({"idle", "most", "off", "no_frames", "mic_silent", "error"})
_CLOSE_CODES: dict[str, int] = {"flood": _POLICY_CLOSE, "error": _ERROR_CLOSE}


def _end_line(end: str, words: TalkWords) -> str:
    lines: dict[str, str] = {
        "idle": words.idle,
        "most": words.too_long,
        "no_frames": words.no_sound,
        "mic_silent": words.no_sound,
        "error": words.unreachable,
    }
    return lines.get(end, words.switched_off)


def _end_caption(end: str, words: TalkWords) -> str | None:
    """The final line spoken to the page when a session ends with ``end``, or ``None`` when silent."""
    return _end_line(end, words) if end in _SAID_ENDS else None


def _close_code(end: str) -> int:
    """The WebSocket close code for a session ending with ``end``."""
    return _CLOSE_CODES.get(end, 1000)


def _socket_open(client_state: WebSocketState, application_state: WebSocketState) -> bool:
    return WebSocketState.DISCONNECTED not in (client_state, application_state)


def _is_active_message(message: dict[str, object]) -> bool:
    return message.get("type") in _ACTIVE_KINDS


def _turn_event(turn: Turn | None) -> tuple[str, float] | None:
    """The log event and rounded seconds of a completed turn, or ``None``."""
    if turn is None:
        return None
    event: str = "voice_heard" if turn.kind == "heard" else "voice_said"
    return event, round(turn.seconds, 1)


def _start_failure_line(error: Exception, words: TalkWords) -> str:
    """The line shown to the page when ``conversation.start()`` raises ``error``.

    Cadence's refusal of the connection or the setup carries Google's reason in
    parentheses (item 3571); the page hears it in the owner's language, with the
    reason kept for the owner to act on, instead of the raw English alone. Credit used
    up (item 3809) and a limit reached (item 3816) are said plainly: no setting mends them.
    """
    if not isinstance(error, RuntimeError):
        return words.unreachable
    text = str(error)
    if text.startswith("Gemini Live refused"):
        said: str = text.casefold()
        if any(sign in said for sign in _NO_CREDIT_SIGNS):
            return words.no_credit
        if any(sign in said for sign in _LIMIT_SIGNS):
            return words.limit_reached
        reason = text[text.index("(") + 1 : -1] if text.endswith(")") and "(" in text else text
        return words.refused.format(reason=reason)
    return text


def _lag_line(lags: list[float]) -> dict[str, float]:
    if not lags:
        return {"lag_p50_ms": 0.0, "lag_p99_ms": 0.0}
    ordered: list[float] = sorted(lags)
    p99: float = ordered[min(len(ordered) - 1, round(0.99 * (len(ordered) - 1)))]
    return {"lag_p50_ms": round(statistics.median(ordered) * 1000, 1), "lag_p99_ms": round(p99 * 1000, 1)}


def _ended_fields(
    thread_id: str,
    end: str,
    opened: float,
    now: float,
    lags: list[float],
    tally: Tally,
) -> dict[str, int | float | str]:
    """The structured fields of ``voice_session_ended``."""
    return {
        "chat": thread_id,
        "why": end,
        "minutes": round((now - opened) / 60, 1),
        **_lag_line(lags),
        **tally.line(now),
    }


class _Clock:
    """When the session last heard or said something, how fast the page sends, and what the session has counted."""

    def __init__(self, now: float) -> None:
        self.opened: float = now
        self.active: float = now
        self.tally: Tally = Tally(now)
        self._second: int = int(now)
        self._frames: int = 0
        self._bytes: int = 0

    def frame(self, now: float, size: int) -> bool:
        """Count a frame of ``size`` bytes; false when it is more than the page may send in a second."""
        second: int = int(now)
        if second != self._second:
            self._second, self._frames, self._bytes = second, 0, 0
        self._frames += 1
        self._bytes += size
        return self._frames <= MOST_FRAMES_PER_S and self._bytes <= MOST_BYTES_PER_S


@dataclass(frozen=True)
class _SessionOut:
    """What the session sends back to the page, while counting audio, turns and activity."""

    ws: WebSocket
    clock: _Clock
    bridge: TalkBridge
    loop: asyncio.AbstractEventLoop
    closed: asyncio.Event
    thread_id: str

    async def send_bytes(self, data: bytes) -> None:
        if self.closed.is_set():
            return
        await self.ws.send_bytes(data)
        if self.clock.tally.audio(len(data), self.loop.time()):
            after_s: float = round(self.loop.time() - self.clock.opened, 1)
            log.info("voice_first_audio", chat=self.thread_id, after_s=after_s, bytes=len(data))

    async def send_text(self, data: str) -> None:
        if self.closed.is_set():
            return
        # Cadence's protocol messages are JSON objects, each with its type.
        message: dict[str, object] = json.loads(data)
        if _is_active_message(message):
            self.clock.active = self.loop.time()
        turn_event: tuple[str, float] | None = _turn_event(self.clock.tally.text(message, self.loop.time()))
        self.bridge.chat.feed(message)
        if turn_event is not None:
            log.info(turn_event[0], chat=self.thread_id, s=turn_event[1])
        await self.ws.send_text(data)


async def _first_message(ws: WebSocket) -> str | None:
    """The socket's first message when it is text of a ticket's size and comes in time; ``None`` otherwise."""
    try:
        message = await asyncio.wait_for(ws.receive(), FIRST_MESSAGE_S)
    except TimeoutError:
        return None
    text: object = message.get("text")
    if message.get("type") != "websocket.receive" or not isinstance(text, str) or len(text) > TICKET_MAX_CHARS:
        return None
    return text


async def serve_talk(
    ws: WebSocket,
    tickets: Tickets,
    factory: Callable[[], Awaitable[ConversationFactory]],
    read_control: ControlReader,
    bridge_for: Callable[[str], TalkBridge],
    words: TalkWords,
    limits: TalkLimits,
    live: Callable[[], bool],
) -> None:
    """One Talk session on ``ws``, already past the guard's checks, until it ends; ``live`` is the owner's switch."""
    bridge_cadence_logs()
    await ws.accept()
    text: str | None = await _first_message(ws)
    outcome: Redeemed | None = None if text is None else await tickets.redeem(text, time.time())
    if outcome is None or outcome.thread_id is None:
        log.warning("voice_session_refused", why="no ticket" if outcome is None else outcome.refused)
        await ws.close(_POLICY_CLOSE, "unauthorized")
        return
    try:
        await _talk(
            ws, await factory(), read_control, bridge_for(outcome.thread_id), words, limits, live, outcome.thread_id
        )
    finally:
        await tickets.end()


async def _start_session(conversation: Conversation, out: _SessionOut, words: TalkWords, hello: str) -> bool:
    """Send the opening hello and start ``conversation``; tell the page and close on failure."""
    await out.send_text(hello)
    try:
        await conversation.start()
    except RuntimeError as error:
        # Cadence's refusal of the connection or of the setup (a bad key, a model it does not know): said and shown.
        log.warning("voice_session_refused_by_google", chat=out.thread_id, error=str(error))
        await _failed_to_start(out.ws, out.send_text, out.closed, _start_failure_line(error, words))
        return False
    except Exception as error:
        # Google not reachable, or not answering the setup in time: none of it is a page that closed.
        kind: str = type(error).__name__
        log.error("voice_session_failed", chat=out.thread_id, stage="start", error=kind, exc_info=error)
        await _failed_to_start(out.ws, out.send_text, out.closed, _start_failure_line(error, words))
        return False
    log.info("voice_session_started", chat=out.thread_id)
    return True


def _task_end(finished: asyncio.Task[str], thread_id: str) -> str:
    """The reason ``finished`` stopped, logging an unexpected exception as ``error``."""
    failure: BaseException | None = finished.exception()
    if failure is None:
        return finished.result()
    # A session that breaks is not a page that closed: said in the log, and to the page.
    kind: str = type(failure).__name__
    log.error("voice_session_failed", chat=thread_id, stage="open", error=kind, exc_info=failure)
    return "error"


async def _close_open_session(out: _SessionOut, end: str, lags: list[float]) -> None:
    """Mark the session closed, close a connected socket with its status code, and log ``voice_session_ended``."""
    out.closed.set()
    if _socket_open(out.ws.client_state, out.ws.application_state):
        await out.ws.close(_close_code(end))
    now: float = out.loop.time()
    ended: dict[str, int | float | str] = _ended_fields(
        out.thread_id,
        end,
        out.clock.opened,
        now,
        lags,
        out.clock.tally,
    )
    # A session that heard nothing or got no answer is a warning: a silent failure is never filed as a success.
    (log.info if out.clock.tally.verdict() == "talked" else log.warning)("voice_session_ended", **ended)


async def _talk(
    ws: WebSocket,
    factory: ConversationFactory,
    read_control: ControlReader,
    bridge: TalkBridge,
    words: TalkWords,
    limits: TalkLimits,
    live: Callable[[], bool],
    thread_id: str,
) -> None:
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    clock: _Clock = _Clock(loop.time())
    out: _SessionOut = _SessionOut(
        ws=ws,
        clock=clock,
        bridge=bridge,
        loop=loop,
        closed=asyncio.Event(),
        thread_id=thread_id,
    )

    from cadence.local import protocol

    conversation: Conversation = factory(out.send_bytes, out.send_text, bridge.work)
    bridge.chat.start()
    lags: list[float] = []
    end: str = "closed"
    # One cleanup scope for the conversation (item 2735): Cadence opens its HTTP session before its socket, so a startup
    # that is cancelled before the session is up (the page left, the daemon stopping) closes it as a session that ran
    # does. ``_failed_to_start`` covers the startup that raises; a cancellation raises no ``Exception``.
    try:
        if not await _start_session(conversation, out, words, protocol.hello()):
            return
        watch: asyncio.Task[str] = asyncio.ensure_future(
            _watch(
                clock,
                bridge,
                limits,
                live,
                lags,
                loop,
                lambda _why: out.send_text(protocol.caption("agent", words.no_sound, final=False)),
                thread_id,
            ),
        )
        reading: asyncio.Task[str] = asyncio.ensure_future(
            _read(ws, conversation, read_control, bridge, clock, loop, thread_id)
        )
        try:
            done, _ = await asyncio.wait({watch, reading}, return_when=asyncio.FIRST_COMPLETED)
            end = _task_end(next(iter(done)), thread_id)
            caption: str | None = _end_caption(end, words)
            if caption is not None:
                await out.send_text(protocol.caption("agent", caption, final=True))
                await out.send_text(json.dumps({"type": "state", "state": "ended"}))
        finally:
            watch.cancel()
            reading.cancel()
            await _close_open_session(out, end, lags)
    finally:
        await conversation.aclose()
        await bridge.chat.finish()


async def _failed_to_start(ws: WebSocket, send_text: SendText, closed: asyncio.Event, line: str) -> None:
    """Say why the session did not start, as the voice's last line, and close the socket (``_talk`` closes the rest)."""
    await send_text(json.dumps({"type": "caption", "who": "agent", "text": line, "final": True}))
    await send_text(json.dumps({"type": "state", "state": "ended"}))
    closed.set()
    await ws.close(_ERROR_CLOSE, "the voice service refused the session")


async def _read(
    ws: WebSocket,
    conversation: Conversation,
    read_control: ControlReader,
    bridge: TalkBridge,
    clock: _Clock,
    loop: asyncio.AbstractEventLoop,
    thread_id: str,
) -> str:
    """Feed the page's frames to the conversation until the socket closes or the page sends too much. A control message
    that names a photo the owner showed (item 2844) goes to the bridge, which keeps it, and the voice is told in the
    bridge's fixed line; Cadence never reads it."""
    while True:
        message = await ws.receive()
        if message.get("type") == "websocket.disconnect":
            return "closed"
        data: object = message.get("bytes")
        text: object = message.get("text")
        size: int = len(data) if isinstance(data, bytes) else len(text) if isinstance(text, str) else 0
        if size > MOST_FRAME:
            log.warning("voice_frame_too_large", bytes=size)
            return "flood"
        if not clock.frame(loop.time(), size):
            log.warning("voice_session_flooded", most_frames=MOST_FRAMES_PER_S, most_bytes=MOST_BYTES_PER_S)
            return "flood"
        if isinstance(data, bytes):
            if clock.tally.mic(data, loop.time()):
                log.info("voice_page_audio", chat=thread_id, after_s=round(loop.time() - clock.opened, 1), bytes=size)
            await conversation.feed_mic(data)
        elif isinstance(text, str):
            photo: str | None = shown_attachment(text)
            if photo is None:
                await read_control(conversation, text)
            else:
                await conversation.say(await bridge.show(photo))


async def _watch(
    clock: _Clock,
    bridge: TalkBridge,
    limits: TalkLimits,
    live: Callable[[], bool],
    lags: list[float],
    loop: asyncio.AbstractEventLoop,
    warn: Callable[[Silence], Awaitable[None]],
    thread_id: str,
) -> str:
    """End the session when the owner switched Talk off, when it was idle or open too long, or when the page's
    microphone gave it nothing to hear for :data:`NO_SOUND_END_S`; say so, after :data:`NO_SOUND_WARN_S`, to the page.
    Measure the loop's lag each tick meanwhile."""
    warned: bool = False
    while True:
        asked: float = loop.time()
        await asyncio.sleep(_TICK_S)
        now: float = loop.time()
        lags.append(max(0.0, now - asked - _TICK_S))
        if not live():
            return "off"
        if now - clock.opened >= limits.most_s:
            return "most"
        if bridge.open_calls == 0 and now - clock.active >= limits.idle_s:
            return "idle"
        silence: Silence | None = clock.tally.silence()
        if silence is None:
            continue
        if now - clock.opened >= NO_SOUND_END_S:
            return silence
        if not warned and now - clock.opened >= NO_SOUND_WARN_S:
            warned = True
            log.warning(
                "voice_page_silent",
                chat=thread_id,
                why=silence,
                after_s=round(now - clock.opened, 1),
                frames_in=clock.tally.frames_in,
            )
            await warn(silence)


def cadence_factory(
    language: TalkLanguage,
    words: TalkWords,
    model: str,
    api_key: str,
    judge: "Judge | None",
    choice: TalkChoice | None = None,
) -> ConversationFactory:
    """Conversations of Cadence's Gemini Live with Dot's copy: its persona with Dot's rules and a line for the pace the
    owner chose (item 2767), its lines for a busy call and a lost connection, the key given (never ``GEMINI_API_KEY``),
    the voice the owner chose, and the addressee judge off whatever the environment says."""
    from cadence.local.gemini_live import GeminiLiveConversation
    from cadence.locales import voice_en, voice_tr

    choice = TalkChoice() if choice is None else choice

    base = voice_tr.COPY if language == "tr" else voice_en.COPY
    copy = dataclasses.replace(
        base,
        persona=base.persona + words.persona + pace_instruction(language, choice.pace),
        work_busy=words.busy,
        unreachable=words.unreachable,
    )

    def make(send_bytes: SendBytes, send_text: SendText, work: Work) -> Conversation:
        return GeminiLiveConversation(
            send_bytes,
            send_text,
            model=model,
            voice=choice.voice,
            work=work,
            turn_judge=judge,
            copy=copy,
            api_key=api_key,
            addressee_judge=None,
        )

    return make


async def load_judge() -> "Judge | None":
    """Smart Turn, loaded once in a thread (the first time it downloads 8.7 MB, checked against its sha256)."""
    from cadence.local.gemini_live import load_turn_judge

    return await asyncio.to_thread(load_turn_judge)


async def read_cadence_control(conversation: Conversation, text: str) -> None:
    from cadence.local.server import handle_control

    await handle_control(conversation, text, test_controls=False)
