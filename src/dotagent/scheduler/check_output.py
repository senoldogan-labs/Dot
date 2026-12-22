"""Read a check's output without keeping all the lines between its opening and its verdict."""

import codecs
import json
import re

OUTPUT_CHARS: int = 8000
_VERDICT_CHARS: int = 65_536
# The line breaks str.splitlines accepts, with CRLF counted once even across two pipe reads.
_BREAK = re.compile(r"\r\n|[\r\v\f\x1c-\x1e\x85\u2028\u2029]")


class CheckOutput:
    def __init__(self) -> None:
        self._decode = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._cr = False
        self._size = 0
        self._head = ""
        self._end = 0
        self._before = 0
        self._candidate = ""
        self._width = 0
        self._significant = 0
        self._line_end = 0
        self._verdict = ""
        self._recent = ""
        self.tail = ""

    def feed(self, block: bytes) -> None:
        self._take(self._decode.decode(block))

    def _take(self, text: str) -> None:
        if not text:
            return
        if self._cr and text.startswith("\n"):
            text = text[1:]
        self._cr = text.endswith("\r")
        text = _BREAK.sub("\n", text)
        if not self._size:
            text = text.lstrip()
        base = self._size
        self._size += len(text)
        self._head += text[: max(0, OUTPUT_CHARS - len(self._head))]
        trimmed = text.rstrip()
        if trimmed:
            self.tail = (self._recent + trimmed)[-400:]
        self._recent = (self._recent + text)[-400:]
        first, sep, rest = text.partition("\n")
        self._append(first, base + len(first))
        if sep:
            self._end_line()
            self._rest(rest, base + len(first) + 1)

    def _rest(self, rest: str, offset: int) -> None:
        # Only the last two nonblank lines can affect the verdict and the end of the output before it.
        middle, sep, partial = rest.rpartition("\n")
        if sep and (kept := middle.rstrip()):
            prior, _, last = kept.rpartition("\n")
            if before := prior.rstrip():
                self._end = offset + len(before)
            self._append(last, offset + len(kept))
            self._end_line()
        self._append(partial, self._size)

    def _append(self, text: str, end: int) -> None:
        if not self._width:
            text = text.lstrip()
        self._candidate += text[: max(0, _VERDICT_CHARS - len(self._candidate))]
        self._width += len(text)
        if shown := text.rstrip():
            space = len(text) - len(shown)
            self._significant = self._width - space
            self._line_end = end - space

    def _end_line(self) -> None:
        if self._significant:
            self._before, self._end = self._end, self._line_end
            # A fragment of an overlong line must never be treated as a full verdict.
            self._verdict = self._candidate[: self._significant] if self._significant <= _VERDICT_CHARS else ""
        self._candidate = ""
        self._width = self._significant = 0

    @property
    def output_chars(self) -> int:
        return self._before

    def finish(self) -> tuple[bool, str] | None:
        self._take(self._decode.decode(b"", final=True))
        self._end_line()
        try:
            said: object = json.loads(self._verdict)
        except (ValueError, RecursionError):
            return None
        if not isinstance(said, dict) or set(said) != {"wake"} or not isinstance(said["wake"], bool):
            return None
        output = self._head[: self._before]
        if self._before > OUTPUT_CHARS:
            output += f"\n[cut: the check printed {self._before} characters]"
        return said["wake"], output
