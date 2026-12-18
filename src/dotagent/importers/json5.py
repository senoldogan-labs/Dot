"""The subset of JSON5 OpenClaw writes in ``openclaw.json``: comments, trailing commas, single quotes and unquoted keys.

Strict JSON is read as JSON. A file that is neither is refused without a snippet of its text, which can hold a secret.
"""

import json


class Json5Error(ValueError):
    """The text is neither JSON nor the JSON5 subset this reader accepts."""


def _scan_digits(text: str, pos: int) -> int:
    """Advance ``pos`` across one or more digits in ``text``, or refuse it."""
    end: int = pos
    n: int = len(text)
    while end < n and text[end].isdigit():
        end += 1
    if end == pos:
        raise Json5Error("the file is not JSON")
    return end


def _scan_fraction(text: str, pos: int) -> int:
    """Advance ``pos`` across an optional fractional part (``.digits``) in ``text``."""
    if pos < len(text) and text[pos] == ".":
        return _scan_digits(text, pos + 1)
    return pos


def _scan_exponent(text: str, pos: int) -> int:
    """Advance ``pos`` across an optional exponent (``e[+-]?digits``) in ``text``."""
    if pos >= len(text) or text[pos] not in "eE":
        return pos
    pos += 1
    if pos < len(text) and text[pos] in "+-":
        pos += 1
    return _scan_digits(text, pos)


def _parse_number(token: str) -> int | float:
    """Convert a scanned numeric ``token`` to ``int`` when whole, else ``float``."""
    return int(token) if token.removeprefix("-").isdigit() else float(token)


class _Reader:
    def __init__(self, text: str) -> None:
        self._text: str = text
        self._n: int = len(text)
        self._i: int = 0

    def done(self) -> bool:
        return self._i >= self._n

    def _peek(self) -> str:
        return "" if self.done() else self._text[self._i]

    def _skip(self) -> None:
        while not self.done():
            char: str = self._peek()
            if char in " \t\r\n":
                self._i += 1
                continue
            if self._text.startswith("//", self._i):
                self._i += 2
                while not self.done() and self._peek() not in "\r\n":
                    self._i += 1
                continue
            if self._text.startswith("/*", self._i):
                end: int = self._text.find("*/", self._i + 2)
                if end < 0:
                    raise Json5Error("the file is not JSON")
                self._i = end + 2
                continue
            return

    def parse(self) -> object:
        self._skip()
        value: object = self._value()
        self._skip()
        if not self.done():
            raise Json5Error("the file is not JSON")
        return value

    def _value(self) -> object:
        self._skip()
        char: str = self._peek()
        if char == "{":
            return self._object()
        if char == "[":
            return self._array()
        if char in "\"'":
            return self._string(char)
        if char == "t" and self._text.startswith("true", self._i):
            self._i += 4
            return True
        if char == "f" and self._text.startswith("false", self._i):
            self._i += 5
            return False
        if char == "n" and self._text.startswith("null", self._i):
            self._i += 4
            return None
        if char == "-" or char.isdigit():
            return self._number()
        raise Json5Error("the file is not JSON")

    def _object(self) -> dict[str, object]:
        self._i += 1
        found: dict[str, object] = {}
        while True:
            self._skip()
            if self._peek() == "}":
                self._i += 1
                return found
            key: str = self._key()
            self._skip()
            if self._peek() != ":":
                raise Json5Error("the file is not JSON")
            self._i += 1
            found[key] = self._value()
            self._skip()
            if self._peek() == ",":
                self._i += 1
                continue
            if self._peek() == "}":
                self._i += 1
                return found
            raise Json5Error("the file is not JSON")

    def _array(self) -> list[object]:
        self._i += 1
        found: list[object] = []
        while True:
            self._skip()
            if self._peek() == "]":
                self._i += 1
                return found
            found.append(self._value())
            self._skip()
            if self._peek() == ",":
                self._i += 1
                continue
            if self._peek() == "]":
                self._i += 1
                return found
            raise Json5Error("the file is not JSON")

    def _key(self) -> str:
        self._skip()
        char: str = self._peek()
        if char in "\"'":
            return self._string(char)
        if not (char.isalpha() or char in "_$"):
            raise Json5Error("the file is not JSON")
        start: int = self._i
        self._i += 1
        while not self.done() and (self._peek().isalnum() or self._peek() in "_$"):
            self._i += 1
        return self._text[start : self._i]

    def _string(self, quote: str) -> str:
        self._i += 1
        chars: list[str] = []
        while not self.done():
            char = self._text[self._i]
            self._i += 1
            if char == quote:
                return "".join(chars)
            if char in "\r\n":
                raise Json5Error("the file is not JSON")
            if char != "\\":
                chars.append(char)
                continue
            if self.done():
                raise Json5Error("the file is not JSON")
            escaped: str = self._text[self._i]
            self._i += 1
            mapped: dict[str, str] = {
                "n": "\n",
                "r": "\r",
                "t": "\t",
                "b": "\b",
                "f": "\f",
                "\\": "\\",
                "/": "/",
                "'": "'",
                '"': '"',
            }
            if escaped in mapped:
                chars.append(mapped[escaped])
            elif escaped == "u" and self._i + 4 <= self._n:
                hexes: str = self._text[self._i : self._i + 4]
                self._i += 4
                try:
                    chars.append(chr(int(hexes, 16)))
                except ValueError as error:
                    raise Json5Error("the file is not JSON") from error
            else:
                raise Json5Error("the file is not JSON")
        raise Json5Error("the file is not JSON")

    def _number(self) -> int | float:
        start: int = self._i
        pos: int = start + 1 if self._peek() == "-" else start
        pos = _scan_digits(self._text, pos)
        pos = _scan_fraction(self._text, pos)
        pos = _scan_exponent(self._text, pos)
        self._i = pos
        return _parse_number(self._text[start:pos])


def loads(text: str) -> object:
    """``text`` as JSON, or as the JSON5 subset :class:`_Reader` accepts."""
    try:
        return json.loads(text)
    except ValueError:
        # Not strict JSON (or a number past Python's digit limit): read as JSON5, which refuses it if it is not.
        pass
    try:
        return _Reader(text.lstrip("\ufeff")).parse()
    except Json5Error:
        raise
    except ValueError as error:
        # A digit ``str.isdigit`` takes that ``int`` does not (``²``), or a number past the digit limit.
        raise Json5Error("the file is not JSON") from error
