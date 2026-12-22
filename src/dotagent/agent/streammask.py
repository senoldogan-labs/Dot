"""A model's reply as it streams, with the secrets Dot holds masked in it (item 551). The message a step stores is
masked whole, so what the screens draw while the step streams must not show the start of a secret that its next delta
completes. Only what may still become part of one waits: plain words are shown as they come, so the reply streams as
it did and its end adds no more than the word it was writing."""

import asyncio
import time
from collections.abc import Sequence
from typing import Literal

from dotagent.core.secret_forms import held_forms
from dotagent.core.text import HELD_SECRET_MIN_CHARS, redact_held
from dotagent.core.types import JsonObject
from dotagent.llm.types import DeltaSink, StreamDelta
from dotagent.store.models import RunMode

# Put after the text that waits: a mask that takes it in, with the secret before it, says the text ends inside a secret
# that the next characters would lengthen.
_PROBE: str = "A"
# Put after the last words, alone or after the separator that may still come between a name and its value: a mask
# that takes it in says they introduce a secret (``Bearer``, ``password =``, ``Authorization: Basic``, ``--token``),
# whose value is still to come, so they wait for it.
_VALUE_PROBE: str = "Zq7Xv0Wk3Rt8Yp2Mn5Lb9Hc4"
_SEPARATORS: tuple[str, ...] = (" ", ": ", " = ", "=")
# How many words before the value a secret's introduction takes at most (``Authorization: Basic`` is two).
_INTRODUCTION_WORDS: int = 4
# The header of a PEM block: from it to its end the block is a private key's, which the mask takes whole.
_BLOCK_START: str = "-----BEGIN"
_BLOCK_EDGE: str = "-----"
# How often a step's stream reaches the screens at most (item 2198): the deltas a model sends within it are masked
# and told as one. A model's first words are shown at once, the rest at most ten times a second, so the daemon masks,
# publishes and writes to each stream a tenth of what a model sending a word every 10 ms gave it, one delta at a time
# (about 1 ms of the event loop each with six runs streaming), and the screens draw as often.
STREAM_WINDOW_S: float = 0.1
# How many words' answers a stream's mask keeps (:meth:`StreamMask._introduces`) before it begins again.
_INTRODUCTIONS_KEPT: int = 4096


# What a step's words are, as far as the run knows while they stream (item 1166): "update", told on the way to the
# step's calls, which cannot be the run's answer; "message", the answer of a chat; "either", words that may be either
# until the step ends, with calls or without. No model says which before its words are written: its calls come after
# them.
Said = Literal["update", "either", "message"]


def said_in_loop(mode: RunMode, used_tools: bool, at_limit: bool, nudges_left: bool) -> Said:
    """What a step's words are in Dot's own loop (agent/loop.py), whose rules say when a reply with no call is the
    answer: in a chat always; in a task or research run only before the run used a tool, at its limit, or once the run
    was told to finish as often as it is told (``nudges_left`` false). Else words with no call after them are sent
    back to finish, which brings the answer, so the words are an update whatever comes after them."""
    if mode == "chat":
        return "message"
    return "update" if used_tools and not at_limit and nudges_left else "either"


def said_in_harness(mode: RunMode) -> Said:
    """What a step's words are in Claude Code's and OpenCode's runs: a chat's are its message; a task's may be its
    answer whenever the step ends with no call (45 of 68 of the owner's Claude Code tasks in the week to 2026-11-13
    ended with a reply that called nothing, never having called finish), so they are either."""
    return "message" if mode == "chat" else "either"


def delta_event(delta: StreamDelta, step: int, said: Said) -> JsonObject:
    """The ``delta`` event of a step's stream, as every harness sends it (Dot's own loop, Claude Code's and OpenCode's):
    ``says`` is what its words are as far as the run knows (:data:`Said`). An update streams folded with the steps from
    its first word (item 1162); words that may be the answer stream in sight, as an update until their step ends with
    no call, so an answer streams as it is written and an update never looks like a message (item 1166)."""
    return {"kind": delta.kind, "text": delta.text, "step": step, "says": said}


def _in_word(char: str) -> bool:
    """Whether ``char`` can be a character of a key or a token: one that is not a space, in ASCII, where a key is. A run
    of the words of a language written without spaces has none, so it is cut where it is."""
    return char.isascii() and not char.isspace()


def _word_start(text: str) -> int:
    """Where the word ``text`` ends with starts, the word being written; ``len(text)`` when it ends with none."""
    start: int = len(text)
    while start > 0 and _in_word(text[start - 1]):
        start -= 1
    return start


def _word_starts(text: str, before: int, most: int) -> list[int]:
    """Where the last ``most`` words of ``text[:before]`` start, the nearest first."""
    starts: list[int] = []
    at: int = before
    while at > 0 and len(starts) < most:
        while at > 0 and text[at - 1].isspace():
            at -= 1
        start: int = at
        while start > 0 and not text[start - 1].isspace():
            start -= 1
        if start == at:
            break
        starts.append(start)
        at = start
    return starts


def _block_start(text: str) -> int:
    """Where the header of a PEM block starts on the last line of ``text`` when the header has not ended yet;
    ``len(text)`` when none is under way."""
    line: int = text.rfind("\n") + 1
    begin: int = text.rfind(_BLOCK_START, line)
    if begin == -1 or text.find(_BLOCK_EDGE, begin + len(_BLOCK_START)) != -1:
        return len(text)
    return begin


class StreamMask:
    """The deltas of a step on their way to the screens (``show``), masked as the stored message is. The text so far is
    masked as a whole, so a secret split between two deltas is found; what may still become a part of one waits: the
    word being written, the end of the text where it is the start of a secret Dot holds, words that introduce a secret
    whose value is still to come, the header of a private key's block, and text that ends inside a secret which the
    next characters would lengthen. :meth:`flush` shows what waits when the step's stream ends. The deltas heard within
    ``window_s`` of the last showing are masked and shown as one (:data:`STREAM_WINDOW_S`), in the order heard; the
    first after a pause is shown at once. A secret that is
    quoted, has spaces in it and is introduced by more than a few words can show its start before its end comes; the
    stored message masks it whole."""

    def __init__(self, show: DeltaSink, window_s: float) -> None:
        self._show: DeltaSink = show
        self._known: tuple[str, ...] = ()
        self._held: tuple[str, ...] = ()
        self._forms: tuple[str, ...] = ()
        self._kind: Literal["text", "thinking"] = "text"
        self._waiting: str = ""
        # The deltas heard and not masked yet (item 2198), all of the kind ``_heard_kind``: masked and shown
        # together once ``window_s`` has passed since the stream was last shown (:meth:`_show_heard`).
        self._window_s: float = window_s
        self._heard: list[str] = []
        self._heard_kind: Literal["text", "thinking"] = "text"
        self._shown_at: float = -window_s
        self._due: asyncio.TimerHandle | None = None
        self._late: set[asyncio.Task[None]] = set()
        # What a showing a timer began failed with, raised by the next delta or :meth:`flush`, so it fails the step.
        self._failed: BaseException | None = None
        # What :meth:`_introduces` found of the words asked about, for the secrets of the step.
        self._introductions: dict[str, bool] = {}
        # One showing at a time, in the order they began: the deltas a timer shows go out before those heard after.
        self._turn: asyncio.Lock = asyncio.Lock()

    def begin(self, known: Sequence[str]) -> None:
        """The stream of the next step: masked with the secrets ``known`` (:func:`dotagent.secrets.known_secrets`);
        what the last one left waiting is dropped."""
        self.begin_held(known, ())

    def begin_held(self, known: Sequence[str], held: Sequence[str]) -> None:
        """:meth:`begin` for a chat whose cards hold ``held``, masked wherever they stand (item 3782)."""
        self._known = tuple(value for value in known if len(value) >= HELD_SECRET_MIN_CHARS)
        self._held = tuple(held)
        self._forms = held_forms((*self._known, *self._held), HELD_SECRET_MIN_CHARS)
        self._waiting = ""
        self._introductions = {}
        self._failed = None
        self._shown_at = -self._window_s
        self._drop_heard()

    def _redact(self, text: str) -> str:
        """``text`` masked as the step's stored message is (:func:`~dotagent.core.text.redact_held`)."""
        return redact_held(text, self._known, self._held)

    async def __call__(self, delta: StreamDelta) -> None:
        self._raise_failed()
        kind: Literal["text", "thinking", "reset", "call"] = delta.kind
        if kind == "call":
            # Words to show come as text and thinking; the router hands no call on (item 2303).
            return
        if kind == "reset":
            async with self._turn:
                self._drop_heard()
                self._waiting = ""
                await self._show(delta)
            return
        if self._heard and kind != self._heard_kind:
            await self._show_heard()
        self._heard_kind = kind
        self._heard.append(delta.text)
        wait: float = self._shown_at + self._window_s - time.monotonic()
        if wait <= 0:
            await self._show_heard()
        elif self._due is None:
            self._due = asyncio.get_running_loop().call_later(wait, self._show_late)

    async def flush(self) -> None:
        """The stream of the step has ended: what was heard and what waits is shown, masked. A showing a timer began
        is awaited first, so that what it failed with fails the step."""
        if self._late:
            # Waited for, not awaited: what one failed with is raised once, from where its callback kept it.
            await asyncio.wait(tuple(self._late))
        self._raise_failed()
        await self._show_heard()
        async with self._turn:
            rest: str = self._waiting
            self._waiting = ""
            if rest:
                await self._show(StreamDelta(kind=self._kind, text=self._redact(rest)))

    async def show_heard(self) -> None:
        """Show what was heard now, masked, without waiting for the window to pass: before what a step does next
        that the screens draw (a tool it calls mid-stream), so that its words come first. The word being written
        still waits."""
        await self._show_heard()

    def drop(self) -> None:
        """The step ended without its stream's end (it failed, or was given up): what was heard and not shown is
        dropped, and no timer shows it after the step."""
        self._drop_heard()

    def _raise_failed(self) -> None:
        failed: BaseException | None = self._failed
        self._failed = None
        if failed is not None:
            raise failed

    def _drop_heard(self) -> None:
        self._heard = []
        if self._due is not None:
            self._due.cancel()
            self._due = None

    def _show_late(self) -> None:
        """The window after the last showing has passed with deltas heard since: they are shown now."""
        self._due = None
        task: asyncio.Task[None] = asyncio.get_running_loop().create_task(self._show_heard())
        self._late.add(task)
        task.add_done_callback(self._late_done)

    def _late_done(self, task: asyncio.Task[None]) -> None:
        """A showing a timer began has ended: what it failed with is kept for the next delta or :meth:`flush`."""
        self._late.discard(task)
        if not task.cancelled() and task.exception() is not None:
            self._failed = task.exception()

    async def _show_heard(self) -> None:
        """Mask and show the deltas heard so far as one."""
        async with self._turn:
            if self._due is not None:
                self._due.cancel()
                self._due = None
            if not self._heard:
                return
            text: str = "".join(self._heard)
            kind: Literal["text", "thinking"] = self._heard_kind
            self._heard = []
            self._shown_at = time.monotonic()
            await self._mask(kind, text)

    async def _mask(self, kind: Literal["text", "thinking"], text: str) -> None:
        """Show what of ``text`` no later text can change, masked; keep the rest waiting."""
        if kind != self._kind:
            rest: str = self._waiting
            self._waiting = ""
            if rest:
                await self._show(StreamDelta(kind=self._kind, text=self._redact(rest)))
            self._kind = kind
        shown, self._waiting = self._settled(self._waiting + text)
        if shown:
            await self._show(StreamDelta(kind=self._kind, text=shown))

    def _secret_start(self, text: str) -> int:
        """Where the longest end of ``text`` that is the start of a secret Dot holds begins, in any of the forms
        :func:`~dotagent.core.secret_forms.forms_of` knows; ``len(text)`` when none is."""
        start: int = len(text)
        for value in self._forms:
            for size in range(min(len(value) - 1, len(text)), 0, -1):
                if text.endswith(value[:size]):
                    start = min(start, len(text) - size)
                    break
        return start

    def _introduction_start(self, text: str, before: int) -> int:
        """Where the last words of ``text[:before]`` start when they introduce a secret whose value is still to come
        (:data:`_VALUE_PROBE`), with or without the separator that may come before it (``password`` waits for its
        ``=``); ``len(text)`` when they do not."""
        for start in _word_starts(text, before, _INTRODUCTION_WORDS):
            if self._introduces(text[start:before]):
                return start
        return len(text)

    def _introduces(self, words: str) -> bool:
        """Whether ``words`` introduce a secret whose value is still to come, remembered for the step (item
        2198): the last words of a stream are asked about again and again, each time with four separators, and
        that was half of what masking a stream cost."""
        known: bool | None = self._introductions.get(words)
        if known is not None:
            return known
        found: bool = any(
            not self._redact(f"{words}{separator}{_VALUE_PROBE}").endswith(_VALUE_PROBE) for separator in _SEPARATORS
        )
        if len(self._introductions) >= _INTRODUCTIONS_KEPT:
            self._introductions.clear()
        self._introductions[words] = found
        return found

    def _settled(self, waiting: str) -> tuple[str, str]:
        """The start of ``waiting`` that no later text can change, masked, and the rest of it, as it is."""
        whole: str = self._redact(waiting)
        if self._redact(f"{waiting}{_PROBE}") != f"{whole}{_PROBE}":
            return "", waiting
        word: int = _word_start(waiting)
        cut: int = min(
            word, self._secret_start(waiting), self._introduction_start(waiting, word), _block_start(waiting)
        )
        if cut <= 0:
            return "", waiting
        head: str = self._redact(waiting[:cut])
        if f"{head}{self._redact(waiting[cut:])}" != whole:
            # A secret stands across the cut: it is shown once it has ended.
            return "", waiting
        return head, waiting[cut:]
