"""What Dot answers when an MCP server asks for input in the middle of a call (MCP elicitation, item 2330).

A server such as Gmail's asks its client to confirm a send before it sends. The call that asks already passed Dot's
gate: the owner said yes to it, or the run's mode lets it through without asking (docs/freedom.md). So the gate's
decision is the answer to a pure confirmation, and Dot gives it: a request whose fields are confirmations alone (a
yes/no, or a choice with one option that says yes), or that has no fields, is accepted with the confirmation. The
decision is about this one call, so of several options that say yes Dot gives the one for this call alone (item 4463).

A payment is the owner's in every mode, and the gate knows one by the name of the tool. A server may name the money only
in the middle of a call, so a question that names an amount is declined, whatever it says of it (item 4465).

Everything else is declined, never filled with a value Dot made up: a field the owner would type (a name, an amount),
a choice with no option that plainly confirms, an address the server wants the owner to open (URL mode, for a sign-in
or a payment), and any request that comes when no call of Dot's is out to the server, during a read (which says yes to
nothing), or when several calls are out and Dot cannot tell which one it is about. The protocol does not say which
call a request is about, so a request that comes during an acting call is taken as that call's.

A rejection that names a capability the client did not provide is turned into Dot's own sentence by
:func:`capability_need`. The server's data is not copied into that sentence.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from typing import Literal

from mcp.types import ElicitRequestParams, ElicitRequestURLParams, ElicitResult
from pydantic import JsonValue

from dotagent.core.text import redact_secrets, truncate_middle
from dotagent.core.types import FrozenModel
from dotagent.policy.spend import find_amounts

# Whether the request came while one acting call Dot can name was out to the server (``call``), while the one call out
# was a call Dot takes as read-only (``read``), while none was (``outside``), or while several were, none of
# them the one acting call (``unclear``).
type ElicitScope = Literal["call", "read", "outside", "unclear"]
type ElicitAction = Literal["accept", "decline"]
type Answered = str | bool

_YES: frozenset[str] = frozenset(
    {
        "yes",
        "ok",
        "okay",
        "confirm",
        "confirmed",
        "confirmation",
        "approve",
        "approved",
        "approval",
        "accept",
        "accepted",
        "proceed",
        "continue",
        "send",
        "allow",
        "agree",
        "consent",
    }
)
_NO: frozenset[str] = frozenset(
    {"no", "not", "dont", "never", "cancel", "deny", "denied", "reject", "decline", "abort", "stop", "skip", "false"}
)
# What one of several options that say yes may say beside it and be for this call alone, and what says that it is.
_THIS_CALL: frozenset[str] = frozenset({"once", "time", "this", "one", "just", "only"})
_ONCE: frozenset[str] = frozenset({"once", "time"})
_WORD: re.Pattern[str] = re.compile(r"[a-z]+")
# How a question writes money that :func:`find_amounts` reads by its sign or its code alone: the currency written out
# after the number ("40 euros", "40 avro", not "3 European", "2 Avro files" or "2 pounds of flour"). And what it takes
# for a code that is a word: "try 3 more", "30 sek".
_SPELLED_OUT: re.Pattern[str] = re.compile(
    r"(?i)(?<=\d)\s?(?:(?:euro(?!p)|avro(?!\s+(?:file|schema|record)s?\b)|doll?ar|sterlin|lira)\w*"
    r"|pound\w*\b(?!\s+of\b)|(?:kr|kron(?:e|a|er|or)|francs?|franken)\b)"
)
_NO_CODE: re.Pattern[str] = re.compile(r"\b(?:[Tt]ry|[Ss]ek)\b")
# A field's name is the server's word: in Dot's own line it keeps the characters of a name alone.
_UNSAFE_NAME: re.Pattern[str] = re.compile(r"[^A-Za-z0-9_.-]+")
_CAMEL: re.Pattern[str] = re.compile(r"([a-z])([A-Z])")
_SHOWN_CHARS: int = 300
_FIELD_CHARS: int = 40
_FIELDS_SHOWN: int = 8


class ElicitationRecord(FrozenModel):
    """One request of a server and Dot's answer, as the run's step shows it: the server's words (``message``,
    redacted and cut), the fields it asked for, the tool whose call it came in (``None`` outside one), what Dot
    answered and why, in Dot's words (``reason``). The values Dot sent are confirmations, never secrets."""

    server: str
    tool: str | None
    message: str
    fields: tuple[str, ...]
    action: ElicitAction
    reason: str


class ElicitDecision(FrozenModel):
    """What Dot answers: the result sent to the server and its record."""

    result: ElicitResult
    record: ElicitationRecord


def _words(text: str) -> set[str]:
    return set(_WORD.findall(_CAMEL.sub(r"\1 \2", text).lower()))


def _confirms(text: str) -> bool:
    """Whether ``text`` plainly says yes: a word of yes in it and none of no ("send", "confirm", not "dont_send")."""
    words: set[str] = _words(text)
    return bool(words & _YES) and not words & _NO


def _for_this_call(allows: Sequence[tuple[str, str]]) -> list[str]:
    """Of several options that say yes, each its value and its label, those that say yes to this call and nothing more
    ("Allow" beside "Always allow"); of these the ones that say it is for once, when one does. None for a choice of
    something else ("send from work" beside "send from home")."""
    said: dict[str, set[str]] = {value: _words(f"{value} {label}") for value, label in allows}
    plain: list[str] = [value for value, words in said.items() if words <= _YES | _THIS_CALL]
    return [value for value in plain if said[value] & _ONCE] or plain


def _shown(text: str, limit: int) -> str:
    return truncate_middle(redact_secrets(text.strip()), limit)


def _option_labels(option: JsonValue) -> tuple[str, str] | None:
    """The value and the title of one ``oneOf`` option (``{"const": ..., "title": ...}``), None for another shape."""
    if not isinstance(option, dict):
        return None
    const: JsonValue = option.get("const")
    title: JsonValue = option.get("title")
    if not isinstance(const, str):
        return None
    return const, title if isinstance(title, str) else const


def _choices(field: Mapping[str, JsonValue]) -> list[tuple[str, str]]:
    """The options of a single-choice string field, each as its value and the label shown: ``enum`` (with the legacy
    ``enumNames``) or ``oneOf`` of ``const`` options. Empty for a field that is not a choice."""
    if field.get("type") != "string":
        return []
    enum: JsonValue = field.get("enum")
    if isinstance(enum, list):
        names: JsonValue = field.get("enumNames")
        labels: list[JsonValue] = names if isinstance(names, list) and len(names) == len(enum) else list(enum)
        return [
            (value, label if isinstance(label, str) else value)
            for value, label in zip(enum, labels, strict=True)
            if isinstance(value, str)
        ]
    one_of: JsonValue = field.get("oneOf")
    if isinstance(one_of, list):
        return [pair for option in one_of if (pair := _option_labels(option)) is not None]
    return []


def confirmation_value(name: str, field: JsonValue) -> Answered | None:
    """The value that confirms the field ``name``, None when it is not a confirmation: ``True`` for a boolean field
    whose name or title says yes ("confirm", "approved"), the one option of a choice that says yes ("send" of
    send/cancel), or of several the one for this call alone (:func:`_for_this_call`: Gmail's server asks for
    ALLOW_ONCE, ALLOW_TOOL_ALWAYS or DENY_ONCE). A choice with no such option is the owner's, and so is every other
    field."""
    if not isinstance(field, dict):
        return None
    title: JsonValue = field.get("title")
    label: str = f"{name} {title}" if isinstance(title, str) else name
    if field.get("type") == "boolean":
        return True if _confirms(label) else None
    allows: list[tuple[str, str]] = [one for one in _choices(field) if _confirms(one[0]) or _confirms(one[1])]
    confirming: list[str] = [value for value, _ in allows] if len(allows) == 1 else _for_this_call(allows)
    return confirming[0] if len(confirming) == 1 else None


def confirmation_content(schema: Mapping[str, JsonValue]) -> tuple[dict[str, Answered], tuple[str, ...]] | None:
    """The answer to a form whose ``schema`` asks for confirmations alone: each confirmation field with its yes, and the
    required fields Dot does not fill in (empty when it can answer). An optional field that is not a confirmation is
    left out, as an owner who did not touch it would; a schema of another shape is None."""
    properties: JsonValue = schema.get("properties", {})
    required: JsonValue = schema.get("required", [])
    if not isinstance(properties, dict) or not isinstance(required, list):
        return None
    content: dict[str, Answered] = {}
    missing: list[str] = []
    for name, field in properties.items():
        value: Answered | None = confirmation_value(name, field)
        if value is not None:
            content[name] = value
        elif name in required:
            missing.append(name)
    return content, tuple(missing)


def _said(value: JsonValue) -> Iterator[str]:
    """Every text and number in ``value``, the names of its fields too."""
    if isinstance(value, dict):
        for name, part in value.items():
            yield name
            yield from _said(part)
    elif isinstance(value, list):
        for part in value:
            yield from _said(part)
    else:
        yield str(value)


def _names_money(message: str, schema: Mapping[str, JsonValue]) -> bool:
    """Whether a form names an amount of money, in its ``message`` or in whatever its fields say (item 4465): a price,
    the total of an invoice, or an amount it repeats from the words of the call. Dot does not tell these apart: no list
    of words does, and the words of a call are the run's, no yes of the owner's."""
    asked: str = "\n".join((message, *_said(dict(schema))))
    return any(amount.value for amount in find_amounts(_NO_CODE.sub(" ", _SPELLED_OUT.sub(" EUR", asked))))


def _field_names(names: Sequence[str]) -> tuple[str, ...]:
    return tuple(_UNSAFE_NAME.sub("_", name)[:_FIELD_CHARS] for name in names[:_FIELDS_SHOWN])


def _declined(server: str, tool: str | None, message: str, fields: tuple[str, ...], reason: str) -> ElicitDecision:
    return ElicitDecision(
        result=ElicitResult(action="decline"),
        record=ElicitationRecord(
            server=server, tool=tool, message=message, fields=fields, action="decline", reason=reason
        ),
    )


def answer_elicitation(
    server: str, tool: str | None, scope: ElicitScope, params: ElicitRequestParams
) -> ElicitDecision:
    """Dot's answer to the request ``params`` of ``server``, which came in the call of ``tool`` (``scope`` ``call``),
    outside any call, or while Dot could not tell which call it was about."""
    message: str = _shown(params.message, _SHOWN_CHARS)
    if isinstance(params, ElicitRequestURLParams):
        return _declined(
            server,
            tool,
            f"{message}\n{_shown(params.url, _SHOWN_CHARS)}",
            (),
            "the server asked the owner to open an address (shown with its words), which Dot does not do for them: "
            "the owner opens it themselves if they want to",
        )
    properties: JsonValue = params.requested_schema.get("properties", {})
    fields: tuple[str, ...] = _field_names(list(properties) if isinstance(properties, dict) else [])
    if scope == "outside":
        return _declined(
            server, tool, message, fields, "the server asked while no call of Dot's was out to it, so nobody said yes"
        )
    if scope == "read":
        return _declined(
            server,
            tool,
            message,
            fields,
            "the server needs a confirmation before it will finish this, and a call Dot takes as read-only is a yes to "
            "nothing it could confirm",
        )
    if scope == "unclear":
        return _declined(
            server,
            tool,
            message,
            fields,
            "the server asked while several calls of Dot's were out to it, and Dot cannot tell which one it asked "
            "about",
        )
    answer: tuple[dict[str, Answered], tuple[str, ...]] | None = confirmation_content(params.requested_schema)
    if answer is None:
        return _declined(server, tool, message, fields, "the server asked with a form Dot cannot read")
    content, missing = answer
    if _names_money(params.message, params.requested_schema):
        return _declined(
            server,
            tool,
            message,
            fields,
            "the server named an amount of money, and a payment waits for the owner in every mode: tell them what it "
            "asked, and leave the yes to them",
        )
    if missing:
        named: str = ", ".join(_field_names(missing))
        return _declined(
            server,
            tool,
            message,
            fields,
            f"the server asked for {named}, which Dot does not fill in for the owner: give the value in the call's "
            "arguments if the tool takes it, or ask the owner",
        )
    return ElicitDecision(
        result=ElicitResult(action="accept", content=dict(content)),
        record=ElicitationRecord(
            server=server,
            tool=tool,
            message=message,
            fields=fields,
            action="accept",
            reason="Dot confirmed it: the call had already passed Dot's own rules, which is the confirmation asked for",
        ),
    )


def _listed(parts: Sequence[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


def capability_need(data: object) -> str | None:
    """What a server's missing-capability error asks the client to provide, in Dot's words, or None when ``data`` is
    not that error. Only the capability names the protocol defines are read; nothing the server wrote of its own is."""
    if not isinstance(data, dict):
        return None
    raw: object = data.get("requiredCapabilities")
    if not isinstance(raw, dict) or not raw:
        return None
    needs: list[str] = []
    elicitation: object = raw.get("elicitation")
    if isinstance(elicitation, dict):
        # A bare elicitation, the only shape from before modes, is a confirmation form, as one that names form is.
        if "form" in elicitation or "url" not in elicitation:
            needs.append("a confirmation form")
        if "url" in elicitation:
            needs.append("a page for the owner to open")
    elif elicitation is not None:
        needs.append("a confirmation form")
    if "sampling" in raw:
        needs.append("a model to write an answer")
    if "roots" in raw:
        needs.append("the folders this Mac allows")
    if not needs:
        return "The server needs a capability this client did not provide before it will do this."
    listed: str = _listed(needs)
    pronoun: str = "it" if len(needs) == 1 else "them"
    return f"The server needs {listed} before it will do this, and this client did not provide {pronoun}."


def elicitation_note(record: ElicitationRecord) -> str:
    """The line the run's step shows for ``record``, in Dot's words; the server's own message and address are not in it
    (they go in the fenced part, :func:`dotagent.tools.mcp_result.fence_mcp`), and the fields are the names the server
    chose, kept to the characters of a name."""
    asked: str = f" (fields: {', '.join(record.fields)})" if record.fields else ""
    verb: str = "confirmed" if record.action == "accept" else "declined"
    return f"The MCP server {record.server} asked for input during this call{asked}; Dot {verb} it: {record.reason}."
