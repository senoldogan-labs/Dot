"""A Talk call in its chat (item 2883): what the owner says and what Dot says are messages of the chat, as they happen.

A call's words used to reach only the call screen: the owner's spoken line was in the chat only as the model's rewording
of it, when the voice handed a request over (:mod:`dotagent.voice.talk_bridge`), and what Dot said in answer was never
in it. Now each exchange is a run of the chat, as a typed message and its answer are, which the chat view already draws
and streams, live and after a reload. The run is made by :meth:`RunManager.open_spoken`:
source ``voice``, chat mode, no model work. Its ``goal`` is the owner's line, as the speech was written down, and
``heard`` events carry the line while it grows (id 0, live only, ``{"text", "final"}``, the whole line so far); the
words Dot says stream as the ``delta`` events of a model's answer (``kind`` ``text``, ``step`` 1, ``says``
``message``), and the run ends done with them as its result. A task the voice hands over (``work``) ends the open run
first (:meth:`TalkChat.hand_over`): the chat holds one run at a time, and the task is a run of its own, with its steps
and its answer, as it was. What Dot says of that answer is not written again: the answer is the task's message.

The chat is written beside the call, never in its way. The session hands each caption to :meth:`TalkChat.feed`, which
only puts it in a queue; one task writes the queue into the chat, joining the pieces of a line that came while it
wrote, and a fault there is logged and the call goes on. The one wait on the call's path is :meth:`hand_over`, before a
task starts, a write or two to the local store, bounded by :data:`HAND_OVER_S`. Nothing here reaches the model's own
history of the chat (Dot's spoken words may carry what a page it read said), and no word is logged.
"""

import asyncio
import contextlib
from dataclasses import dataclass
from typing import Literal, Protocol

from dotagent.agent.manager import RunManager
from dotagent.core.errors import RunConflict
from dotagent.core.logs import get_logger
from dotagent.events import EventBus
from dotagent.store.db import Store
from dotagent.store.models import RunRecord

log = get_logger(__name__)

# The longest :meth:`TalkChat.hand_over` waits to end the open run before a task starts, and the longest the end of the
# call waits to end it.
HAND_OVER_S: float = 2.0
# A run still open this long after the last caption is ended: Dot chose silence, or the call went quiet, and its chat
# is free.
TURN_QUIET_S: float = 12.0
HEARD_EVENT: str = "heard"
_DELTA_EVENT: str = "delta"
_RESET_EVENT: str = "reset"


@dataclass(frozen=True)
class _Line:
    """What the session told the page that the chat needs: a caption of the owner (``user``) or of Dot (``agent``), or
    the voice starting (``start``) or ending (``end``) its speech."""

    kind: Literal["user", "agent", "start", "end"]
    text: str = ""
    final: bool = False


@dataclass
class _Turn:
    """The open run: the owner's line, whether it is settled, and what Dot has said of its answer."""

    run: RunRecord
    heard: str
    settled: bool = False
    said: str = ""


def line_of(message: dict[str, object]) -> _Line | None:
    """The line a message of the session to the page makes for the chat, ``None`` for any other message."""
    kind: object = message.get("type")
    if kind == "caption":
        who: object = message.get("who")
        text: object = message.get("text")
        if who in ("user", "agent") and isinstance(text, str):
            return _Line("user" if who == "user" else "agent", text, message.get("final") is True)
    elif kind == "speech" and message.get("phase") in ("start", "end"):
        return _Line("start" if message.get("phase") == "start" else "end")
    return None


def joined(lines: list[_Line]) -> list[_Line]:
    """``lines`` with each caption that a newer one of the same speaker takes the place of dropped: a caption holds its
    whole line so far, so the newer one says it all, and a settled caption stays."""
    kept: list[_Line] = []
    for line in lines:
        if kept and line.kind in ("user", "agent") and kept[-1].kind == line.kind and not kept[-1].final:
            kept[-1] = line
        else:
            kept.append(line)
    return kept


class ChatWords(Protocol):
    """What a Talk session needs of the chat it writes: :class:`TalkChat`, or :class:`NoChat` for a bridge with none."""

    def start(self) -> None: ...

    def feed(self, message: dict[str, object]) -> None: ...

    async def hand_over(self) -> None: ...

    async def finish(self) -> None: ...


class NoChat:
    """A call whose words are written nowhere: every call of it does nothing."""

    def start(self) -> None:
        return None

    def feed(self, message: dict[str, object]) -> None:
        return None

    async def hand_over(self) -> None:
        return None

    async def finish(self) -> None:
        return None


class TalkChat:
    """The words of one Talk call, written into the chat ``thread_id``."""

    def __init__(self, manager: RunManager, store: Store, bus: EventBus, thread_id: str) -> None:
        self._manager: RunManager = manager
        self._store: Store = store
        self._bus: EventBus = bus
        self._thread_id: str = thread_id
        self._queue: asyncio.Queue[_Line] = asyncio.Queue()
        self._lock: asyncio.Lock = asyncio.Lock()
        self._turn: _Turn | None = None
        # Whether the voice is speaking now: the owner's words that come then are Google's late writing-down of the line
        # being answered, never a new line (Cadence closes them off the same way).
        self._speaking: bool = False
        # The owner's line was refused a run (one works in the chat): its other pieces are not written either.
        self._refused: bool = False
        # The run a task took the place of, and its words: a settled caption that comes late is the same line.
        self._handed: _Turn | None = None
        self._writer: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Begin writing what :meth:`feed` is given."""
        self._writer = asyncio.ensure_future(self._write_forever())

    def feed(self, message: dict[str, object]) -> None:
        """Take a message the session sends the page. Never waits and never raises: the call's audio and captions do not
        depend on the chat."""
        line: _Line | None = line_of(message)
        if line is not None:
            self._queue.put_nowait(line)

    async def hand_over(self) -> None:
        """End the open run, with the pieces fed so far written first, so that a task can start in the chat. Bounded by
        :data:`HAND_OVER_S`: a chat that does not answer in time holds nothing up, and the task is queued as it is
        behind any run."""
        try:
            await asyncio.wait_for(self._settle(handing=True), HAND_OVER_S)
        except TimeoutError:
            log.warning("talk_chat_hand_over_late", chat=self._thread_id)
        except Exception as error:  # noqa: BLE001 - the chat never holds a task up
            log.warning("talk_chat_hand_over_failed", chat=self._thread_id, error=type(error).__name__)

    async def finish(self) -> None:
        """The call ended: stop writing, write what was fed, and end the open run."""
        writer: asyncio.Task[None] | None = self._writer
        if writer is not None:
            writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)
        try:
            await asyncio.wait_for(self._settle(handing=False), HAND_OVER_S)
        except Exception as error:  # noqa: BLE001 - a call that ended is not held by its chat; a timeout is one
            log.warning("talk_chat_not_ended", chat=self._thread_id, error=type(error).__name__)

    async def _settle(self, *, handing: bool) -> None:
        async with self._lock:
            pending: list[_Line] = []
            while not self._queue.empty():
                pending.append(self._queue.get_nowait())
            for line in joined(pending):
                await self._write(line)
            turn: _Turn | None = self._turn
            if turn is not None:
                await self._end(turn)
                self._handed = turn if handing else None

    async def _write_forever(self) -> None:
        while True:
            try:
                first: _Line = await asyncio.wait_for(self._queue.get(), TURN_QUIET_S if self._turn else None)
            except TimeoutError:
                async with self._lock:
                    await self._guarded_end()
                continue
            pending: list[_Line] = [first]
            while not self._queue.empty():
                pending.append(self._queue.get_nowait())
            async with self._lock:
                for line in joined(pending):
                    await self._write(line)

    async def _guarded_end(self) -> None:
        turn: _Turn | None = self._turn
        if turn is not None:
            with contextlib.suppress(Exception):
                await self._end(turn)

    async def _write(self, line: _Line) -> None:
        """One line into the chat; a fault is logged and the next line goes on from a closed run."""
        try:
            if line.kind in ("start", "end"):
                await self._voice(line.kind == "start")
            elif line.kind == "user":
                await self._heard(line.text, line.final)
            else:
                await self._said(line.text, line.final)
        except Exception as error:  # noqa: BLE001 - a fault of the chat never breaks the call
            log.warning("talk_chat_not_written", chat=self._thread_id, error=type(error).__name__)
            await self._guarded_end()

    async def _voice(self, speaking: bool) -> None:
        self._speaking = speaking
        if not speaking and self._turn is not None and self._turn.said != "":
            await self._end(self._turn)

    async def _heard(self, text: str, final: bool) -> None:
        words: str = text.strip()
        if words == "" or self._speaking:
            return
        turn: _Turn | None = self._turn
        if turn is not None and (turn.settled or turn.said != ""):
            await self._end(turn)
            turn = None
        if turn is None and await self._late(words, final):
            return
        if turn is None:
            turn = await self._open(words, final)
            if turn is None:
                return
        turn.heard = words
        await self._tell_heard(turn.run, words, final)
        if final:
            turn.settled = True
            await self._store.set_run_goal(turn.run.id, words)

    async def _late(self, words: str, final: bool) -> bool:
        """Whether ``words`` are the line of the run a task took the place of, said again or grown."""
        handed: _Turn | None = self._handed
        if handed is None or not (words.startswith(handed.heard) or handed.heard.startswith(words)):
            self._handed = None
            return False
        if final and words != handed.heard:
            handed.heard = words
            await self._store.set_run_goal(handed.run.id, words)
            await self._tell_heard(handed.run, words, True)
        return True

    async def _open(self, words: str, final: bool) -> _Turn | None:
        if self._refused:
            self._refused = not final
            return None
        try:
            run: RunRecord = await self._manager.open_spoken(self._thread_id, words)
        except RunConflict:
            # A run works in the chat (a task, a typed message): the line stays out of it; the next line tries again.
            self._refused = not final
            log.info("talk_chat_busy", chat=self._thread_id)
            return None
        self._turn = _Turn(run=run, heard=words)
        self._handed = None
        return self._turn

    async def _tell_heard(self, run: RunRecord, words: str, final: bool) -> None:
        await self._bus.emit(run.id, HEARD_EVENT, {"text": words, "final": final}, False)

    async def _said(self, text: str, final: bool) -> None:
        turn: _Turn | None = self._turn
        if turn is None or text.strip() == "":
            return
        if not turn.settled:
            turn.settled = True
            await self._tell_heard(turn.run, turn.heard, True)
            await self._store.set_run_goal(turn.run.id, turn.heard)
        piece: str = text[len(turn.said) :] if text.startswith(turn.said) else text
        if not text.startswith(turn.said):
            await self._bus.emit(
                turn.run.id, _DELTA_EVENT, {"kind": _RESET_EVENT, "text": "", "step": 1, "says": "message"}, False
            )
        turn.said = text
        if piece != "":
            await self._bus.emit(
                turn.run.id, _DELTA_EVENT, {"kind": "text", "text": piece, "step": 1, "says": "message"}, False
            )
        if final:
            await self._end(turn)

    async def _end(self, turn: _Turn) -> None:
        self._turn = None
        await self._manager.end_spoken(turn.run, turn.said.strip())
