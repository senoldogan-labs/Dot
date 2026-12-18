"""Whether a script run in a page only reads it (item 2275).

A script's text is read as its tokens: names, punctuation, and its strings, templates, comments and regular
expressions, whose contents are not code. It reads only when everything it does is on a list of reading things; what
is not on the list, and what cannot be read as tokens, is held to act. The lists name what reads; nothing here names
what acts, so a way of acting nobody thought of is an act.

A script reads when all of these hold:

- every call is of a function the script writes itself, of a parameter, or by a name on the reading lists: a global
  such as ``fetch`` or ``String``, a method such as ``querySelectorAll``, ``map``, ``getAttribute`` or ``text``;
- a method that changes what it is called on (``push``, ``add``, ``set``, ``pop``, ``sort``) is called on a thing the
  script made itself (``const out = []``, ``new Set()``) or on a list just made (``[...nodes].sort()``,
  ``text.split("/").pop()``);
- ``replace`` takes two arguments, as a text's does (a location's takes one and leaves the page);
- nothing is called through a computed or returned callee (``el[name]()``, ``(0, f)()``, a tagged template) but a
  function written in place and called at once;
- it assigns only to its own variables, and to the members of the things it made itself; what a ``for`` loop writes
  each time round (``for (x of list)``) is such an assignment;
- a ``fetch`` takes one argument, or an object written in place with no ``method`` but GET or HEAD and no ``body``;
- a timer is given a function the script writes or a parameter, never text or another name;
- ``new`` makes only the values on the reading list, and there is no ``delete``, ``import`` or ``with``.

Not read, the limits of reading a text: a reading name the page gave another meaning (its own ``get`` that writes), a
GET the server acts on, and an alias a script takes pains to hide (a page's function called as the parameter of the
script's own, a page's list kept in a thing the script made and changed there).

Pure."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Token:
    """A token of a script: a name, a text (its words kept only when they are one plain word), a number, a regular
    expression or a piece of punctuation."""

    kind: Literal["id", "str", "num", "re", "p"]
    text: str


class Unreadable(Exception):
    """The script cannot be read as tokens, so nothing is said of what it does."""


_PUNCTUATORS: tuple[str, ...] = (
    ">>>=", "...", "===", "!==", "**=", "<<=", ">>=", ">>>", "&&=", "||=", "??=",
    "=>", "==", "!=", "<=", ">=", "&&", "||", "??", "?.", "++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=",
    "<<", ">>", "**",
    "{", "}", "(", ")", "[", "]", ";", ",", "<", ">", "+", "-", "*", "/", "%", "&", "|", "^", "!", "~", "?", ":", "=",
    ".", "@", "#",
)  # fmt: skip
_ID_START = re.compile(r"[A-Za-z_$ -￿]")
_ID = re.compile(r"[A-Za-z_$ -￿][\w$ -￿]*")
_NUM = re.compile(r"0[xXbBoO][\da-fA-F_]+n?|\d[\d_]*(?:\.[\d_]*)?(?:[eE][-+]?\d+)?n?|\.\d[\d_]*(?:[eE][-+]?\d+)?")
_WORD = re.compile(r"[A-Za-z_$][\w$]*")
# The words a regular expression may follow where a name would be followed by a division.
_BEFORE_REGEX: frozenset[str] = frozenset(
    {
        "return",
        "typeof",
        "of",
        "in",
        "case",
        "void",
        "await",
        "yield",
        "else",
        "do",
        "instanceof",
        "new",
        "delete",
        "throw",
    }
)
_QUOTES: str = "'\"`"


def _string_end(script: str, start: int) -> int:
    quote: str = script[start]
    at: int = start + 1
    while at < len(script):
        char: str = script[at]
        if char == "\\":
            at += 2
            continue
        if char == quote:
            return at
        if char == "\n":
            break
        at += 1
    raise Unreadable("a string does not end")


def _regex_end(script: str, start: int) -> int:
    at: int = start + 1
    in_class: bool = False
    while at < len(script):
        char: str = script[at]
        if char == "\\":
            at += 2
            continue
        if char == "\n":
            break
        if char == "[":
            in_class = True
        elif char == "]":
            in_class = False
        elif char == "/" and not in_class:
            at += 1
            while at < len(script) and script[at].isalpha():
                at += 1
            return at
        at += 1
    raise Unreadable("a regular expression does not end")


def _divides(tokens: list[Token]) -> bool:
    """Whether a slash after ``tokens`` divides (it follows a value) and does not open a regular expression."""
    if not tokens:
        return False
    last: Token = tokens[-1]
    if last.kind == "p":
        return last.text in (")", "]", "}")
    if last.kind == "id":
        return last.text not in _BEFORE_REGEX
    return True


def _after_space_or_comment(script: str, at: int) -> int:
    """Where the scan stands after one space or comment starting at ``at``, or ``at`` when neither starts there."""
    if script[at].isspace():
        return at + 1
    if script.startswith("//", at):
        line_end: int = script.find("\n", at)
        return len(script) if line_end == -1 else line_end
    if script.startswith("/*", at):
        closed: int = script.find("*/", at + 2)
        if closed == -1:
            raise Unreadable("a comment does not end")
        return closed + 2
    return at


def _string_token(script: str, start: int) -> tuple[Token, int]:
    """The string token opening at ``start`` and the index after its closing quote."""
    end: int = _string_end(script, start)
    text: str = script[start + 1 : end]
    # Only a plain word is kept: the name of a member reached by its text, a key, a method of a request.
    return Token(kind="str", text=text if _WORD.fullmatch(text) else ""), end + 1


def _template_tokens(script: str, start: int, before: Token | None) -> tuple[list[Token], int]:
    """The tokens of the template opening at ``start`` and the index after its closing backtick."""
    if _value_ends(before):
        raise Unreadable("a tagged template calls its tag")
    # A template is a value put together: ( "" + (code) + "" ).
    tokens: list[Token] = [Token(kind="p", text="("), Token(kind="str", text="")]
    at: int = start + 1
    while True:
        if at >= len(script):
            raise Unreadable("a template does not end")
        if script[at] == "\\":
            at += 2
            continue
        if script[at] == "`":
            tokens.append(Token(kind="p", text=")"))
            return tokens, at + 1
        if script.startswith("${", at):
            inner, at = _scan(script, at + 2, True)
            tokens.extend([Token(kind="p", text="+"), Token(kind="p", text="("), *inner])
            tokens.extend([Token(kind="p", text=")"), Token(kind="p", text="+"), Token(kind="str", text="")])
            continue
        at += 1


def _check_division_slash(script: str, at: int) -> None:
    """Refuse a slash after a value when the rest of its line would read as a regular expression holding a quote."""
    line_end: int = script.find("\n", at)
    rest: str = script[at + 1 : len(script) if line_end == -1 else line_end]
    again: int = rest.find("/")
    if again != -1 and any(quote in rest[:again] for quote in _QUOTES):
        raise Unreadable("a slash may open a regular expression that holds a quote")


def _value_token(script: str, at: int, divides: bool) -> tuple[Token, int] | None:
    """A string, regular expression, identifier or number starting at ``at``, with where it ends, or ``None``."""
    char: str = script[at]
    if char in "'\"":
        return _string_token(script, at)
    if char == "/":
        if not divides:
            end: int = _regex_end(script, at)
            return Token(kind="re", text=""), end
        _check_division_slash(script, at)
        return None
    if _ID_START.match(char):
        name: re.Match[str] | None = _ID.match(script, at)
        if name is None:
            raise Unreadable("a name that cannot be read")
        return Token(kind="id", text=name.group(0)), name.end()
    dot_digit: bool = char == "." and at + 1 < len(script) and script[at + 1].isdigit()
    number: re.Match[str] | None = _NUM.match(script, at) if char.isdigit() or dot_digit else None
    if number is not None:
        return Token(kind="num", text=""), number.end()
    return None


def _punctuator_at(script: str, at: int) -> str:
    """The longest punctuator starting at ``at``, or :class:`Unreadable`."""
    punctuator: str | None = next((each for each in _PUNCTUATORS if script.startswith(each, at)), None)
    if punctuator is None:
        raise Unreadable("a character no script has")
    return punctuator


def _template_depth(in_template: bool, punctuator: str, depth: int) -> int:
    """The brace depth inside a template ``${...}`` after ``punctuator`` (``-1`` at its closing brace)."""
    if not in_template or punctuator not in ("{", "}"):
        return depth
    return depth + 1 if punctuator == "{" else depth - 1


def _scan(script: str, start: int, in_template: bool) -> tuple[list[Token], int]:
    """The tokens of ``script`` from ``start``: to its end, or (``in_template``) to the brace that closes a template's
    ``${``; and where the scan stopped."""
    tokens: list[Token] = []
    depth: int = 0
    at: int = start
    while at < len(script):
        after: int = _after_space_or_comment(script, at)
        if after != at:
            at = after
            continue
        if script[at] == "`":
            piece, at = _template_tokens(script, at, tokens[-1] if tokens else None)
            tokens.extend(piece)
            continue
        found: tuple[Token, int] | None = _value_token(script, at, _divides(tokens))
        if found is not None:
            token, at = found
            tokens.append(token)
            continue
        punctuator: str = _punctuator_at(script, at)
        depth = _template_depth(in_template, punctuator, depth)
        if depth < 0:
            return tokens, at + 1
        tokens.append(Token(kind="p", text=punctuator))
        at += len(punctuator)
    if in_template:
        raise Unreadable("a template does not end")
    return tokens, at


def script_tokens(script: str) -> list[Token]:
    """``script`` as its tokens, or :class:`Unreadable`."""
    return _scan(script, 0, False)[0]


# What stands before "(" without calling anything.
_NOT_CALLS: frozenset[str] = frozenset(
    {"if", "for", "while", "switch", "catch", "function", "return", "typeof", "await", "async", "of", "in", "else",
     "throw", "yield", "void", "case", "do"}
)  # fmt: skip
# Globals a script calls to read or to compute, and the constructors of values it holds itself.
READ_GLOBALS: frozenset[str] = frozenset(
    {"String", "Number", "Boolean", "parseInt", "parseFloat", "isNaN", "isFinite", "encodeURIComponent",
     "decodeURIComponent", "encodeURI", "decodeURI", "atob", "btoa", "Array", "Object", "Symbol", "BigInt", "Date",
     "RegExp", "Error", "TypeError", "URL", "URLSearchParams", "Set", "Map", "WeakMap", "WeakSet", "Promise",
     "DOMParser", "TextDecoder", "TextEncoder", "Intl", "fetch", "setTimeout", "clearTimeout", "requestAnimationFrame",
     "getComputedStyle", "getSelection", "scrollBy", "scrollTo", "scroll", "structuredClone"}
)  # fmt: skip
# Methods that read what they are called on, or compute from it.
READ_METHODS: frozenset[str] = frozenset(
    {"querySelector", "querySelectorAll", "getElementById", "getElementsByClassName", "getElementsByTagName",
     "getElementsByName", "closest", "matches", "contains", "getAttribute", "getAttributeNames", "hasAttribute",
     "hasAttributes", "getBoundingClientRect", "getClientRects", "getComputedStyle", "getPropertyValue",
     "elementFromPoint", "elementsFromPoint", "getRootNode", "cloneNode", "item", "namedItem", "evaluate",
     "snapshotItem", "iterateNext", "getSelection", "toString", "valueOf", "getItem", "key", "checkVisibility", "map",
     "filter", "forEach", "reduce", "reduceRight", "find", "findIndex", "findLast", "findLastIndex", "some", "every",
     "flat", "flatMap", "slice", "concat", "join", "includes", "indexOf", "lastIndexOf", "at", "entries", "keys",
     "values", "from", "of", "isArray", "toSorted", "toReversed", "trim", "trimStart", "trimEnd",
     "split", "replace", "replaceAll", "match", "matchAll", "test", "exec", "search", "startsWith", "endsWith",
     "toLowerCase", "toUpperCase", "toLocaleLowerCase", "toLocaleUpperCase", "padStart", "padEnd", "repeat",
     "substring", "substr", "charAt", "charCodeAt", "codePointAt", "normalize", "localeCompare", "toFixed",
     "toPrecision", "toLocaleString", "toLocaleDateString", "toLocaleTimeString", "toISOString", "toJSON", "format",
     "formatToParts", "NumberFormat", "DateTimeFormat", "parse", "stringify", "max", "min", "round", "floor", "ceil",
     "abs", "random", "pow", "sqrt", "trunc", "sign", "log", "fromEntries", "hasOwn", "hasOwnProperty",
     "getOwnPropertyNames", "getPrototypeOf", "all", "allSettled", "race", "any", "resolve", "reject", "then", "catch",
     "finally", "now", "getTime", "getFullYear", "getMonth", "getDate", "getDay", "getHours", "getMinutes",
     "getSeconds", "getTimezoneOffset", "text", "json", "blob", "arrayBuffer", "clone", "get", "has", "getAll",
     "parseFromString", "scrollBy", "scrollTo", "scrollIntoView", "scroll"}
)  # fmt: skip
# Methods that change what they are called on: reading only on a thing the script made itself.
OWN_METHODS: frozenset[str] = frozenset(
    {"push", "pop", "shift", "unshift", "splice", "set", "add", "delete", "clear", "append", "fill", "sort", "reverse"}
)  # fmt: skip
# What a new collection of the script's own is made of, and the calls that hand back a list just made (``sort`` and
# ``reverse`` hand back the list they were called on, which was the script's own to change).
_OWN_MADE: frozenset[str] = frozenset({"Set", "Map", "Array", "WeakMap", "WeakSet", "URLSearchParams"})
_FRESH: frozenset[str] = frozenset(
    {"split", "filter", "map", "slice", "concat", "from", "of", "flat", "flatMap", "toSorted", "toReversed", "keys",
     "values", "entries", "match", "getAttributeNames", "sort", "reverse"}
)  # fmt: skip
# The calls that take a function to call later: one the script writes, or a parameter.
_TIMERS: frozenset[str] = frozenset({"setTimeout", "requestAnimationFrame"})
_ASSIGNS: frozenset[str] = frozenset(
    {"=", "+=", "-=", "*=", "/=", "%=", "**=", "<<=", ">>=", ">>>=", "&=", "|=", "^=", "&&=", "||=", "??=", "++", "--"}
)
_DECLARES: frozenset[str] = frozenset({"const", "let", "var"})
# What begins a statement: a declaration's list of names ends before it.
_STATEMENTS: frozenset[str] = _DECLARES | {"if", "for", "while", "return", "function", "try", "switch", "throw", "do"}
_OPENS: dict[str, str] = {")": "(", "]": "[", "}": "{"}
_NO_KEYWORDS: frozenset[str] = frozenset({"delete", "import", "with", "debugger"})
_READ_VERBS: frozenset[str] = frozenset({"GET", "HEAD", "get", "head"})


def _is(token: Token | None, *texts: str) -> bool:
    return token is not None and token.kind == "p" and token.text in texts


def _named(token: Token | None, *names: str) -> bool:
    return token is not None and token.kind == "id" and token.text in names


def _value_ends(token: Token | None) -> bool:
    """Whether ``token`` ends a value, so that a bracket after it calls or indexes it."""
    if token is None:
        return False
    if token.kind == "p":
        return token.text in (")", "]")
    return token.kind != "id" or token.text not in _BEFORE_REGEX


@dataclass(frozen=True, slots=True)
class Names:
    """What a script names of its own: its variables (``let``, ``var``, ``const``, a ``catch``'s), its parameters, the
    functions it writes, and the things it made itself (a ``const`` given a list or an object written in place, or a
    new collection)."""

    variables: frozenset[str]
    parameters: frozenset[str]
    functions: frozenset[str]
    made: frozenset[str]


@dataclass(frozen=True, slots=True)
class Script:
    """A script's tokens, and for each bracket where its other half is."""

    tokens: tuple[Token, ...]
    match: Mapping[int, int]


def read_script(script: str) -> Script:
    """``script`` as its tokens with their brackets matched, or :class:`Unreadable`."""
    tokens: tuple[Token, ...] = tuple(script_tokens(script))
    match: dict[int, int] = {}
    stack: list[int] = []
    for index, token in enumerate(tokens):
        if token.kind != "p":
            continue
        if token.text in ("(", "[", "{"):
            stack.append(index)
        elif token.text in (")", "]", "}"):
            if not stack or tokens[stack[-1]].text != _OPENS[token.text]:
                raise Unreadable("brackets that do not match")
            opened: int = stack.pop()
            match[opened] = index
            match[index] = opened
    if stack:
        raise Unreadable("brackets that do not match")
    return Script(tokens=tokens, match=match)


def _at(script: Script, index: int) -> Token | None:
    return script.tokens[index] if 0 <= index < len(script.tokens) else None


def _is_member(script: Script, index: int) -> bool:
    """Whether the name at ``index`` is a member of what stands before it."""
    return _is(_at(script, index - 1), ".", "?.")


def _names_in(script: Script, opened: int) -> set[str]:
    """The names the pattern or the parameters that open at ``opened`` bind: not a key (``{value: v}`` binds ``v``),
    not a member, and nothing of what a default is given (``(a = b)`` binds ``a``)."""
    closed: int = script.match[opened]
    names: set[str] = set()
    at: int = opened + 1
    while at < closed:
        token: Token = script.tokens[at]
        if _is(token, "="):
            at += 1
            while at < closed and not _is(script.tokens[at], ","):
                at = _past(script, at)
            continue
        if token.kind == "id" and not _is(_at(script, at + 1), ":") and not _is_member(script, at):
            names.add(token.text)
        at += 1
    return names


def _past(script: Script, index: int) -> int:
    """The index after the token at ``index``, or after the bracket it opens."""
    token: Token = script.tokens[index]
    return script.match[index] + 1 if token.kind == "p" and token.text in ("(", "[", "{") else index + 1


def _root(script: Script, index: int, hops: bool) -> int | None:
    """Where the chain that ends at ``index`` (a name or a closing square bracket) begins: its first name, with only
    ``[...]`` after it, and ``.name`` too when ``hops``; ``None`` when it begins with anything else."""
    at: int = index
    while True:
        token: Token | None = _at(script, at)
        if _is(token, "]") and _value_ends(_at(script, script.match[at] - 1)):
            at = script.match[at] - 1
            continue
        if token is not None and token.kind == "id":
            if not _is_member(script, at):
                return at
            if hops:
                at -= 2
                continue
        return None


def _writes_function(script: Script, at: int) -> bool:
    """Whether a function is written in place from ``at``: ``function``, or an arrow's parameters."""
    start: int = at + (1 if _named(_at(script, at), "async") else 0)
    first: Token | None = _at(script, start)
    if _named(first, "function"):
        return True
    if _is(first, "("):
        return _is(_at(script, script.match[start] + 1), "=>")
    return first is not None and first.kind == "id" and _is(_at(script, start + 1), "=>")


_NO_NAMES: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class _Declared:
    """What a declaration or one of its entries binds."""

    variables: frozenset[str]
    functions: frozenset[str]
    made: frozenset[str]


def _makes_own(script: Script, at: int) -> bool:
    """Whether a ``const`` given what starts at ``at`` makes a thing of the script's own."""
    value: Token | None = _at(script, at)
    return _is(value, "[", "{") or (_named(value, "new") and _named(_at(script, at + 1), *_OWN_MADE))


def _past_initializer(script: Script, at: int) -> int:
    """Where the value given in a declaration that starts at ``at`` ends."""
    while (
        at < len(script.tokens)
        and not _is(script.tokens[at], ",", ";", ")", "]", "}")
        and not _named(script.tokens[at], *_STATEMENTS)
    ):
        at = _past(script, at)
    return at


def _declared_entry(script: Script, kind: str, at: int) -> tuple[_Declared, int] | None:
    """One entry of a ``const``, ``let`` or ``var`` list at ``at``, and where its target ends."""
    name: Token | None = _at(script, at)
    if _is(name, "[", "{"):
        return _Declared(frozenset(_names_in(script, at)), _NO_NAMES, _NO_NAMES), script.match[at] + 1
    if name is None or name.kind != "id" or name.text in _STATEMENTS:
        return None
    after: int = at + 1
    own: frozenset[str] = frozenset({name.text})
    if not _is(_at(script, after), "="):
        return _Declared(own, _NO_NAMES, _NO_NAMES), after
    made: frozenset[str] = own if kind == "const" and _makes_own(script, after + 1) else _NO_NAMES
    functions: frozenset[str] = own if _writes_function(script, after + 1) else _NO_NAMES
    return _Declared(own, functions, made), after


def _declared_names(script: Script, index: int) -> _Declared:
    """What the ``const``, ``let`` or ``var`` declaration at ``index`` binds."""
    kind: str = script.tokens[index].text
    variables: set[str] = set()
    functions: set[str] = set()
    made: set[str] = set()
    at: int = index + 1
    # Each name of the declaration: const a = 1, b = [], {c, d} = e
    while True:
        entry: tuple[_Declared, int] | None = _declared_entry(script, kind, at)
        if entry is None:
            break
        bound, after = entry
        variables |= bound.variables
        functions |= bound.functions
        made |= bound.made
        at = _past_initializer(script, after + 1) if _is(_at(script, after), "=") else after
        if not _is(_at(script, at), ","):
            break
        at += 1
    return _Declared(frozenset(variables), frozenset(functions), frozenset(made))


def _function_names(script: Script, index: int) -> tuple[frozenset[str], frozenset[str]]:
    """The function name and the parameters a ``function`` at ``index`` binds."""
    at: int = index + (2 if _is(_at(script, index + 1), "*") else 1)
    named: Token | None = _at(script, at)
    functions: frozenset[str] = _NO_NAMES
    if named is not None and named.kind == "id":
        functions = frozenset({named.text})
        at += 1
    parameters: frozenset[str] = frozenset(_names_in(script, at)) if _is(_at(script, at), "(") else _NO_NAMES
    return functions, parameters


def _arrow_parameters(script: Script, index: int) -> frozenset[str]:
    """The parameters the ``=>`` arrow at ``index`` binds."""
    before: Token | None = _at(script, index - 1)
    if _is(before, ")"):
        return frozenset(_names_in(script, script.match[index - 1]))
    if before is not None and before.kind == "id":
        return frozenset({before.text})
    return _NO_NAMES


def own_names(script: Script) -> Names:
    """What ``script`` names of its own."""
    variables: set[str] = set()
    parameters: set[str] = set()
    functions: set[str] = set()
    made: set[str] = set()
    for index, token in enumerate(script.tokens):
        if token.kind == "id" and token.text in _DECLARES and not _is_member(script, index):
            declared: _Declared = _declared_names(script, index)
            variables |= declared.variables
            functions |= declared.functions
            made |= declared.made
        elif _named(token, "function") and not _is_member(script, index):
            fn_names, fn_params = _function_names(script, index)
            functions |= fn_names
            parameters |= fn_params
        elif _named(token, "catch") and _is(_at(script, index + 1), "("):
            variables |= _names_in(script, index + 1)
        elif _is(token, "=>"):
            parameters |= _arrow_parameters(script, index)
    return Names(
        variables=frozenset(variables),
        parameters=frozenset(parameters),
        functions=frozenset(functions),
        made=frozenset(made),
    )


def _arguments(script: Script, opened: int) -> list[int]:
    """Where each argument of the call that opens at ``opened`` begins."""
    closed: int = script.match[opened]
    starts: list[int] = [] if opened + 1 == closed else [opened + 1]
    at: int = opened + 1
    while at < closed:
        if _is(script.tokens[at], ","):
            starts.append(at + 1)
            at += 1
        else:
            at = _past(script, at)
    return [start for start in starts if start < closed]


def _own_receiver(script: Script, last: int, names: Names) -> bool:
    """Whether what ends at ``last`` is the script's own to change: a thing it made itself (or an entry of it), a list
    written in place, or the list a call just made."""
    token: Token | None = _at(script, last)
    if _is(token, ")"):
        opened: int = script.match[last]
        callee: Token | None = _at(script, opened - 1)
        return callee is not None and callee.kind == "id" and callee.text in _FRESH and _is_member(script, opened - 1)
    if _is(token, "]") and not _value_ends(_at(script, script.match[last] - 1)):
        return True
    holder: int | None = _root(script, last, False)
    return holder is not None and script.tokens[holder].text in names.made


def _fetch_acts(script: Script, opened: int) -> str | None:
    """Why a ``fetch`` whose arguments open at ``opened`` is held to write: a second argument that is no object
    written in place, or one that spreads another, computes a key, names a method but GET or HEAD, or has a body."""
    starts: list[int] = _arguments(script, opened)
    if any(_is(_at(script, start), "...") for start in starts):
        return "fetch: arguments spread"
    if len(starts) < 2:
        return None
    second: int = starts[1]
    if not _is(_at(script, second), "{"):
        return "fetch: options not written in place"
    end: int = script.match[second]
    at: int = second + 1
    while at < end:
        token: Token = script.tokens[at]
        if _is(token, "...", "["):
            return "fetch: options spread or a computed key"
        key: str = token.text if token.kind in ("id", "str") else ""
        if key in ("method", "body"):
            value: Token | None = _at(script, at + 2) if _is(_at(script, at + 1), ":") else None
            read_verb: bool = (
                key == "method"
                and value is not None
                and value.kind == "str"
                and value.text in _READ_VERBS
                and _is(_at(script, at + 3), ",", "}")
            )
            if not read_verb:
                return f"fetch: {key}"
        while at < end and not _is(script.tokens[at], ","):
            at = _past(script, at)
        at += 1
    return None


def _bracket_call_acts(script: Script, callee: int) -> str | None:
    """Why a call after the bracket or punctuator at ``callee`` is held to act, or ``None``."""
    text: str = script.tokens[callee].text
    if text == ")":
        group: int = script.match[callee]
        # A function written in place and called at once; what a call's own arguments hold is not that.
        if not _value_ends(_at(script, group - 1)) and _writes_function(script, group + 1):
            return None
        return "call of what a bracket holds"
    if text in ("]", "}"):
        return "call through a computed member"
    return None


def _member_call_acts(script: Script, callee: int, opened: int, names: Names) -> str | None:
    """Why the call of the member at ``callee`` whose arguments open at ``opened`` is held to act, or ``None``."""
    name: str = script.tokens[callee].text
    if name in OWN_METHODS:
        return None if _own_receiver(script, callee - 2, names) else f"call: {name}"
    if name == "replace" and len(_arguments(script, opened)) != 2:
        return "call: replace with one argument"
    return None if name in READ_METHODS else f"call: {name}"


def _declares_function(script: Script, callee: int) -> bool:
    """Whether the identifier at ``callee`` is the name of a ``function`` or ``function*`` declaration."""
    before: Token | None = _at(script, callee - 1)
    return _named(before, "function") or (_is(before, "*") and _named(_at(script, callee - 2), "function"))


def _timer_acts(script: Script, opened: int, name: str, names: Names) -> str | None:
    """Why a timer call of ``name`` whose arguments open at ``opened`` is held to act, or ``None``."""
    first: int = opened + 1
    given: Token | None = _at(script, first)
    own: bool = given is not None and given.kind == "id" and given.text in names.functions | names.parameters
    allowed: bool = _writes_function(script, first) or (own and _is(_at(script, first + 1), ",", ")"))
    return None if allowed else f"{name}: no function of the script's own"


def _name_call_acts(script: Script, callee: int, opened: int, names: Names) -> str | None:
    """Why a non-member ``(`` after the identifier at ``callee`` is held to act, or ``None``."""
    name: str = script.tokens[callee].text
    if name in _NOT_CALLS or _declares_function(script, callee):
        return None
    if name in names.functions or name in names.parameters:
        return None
    if name not in READ_GLOBALS:
        return f"call: {name}"
    if name in _TIMERS:
        return _timer_acts(script, opened, name, names)
    if name == "fetch":
        return _fetch_acts(script, opened)
    return None


def _call_acts(script: Script, opened: int, names: Names) -> str | None:
    """Why the call whose arguments open at ``opened`` is held to act, or ``None``."""
    callee: int = opened - 1 - (1 if _is(_at(script, opened - 1), "?.") else 0)
    before: Token | None = _at(script, callee)
    if before is None or before.kind in ("num", "re"):
        return None
    if before.kind == "str":
        return "call of a text"
    if before.kind == "p":
        return _bracket_call_acts(script, callee)
    if _is_member(script, callee):
        return _member_call_acts(script, callee, opened, names)
    return _name_call_acts(script, callee, opened, names)


def _assign_acts(script: Script, index: int, names: Names) -> str | None:
    """Why the assignment at ``index`` is held to act: its target is no variable of the script's own and no member of a
    thing it made itself."""
    operator: str = script.tokens[index].text
    own: frozenset[str] = names.variables | names.parameters
    target: int = index - 1
    if operator in ("++", "--") and not _value_ends(_at(script, index - 1)):
        # Before its target: only a plain name is followed.
        name: Token | None = _at(script, index + 1)
        plain: bool = name is not None and name.kind == "id" and not _is(_at(script, index + 2), ".", "?.", "[")
        return None if plain and name is not None and name.text in own else "assign: ++ of no variable of its own"
    token: Token | None = _at(script, target)
    if operator == "=" and _is(token, "]", "}") and _named(_at(script, script.match[target] - 1), *_DECLARES):
        # A pattern taken apart in a declaration: const {a, b} = …
        return None
    if token is None or not (token.kind == "id" or _is(token, "]")):
        return "assign: no name"
    start: int | None = _root(script, target, True)
    if start is None:
        return "assign: no name"
    root: str = script.tokens[start].text
    if start == target:
        return None if root in own or root in names.functions else f"assign: {root}"
    return None if root in names.made else f"assign: a member of {root}"


def _for_acts(script: Script, opened: int, names: Names) -> str | None:
    """Why the head of a ``for`` loop that opens at ``opened`` is held to act: a ``for (target of …)`` or
    ``for (target in …)`` writes its target each time round with no assignment sign, so the target is held as one is:
    a name the loop declares, or a variable of the script's own; a member, a pattern or any other name is an act
    (``for (el.value of ["x"]) {}`` sets a field). A loop of three parts has its assignments written out."""
    closed: int = script.match[opened]
    first: int = opened + 1
    if _named(_at(script, first), *_DECLARES):
        return None
    at: int = first
    while at < closed:
        token: Token = script.tokens[at]
        if _is(token, ";"):
            return None
        if at > first and _named(token, "of", "in") and not _is_member(script, at):
            target: Token = script.tokens[first]
            own: bool = at == first + 1 and target.kind == "id" and target.text in names.variables | names.parameters
            return None if own else "assign: the target of a for loop"
        at = _past(script, at)
    return None


def acts(script: str) -> str | None:
    """Why ``script`` is held to act on its page, or ``None`` when it only reads it (see the module)."""
    try:
        read: Script = read_script(script)
    except Unreadable as error:
        return f"unreadable: {error}"
    names: Names = own_names(read)
    for index, token in enumerate(read.tokens):
        why: str | None = None
        if token.kind == "id" and not _is_member(read, index) and not _is(_at(read, index + 1), ":"):
            if token.text in _NO_KEYWORDS:
                why = f"keyword: {token.text}"
            elif token.text == "for":
                head: int = index + (2 if _named(_at(read, index + 1), "await") else 1)
                why = _for_acts(read, head, names) if _is(_at(read, head), "(") else None
            elif token.text == "new":
                made_of: Token | None = _at(read, index + 1)
                if made_of is None or made_of.kind != "id" or made_of.text not in READ_GLOBALS:
                    why = "new: no value of the reading list"
        elif _is(token, "("):
            why = _call_acts(read, index, names)
        elif token.kind == "p" and token.text in _ASSIGNS:
            why = _assign_acts(read, index, names)
        if why is not None:
            return why
    return None


def reads(script: str) -> bool:
    """Whether ``script`` only reads its page."""
    return script.strip() != "" and acts(script) is None
