"""What a command prints while it runs, for the chats that watch it (item 4021): the end of its output, sent as a live
event that is never stored, replayed or read by a model. The result of the call is the same with and without it.

The text passes the masks a finished result passes, over far more than is shown, and what cannot be judged yet stays
back: a line that has not ended, a private key or a list of secrets that has not closed."""

import asyncio
import re
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

from dotagent.agent.held_secrets import all_held_values
from dotagent.core.logs import get_logger
from dotagent.core.text import OVER_LINES_CHARS, mask_held, plain_text, redact_held, settled_end
from dotagent.secrets import known_secrets
from dotagent.tools.context import ToolContext

_log = get_logger(__name__)

# ``{"call_id", "text"}``, live only.
TOOL_OUTPUT_EVENT: str = "tool_output"

# How often a command's new output is told, at most: a phone reads no faster, and a short command tells nothing.
_EVERY_S: float = 1.0
# Told again after this long without news, for a chat opened while the command was quiet.
_AGAIN_S: float = 5.0
# How much of the end of the output is kept to be judged, and how much of it is shown: an opened step has no more room.
_KEPT_BYTES: int = 32 * 1024
_SHOWN_LINES: int = 20
_SHOWN_CHARS: int = 2_500
# A marker of a private key may lie across what was let go and what is kept.
_MARKER_BYTES: int = 128
_KEY_MARK: re.Pattern[bytes] = re.compile(rb"-----(BEGIN|END) [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_KEY_BEGINS: str = "-----BEGIN PRIVATE KEY-----\n"
_LINE_END: re.Pattern[str] = re.compile(r"[\n\r]")
_CONTROL: re.Pattern[str] = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


@dataclass(frozen=True)
class Printed:
    """The kept end of an output: its ended lines, whether earlier ones were let go (``cut``), and whether those left a
    private key open."""

    text: str
    cut: bool
    in_key: bool


class LiveOutput:
    """The end of what a command prints. Fed and read on the event loop."""

    def __init__(self) -> None:
        self.blocks: int = 0
        self._kept: bytearray = bytearray()
        self._cut: bool = False
        # What was let go: whether it left a private key open, whether it ended inside a line, and its last bytes.
        self._in_key: bool = False
        self._in_line: bool = False
        self._before: bytes = b""

    def feed(self, block: bytes) -> None:
        self.blocks += 1
        self._kept.extend(block)
        # Let grow to twice what is needed, so that a command that prints much is not trimmed at every block.
        if len(self._kept) > 2 * _KEPT_BYTES:
            self._trim()

    def _trim(self) -> None:
        """Let the oldest lines go, whole ones. An unended line too long to keep goes as it is, and so does its rest."""
        end: int = _line_end(self._kept, len(self._kept) - _KEPT_BYTES)
        upto: int = end or len(self._kept)
        gone: bytes = self._before + bytes(self._kept[:upto])
        self._in_key = _leaves_key_open(gone, self._in_key)
        self._in_line = end == 0
        self._before = gone[-_MARKER_BYTES:]
        self._cut = True
        del self._kept[:upto]

    def printed(self) -> Printed:
        """The kept lines that ended, without the rest of a line whose start was let go."""
        start: int = _line_end(self._kept, 0) if self._in_line else 0
        if self._in_line and start == 0:
            return Printed("", self._cut, self._in_key)
        in_key: bool = _leaves_key_open(self._before + bytes(self._kept[:start]), self._in_key)
        ended: int = max(self._kept.rfind(b"\n"), self._kept.rfind(b"\r")) + 1
        return Printed(self._kept[start:ended].decode("utf-8", errors="replace"), self._cut, in_key)


def _line_end(kept: bytearray, start: int) -> int:
    """Where the first line that ends at or after ``start`` ends, past its line end; 0 when none does."""
    return min((at + 1 for at in (kept.find(b"\n", start), kept.find(b"\r", start)) if at != -1), default=0)


def _leaves_key_open(gone: bytes, was_open: bool) -> bool:
    """Whether a private key is still being printed after ``gone``, by the last marker in it."""
    marks: list[bytes] = _KEY_MARK.findall(gone)
    return marks[-1] == b"BEGIN" if marks else was_open


def shown_text(printed: Printed, known: Sequence[str], held: Sequence[str]) -> str:
    """The end of ``printed`` as a chat may show it. Pure. ``known`` and ``held`` are the secrets Dot holds. After lines
    were let go, the first that are left are not shown, only read: a list of secrets may have begun before them."""
    text: str = (_KEY_BEGINS if printed.in_key else "") + printed.text
    masked: str = _masked(text, known, held)
    if printed.cut:
        # A mask may take line ends away and adds none, so leaving out as many lines leaves out at least those lines.
        masked = _without_lines(masked, len(_LINE_END.findall(text[:OVER_LINES_CHARS])) + 1)
    # A line a program writes over itself (a progress bar) is shown as it was left. What stood apart by a colour's
    # escape sequence stands together now, so it is judged again.
    lines: list[str] = [_last_written(line) for line in masked.split("\n")]
    clean: str = _masked(_CONTROL.sub("", plain_text("\n".join(lines))), known, held).rstrip()
    last: str = "\n".join(clean.split("\n")[-_SHOWN_LINES:])
    if len(last) > _SHOWN_CHARS:
        # From the start of a line; a last line longer than that by itself is shown by its end.
        last = last[-_SHOWN_CHARS:]
        last = last[last.find("\n") + 1 :]
    return last.strip("\n")


def _masked(text: str, known: Sequence[str], held: Sequence[str]) -> str:
    """What can be judged of ``text``, masked as a finished result is, and then each line of a secret of several lines:
    its other lines may have been let go. The lines come last: one may be a word the finished mask reads another secret
    by (``password:``)."""
    end: int = min(settled_end(text), _known_end(text, (*known, *held)))
    return mask_held(redact_held(text[:end], known, held), _lines(known), _lines(held))


def _known_end(text: str, values: Sequence[str]) -> int:
    """Where a secret of several lines begins that ``text`` ends inside of, line by line; its end when there is none."""
    begun: list[int] = [
        len(text) - at.end()
        for value in values
        for at in _LINE_END.finditer(value)
        if at.end() < len(value) and text.endswith(value[: at.end()])
    ]
    return min(begun, default=len(text))


def _lines(values: Sequence[str]) -> tuple[str, ...]:
    """The lines of those of ``values`` that have several. The marker of a private key is left out, as it is no secret
    and says that one follows."""
    lines: list[str] = [line.strip() for value in values if _LINE_END.search(value) for line in value.splitlines()]
    return tuple(dict.fromkeys(line for line in lines if not _KEY_MARK.search(line.encode())))


def _without_lines(text: str, count: int) -> str:
    """``text`` without its first ``count`` lines."""
    parts: list[str] = _LINE_END.split(text, maxsplit=count)
    return parts[-1] if len(parts) > count else ""


def _last_written(line: str) -> str:
    return next((part for part in reversed(line.split("\r")) if part), "")


@asynccontextmanager
async def telling(ctx: ToolContext, output: LiveOutput) -> AsyncIterator[None]:
    """Tell the chats that watch the run what ``output`` holds, while the body runs; nothing is told after it. A fault
    here is logged and ends the telling, never the command."""
    if ctx.call_id is None:
        yield
        return
    teller: asyncio.Task[None] = asyncio.create_task(_tell(ctx, ctx.call_id, output))
    try:
        yield
    finally:
        teller.cancel()
        # Not awaited itself: its end must not be taken for a stop of the command, nor hide one.
        await asyncio.wait({teller})


async def _tell(ctx: ToolContext, call_id: str, output: LiveOutput) -> None:
    told_blocks, told_at, shown = 0, time.monotonic(), ""
    try:
        while True:
            await asyncio.sleep(_EVERY_S)
            now: float = time.monotonic()
            quiet: bool = output.blocks == told_blocks and now - told_at < _AGAIN_S
            if quiet or not ctx.runtime.bus.watched(ctx.run_id, TOOL_OUTPUT_EVENT):
                continue
            told_blocks, told_at = output.blocks, now
            text: str = await asyncio.to_thread(_judged, output.printed())
            # Text that is held back again since is taken off the screen: an empty one says so, once.
            if text or shown:
                shown = text
                await ctx.runtime.bus.emit(ctx.run_id, TOOL_OUTPUT_EVENT, {"call_id": call_id, "text": text}, False)
    except Exception:  # noqa: BLE001 - logged with its traceback; what is told beside a command may not end it
        _log.exception("live_output_crashed", run_id=ctx.run_id)


def _judged(printed: Printed) -> str:
    """:func:`shown_text` with the secrets Dot holds now: one given while the command runs is among them."""
    return shown_text(printed, known_secrets(filled=True), all_held_values())
