"""Whether an AppleScript or a JavaScript for Automation presses a control that pays (item 3870): read from the name the
script writes out for the control it presses through System Events, by the words a click of Dot's own is judged by
(:func:`dotagent.policy.elements.label_asks_to_pay`).

Only the names of the pressed control count: those in the press itself, those a variable of it was given before, and
those it is compared with where the comparison decides about the press. A text the script types, saves, shows or only
checks for is none of them.

It also reads whether a script puts JavaScript into a browser's page (item 4051,
:func:`puts_javascript_into_a_page`), by the verb each browser's dictionary gives it, never by the application's
name: the words in a string or a comment are talk about the verb, not the verb."""

import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Literal

from dotagent.policy.elements import label_asks_to_pay

type PressLanguage = Literal["AppleScript", "JavaScript"]


@dataclass(frozen=True, slots=True)
class _Control:
    """A control as a script writes it: ``named`` the part that may name it, ``written`` the words a comparison of the
    same control repeats (``b``, ``button i``, ``bs[i]``), empty when there are none."""

    named: str
    written: str


@dataclass(frozen=True, slots=True)
class _Given:
    """What a variable is given ``at`` a place: ``control`` the control in it, ``whole`` all of it.
    It replaces what the variable held for whatever stands before ``until``, the end of the block it is in."""

    at: int
    until: int
    control: _Control
    whole: str


@dataclass(frozen=True, slots=True)
class _Compared:
    """A comparison, and the stretches of the script it decides about: those that run only when the name is that one."""

    text: str
    decides: tuple[tuple[int, int], ...]


@dataclass(frozen=True, slots=True)
class _Denies:
    """How a language denies a bracket: how it opens, what each joining word turns into, and the denial of one piece."""

    opens: re.Pattern[str]
    joins: dict[str, str]
    one: Callable[[str], str]


@dataclass(slots=True)
class _Read:
    """A script as it is read, its strings written as ``"<their place in strings>"`` and its comments gone."""

    strings: tuple[str, ...]
    presses: list[tuple[int, _Control]] = field(default_factory=list[tuple[int, _Control]])
    given: dict[str, list[_Given]] = field(default_factory=lambda: defaultdict[str, list[_Given]](list))
    # What the calls of a handler or function hand each of its parameters, and where.
    handed: dict[str, list[tuple[int, _Control]]] = field(
        default_factory=lambda: defaultdict[str, list[tuple[int, _Control]]](list)
    )
    compared: list[_Compared] = field(default_factory=list[_Compared])
    # The variables given a value taken from a control written so, and where: looked up once for all its presses.
    taken_from: dict[str, list[tuple[int, str]]] = field(default_factory=dict[str, list[tuple[int, str]]])


# How far a bracket or a value is followed, so that no part of a long script is read again to its end.
_REACH: int = 1000
# How many brackets around a condition are left behind.
_MOST_BRACKETS: int = 10
# How many presses are followed. Of a script with more, which nobody writes by hand, every string counts as a name.
_MOST_PRESSES: int = 400
# How many values one press is followed through.
_MOST_STEPS: int = 500
_STRING: re.Pattern[str] = re.compile(r'"(\d+)"')
# A name of a variable or a function, in the letters of any alphabet.
_NAME: str = r"(?:[^\W\d]|\$)[\w$]*"
_WORD: re.Pattern[str] = re.compile(_NAME)
# A name that stands for a variable: one after a dot (``b.name()``) is a part of what stands before it, and the key of
# an object (``{name: "Add"}``) is a word.
_VARIABLE: re.Pattern[str] = re.compile(rf"(?:(?<![\w$.])|(?<=\.\.\.))(?!(?:(?<=[{{,])|(?<=[{{,]\s)){_NAME} ?:){_NAME}")


# What a regular expression is written with besides the words it looks for.
_PATTERN_CLASS: re.Pattern[str] = re.compile(r"\[\^?(\\?.)[^\]]*\]")
_PATTERN_BREAKS: re.Pattern[str] = re.compile(r"\(\?(?:[:=!]|<[=!]|<\w+>)|[\^$()|]")
_PATTERN_SPACES: re.Pattern[str] = re.compile(r"\\s[*+?]?|\.[*+]\??")
_PATTERN_SIGNS: re.Pattern[str] = re.compile(r"\\[bB]|\{\d+,?\d*\}|[*+?]|\\(?=\W)")


def _pattern_words(pattern: str) -> str:
    """The words a regular expression looks for, each alternative and group on a line of its own, as a label is read:
    ``^(Pay|Buy)$`` finds "Pay" and "Buy"."""
    words: str = _PATTERN_BREAKS.sub("\n", _PATTERN_CLASS.sub(r"\1", pattern))
    return _PATTERN_SIGNS.sub("", _PATTERN_SPACES.sub(" ", words))


def _lexed(script: str, lexer: re.Pattern[str]) -> tuple[str, tuple[str, ...]]:
    strings: list[str] = []

    def told(found: re.Match[str]) -> str:
        text: str | None = next((group for group in found.groups() if group is not None), None)
        if text is None:
            return " "
        strings.append(_pattern_words(text) if found.lastgroup == "pattern" else text)
        return f'"{len(strings) - 1}"'

    code: str = lexer.sub(told, re.sub(r"[ \t]+", " ", script))
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t]+", " ", code)), tuple(strings)


def _held(read: _Read, variable: str, at: int) -> tuple[int, list[_Given]]:
    """What ``variable`` may hold at ``at``, and since where: a value given in a branch is one of several."""
    before: list[_Given] = [given for given in read.given.get(variable, []) if given.at < at]
    for index in range(len(before) - 1, -1, -1):
        if before[index].until > at:
            return before[index].at, before[index:]
    return -1, before


def _mentions(text: str, written: str) -> bool:
    return re.search(rf"(?<![\w$.]){re.escape(written)}(?![\w$])", text) is not None


def _deciding(read: _Read, written: str, at: int) -> list[str]:
    """The comparisons of the control ``written`` so (``b``, ``button i``), or of a value taken from it, that decide
    about what stands at ``at``. One before a variable of it was given something else is of another control."""
    since: int = max((_held(read, variable, at)[0] for variable in set(_VARIABLE.findall(written))), default=-1)
    if written not in read.taken_from:
        read.taken_from[written] = [
            (given.at, name)
            for name, values in read.given.items()
            for given in values
            if _mentions(given.whole, written)
        ]
    names: set[str] = {written, *(name for given_at, name in read.taken_from[written] if since < given_at < at)}
    return [
        compared.text
        for compared in read.compared
        if any(start <= at < end and start > since for start, end in compared.decides)
        and any(_mentions(compared.text, name) for name in names)
    ]


def _names(read: _Read) -> Iterator[str]:
    """Every name the script writes for a control it presses."""
    seen: set[tuple[int, _Control]] = set()
    for press in dict.fromkeys(read.presses):
        parts: list[tuple[int, _Control]] = [press]
        for _ in range(_MOST_STEPS):
            if not parts:
                break
            at, control = parts.pop()
            if (at, control) in seen:
                continue
            seen.add((at, control))
            deciding: list[str] = _deciding(read, control.written, at) if control.written else []
            yield from (
                read.strings[int(found)] for text in (control.named, *deciding) for found in _STRING.findall(text)
            )
            for variable in set(_VARIABLE.findall(" ".join(deciding))) - {control.written}:
                # What a name is compared with may be kept in a variable (``b.name() === label``).
                parts.extend((given.at, _Control(given.control.named, "")) for given in _held(read, variable, at)[1])
                parts.extend(read.handed.get(variable, []))
            for variable in set(_VARIABLE.findall(control.named)):
                parts.extend((given.at, given.control) for given in _held(read, variable, at)[1])
                parts.extend(read.handed.get(variable, []))


# --- AppleScript, read line by line in small letters: it does not tell them from capitals. A place is a line's number.

_AS_LEXED: re.Pattern[str] = re.compile(
    r"\"(?P<string>(?:[^\"\\]|\\.)*)\"|\(\*.*?\*\)|--[^\n]*|^[ \t]*#[^\n]*", re.DOTALL | re.MULTILINE
)
_AS_GIVES: re.Pattern[str] = re.compile(
    r"\b(?:set (?P<set>\w+) to|repeat with (?P<loop>\w+) (?:in|from)|property (?P<property>\w+) ?:) ?(?P<value>.*)"
)
_AS_COPIES: re.Pattern[str] = re.compile(r"\bcopy (?P<value>.*) to (?P<name>\w+)$")
_AS_HANDLER: re.Pattern[str] = re.compile(r"^(?:on|to) (\w+) ?\(([^()]*)\)")
_AS_CALL: re.Pattern[str] = re.compile(r"\b(\w+) ?\(([^()]*)\)")
_AS_PRESS: re.Pattern[str] = re.compile(r"\b(click|perform)\b(.*)")
_AS_IF: re.Pattern[str] = re.compile(r"^(else )?if (.*?)(?: then\b(.*))?$")
_AS_TELLS: re.Pattern[str] = re.compile(r"\btell (.*?)(?: to\b|$)")
_AS_NESTS: re.Pattern[str] = re.compile(r" to (?=tell\b)")
_AS_OPENS: re.Pattern[str] = re.compile(
    r"^(?:repeat|try|on(?! error\b)|to|considering|ignoring|with timeout|using terms)\b"
)
_AS_LEAVES: re.Pattern[str] = re.compile(r"^(?:exit repeat|return|error)\b|\bthen (?:exit repeat|return|error)\b")
_AS_NOT: re.Pattern[str] = re.compile(r"\b(?:not|(?:is|does|are|do)n['’]t)\b|≠|/=")

_AS_PLACE: re.Pattern[str] = re.compile(r"^(?:the )?(?:(?:first |last )item|item \S+|some item) (?:of|in) ")


def _top_level(part: str, words: tuple[str, ...]) -> int:
    """Where one of ``words`` stands outside every bracket of ``part``, or its length."""
    depth: int = 0
    for at, char in enumerate(part):
        if depth == 0 and part.startswith(words, at):
            return at
        depth += (char in "({") - (char in ")}")
    return len(part)


def _pairs(code: str) -> dict[int, int]:
    """Where each bracket's other half stands, both ways."""
    pairs: dict[int, int] = {}
    opened: list[int] = []
    for at, char in enumerate(code):
        if char in "([{":
            opened.append(at)
        elif char in ")]}" and opened:
            start: int = opened.pop()
            pairs[start], pairs[at] = at, start
    return pairs


def _within(stretches: list[tuple[int, int]], at: int) -> bool:
    """Whether ``at`` stands in one of ``stretches``: in order, each inside another or apart from it."""
    before: int = bisect_right(stretches, at, key=lambda stretch: stretch[0])
    return any(at < end for _, end in stretches[max(0, before - _MOST_BRACKETS) : before])


def _unwrapped(part: str) -> str:
    bare: str = part.strip()
    while bare.startswith("(") and _top_level(bare[1:], (")",)) == len(bare) - 2:
        bare = bare[1:-1].strip()
    return bare


def _denied(held: str, denies: _Denies, depth: int) -> str:
    """The denial of ``held``, each of its pieces denied: ``a or b`` is no ``a`` and no ``b``."""
    bare: str = _unwrapped(held)
    if depth == _MOST_BRACKETS or _top_level(bare, tuple(denies.joins)) == len(bare):
        return denies.one(bare)
    told: list[str] = []
    while (cut := _top_level(bare, tuple(denies.joins))) < len(bare):
        join: str = next(join for join in denies.joins if bare.startswith(join, cut))
        told += [_denied(bare[:cut], denies, depth + 1), denies.joins[join]]
        bare = bare[cut + len(join) :]
    return "".join(("(", *told, _denied(bare, denies, depth + 1), ")"))


def _each_denied(code: str, denies: _Denies) -> str:
    """``code`` with what a denied bracket holds denied piece by piece, so that each piece still says so when the
    condition is cut into its comparisons."""
    if denies.opens.search(code) is None:
        return code
    pairs: dict[int, int] = _pairs(code)
    told: list[str] = []
    at: int = 0
    while (found := denies.opens.search(code, at)) is not None:
        end: int = pairs.get(found.end() - 1, len(code))
        if end - found.end() > _REACH or end == len(code) or code.startswith((".", "?.", "[", "("), end + 1):
            # It ends too far away to be read, or nowhere, or is only the start of what is denied
            # (``!(b.name() || "").includes("Pay")``): it stays as written, and what stands in it is read on.
            told.append(code[at : found.end()])
            at = found.end()
            continue
        told += [code[at : found.start()], _denied(code[found.end() : end], denies, 0)]
        at = end + 1
    return "".join((*told, code[at:]))


def _only_outside(words: re.Pattern[str], piece: str) -> re.Match[str] | None:
    """The one match of ``words`` in ``piece``, or ``None`` when there are more or it stands inside a bracket, where it
    says something of another thing than ``piece`` itself (``b = w.buttons().find(x => x.name() === "Pay")``)."""
    found: list[re.Match[str]] = list(words.finditer(piece))
    before: str = piece[: found[0].start()] if len(found) == 1 else "("
    return found[0] if sum(map(before.count, "([{")) == sum(map(before.count, ")]}")) else None


def _as_denied(piece: str) -> str:
    """The denial of one comparison. A denied denial is none: ``not (n is not "Pay")`` is ``n is "Pay"``."""
    denial: re.Match[str] | None = _only_outside(_AS_NOT, piece)
    return f"not ({piece})" if denial is None else f"{piece[: denial.start()]}{piece[denial.end() :]}"


_AS_DENIES: _Denies = _Denies(opens=re.compile(r"\bnot ?\("), joins={" and ": " or ", " or ": " and "}, one=_as_denied)


def _as_unwrapped(target: str) -> str:
    """``target`` without the brackets around it, the place it is picked from a list by (``item 1 of (…)``), and what a
    bracket that comes first stands in (``(first button whose …) of window 1``)."""
    bare: str = target.strip()
    for _ in range(_MOST_BRACKETS):
        before: str = bare
        bare = _AS_PLACE.sub("", bare).strip()
        closes: int = 1 + _top_level(bare[1:], (")",))
        if bare.startswith("(") and re.match(r" ?(?:of |in |$)", bare[closes + 1 :]) is not None:
            bare = bare[1:closes].strip()
        if bare == before:
            break
    return bare


def _as_named(target: str) -> str:
    """The part of ``target`` that names the control itself, without the groups and the window it stands in: the first
    element, and what a filter asks for (``whose name is "Pay"``, ``where its name is "Pay"``), not what it leaves out
    (``whose name is not "Pay"``)."""
    bare: str = _as_unwrapped(target)
    if bare.startswith("{"):
        return bare
    clauses: list[str] = re.split(r" (?:and|or) ", bare[_top_level(bare, (" whose ", " where ")) :])
    # ``name`` there is the control's own property, no variable: ``whose name is "Save"`` beside a ``set name``.
    clauses = [
        re.sub(
            r"^(\s*(?:whose|where)(?: its)? |\s*)name\b(?= ?[=≠]| (?:is|contains|starts|begins|ends|does|equals?)\b)",
            r"\1name_of",
            clause,
        )
        for clause in clauses
    ]
    filtered: str = " ".join(clause for clause in clauses if _AS_NOT.search(clause) is None)
    return f"{bare[: _top_level(bare, (' of ', ' whose ', ' where '))]} {filtered}".strip()


def _as_control(target: str) -> _Control:
    named: str = _as_named(target)
    return _Control(named, "" if '"' in named else named.strip("() ").removeprefix("the "))


@dataclass(frozen=True, slots=True)
class _Blocks:
    """Where the blocks of a script end: ``ends`` the end of the block each line stands in, ``turns`` the line of the
    ``else`` or the ``end`` that closes the part of an ``if`` each line opens."""

    ends: list[int]
    turns: dict[int, int]


def _as_told(line: str) -> str | None:
    """What the ``tell`` block that opens on ``line`` tells, the innermost one of ``tell … to tell …``, or ``None``
    when none opens there."""
    inner: str = _AS_NESTS.split(line)[-1]
    return inner.removeprefix("tell ") if line.startswith("tell ") and " to " not in inner else None


def _as_blocks(lines: list[str]) -> _Blocks:
    ends: list[int] = [len(lines)] * len(lines)
    turns: dict[int, int] = {}
    opened: list[int] = []
    for at, line in enumerate(lines):
        if opened and (line == "end" or line.startswith(("end ", "else"))):
            start: int = opened.pop()
            turns[start] = at
            for inside in range(start + 1, at):
                ends[inside] = min(ends[inside], at)
        condition: re.Match[str] | None = _AS_IF.search(line)
        if condition is not None:
            if not (condition.group(3) or "").strip():
                opened.append(at)
        elif line == "else" or _AS_OPENS.search(line) or _as_told(line) is not None:
            opened.append(at)
    return _Blocks(ends=ends, turns=turns)


def _as_decides(lines: list[str], blocks: _Blocks, at: int, negated: bool) -> tuple[tuple[int, int], ...]:
    """The lines the ``if`` at ``at`` decides about: its own part, or, for a name it is not, the ``else`` and what
    comes after a part that leaves."""
    turn: int = blocks.turns.get(at, at + 1)
    inside: list[str] = lines[at : max(turn, at + 1)]
    leaves: bool = any(_AS_LEAVES.search(line) for line in inside)
    if not negated:
        after: int = blocks.ends[at]
        return ((at, max(turn, at + 1)), *(((after, len(lines)),) if leaves else ()))
    other: int = blocks.turns.get(turn, turn)
    return ((turn, other), *(((turn, blocks.ends[at]),) if leaves else ()))


def _as_pressed(line: str, told: list[str]) -> _Control | None:
    """The control a press on ``line`` presses, its own or that of the ``tell`` around it."""
    press: re.Match[str] | None = _AS_PRESS.search(line)
    if press is None:
        return None
    target: str = press.group(2)
    if press.group(1) == "perform":
        target = target[_top_level(target, (" of ",)) + len(" of ") :]
    if target.strip() not in {"", "it"}:
        return _as_control(target)
    here: list[str] = _AS_TELLS.findall(line[: press.start()])
    return _as_control(here[-1] if here else (told[-1] if told else ""))


def _as_given(read: _Read, line: str, at: int, until: int) -> None:
    gives: re.Match[str] | None = _AS_GIVES.search(line)
    copies: re.Match[str] | None = _AS_COPIES.search(line) if gives is None else None
    if gives is not None:
        name: str = gives.group("set") or gives.group("loop") or gives.group("property")
        value: str = gives.group("value")
    elif copies is not None:
        name, value = copies.group("name"), copies.group("value")
    else:
        return
    whole_block: bool = _AS_IF.search(line) is None
    read.given[name].append(_Given(at, until if whole_block else at + 1, _as_control(value), value))


def _as_without_comments(script: str) -> str:
    """``script`` with its ``(* *)`` comments blanked, a comment inside a comment ending neither, and neither a
    string nor a ``--`` or ``#`` comment starting one. A script in which one never closes does not compile, or is
    misread here: it is given back whole, so that nothing in it is hidden."""
    if "(*" not in script:
        return script
    told: list[str] = []
    depth: int = 0
    quoted: bool = False
    at: int = 0
    while at < len(script):
        pair: str = script[at : at + 2]
        if depth:
            depth += (pair == "(*") - (pair == "*)")
            told.append("  " if pair in {"(*", "*)"} else "\n" if script[at] == "\n" else " ")
            at += 2 if pair in {"(*", "*)"} else 1
        elif quoted:
            told.append(script[at : at + 2] if script[at] == "\\" else script[at])
            quoted = script[at] != '"'
            at += 2 if script[at] == "\\" else 1
        elif pair == "(*":
            depth = 1
            told.append("  ")
            at += 2
        elif pair == "--" or script[at] == "#":
            end: int = script.find("\n", at)
            end = len(script) if end < 0 else end
            told.append(script[at:end])
            at = end
        else:
            quoted = script[at] == '"'
            told.append(script[at])
            at += 1
    return script if depth else "".join(told)


def _read_applescript(script: str) -> _Read:
    joined: str = re.sub(r"¬[ \t]*\n?", " ", _as_without_comments(script.replace("\r\n", "\n").replace("\r", "\n")))
    code, strings = _lexed(joined, _AS_LEXED)
    lines: list[str] = [_each_denied(line.strip(), _AS_DENIES) for line in code.lower().split("\n")]
    blocks: _Blocks = _as_blocks(lines)
    read: _Read = _Read(strings=strings)
    parameters: dict[str, list[str]] = {
        made.group(1): _WORD.findall(made.group(2)) for line in lines if (made := _AS_HANDLER.search(line))
    }
    told: list[str] = []
    opened_at: dict[int, int] = {end: start for start, end in blocks.turns.items()}
    for at, line in enumerate(lines):
        _as_given(read, line, at, blocks.ends[at])
        control: _Control | None = _as_pressed(line, told)
        if control is not None:
            read.presses.append((at, control))
        condition: re.Match[str] | None = _AS_IF.search(line)
        for written in re.split(r" (?:and|or) ", condition.group(2)) if condition is not None else ():
            clause: str = re.sub(r"\bname of\b", "name_of", written)  # The control's property, no variable.
            negated: bool = _AS_NOT.search(clause) is not None
            read.compared.append(_Compared(clause, _as_decides(lines, blocks, at, negated)))
        for call in _AS_CALL.finditer(line) if _AS_HANDLER.search(line) is None else ():
            for parameter in parameters.get(call.group(1), []):
                read.handed[parameter].append((at, _Control(call.group(2), "")))
        opens: str | None = _as_told(line)
        if opens is not None:
            told.append(opens)
        elif at in opened_at and _as_told(lines[opened_at[at]]) is not None:
            told.pop()
    return read


# --- JavaScript for Automation. A place is a character's.

# A regular expression counts as a string: ``/pay now/i.test(b.name())`` compares a name too.
_JS_LEXED: re.Pattern[str] = re.compile(
    r"\"(?P<double>(?:[^\"\\\n]|\\.)*)\"|'(?P<single>(?:[^'\\\n]|\\.)*)'|`(?P<template>(?:[^`\\]|\\.)*)`"
    r"|//[^\n]*|/\*.*?\*/|(?:(?<=[(,=>:\[!&|?{};])|(?<=\breturn))[ ]?/(?P<pattern>(?![/*])(?:[^/\\\n]|\\.)+)/[a-z]*",
    re.DOTALL,
)
# A line break that ends no statement: one beside an operator or a comma, or inside brackets.
_JS_GOES_ON: re.Pattern[str] = re.compile(r"(?<=[(\[,=&|?:+<>!])\n|\n(?=[)\](\[,=&|?:+<>])")
_JS_GIVES: re.Pattern[str] = re.compile(rf"(?<![\w$.])({_NAME}) ?(?:=(?![=>])|of\b)")
_JS_PARAMETERS: str = r"\(?([\w$, ]{0,200})\)? ?"
_JS_CALLBACK: re.Pattern[str] = re.compile(rf"\. ?\w+ ?(\() ?(?:function ?\w* ?{_JS_PARAMETERS}\{{|{_JS_PARAMETERS}=>)")
_JS_FUNCTION: re.Pattern[str] = re.compile(
    rf"\bfunction (\w+) ?{_JS_PARAMETERS}\{{|\b(\w+) ?= ?(?:function ?{_JS_PARAMETERS}\{{|{_JS_PARAMETERS}=>)"
)
_JS_CALL: re.Pattern[str] = re.compile(rf"(?<![\w$.])({_NAME}) ?\(")
_JS_PRESS: re.Pattern[str] = re.compile(
    r"(?:\?\.|\.)\s?(?:click|perform) ?(?:\?\. ?)?\(|(?:\?\. ?)?\[ ?\"(\d+)\" ?\] ?(?:\?\. ?)?\("
)
_JS_IF: re.Pattern[str] = re.compile(r"\bif ?\(")
_JS_CLAUSE_ENDS: re.Pattern[str] = re.compile(r"&&|\|\||[;{}\n]|\?(?!\.)|=>|\b(?:while|return|else)\b")
_JS_COMPARES: re.Pattern[str] = re.compile(r"[=!]==?|\. ?(?:includes|indexOf|startsWith|endsWith|match|test|has) ?\(")
# What a filter leaves out: ``whose({_not: [{name: "Pay"}]})``.
_JS_LEFT_OUT: re.Pattern[str] = re.compile(r"\b_not ?: ?(\[)")
_JS_NOT: re.Pattern[str] = re.compile(r"!|={2,3} ?(?:-1|false)\b|< ?0\b")
# Two of them are none: ``n.indexOf("Pay") !== -1``.
_JS_NOT_NOT: re.Pattern[str] = re.compile(r"!={1,2} ?(?:-1|false)\b|!!")
# A callback with statements of its own may leave at a name it is not, and so pick the one it names.
_JS_STATEMENTS: re.Pattern[str] = re.compile(r"\b(?:if|return false)\b|\?(?!\.)")
_JS_SKIPS: re.Pattern[str] = re.compile(r"\s*\{?\s*return\b ?(?:false|null|undefined|0)?\s*(?:;\s*\}?|\}|\n)")
# What a script writes to its log picks nothing.
_JS_LOG_CALL: re.Pattern[str] = re.compile(r"(?:console\. ?\w+|\$\. ?NSLog) ?\(")
_JS_DENIES_ALL: re.Pattern[str] = re.compile(r"!(?![=!]) ?")
_JS_OPERAND: re.Pattern[str] = re.compile(r"[\w$\".]|\?\.|\s(?=[.(\[])")
_JS_JOINS: re.Pattern[str] = re.compile(r"&&|\|\|")
_JS_EQUALS: re.Pattern[str] = re.compile(r"[!=]==?|<(?= ?0\b)")
_JS_TURNED: dict[str, str] = {"!": "===", "=": "!==", "<": ">="}
_JS_CHOICE: re.Pattern[str] = re.compile(r"\?(?!\.)")
_JS_LEAVES: re.Pattern[str] = re.compile(r"\b(?:continue|return|break|throw)\b")


def _js_block_ends(code: str, pairs: dict[int, int]) -> list[tuple[int, int]]:
    """From where on which block's end is the nearest, in order: for :func:`_js_until`."""
    turns: list[tuple[int, int]] = [(0, len(code))]
    ends: list[int] = [len(code)]
    for at, char in enumerate(code):
        if char == "{" and at in pairs:
            ends.append(pairs[at])
            turns.append((at, ends[-1]))
        elif char == "}" and at in pairs and len(ends) > 1:
            ends.pop()
            turns.append((at, ends[-1]))
    return turns


def _js_until(turns: list[tuple[int, int]], at: int) -> int:
    return turns[bisect_right(turns, at, key=lambda turn: turn[0]) - 1][1]


def _js_chain(code: str, pairs: dict[int, int], end: int) -> list[str]:
    """The expression that ends at ``end`` (``w.buttons.byName("0")``), last part first: names, and brackets with what
    stands in them."""
    parts: list[str] = []
    at: int = end
    while at > max(0, end - _REACH):
        if code[at - 1].isspace():
            at -= 1
            continue
        start: int = at
        if code[at - 1] in ")]}":
            start = pairs.get(at - 1, at)
        else:
            while start > 0 and (code[start - 1].isalnum() or code[start - 1] in '_$"'):
                start -= 1
        if start == at:
            break
        parts.append(code[start:at])
        dot: re.Match[str] | None = re.search(r"\??\.\s?$", code[max(0, start - 3) : start])
        if dot is None and parts[-1][0] not in "([":
            break
        at = start - (0 if dot is None else len(dot.group(0)))
    return parts


def _js_negated(clause: str) -> bool:
    return _JS_NOT.search(_JS_NOT_NOT.sub("", clause)) is not None


def _js_denied(piece: str) -> str:
    """The denial of one comparison. A denied denial is none: ``!(n !== "Pay")`` is ``n === "Pay"``."""
    if piece.startswith("!"):
        return _unwrapped(piece[1:])
    compared: re.Match[str] | None = _only_outside(_JS_EQUALS, piece)
    if compared is None:
        return f"!({piece})"
    return f"{piece[: compared.start()]}{_JS_TURNED[compared.group(0)[:1]]}{piece[compared.end() :]}"


_JS_DENIES: _Denies = _Denies(opens=re.compile(r"(?<!!)! ?\("), joins={"&&": "||", "||": "&&"}, one=_js_denied)


def _js_operand_end(code: str, pairs: dict[int, int], at: int) -> int:
    """Where the operand that begins at ``at`` ends: names, dots, and brackets with what stands in them."""
    while at < len(code):
        if code[at] in "([{":
            at = pairs.get(at, len(code)) + 1
        elif _JS_OPERAND.match(code, at) is not None:
            at += 1
        else:
            break
    return min(at, len(code))


def _js_wholes(code: str) -> list[tuple[int, int]]:
    """The stretches of ``code`` that are one thing said of a control, in order: what a ``!`` denies
    (``!String(b.name() || "").includes("Pay")``), and a bracket that something is asked of
    (``(b.name() || "").includes("Pay")``) unless a function stands in it."""
    pairs: dict[int, int] = _pairs(code)
    denied: list[tuple[int, int]] = [
        (found.start(), _js_operand_end(code, pairs, found.end())) for found in _JS_DENIES_ALL.finditer(code)
    ]
    asked: list[tuple[int, int]] = [
        (first, last)
        for first, last in pairs.items()
        if first < last <= first + _REACH
        and code.startswith((".", "?.", "["), last + 1)
        and not _js_acts(code[first:last])
    ]
    return sorted((first, last) for first, last in (*denied, *asked) if last - first <= _REACH)


def _js_acts(code: str) -> bool:
    """Whether a function is written in ``code``: it has clauses of its own."""
    return "{" in code or "=>" in code


def _js_pieces(code: str) -> list[str]:
    """``code`` cut at its ``&&`` and ``||``, but not at one inside a whole: what stands beside it there is said of the
    same control."""
    pieces: list[str] = []
    wholes: list[tuple[int, int]] = _js_wholes(code)
    at: int = 0
    for join in _JS_JOINS.finditer(code):
        if not _within(wholes, join.start()):
            pieces.append(code[at : join.start()])
            at = join.end()
    return [*pieces, code[at:]]


def _js_without_skips(part: str) -> str:
    """The callback ``part`` without the names it goes past (``if (b.name() === "Pay") return false``). A name it goes
    past everything else for (``if (b.name() !== "Pay") return false``) is the one it asks for, so it stays."""
    pairs: dict[int, int] = _pairs(part)
    told: list[str] = []
    at: int = 0
    for found in _JS_IF.finditer(part):
        opened: int = found.end() - 1
        closed: int = pairs.get(opened, opened)
        skip: re.Match[str] | None = _JS_SKIPS.match(part, closed + 1)
        if found.start() < at or skip is None:
            continue
        asked: list[str] = [clause for clause in _js_pieces(part[opened + 1 : closed]) if _js_negated(clause)]
        told += [part[at : found.start()], " ".join(asked), " "]
        at = skip.end()
    return "".join((*told, part[at:]))


def _js_without_logs(part: str) -> str:
    """``part`` without what it writes to its log, wherever in a callback that stands (item 3986)."""
    if "console" not in part and "NSLog" not in part:
        return part
    pairs: dict[int, int] = _pairs(part)
    told: list[str] = []
    at: int = 0
    for found in _JS_LOG_CALL.finditer(part):
        if found.start() >= at:
            told += [part[at : found.start()], " "]
            at = pairs.get(found.end() - 1, found.end()) + 1
    return "".join((*told, part[at:]))


def _js_asked(part: str) -> str:
    """What the brackets ``part`` ask for, without the names a callback leaves out (``b => b.name() !== "Pay"``)."""
    part = _js_without_logs(part)
    if "=>" not in part and "function" not in part:
        while (left_out := _JS_LEFT_OUT.search(part)) is not None:
            opened: int = left_out.end()
            part = part[: left_out.start()] + part[opened + _top_level(part[opened:], ("]",)) + 1 :]
        return part
    if _JS_STATEMENTS.search(part) is not None:
        return _js_without_skips(part)
    return " ".join(clause for clause in _js_pieces(part) if not _js_negated(clause))


def _js_control(parts: list[str]) -> _Control:
    """The control a chain ends in, named by the part back to the collection it is picked from (``.buttons``), or
    the whole chain when it is picked from none."""
    named: list[str] = []
    for index, part in enumerate(parts):
        first: bool = index == len(parts) - 1
        if part == "actions":
            named = []
        elif not first and re.fullmatch(r"[A-Za-z]\w*s", part) is not None:
            break
        elif first or part[0] in '(["':
            named.append(_js_asked(part) if part[0] == "(" else part)
    own: list[str] = parts[parts.index("actions") + 1 :] if "actions" in parts else parts
    written: str = "".join(part if part[0] in "([" else f".{part}" for part in reversed(own)).lstrip(".")
    return _Control(" ".join(named), "" if '"' in written else "".join(written.split()))


def _js_statement_end(code: str, start: int) -> int:
    """Where the statement or the value that begins at ``start`` ends, or the bracket it stands in closes."""
    depth: int = 0
    for at in range(start, min(len(code), start + _REACH)):
        char: str = code[at]
        depth += (char in "([{") - (char in ")]}")
        if depth < 0 or (depth == 0 and (char in ",;" or (char == "\n" and code[at + 1 : at + 2] != "."))):
            return at
    return min(len(code), start + _REACH)


def _js_named(value: str) -> _Control:
    """The part of a value that names a control, or all of one that is no chain (a list, a choice of two)."""
    parts: list[str] = _js_chain(value, _pairs(value), len(value))
    chain: bool = (
        len(parts) > 1
        and parts[-1][0] not in '(["'
        and value.startswith(parts[-1])
        and _JS_CHOICE.search(value) is None
    )
    return _js_control(parts) if chain else _Control(value, value if _WORD.fullmatch(value) else "")


def _js_part_end(code: str, pairs: dict[int, int], start: int) -> int:
    """The end of the part of an ``if`` that begins at ``start``: a block or one statement."""
    opens: re.Match[str] | None = re.compile(r"\s*\{").match(code, start)
    if opens is not None:
        return pairs.get(opens.end() - 1, len(code))
    return _js_statement_end(code, start + (code[start : start + 1] == "\n"))


def _js_ifs(read: _Read, code: str, pairs: dict[int, int], turns: list[tuple[int, int]]) -> None:
    """The comparisons in the conditions of ``if``, each with the part it decides about, or, for a name it is not, the
    ``else`` and what comes after a part that leaves."""
    for found in _JS_IF.finditer(code):
        opened: int = found.end() - 1
        closed: int = pairs.get(opened, opened)
        end: int = _js_part_end(code, pairs, closed + 1)
        leaves: bool = _JS_LEAVES.search(code, closed, end) is not None
        other: re.Match[str] | None = re.compile(r"[\s;}]*else\b").match(code, end)
        until: int = _js_until(turns, found.start())
        for clause in _js_pieces(code[opened + 1 : closed][:_REACH]):
            if not _js_negated(clause):
                ranges = ((closed, end), *(((until, len(code)),) if leaves else ()))
            else:
                ranges = ((other.end(), _js_part_end(code, pairs, other.end())),) if other is not None else ()
                ranges = (*ranges, *(((end, until),) if leaves else ()))
            read.compared.append(_Compared(clause, ranges))


def _js_clause_decides(code: str, joined: str, negated: bool, start: int) -> tuple[int, int]:
    """The rest of the statement that runs when the name is the one the clause before ``joined`` compares it with; it
    begins at ``start``. The stretch is empty when that rest runs for the other names."""
    end: int = _js_statement_end(code, start)
    if joined == "?":
        colon: int = start + _top_level(code[start:end], (":",))
        return (colon, end) if negated else (start, colon)
    following: re.Match[str] | None = _JS_CLAUSE_ENDS.search(code, start, end)
    # In ``(n === "Pay" || n === "Buy") && b.click()`` the next clause is still a part of the condition.
    another: bool = _JS_COMPARES.search(code, start, end if following is None else following.start()) is not None
    if another:
        for _ in range(_MOST_BRACKETS):
            if code[end : end + 1] == ")":
                end = _js_statement_end(code, end + 1)
    runs: bool = not negated if joined == "&&" else negated or another
    return (start, end if runs else start)


def _js_clauses(read: _Read, code: str) -> None:
    """The comparisons before ``&&``, ``||`` and ``?``, each with what it decides about."""
    wholes: list[tuple[int, int]] = [whole for whole in _js_wholes(code) if not _js_acts(code[slice(*whole)])]
    start: int = 0
    for end in _JS_CLAUSE_ENDS.finditer(code):
        if _within(wholes, end.start()):
            continue
        clause: str = code[start : end.start()][-_REACH:]
        if end.group(0) in {"&&", "||", "?"} and _JS_COMPARES.search(clause) is not None:
            decides: tuple[int, int] = _js_clause_decides(code, end.group(0), _js_negated(clause), end.end())
            read.compared.append(_Compared(clause, (decides,)))
        start = end.end()


def _js_given(read: _Read, code: str, pairs: dict[int, int], turns: list[tuple[int, int]]) -> None:
    for found in _JS_GIVES.finditer(code):
        at: int = found.start()
        value: str = code[found.end() : _js_statement_end(code, found.end())].strip()
        before: str = re.split(r"[;{}\n]", code[max(0, at - 200) : at])[-1]
        branch: bool = re.search(r"\b(?:if|else)\b|&&|\|\||\?", before) is not None
        read.given[found.group(1)].append(
            _Given(at, at + 1 if branch else _js_until(turns, at), _js_named(value), value)
        )
    for callback in _JS_CALLBACK.finditer(code):
        picked: _Control = _js_control(_js_chain(code, pairs, callback.start()))
        closes: int = pairs.get(callback.start(1), len(code))
        for parameter in _WORD.findall(callback.group(2) or callback.group(3) or ""):
            read.given[parameter].append(_Given(callback.start(), closes, picked, picked.written))
    for values in read.given.values():
        values.sort(key=lambda given: given.at)


def _read_javascript(script: str) -> _Read:
    written, texts = _lexed(script, _JS_LEXED)
    code: str = _each_denied(_JS_GOES_ON.sub(" ", written), _JS_DENIES)
    # A pattern is also written as a string, ``new RegExp("^Buy$")``.
    strings: tuple[str, ...] = tuple(_pattern_words(text) if text.startswith("^") else text for text in texts)
    read: _Read = _Read(strings=strings)
    pairs: dict[int, int] = _pairs(code)
    turns: list[tuple[int, int]] = _js_block_ends(code, pairs)
    _js_given(read, code, pairs, turns)
    _js_ifs(read, code, pairs, turns)
    _js_clauses(read, code)
    parameters: dict[str, list[str]] = {}
    for made in _JS_FUNCTION.finditer(code):
        named: str = made.group(1) or made.group(3)
        parameters[named] = _WORD.findall(made.group(2) or made.group(4) or made.group(5) or "")
    for call in _JS_CALL.finditer(code):
        for parameter in parameters.get(call.group(1), []):
            handing: str = code[call.end() : pairs.get(call.end() - 1, call.end())][:_REACH]
            read.handed[parameter].append((call.start(), _Control(handing, "")))
    for press in _JS_PRESS.finditer(code):
        if press.group(1) is None or strings[int(press.group(1))] in {"click", "perform"}:
            read.presses.append((press.start(), _js_control(_js_chain(code, pairs, press.start()))))
            handed: str = code[press.end() : _js_statement_end(code, press.end())]
            read.presses.append((press.start(), _js_named(handed)))  # System Events' own ``se.click(button)``
    return read


def presses_to_pay(script: str, language: PressLanguage) -> bool:
    """Whether ``script`` presses a control whose written name pays. One pressed by its place (``button 1``, ``click at
    {x, y}``), by a key, or by a name put together as the script runs has no name to read, so it is none."""
    read: _Read = _read_javascript(script) if language == "JavaScript" else _read_applescript(script)
    names: Iterable[str] = _names(read) if len({at for at, _ in read.presses}) <= _MOST_PRESSES else read.strings
    return any(label_asks_to_pay(name) for name in names)


# --- JavaScript put into a browser's page (item 4051). The verb is read in the lexed code above, where a string is
# its place in ``strings`` and a comment is gone, so a note about the verb is none of it and a verb split by a
# continuation or a comment is one. AppleScript does not tell capitals from small letters; JavaScript does.

# Safari's ``do JavaScript … in document 1``, Chrome's ``execute active tab of window 1 javascript "…"`` (the tab
# stands between the verb and its parameter, in either order, on the one line the statement is, also in brackets or
# held in a variable), and either verb by its raw Apple event, which says the same in code. After Chrome's parameter
# stands its script, a text or what holds one: the two words as variables or a record's keys are not the verb.
_AS_DO_JAVASCRIPT: re.Pattern[str] = re.compile(r"\bdo javascript\b")
_AS_INTO_A_PAGE: re.Pattern[str] = re.compile(
    r"\bexecute (?!:)[^\n:;]{0,200}?\bjavascript ?(?=\"\d+\"|\("
    r"|(?!(?:to|is|then|and|or|not|as|of|in|contains|equals?)\b)[a-z_])"
    r"|(?:«|<<) ?event (?:sfridojs|crsuexja)\b"
)
# A handler the script defines under the verb's words is its own: its first and last lines are not the verb.
_AS_OWN_HANDLER: re.Pattern[str] = re.compile(
    r"^(?:on|to|end) (?:do javascript|execute javascript)\b[^\n]*", re.MULTILINE
)
# Photoshop and Illustrator know ``do javascript`` too, and theirs runs in a document of their own, not in a page.
_AS_APPLICATION: re.Pattern[str] = re.compile(r'\bapp(?:lication)? (?:id )?"(\d+)"')
_ADOBE: tuple[str, ...] = ("adobe", "com.adobe.")

# Safari's ``doc.doJavaScript("…")``, also taken as a value to call later, and Chrome's ``execute`` given a
# ``javascript``, as the key of an object written in the call or held in a variable it names. A name in brackets
# is the name its strings make: ``doc["do" + "JavaScript"]``. A ``doJavaScript`` the script defines itself, called bare,
# is its own.
_JS_MEMBER: re.Pattern[str] = re.compile(r'(?<=[\w$)\]])(?: ?\?\.)? ?\[ ?"\d+"(?: ?\+ ?"\d+")* ?\]')
_JS_KEY: re.Pattern[str] = re.compile(r'(?<=[{,])\s*(?:"\d+"|\[ ?"\d+"(?: ?\+ ?"\d+")* ?\])(?= ?:)')
_JS_DO_JAVASCRIPT: re.Pattern[str] = re.compile(r"\. ?doJavaScript\b")
_JS_DO_JAVASCRIPT_BARE: re.Pattern[str] = re.compile(r"(?<![\w$.])doJavaScript ?\(")
_JS_DO_JAVASCRIPT_OWN: re.Pattern[str] = re.compile(
    r"\b(?:function|const|let|var) doJavaScript\b|(?<![\w$.])doJavaScript ?="
    r"|\{[^}]{0,400}\bdoJavaScript\b[^}]{0,400}\} ?="
    r"|\bfunction \w+ ?\([^)]{0,400}\bdoJavaScript\b"
    r"|\([^)]{0,400}\bdoJavaScript\b[^)]{0,400}\) ?=>|(?<![\w$.])doJavaScript ?=>"
)
_JS_EXECUTE: re.Pattern[str] = re.compile(r"\. ?execute ?(?:\?\. ?)?\(")
_JS_PARENTHESIS: re.Pattern[str] = re.compile(r"[()]")
_JS_GIVEN_JAVASCRIPT: re.Pattern[str] = re.compile(r"[{,]\s*javascript\s*[:,}]")
_JS_HOLDS_JAVASCRIPT: re.Pattern[str] = re.compile(
    r"([\w$]+) ?= ?\{[^}]{0,400}?(?<=[{,\s])javascript\s*[:,}]|([\w$]+) ?\. ?javascript ?=(?!=)"
)
# Text given to be run as a script: one text and no more, or the name of a variable.
_RUNS_TEXT: re.Pattern[str] = re.compile(r"(?:\b(?:run|load) script\b|\. ?runScript\b) ?\(? ?")
_ONE_TEXT: re.Pattern[str] = re.compile(r'"(\d+)" ?\)?(?= ?(?:$|[\n;)]|in\b))')
_ONE_NAME: re.Pattern[str] = re.compile(r"([\w$]+) ?\)?(?= ?(?:$|[\n;)]|in\b))")

# Strings a script joins into one text (``"do Java" & "Script …"``, ``"tell …" & return & "do …"``).
_AS_JOINED: re.Pattern[str] = re.compile(r'"\d+"(?: ?& ?(?:"\d+"|return\b|linefeed\b))+')
_JS_JOINED: re.Pattern[str] = re.compile(r'"\d+"(?: ?\+ ?"\d+")+')
_JOINED_PART: re.Pattern[str] = re.compile(r'"(\d+)"|return|linefeed')
_ESCAPED: re.Pattern[str] = re.compile(r"\\(.)", re.DOTALL)
_ESCAPES: dict[str, str] = {"n": "\n", "r": "\n", "t": "\t"}
_LANGUAGES: tuple[PressLanguage, ...] = ("AppleScript", "JavaScript")
# How deep text run as a script is read into: a script that runs a script that runs one is already past honest use.
_MOST_RUN_DEPTH: int = 2
# The letters some of which stand in every text that holds either verb or runs a text in its turn.
_MAY_HOLD_A_VERB: re.Pattern[str] = re.compile(r"script|sfridojs|crsuexja", re.IGNORECASE)
# How many such runs of one script are each followed to its own text; past it every text of the script is read.
_MOST_RUNS: int = 50


def _applescript_code(script: str) -> tuple[str, tuple[str, ...]]:
    text: str = re.sub(r"¬[ \t]*\n?", " ", _as_without_comments(script.replace("\r\n", "\n").replace("\r", "\n")))
    code, strings = _lexed(text, _AS_LEXED)
    return code.lower(), strings


def _javascript_code(script: str) -> tuple[str, tuple[str, ...]]:
    code, strings = _lexed(script, _JS_LEXED)
    return _JS_GOES_ON.sub(" ", code), strings


def _texts(code: str, strings: tuple[str, ...], joined: re.Pattern[str]) -> list[tuple[int, str]]:
    """The texts a script holds, each with where it stands: what it joins from strings, and each string alone."""
    found: list[tuple[int, str]] = [
        (
            run.start(),
            "".join(
                strings[int(part.group(1))] if part.group(1) is not None else "\n"
                for part in _JOINED_PART.finditer(run.group(0))
            ),
        )
        for run in joined.finditer(code)
    ]
    found.extend((one.start(), strings[int(one.group(1))]) for one in _STRING.finditer(code))
    return found


def _run_texts(code: str, strings: tuple[str, ...]) -> set[str]:
    """The texts the script runs as a script of their own: the one written whole after ``run script``, or those a
    variable it names was given whole before it. Where a text is put together from parts, every text of the script is
    read, each alone and all in a row, as which part comes from where is not followed."""
    ran: set[str] = set()
    runs: list[re.Match[str]] = list(_RUNS_TEXT.finditer(code))
    if len(runs) > _MOST_RUNS:
        runs = []
        ran.update((*strings, "".join(strings)))
    for run in runs:
        whole: re.Match[str] | None = _ONE_TEXT.match(code, run.end())
        if whole is not None:
            ran.add(strings[int(whole.group(1))])
            continue
        name: re.Match[str] | None = _ONE_NAME.match(code, run.end())
        given: list[str] | None = None if name is None else _given_whole(code[: run.start()], name.group(1), strings)
        ran.update(given or (*strings, "".join(strings)))
    return {
        _ESCAPED.sub(lambda one: _ESCAPES.get(one.group(1), one.group(1)), text)
        for text in ran
        if _MAY_HOLD_A_VERB.search(text) is not None
    }


def _given_whole(code: str, name: str, strings: tuple[str, ...]) -> list[str] | None:
    """The texts the variable ``name`` is given in ``code``, or None when one of them is no text written whole."""
    word: str = re.escape(name)
    gives: re.Pattern[str] = re.compile(rf"\bset {word} to ?|(?<![\w$.]){word} ?\+?= ?|\bcopy ([^\n]*?) to {word}\b")
    texts: list[str] = []
    for one in gives.finditer(code):
        whole: re.Match[str] | None = _ONE_TEXT.match(code, one.end()) if one.group(1) is None else None
        if whole is None or "+=" in one.group(0):
            return None
        texts.append(strings[int(whole.group(1))])
    return texts


def _arguments(code: str, start: int) -> str:
    """What a call whose parenthesis opens right before ``start`` is given, over its lines, to the one that ends it."""
    depth: int = 1
    for one in _JS_PARENTHESIS.finditer(code, start, start + 1000):
        depth += 1 if one.group(0) == "(" else -1
        if depth == 0:
            return code[start : one.start()]
    return code[start : start + 1000]


def _into_a_page(script: str, language: PressLanguage, depth: int) -> bool:
    code, strings = _javascript_code(script) if language == "JavaScript" else _applescript_code(script)
    if _javascript_verb(code, strings) if language == "JavaScript" else _applescript_verb(code, strings):
        return True
    if depth >= _MOST_RUN_DEPTH or _RUNS_TEXT.search(code) is None:
        return False
    return any(_into_a_page(text, one, depth + 1) for text in _run_texts(code, strings) for one in _LANGUAGES)


def _applescript_verb(code: str, strings: tuple[str, ...]) -> bool:
    code = _AS_OWN_HANDLER.sub("", code)
    if _AS_INTO_A_PAGE.search(code) is not None:
        return True
    names: list[str] = [strings[int(one.group(1))].lower() for one in _AS_APPLICATION.finditer(code)]
    adobes_alone: bool = bool(names) and all(name.startswith(_ADOBE) for name in names)
    return _AS_DO_JAVASCRIPT.search(code) is not None and not adobes_alone


def _javascript_verb(code: str, strings: tuple[str, ...]) -> bool:
    def name(one: re.Match[str]) -> str:
        return "".join(strings[int(part)] for part in _STRING.findall(one.group(0)))

    # A member or a key named by strings, whole or joined, stands under its name.
    code = _JS_KEY.sub(name, _JS_MEMBER.sub(lambda one: f".{name(one)} ", code))
    if _JS_DO_JAVASCRIPT.search(code) is not None:
        return True
    if _JS_DO_JAVASCRIPT_BARE.search(code) is not None and _JS_DO_JAVASCRIPT_OWN.search(code) is None:
        return True
    holders: set[str] = {one.group(1) or one.group(2) for one in _JS_HOLDS_JAVASCRIPT.finditer(code)}
    given: list[str] = [_arguments(code, call.end()) for call in _JS_EXECUTE.finditer(code)]
    return any(
        _JS_GIVEN_JAVASCRIPT.search(one) is not None or not holders.isdisjoint(re.findall(r"[\w$]+", one))
        for one in given
    )


def puts_javascript_into_a_page(script: str, language: PressLanguage) -> bool:
    """Whether ``script`` puts JavaScript into a browser's page by Apple events (item 4051): Safari's
    ``do JavaScript`` and Chrome's ``execute … javascript`` in AppleScript, ``doJavaScript`` and ``execute`` given a
    ``javascript`` in JavaScript, each by its verb and not by the application's name, so a browser Dot has never heard
    of is read the same. A verb the script builds from its strings, names by its raw Apple event, or holds in text it
    runs as a script counts as the verb it makes. Reading a page's name, its address or its tabs, and opening
    one, are none of it."""
    return _into_a_page(script, language, 0)


# ``$(cat <<'EOF' … EOF)``: a here-document given as a value; what a shell line gives a variable, in quotes, bare or as
# such a here-document; and a variable a script the shell puts together names.
_SHELL_DOCUMENT: re.Pattern[str] = re.compile(
    r"\"?\$\(\s*cat\s*<<-?[ \t]*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n[ \t]*\2\s*\)\"?", re.DOTALL
)
_SHELL_READS: re.Pattern[str] = re.compile(
    r"\bread\b[^\n;|&]*?(\w+)[ \t]*<<-?[ \t]*(['\"]?)(\w+)\2[^\n]*\n(.*?)\n[ \t]*\3\b", re.DOTALL
)
_SHELL_GIVES: re.Pattern[str] = re.compile(r"(?:^|[\s;&|(])([A-Za-z_]\w*)(\+?)=")
# One part of a value; parts beside each other are one (``S='tell '"$APP"``).
_SHELL_PART: re.Pattern[str] = re.compile(
    r"\x00(\d+)\x00|\$'((?:[^'\\]|\\.)*)'|'([^']*)'|\"((?:[^\"\\]|\\.)*)\"|([^\s;&|'\"\x00]+)", re.DOTALL
)
_SHELL_NAMES: re.Pattern[str] = re.compile(r"\$(?:(\w+)|\{(\w+)\})")
_SHELL_ESCAPED: re.Pattern[str] = re.compile(r"\\([\"\\$`])")
# How many values of a variable given again and again are each put into a script.
_MOST_VALUES: int = 8


def _shell_value(line: str, at: int, documents: Sequence[str], ansi_c: Callable[[str], str]) -> str:
    """The value written at ``at`` in a shell line, its parts joined; ``documents`` are the here-documents set aside."""
    parts: list[str] = []
    while (part := _SHELL_PART.match(line, at)) is not None:
        document, escaped, single, double, bare = part.groups()
        if document is not None:
            parts.append(documents[int(document)])
        elif escaped is not None:
            parts.append(ansi_c(escaped))
        else:
            parts.append(single or bare or _SHELL_ESCAPED.sub(r"\1", double or ""))
        at = part.end()
    return "".join(parts)


def _shell_values(line: str, substituted: str, ansi_c: Callable[[str], str]) -> dict[str, list[str]]:
    """What a shell line shows for each variable it gives a value, every value in its order; the here-documents of its
    substituted commands under ``substituted``."""
    documents: list[str] = []

    def aside(found: re.Match[str]) -> str:
        documents.append(found.group(3))
        return f"\x00{len(documents) - 1}\x00"

    values: dict[str, list[str]] = {}
    shown: str = _SHELL_DOCUMENT.sub(aside, line)
    for given in _SHELL_GIVES.finditer(shown):
        held: list[str] = values.setdefault(given.group(1), [])
        value: str = _shell_value(shown, given.end(), documents, ansi_c)
        if given.group(2) and held:
            held[-1] += value
        else:
            held.append(value)
    values[substituted] = documents
    for read in _SHELL_READS.finditer(line):
        values.setdefault(read.group(1), []).append(read.group(4))
    return values


def filled_scripts(line: str, script: str, substituted: str, ansi_c: Callable[[str], str]) -> set[str]:
    """``script``, which a shell line puts together, with what the line shows for its variables and here-documents put
    in (``S='…'; osascript -e "$S"``, item 4051): once for each value where a variable is given several. A command
    substituted into the script stands in it as the variable ``substituted``; ``ansi_c`` reads a ``$'…'``."""
    values: dict[str, list[str]] = _shell_values(line, substituted, ansi_c)

    def given(found: re.Match[str]) -> list[str]:
        return values.get(found.group(1) or found.group(2)) or [""]

    def filled(at: int) -> str:
        return _SHELL_NAMES.sub(lambda found: given(found)[min(at, len(given(found)) - 1)], script)

    most: int = max((len(given(found)) for found in _SHELL_NAMES.finditer(script)), default=1)
    return {filled(at) for at in range(min(most, _MOST_VALUES))}


# What gives an address to a page of a browser, before the address in its statement (item 4051). In a ``tell`` of a
# tab, ``set URL to`` gives it one; elsewhere ``url`` is a variable. A bookmark holds an address and runs none.
_GIVES_AN_ADDRESS: re.Pattern[str] = re.compile(
    r"\bopen ?location\b"
    r"|\bset (?:the )?url of (?![^\n]{0,400}\bbookmark)[^\n]{0,400}\bto\b"
    r"|\bset location of (?:[^\n]{0,400} )?(?:window|document|tab)\b[^\n]{0,400}\bto\b"
    r"|\bmake new (?:tab|document|window)\b[^\n]{0,400}\burl ?:"
    r"|\b(?:tab|document|window) ?\( ?\{[^}]{0,400}\burl ?:"
    r"|(?<![\w$])(?!\w*bookmark)[\w$]+(?: ?\(\)| ?\[[^\]\n]{0,80}\])*\. ?url ?=(?!=)",
    re.IGNORECASE,
)
_SETS_ITS_ADDRESS: re.Pattern[str] = re.compile(r"\bset (?:the )?url to\b")
_TELLS_A_PAGE: re.Pattern[str] = re.compile(r"\btell [^\n]{0,400}?\b(?:tab|document|window)\b")
_HOLDS: re.Pattern[str] = re.compile(r"(?:\bset (\w+) to|([\w$]+) ?=) ?\(? ?$")


def _javascript_address(text: str) -> bool:
    """Whether ``text`` is a ``javascript:`` address: the scheme at its start, as a browser reads an address it is
    given, with the blanks and tabs it takes out of one gone."""
    return re.sub(r"[\t\r\n]", "", text).strip().lower().startswith("javascript:")


def gives_a_javascript_address(script: str, language: PressLanguage) -> bool:
    """Whether ``script`` gives a ``javascript:`` address to a page (item 4051): the address, written or joined from
    strings, stands in the statement that sets where a tab goes (``set URL of … to``, ``open location``, a new tab's
    ``URL:``, ``tab.url =``), or in a variable such a statement names, so it runs in the page as surely as the verb
    does. An address the script only holds, in a note that explains such a link, is none of it."""
    code, strings = _javascript_code(script) if language == "JavaScript" else _applescript_code(script)
    ways: list[re.Pattern[str]] = [_GIVES_AN_ADDRESS]
    if _TELLS_A_PAGE.search(code) is not None:
        ways.append(_SETS_ITS_ADDRESS)
    # The variables a statement that gives an address names after it does.
    named: set[str] = {
        word
        for statement in re.split(r"[\n;]", code)
        for way in ways
        if (gives := way.search(statement)) is not None
        for word in re.findall(r"[\w$]+", statement[gives.end() :])
    }
    for at, text in _texts(code, strings, _JS_JOINED if language == "JavaScript" else _AS_JOINED):
        if not _javascript_address(text):
            continue
        before: str = code[max(code.rfind("\n", 0, at) + 1, code.rfind(";", 0, at) + 1, at - 600) : at]
        holds: re.Match[str] | None = _HOLDS.search(before)
        if any(way.search(before) is not None for way in ways) or (
            holds is not None and (holds.group(1) or holds.group(2)) in named
        ):
            return True
    return False
